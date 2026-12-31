"""Technical administration requests, using existing authorization and motor contract."""
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import render

from .admin_audit import audit
from .admin_operations_forms import RoleForm, FleetForm, MotorForm
from .admin_user_views import technical_admin, bound, target_for_update, render_form, success
from .instance_plan import MAX_PLAYERS, InstancePlanError
from .models import CuentaCotaCero, ControlMotor, PlazaJugador, RegistroSubmarino, RolAlmirante
from .motor_control import solicitar_motor, SolicitudObsoleta


def revision(instance, field):
    return getattr(instance, field).isoformat() if instance else "sin-registro"


def label(value):
    return "Habilitado" if value else "Deshabilitado"


@technical_admin
def change_role(request, user_id, role):
    with transaction.atomic():
        target = target_for_update(user_id)
        if role == "almirante":
            record = RolAlmirante.objects.filter(usuario=target).first()
            previous = bool(record and record.activo)
        else:
            record = CuentaCotaCero.objects.filter(usuario=target).first()
            previous = bool(record and record.diseno_submarinos)
        form = RoleForm(bound(request), initial={"activo": previous, "anterior": previous})
        status = 200
        if request.method == "POST" and form.is_valid():
            enabled = form.cleaned_data["activo"]
            if form.cleaned_data["anterior"] != previous:
                form.add_error(None, "El permiso ha cambiado. Recarga el listado.")
                status = 409
            elif enabled and not target.is_active:
                form.add_error("activo", "La cuenta está desactivada.")
            else:
                if enabled != previous:
                    if role == "almirante":
                        RolAlmirante.objects.update_or_create(usuario=target, defaults={
                            "activo": enabled, "actualizado_por": request.user})
                    else:
                        CuentaCotaCero.objects.update_or_create(usuario=target, defaults={"diseno_submarinos": enabled})
                    audit(request.user, target, "rol_" + role, f"{label(previous)} → {label(enabled)}")
                return success(request, "Permiso actualizado.", section="roles")
        description = ("Autoriza el Centro de Mando. No concede plaza ni administración técnica."
                       if role == "almirante" else
                       "Autoriza crear, editar y publicar versiones en el catálogo de submarinos; no habilita el administrador técnico, el mando ni una plaza.")
        return render_form(request, form, "Permiso de Almirante" if role == "almirante" else "Permiso de diseño de submarinos",
                           description, target, status, section="roles")


@technical_admin
def change_fleet(request, user_id):
    with transaction.atomic():
        slots = list(PlazaJugador.objects.select_for_update().order_by("numero"))
        if [p.numero for p in slots] != list(range(1, MAX_PLAYERS + 1)):
            return render(request, "cota_cero_portal/administracion_denegada.html", status=409)
        target = target_for_update(user_id)
        record = RegistroSubmarino.objects.filter(usuario=target).first()
        if record is None and not (target.is_active and any(p.usuario_id == target.pk for p in slots)):
            return render(request, "cota_cero_portal/administracion_denegada.html", status=403)
        stamp = revision(record, "actualizado_en")
        before = f"{record.numeral} / {record.modelo}" if record else "Sin registro"
        form = FleetForm(bound(request), instance=record or RegistroSubmarino(usuario=target), initial={"revision": stamp})
        status = 200
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["revision"] != stamp:
                form.add_error(None, "El registro ha cambiado. Recarga el listado.")
                status = 409
            else:
                try:
                    with transaction.atomic():
                        item = form.save(commit=False)
                        item.usuario = target
                        item.actualizado_por = request.user
                        item.save()
                        audit(request.user, target, "flota", f"{before} → {item.numeral} / {item.modelo}")
                    return success(request, "Registro de flota actualizado.", section="flota")
                except IntegrityError:
                    form.add_error("numeral", "El numeral ya existe o se ha producido un conflicto.")
                    status = 409
        return render_form(request, form, "Registro declarado de submarino",
                           "Este registro no modifica la partida ni define un modelo del catálogo. El numeral es único.",
                           target, status, section="flota")


@technical_admin
def change_motor(request, slot):
    with transaction.atomic():
        slots = list(PlazaJugador.objects.select_for_update().order_by("numero"))
        if [p.numero for p in slots] != list(range(1, MAX_PLAYERS + 1)):
            return render(request, "cota_cero_portal/administracion_denegada.html", status=409)
        if slot not in range(1, MAX_PLAYERS + 1):
            raise Http404
        user_id = slots[slot - 1].usuario_id
        if user_id is None:
            return render(request, "cota_cero_portal/administracion_denegada.html", status=409)
        target = target_for_update(user_id)
        if not target.is_active:
            return render(request, "cota_cero_portal/administracion_denegada.html", status=409)
        control = ControlMotor.objects.select_for_update().filter(usuario=target).first()
        stamp = str(control.revision_solicitud) if control else "sin-registro"
        desired = control is None or control.ejecutar
        form = MotorForm(bound(request), desired=desired, initial={"usuario_id": target.pk, "revision": stamp})
        status = 200
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["usuario_id"] != target.pk or form.cleaned_data["revision"] != stamp:
                form.add_error(None, "La plaza o la solicitud de motor ha cambiado. Recarga el listado.")
                status = 409
            else:
                action = form.cleaned_data["accion"]
                try:
                    solicitar_motor(plaza_numero=slot, usuario_id=target.pk, accion=action, administrador=request.user)
                    audit(request.user, target, "motor_" + action, f"Plaza {slot}. Solicitud registrada; ejecución pendiente del gestor.")
                    return success(request, "Solicitud registrada. El gestor del servidor debe aplicarla.", section="instancias")
                except (SolicitudObsoleta, InstancePlanError):
                    form.add_error(None, "La plaza o el estado ha cambiado. Recarga el listado.")
                    status = 409
        return render_form(request, form, f"Control de instancia · plaza {slot}",
                           "El panel solo registra una solicitud. Antes de detener o reiniciar, pide al jugador guardar: no se garantiza el progreso sin guardar.",
                           target, status, section="instancias")
