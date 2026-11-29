from django.urls import path

from .views import (
    ReservaCancelView,
    ReservaDetailView,
    ReservaHistorialView,
    ReservaListCreateView,
)
from .webpay_views import WebpayPaymentInitView, WebpayReturnView


urlpatterns = [
    path('reservas/historial/', ReservaHistorialView.as_view(), name='reservas-historial'),
    path('reservas/', ReservaListCreateView.as_view(), name='reservas-list-create'),
    path(
        'reservas/<str:reserva_id>/pago/webpay/',
        WebpayPaymentInitView.as_view(),
        name='webpay-payment-init',
    ),
    path('webpay/retorno/', WebpayReturnView.as_view(), name='webpay-return'),
    path(
        'reservas/<str:reserva_id>/cancelar/',
        ReservaCancelView.as_view(),
        name='reservas-cancelar',
    ),
    path('reservas/<str:reserva_id>/', ReservaDetailView.as_view(), name='reservas-detail'),
]
