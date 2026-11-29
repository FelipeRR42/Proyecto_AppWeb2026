from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from bson import ObjectId
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient


@override_settings(
    WEBPAY_RETURN_URL='https://example.test/api/webpay/retorno/',
    WEBPAY_FRONTEND_URL='http://localhost:5173/viajes',
)
class WebpayApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.account_id = 42
        self.client.force_authenticate(user=SimpleNamespace(
            pk=self.account_id,
            is_authenticated=True,
            perfil=SimpleNamespace(rol='pasajero', nombre_completo='Pasajero de prueba'),
        ))
        self.reservation_id = ObjectId()
        self.trip_id = ObjectId()
        self.deadline = datetime.now(timezone.utc) + timedelta(minutes=4)
        self.reservation = {
            '_id': self.reservation_id,
            'estado': 'pendiente',
            'tipo_viaje': 'ida',
            'pasajero_titular': {'id_pasajero': str(self.account_id)},
            'viaje_reservado': {'id_viaje_reservado': self.trip_id},
            'asientos_reservados': [{'num_asiento': 1}],
            'bloqueado_hasta': self.deadline,
            'pagos': [],
        }
        self.reservas = MagicMock()
        self.viajes = MagicMock()
        self.db = SimpleNamespace(reservas=self.reservas, viajes=self.viajes)

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    @patch('reserva_de_asientos.webpay_views.get_webpay_transaction')
    def test_iniciar_pago_calcula_monto_en_backend(self, get_transaction, get_mongo_db):
        self.reservas.find_one.return_value = self.reservation
        self.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        self.viajes.find_one.return_value = {'_id': self.trip_id, 'precio_ida': 22000}
        get_transaction.return_value.create.return_value = {
            'token': 'token-integracion',
            'url': 'https://webpay3gint.transbank.cl/webpayserver/initTransaction',
        }
        get_mongo_db.return_value = self.db

        response = self.client.post(f'/api/reservas/{self.reservation_id}/pago/webpay/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['token'], 'token-integracion')
        create_args = get_transaction.return_value.create.call_args.args
        self.assertEqual(create_args[2], 22000)
        self.assertEqual(create_args[3], 'https://example.test/api/webpay/retorno/')
        payment_intent = self.reservas.update_one.call_args.args[1]['$set']['pago_webpay']
        self.assertEqual(payment_intent['estado'], 'iniciada')

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    def test_no_inicia_pago_para_reserva_de_otro_pasajero(self, get_mongo_db):
        self.reservas.find_one.return_value = {
            **self.reservation,
            'pasajero_titular': {'id_pasajero': '999'},
        }
        get_mongo_db.return_value = self.db

        response = self.client.post(f'/api/reservas/{self.reservation_id}/pago/webpay/')

        self.assertEqual(response.status_code, 404)
        self.viajes.find_one.assert_not_called()

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    @patch('reserva_de_asientos.webpay_views.get_webpay_transaction')
    def test_retorno_autorizado_confirma_reserva_y_ocupa_asiento(self, get_transaction, get_mongo_db):
        token = 'token-integracion'
        payment = {
            'token': token,
            'buy_order': 'orden-123',
            'session_id': 'sesion-123',
            'amount': 22000,
            'estado': 'iniciada',
        }
        self.reservas.find_one.return_value = {
            **self.reservation,
            'pago_webpay': payment,
        }
        self.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        self.viajes.update_one.return_value = SimpleNamespace(modified_count=1)
        get_transaction.return_value.commit.return_value = {
            'status': 'AUTHORIZED',
            'response_code': 0,
            'amount': 22000,
            'buy_order': 'orden-123',
            'session_id': 'sesion-123',
            'authorization_code': '123456',
            'payment_type_code': 'VN',
            'card_detail': {'card_number': '6623'},
        }
        get_mongo_db.return_value = self.db

        response = APIClient().get('/api/webpay/retorno/', {'token_ws': token})

        self.assertEqual(response.status_code, 302)
        self.assertIn('pago=aprobado', response['Location'])
        get_transaction.return_value.commit.assert_called_once_with(token)
        trip_query = self.viajes.update_one.call_args.args[0]
        self.assertEqual(trip_query['estado'], {'$in': ('programado', 'lleno')})
        self.assertEqual(self.viajes.update_one.call_args.args[1]['$set']['asientos.$[asiento].estado'], 'ocupado')
        reservation_update = self.reservas.update_one.call_args.args[1]
        self.assertEqual(reservation_update['$set']['estado'], 'confirmada')
        self.assertEqual(reservation_update['$push']['pagos']['estado'], 'completado')

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    @patch('reserva_de_asientos.webpay_views.get_webpay_transaction')
    def test_retorno_autorizado_no_confirma_viaje_cancelado(self, get_transaction, get_mongo_db):
        token = 'token-integracion'
        payment = {
            'token': token,
            'buy_order': 'orden-123',
            'session_id': 'sesion-123',
            'amount': 22000,
            'estado': 'iniciada',
        }
        self.reservas.find_one.return_value = {
            **self.reservation,
            'pago_webpay': payment,
        }
        self.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        self.viajes.update_one.return_value = SimpleNamespace(modified_count=0)
        get_transaction.return_value.commit.return_value = {
            'status': 'AUTHORIZED',
            'response_code': 0,
            'amount': 22000,
            'buy_order': 'orden-123',
            'session_id': 'sesion-123',
        }
        get_mongo_db.return_value = self.db

        response = APIClient().get('/api/webpay/retorno/', {'token_ws': token})

        self.assertIn('pago=vencido', response['Location'])
        get_transaction.return_value.refund.assert_called_once_with(token, 22000)
        reservation_updates = [call.args[1] for call in self.reservas.update_one.call_args_list]
        self.assertNotIn(
            'confirmada',
            [update.get('$set', {}).get('estado') for update in reservation_updates],
        )

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    @patch('reserva_de_asientos.webpay_views.get_webpay_transaction')
    def test_retorno_rechazado_no_confirma_reserva(self, get_transaction, get_mongo_db):
        token = 'token-integracion'
        self.reservas.find_one.return_value = {
            **self.reservation,
            'pago_webpay': {
                'token': token,
                'buy_order': 'orden-123',
                'session_id': 'sesion-123',
                'amount': 22000,
                'estado': 'iniciada',
            },
        }
        self.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        get_transaction.return_value.commit.return_value = {
            'status': 'FAILED',
            'response_code': -1,
            'amount': 22000,
            'buy_order': 'orden-123',
            'session_id': 'sesion-123',
        }
        get_mongo_db.return_value = self.db

        response = APIClient().get('/api/webpay/retorno/', {'token_ws': token})

        self.assertIn('pago=rechazado', response['Location'])
        self.assertEqual(self.reservas.update_one.call_args.args[1]['$set']['pago_webpay.estado'], 'rechazado')
        self.viajes.update_one.assert_not_called()

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    @patch('reserva_de_asientos.webpay_views.get_webpay_transaction')
    def test_autorizacion_con_monto_distinto_intenta_reembolso(self, get_transaction, get_mongo_db):
        token = 'token-integracion'
        self.reservas.find_one.return_value = {
            **self.reservation,
            'pago_webpay': {
                'token': token,
                'buy_order': 'orden-123',
                'session_id': 'sesion-123',
                'amount': 22000,
                'estado': 'iniciada',
            },
        }
        self.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        get_transaction.return_value.commit.return_value = {
            'status': 'AUTHORIZED',
            'response_code': 0,
            'amount': 33000,
            'buy_order': 'orden-123',
            'session_id': 'sesion-123',
        }
        get_mongo_db.return_value = self.db

        response = APIClient().get('/api/webpay/retorno/', {'token_ws': token})

        self.assertIn('pago=error', response['Location'])
        get_transaction.return_value.refund.assert_called_once_with(token, 33000)
        self.viajes.update_one.assert_not_called()
        self.assertEqual(
            self.reservas.update_one.call_args.args[1]['$set']['pago_webpay.estado'],
            'reembolsada_inconsistente',
        )

    @patch('reserva_de_asientos.webpay_views.get_mongo_db')
    @patch('reserva_de_asientos.webpay_views.get_webpay_transaction')
    def test_cancelacion_webpay_no_confirma_ni_cobra(self, get_transaction, get_mongo_db):
        token = 'token-integracion'
        self.reservas.find_one.return_value = {
            **self.reservation,
            'pago_webpay': {
                'token': token,
                'buy_order': 'orden-123',
                'session_id': 'sesion-123',
                'amount': 22000,
                'estado': 'iniciada',
            },
        }
        self.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        get_mongo_db.return_value = self.db

        response = APIClient().post('/api/webpay/retorno/', {
            'TBK_TOKEN': token,
            'TBK_ORDEN_COMPRA': 'orden-123',
            'TBK_ID_SESION': 'sesion-123',
        })

        self.assertIn('pago=cancelado', response['Location'])
        get_transaction.assert_not_called()
        self.assertEqual(self.reservas.update_one.call_args.args[1]['$set']['pago_webpay.estado'], 'cancelada')


class MongoDatetimeConfigurationTests(SimpleTestCase):
    def test_mongo_client_returns_timezone_aware_datetimes(self):
        from config import mongo

        with patch.object(mongo, '_mongo_client', None):
            with patch.object(mongo, 'MongoClient') as mongo_client:
                with override_settings(MONGO_URI='mongodb://localhost/test'):
                    mongo.get_mongo_client()

        self.assertTrue(mongo_client.call_args.kwargs['tz_aware'])