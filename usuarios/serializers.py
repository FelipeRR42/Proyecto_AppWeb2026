from rest_framework import serializers


class RegistroWriteSerializer(serializers.Serializer):
    nombre_completo = serializers.CharField(max_length=200)
    correo_electronico = serializers.EmailField()
    contrasenia = serializers.CharField(
        write_only=True,
        min_length=8,
        max_length=128,
        trim_whitespace=False,
    )
    telefono = serializers.CharField(max_length=20, required=False, allow_blank=True)
    direccion_retorno_predeterminada = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
    )


class UsuarioWriteSerializer(serializers.Serializer):
    nombre_completo = serializers.CharField(max_length=200)
    correo_electronico = serializers.EmailField()
    contrasenia = serializers.CharField(write_only=True, min_length=8, max_length=128)
    rol = serializers.ChoiceField(
        choices=('pasajero', 'administrador'),
        required=False,
    )
    perfil_pasajero = serializers.JSONField(required=False, allow_null=True)
    perfil_admin = serializers.JSONField(required=False, allow_null=True)


class UsuarioReadSerializer(serializers.Serializer):
    id = serializers.SerializerMethodField()
    nombre_completo = serializers.CharField()
    correo_electronico = serializers.EmailField()
    rol = serializers.CharField(required=False)
    perfil_pasajero = serializers.JSONField(required=False, allow_null=True)
    perfil_admin = serializers.JSONField(required=False, allow_null=True)
    archivado = serializers.BooleanField(required=False, default=False)

    def get_id(self, usuario) -> str:
        return str(usuario['_id'])


class PerfilUsuarioWriteSerializer(serializers.Serializer):
    nombre_completo = serializers.CharField(max_length=200)
    correo_electronico = serializers.EmailField(max_length=254)
    contrasenia = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)


class PasajeroWriteSerializer(PerfilUsuarioWriteSerializer):
    direccion_retorno_predeterminada = serializers.CharField(max_length=200)
    telefono = serializers.CharField(max_length=20)


class AdministradorWriteSerializer(PerfilUsuarioWriteSerializer):
    fecha_contratacion = serializers.DateField()
    telefono_corporativo = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
        default='',
    )


class LoginWriteSerializer(serializers.Serializer):
    correo_electronico = serializers.EmailField()
    contrasenia = serializers.CharField(write_only=True, trim_whitespace=False)


class PerfilPasajeroUpdateSerializer(serializers.Serializer):
    nombre_completo = serializers.CharField(max_length=200, required=False)
    correo_electronico = serializers.EmailField(max_length=254, required=False)
    telefono = serializers.CharField(max_length=20, required=False, allow_blank=True)
    direccion_retorno_predeterminada = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
    )
    contrasenia_actual = serializers.CharField(
        write_only=True,
        required=False,
        trim_whitespace=False,
    )
    contrasenia_nueva = serializers.CharField(
        write_only=True,
        required=False,
        min_length=8,
        max_length=128,
        trim_whitespace=False,
    )

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('Debes indicar al menos un dato para actualizar.')
        if ('contrasenia_actual' in attrs) != ('contrasenia_nueva' in attrs):
            raise serializers.ValidationError({
                'contrasenia_nueva': 'Ingresa la contraseña actual y la nueva contraseña.',
            })
        return attrs