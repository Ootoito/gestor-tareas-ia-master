import os

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import render
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .services import plaza_autorizada
from .motor_control import motor_deseado


class AccesoCotaCero(LoginView):
    template_name = "cota_cero_portal/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        # No aceptar redirecciones arbitrarias de clientes.
        return str(reverse_lazy("cota_cero_portal:home"))


class SalirCotaCero(LogoutView):
    next_page = reverse_lazy("cota_cero_portal:login")

    def get_success_url(self):
        return str(reverse_lazy("cota_cero_portal:login"))


@never_cache
@require_safe
@login_required(login_url="cota_cero_portal:login")
def home(request):
    plaza = plaza_autorizada(request.user)
    if plaza is None:
        return render(request, "cota_cero_portal/home.html", {"plaza": None}, status=403)
    return render(request, "cota_cero_portal/home.html", {"plaza": plaza,
        "motor_deseado": motor_deseado(request.user.pk),
        "online_enabled": os.environ.get("COTA_CERO_ONLINE_ENABLED") == "1"})
