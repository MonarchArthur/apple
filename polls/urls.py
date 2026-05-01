from django.urls import path

from . import views

urlpatterns = [
    path("flights/", views.flight_manager, name="flight_manager"),
]
