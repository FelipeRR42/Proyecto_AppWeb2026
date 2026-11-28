import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from bson import ObjectId
from django.test import SimpleTestCase, override_settings

from reserva_de_asientos.payment_services import (
    PaymentFlowError,
    _initiate_refund,
    cancel_trip_and_process_reservations,
    confirm_payment,
    handle_refund_notification,
    request_passenger_refund,
    start_payment,
)
from reserva_de_asientos.payments import GatewayResult, MockPaymentGateway


class PaymentServiceTests(SimpleTestCase):
    def setUp(self):
        self.reservation_id = ObjectId()
        self.trip_id = ObjectId()
        self.payment = {
            'id_pago': 'payment-1',
            'idempotency_key': 'payment-key-1',
            'estado': 'completado',
            'monto': 20000,
            'moneda': 'CLP',
            'proveedor': 'pasarela',
            'provider_reference': 'provider-ref-1',
        }
        self.reservation = {
            '_id': self.reservation_id,
            'estado': 'confirmada',
            'pago_id': self.payment['id_pago'],
            'viaje_reservado': {'id_viaje_reservado': self.trip_id},
            'asientos_reservados': [{'num_asiento': 1}],
            'pagos': [self.payment],
        }
        self.db = SimpleNamespace(
            reservas=MagicMock(),
            viajes=MagicMock(),
        )

    @override_settings(PAYMENT_REFUND_CUTOFF_HOURS=4)
    def test_refund_rejects_request_inside_four_hour_cutoff(self):
        now = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
        self.db.viajes.find_one.return_value = {
            '_id': self.trip_id,
            'fecha_salida': (now + timedelta(hours=3)).replace(tzinfo=None),
        }

        with self.assertRaises(PaymentFlowError) as raised:
            request_passenger_refund(
                self.db,
                self.reservation,
                requested_by=42,
                idempotency_key='refund-key-1',
                now=now,
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.db.reservas.update_one.assert_not_called()

    @override_settings(PAYMENT_REFUND_CUTOFF_HOURS=4)
    def test_refund_matches_payment_and_state_in_same_array_element(self):
        now = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
        trip = {'_id': self.trip_id, 'fecha_salida': now + timedelta(days=1)}
        refund = {
            'id_reembolso': 'refund-1',
            'idempotency_key': 'refund-key-1',
            'estado': 'completado',
            'monto': 20000,
            'moneda': 'CLP',
            'provider_reference': 'refund-ref-1',
        }
        updated = {
            **self.reservation,
            'estado': 'reembolsada',
            'pagos': [{**self.payment, 'reembolso': refund}],
        }
        self.db.viajes.find_one.return_value = trip
        self.db.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        self.db.reservas.find_one.return_value = updated
        gateway = MagicMock()
        gateway.refund_payment.return_value = GatewayResult(
            status='succeeded',
            provider_reference='refund-ref-1',
        )

        with patch(
            'reserva_de_asientos.payment_services.liberar_asientos_reserva',
        ) as release_seats:
            result_reservation, result_refund = _initiate_refund(
                self.db,
                self.reservation,
                self.payment,
                idempotency_key='refund-key-1',
                reason='solicitud_pasajero',
                requested_by=42,
                bypass_cutoff=False,
                gateway=gateway,
                now=now,
            )

        initial_update = self.db.reservas.update_one.call_args_list[0]
        update_filter = initial_update.args[0]
        payment_match = update_filter['pagos']['$elemMatch']
        self.assertEqual(payment_match['id_pago'], 'payment-1')
        self.assertEqual(payment_match['estado'], 'completado')
        self.assertIn('$or', payment_match)
        self.assertEqual(
            initial_update.kwargs['array_filters'][0]['pago.estado'],
            'completado',
        )
        self.assertEqual(result_reservation['estado'], 'reembolsada')
        self.assertEqual(result_refund['estado'], 'completado')
        self.assertEqual(
            release_seats.call_args.kwargs['estados'],
            ('bloqueado', 'ocupado'),
        )

    def test_concurrent_refund_request_reuses_existing_pending_operation(self):
        now = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
        trip = {'_id': self.trip_id, 'fecha_salida': now + timedelta(days=1)}
        existing_refund = {
            'id_reembolso': 'refund-existing',
            'idempotency_key': 'another-request-key',
            'estado': 'pendiente',
            'monto': 20000,
            'moneda': 'CLP',
        }
        updated = {
            **self.reservation,
            'estado': 'reembolso_pendiente',
            'pagos': [{**self.payment, 'reembolso': existing_refund}],
        }
        self.db.viajes.find_one.return_value = trip
        self.db.reservas.update_one.return_value = SimpleNamespace(modified_count=0)
        self.db.reservas.find_one.return_value = updated
        gateway = MagicMock()

        result_reservation, result_refund = _initiate_refund(
            self.db,
            self.reservation,
            self.payment,
            idempotency_key='new-request-key',
            reason='solicitud_pasajero',
            requested_by=42,
            bypass_cutoff=False,
            gateway=gateway,
            now=now,
        )

        self.assertEqual(result_reservation['estado'], 'reembolso_pendiente')
        self.assertEqual(result_refund['id_reembolso'], 'refund-existing')
        gateway.refund_payment.assert_not_called()

    def test_signed_refund_result_preserves_trip_cancellation_state(self):
        refund = {
            'id_reembolso': 'refund-1',
            'estado': 'pendiente',
            'provider_reference': 'refund-ref-1',
        }
        payment = {**self.payment, 'reembolso': refund}
        reservation = {
            **self.reservation,
            'estado': 'cancelada_viaje',
            'pagos': [payment],
        }
        updated = {
            **reservation,
            'pagos': [{
                **payment,
                'reembolso': {**refund, 'estado': 'completado'},
            }],
        }
        self.db.reservas.find_one.return_value = reservation
        self.db.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        self.db.reservas.find_one.side_effect = [reservation, updated]

        with patch(
            'reserva_de_asientos.payment_services.liberar_asientos_reserva',
        ) as release_seats:
            result_reservation, _, result_refund = handle_refund_notification(
                self.db,
                {
                    'provider_reference': 'refund-ref-1',
                    'status': 'succeeded',
                },
                now=datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
            )

        self.assertEqual(result_reservation['estado'], 'cancelada_viaje')
        self.assertEqual(result_refund['estado'], 'completado')
        update_filter = self.db.reservas.update_one.call_args.args[0]
        self.assertEqual(
            update_filter['pagos']['$elemMatch']['id_pago'],
            self.payment['id_pago'],
        )
        self.assertEqual(
            self.db.reservas.update_one.call_args.args[1]['$set']['estado'],
            'cancelada_viaje',
        )
        release_seats.assert_called_once()

    def test_admin_trip_cancellation_refunds_without_cutoff_and_keeps_history(self):
        now = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
        trip = {'_id': self.trip_id, 'estado': 'programado'}
        reservation = self.reservation
        completed_refund = {
            'id_reembolso': 'refund-1',
            'estado': 'completado',
            'monto': 20000,
            'moneda': 'CLP',
            'idempotency_key': f'viaje-cancelado:{self.trip_id}:payment-1',
        }
        updated_reservation = {
            **reservation,
            'estado': 'cancelada_viaje',
            'pagos': [{**self.payment, 'reembolso': completed_refund}],
        }
        self.db.viajes.find_one.return_value = trip
        self.db.viajes.update_one.return_value = SimpleNamespace(modified_count=1)
        self.db.reservas.find.return_value = [reservation]
        self.db.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        self.db.reservas.find_one.return_value = updated_reservation
        gateway = MagicMock()
        gateway.refund_payment.return_value = GatewayResult(
            status='succeeded',
            provider_reference='refund-ref-1',
        )

        result = cancel_trip_and_process_reservations(
            self.db,
            self.trip_id,
            admin_id=7,
            gateway=gateway,
            now=now,
        )

        self.assertEqual(result['reembolsos_iniciados'], 1)
        self.assertEqual(result['reembolsos_fallidos'], 0)
        self.assertEqual(updated_reservation['estado'], 'cancelada_viaje')
        self.assertEqual(gateway.refund_payment.call_args.kwargs['amount'], 20000)

    def test_payment_amount_is_derived_from_trip_and_reserved_seats(self):
        reservation = {
            **self.reservation,
            'estado': 'pendiente',
            'pago_id': None,
            'tipo_viaje': 'ida_vuelta',
            'bloqueado_hasta': datetime(2026, 12, 1, 10, 5),
            'asientos_reservados': [{'num_asiento': 1}, {'num_asiento': 2}],
            'pagos': [],
        }
        self.db.viajes.find_one.return_value = {
            '_id': self.trip_id,
            'estado': 'programado',
            'precio_ida': 10000,
            'precio_ida_y_vuelta': 18000,
        }
        self.db.reservas.update_one.return_value = SimpleNamespace(modified_count=1)
        gateway = MagicMock()
        gateway.provider_name = 'pasarela'
        gateway.initiate_payment.return_value = GatewayResult(
            status='pending',
            provider_reference='provider-ref-2',
            checkout_url='https://payments.example.test/checkout/session-2',
        )
        now = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)

        start_payment(
            self.db,
            reservation,
            idempotency_key='payment-key-2',
            gateway=gateway,
            now=now,
        )

        self.assertEqual(
            gateway.initiate_payment.call_args.kwargs['amount'],
            36000,
        )
        insert_update = next(
            args[1]
            for args in (
                call.args
                for call in self.db.reservas.update_one.call_args_list
            )
            if '$push' in args[1]
        )
        inserted_payment = insert_update['$push']['pagos']
        self.assertEqual(inserted_payment['monto'], 36000)
        self.assertEqual(inserted_payment['estado'], 'procesando')
        result_update = next(
            call.args[1]
            for call in self.db.reservas.update_one.call_args_list
            if 'pagos.$[pago].checkout_url' in call.args[1].get('$set', {})
        )
        self.assertEqual(
            result_update['$set']['pagos.$[pago].checkout_url'],
            'https://payments.example.test/checkout/session-2',
        )

    def test_confirm_payment_uses_provider_reference_and_idempotency(self):
        payment = {
            **self.payment,
            'estado': 'pendiente',
            'provider_reference': 'provider-ref-pending',
        }
        reservation = {**self.reservation, 'pagos': [payment]}
        gateway = MagicMock()
        gateway.confirm_payment.return_value = GatewayResult(
            status='succeeded',
            provider_reference='provider-ref-pending',
        )
        updated = {
            **reservation,
            'pagos': [{**payment, 'estado': 'completado'}],
        }
        self.db.reservas.find_one.return_value = updated

        with patch(
            'reserva_de_asientos.payment_services._set_payment_result',
        ) as set_result, patch(
            'reserva_de_asientos.payment_services._confirm_paid_reservation',
        ) as confirm_reservation:
            result_reservation, result_payment = confirm_payment(
                self.db,
                reservation,
                payment['id_pago'],
                gateway=gateway,
            )

        gateway.confirm_payment.assert_called_once_with(
            provider_reference='provider-ref-pending',
            idempotency_key='confirmar:payment-1',
        )
        set_result.assert_called_once()
        confirm_reservation.assert_called_once()
        self.assertEqual(result_reservation['_id'], self.reservation_id)
        self.assertEqual(result_payment['estado'], 'completado')

    @override_settings(PAYMENT_WEBHOOK_SECRET='test-secret')
    def test_mock_notification_requires_valid_hmac_signature(self):
        body = json.dumps({
            'provider_reference': 'provider-ref-1',
            'status': 'succeeded',
        }).encode('utf-8')
        signature = hmac.new(
            b'test-secret',
            body,
            hashlib.sha256,
        ).hexdigest()

        gateway = MockPaymentGateway()

        self.assertEqual(
            gateway.parse_notification(
                body=body,
                headers={'X-Payment-Signature': signature},
            ),
            {
                'operation': 'payment',
                'provider_reference': 'provider-ref-1',
                'status': 'succeeded',
            },
        )
        self.assertIsNone(gateway.parse_notification(
            body=body,
            headers={'X-Payment-Signature': 'invalid'},
        ))
