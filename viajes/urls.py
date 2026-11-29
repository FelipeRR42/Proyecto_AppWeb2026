from django.urls import path

from .views import ViajeDetailView, ViajeImageView, ViajeListCreateView


urlpatterns = [
	path('', ViajeListCreateView.as_view(), name='viajes-list-create'),
	path('imagenes/<str:image_id>/', ViajeImageView.as_view(), name='viajes-image'),
	path('<str:viaje_id>/', ViajeDetailView.as_view(), name='viajes-detail'),
]