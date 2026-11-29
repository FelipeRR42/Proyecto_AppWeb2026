from django.urls import path

from .notificacion_views import (
    NotificacionDetailView,
    NotificacionListCreateView,
    NotificacionReadView,
    NotificacionUnreadCountView,
)


urlpatterns = [
    path('notificaciones/', NotificacionListCreateView.as_view(), name='notificaciones-list-create'),
    path(
        'notificaciones/sin-leer/',
        NotificacionUnreadCountView.as_view(),
        name='notificaciones-unread-count',
    ),
    path(
        'notificaciones/<str:notificacion_id>/leer/',
        NotificacionReadView.as_view(),
        name='notificaciones-read',
    ),
    path(
        'notificaciones/<str:notificacion_id>/',
        NotificacionDetailView.as_view(),
        name='notificaciones-detail',
    ),
]
