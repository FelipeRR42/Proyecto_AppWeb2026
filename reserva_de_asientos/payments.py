import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass

from django.conf import settings
from django.utils.module_loading import import_string


@dataclass(frozen=True)
class GatewayResult:
    status: str
    provider_reference: str | None = None
    checkout_url: str | None = None
    message: str | None = None


class PaymentGateway:
    provider_name = 'abstract'

    def initiate_payment(self, *, amount, currency, idempotency_key, metadata):
        raise NotImplementedError

    def confirm_payment(self, *, provider_reference, idempotency_key):
        raise NotImplementedError

    def cancel_payment(self, *, provider_reference, idempotency_key):
        raise NotImplementedError

    def refund_payment(self, *, provider_reference, amount, currency, idempotency_key):
        raise NotImplementedError

    def parse_notification(self, *, body, headers):
        raise NotImplementedError


class MockPaymentGateway(PaymentGateway):
    provider_name = 'pasarela'

    def initiate_payment(self, *, amount, currency, idempotency_key, metadata):
        return GatewayResult(
            status='succeeded',
            provider_reference=f'pago-{uuid.uuid4().hex}',
            message='Pago aprobado.',
        )

    def cancel_payment(self, *, provider_reference, idempotency_key):
        return GatewayResult(
            status='succeeded',
            provider_reference=f'anulacion-{uuid.uuid4().hex}',
            message='Pago anulado.',
        )

    def confirm_payment(self, *, provider_reference, idempotency_key):
        return GatewayResult(
            status='succeeded',
            provider_reference=provider_reference,
            message='Pago confirmado.',
        )

    def refund_payment(self, *, provider_reference, amount, currency, idempotency_key):
        return GatewayResult(
            status='succeeded',
            provider_reference=f'reembolso-{uuid.uuid4().hex}',
            message='Reembolso aprobado.',
        )

    def parse_notification(self, *, body, headers):
        secret = settings.PAYMENT_WEBHOOK_SECRET
        signature = headers.get('X-Payment-Signature', '')
        if not secret or not signature:
            return None

        expected = hmac.new(
            secret.encode('utf-8'),
            body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None

        try:
            payload = json.loads(body)
        except (TypeError, ValueError):
            return None

        if not isinstance(payload, dict):
            return None
        reference = payload.get('provider_reference')
        outcome = payload.get('status')
        operation = payload.get('operation', 'payment')
        if (
            not isinstance(reference, str)
            or not reference.strip()
            or len(reference) > 200
            or outcome not in ('succeeded', 'failed')
            or operation not in ('payment', 'refund')
        ):
            return None
        return {
            'operation': operation,
            'provider_reference': reference,
            'status': outcome,
        }


def get_payment_gateway():
    gateway_class = import_string(settings.PAYMENT_GATEWAY_CLASS)
    return gateway_class()
