"""Desired state and admin commands; never executes operating-system actions."""
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction

from .instance_plan import InstancePlanError, instance_spec, MAX_PLAYERS
from .models import ControlMotor, PlazaJugador


class SolicitudObsoleta(ValueError):
    pass


def motor_deseado(usuario_id):
    # Existing authorized players keep their current default behavior.
    return not ControlMotor.objects.filter(usuario_id=usuario_id, ejecutar=False).exists()


@transaction.atomic
def solicitar_motor(*, plaza_numero, usuario_id, accion, administrador):
    if not (administrador.is_active and administrador.is_staff and administrador.is_superuser):
        raise PermissionError("No autorizado")
    if accion not in ("start", "stop", "restart"):
        raise ValueError("Acción no válida")
    if type(plaza_numero) is not int or type(usuario_id) is not int:
        raise ValueError("Identificador no válido")
    instance_spec(usuario_id, plaza_numero)
    # Lock the registry before binding the request to its current owner.
    plazas = {p.numero: p for p in PlazaJugador.objects.select_for_update().order_by("numero")}
    if sorted(plazas) != list(range(1, MAX_PLAYERS + 1)):
        raise InstancePlanError("Registro de plazas incoherente")
    if plazas[plaza_numero].usuario_id != usuario_id or not get_user_model().objects.filter(
        pk=usuario_id, is_active=True
    ).exists():
        raise SolicitudObsoleta("La plaza ha cambiado o el usuario está inactivo.")
    control, _ = ControlMotor.objects.select_for_update().get_or_create(usuario_id=usuario_id)
    if accion == "restart" and not control.ejecutar:
        raise SolicitudObsoleta("Activa el motor antes de solicitar un reinicio.")
    control.ejecutar = accion != "stop"
    control.reinicio_token = uuid.uuid4() if accion == "restart" else None
    control.solicitado_por = administrador
    # Never use the wall clock as a concurrency token.
    control.revision_solicitud += 1
    control.save()
    return control


def build_control_plan():
    """Single SQL snapshot; revoked/inactive users never appear as desired instances."""
    rows = list(PlazaJugador.objects.order_by("numero").values_list(
        "numero", "usuario_id", "usuario__is_active",
        "usuario__control_motor_cota_cero__ejecutar",
        "usuario__control_motor_cota_cero__reinicio_token",
    ))
    if [r[0] for r in rows] != list(range(1, MAX_PLAYERS + 1)):
        raise InstancePlanError("Registro de plazas incoherente")
    instances, assigned = [], set()
    for slot, uid, active, ejecutar, token in rows:
        if uid is None:
            continue
        spec = instance_spec(uid, slot)
        if uid in assigned or type(active) is not bool:
            raise InstancePlanError("Asignación incoherente")
        assigned.add(uid)
        if not active:
            continue
        running = ejecutar is not False
        instances.append({**spec, "desired_running": running,
                          "restart_token": str(token) if running and token else None})
    return {"schema_version": 1, "max_players": MAX_PLAYERS, "instances": instances}
