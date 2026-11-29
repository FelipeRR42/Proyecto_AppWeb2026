import logging
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from bson import ObjectId
from django.conf import settings
from django.http import HttpResponseRedirect
from drf_spectacular.utils import OpenApiResponse, extend_schema
from pymongo.errors import PyMongoError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.mongo import get_mongo_db
from usuarios.permissions import IsPassengerOrAdministrator, is_app_administrator
from .services import liberar_bloqueos_vencidos
from .webpay import get_webpay_transaction


logger = logging.getLogger(__name__)


def _result_redirect(result, reservation_id=None):
    parts = urlsplit(settings.WEBPAY_FRONTEND_URL)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query['pago'] = result
    if reservation_id:
        query['reserva'] = str(reservation_id)
    return HttpResponseRedirect(urlunsplit((
        parts.scheme,
        parts.netloc,
        parts.path,
        urlencode(query),
        parts.fragment,
    )))


def _return_url_is_valid(value):
    parts = urlsplit(value)
    return parts.scheme == 'https' and bool(parts.netloc)


def _reservation_matches_user(user, reservation):
    return (
        is_app_administrator(user)
        or str(reservation.get('pasajero_titular', {}).get('id_pasajero', ''))
        == str(user.pk)
    )


class WebpayPaymentInitView(APIView):
    permission_classes = [IsPassengerOrAdministrator]

    @extend_schema(
        operation_id='reservas_iniciar_pago_webpay',
        summary='Iniciar pago de reserva con Webpay Plus (integración)',
        responses={
            200: OpenApiResponse(description='URL y token de la transacción Webpay.'),
            400: OpenApiResponse(description='Identificador de reserva inválido.'),
            404: OpenApiResponse(description='Reserva no encontrada.'),
            409: OpenApiResponse(description='La reserva ya no puede pagarse o tiene un pago activo.'),
            502: OpenApiResponse(description='No se pudo iniciar una transacción en Webpay.'),
        },
    )
    def post(self, request, reserva_id):
        if not ObjectId.is_valid(reserva_id):
            return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)

        if not _return_url_is_valid(settings.WEBPAY_RETURN_URL):
            return Response(
                {'detail': 'Configura WEBPAY_RETURN_URL con una URL HTTPS pública para recibir el retorno de Webpay.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        try:
            db = get_mongo_db()
            now = datetime.now(timezone.utc)
            liberar_bloqueos_vencidos(db, ahora=now)
            object_id = ObjectId(reserva_id)
            reserva = db.reservas.find_one({'_id': object_id})
            if reserva is None or not _reservation_matches_user(request.user, reserva):
                return Response({'detail': 'Reserva no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
            if reserva.get('estado') != 'pendiente' or reserva.get('bloqueado_hasta') <= now:
                return Response(
                    {'detail': 'La reserva ya no está vigente para iniciar el pago.'},
                    status=status.HTTP_409_CONFLICT,
                )

            current_payment = reserva.get('pago_webpay') or {}
            if current_payment.get('estado') in ('iniciada', 'confirmando'):
                return Response(
                    {'detail': 'Esta reserva ya tiene un intento de pago activo.'},
                    status=status.HTTP_409_CONFLICT,
                )

            viaje_id = reserva.get('viaje_reservado', {}).get('id_viaje_reservado')
            viaje = db.viajes.find_one({'_id': viaje_id})
            if viaje is None:
                return Response({'detail': 'Viaje asociado no encontrado.'}, status=status.HTTP_404_NOT_FOUND)

            price_field = 'precio_ida' if reserva.get('tipo_viaje') == 'ida' else 'precio_ida_y_vuelta'
            try:
                amount = int(viaje[price_field]) * len(reserva.get('asientos_reservados', []))
            except (KeyError, TypeError, ValueError):
                return Response({'detail': 'No se pudo calcular el total de la reserva.'}, status=status.HTTP_409_CONFLICT)
            if amount <= 0:
                return Response({'detail': 'El monto de la reserva debe ser mayor que cero.'}, status=status.HTTP_409_CONFLICT)

            buy_order = f"R{object_id}{uuid4().hex[:1]}"
            session_id = uuid4().hex
            transaction = get_webpay_transaction()
            created = transaction.create(buy_order, session_id, amount, settings.WEBPAY_RETURN_URL)
            token = created.get('token')
            webpay_url = created.get('url')
            if not isinstance(token, str) or not isinstance(webpay_url, str):
                raise ValueError('Webpay devolvió una respuesta incompleta.')
            if urlsplit(webpay_url).hostname != 'webpay3gint.transbank.cl':
                raise ValueError('Webpay devolvió una URL que no pertenece al ambiente de integración.')

            payment_intent = {
                'token': token,
                'buy_order': buy_order,
                'session_id': session_id,
                'amount': amount,
                'estado': 'iniciada',
                'creado_en': now,
            }
            result = db.reservas.update_one(
                {
                    '_id': object_id,
                    'estado': 'pendiente',
                    'bloqueado_hasta': {'$gt': datetime.now(timezone.utc)},
                    'pago_webpay.estado': {'$nin': ['iniciada', 'confirmando']},
                },
                {'$set': {'pago_webpay': payment_intent}},
            )
            if result.modified_count == 0:
                return Response(
                    {'detail': 'La reserva cambió o inició otro pago. Actualiza la página e inténtalo nuevamente.'},
                    status=status.HTTP_409_CONFLICT,
                )
            return Response({'token': token, 'url': webpay_url})
        except PyMongoError:
            logger.exception('Error al iniciar pago Webpay por MongoDB.')
            return Response({'detail': 'No se pudo iniciar el pago.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception:
            logger.exception('Error al iniciar transacción Webpay.')
            return Response({'detail': 'Webpay no está disponible para iniciar el pago.'}, status=status.HTTP_502_BAD_GATEWAY)


class WebpayReturnView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return self._process(request)

    def post(self, request):
        return self._process(request)

    def _value(self, request, key):
        return request.data.get(key) or request.query_params.get(key)

    def _process(self, request):
        token = self._value(request, 'token_ws')
        if token:
            return self._confirm(token)

        aborted_token = self._value(request, 'TBK_TOKEN')
        buy_order = self._value(request, 'TBK_ORDEN_COMPRA')
        session_id = self._value(request, 'TBK_ID_SESION')
        try:
            db = get_mongo_db()
            if aborted_token:
                reservation = db.reservas.find_one({'pago_webpay.token': aborted_token})
                if reservation is None:
                    return _result_redirect('error')
                payment = reservation.get('pago_webpay') or {}
                if (buy_order and buy_order != payment.get('buy_order')) or (
                    session_id and session_id != payment.get('session_id')
                ):
                    return _result_redirect('error')
                db.reservas.update_one(
                    {'_id': reservation['_id'], 'pago_webpay.token': aborted_token, 'pago_webpay.estado': 'iniciada'},
                    {
                        '$set': {'pago_webpay.estado': 'cancelada'},
                        '$push': {'pagos': self._payment_record(payment, 'cancelado')},
                    },
                )
                return _result_redirect('cancelado', reservation['_id'])

            if buy_order and session_id:
                reservation = db.reservas.find_one({
                    'pago_webpay.buy_order': buy_order,
                    'pago_webpay.session_id': session_id,
                })
                if reservation is not None:
                    payment = reservation.get('pago_webpay') or {}
                    db.reservas.update_one(
                        {'_id': reservation['_id'], 'pago_webpay.estado': 'iniciada'},
                        {
                            '$set': {'pago_webpay.estado': 'vencida'},
                            '$push': {'pagos': self._payment_record(payment, 'vencido')},
                        },
                    )
                    return _result_redirect('vencido', reservation['_id'])
        except PyMongoError:
            logger.exception('Error al procesar retorno de cancelación o timeout de Webpay.')
        return _result_redirect('cancelado')

    def _confirm(self, token):
        try:
            db = get_mongo_db()
            reservation = db.reservas.find_one({'pago_webpay.token': token})
            if reservation is None:
                return _result_redirect('error')

            payment = reservation.get('pago_webpay') or {}
            if reservation.get('estado') == 'confirmada' and payment.get('estado') == 'pagada':
                return _result_redirect('aprobado', reservation['_id'])
            now = datetime.now(timezone.utc)
            if reservation.get('estado') != 'pendiente' or reservation.get('bloqueado_hasta') <= now:
                db.reservas.update_one(
                    {'_id': reservation['_id'], 'pago_webpay.token': token, 'pago_webpay.estado': 'iniciada'},
                    {
                        '$set': {'pago_webpay.estado': 'vencida'},
                        '$push': {'pagos': self._payment_record(payment, 'vencido')},
                    },
                )
                return _result_redirect('vencido', reservation['_id'])

            claim = db.reservas.update_one(
                {
                    '_id': reservation['_id'],
                    'estado': 'pendiente',
                    'bloqueado_hasta': {'$gt': now},
                    'pago_webpay.token': token,
                    'pago_webpay.estado': 'iniciada',
                },
                {'$set': {'pago_webpay.estado': 'confirmando'}},
            )
            if claim.modified_count == 0:
                latest = db.reservas.find_one({'_id': reservation['_id']}) or {}
                if latest.get('estado') == 'confirmada':
                    return _result_redirect('aprobado', reservation['_id'])
                return _result_redirect('procesando', reservation['_id'])

            response = get_webpay_transaction().commit(token)
            if not self._response_authorized(response):
                self._mark_payment_result(db, reservation, payment, token, 'rechazado')
                return _result_redirect('rechazado', reservation['_id'])
            if not self._response_matches(response, payment):
                self._refund_inconsistent_authorization(db, reservation, payment, token, response)
                return _result_redirect('error', reservation['_id'])

            if not self._complete_reservation(db, reservation, payment, token, response):
                self._refund_late_payment(db, reservation, payment, token)
                return _result_redirect('vencido', reservation['_id'])
            return _result_redirect('aprobado', reservation['_id'])
        except PyMongoError:
            logger.exception('Error de MongoDB al confirmar pago Webpay.')
            return _result_redirect('error')
        except Exception:
            logger.exception('Error al confirmar pago Webpay.')
            return _result_redirect('error')

    @staticmethod
    def _response_authorized(response):
        return response.get('status') == 'AUTHORIZED' and response.get('response_code') == 0

    @staticmethod
    def _response_matches(response, payment):
        try:
            return (
                int(response.get('amount', -1)) == int(payment.get('amount', -2))
                and response.get('buy_order') == payment.get('buy_order')
                and response.get('session_id') == payment.get('session_id')
            )
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _payment_record(payment, state, response=None):
        record = {
            'id_transaccion': payment.get('token'),
            'monto': payment.get('amount'),
            'metodo_pago': 'webpay_plus_integracion',
            'estado': state,
            'fecha_pago': datetime.now(timezone.utc),
        }
        if response:
            record.update({
                'codigo_autorizacion': response.get('authorization_code'),
                'tipo_pago': response.get('payment_type_code'),
                'ultimos_digitos': (response.get('card_detail') or {}).get('card_number'),
            })
        return record

    def _mark_payment_result(self, db, reservation, payment, token, state):
        db.reservas.update_one(
            {'_id': reservation['_id'], 'pago_webpay.token': token, 'pago_webpay.estado': 'confirmando'},
            {
                '$set': {'pago_webpay.estado': state},
                '$push': {'pagos': self._payment_record(payment, state)},
            },
        )

    def _complete_reservation(self, db, reservation, payment, token, response):
        now = datetime.now(timezone.utc)
        trip_id = reservation.get('viaje_reservado', {}).get('id_viaje_reservado')
        seat_numbers = [seat['num_asiento'] for seat in reservation.get('asientos_reservados', [])]
        seat_conditions = [
            {'asientos': {'$elemMatch': {
                'num_asiento': number,
                'estado': 'bloqueado',
                'reserva_id': reservation['_id'],
                'bloqueado_hasta': {'$gt': now},
            }}}
            for number in seat_numbers
        ]
        seats_updated = db.viajes.update_one(
            {
                '_id': trip_id,
                'estado': {'$in': ('programado', 'lleno')},
                '$and': seat_conditions,
            },
            {
                '$set': {
                    'asientos.$[asiento].estado': 'ocupado',
                    'asientos.$[asiento].bloqueado_hasta': None,
                },
            },
            array_filters=[{
                'asiento.num_asiento': {'$in': seat_numbers},
                'asiento.reserva_id': reservation['_id'],
                'asiento.estado': 'bloqueado',
                'asiento.bloqueado_hasta': {'$gt': now},
            }],
        )
        if seats_updated.modified_count == 0:
            return False

        result = db.reservas.update_one(
            {
                '_id': reservation['_id'],
                'estado': 'pendiente',
                'bloqueado_hasta': {'$gt': datetime.now(timezone.utc)},
                'pago_webpay.token': token,
                'pago_webpay.estado': 'confirmando',
            },
            {
                '$set': {
                    'estado': 'confirmada',
                    'pago_webpay.estado': 'pagada',
                    'pago_webpay.fecha_confirmacion': datetime.now(timezone.utc),
                    'pago_webpay.codigo_autorizacion': response.get('authorization_code'),
                },
                '$push': {'pagos': self._payment_record(payment, 'completado', response)},
            },
        )
        if result.modified_count == 1:
            return True

        db.viajes.update_one(
            {'_id': trip_id},
            {
                '$set': {
                    'asientos.$[asiento].estado': 'disponible',
                    'asientos.$[asiento].bloqueado_hasta': None,
                },
                '$unset': {'asientos.$[asiento].reserva_id': ''},
            },
            array_filters=[{
                'asiento.num_asiento': {'$in': seat_numbers},
                'asiento.reserva_id': reservation['_id'],
                'asiento.estado': 'ocupado',
            }],
        )
        return False

    def _refund_late_payment(self, db, reservation, payment, token):
        try:
            get_webpay_transaction().refund(token, payment['amount'])
            refund_state = 'reembolsada_vencida'
        except Exception:
            logger.exception('No se pudo reembolsar un pago autorizado después del vencimiento.')
            refund_state = 'reembolso_pendiente'
        db.reservas.update_one(
            {'_id': reservation['_id'], 'pago_webpay.token': token},
            {
                '$set': {'pago_webpay.estado': refund_state},
                '$push': {'pagos': self._payment_record(payment, refund_state)},
            },
        )

    def _refund_inconsistent_authorization(self, db, reservation, payment, token, response):
        try:
            authorized_amount = int(response.get('amount', 0))
        except (TypeError, ValueError):
            authorized_amount = 0
        refund_payment = {**payment, 'amount': authorized_amount or payment.get('amount')}
        try:
            if authorized_amount <= 0:
                raise ValueError('Webpay no informó un monto autorizado válido.')
            get_webpay_transaction().refund(token, authorized_amount)
            payment_state = 'reembolsada_inconsistente'
        except Exception:
            logger.exception('No se pudo reembolsar una autorización Webpay con datos inconsistentes.')
            payment_state = 'reembolso_pendiente'
        db.reservas.update_one(
            {'_id': reservation['_id'], 'pago_webpay.token': token, 'pago_webpay.estado': 'confirmando'},
            {
                '$set': {'pago_webpay.estado': payment_state},
                '$push': {'pagos': self._payment_record(refund_payment, payment_state, response)},
            },
        )