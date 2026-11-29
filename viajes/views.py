import logging
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, OpenApiTypes, extend_schema
from gridfs import GridFS
from gridfs.errors import NoFile
from pymongo.errors import PyMongoError
from django.http import HttpResponse
from rest_framework import status
from rest_framework.permissions import AllowAny, SAFE_METHODS
from rest_framework.response import Response
from rest_framework.views import APIView

from config.mongo import get_mongo_db
from reserva_de_asientos.services import liberar_bloqueos_vencidos
from usuarios.models import Usuario
from usuarios.permissions import IsAppAdministrator
from .cloudinary_service import CloudinaryConfigError, delete_trip_image, upload_trip_image
from .serializers import ViajeQuerySerializer, ViajeReadSerializer, ViajeWriteSerializer


logger = logging.getLogger(__name__)
ERROR_400 = OpenApiResponse(description='Solicitud inválida o identificador mal formado.')
ERROR_404 = OpenApiResponse(description='Viaje, administrador o vehículo no encontrado.')
ERROR_409 = OpenApiResponse(description='El viaje ya finalizó o no se puede cancelar.')
ERROR_500 = OpenApiResponse(description='Error interno o conexión con MongoDB no disponible.')


def _viajes_collection():
	return get_mongo_db().viajes


def _error_servidor():
	return Response(
		{'detail': 'Error interno al procesar la solicitud.'},
		status=status.HTTP_500_INTERNAL_SERVER_ERROR,
	)


def _cleanup_cloudinary_image(public_id):
	if not public_id:
		return
	try:
		delete_trip_image(public_id)
	except Exception:
		logger.exception('No se pudo eliminar la imagen promocional en Cloudinary.')


def _cleanup_previous_trip_image(db, viaje):
	public_id = viaje.get('imagen_promocional_public_id')
	if public_id:
		_cleanup_cloudinary_image(public_id)
		return
	legacy_image_id = viaje.get('imagen_promocional')
	if isinstance(legacy_image_id, ObjectId):
		try:
			GridFS(db).delete(legacy_image_id)
		except PyMongoError:
			logger.exception('No se pudo limpiar una imagen heredada en GridFS.')


def _crear_documento(values, administrador, vehiculo, asientos=None):
	return {
		'titulo': values['titulo'],
		'artista': values['artista'],
		'recinto': values['recinto'],
		'descripcion': values['descripcion'],
		'origen': values['origen'],
		'destino': values['destino'],
		'direccion_destino': values.get('direccion_destino', values['destino']),
		'fecha_evento': values['fecha_evento'],
		'fecha_salida': values['fecha_salida'],
		'fecha_retorno': values['fecha_retorno'],
		'precio_ida': values['precio_ida'],
		'precio_ida_y_vuelta': values['precio_ida_y_vuelta'],
		'estado': values['estado'],
		'administrador': administrador,
		'patente_vehiculo': vehiculo['_id'],
		'asientos': asientos if asientos is not None else [
			{'num_asiento': number, 'estado': 'disponible', 'bloqueado_hasta': None}
			for number in range(1, values.get('cupos_disponibles', vehiculo['capacidad_maxima']) + 1)
		],
	}


