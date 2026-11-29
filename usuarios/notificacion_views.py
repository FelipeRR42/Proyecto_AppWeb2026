import logging
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from drf_spectacular.utils import OpenApiResponse, extend_schema
from pymongo.errors import PyMongoError
from rest_framework import status
from rest_framework.permissions import SAFE_METHODS
from rest_framework.response import Response
from rest_framework.views import APIView

from config.mongo import get_mongo_db
from .models import Usuario
from .permissions import IsAppAdministrator, IsPassengerOrAdministrator, is_app_administrator
from .notificacion_serializers import (
    NotificacionReadSerializer,
    NotificacionWriteSerializer,
)


logger = logging.getLogger(__name__)
ERROR_400 = OpenApiResponse(description='Solicitud inválida o referencia inexistente.')
ERROR_404 = OpenApiResponse(description='Notificación no encontrada.')
ERROR_500 = OpenApiResponse(
    description='Error interno o conexión con MongoDB no disponible.'
)


def _error_servidor():
    return Response(
        {'detail': 'Error interno al procesar la solicitud.'},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def _error_no_encontrada():
    return Response(
        {'detail': 'Notificación no encontrada.'},
        status=status.HTTP_404_NOT_FOUND,
    )


def _validar_destinatarios(values):
    destinatarios = values.get('destinatarios')
    if destinatarios is not None and destinatarios:
        pasajero_ids = {item['id_pasajero'] for item in destinatarios}
        encontrados = set(
            Usuario.objects.filter(
                cuenta_id__in=pasajero_ids,
                rol=Usuario.Rol.PASAJERO,
                cuenta__is_active=True,
            ).values_list('cuenta_id', flat=True)
        )
        if pasajero_ids - encontrados:
            return Response(
                {'destinatarios': ['Uno o más pasajeros no existen.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for destinatario in destinatarios:
            destinatario['id_pasajero'] = str(destinatario['id_pasajero'])

    return None


def _destinatarios_para_audiencia(db, audiencia):
    tipo = audiencia['tipo']
    if tipo == 'todos':
        passenger_ids = Usuario.objects.filter(
            rol=Usuario.Rol.PASAJERO,
            cuenta__is_active=True,
        ).values_list('cuenta_id', flat=True)
        return sorted(passenger_ids), None
    if tipo == 'pasajeros':
        requested_ids = set(audiencia['ids_pasajeros'])
        passenger_ids = set(Usuario.objects.filter(
            cuenta_id__in=requested_ids,
            rol=Usuario.Rol.PASAJERO,
            cuenta__is_active=True,
        ).values_list('cuenta_id', flat=True))
        if requested_ids - passenger_ids:
            return None, Response(
                {'ids_pasajeros': ['Uno o más pasajeros no existen o están inactivos.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return sorted(passenger_ids), None

    if tipo == 'viaje':
        trip_id = ObjectId(audiencia['id_viaje'])
        trip = db.viajes.find_one({'_id': trip_id})
        if trip is None:
            return None, Response(
                {'id_viaje': ['No se encontró el viaje seleccionado.']},
                status=status.HTTP_404_NOT_FOUND,
            )
        trip_ids = [trip_id]
    else:
        event_date = audiencia['fecha']
        local_zone = ZoneInfo('America/Santiago')
        start = datetime.combine(event_date, time.min, tzinfo=local_zone)
        end = datetime.combine(event_date + timedelta(days=1), time.min, tzinfo=local_zone)
        trip_ids = [
            trip['_id']
            for trip in db.viajes.find({
                'fecha_evento': {
                    '$gte': start.astimezone(timezone.utc),
                    '$lt': end.astimezone(timezone.utc),
                },
            })
        ]
        if not trip_ids:
            return [], None

    reservations = db.reservas.find({
        'viaje_reservado.id_viaje_reservado': {'$in': trip_ids},
        'estado': 'confirmada',
    })
    passenger_ids = {
        reservation.get('pasajero_titular', {}).get('id_pasajero')
        for reservation in reservations
    }
    valid_ids = Usuario.objects.filter(
        cuenta_id__in=passenger_ids,
        rol=Usuario.Rol.PASAJERO,
        cuenta__is_active=True,
    ).values_list('cuenta_id', flat=True)
    return sorted(valid_ids), None


def _documento_para_usuario(notificacion, user):
    if not is_app_administrator(user):
        user_id = str(user.pk)
        audiencia = notificacion.get('audiencia')
        if audiencia and audiencia.get('tipo') == 'pasajeros':
            audiencia = {'tipo': 'pasajeros'}
        notificacion = {
            **notificacion,
            'audiencia': audiencia,
            'destinatarios': [
                destinatario
                for destinatario in notificacion.get('destinatarios', [])
                if str(destinatario.get('id_pasajero')) == user_id
            ],
        }
    return notificacion


def _destinatarios_publicos(destinatarios):
    return [
        {
            'id_pasajero': item['id_pasajero'],
            'leido': item['leido'],
        }
        for item in destinatarios
    ]


class NotificacionListCreateView(APIView):
    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsPassengerOrAdministrator()]
        return [IsAppAdministrator()]

    @extend_schema(
        operation_id='notificaciones_listar',
        summary='Listar notificaciones',
        responses={200: NotificacionReadSerializer(many=True), 500: ERROR_500},
    )
    def get(self, request):
        try:
            query = {}
            if not is_app_administrator(request.user):
                query = {'destinatarios.id_pasajero': str(request.user.pk)}
            notificaciones = list(get_mongo_db().notificaciones.find(query))
            notificaciones.sort(
                key=lambda item: item.get('fecha_creacion', datetime.min.replace(tzinfo=timezone.utc)),
                reverse=True,
            )
            visibles = [
                _documento_para_usuario(notificacion, request.user)
                for notificacion in notificaciones
            ]
            return Response(NotificacionReadSerializer(visibles, many=True).data)
        except (PyMongoError, ValueError):
            logger.exception('Error al listar notificaciones.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al listar notificaciones.')
            return _error_servidor()

    @extend_schema(
        operation_id='notificaciones_crear',
        summary='Crear notificación',
        request=NotificacionWriteSerializer,
        responses={
            201: NotificacionReadSerializer,
            400: ERROR_400,
            500: ERROR_500,
        },
    )
    def post(self, request):
        serializer = NotificacionWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        try:
            db = get_mongo_db()
            values = dict(serializer.validated_data)
            audiencia = values.pop('audiencia', None)
            if audiencia is not None:
                passenger_ids, error = _destinatarios_para_audiencia(db, audiencia)
                if error is not None:
                    return error
                if not passenger_ids:
                    return Response(
                        {'audiencia': ['No hay pasajeros con reservas confirmadas para esta audiencia.']},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                destinatarios = [
                    {'id_pasajero': str(passenger_id), 'leido': False}
                    for passenger_id in passenger_ids
                ]
                audience_record = {
                    key: value.isoformat() if hasattr(value, 'isoformat') else value
                    for key, value in audiencia.items()
                }
            else:
                error = _validar_destinatarios(values)
                if error is not None:
                    return error
                destinatarios = values.pop('destinatarios', [])
                audience_record = None
            profile = request.user.perfil

            notificacion = {
                'titulo': values['titulo'],
                'cuerpo': values['cuerpo'],
                'fecha_creacion': datetime.now(timezone.utc),
                'audiencia': audience_record,
                'administrador': {
                    'id_admin': str(request.user.pk),
                    'nombre': profile.nombre_completo,
                },
                'destinatarios': destinatarios,
            }
            result = db.notificaciones.insert_one(notificacion)
            notificacion['_id'] = result.inserted_id
            return Response(
                NotificacionReadSerializer(notificacion).data,
                status=status.HTTP_201_CREATED,
            )
        except (PyMongoError, ValueError, KeyError):
            logger.exception('Error al crear notificación.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al crear notificación.')
            return _error_servidor()


class NotificacionDetailView(APIView):
    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsPassengerOrAdministrator()]
        return [IsAppAdministrator()]

    def _notificacion_id(self, notificacion_id):
        if not ObjectId.is_valid(notificacion_id):
            return None, Response(
                {'detail': 'Identificador inválido.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return ObjectId(notificacion_id), None

    @extend_schema(
        operation_id='notificaciones_obtener',
        summary='Obtener notificación',
        responses={
            200: NotificacionReadSerializer,
            400: OpenApiResponse(description='Identificador mal formado.'),
            404: ERROR_404,
            500: ERROR_500,
        },
    )
    def get(self, request, notificacion_id):
        object_id, error = self._notificacion_id(notificacion_id)
        if error is not None:
            return error
        try:
            query = {'_id': object_id}
            if not is_app_administrator(request.user):
                query['destinatarios.id_pasajero'] = str(request.user.pk)
            notificacion = get_mongo_db().notificaciones.find_one(query)
            if notificacion is None:
                return _error_no_encontrada()
            return Response(NotificacionReadSerializer(
                _documento_para_usuario(notificacion, request.user),
            ).data)
        except (PyMongoError, ValueError):
            logger.exception('Error al obtener notificación.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al obtener notificación.')
            return _error_servidor()

    @extend_schema(
        operation_id='notificaciones_reemplazar',
        summary='Reemplazar notificación',
        request=NotificacionWriteSerializer,
        responses={
            200: NotificacionReadSerializer,
            400: ERROR_400,
            404: ERROR_404,
            500: ERROR_500,
        },
    )
    def put(self, request, notificacion_id):
        return self._actualizar(request, notificacion_id, partial=False)

    @extend_schema(
        operation_id='notificaciones_actualizar_parcial',
        summary='Actualizar parcialmente notificación',
        request=NotificacionWriteSerializer,
        responses={
            200: NotificacionReadSerializer,
            400: ERROR_400,
            404: ERROR_404,
            500: ERROR_500,
        },
    )
    def patch(self, request, notificacion_id):
        return self._actualizar(request, notificacion_id, partial=True)

    def _actualizar(self, request, notificacion_id, partial):
        object_id, error = self._notificacion_id(notificacion_id)
        if error is not None:
            return error
        serializer = NotificacionWriteSerializer(data=request.data, partial=partial)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        try:
            db = get_mongo_db()
            collection = db.notificaciones
            notificacion = collection.find_one({'_id': object_id})
            if notificacion is None:
                return _error_no_encontrada()

            values = dict(serializer.validated_data)
            updates = {}
            for field in ('titulo', 'cuerpo'):
                if field in values:
                    updates[field] = values[field]
            if 'audiencia' in values:
                passenger_ids, error = _destinatarios_para_audiencia(
                    db,
                    values['audiencia'],
                )
                if error is not None:
                    return error
                if not passenger_ids:
                    return Response(
                        {'audiencia': ['No hay pasajeros con reservas confirmadas para esta audiencia.']},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                updates['audiencia'] = {
                    key: value.isoformat() if hasattr(value, 'isoformat') else value
                    for key, value in values['audiencia'].items()
                }
                updates['destinatarios'] = [
                    {'id_pasajero': str(passenger_id), 'leido': False}
                    for passenger_id in passenger_ids
                ]
            elif 'destinatarios' in values:
                error = _validar_destinatarios(values)
                if error is not None:
                    return error
                updates['destinatarios'] = values['destinatarios']
                updates['audiencia'] = None
            elif not partial:
                updates.update({'destinatarios': [], 'audiencia': None})

            collection.update_one({'_id': object_id}, {'$set': updates})
            actualizado = collection.find_one({'_id': object_id})
            return Response(NotificacionReadSerializer(actualizado).data)
        except (PyMongoError, ValueError, KeyError):
            logger.exception('Error al actualizar notificación.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al actualizar notificación.')
            return _error_servidor()

    @extend_schema(
        operation_id='notificaciones_eliminar',
        summary='Eliminar notificación',
        responses={
            204: OpenApiResponse(description='Notificación eliminada.'),
            400: OpenApiResponse(description='Identificador mal formado.'),
            404: ERROR_404,
            500: ERROR_500,
        },
    )
    def delete(self, request, notificacion_id):
        object_id, error = self._notificacion_id(notificacion_id)
        if error is not None:
            return error
        try:
            result = get_mongo_db().notificaciones.delete_one({'_id': object_id})
            if result.deleted_count == 0:
                return _error_no_encontrada()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except (PyMongoError, ValueError):
            logger.exception('Error al eliminar notificación.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al eliminar notificación.')
            return _error_servidor()


class NotificacionReadView(APIView):
    permission_classes = [IsPassengerOrAdministrator]

    @extend_schema(
        operation_id='notificaciones_marcar_leida',
        summary='Marcar como leída la notificación del pasajero autenticado',
        responses={
            204: OpenApiResponse(description='Notificación marcada como leída.'),
            400: OpenApiResponse(description='Identificador mal formado.'),
            404: ERROR_404,
            500: ERROR_500,
        },
    )
    def post(self, request, notificacion_id):
        if is_app_administrator(request.user):
            return Response(
                {'detail': 'Esta acción está disponible solo para pasajeros.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not ObjectId.is_valid(notificacion_id):
            return Response(
                {'detail': 'Identificador inválido.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            result = get_mongo_db().notificaciones.update_one(
                {
                    '_id': ObjectId(notificacion_id),
                    'destinatarios.id_pasajero': str(request.user.pk),
                },
                {'$set': {'destinatarios.$.leido': True}},
            )
            if result.matched_count == 0:
                return _error_no_encontrada()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except PyMongoError:
            logger.exception('Error al marcar notificación como leída.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al marcar notificación como leída.')
            return _error_servidor()


class NotificacionUnreadCountView(APIView):
    permission_classes = [IsPassengerOrAdministrator]

    @extend_schema(
        operation_id='notificaciones_contar_no_leidas',
        summary='Contar notificaciones sin leer del pasajero autenticado',
        responses={
            200: OpenApiResponse(description='Cantidad de notificaciones sin leer.'),
            403: OpenApiResponse(description='Acción disponible solo para pasajeros.'),
            500: ERROR_500,
        },
    )
    def get(self, request):
        if is_app_administrator(request.user):
            return Response(
                {'detail': 'Esta acción está disponible solo para pasajeros.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            count = get_mongo_db().notificaciones.count_documents({
                'destinatarios': {
                    '$elemMatch': {
                        'id_pasajero': str(request.user.pk),
                        'leido': False,
                    },
                },
            })
            return Response({'sin_leer': count})
        except PyMongoError:
            logger.exception('Error al contar notificaciones sin leer.')
            return _error_servidor()
        except Exception:
            logger.exception('Error inesperado al contar notificaciones sin leer.')
            return _error_servidor()
