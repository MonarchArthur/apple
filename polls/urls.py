from django.urls import path

from . import views

urlpatterns = [
    path("", views.flight_manager, name="flight_manager_home"),
    path("flights/", views.flight_manager, name="flight_manager"),
]
