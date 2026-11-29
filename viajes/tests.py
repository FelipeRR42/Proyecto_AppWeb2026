from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from bson import ObjectId
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from pymongo.errors import PyMongoError
from rest_framework.test import APIClient

from .cloudinary_service import CloudinaryConfigError, delete_trip_image, upload_trip_image
from .serializers import ViajeReadSerializer


class ViajeApiTests(SimpleTestCase):
	def setUp(self):
		self.client = APIClient()
		self.account_id = 42
		self.viaje_id = ObjectId()
		self.admin_id = ObjectId()
		self.vehiculo_id = ObjectId()
		self.administrador = {
			'_id': self.admin_id,
			'nombre_completo': 'Administradora',
			'rol': 'administrador',
		}
		self.vehiculo = {
			'_id': self.vehiculo_id,
			'patente': 'ABC123',
			'capacidad_maxima': 2,
		}
		self.viaje = {
			'_id': self.viaje_id,
			'titulo': 'Concierto',
			'artista': 'Banda',
			'recinto': 'Estadio',
			'descripcion': 'Viaje al concierto',
			'origen': 'Ciudad A',
			'destino': 'Ciudad B',
			'fecha_salida': datetime(2026, 12, 10, 15, tzinfo=timezone.utc),
			'fecha_evento': datetime(2026, 12, 10, 20, tzinfo=timezone.utc),
			'fecha_retorno': datetime(2026, 12, 11, 1, tzinfo=timezone.utc),
			'precio_ida': 10000,
			'precio_ida_y_vuelta': 18000,
			'estado': 'programado',
			'administrador': {'id_admin': self.admin_id, 'nombre': 'Administradora'},
			'patente_vehiculo': self.vehiculo_id,
			'asientos': [
				{'num_asiento': 1, 'estado': 'disponible', 'bloqueado_hasta': None},
				{'num_asiento': 2, 'estado': 'disponible', 'bloqueado_hasta': None},
			],
		}
		self.database = MagicMock()
		self.collection = self.database.viajes

	def _payload(self):
		return {
			'titulo': 'Concierto',
			'artista': 'Banda',
			'recinto': 'Estadio',
			'descripcion': 'Viaje al concierto',
			'origen': 'Ciudad A',
			'destino': 'Ciudad B',
			'fecha_salida': '2026-12-10T15:00:00Z',
			'fecha_evento': '2026-12-10T20:00:00Z',
			'fecha_retorno': '2026-12-11T01:00:00Z',
			'precio_ida': 10000,
			'precio_ida_y_vuelta': 18000,
			'estado': 'programado',
			'administrador_id': str(self.admin_id),
			'patente_vehiculo': 'ABC123',
		}

	def _autenticar(self):
		self.client.force_authenticate(
			user=SimpleNamespace(
				pk=self.account_id,
				is_authenticated=True,
				perfil=SimpleNamespace(
					rol='administrador',
					nombre_completo='Administradora PostgreSQL',
				),
			),
		)

	@patch('viajes.views.get_mongo_db')
	def test_listar_viajes_devuelve_200(self, get_mongo_db):
		self.collection.find.return_value.sort.return_value = [self.viaje]
		get_mongo_db.return_value = self.database

		response = self.client.get('/api/viajes/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data[0]['id'], str(self.viaje_id))

	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_requiere_autenticacion(self, get_mongo_db):
		response = self.client.post('/api/viajes/', self._payload(), format='json')

		self.assertEqual(response.status_code, 401)
		get_mongo_db.assert_not_called()

	@patch('viajes.views.get_mongo_db')
	def test_pasajero_no_puede_crear_viaje(self, get_mongo_db):
		self.client.force_authenticate(user=SimpleNamespace(
			pk=self.account_id,
			is_authenticated=True,
			perfil=SimpleNamespace(
				rol='pasajero',
				nombre_completo='Pasajero de prueba',
			),
		))

		response = self.client.post('/api/viajes/', self._payload(), format='json')

		self.assertEqual(response.status_code, 403)
		get_mongo_db.assert_not_called()

	@patch('viajes.views.get_mongo_db')
	def test_filtros_de_busqueda_se_aplican_en_mongo(self, get_mongo_db):
		self.collection.find.return_value.sort.return_value = [self.viaje]
		get_mongo_db.return_value = self.database

		response = self.client.get(
			'/api/viajes/?proximos=true&fecha_desde=2026-12-10'
			'&origen=Ciudad%20A&artista=Banda&precio_minimo=9000'
			'&precio_maximo=12000&cupos_minimos=2&orden=precio_asc',
		)

		self.assertEqual(response.status_code, 200)
		query = self.collection.find.call_args.args[0]
		self.assertEqual(query['origen'], 'Ciudad A')
		self.assertEqual(query['artista'], 'Banda')
		self.assertEqual(query['precio_ida'], {'$gte': 9000, '$lte': 12000})
		conditions = query['$and']
		self.assertIn(
			{'estado': {'$in': ('programado', 'lleno')}},
			conditions,
		)
		event_date_filter = next(
			item['fecha_evento']
			for item in conditions
			if 'fecha_evento' in item
		)
		self.assertEqual(
			event_date_filter['$gte'],
			datetime(
				2026, 12, 10, 3, tzinfo=timezone.utc,
			),
		)
		seat_filter = next(item['$expr'] for item in conditions if '$expr' in item)
		self.assertEqual(seat_filter['$gte'][1], 2)
		self.assertEqual(
			seat_filter['$gte'][0]['$size']['$filter']['cond'],
			{'$eq': ['$$asiento.estado', 'disponible']},
		)
		self.collection.find.return_value.sort.assert_called_once_with(
			'precio_ida',
			1,
		)

	@patch('viajes.views.get_mongo_db')
	def test_filtros_invalidos_devuelven_400_sin_consultar_mongo(self, get_mongo_db):
		response = self.client.get(
			'/api/viajes/?precio_minimo=12000&precio_maximo=9000',
		)

		self.assertEqual(response.status_code, 400)
		self.assertIn('precio_maximo', response.data)
		get_mongo_db.assert_not_called()

	@patch('viajes.views.get_mongo_db')
	def test_fecha_y_orden_invalidos_devuelven_400(self, get_mongo_db):
		invalid_date = self.client.get('/api/viajes/?fecha_desde=10-12-2026')
		invalid_order = self.client.get('/api/viajes/?orden=aleatorio')

		self.assertEqual(invalid_date.status_code, 400)
		self.assertIn('fecha_desde', invalid_date.data)
		self.assertEqual(invalid_order.status_code, 400)
		self.assertIn('orden', invalid_order.data)
		get_mongo_db.assert_not_called()

	@patch('viajes.views.get_mongo_db')
	def test_listar_viajes_serializa_asientos_bloqueados_sin_id_interno(self, get_mongo_db):
		reserva_id = ObjectId()
		viaje = {
			**self.viaje,
			'asientos': [{
				'num_asiento': 1,
				'estado': 'bloqueado',
				'bloqueado_hasta': datetime(2026, 12, 10, 15, 5, tzinfo=timezone.utc),
				'reserva_id': reserva_id,
			}],
		}
		self.collection.find.return_value.sort.return_value = [viaje]
		get_mongo_db.return_value = self.database

		response = self.client.get('/api/viajes/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.data[0]['asientos'],
			[{
				'num_asiento': 1,
				'estado': 'bloqueado',
				'bloqueado_hasta': '2026-12-10T15:05:00Z',
			}],
		)
		self.assertNotIn(str(reserva_id), response.content.decode())

	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_guarda_referencias_y_asientos(self, get_mongo_db):
		self._autenticar()
		self.database.usuarios.find_one.return_value = self.administrador
		self.database.vehiculos.find_one.return_value = self.vehiculo
		self.collection.insert_one.return_value = SimpleNamespace(inserted_id=self.viaje_id)
		self.collection.find_one.return_value = self.viaje
		get_mongo_db.return_value = self.database

		response = self.client.post('/api/viajes/', self._payload(), format='json')

		self.assertEqual(response.status_code, 201)
		documento = self.collection.insert_one.call_args.args[0]
		self.assertEqual(
			documento['administrador']['id_admin'],
			str(self.account_id),
		)
		self.assertEqual(
			documento['administrador']['nombre'],
			'Administradora PostgreSQL',
		)
		self.assertEqual(documento['patente_vehiculo'], self.vehiculo_id)
		self.assertEqual(len(documento['asientos']), 2)

	@patch('viajes.views.upload_trip_image')
	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_acepta_imagen_y_cupos_limitados(self, get_mongo_db, upload_trip_image_mock):
		self._autenticar()
		self.database.vehiculos.find_one.return_value = self.vehiculo
		self.collection.insert_one.return_value = SimpleNamespace(inserted_id=self.viaje_id)
		self.collection.find_one.return_value = {
			**self.viaje,
			'imagen_promocional': 'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
			'imagen_promocional_public_id': 'viajes/poster',
		}
		upload_trip_image_mock.return_value = {
			'url': 'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
			'public_id': 'viajes/poster',
		}
		get_mongo_db.return_value = self.database
		payload = {
			**self._payload(),
			'cupos_disponibles': '1',
			'imagen_promocional': SimpleUploadedFile(
				'poster.png',
				b'\x89PNG\r\n\x1a\nimage-data',
				content_type='image/png',
			),
		}

		response = self.client.post('/api/viajes/', payload, format='multipart')

		documento = self.collection.insert_one.call_args.args[0]
		self.assertEqual(response.status_code, 201)
		self.assertEqual(len(documento['asientos']), 1)
		self.assertEqual(
			documento['imagen_promocional'],
			'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
		)
		self.assertEqual(documento['imagen_promocional_public_id'], 'viajes/poster')
		self.assertEqual(
			response.data['imagen_promocional'],
			'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
		)
		upload_trip_image_mock.assert_called_once()

	@patch('viajes.views.delete_trip_image')
	@patch('viajes.views.upload_trip_image')
	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_limpia_cloudinary_si_falla_insert(self, get_mongo_db, upload_mock, delete_mock):
		self._autenticar()
		self.database.vehiculos.find_one.return_value = self.vehiculo
		self.collection.insert_one.side_effect = PyMongoError('mongo down')
		upload_mock.return_value = {
			'url': 'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
			'public_id': 'viajes/poster',
		}
		get_mongo_db.return_value = self.database
		payload = {
			**self._payload(),
			'imagen_promocional': SimpleUploadedFile(
				'poster.png',
				b'\x89PNG\r\n\x1a\nimage-data',
				content_type='image/png',
			),
		}

		response = self.client.post('/api/viajes/', payload, format='multipart')

		self.assertEqual(response.status_code, 500)
		delete_mock.assert_called_once_with('viajes/poster')

	@patch('viajes.views.upload_trip_image')
	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_devuelve_503_si_falta_configurar_cloudinary(self, get_mongo_db, upload_mock):
		self._autenticar()
		self.database.vehiculos.find_one.return_value = self.vehiculo
		upload_mock.side_effect = CloudinaryConfigError('Configura CLOUDINARY_URL')
		get_mongo_db.return_value = self.database
		payload = {
			**self._payload(),
			'imagen_promocional': SimpleUploadedFile(
				'poster.png',
				b'\x89PNG\r\n\x1a\nimage-data',
				content_type='image/png',
			),
		}

		response = self.client.post('/api/viajes/', payload, format='multipart')

		self.assertEqual(response.status_code, 503)
		self.collection.insert_one.assert_not_called()

	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_rechaza_cupos_superiores_a_capacidad(self, get_mongo_db):
		self._autenticar()
		self.database.vehiculos.find_one.return_value = self.vehiculo
		get_mongo_db.return_value = self.database

		response = self.client.post(
			'/api/viajes/',
			{**self._payload(), 'cupos_disponibles': 3},
			format='json',
		)

		self.assertEqual(response.status_code, 400)
		self.assertIn('cupos_disponibles', response.data)
		self.collection.insert_one.assert_not_called()

	def test_imagen_promocional_valida_tipo_real_y_largo_maximo(self):
		invalid_image = SimpleUploadedFile(
			'poster.png',
			b'not-an-image',
			content_type='image/png',
		)
		oversized = SimpleUploadedFile(
			'poster.png',
			b'\x89PNG\r\n\x1a\n' + (b'x' * (5 * 1024 * 1024)),
			content_type='image/png',
		)
		base = self._payload()
		self._autenticar()
		invalid = self.client.post('/api/viajes/', {
			**base,
			'imagen_promocional': invalid_image,
		}, format='multipart')
		too_large = self.client.post('/api/viajes/', {
			**base,
			'imagen_promocional': oversized,
		}, format='multipart')
		self.assertEqual(invalid.status_code, 400)
		self.assertEqual(too_large.status_code, 400)

	@patch('viajes.views.get_mongo_db')
	def test_crear_viaje_rechaza_vehiculo_inexistente(self, get_mongo_db):
		self._autenticar()
		self.database.vehiculos.find_one.return_value = None
		get_mongo_db.return_value = self.database

		response = self.client.post('/api/viajes/', self._payload(), format='json')

		self.assertEqual(response.status_code, 404)
		self.collection.insert_one.assert_not_called()

	@patch('viajes.views.get_mongo_db')
	def test_consultar_viaje_devuelve_200_y_id_invalido_400(self, get_mongo_db):
		self.collection.find_one.return_value = self.viaje
		get_mongo_db.return_value = self.database

		response = self.client.get(f'/api/viajes/{self.viaje_id}/')
		invalid_response = self.client.get('/api/viajes/id-invalido/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(invalid_response.status_code, 400)

	@patch('viajes.views.get_mongo_db')
	def test_patch_actualiza_sin_perder_campos_existentes(self, get_mongo_db):
		self._autenticar()
		self.collection.find_one.side_effect = [self.viaje, self.viaje]
		self.database.vehiculos.find_one.side_effect = [self.vehiculo, self.vehiculo]
		self.database.usuarios.find_one.return_value = self.administrador
		get_mongo_db.return_value = self.database

		response = self.client.patch(
			f'/api/viajes/{self.viaje_id}/',
			{'titulo': 'Concierto actualizado'},
			format='json',
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(self.collection.update_one.call_args.args[1]['$set']['titulo'], 'Concierto actualizado')

	@patch('viajes.views.delete_trip_image')
	@patch('viajes.views.upload_trip_image')
	@patch('viajes.views.get_mongo_db')
	def test_patch_actualiza_imagen_y_elimina_anterior_en_cloudinary(self, get_mongo_db, upload_mock, delete_mock):
		self._autenticar()
		viaje_con_imagen = {
			**self.viaje,
			'imagen_promocional': 'https://res.cloudinary.com/demo/image/upload/v1/viajes/old.png',
			'imagen_promocional_public_id': 'viajes/old',
		}
		viaje_actualizado = {
			**self.viaje,
			'titulo': 'Concierto actualizado',
			'imagen_promocional': 'https://res.cloudinary.com/demo/image/upload/v2/viajes/new.png',
			'imagen_promocional_public_id': 'viajes/new',
		}
		self.collection.find_one.side_effect = [viaje_con_imagen, viaje_actualizado]
		self.database.vehiculos.find_one.side_effect = [self.vehiculo, self.vehiculo]
		upload_mock.return_value = {
			'url': 'https://res.cloudinary.com/demo/image/upload/v2/viajes/new.png',
			'public_id': 'viajes/new',
		}
		get_mongo_db.return_value = self.database

		response = self.client.patch(
			f'/api/viajes/{self.viaje_id}/',
			{
				'titulo': 'Concierto actualizado',
				'imagen_promocional': SimpleUploadedFile(
					'new.png',
					b'\x89PNG\r\n\x1a\nnew-image-data',
					content_type='image/png',
				),
			},
			format='multipart',
		)

		self.assertEqual(response.status_code, 200)
		update_doc = self.collection.update_one.call_args.args[1]['$set']
		self.assertEqual(update_doc['titulo'], 'Concierto actualizado')
		self.assertEqual(
			update_doc['imagen_promocional'],
			'https://res.cloudinary.com/demo/image/upload/v2/viajes/new.png',
		)
		self.assertEqual(update_doc['imagen_promocional_public_id'], 'viajes/new')
		delete_mock.assert_called_once_with('viajes/old')

	@patch('viajes.views.Usuario.objects.filter')
	@patch('viajes.views.get_mongo_db')
	def test_cancelar_viaje_marca_reembolso_y_notifica_pasajeros(self, get_mongo_db, filter_passengers):
		self._autenticar()
		self.collection.find_one.return_value = self.viaje
		self.collection.update_one.return_value = SimpleNamespace(matched_count=1)
		self.database.reservas.find.return_value = [{
			'_id': ObjectId(),
			'pasajero_titular': {'id_pasajero': 73},
		}]
		filter_passengers.return_value.values_list.return_value = [73]
		get_mongo_db.return_value = self.database

		response = self.client.delete(f'/api/viajes/{self.viaje_id}/')

		self.assertEqual(response.status_code, 204)
		self.collection.update_one.assert_called_once()
		self.collection.delete_one.assert_not_called()
		reservation_query, reservation_update = self.database.reservas.update_many.call_args.args
		self.assertEqual(reservation_query['estado'], 'confirmada')
		self.assertEqual(reservation_update['$set']['reembolso_prueba']['plazo_dias'], 15)
		notification_query, notification_update = self.database.notificaciones.update_one.call_args.args[:2]
		self.assertEqual(notification_query['cancelacion_viaje_id'], str(self.viaje_id))
		notification = notification_update['$setOnInsert']
		self.assertEqual(notification['destinatarios'], [{'id_pasajero': '73', 'leido': False}])
		self.assertIn('no procesa una devolución real en Transbank', notification['cuerpo'])

	@patch('viajes.views.Usuario.objects.filter')
	@patch('viajes.views.get_mongo_db')
	def test_cancelar_viaje_sin_compradores_devuelve_204_y_conserva_imagen(self, get_mongo_db, filter_passengers):
		self._autenticar()
		self.collection.find_one.return_value = {
			**self.viaje,
			'imagen_promocional': 'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
			'imagen_promocional_public_id': 'viajes/poster',
		}
		self.collection.update_one.return_value = SimpleNamespace(matched_count=1)
		self.database.reservas.find.return_value = []
		filter_passengers.return_value.values_list.return_value = []
		get_mongo_db.return_value = self.database

		response = self.client.delete(f'/api/viajes/{self.viaje_id}/')

		self.assertEqual(response.status_code, 204)
		self.collection.delete_one.assert_not_called()
		self.database.notificaciones.update_one.assert_not_called()

	def test_serializer_soporta_url_cloudinary_y_gridfs_heredado(self):
		legacy_id = ObjectId()
		cloud_data = ViajeReadSerializer({
			**self.viaje,
			'imagen_promocional': 'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
		}).data
		legacy_data = ViajeReadSerializer({
			**self.viaje,
			'imagen_promocional': legacy_id,
		}).data

		self.assertEqual(
			cloud_data['imagen_promocional'],
			'https://res.cloudinary.com/demo/image/upload/v1/viajes/poster.png',
		)
		self.assertEqual(
			legacy_data['imagen_promocional'],
			f'/api/viajes/imagenes/{legacy_id}/',
		)


class CloudinaryServiceTests(SimpleTestCase):
	@override_settings(
		CLOUDINARY_URL='cloudinary://123456:secret_abc@mi_cloud',
		CLOUDINARY_FOLDER='conciertos',
	)
	@patch('viajes.cloudinary_service.cloudinary.uploader.destroy')
	@patch('viajes.cloudinary_service.cloudinary.uploader.upload')
	def test_upload_y_delete_usan_credenciales_de_cloudinary_url(self, upload_mock, destroy_mock):
		upload_mock.return_value = {
			'secure_url': 'https://res.cloudinary.com/mi_cloud/image/upload/v1/conciertos/a.png',
			'public_id': 'conciertos/a',
		}
		image = SimpleUploadedFile('a.png', b'\x89PNG\r\n\x1a\ndata', content_type='image/png')

		result = upload_trip_image(image)
		delete_trip_image('conciertos/a')

		self.assertEqual(result, {
			'url': 'https://res.cloudinary.com/mi_cloud/image/upload/v1/conciertos/a.png',
			'public_id': 'conciertos/a',
		})
		upload_mock.assert_called_once_with(
			image,
			folder='conciertos',
			resource_type='image',
			cloud_name='mi_cloud',
			api_key='123456',
			api_secret='secret_abc',
		)
		destroy_mock.assert_called_once_with(
			'conciertos/a',
			resource_type='image',
			invalidate=True,
			cloud_name='mi_cloud',
			api_key='123456',
			api_secret='secret_abc',
		)

	@override_settings(
		CLOUDINARY_URL='',
		CLOUDINARY_CLOUD_NAME='',
		CLOUDINARY_API_KEY='',
		CLOUDINARY_API_SECRET='',
	)
	def test_upload_lanza_error_si_no_hay_credenciales(self):
		image = SimpleUploadedFile('a.png', b'\x89PNG\r\n\x1a\ndata', content_type='image/png')
		with self.assertRaises(CloudinaryConfigError):
			upload_trip_image(image)


class VehiculoApiTests(SimpleTestCase):
	def setUp(self):
		self.client = APIClient()
		self.client.force_authenticate(user=SimpleNamespace(
			pk=42,
			is_authenticated=True,
			perfil=SimpleNamespace(rol='administrador'),
		))
		self.vehiculo_id = ObjectId()
		self.vehiculo = {
			'_id': self.vehiculo_id,
			'patente': 'ABC123',
			'modelo': 'Bus urbano',
			'capacidad_maxima': 32,
		}
		self.database = MagicMock()
		self.collection = self.database.vehiculos

	def test_pasajero_no_puede_crear_vehiculo(self):
		self.client.force_authenticate(user=SimpleNamespace(
			pk=43,
			is_authenticated=True,
			perfil=SimpleNamespace(rol='pasajero'),
		))

		response = self.client.post('/api/vehiculos/', {
			'patente': 'ABC123',
			'modelo': 'Bus urbano',
			'capacidad_maxima': 32,
		}, format='json')

		self.assertEqual(response.status_code, 403)

	@patch('viajes.vehiculos_api.get_mongo_db')
	def test_listar_vehiculos_devuelve_200(self, get_mongo_db):
		self.collection.find.return_value.sort.return_value = [self.vehiculo]
		get_mongo_db.return_value = self.database

		response = self.client.get('/api/vehiculos/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data[0]['patente'], 'ABC123')

	@patch('viajes.vehiculos_api.get_mongo_db')
	def test_crear_vehiculo_devuelve_201(self, get_mongo_db):
		self.collection.find_one.side_effect = [None, self.vehiculo]
		self.collection.insert_one.return_value = SimpleNamespace(inserted_id=self.vehiculo_id)
		get_mongo_db.return_value = self.database

		response = self.client.post('/api/vehiculos/', {
			'patente': 'ABC123',
			'modelo': 'Bus urbano',
			'capacidad_maxima': 32,
		}, format='json')

		self.assertEqual(response.status_code, 201)
		self.assertEqual(self.collection.insert_one.call_args.args[0]['capacidad_maxima'], 32)

	@patch('viajes.vehiculos_api.get_mongo_db')
	def test_patente_duplicada_devuelve_409_y_capacidad_invalida_400(self, get_mongo_db):
		self.collection.find_one.return_value = self.vehiculo
		get_mongo_db.return_value = self.database

		duplicate_response = self.client.post('/api/vehiculos/', {
			'patente': 'ABC123',
			'modelo': 'Bus urbano',
			'capacidad_maxima': 32,
		}, format='json')
		invalid_response = self.client.post('/api/vehiculos/', {
			'patente': 'XYZ123',
			'modelo': 'Bus urbano',
			'capacidad_maxima': 0,
		}, format='json')

		self.assertEqual(duplicate_response.status_code, 409)
		self.assertEqual(invalid_response.status_code, 400)

	@patch('viajes.vehiculos_api.get_mongo_db')
	def test_consultar_actualizar_y_eliminar_vehiculo(self, get_mongo_db):
		self.collection.find_one.side_effect = [
			self.vehiculo,
			self.vehiculo,
			self.vehiculo,
			self.vehiculo,
		]
		self.collection.update_one.return_value = SimpleNamespace(modified_count=1)
		self.database.viajes.find_one.return_value = None
		self.collection.delete_one.return_value = SimpleNamespace(deleted_count=1)
		get_mongo_db.return_value = self.database

		get_response = self.client.get('/api/vehiculos/ABC123/')
		patch_response = self.client.patch(
			'/api/vehiculos/ABC123/',
			{'modelo': 'Bus actualizado'},
			format='json',
		)
		delete_response = self.client.delete('/api/vehiculos/ABC123/')

		self.assertEqual(get_response.status_code, 200)
		self.assertEqual(patch_response.status_code, 200)
		self.assertEqual(delete_response.status_code, 204)

	@patch('viajes.vehiculos_api.get_mongo_db')
	def test_no_elimina_vehiculo_asociado_a_viajes(self, get_mongo_db):
		self.collection.find_one.return_value = self.vehiculo
		self.database.viajes.find_one.return_value = {'_id': ObjectId()}
		get_mongo_db.return_value = self.database

		response = self.client.delete('/api/vehiculos/ABC123/')

		self.assertEqual(response.status_code, 409)
		self.collection.delete_one.assert_not_called()
