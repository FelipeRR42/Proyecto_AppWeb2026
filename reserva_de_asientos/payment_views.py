import logging

from bson import ObjectId
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from pymongo.errors import PyMongoError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.mongo import get_mongo_db
from usuarios.models import Usuario
from usuarios.permissions import IsAppAdministrator, IsPassengerOrAdministrator
from .payment_services import (
    PaymentFlowError,
    confirm_payment,
    ensure_payment_indexes,
    handle_payment_notification,
    handle_refund_notification,
    payment_response,
    refund_response,
    request_passenger_refund,
    retry_refund,
    start_payment,
)
from .payments import get_payment_gateway
from .serializers import PaymentNotificationPayloadSerializer


logger = logging.getLogger(__name__)


def _reserva_id(value):
    if not ObjectId.is_valid(value):
        return None
    return ObjectId(value)


def _idempotency_key(request):
    value = request.headers.get('Idempotency-Key', '').strip()
    if not value or len(value) > 128:
        return None
    return value


def _flow_error(error):
    return Response(
        {'detail': error.detail},
        status=error.status_code,
    )


class ReservaPagoView(APIView):
    permission_classes = [IsPassengerOrAdministrator]

    @extend_schema(
        operation_id='reservas_iniciar_pago',
        summary='Iniciar o consultar el pago de una reserva',
        request=None,
        responses={
            200: OpenApiResponse(description='Pago procesado o resultado idempotente.'),
            202: OpenApiResponse(description='Pago pendiente de confirmación de la pasarela.'),
            400: OpenApiResponse(description='Falta una clave Idempotency-Key válida.'),
            403: OpenApiResponse(description='Solo el pasajero titular puede pagar la reserva.'),
            404: OpenApiResponse(description='Reserva no encontrada.'),
            409: OpenApiResponse(description='La reserva no puede pagarse en su estado actual.'),
        },
    )
    def post(self, request, reserva_id):
        object_id = _reserva_id(reserva_id)
        if object_id is None:
            return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
        idempotency_key = _idempotency_key(request)
        if idempotency_key is None:
            return Response(
                {'detail': 'Envía una cabecera Idempotency-Key de hasta 128 caracteres.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            profile = request.user.perfil
        except Usuario.DoesNotExist:
            return Response({'detail': 'Se requiere perfil de pasajero.'}, status=status.HTTP_403_FORBIDDEN)
        if profile.rol != Usuario.Rol.PASAJERO:
            return Response({'detail': 'Solo un pasajero puede pagar una reserva.'}, status=status.HTTP_403_FORBIDDEN)

        try:
            db = get_mongo_db()
            reservation = db.reservas.find_one({
                '_id': object_id,
                'pasajero_titular.id_pasajero': str(request.user.pk),
            })
            if reservation is None:
                return Response({'detail': 'Reserva no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
            updated, payment = start_payment(
                db,
                reservation,
                idempotency_key,
            )
            response_status = (
                status.HTTP_202_ACCEPTED
                if payment.get('estado') in ('pendiente', 'procesando')
                else status.HTTP_200_OK
            )
            return Response(payment_response(updated, payment), status=response_status)
        except PaymentFlowError as error:
            return _flow_error(error)
        except PyMongoError:
            logger.exception('Error de MongoDB al iniciar un pago.')
            return Response({'detail': 'Error interno al procesar el pago.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ReservaConfirmarPagoView(APIView):
    permission_classes = [IsPassengerOrAdministrator]

    @extend_schema(
        operation_id='reservas_confirmar_pago',
        summary='Confirmar el resultado de un pago con la pasarela',
        request=None,
        responses={
            200: OpenApiResponse(description='Pago confirmado o resultado idempotente.'),
            202: OpenApiResponse(description='El pago continúa pendiente.'),
            403: OpenApiResponse(description='Solo el pasajero titular puede confirmar el pago.'),
            404: OpenApiResponse(description='Reserva o pago no encontrado.'),
            409: OpenApiResponse(description='El pago no admite confirmación.'),
        },
    )
    def post(self, request, reserva_id, pago_id):
        object_id = _reserva_id(reserva_id)
        if object_id is None:
            return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            profile = request.user.perfil
        except Usuario.DoesNotExist:
            return Response({'detail': 'Se requiere perfil de pasajero.'}, status=status.HTTP_403_FORBIDDEN)
        if profile.rol != Usuario.Rol.PASAJERO:
            return Response({'detail': 'Solo un pasajero puede confirmar un pago.'}, status=status.HTTP_403_FORBIDDEN)
        try:
            db = get_mongo_db()
            reservation = db.reservas.find_one({
                '_id': object_id,
                'pasajero_titular.id_pasajero': str(request.user.pk),
            })
            if reservation is None:
                return Response({'detail': 'Reserva no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
            updated, payment = confirm_payment(db, reservation, pago_id)
            response_status = (
                status.HTTP_202_ACCEPTED
                if payment.get('estado') in ('pendiente', 'procesando')
                else status.HTTP_200_OK
            )
            return Response(payment_response(updated, payment), status=response_status)
        except PaymentFlowError as error:
            return _flow_error(error)
        except PyMongoError:
            logger.exception('Error de MongoDB al confirmar un pago.')
            return Response({'detail': 'Error interno al confirmar el pago.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ReservaReembolsoView(APIView):
    permission_classes = [IsPassengerOrAdministrator]

    @extend_schema(
        operation_id='reservas_solicitar_reembolso',
        summary='Solicitar automáticamente un reembolso',
        request=None,
        responses={
            200: OpenApiResponse(description='Reembolso completado o resultado idempotente.'),
            202: OpenApiResponse(description='Reembolso pendiente de confirmación de la pasarela.'),
            400: OpenApiResponse(description='Falta una clave Idempotency-Key válida.'),
            403: OpenApiResponse(description='Solo el pasajero titular puede solicitar el reembolso.'),
            404: OpenApiResponse(description='Reserva no encontrada.'),
            409: OpenApiResponse(description='Estado, pago o anticipación no elegibles.'),
        },
    )
    def post(self, request, reserva_id):
        object_id = _reserva_id(reserva_id)
        if object_id is None:
            return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
        idempotency_key = _idempotency_key(request)
        if idempotency_key is None:
            return Response(
                {'detail': 'Envía una cabecera Idempotency-Key de hasta 128 caracteres.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            profile = request.user.perfil
        except Usuario.DoesNotExist:
            return Response({'detail': 'Se requiere perfil de pasajero.'}, status=status.HTTP_403_FORBIDDEN)
        if profile.rol != Usuario.Rol.PASAJERO:
            return Response({'detail': 'Solo un pasajero puede solicitar este reembolso.'}, status=status.HTTP_403_FORBIDDEN)

        try:
            db = get_mongo_db()
            reservation = db.reservas.find_one({
                '_id': object_id,
                'pasajero_titular.id_pasajero': str(request.user.pk),
            })
            if reservation is None:
                return Response({'detail': 'Reserva no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
            updated, refund = request_passenger_refund(
                db,
                reservation,
                request.user.pk,
                idempotency_key,
            )
            response_status = (
                status.HTTP_202_ACCEPTED
                if refund.get('estado') == 'pendiente'
                else status.HTTP_200_OK
            )
            return Response(refund_response(updated, refund), status=response_status)
        except PaymentFlowError as error:
            return _flow_error(error)
        except PyMongoError:
            logger.exception('Error de MongoDB al solicitar un reembolso.')
            return Response({'detail': 'Error interno al procesar el reembolso.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ReembolsoReintentarView(APIView):
    permission_classes = [IsAppAdministrator]

    @extend_schema(
        operation_id='reembolsos_reintentar',
        summary='Reintentar un reembolso pendiente o fallido',
        request=None,
        responses={
            200: OpenApiResponse(description='Reembolso actualizado.'),
            202: OpenApiResponse(description='El resultado del reembolso sigue pendiente.'),
            404: OpenApiResponse(description='Reserva o reembolso no encontrado.'),
            409: OpenApiResponse(description='El reembolso no admite reintentos.'),
        },
    )
    def post(self, request, reserva_id, reembolso_id):
        object_id = _reserva_id(reserva_id)
        if object_id is None:
            return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            db = get_mongo_db()
            reservation = db.reservas.find_one({'_id': object_id})
            if reservation is None:
                return Response({'detail': 'Reserva no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
            payment = next(
                (
                    item
                    for item in reservation.get('pagos', [])
                    if (item.get('reembolso') or {}).get('id_reembolso') == reembolso_id
                ),
                None,
            )
            if payment is None:
                return Response({'detail': 'Reembolso no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
            updated, refund = retry_refund(
                db,
                reservation,
                payment,
                request.user.pk,
            )
            response_status = (
                status.HTTP_202_ACCEPTED
                if refund.get('estado') == 'pendiente'
                else status.HTTP_200_OK
            )
            return Response(refund_response(updated, refund), status=response_status)
        except PaymentFlowError as error:
            return _flow_error(error)
        except PyMongoError:
            logger.exception('Error de MongoDB al reintentar un reembolso.')
            return Response({'detail': 'Error interno al reintentar el reembolso.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PaymentNotificationView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id='pagos_notificacion_pasarela',
        summary='Procesar notificación firmada del proveedor de pago',
        request=PaymentNotificationPayloadSerializer,
        parameters=[
            OpenApiParameter(
                'X-Payment-Signature',
                type=str,
                location=OpenApiParameter.HEADER,
                description='Firma HMAC-SHA256 del cuerpo de la notificación.',
            ),
        ],
        responses={
            200: OpenApiResponse(description='Notificación procesada idempotentemente.'),
            400: OpenApiResponse(description='Notificación inválida.'),
            401: OpenApiResponse(description='Firma de pasarela inválida.'),
            404: OpenApiResponse(description='Pago no encontrado.'),
        },
    )
    def post(self, request, provider):
        try:
            gateway = get_payment_gateway()
            if provider != gateway.provider_name:
                return Response({'detail': 'Proveedor no habilitado.'}, status=status.HTTP_404_NOT_FOUND)
            notification = gateway.parse_notification(
                body=request.body,
                headers=request.headers,
            )
            if notification is None:
                return Response({'detail': 'Notificación o firma inválida.'}, status=status.HTTP_401_UNAUTHORIZED)
            db = get_mongo_db()
            ensure_payment_indexes(db)
            if notification.get('operation') == 'refund':
                reservation, _, refund = handle_refund_notification(
                    db,
                    notification,
                )
                return Response(refund_response(reservation, refund))
            reservation, payment = handle_payment_notification(db, notification, gateway=gateway)
            return Response(payment_response(reservation, payment))
        except PaymentFlowError as error:
            return _flow_error(error)
        except PyMongoError:
            logger.exception('Error de MongoDB al procesar una notificación de pago.')
            return Response({'detail': 'Error interno al procesar la notificación.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
