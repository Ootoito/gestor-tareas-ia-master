from django.urls import path
from . import gateway, views

app_name = "cota_cero_portal"

urlpatterns = [
    path("_interno/verificar/", gateway.verificar, name="gateway_verificar"),
    path("identidad/", gateway.identidad_jugador, name="identidad_jugador"),
    path("csrf/", gateway.csrf_jugador, name="csrf_jugador"),
    path("mando/", views.centro_mando, name="centro_mando"),
    path("mando/comunicados/", views.comunicados_mando, name="comunicados_mando"),
    path("mando/comunicados/<uuid:identificador>/", views.comunicado_mando, name="comunicado_mando"),
    path("mando/submarinos/<int:usuario_id>/", views.ficha_submarino, name="ficha_submarino"),
    path("", views.home, name="home"),
    path("login/", views.AccesoCotaCero.as_view(), name="login"),
    path("logout/", views.SalirCotaCero.as_view(), name="logout"),
]
