import os

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import render, redirect
from django.http import Http404
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe, require_http_methods
from django.views.decorators.vary import vary_on_cookie

from .services import plaza_autorizada, mando_autorizado, es_administrador_tecnico, diseno_submarinos_autorizado
from .motor_control import motor_deseado
from .fleet import fleet_rows
from .forms_mando import ComunicadoForm
from .command_bulletins import send_bulletin
from .models import ComunicadoMando, MensajeComandante
from django.core.paginator import Paginator
from django.views.decorators.csrf import csrf_protect
from uuid import uuid4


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
@vary_on_cookie
@require_safe
@login_required(login_url="cota_cero_portal:login")
def home(request):
    plaza = plaza_autorizada(request.user)
    mando = mando_autorizado(request.user)
    diseno = diseno_submarinos_autorizado(request.user)
    return render(request, "cota_cero_portal/home.html", {
        "plaza": plaza,
        "mando": mando,
        "diseno": diseno,
        "administrador_tecnico": es_administrador_tecnico(request.user),
        "motor_deseado": motor_deseado(request.user.pk) if plaza else False,
        "online_enabled": os.environ.get("COTA_CERO_ONLINE_ENABLED") == "1",
    }, status=200 if plaza or mando or diseno else 403)


@never_cache
@vary_on_cookie
@require_safe
@login_required(login_url="cota_cero_portal:login")
def centro_mando(request):
    if not mando_autorizado(request.user):
        return render(request, "cota_cero_portal/mando_denegado.html", status=403)
    rows = fleet_rows()
    return render(request, "cota_cero_portal/centro_mando.html", {
        "flota": rows,
        "correspondencia_sin_leer": MensajeComandante.objects.filter(leido_en__isnull=True).count(),
        "motores_activos": sum(row["state"] == "running" for row in rows),
        "administrador_tecnico": es_administrador_tecnico(request.user),
        "plaza": plaza_autorizada(request.user),
    })


@never_cache
@vary_on_cookie
@require_safe
@login_required(login_url="cota_cero_portal:login")
def ficha_submarino(request, usuario_id):
    if not mando_autorizado(request.user):
        return render(request, "cota_cero_portal/mando_denegado.html", status=403)
    if not 1 <= usuario_id <= 2**63 - 1:
        raise Http404
    row = next((row for row in fleet_rows() if row["user_id"] == usuario_id), None)
    if row is None:
        raise Http404
    return render(request, "cota_cero_portal/ficha_submarino.html", {"submarino": row})


@never_cache
@vary_on_cookie
@require_http_methods(["GET", "HEAD", "POST"])
@login_required(login_url="cota_cero_portal:login")
@csrf_protect
def comunicados_mando(request):
    if not mando_autorizado(request.user):
        return render(request, "cota_cero_portal/mando_denegado.html", status=403)
    form = ComunicadoForm(request.POST if request.method == "POST" else None,
                         initial={"identificador": uuid4(), "prioridad": "NORMAL"})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            comunicado = send_bulletin(
                actor=request.user, identifier=data["identificador"],
                priority=data["prioridad"], subject=data["asunto"], body=data["texto"],
                recipients=[u.pk for u in data["destinatarios"]], all_players=data["todos"])
        except PermissionError:
            return render(request, "cota_cero_portal/mando_denegado.html", status=403)
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            return redirect("cota_cero_portal:comunicado_mando", identificador=comunicado.pk)
    page = Paginator(ComunicadoMando.objects.prefetch_related("destinatarios"), 20).get_page(
        request.GET.get("page"))
    return render(request, "cota_cero_portal/comunicados_mando.html", {
        "form": form, "page": page,
    }, status=400 if request.method == "POST" else 200)


@never_cache
@vary_on_cookie
@require_safe
@login_required(login_url="cota_cero_portal:login")
def comunicado_mando(request, identificador):
    if not mando_autorizado(request.user):
        return render(request, "cota_cero_portal/mando_denegado.html", status=403)
    comunicado = ComunicadoMando.objects.filter(pk=identificador).first()
    if comunicado is None:
        raise Http404
    return render(request, "cota_cero_portal/comunicado_mando.html", {
        "comunicado": comunicado,
        "destinatarios": comunicado.destinatarios.select_related("usuario").order_by("usuario_id"),
    })
