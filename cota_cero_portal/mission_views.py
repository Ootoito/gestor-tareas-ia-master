"""Portal-only assignment and explicit acceptance; no game mutation."""
from uuid import uuid4
from datetime import timedelta
from django.utils import timezone
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe
from django.views.decorators.vary import vary_on_cookie

from .services import mando_autorizado, plaza_autorizada
from .forms_mando import ComunicadoForm
from .models import MisionMando, DestinatarioComunicado, AceptacionMisionMando, SeguimientoMisionMando
from .command_missions import MAX_BYTES, inspect_file, assign, accept
from .mission_tracking import TERMINAL


class AssignmentForm(ComunicadoForm):
    archivo = forms.FileField(label="Archivo JSON de misión")
    confirmar = forms.BooleanField(required=False, label="Confirmo la asignación; he validado el escenario en el editor.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key in ("prioridad", "asunto", "texto"):
            del self.fields[key]
        if self.data.get("accion") == "validar":
            # A preview does not need recipients.
            self.fields["destinatarios"].required = False

    def clean(self):
        if self.data.get("accion") == "validar":
            return forms.Form.clean(self)
        data = super().clean()
        if self.data.get("accion") != "asignar" or not data.get("confirmar"):
            raise forms.ValidationError("Confirma explícitamente la asignación.")
        return data

    def clean_archivo(self):
        file = self.cleaned_data["archivo"]
        if file.size > MAX_BYTES:
            raise forms.ValidationError("El archivo supera 512 KiB.")
        return file.read(MAX_BYTES + 1)


def denied(request):
    return render(request, "cota_cero_portal/mando_denegado.html", status=403)


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def assignments(request):
    if not mando_autorizado(request.user):
        return denied(request)
    form = AssignmentForm(request.POST if request.method == "POST" else None,
                          request.FILES if request.method == "POST" else None,
                          initial={"identificador": uuid4()})
    preview = None
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            if request.POST.get("accion") == "validar":
                title, document, digest = inspect_file(data["archivo"])
                preview = {"title": title, "digest": digest}
            else:
                mission = assign(actor=request.user, identifier=data["identificador"],
                    raw=data["archivo"], recipients=[u.pk for u in data["destinatarios"]],
                    all_players=data["todos"])
                return redirect("cota_cero_portal:mision_mando", identificador=mission.pk)
        except PermissionError:
            return denied(request)
        except ValueError as exc:
            form.add_error(None, str(exc))
    page = Paginator(MisionMando.objects.select_related("comunicado").order_by(
        "-comunicado__creado_en", "-pk"), 20).get_page(request.GET.get("page"))
    return render(request, "cota_cero_portal/misiones_mando.html",
                  {"form": form, "preview": preview, "page": page},
                  status=400 if request.method == "POST" and form.errors else 200)


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_safe
def assignment_detail(request, identificador):
    if not mando_autorizado(request.user):
        return denied(request)
    mission = get_object_or_404(MisionMando.objects.select_related("comunicado"), pk=identificador)
    recipients = mission.comunicado.destinatarios.select_related("usuario", "aceptacion_mision")
    recipients = list(recipients.prefetch_related("aceptacion_mision__intentos"))
    cutoff = timezone.now() - timedelta(seconds=120)
    for row in recipients:
        row.attempts = list(row.aceptacion_mision.intentos.all()) if hasattr(row, "aceptacion_mision") else []
        for attempt in row.attempts:
            attempt.fresh = attempt.actual and attempt.observada_en >= cutoff
    return render(request, "cota_cero_portal/mision_mando.html",
                  {"mission": mission, "recipients": recipients})


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_safe
def player_assignments(request):
    if not plaza_autorizada(request.user):
        return denied(request)
    rows = DestinatarioComunicado.objects.filter(usuario=request.user,
        comunicado__mision_mando__validacion="VALID").select_related(
        "comunicado__mision_mando", "aceptacion_mision").order_by("-comunicado__creado_en", "-pk")
    page = Paginator(rows.prefetch_related("aceptacion_mision__intentos"), 20).get_page(request.GET.get("page"))
    for row in page:
        row.attempts = list(row.aceptacion_mision.intentos.all()) if hasattr(row, "aceptacion_mision") else []
    return render(request, "cota_cero_portal/misiones_asignadas.html", {"page": page})


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_http_methods(["POST"])
@csrf_protect
def accept_assignment(request, identificador):
    try:
        accept(actor=request.user, identifier=identificador)
    except PermissionError:
        return denied(request)
    except LookupError:
        raise Http404
    except ValueError:
        return HttpResponse("Responde desde Comunicaciones del juego.", status=409)
    return redirect("cota_cero_portal:misiones_asignadas")


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_safe
def download_assignment(request, identificador):
    if not plaza_autorizada(request.user):
        return denied(request)
    row = get_object_or_404(AceptacionMisionMando.objects.select_related(
        "destino__comunicado__mision_mando"), destino__usuario=request.user,
        destino__comunicado_id=identificador, destino__comunicado__mision_mando__validacion="VALID")
    mission = row.destino.comunicado.mision_mando
    response = HttpResponse(mission.documento, content_type="application/json")
    response["Content-Disposition"] = f'attachment; filename="mision-{identificador}.json"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_safe
def download_report(request, intento_id):
    rows = SeguimientoMisionMando.objects.filter(estado__in=TERMINAL).select_related(
        "aceptacion__destino__usuario", "aceptacion__destino__comunicado__mision_mando")
    if not mando_autorizado(request.user):
        if not plaza_autorizada(request.user):
            return denied(request)
        rows = rows.filter(aceptacion__destino__usuario=request.user)
    attempt = get_object_or_404(rows, pk=intento_id)
    destination = attempt.aceptacion.destino
    data = attempt.datos
    labels = {"FULL_SUCCESS": "Éxito completo", "SUCCESS": "Misión cumplida",
              "SUCCESS_WITH_PENDING_OPTIONALS": "Éxito con secundarios pendientes"}
    states = {"COMPLETED": "Completado", "ACTIVE": "Activo", "PENDING": "Pendiente",
              "FAILED": "Fallido", "SKIPPED": "No realizado"}
    lines = ["COTA CERO | INFORME DE MISIÓN FICTICIA",
             destination.comunicado.mision_mando.titulo,
             "Comandante: " + destination.usuario.get_username(),
             "Intento: " + attempt.sesion,
             "Recepción del resultado: " + attempt.observada_en.isoformat(),
             "Resultado: " + labels.get(data["assessment"], attempt.get_estado_display()),
             f"Obligatorios: {data['required_completed']}/{data['required_total']}",
             f"Secundarios: {data['optional_completed']}/{data['optional_total']}",
             f"Tiempo simulado: {data['elapsed_seconds']:.1f} s", "", "OBJETIVOS"]
    for item in data["objectives"]:
        closed = item["finished_at_seconds"]
        lines.append(f"{item['title']} | {'Obligatorio' if item['required'] else 'Secundario'}"
                     f" | {states[item['state']]} | Cierre: {closed if closed is not None else '—'} s")
    response = HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="informe-mando-{attempt.pk}.txt"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
