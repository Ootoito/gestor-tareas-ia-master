from django.urls import path
from . import gateway, views

app_name = "cota_cero_portal"

urlpatterns = [
    path("_interno/verificar/", gateway.verificar, name="gateway_verificar"),
    path("identidad/", gateway.identidad_jugador, name="identidad_jugador"),
    path("csrf/", gateway.csrf_jugador, name="csrf_jugador"),
    path("mando/", views.centro_mando, name="centro_mando"),
    path("", views.home, name="home"),
    path("login/", views.AccesoCotaCero.as_view(), name="login"),
    path("logout/", views.SalirCotaCero.as_view(), name="logout"),
]
