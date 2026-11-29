from urllib.parse import unquote, urlparse

import cloudinary.uploader
from django.conf import settings


class CloudinaryConfigError(RuntimeError):
    """Error lanzado cuando faltan credenciales válidas de Cloudinary."""


def _cloudinary_credentials():
    """Obtiene las credenciales de Cloudinary desde settings de Django."""
    cloudinary_url = (getattr(settings, 'CLOUDINARY_URL', '') or '').strip()
    if cloudinary_url:
        parsed = urlparse(cloudinary_url)
        if (
            parsed.scheme != 'cloudinary'
            or not parsed.hostname
            or not parsed.username
            or not parsed.password
        ):
            raise CloudinaryConfigError('CLOUDINARY_URL tiene un formato inválido.')
        return {
            'cloud_name': parsed.hostname,
            'api_key': unquote(parsed.username),
            'api_secret': unquote(parsed.password),
        }

    cloud_name = (getattr(settings, 'CLOUDINARY_CLOUD_NAME', '') or '').strip()
    api_key = (getattr(settings, 'CLOUDINARY_API_KEY', '') or '').strip()
    api_secret = (getattr(settings, 'CLOUDINARY_API_SECRET', '') or '').strip()
    if cloud_name and api_key and api_secret:
        return {
            'cloud_name': cloud_name,
            'api_key': api_key,
            'api_secret': api_secret,
        }

    raise CloudinaryConfigError(
        'Configura CLOUDINARY_URL (o CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY y CLOUDINARY_API_SECRET) para subir imágenes.',
    )


def upload_trip_image(image_file):
    """Sube una imagen promocional de viaje a Cloudinary y retorna su URL y public_id."""
    credentials = _cloudinary_credentials()
    folder = (getattr(settings, 'CLOUDINARY_FOLDER', '') or 'viajes').strip()
    image_file.seek(0)
    result = cloudinary.uploader.upload(
        image_file,
        folder=folder,
        resource_type='image',
        **credentials,
    )
    secure_url = result.get('secure_url') or result.get('url')
    public_id = result.get('public_id')
    if not secure_url or not public_id:
        raise ValueError('Cloudinary no devolvió una URL y public_id válidos.')
    return {
        'url': secure_url,
        'public_id': public_id,
    }


def delete_trip_image(public_id):
    """Elimina una imagen promocional de Cloudinary usando su public_id."""
    if not public_id:
        return
    credentials = _cloudinary_credentials()
    cloudinary.uploader.destroy(
        public_id,
        resource_type='image',
        invalidate=True,
        **credentials,
    )
