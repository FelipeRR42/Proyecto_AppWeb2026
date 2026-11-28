from bson import ObjectId
from rest_framework import serializers


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown_fields = set(data) - set(self.fields)
            if unknown_fields:
                raise serializers.ValidationError({
                    field: ['Campo no permitido.']
                    for field in sorted(unknown_fields)
                })
        return super().to_internal_value(data)


class ReservaWriteSerializer(StrictSerializer):
    id_viaje = serializers.CharField(
        max_length=24,
        help_text='ObjectId de MongoDB del viaje.',
    )
    tipo_viaje = serializers.ChoiceField(choices=('ida', 'ida_vuelta'))
    asientos = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
        help_text='Números de asiento que se bloquearán por cinco minutos.',
    )
    direccion_retorno = serializers.CharField(
        max_length=200,
        allow_blank=True,
        allow_null=True,
        required=False,
    )

    def validate_asientos(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError('No se permiten asientos repetidos.')
        return value

    def validate_id_viaje(self, value):
        if not ObjectId.is_valid(value):
            raise serializers.ValidationError('Debe ser un ObjectId válido.')
        return ObjectId(value)


class ReservaUpdateSerializer(StrictSerializer):
    tipo_viaje = serializers.ChoiceField(
        choices=('ida', 'ida_vuelta'),
        required=False,
    )
    asientos = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
        required=False,
    )
    direccion_retorno = serializers.CharField(
        max_length=200,
        allow_blank=True,
        allow_null=True,
        required=False,
    )

    def validate_asientos(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError('No se permiten asientos repetidos.')
        return value


class PaymentNotificationPayloadSerializer(serializers.Serializer):
    operation = serializers.ChoiceField(
        choices=('payment', 'refund'),
        required=False,
        default='payment',
    )
    provider_reference = serializers.CharField(max_length=200)
    status = serializers.ChoiceField(choices=('succeeded', 'failed'))


class ReembolsoReadSerializer(serializers.Serializer):
    id_reembolso = serializers.CharField(required=False, allow_null=True)
    estado = serializers.CharField(required=False, allow_null=True)
    monto = serializers.IntegerField(required=False, allow_null=True)
    moneda = serializers.CharField(required=False, allow_null=True)
    referencia_proveedor = serializers.CharField(
        source='provider_reference',
        required=False,
        allow_null=True,
    )
    fecha_solicitud = serializers.DateTimeField(required=False, allow_null=True)
    fecha_actualizacion = serializers.DateTimeField(required=False, allow_null=True)


class PagoReadSerializer(serializers.Serializer):
    id_pago = serializers.CharField(required=False, allow_null=True)
    proveedor = serializers.CharField(required=False, allow_null=True)
    estado = serializers.CharField(required=False, allow_null=True)
    monto = serializers.IntegerField(required=False, allow_null=True)
    moneda = serializers.CharField(required=False, allow_null=True)
    referencia_proveedor = serializers.CharField(
        source='provider_reference',
        required=False,
        allow_null=True,
    )
    url_pago = serializers.URLField(
        source='checkout_url',
        required=False,
        allow_null=True,
    )
    fecha_creacion = serializers.DateTimeField(required=False, allow_null=True)
    fecha_actualizacion = serializers.DateTimeField(required=False, allow_null=True)
    reembolso = ReembolsoReadSerializer(required=False, allow_null=True)


class ReservaReadSerializer(serializers.Serializer):
    id_reserva = serializers.SerializerMethodField()
    id_pasajero = serializers.SerializerMethodField()
    id_viaje = serializers.SerializerMethodField()
    fecha_reserva = serializers.DateTimeField()
    estado = serializers.CharField()
    tipo_viaje = serializers.CharField()
    direccion_retorno = serializers.CharField(allow_null=True, allow_blank=True)
    nombre_pasajero = serializers.SerializerMethodField()
    pagos = PagoReadSerializer(many=True, required=False)
    asientos_reservados = serializers.ListField(
        child=serializers.DictField(),
        required=False,
    )
    bloqueado_hasta = serializers.DateTimeField(required=False, allow_null=True)
    fecha_confirmacion = serializers.DateTimeField(required=False, allow_null=True)
    fecha_cancelacion = serializers.DateTimeField(required=False, allow_null=True)

    def get_id_reserva(self, reserva) -> str:
        return str(reserva['_id'])

    def get_id_pasajero(self, reserva) -> str | None:
        titular = reserva.get('pasajero_titular')
        if titular is None:
            return None
        return str(titular['id_pasajero'])

    def get_id_viaje(self, reserva) -> str | None:
        viaje = reserva.get('viaje_reservado')
        if viaje is None:
            return None
        return str(viaje['id_viaje_reservado'])

    def get_nombre_pasajero(self, reserva) -> str | None:
        titular = reserva.get('pasajero_titular') or {}
        return titular.get('nombre_completo')
