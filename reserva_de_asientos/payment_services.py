import logging
import uuid
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from django.conf import settings
from pymongo.errors import DuplicateKeyError

from .payments import get_payment_gateway
from .services import liberar_asientos_reserva


logger = logging.getLogger(__name__)
PAYMENT_ACTIVE_STATES = ('procesando', 'pendiente', 'completado')
PAYMENT_RESULT_STATES = {
    'succeeded': 'completado',
    'pending': 'pendiente',
    'failed': 'fallido',
}


class PaymentFlowError(Exception):
    def __init__(self, detail, status_code=400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def ensure_payment_indexes(db):
    db.reservas.create_index(
        [('viaje_reservado.id_viaje_reservado', 1)],
        name='reservas_viaje',
    )
    db.reservas.create_index(
        [('pasajero_titular.id_pasajero', 1)],
        name='reservas_pasajero',
    )
    db.reservas.create_index(
        [('pagos.idempotency_key', 1)],
        unique=True,
        sparse=True,
        name='reservas_pago_idempotencia',
    )
    db.reservas.create_index(
        [('pagos.provider_reference', 1)],
        unique=True,
        sparse=True,
        name='reservas_pago_referencia_proveedor',
    )
    db.reservas.create_index(
        [('pagos.reembolso.idempotency_key', 1)],
        unique=True,
        sparse=True,
        name='reservas_reembolso_idempotencia',
    )
    db.reservas.create_index(
        [('pagos.reembolso.provider_reference', 1)],
        unique=True,
        sparse=True,
        name='reservas_reembolso_referencia_proveedor',
    )


def _now():
    return datetime.now(timezone.utc)


def _utc_datetime(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _payment_by_id(reservation, payment_id):
    return next(
        (
            payment
            for payment in reservation.get('pagos', [])
            if payment.get('id_pago') == payment_id
        ),
        None,
    )


def _payment_by_idempotency(reservation, idempotency_key):
    return next(
        (
            payment
            for payment in reservation.get('pagos', [])
            if payment.get('idempotency_key') == idempotency_key
        ),
        None,
    )


def _payment_public(payment):
    if payment is None:
        return None
    refund = payment.get('reembolso')
    return {
        'id_pago': payment.get('id_pago'),
        'proveedor': payment.get('proveedor'),
        'estado': payment.get('estado'),
        'monto': payment.get('monto'),
        'moneda': payment.get('moneda'),
        'referencia_proveedor': payment.get('provider_reference'),
        'url_pago': payment.get('checkout_url'),
        'fecha_creacion': payment.get('fecha_creacion'),
        'fecha_actualizacion': payment.get('fecha_actualizacion'),
        'reembolso': {
            'id_reembolso': refund.get('id_reembolso'),
            'estado': refund.get('estado'),
            'monto': refund.get('monto'),
            'referencia_proveedor': refund.get('provider_reference'),
            'fecha_solicitud': refund.get('fecha_solicitud'),
            'fecha_actualizacion': refund.get('fecha_actualizacion'),
        } if refund else None,
    }


def _set_payment_result(db, reservation_id, payment_id, result, now):
    state = PAYMENT_RESULT_STATES.get(result.status)
    if state is None:
        raise PaymentFlowError('La pasarela devolvió un estado de pago inválido.', 502)
    eligible_states = ['procesando', 'pendiente', 'anulado']
    if result.status == 'succeeded':
        eligible_states.append('fallido')
    update = {
        'pagos.$[pago].estado': state,
        'pagos.$[pago].fecha_actualizacion': now,
    }
    if result.provider_reference:
        update['pagos.$[pago].provider_reference'] = result.provider_reference
    if result.checkout_url:
        update['pagos.$[pago].checkout_url'] = result.checkout_url
    if result.message:
        update['pagos.$[pago].mensaje'] = result.message[:300]
    db.reservas.update_one(
        {
            '_id': reservation_id,
            'pagos': {
                '$elemMatch': {
                    'id_pago': payment_id,
                    'estado': {'$in': eligible_states},
                },
            },
        },
        {'$set': update},
        array_filters=[{
            'pago.id_pago': payment_id,
            'pago.estado': {'$in': eligible_states},
        }],
    )


def _occupy_reserved_seats(db, trip_id, reservation_id, reservation):
    seat_numbers = [
        seat['num_asiento']
        for seat in reservation.get('asientos_reservados', [])
    ]
    if not seat_numbers:
        return False
    seat_conditions = [
        {
            'asientos': {
                '$elemMatch': {
                    'num_asiento': number,
                    'reserva_id': reservation_id,
                    'estado': {'$in': ['bloqueado', 'ocupado']},
                },
            },
        }
        for number in seat_numbers
    ]
    result = db.viajes.update_one(
        {
            '_id': trip_id,
            'estado': 'programado',
            '$and': seat_conditions,
        },
        {
            '$set': {
                'asientos.$[asiento].estado': 'ocupado',
                'asientos.$[asiento].bloqueado_hasta': None,
            },
        },
        array_filters=[{
            'asiento.reserva_id': reservation_id,
            'asiento.estado': 'bloqueado',
            'asiento.num_asiento': {'$in': seat_numbers},
        }],
    )
    if result.modified_count > 0:
        return True

    trip = db.viajes.find_one({'_id': trip_id, 'estado': 'programado'})
    if trip is None:
        return False
    occupied = {
        seat.get('num_asiento')
        for seat in trip.get('asientos', [])
        if seat.get('reserva_id') == reservation_id
        and seat.get('estado') == 'ocupado'
    }
    return all(number in occupied for number in seat_numbers)


def _preserve_cancelled_trip_state(db, reservation, trip_id):
    trip = db.viajes.find_one({'_id': trip_id})
    if trip is None or trip.get('estado') == 'cancelado':
        db.reservas.update_one(
            {'_id': reservation['_id'], 'estado': 'reembolsada'},
            {'$set': {'estado': 'cancelada_viaje'}},
        )


def _confirm_paid_reservation(db, reservation_id, payment_id, now, gateway):
    now = _utc_datetime(now)
    reservation = db.reservas.find_one({'_id': reservation_id})
    payment = _payment_by_id(reservation or {}, payment_id)
    if reservation is None or payment is None:
        return None
    if payment.get('estado') != 'completado':
        return reservation

    trip_id = reservation.get('viaje_reservado', {}).get('id_viaje_reservado')
    trip = db.viajes.find_one({'_id': trip_id})
    if (
        reservation.get('estado') == 'confirmada'
        and reservation.get('pago_id') == payment_id
        and _occupy_reserved_seats(db, trip_id, reservation_id, reservation)
    ):
        return reservation
    hold_until = reservation.get('bloqueado_hasta')
    if hold_until is not None:
        hold_until = _utc_datetime(hold_until)
    if (
        reservation.get('estado') != 'pendiente'
        or trip is None
        or trip.get('estado') != 'programado'
        or hold_until is None
        or hold_until <= now
    ):
        trip_cancelled = trip is None or trip.get('estado') == 'cancelado'
        refund_state = 'cancelada_viaje' if trip_cancelled else 'reembolso_pendiente'
        db.reservas.update_one(
            {
                '_id': reservation_id,
                'estado': {
                    '$in': [
                        'pendiente',
                        'cancelada',
                        'vencida',
                        'confirmada',
                        'reembolso_pendiente',
                    ],
                },
            },
            {'$set': {'estado': refund_state}},
        )
        refreshed = db.reservas.find_one({'_id': reservation_id})
        _initiate_refund(
            db,
            refreshed or reservation,
            payment,
            idempotency_key=f'compensacion:{payment_id}',
            reason='pago_recibido_para_reserva_no_vigente',
            requested_by='sistema',
            bypass_cutoff=True,
            gateway=gateway,
            now=now,
        )
        return db.reservas.find_one({'_id': reservation_id})

    changed = db.reservas.update_one(
        {
            '_id': reservation_id,
            'estado': 'pendiente',
            'bloqueado_hasta': {'$gt': now},
        },
        {
            '$set': {
                'estado': 'confirmada',
                'pago_id': payment_id,
                'fecha_confirmacion': now,
            },
            '$unset': {'pago_en_proceso_id': ''},
        },
    )
    if changed.modified_count == 0:
        refreshed = db.reservas.find_one({'_id': reservation_id})
        if refreshed and refreshed.get('estado') == 'confirmada':
            return refreshed
        _initiate_refund(
            db,
            reservation,
            payment,
            idempotency_key=f'compensacion:{payment_id}',
            reason='pago_recibido_para_reserva_no_vigente',
            requested_by='sistema',
            bypass_cutoff=True,
            gateway=gateway,
            now=now,
        )
        return db.reservas.find_one({'_id': reservation_id})

    if not _occupy_reserved_seats(db, trip_id, reservation_id, reservation):
        db.reservas.update_one(
            {'_id': reservation_id, 'estado': 'confirmada'},
            {'$set': {'estado': 'reembolso_pendiente'}},
        )
        confirmed = db.reservas.find_one({'_id': reservation_id})
        confirmed_payment = _payment_by_id(confirmed or {}, payment_id) or payment
        _initiate_refund(
            db,
            confirmed,
            confirmed_payment,
            idempotency_key=f'compensacion:{payment_id}',
            reason='asientos_no_disponibles_tras_pago',
            requested_by='sistema',
            bypass_cutoff=True,
            gateway=gateway,
            now=now,
        )
    return db.reservas.find_one({'_id': reservation_id})


def start_payment(db, reservation, idempotency_key, gateway=None, now=None):
    ensure_payment_indexes(db)
    now = _utc_datetime(now) if now is not None else _now()
    gateway = gateway or get_payment_gateway()
    existing = _payment_by_idempotency(reservation, idempotency_key)
    if existing:
        return reservation, existing

    if reservation.get('estado') != 'pendiente':
        raise PaymentFlowError('Solo se puede pagar una reserva pendiente.', 409)
    hold_until = reservation.get('bloqueado_hasta')
    if hold_until is None or _utc_datetime(hold_until) <= now:
        raise PaymentFlowError('El bloqueo de la reserva venció.', 409)

    trip_id = reservation.get('viaje_reservado', {}).get('id_viaje_reservado')
    trip = db.viajes.find_one({'_id': trip_id})
    if trip is None:
        raise PaymentFlowError('Viaje no encontrado.', 404)
    if trip.get('estado') != 'programado':
        raise PaymentFlowError('Este viaje no está aceptando pagos.', 409)

    active_payment = next(
        (
            payment
            for payment in reservation.get('pagos', [])
            if payment.get('estado') in PAYMENT_ACTIVE_STATES
        ),
        None,
    )
    if active_payment:
        raise PaymentFlowError('La reserva ya tiene un pago activo o completado.', 409)

    price_field = (
        'precio_ida'
        if reservation.get('tipo_viaje') == 'ida'
        else 'precio_ida_y_vuelta'
    )
    seat_count = len(reservation.get('asientos_reservados', []))
    amount = trip.get(price_field)
    if not isinstance(amount, int) or amount < 0 or seat_count < 1:
        raise PaymentFlowError('No se pudo calcular el monto de la reserva.', 409)
    amount *= seat_count

    payment_id = uuid.uuid4().hex
    payment = {
        'id_pago': payment_id,
        'idempotency_key': idempotency_key,
        'proveedor': gateway.provider_name,
        'estado': 'procesando',
        'monto': amount,
        'moneda': settings.PAYMENT_CURRENCY,
        'fecha_creacion': now,
        'fecha_actualizacion': now,
    }
    try:
        created = db.reservas.update_one(
            {
                '_id': reservation['_id'],
                'estado': 'pendiente',
                'bloqueado_hasta': {'$gt': now},
                'pagos': {
                    '$not': {
                        '$elemMatch': {'estado': {'$in': PAYMENT_ACTIVE_STATES}},
                    },
                },
            },
            {
                '$push': {'pagos': payment},
                '$set': {'pago_en_proceso_id': payment_id},
            },
        )
    except DuplicateKeyError:
        refreshed = db.reservas.find_one({'_id': reservation['_id']})
        found = _payment_by_idempotency(refreshed or {}, idempotency_key)
        if found:
            return refreshed, found
        raise PaymentFlowError('La clave de idempotencia ya fue utilizada.', 409)
    if created.modified_count == 0:
        refreshed = db.reservas.find_one({'_id': reservation['_id']})
        found = _payment_by_idempotency(refreshed or {}, idempotency_key)
        if found:
            return refreshed, found
        raise PaymentFlowError('La reserva cambió y no se pudo iniciar el pago.', 409)

    try:
        result = gateway.initiate_payment(
            amount=amount,
            currency=settings.PAYMENT_CURRENCY,
            idempotency_key=idempotency_key,
            metadata={
                'reserva_id': str(reservation['_id']),
                'pasajero_id': reservation.get('pasajero_titular', {}).get('id_pasajero'),
            },
        )
    except Exception:
        logger.exception('Error al iniciar el pago con la pasarela.')
        db.reservas.update_one(
            {
                '_id': reservation['_id'],
                'pagos': {
                    '$elemMatch': {
                        'id_pago': payment['id_pago'],
                        'estado': {'$in': ['procesando', 'pendiente']},
                    },
                },
            },
            {
                '$set': {
                    'pagos.$[pago].estado': 'pendiente',
                    'pagos.$[pago].fecha_actualizacion': _now(),
                    'pagos.$[pago].mensaje': 'Resultado pendiente de conciliación.',
                },
                '$unset': {'pago_en_proceso_id': ''},
            },
            array_filters=[{'pago.id_pago': payment_id}],
        )
        pending_reservation = db.reservas.find_one({'_id': reservation['_id']})
        return pending_reservation, _payment_by_id(pending_reservation or {}, payment_id)

    _set_payment_result(db, reservation['_id'], payment_id, result, now)
    if result.status == 'succeeded':
        _confirm_paid_reservation(db, reservation['_id'], payment_id, now, gateway)
        finalized = db.reservas.find_one({'_id': reservation['_id']})
        return finalized, _payment_by_id(finalized or {}, payment_id)

    db.reservas.update_one(
        {'_id': reservation['_id'], 'pago_en_proceso_id': payment_id},
        {'$unset': {'pago_en_proceso_id': ''}},
    )
    updated = db.reservas.find_one({'_id': reservation['_id']})
    return updated, _payment_by_id(updated or {}, payment_id)


def confirm_payment(db, reservation, payment_id, gateway=None, now=None):
    ensure_payment_indexes(db)
    now = _utc_datetime(now) if now is not None else _now()
    gateway = gateway or get_payment_gateway()
    payment = _payment_by_id(reservation, payment_id)
    if payment is None:
        raise PaymentFlowError('Pago no encontrado.', 404)
    if payment.get('estado') == 'completado':
        return reservation, payment
    if payment.get('estado') not in ('pendiente', 'procesando'):
        raise PaymentFlowError('El pago no admite confirmación.', 409)
    provider_reference = payment.get('provider_reference')
    if not provider_reference:
        raise PaymentFlowError(
            'La pasarela aún no entregó una referencia para confirmar el pago.',
            409,
        )

    try:
        result = gateway.confirm_payment(
            provider_reference=provider_reference,
            idempotency_key=f'confirmar:{payment_id}',
        )
    except Exception:
        logger.exception('Error al confirmar el pago con la pasarela.')
        raise PaymentFlowError(
            'No se pudo confirmar el pago; puedes consultar su estado más tarde.',
            502,
        )

    _set_payment_result(db, reservation['_id'], payment_id, result, now)
    if result.status == 'succeeded':
        _confirm_paid_reservation(db, reservation['_id'], payment_id, now, gateway)
    elif result.status == 'failed':
        db.reservas.update_one(
            {'_id': reservation['_id'], 'pago_en_proceso_id': payment_id},
            {'$unset': {'pago_en_proceso_id': ''}},
        )
    updated = db.reservas.find_one({'_id': reservation['_id']})
    return updated, _payment_by_id(updated or {}, payment_id)


def _initiate_refund(
    db,
    reservation,
    payment,
    *,
    idempotency_key,
    reason,
    requested_by,
    bypass_cutoff,
    gateway=None,
    now=None,
    retry_pending=False,
):
    now = _utc_datetime(now) if now is not None else _now()
    gateway = gateway or get_payment_gateway()
    if reservation is None or payment is None:
        raise PaymentFlowError('No se encontró el pago de la reserva.', 404)
    if payment.get('estado') != 'completado':
        raise PaymentFlowError('Solo se pueden reembolsar pagos completados.', 409)

    trip_id = reservation.get('viaje_reservado', {}).get('id_viaje_reservado')
    trip = db.viajes.find_one({'_id': trip_id})
    if trip is None:
        raise PaymentFlowError('Viaje no encontrado.', 404)
    if not bypass_cutoff:
        departure = trip.get('fecha_salida')
        if departure is None:
            raise PaymentFlowError('El viaje no tiene fecha de salida.', 409)
        cutoff = _utc_datetime(departure) - timedelta(
            hours=settings.PAYMENT_REFUND_CUTOFF_HOURS,
        )
        if now > cutoff:
            raise PaymentFlowError(
                'El reembolso debe solicitarse al menos '
                f'{settings.PAYMENT_REFUND_CUTOFF_HOURS} horas antes de la salida.',
                409,
            )

    old_refund = payment.get('reembolso')
    if old_refund and old_refund.get('estado') == 'completado':
        return reservation, old_refund
    if old_refund and old_refund.get('estado') == 'pendiente' and not retry_pending:
        return reservation, old_refund
    if old_refund and old_refund.get('idempotency_key') == idempotency_key:
        idempotency_key = old_refund['idempotency_key']
    elif old_refund and old_refund.get('estado') == 'fallido':
        idempotency_key = old_refund.get('idempotency_key', idempotency_key)

    refund_id = (old_refund or {}).get('id_reembolso') or uuid.uuid4().hex
    refund = {
        'id_reembolso': refund_id,
        'idempotency_key': idempotency_key,
        'proveedor': payment.get('proveedor'),
        'estado': 'pendiente',
        'monto': payment['monto'],
        'moneda': payment.get('moneda', settings.PAYMENT_CURRENCY),
        'motivo': reason,
        'solicitado_por': str(requested_by),
        'fecha_solicitud': (old_refund or {}).get('fecha_solicitud', now),
        'fecha_actualizacion': now,
    }
    if old_refund and old_refund.get('provider_reference'):
        refund['provider_reference'] = old_refund['provider_reference']
    if old_refund and old_refund.get('estado') == 'fallido':
        refund['intentos'] = old_refund.get('intentos', 1) + 1
    else:
        refund['intentos'] = 1

    current_reservation_state = reservation.get('estado')
    allowed_states = ('confirmada', 'reembolso_pendiente', 'cancelada_viaje')
    if current_reservation_state not in allowed_states:
        raise PaymentFlowError('La reserva no está en un estado reembolsable.', 409)

    retryable_refund_states = ['fallido']
    if retry_pending:
        retryable_refund_states.append('pendiente')
    update_filter = {
        '_id': reservation['_id'],
        'pagos': {
            '$elemMatch': {
                'id_pago': payment['id_pago'],
                'estado': 'completado',
                '$or': [
                    {'reembolso.estado': {'$in': retryable_refund_states}},
                    {'reembolso': {'$exists': False}},
                ],
            },
        },
    }
    update = {
        '$set': {
            'pagos.$[pago].reembolso': refund,
            'pagos.$[pago].fecha_actualizacion': now,
        },
    }
    if current_reservation_state != 'cancelada_viaje':
        update['$set']['estado'] = 'reembolso_pendiente'
    changed = db.reservas.update_one(
        update_filter,
        update,
        array_filters=[{
            'pago.id_pago': payment['id_pago'],
            'pago.estado': 'completado',
        }],
    )
    if changed.modified_count == 0:
        refreshed = db.reservas.find_one({'_id': reservation['_id']})
        refreshed_payment = _payment_by_id(refreshed or {}, payment['id_pago']) or {}
        existing_refund = refreshed_payment.get('reembolso')
        if existing_refund and existing_refund.get('estado') in ('pendiente', 'completado'):
            return refreshed, existing_refund
        if existing_refund and existing_refund.get('idempotency_key') == idempotency_key:
            return refreshed, existing_refund
        raise PaymentFlowError('La reserva o el pago cambió al solicitar el reembolso.', 409)

    try:
        result = gateway.refund_payment(
            provider_reference=payment.get('provider_reference', ''),
            amount=payment['monto'],
            currency=payment.get('moneda', settings.PAYMENT_CURRENCY),
            idempotency_key=idempotency_key,
        )
    except Exception:
        logger.exception('Error al solicitar el reembolso a la pasarela.')
        result_status = 'pending'
        result_reference = None
        message = 'Resultado pendiente de conciliación.'
    else:
        result_status = result.status
        result_reference = result.provider_reference
        message = result.message

    state = PAYMENT_RESULT_STATES.get(result_status)
    if state is None:
        raise PaymentFlowError('La pasarela devolvió un estado de reembolso inválido.', 502)
    refund_update = {
        'pagos.$[pago].reembolso.estado': state,
        'pagos.$[pago].reembolso.fecha_actualizacion': _now(),
    }
    if result_reference:
        refund_update['pagos.$[pago].reembolso.provider_reference'] = result_reference
    if message:
        refund_update['pagos.$[pago].reembolso.mensaje'] = message[:300]
    if state == 'completado':
        refund_update['estado'] = (
            'cancelada_viaje'
            if current_reservation_state == 'cancelada_viaje'
            else 'reembolsada'
        )
    elif state == 'fallido' and current_reservation_state == 'reembolso_pendiente':
        refund_update['estado'] = 'confirmada'
    db.reservas.update_one(
        {
            '_id': reservation['_id'],
            'pagos': {
                '$elemMatch': {
                    'id_pago': payment['id_pago'],
                    'reembolso.idempotency_key': idempotency_key,
                    'reembolso.estado': 'pendiente',
                },
            },
        },
        {'$set': refund_update},
        array_filters=[{
            'pago.id_pago': payment['id_pago'],
            'pago.reembolso.idempotency_key': idempotency_key,
            'pago.reembolso.estado': 'pendiente',
        }],
    )
    updated_reservation = db.reservas.find_one({'_id': reservation['_id']})
    updated_payment = _payment_by_id(updated_reservation or {}, payment['id_pago']) or {}
    saved_refund = updated_payment.get('reembolso')
    if not saved_refund or saved_refund.get('idempotency_key') != idempotency_key:
        raise PaymentFlowError('El reembolso cambió antes de registrar su resultado.', 409)
    if saved_refund.get('estado') == 'completado':
        liberar_asientos_reserva(
            db.viajes,
            trip_id,
            [seat['num_asiento'] for seat in reservation.get('asientos_reservados', [])],
            reservation['_id'],
            estados=('bloqueado', 'ocupado'),
        )
        _preserve_cancelled_trip_state(
            db,
            reservation,
            trip_id,
        )
    return updated_reservation, saved_refund


def request_passenger_refund(db, reservation, requested_by, idempotency_key, now=None):
    ensure_payment_indexes(db)
    if reservation.get('estado') not in ('confirmada', 'reembolso_pendiente'):
        raise PaymentFlowError('Solo se puede solicitar reembolso para una reserva pagada.', 409)
    payment_id = reservation.get('pago_id')
    payment = _payment_by_id(reservation, payment_id) if payment_id else None
    if payment is None:
        payment = next(
            (
                item
                for item in reversed(reservation.get('pagos', []))
                if item.get('estado') == 'completado'
            ),
            None,
        )
    if payment is None:
        raise PaymentFlowError('La reserva no tiene un pago completado.', 409)
    return _initiate_refund(
        db,
        reservation,
        payment,
        idempotency_key=idempotency_key,
        reason='solicitud_pasajero',
        requested_by=requested_by,
        bypass_cutoff=False,
        now=now,
    )


def retry_refund(db, reservation, payment, requested_by, gateway=None, now=None):
    refund = payment.get('reembolso')
    if not refund or refund.get('estado') not in ('fallido', 'pendiente'):
        raise PaymentFlowError('No hay un reembolso pendiente de reintento.', 409)
    return _initiate_refund(
        db,
        reservation,
        payment,
        idempotency_key=refund['idempotency_key'],
        reason=refund.get('motivo', 'reintento'),
        requested_by=requested_by,
        bypass_cutoff=True,
        gateway=gateway,
        now=now,
        retry_pending=True,
    )


def _cancel_pending_payment_attempts(db, reservation, gateway):
    for payment in reservation.get('pagos', []):
        if payment.get('estado') in ('procesando', 'pendiente'):
            try:
                result = gateway.cancel_payment(
                    provider_reference=payment.get('provider_reference', ''),
                    idempotency_key=f"cancelar:{payment['id_pago']}",
                )
            except Exception as error:
                logger.exception('Error al anular un intento de pago pendiente.')
                raise PaymentFlowError(
                    'No se pudo confirmar la anulación del pago pendiente.',
                    502,
                ) from error
            if result.status == 'pending':
                raise PaymentFlowError(
                    'El pago sigue procesándose; inténtalo nuevamente cuando se resuelva.',
                    409,
                )
            if result.status != 'succeeded':
                raise PaymentFlowError(
                    'La pasarela no confirmó la anulación del pago.',
                    502,
                )
            db.reservas.update_one(
                {
                    '_id': reservation['_id'],
                    'pagos': {
                        '$elemMatch': {
                            'id_pago': payment['id_pago'],
                            'estado': {'$in': ['procesando', 'pendiente']},
                        },
                    },
                },
                {
                    '$set': {
                        'pagos.$[pago].estado': 'anulado',
                        'pagos.$[pago].fecha_actualizacion': _now(),
                    },
                },
                array_filters=[{
                    'pago.id_pago': payment['id_pago'],
                    'pago.estado': {'$in': ['procesando', 'pendiente']},
                }],
            )


def cancel_unpaid_reservation(
    db,
    reservation,
    requested_by,
    gateway=None,
    cancellation_state='cancelada',
):
    if reservation.get('estado') != 'pendiente':
        raise PaymentFlowError('Solo se pueden cancelar reservas no pagadas pendientes.', 409)
    gateway = gateway or get_payment_gateway()
    _cancel_pending_payment_attempts(db, reservation, gateway)
    result = db.reservas.update_one(
        {'_id': reservation['_id'], 'estado': 'pendiente'},
        {
            '$set': {
                'estado': cancellation_state,
                'fecha_cancelacion': _now(),
                'cancelada_por': str(requested_by),
            },
        },
    )
    if result.modified_count == 0:
        raise PaymentFlowError('La reserva cambió mientras se cancelaba.', 409)
    trip_id = reservation.get('viaje_reservado', {}).get('id_viaje_reservado')
    liberar_asientos_reserva(
        db.viajes,
        trip_id,
        [seat['num_asiento'] for seat in reservation.get('asientos_reservados', [])],
        reservation['_id'],
    )


def cancel_trip_and_process_reservations(db, trip_id, admin_id, gateway=None, now=None):
    ensure_payment_indexes(db)
    gateway = gateway or get_payment_gateway()
    now = _utc_datetime(now) if now is not None else _now()
    trip = db.viajes.find_one({'_id': trip_id})
    if trip is None:
        raise PaymentFlowError('Viaje no encontrado.', 404)

    db.viajes.update_one(
        {'_id': trip_id, 'estado': {'$ne': 'cancelado'}},
        {
            '$set': {
                'estado': 'cancelado',
                'fecha_cancelacion': now,
                'cancelado_por': str(admin_id),
            },
        },
    )
    counters = {
        'reservas_pendientes_canceladas': 0,
        'pagos_anulacion_pendiente': 0,
        'reembolsos_iniciados': 0,
        'reembolsos_pendientes': 0,
        'reembolsos_fallidos': 0,
    }
    reservas = list(db.reservas.find({
        'viaje_reservado.id_viaje_reservado': trip_id,
    }))
    for reservation in reservas:
        reservation_id = reservation['_id']
        state = reservation.get('estado')
        if state == 'pendiente':
            try:
                cancel_unpaid_reservation(
                    db,
                    reservation,
                    admin_id,
                    gateway,
                    cancellation_state='cancelada_viaje',
                )
            except PaymentFlowError:
                logger.exception(
                    'No se pudo cancelar una reserva pendiente al cancelar el viaje.'
                )
                if any(
                    payment.get('estado') in ('procesando', 'pendiente')
                    for payment in reservation.get('pagos', [])
                ):
                    counters['pagos_anulacion_pendiente'] += 1
                db.reservas.update_one(
                    {'_id': reservation_id, 'estado': 'pendiente'},
                    {
                        '$set': {
                            'estado': 'cancelada_viaje',
                            'fecha_cancelacion': now,
                            'cancelada_por': str(admin_id),
                        },
                    },
                )
                liberar_asientos_reserva(
                    db.viajes,
                    trip_id,
                    [
                        seat['num_asiento']
                        for seat in reservation.get('asientos_reservados', [])
                    ],
                    reservation_id,
                )
            counters['reservas_pendientes_canceladas'] += 1
        elif state in (
            'confirmada',
            'reembolso_pendiente',
            'cancelada_viaje',
            'reembolsada',
        ):
            if state == 'cancelada_viaje':
                try:
                    _cancel_pending_payment_attempts(db, reservation, gateway)
                except PaymentFlowError:
                    logger.exception(
                        'No se pudo reintentar la anulación de un pago al cancelar el viaje.'
                    )
                    counters['pagos_anulacion_pendiente'] += 1
                reservation = db.reservas.find_one({'_id': reservation_id}) or reservation
                state = reservation.get('estado')
            payment_id = reservation.get('pago_id')
            payment = _payment_by_id(reservation, payment_id) if payment_id else None
            if payment is None:
                payment = next(
                    (
                        item
                        for item in reversed(reservation.get('pagos', []))
                        if item.get('estado') == 'completado'
                    ),
                    None,
                )
            if payment is None:
                continue
            db.reservas.update_one(
                {
                    '_id': reservation_id,
                    'estado': {
                        '$in': [
                            'confirmada',
                            'reembolso_pendiente',
                            'reembolsada',
                        ],
                    },
                },
                {
                    '$set': {
                        'estado': 'cancelada_viaje',
                        'fecha_cancelacion': now,
                        'cancelada_por': str(admin_id),
                    },
                },
            )
            reservation['estado'] = 'cancelada_viaje'
            counters['reembolsos_iniciados'] += 1
            try:
                _, refund = _initiate_refund(
                    db,
                    reservation,
                    payment,
                    idempotency_key=f'viaje-cancelado:{trip_id}:{payment["id_pago"]}',
                    reason='viaje_cancelado_por_administracion',
                    requested_by=admin_id,
                    bypass_cutoff=True,
                    gateway=gateway,
                    now=now,
                )
                if refund.get('estado') == 'fallido':
                    counters['reembolsos_fallidos'] += 1
                elif refund.get('estado') == 'pendiente':
                    counters['reembolsos_pendientes'] += 1
            except PaymentFlowError:
                logger.exception(
                    'No se pudo iniciar un reembolso al cancelar el viaje.'
                )
                counters['reembolsos_fallidos'] += 1

    return counters


def handle_payment_notification(db, notification, gateway=None, now=None):
    gateway = gateway or get_payment_gateway()
    now = _utc_datetime(now) if now is not None else _now()
    if notification.get('status') not in ('succeeded', 'failed'):
        raise PaymentFlowError('Estado de notificación de pago inválido.', 400)
    reservation = db.reservas.find_one({
        'pagos.provider_reference': notification['provider_reference'],
    })
    if reservation is None:
        raise PaymentFlowError('Referencia de pago no encontrada.', 404)
    payment = next(
        (
            item
            for item in reservation.get('pagos', [])
            if item.get('provider_reference') == notification['provider_reference']
        ),
        None,
    )
    if payment is None:
        raise PaymentFlowError('Referencia de pago no encontrada.', 404)

    status = notification['status']
    if payment.get('estado') == 'completado':
        if status == 'succeeded':
            return reservation, payment
        raise PaymentFlowError('La notificación contradice el estado final del pago.', 409)
    if payment.get('estado') == 'fallido':
        if status == 'failed':
            return reservation, payment
        if status != 'succeeded':
            raise PaymentFlowError('La notificación contradice el estado final del pago.', 409)
    if payment.get('estado') == 'anulado' and status == 'failed':
        return reservation, payment
    if payment.get('estado') not in ('pendiente', 'procesando', 'anulado', 'fallido'):
        raise PaymentFlowError('El pago ya no acepta notificaciones.', 409)

    if status == 'succeeded':
        class SucceededResult:
            provider_reference = notification['provider_reference']
            message = 'Pago confirmado por la pasarela.'
            status = 'succeeded'

        _set_payment_result(
            db,
            reservation['_id'],
            payment['id_pago'],
            SucceededResult(),
            now,
        )
        _confirm_paid_reservation(
            db,
            reservation['_id'],
            payment['id_pago'],
            now,
            gateway,
        )
    else:
        class FailedResult:
            provider_reference = notification['provider_reference']
            message = 'Pago rechazado por la pasarela.'
            status = 'failed'

        _set_payment_result(
            db,
            reservation['_id'],
            payment['id_pago'],
            FailedResult(),
            now,
        )
        db.reservas.update_one(
            {'_id': reservation['_id'], 'pago_en_proceso_id': payment['id_pago']},
            {'$unset': {'pago_en_proceso_id': ''}},
        )

    updated = db.reservas.find_one({'_id': reservation['_id']})
    return updated, _payment_by_id(updated or {}, payment['id_pago'])


def handle_refund_notification(db, notification, now=None):
    now = _utc_datetime(now) if now is not None else _now()
    if notification.get('status') not in ('succeeded', 'failed'):
        raise PaymentFlowError('Estado de notificación de reembolso inválido.', 400)
    reservation = db.reservas.find_one({
        'pagos.reembolso.provider_reference': notification['provider_reference'],
    })
    if reservation is None:
        raise PaymentFlowError('Referencia de reembolso no encontrada.', 404)
    payment = next(
        (
            item
            for item in reservation.get('pagos', [])
            if (item.get('reembolso') or {}).get('provider_reference')
            == notification['provider_reference']
        ),
        None,
    )
    if payment is None:
        raise PaymentFlowError('Referencia de reembolso no encontrada.', 404)
    refund = payment['reembolso']
    target_state = PAYMENT_RESULT_STATES[notification['status']]
    if refund.get('estado') in ('completado', 'fallido'):
        if refund.get('estado') == target_state:
            return reservation, payment, refund
        raise PaymentFlowError('La notificación contradice el estado final del reembolso.', 409)
    if refund.get('estado') != 'pendiente':
        raise PaymentFlowError('El reembolso ya no acepta notificaciones.', 409)

    reservation_state = reservation.get('estado')
    trip_id = reservation.get('viaje_reservado', {}).get('id_viaje_reservado')
    trip = db.viajes.find_one({'_id': trip_id})
    trip_cancelled = trip is None or trip.get('estado') == 'cancelado'
    update = {
        '$set': {
            'pagos.$[pago].reembolso.estado': target_state,
            'pagos.$[pago].reembolso.fecha_actualizacion': now,
        },
    }
    if target_state == 'completado':
        update['$set']['estado'] = (
            'cancelada_viaje'
            if trip_cancelled or reservation_state == 'cancelada_viaje'
            else 'reembolsada'
        )
    elif reservation_state == 'reembolso_pendiente':
        update['$set']['estado'] = 'confirmada'
    changed = db.reservas.update_one(
        {
            '_id': reservation['_id'],
            'pagos': {
                '$elemMatch': {
                    'id_pago': payment['id_pago'],
                    'reembolso.provider_reference': notification['provider_reference'],
                    'reembolso.estado': 'pendiente',
                },
            },
        },
        update,
        array_filters=[{
            'pago.id_pago': payment['id_pago'],
            'pago.reembolso.provider_reference': notification['provider_reference'],
            'pago.reembolso.estado': 'pendiente',
        }],
    )
    if changed.modified_count == 0:
        refreshed = db.reservas.find_one({'_id': reservation['_id']})
        refreshed_payment = _payment_by_id(refreshed or {}, payment['id_pago']) or {}
        refreshed_refund = refreshed_payment.get('reembolso') or {}
        if refreshed_refund.get('estado') == target_state:
            return refreshed, refreshed_payment, refreshed_refund
        raise PaymentFlowError('El reembolso cambió antes de registrar la notificación.', 409)

    if target_state == 'completado':
        liberar_asientos_reserva(
            db.viajes,
            trip_id,
            [seat['num_asiento'] for seat in reservation.get('asientos_reservados', [])],
            reservation['_id'],
            estados=('bloqueado', 'ocupado'),
        )
        _preserve_cancelled_trip_state(db, reservation, trip_id)
    updated = db.reservas.find_one({'_id': reservation['_id']})
    updated_payment = _payment_by_id(updated or {}, payment['id_pago']) or {}
    return updated, updated_payment, updated_payment.get('reembolso')


def payment_response(reservation, payment):
    return {
        'id_reserva': str(reservation['_id']),
        'estado_reserva': reservation.get('estado'),
        'pago': _payment_public(payment),
    }


def refund_response(reservation, refund):
    return {
        'id_reserva': str(reservation['_id']),
        'estado_reserva': reservation.get('estado'),
        'reembolso': {
            'id_reembolso': refund.get('id_reembolso'),
            'estado': refund.get('estado'),
            'monto': refund.get('monto'),
            'moneda': refund.get('moneda'),
            'referencia_proveedor': refund.get('provider_reference'),
            'fecha_solicitud': refund.get('fecha_solicitud'),
            'fecha_actualizacion': refund.get('fecha_actualizacion'),
        },
    }