def _resolver_referencias(db, values):
	vehiculo = db.vehiculos.find_one({'patente': values.pop('patente_vehiculo')})
	if vehiculo is None:
		return None, Response({'detail': 'Vehículo no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
	return vehiculo, None


def _construir_consulta_viajes(filters):
	query = {}
	conditions = []

	for field in ('estado', 'origen', 'destino', 'artista'):
		value = filters.get(field)
		if value:
			query[field] = value

	if filters.get('proximos'):
		conditions.extend((
			{'estado': {'$in': ('programado', 'lleno')}},
			{'fecha_salida': {'$gte': datetime.now(timezone.utc)}},
		))

	if filters.get('fecha_desde'):
		local_start = datetime.combine(
			filters['fecha_desde'],
			time.min,
			tzinfo=ZoneInfo('America/Santiago'),
		)
		conditions.append({
			'fecha_evento': {'$gte': local_start.astimezone(timezone.utc)},
		})

	price_range = {}
	if filters.get('precio_minimo') is not None:
		price_range['$gte'] = filters['precio_minimo']
	if filters.get('precio_maximo') is not None:
		price_range['$lte'] = filters['precio_maximo']
	if price_range:
		query['precio_ida'] = price_range

	minimum_seats = filters.get('cupos_minimos')
	if minimum_seats is not None:
		conditions.append({
			'$expr': {
				'$gte': [
					{
						'$size': {
							'$filter': {
								'input': {'$ifNull': ['$asientos', []]},
								'as': 'asiento',
								'cond': {'$eq': ['$$asiento.estado', 'disponible']},
							},
						},
					},
					minimum_seats,
				],
			},
		})

	if filters.get('estado'):
		conditions.append({'estado': filters['estado']})
	if conditions:
		query['$and'] = conditions

	ordering = {
		'precio_asc': ('precio_ida', 1),
		'precio_desc': ('precio_ida', -1),
	}
	return query, ordering.get(filters.get('orden'), ('fecha_salida', 1))


class PublicReadAPIView(APIView):
	def get_permissions(self):
		if self.request.method in SAFE_METHODS:
			return [AllowAny()]
		return [IsAppAdministrator()]


class ViajeListCreateView(PublicReadAPIView):
	@extend_schema(
		operation_id='viajes_listar',
		summary='Listar viajes',
		parameters=[
			OpenApiParameter('estado', OpenApiTypes.STR, OpenApiParameter.QUERY),
			OpenApiParameter('origen', OpenApiTypes.STR, OpenApiParameter.QUERY),
			OpenApiParameter('destino', OpenApiTypes.STR, OpenApiParameter.QUERY),
			OpenApiParameter('artista', OpenApiTypes.STR, OpenApiParameter.QUERY),
			OpenApiParameter('fecha_desde', OpenApiTypes.DATE, OpenApiParameter.QUERY),
			OpenApiParameter('precio_minimo', OpenApiTypes.INT, OpenApiParameter.QUERY),
			OpenApiParameter('precio_maximo', OpenApiTypes.INT, OpenApiParameter.QUERY),
			OpenApiParameter('cupos_minimos', OpenApiTypes.INT, OpenApiParameter.QUERY),
			OpenApiParameter(
				'orden',
				OpenApiTypes.STR,
				OpenApiParameter.QUERY,
				enum=('fecha', 'precio_asc', 'precio_desc'),
			),
			OpenApiParameter('proximos', OpenApiTypes.BOOL, OpenApiParameter.QUERY),
		],
		responses={
			200: ViajeReadSerializer(many=True),
			400: ERROR_400,
			500: ERROR_500,
		},
	)
	def get(self, request):
		query_data = request.query_params.copy()
		for key in tuple(query_data):
			if not query_data[key]:
				query_data.pop(key)
		query_serializer = ViajeQuerySerializer(data=query_data)
		if not query_serializer.is_valid():
			return Response(
				query_serializer.errors,
				status=status.HTTP_400_BAD_REQUEST,
			)

		try:
			db = get_mongo_db()
			liberar_bloqueos_vencidos(db)
			query, ordering = _construir_consulta_viajes(
				query_serializer.validated_data,
			)
			viajes = list(db.viajes.find(query).sort(*ordering))
			return Response(ViajeReadSerializer(viajes, many=True).data)
		except Exception:
			return _error_servidor()

	@extend_schema(
		operation_id='viajes_crear',
		summary='Crear viaje',
		request=ViajeWriteSerializer,
		responses={201: ViajeReadSerializer, 400: ERROR_400, 404: ERROR_404, 500: ERROR_500},
	)
	def post(self, request):
		serializer = ViajeWriteSerializer(data=request.data)
		if not serializer.is_valid():
			return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
		uploaded_public_id = None
		try:
			db = get_mongo_db()
			values = dict(serializer.validated_data)
			values.pop('administrador_id', None)
			image = values.pop('imagen_promocional', None)
			vehiculo, error = _resolver_referencias(db, values)
			if error:
				return error
			cupos = values.get('cupos_disponibles', vehiculo['capacidad_maxima'])
			if cupos > vehiculo['capacidad_maxima']:
				return Response(
					{'cupos_disponibles': ['No puede superar la capacidad del vehículo.']},
					status=status.HTTP_400_BAD_REQUEST,
				)
			profile = request.user.perfil
			administrador = {
				'id_admin': str(request.user.pk),
				'nombre': profile.nombre_completo,
			}
			documento = _crear_documento(values, administrador, vehiculo)
			if image is not None:
				uploaded = upload_trip_image(image)
				uploaded_public_id = uploaded['public_id']
				documento['imagen_promocional'] = uploaded['url']
				documento['imagen_promocional_public_id'] = uploaded_public_id
			result = db.viajes.insert_one(documento)
			uploaded_public_id = None
			viaje = db.viajes.find_one({'_id': result.inserted_id})
			return Response(ViajeReadSerializer(viaje).data, status=status.HTTP_201_CREATED)
		except CloudinaryConfigError as exc:
			return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
		except (PyMongoError, ValueError, KeyError):
			_cleanup_cloudinary_image(uploaded_public_id)
			return _error_servidor()
		except Exception:
			_cleanup_cloudinary_image(uploaded_public_id)
			logger.exception('Error inesperado al crear viaje.')
			return _error_servidor()


class ViajeDetailView(PublicReadAPIView):
	@extend_schema(
		operation_id='viajes_obtener',
		summary='Obtener viaje',
		responses={200: ViajeReadSerializer, 400: ERROR_400, 404: ERROR_404, 500: ERROR_500},
	)
	def get(self, request, viaje_id):
		if not ObjectId.is_valid(viaje_id):
			return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
		try:
			db = get_mongo_db()
			object_id = ObjectId(viaje_id)
			liberar_bloqueos_vencidos(db, viaje_id=object_id)
			viaje = db.viajes.find_one({'_id': object_id})
			if viaje is None:
				return Response({'detail': 'Viaje no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
			return Response(ViajeReadSerializer(viaje).data)
		except Exception:
			return _error_servidor()

	@extend_schema(
		operation_id='viajes_actualizar',
		summary='Actualizar viaje',
		request=ViajeWriteSerializer,
		responses={200: ViajeReadSerializer, 400: ERROR_400, 404: ERROR_404, 500: ERROR_500},
	)
	def put(self, request, viaje_id):
		return self._actualizar(request, viaje_id, partial=False)

	@extend_schema(
		operation_id='viajes_actualizar_parcial',
		summary='Actualizar parcialmente viaje',
		request=ViajeWriteSerializer,
		responses={200: ViajeReadSerializer, 400: ERROR_400, 404: ERROR_404, 500: ERROR_500},
	)
	def patch(self, request, viaje_id):
		return self._actualizar(request, viaje_id, partial=True)

	def _actualizar(self, request, viaje_id, partial):
		if not ObjectId.is_valid(viaje_id):
			return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
		object_id = ObjectId(viaje_id)
		uploaded_public_id = None
		try:
			db = get_mongo_db()
			collection = db.viajes
			viaje_actual = collection.find_one({'_id': object_id})
			if viaje_actual is None:
				return Response({'detail': 'Viaje no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
			vehiculo_actual = db.vehiculos.find_one({'_id': viaje_actual['patente_vehiculo']})
			if vehiculo_actual is None:
				return Response({'detail': 'Vehículo asociado no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
			payload = request.data
			if partial:
				payload = {
					'titulo': viaje_actual['titulo'],
					'artista': viaje_actual['artista'],
					'recinto': viaje_actual['recinto'],
					'descripcion': viaje_actual['descripcion'],
					'origen': viaje_actual['origen'],
					'destino': viaje_actual['destino'],
					'direccion_destino': viaje_actual.get('direccion_destino', viaje_actual['destino']),
					'fecha_evento': viaje_actual['fecha_evento'],
					'fecha_salida': viaje_actual['fecha_salida'],
					'fecha_retorno': viaje_actual['fecha_retorno'],
					'precio_ida': viaje_actual['precio_ida'],
					'precio_ida_y_vuelta': viaje_actual['precio_ida_y_vuelta'],
					'estado': viaje_actual['estado'],
					'administrador_id': str(viaje_actual['administrador']['id_admin']),
					'patente_vehiculo': vehiculo_actual['patente'],
				}
				incoming = request.data.dict() if hasattr(request.data, 'dict') else request.data
				payload.update(incoming)
			serializer = ViajeWriteSerializer(data=payload)
			if not serializer.is_valid():
				return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
			values = dict(serializer.validated_data)
			values.pop('administrador_id', None)
			image = values.pop('imagen_promocional', None)
			values.pop('cupos_disponibles', None)
			vehiculo, error = _resolver_referencias(db, values)
			if error:
				return error
			administrador = viaje_actual.get('administrador') or {
				'id_admin': str(request.user.pk),
				'nombre': request.user.perfil.nombre_completo,
			}
			documento = _crear_documento(values, administrador, vehiculo, viaje_actual.get('asientos', []))
			if image is not None:
				uploaded = upload_trip_image(image)
				uploaded_public_id = uploaded['public_id']
				documento['imagen_promocional'] = uploaded['url']
				documento['imagen_promocional_public_id'] = uploaded_public_id
			collection.update_one({'_id': object_id}, {'$set': documento})
			uploaded_public_id = None
			if image is not None:
				_cleanup_previous_trip_image(db, viaje_actual)
			viaje = collection.find_one({'_id': object_id})
			return Response(ViajeReadSerializer(viaje).data)
		except CloudinaryConfigError as exc:
			return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
		except (PyMongoError, ValueError, KeyError):
			_cleanup_cloudinary_image(uploaded_public_id)
			return _error_servidor()
		except Exception:
			_cleanup_cloudinary_image(uploaded_public_id)
			logger.exception('Error inesperado al actualizar viaje.')
			return _error_servidor()

	@extend_schema(
		operation_id='viajes_eliminar',
		summary='Eliminar viaje',
		responses={204: OpenApiResponse(description='Viaje eliminado.'), 400: ERROR_400, 404: ERROR_404, 409: ERROR_409, 500: ERROR_500},
	)
	def delete(self, request, viaje_id):
		if not ObjectId.is_valid(viaje_id):
			return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
		try:
			db = get_mongo_db()
			object_id = ObjectId(viaje_id)
			viaje = db.viajes.find_one({'_id': object_id})
			if viaje is None:
				return Response({'detail': 'Viaje no encontrado.'}, status=status.HTTP_404_NOT_FOUND)
			if viaje.get('estado') not in ('programado', 'lleno', 'cancelado'):
				return Response(
					{'detail': 'Solo se pueden cancelar viajes programados o llenos.'},
					status=status.HTTP_409_CONFLICT,
				)
			cancelled_at = viaje.get('cancelado_en') or datetime.now(timezone.utc)
			if viaje.get('estado') != 'cancelado':
				result = db.viajes.update_one(
					{'_id': object_id, 'estado': {'$in': ('programado', 'lleno')}},
					{'$set': {
						'estado': 'cancelado',
						'cancelado_en': cancelled_at,
						'cancelado_por': str(request.user.pk),
					}},
				)
				if result.matched_count == 0:
					return Response(
						{'detail': 'El viaje ya no se encuentra disponible para cancelar.'},
						status=status.HTTP_409_CONFLICT,
					)

			fecha_estimada = cancelled_at + timedelta(days=15)
			query_reservas = {
				'viaje_reservado.id_viaje_reservado': object_id,
				'estado': 'confirmada',
			}
			reservas_confirmadas = list(db.reservas.find(query_reservas))
			db.reservas.update_many(
				query_reservas,
				{'$set': {'reembolso_prueba': {
					'estado': 'pendiente',
					'plazo_dias': 15,
					'fecha_estimada': fecha_estimada,
				}}},
			)
			pasajero_ids = {
				reserva.get('pasajero_titular', {}).get('id_pasajero')
				for reserva in reservas_confirmadas
				if reserva.get('pasajero_titular', {}).get('id_pasajero') is not None
			}
			pasajeros_activos = Usuario.objects.filter(
				cuenta_id__in=pasajero_ids,
				rol=Usuario.Rol.PASAJERO,
				cuenta__is_active=True,
			).values_list('cuenta_id', flat=True)
			destinatarios = [
				{'id_pasajero': str(pasajero_id), 'leido': False}
				for pasajero_id in pasajeros_activos
			]
			if destinatarios:
				perfil = request.user.perfil
				fecha_texto = fecha_estimada.strftime('%d/%m/%Y')
				db.notificaciones.update_one(
					{'cancelacion_viaje_id': str(object_id)},
					{'$setOnInsert': {
						'cancelacion_viaje_id': str(object_id),
						'titulo': f"Viaje cancelado: {viaje.get('artista', viaje['titulo'])}",
						'cuerpo': (
							f"El viaje para {viaje.get('artista', viaje['titulo'])} fue cancelado. "
							f"El reembolso de prueba por el monto pagado quedará pendiente y "
							f"se estima dentro de 15 días, hasta el {fecha_texto}. "
							"Esta simulación no procesa una devolución real en Transbank."
						),
						'fecha_creacion': datetime.now(timezone.utc),
						'audiencia': {
							'tipo': 'cancelacion_viaje',
							'id_viaje': str(object_id),
						},
						'administrador': {
							'id_admin': str(request.user.pk),
							'nombre': perfil.nombre_completo,
						},
						'destinatarios': destinatarios,
					}},
					upsert=True,
				)
			return Response(status=status.HTTP_204_NO_CONTENT)
		except Exception:
			logger.exception('Error inesperado al cancelar viaje.')
			return _error_servidor()


class ViajeImageView(APIView):
	permission_classes = [AllowAny]

	def get(self, request, image_id):
		if not ObjectId.is_valid(image_id):
			return Response({'detail': 'Identificador inválido.'}, status=status.HTTP_400_BAD_REQUEST)
		try:
			file = GridFS(get_mongo_db()).get(ObjectId(image_id))
			response = HttpResponse(file.read(), content_type=file.content_type or 'application/octet-stream')
			response['Cache-Control'] = 'public, max-age=86400'
			response['X-Content-Type-Options'] = 'nosniff'
			return response
		except NoFile:
			return Response({'detail': 'Imagen no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
		except PyMongoError:
			logger.exception('No se pudo consultar la imagen promocional del viaje.')
			return _error_servidor()
		except Exception:
			logger.exception('Error inesperado al consultar la imagen promocional del viaje.')
			return _error_servidor()
