from bson import ObjectId
from rest_framework import serializers


class AudienciaWriteSerializer(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=('todos', 'viaje', 'fecha', 'pasajeros'))
    id_viaje = serializers.CharField(required=False, max_length=24)
    fecha = serializers.DateField(required=False, input_formats=('%Y-%m-%d',))
    ids_pasajeros = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
    )

    def validate(self, attrs):
        tipo = attrs['tipo']
        if tipo == 'viaje':
            viaje_id = attrs.get('id_viaje')
            if not ObjectId.is_valid(viaje_id):
                raise serializers.ValidationError({
                    'id_viaje': 'Indica un identificador de viaje válido.',
                })
            if 'fecha' in attrs or 'ids_pasajeros' in attrs:
                raise serializers.ValidationError(
                    'La audiencia por viaje no admite filtros adicionales.',
                )
        elif tipo == 'fecha' and 'fecha' not in attrs:
            raise serializers.ValidationError({'fecha': 'Indica la fecha del evento.'})
        elif tipo == 'fecha':
            if 'id_viaje' in attrs or 'ids_pasajeros' in attrs:
                raise serializers.ValidationError(
                    'La audiencia por fecha no admite filtros adicionales.',
                )
        elif tipo == 'pasajeros':
            if not attrs.get('ids_pasajeros'):
                raise serializers.ValidationError({
                    'ids_pasajeros': 'Selecciona al menos un pasajero.',
                })
            if 'id_viaje' in attrs or 'fecha' in attrs:
                raise serializers.ValidationError(
                    'La audiencia por pasajeros no admite filtros adicionales.',
                )
        elif any(field in attrs for field in ('id_viaje', 'fecha', 'ids_pasajeros')):
            raise serializers.ValidationError(
                'La audiencia para todos no admite filtros adicionales.',
            )
        return attrs


class DestinatarioWriteSerializer(serializers.Serializer):
    id_pasajero = serializers.IntegerField(min_value=1)
    leido = serializers.BooleanField(required=False, default=False)


class NotificacionWriteSerializer(serializers.Serializer):
    titulo = serializers.CharField(max_length=200)
    cuerpo = serializers.CharField()
    destinatarios = serializers.ListField(
        child=DestinatarioWriteSerializer(),
        required=False,
    )
    audiencia = AudienciaWriteSerializer(required=False)

    def validate(self, attrs):
        if 'audiencia' in attrs and 'destinatarios' in attrs:
            raise serializers.ValidationError(
                'Usa audiencia o destinatarios, pero no ambos.',
            )
        return attrs

class NotificacionReadSerializer(serializers.Serializer):
    id_notificacion = serializers.SerializerMethodField()
    id_admin = serializers.SerializerMethodField()
    nombre_admin = serializers.SerializerMethodField()
    titulo = serializers.CharField()
    cuerpo = serializers.CharField()
    fecha_creacion = serializers.DateTimeField()
    audiencia = serializers.SerializerMethodField()
    destinatarios = serializers.SerializerMethodField()

    def get_id_notificacion(self, notificacion) -> str:
        return str(notificacion['_id'])

    def get_id_admin(self, notificacion) -> str:
        return str(notificacion['administrador']['id_admin'])

    def get_nombre_admin(self, notificacion) -> str:
        return notificacion['administrador']['nombre']

    def get_audiencia(self, notificacion):
        return notificacion.get('audiencia')

    def get_destinatarios(self, notificacion) -> list[dict[str, str | bool]]:
        return [
            {
                'id_pasajero': str(destinatario['id_pasajero']),
                'leido': destinatario['leido'],
            }
            for destinatario in notificacion.get('destinatarios', [])
        ]
