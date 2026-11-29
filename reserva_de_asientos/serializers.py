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
    tipo_viaje = serializers.ChoiceField(choices=('ida', 'ida_vuelta'))
    direccion_retorno = serializers.CharField(
        max_length=200,
        allow_blank=True,
        allow_null=True,
        required=False,
    )


class ReservaReadSerializer(serializers.Serializer):
    id_reserva = serializers.SerializerMethodField()
    id_pasajero = serializers.SerializerMethodField()
    id_viaje = serializers.SerializerMethodField()
    fecha_reserva = serializers.DateTimeField()
    estado = serializers.CharField()
    tipo_viaje = serializers.CharField()
    direccion_retorno = serializers.CharField(allow_null=True, allow_blank=True)
    asientos_reservados = serializers.ListField(
        child=serializers.DictField(),
        required=False,
    )
    bloqueado_hasta = serializers.DateTimeField(required=False, allow_null=True)
    monto_pagado = serializers.SerializerMethodField()
    fecha_pago = serializers.SerializerMethodField()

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

    def get_monto_pagado(self, reserva) -> int | None:
        if reserva.get('estado') != 'confirmada':
            return None
        amount = (reserva.get('pago_webpay') or {}).get('amount')
        return amount if isinstance(amount, int) else None

    def get_fecha_pago(self, reserva):
        if reserva.get('estado') != 'confirmada':
            return None
        return (reserva.get('pago_webpay') or {}).get('fecha_confirmacion')


class ViajeHistorialReadSerializer(serializers.Serializer):
    id_viaje = serializers.SerializerMethodField()
    titulo = serializers.CharField(required=False, allow_blank=True, default='Viaje')
    artista = serializers.CharField(required=False, allow_blank=True, default='')
    recinto = serializers.CharField(required=False, allow_blank=True, default='')
    origen = serializers.CharField(required=False, allow_blank=True, default='')
    destino = serializers.CharField(required=False, allow_blank=True, default='')
    fecha_evento = serializers.DateTimeField(required=False, allow_null=True)
    fecha_salida = serializers.DateTimeField(required=False, allow_null=True)
    fecha_retorno = serializers.DateTimeField(required=False, allow_null=True)

    def get_id_viaje(self, viaje) -> str:
        return str(viaje['_id'])


class ReservaHistorialReadSerializer(ReservaReadSerializer):
    viaje = serializers.SerializerMethodField()
    costo_estimado = serializers.SerializerMethodField()

    def get_viaje(self, reserva):
        id_viaje = self.get_id_viaje(reserva)
        if id_viaje is None:
            return None
        viaje = self.context.get('viajes', {}).get(id_viaje)
        if viaje is None:
            return None
        return ViajeHistorialReadSerializer(viaje).data

    def get_monto_pagado(self, reserva) -> int | None:
        monto_pagado = super().get_monto_pagado(reserva)
        if monto_pagado is not None:
            return monto_pagado
        if reserva.get('estado') != 'confirmada':
            return None
        pagos = reserva.get('pagos', [])
        montos = [
            pago.get('monto')
            for pago in pagos
            if isinstance(pago, dict)
            and pago.get('estado') in ('completado', 'confirmado', 'aprobado')
            and isinstance(pago.get('monto'), int)
        ]
        return sum(montos) if montos else None

    def get_fecha_pago(self, reserva):
        fecha_pago = super().get_fecha_pago(reserva)
        if fecha_pago is not None:
            return fecha_pago
        if reserva.get('estado') != 'confirmada':
            return None
        pagos = reserva.get('pagos', [])
        for pago in reversed(pagos):
            if (
                isinstance(pago, dict)
                and pago.get('estado') in ('completado', 'confirmado', 'aprobado')
            ):
                return pago.get('fecha_pago')
        return None

    def get_costo_estimado(self, reserva) -> int | None:
        if reserva.get('estado') != 'pendiente':
            return None
        id_viaje = self.get_id_viaje(reserva)
        viaje = self.context.get('viajes', {}).get(id_viaje)
        if viaje is None:
            return None
        price_field = (
            'precio_ida_y_vuelta'
            if reserva.get('tipo_viaje') == 'ida_vuelta'
            else 'precio_ida'
        )
        unit_price = viaje.get(price_field)
        seat_count = len(reserva.get('asientos_reservados', []))
        if not isinstance(unit_price, int) or seat_count < 1:
            return None
        return unit_price * seat_count
