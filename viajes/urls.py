from django.urls import path

from .views import ViajeCancelView, ViajeDetailView, ViajeListCreateView


urlpatterns = [
	path('', ViajeListCreateView.as_view(), name='viajes-list-create'),
	path('<str:viaje_id>/cancelar/', ViajeCancelView.as_view(), name='viajes-cancelar'),
	path('<str:viaje_id>/', ViajeDetailView.as_view(), name='viajes-detail'),
]