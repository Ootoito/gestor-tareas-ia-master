from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, HttpResponseNotAllowed
from django.db import transaction
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse

from .instance_plan import InstancePlanError
from .models import ControlMotor, PlazaJugador, RolAlmirante, RegistroSubmarino
from .services import es_administrador_tecnico
from .motor_control import SolicitudObsoleta, solicitar_motor
from .motor_status import read_status


@admin.register(PlazaJugador)
class PlazaJugadorAdmin(admin.ModelAdmin):
    list_display = ("numero", "usuario", "actualizada_en")
    readonly_fields = ("numero", "actualizada_en")
    fields = ("numero", "usuario", "actualizada_en")
    list_select_related = ("usuario",)
    actions = None
    change_list_template = "admin/cota_cero_portal/plazajugador/change_list.html"

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        return [
            path("instancias/", self.admin_site.admin_view(self.panel_instancias),
                 name="cota_cero_portal_panel_instancias"),
        ] + super().get_urls()

    def panel_instancias(self, request):
        if not self.has_module_permission(request):
            raise PermissionDenied
        if request.method == "POST":
            try:
                with transaction.atomic():
                    control = solicitar_motor(
                        plaza_numero=int(request.POST.get("slot", "")),
                        usuario_id=int(request.POST.get("user_id", "")),
                        accion=request.POST.get("action", ""),
                        administrador=request.user,
                    )
                    self.log_change(
                        request, PlazaJugador.objects.get(numero=int(request.POST["slot"])),
                        f"Solicitud de motor {request.POST['action']} para usuario {control.usuario_id}."
                    )
            except (SolicitudObsoleta, InstancePlanError):
                return HttpResponse("La plaza o el estado ha cambiado. Recarga el panel.", status=409)
            except ValueError:
                return HttpResponse("Solicitud no válida.", status=400)
            messages.success(request, "Solicitud registrada. El gestor del servidor debe aplicarla.")
            return redirect(reverse("admin:cota_cero_portal_panel_instancias"))
        if request.method not in ("GET", "HEAD"):
            return HttpResponseNotAllowed(["GET", "HEAD", "POST"])
        plazas = list(PlazaJugador.objects.select_related("usuario").order_by("numero"))
        if [p.numero for p in plazas] != [1, 2, 3, 4, 5]:
            return HttpResponse("Registro de plazas incoherente.", status=409)
        ctrls = {c.usuario_id: c for c in ControlMotor.objects.filter(
            usuario_id__in=[p.usuario_id for p in plazas if p.usuario_id is not None])}
        observed = read_status()
        state_names = {"running": "En ejecución", "stopped": "Detenido",
                       "starting": "Arrancando", "stopping": "Deteniéndose",
                       "failed": "Error", "unprovisioned": "Sin preparar"}
        rows = []
        for p in plazas:
            ctrl = ctrls.get(p.usuario_id)
            active = bool(p.usuario_id and p.usuario.is_active)
            info = observed.get(str(p.usuario_id), {})
            rows.append({"plaza": p, "active": active,
                         "desired": active and (ctrl is None or ctrl.ejecutar),
                         "state": state_names.get(info.get("state"), "Sin datos recientes") if p.usuario_id else "—",
                         "memory_mib": round(info["memory_bytes"] / 2**20, 1) if info.get("memory_bytes") is not None else None,
                         "cpu_s": round(info["cpu_ns"] / 1e9, 1) if info.get("cpu_ns") is not None else None,
                         "restarts": info.get("restarts"),
                         "restart_result": {"done": "Reinicio aplicado",
                             "failed": "Reinicio fallido",
                             "indeterminate": "Reinicio no confirmado"}.get(info.get("restart_result"), "")
                             if ctrl and ctrl.reinicio_token and str(ctrl.reinicio_token) == info.get("restart_token") else "",
                         "change_url": reverse("admin:cota_cero_portal_plazajugador_change", args=[p.pk])})
        return TemplateResponse(request, "admin/cota_cero_portal/plazajugador/instancias.html", {
            **self.admin_site.each_context(request), "title": "COTA CERO — Gestión de instancias",
            "opts": self.model._meta, "rows": rows,
            "occupied": sum(p.usuario_id is not None for p in plazas),
        })


@admin.register(RolAlmirante)
class RolAlmiranteAdmin(admin.ModelAdmin):
    """Solo administradores técnicos conceden o revocan el mando."""

    list_display = ("usuario", "activo", "actualizado_en", "actualizado_por")
    list_filter = ("activo",)
    list_select_related = ("usuario", "actualizado_por")
    fields = ("usuario", "activo", "actualizado_en", "actualizado_por")
    readonly_fields = ("actualizado_en", "actualizado_por")
    actions = None

    def has_module_permission(self, request):
        return es_administrador_tecnico(request.user)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, "usuario") if obj else self.readonly_fields

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "usuario":
            from django.contrib.auth import get_user_model
            kwargs["queryset"] = get_user_model()._default_manager.filter(is_active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        obj.actualizado_por = request.user
        super().save_model(request, obj, form, change)


@admin.register(RegistroSubmarino)
class RegistroSubmarinoAdmin(admin.ModelAdmin):
    """El mando consulta; solo administración técnica mantiene el registro."""

    list_display = ("numeral", "modelo", "usuario", "actualizado_en")
    list_select_related = ("usuario", "actualizado_por")
    fields = ("usuario", "numeral", "modelo", "actualizado_en", "actualizado_por")
    readonly_fields = ("actualizado_en", "actualizado_por")
    actions = None

    def has_module_permission(self, request):
        return es_administrador_tecnico(request.user)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, "usuario") if obj else self.readonly_fields

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "usuario":
            from django.contrib.auth import get_user_model
            kwargs["queryset"] = get_user_model()._default_manager.filter(
                is_active=True, plaza_cota_cero__numero__range=(1, 5))
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        obj.actualizado_por = request.user
        super().save_model(request, obj, form, change)
