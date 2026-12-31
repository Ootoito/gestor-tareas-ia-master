"""Administrative workspace, separate from gameplay and command operations."""
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.decorators.vary import vary_on_cookie

from .fleet import STATE_LABELS
from .instance_plan import MAX_PLAYERS
from .models import PlazaJugador, RolAlmirante, RegistroSubmarino, AuditoriaAdministracion
from .admin_audit import ACTIONS
from .motor_status import read_status
from .services import es_administrador_tecnico


SECTIONS = (
    ("resumen", "Resumen", "administracion"),
    ("usuarios", "Usuarios y plazas", "administracion_usuarios"),
    ("roles", "Roles y permisos", "administracion_roles"),
    ("flota", "Registro de flota", "administracion_flota"),
    ("instancias", "Instancias", "administracion_instancias"),
    ("auditoria", "Auditoría", "administracion_auditoria"),
)


def instance_rows():
    plazas = {p.numero: p for p in PlazaJugador.objects.filter(
        numero__range=(1, MAX_PLAYERS)
    ).select_related("usuario", "usuario__control_motor_cota_cero")}
    observed = read_status()
    rows = []
    for number in range(1, MAX_PLAYERS + 1):
        plaza = plazas.get(number)
        user = plaza.usuario if plaza else None
        authorized = bool(user and user.is_active)
        control = getattr(user, "control_motor_cota_cero", None) if user else None
        desired = authorized and (control is None or control.ejecutar)
        info = observed.get(str(user.pk), {}) if user else {}
        state = info.get("state")
        state_label = STATE_LABELS.get(state, "Sin datos recientes") if user else "—"
        rows.append({
            "number": number, "user": user, "authorized": authorized,
            "desired": desired, "state": state, "state_label": state_label,
            "configured": plaza is not None,
            "restart_result": ({"done": "Reinicio aplicado", "failed": "Reinicio fallido",
                "indeterminate": "Reinicio no confirmado"}.get(info.get("restart_result"), "Reinicio sin confirmación reciente")
                if str(control.reinicio_token) == info.get("restart_token") else "Reinicio sin confirmación reciente")
                if control and control.reinicio_token else "",
            "memory_mib": round(info["memory_bytes"] / 2**20, 1) if info.get("memory_bytes") is not None else None,
        })
    return rows


def linked_users():
    return get_user_model().objects.filter(
        Q(plaza_cota_cero__numero__range=(1, MAX_PLAYERS))
        | Q(rol_almirante_cota_cero__isnull=False)
        | Q(registro_submarino_cota_cero__isnull=False)
        | Q(cuenta_cota_cero__isnull=False)
    ).select_related("plaza_cota_cero", "rol_almirante_cota_cero",
                     "registro_submarino_cota_cero", "cuenta_cota_cero").order_by("pk")


@never_cache
@vary_on_cookie
@login_required(login_url="cota_cero_portal:login")
@require_safe
def administration(request, section="resumen"):
    if not es_administrador_tecnico(request.user):
        return render(request, "cota_cero_portal/administracion_denegada.html", status=403)
    context = {"section": section, "sections": SECTIONS}
    if section in ("resumen", "instancias"):
        rows = instance_rows()
        context["instances"] = rows
        context["metrics"] = {
            "assigned": sum(row["user"] is not None for row in rows),
            "authorized": sum(row["authorized"] for row in rows),
            "requested": sum(row["desired"] for row in rows),
            "running": sum(row["state"] == "running" for row in rows),
            "unknown": sum(row["user"] is not None and
                           row["state"] not in STATE_LABELS for row in rows),
            "capacity": MAX_PLAYERS,
            "admirals": RolAlmirante.objects.filter(activo=True, usuario__is_active=True).count(),
            "fleet": RegistroSubmarino.objects.count(),
        }
    if section == "usuarios":
        from .admin_user_views import exclusive_editable
        qs = linked_users()
        search = request.GET.get("q", "").strip()[:150]
        if search:
            qs = qs.filter(username__icontains=search)
        page = Paginator(qs, 25).get_page(request.GET.get("page"))
        for user in page:
            user.cc_editable = exclusive_editable(user) and user.pk != request.user.pk
        context.update(page=page, search=search)
    elif section == "roles":
        context["page"] = Paginator(linked_users(), 25).get_page(request.GET.get("page"))
    elif section == "flota":
        context["page"] = Paginator(RegistroSubmarino.objects.select_related("usuario").order_by("numeral"), 25).get_page(request.GET.get("page"))
    elif section == "auditoria":
        qs = AuditoriaAdministracion.objects.all()
        search = request.GET.get("q", "").strip()[:150]
        action = request.GET.get("accion", "")
        if search:
            qs = qs.filter(Q(actor_nombre__icontains=search) | Q(usuario_nombre__icontains=search))
        if action in ACTIONS:
            qs = qs.filter(accion=action)
        else:
            action = ""
        page = Paginator(qs, 25).get_page(request.GET.get("page"))
        for row in page:
            row.action_label = ACTIONS.get(row.accion, row.accion)
        context.update(page=page, search=search, selected_action=action, audit_actions=ACTIONS.items())
    return render(request, "cota_cero_portal/administracion.html", context)
