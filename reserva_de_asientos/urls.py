from django.urls import path

from .payment_views import (
    PaymentNotificationView,
    ReembolsoReintentarView,
    ReservaConfirmarPagoView,
    ReservaPagoView,
    ReservaReembolsoView,
)
from .views import ReservaCancelView, ReservaDetailView, ReservaListCreateView


urlpatterns = [
    path('reservas/', ReservaListCreateView.as_view(), name='reservas-list-create'),
    path(
        'reservas/<str:reserva_id>/pagar/',
        ReservaPagoView.as_view(),
        name='reservas-pagar',
    ),
    path(
        'reservas/<str:reserva_id>/pagos/<str:pago_id>/confirmar/',
        ReservaConfirmarPagoView.as_view(),
        name='reservas-pago-confirmar',
    ),
    path(
        'reservas/<str:reserva_id>/reembolso/',
        ReservaReembolsoView.as_view(),
        name='reservas-reembolso',
    ),
    path(
        'reservas/<str:reserva_id>/reembolsos/<str:reembolso_id>/reintentar/',
        ReembolsoReintentarView.as_view(),
        name='reservas-reembolso-reintentar',
    ),
    path(
        'pagos/notificaciones/<str:provider>/',
        PaymentNotificationView.as_view(),
        name='pagos-notificaciones',
    ),
    path(
        'reservas/<str:reserva_id>/cancelar/',
        ReservaCancelView.as_view(),
        name='reservas-cancelar',
    ),
    path('reservas/<str:reserva_id>/', ReservaDetailView.as_view(), name='reservas-detail'),
]
