"""Read-only desired instance inventory derived from the five Django slots.

This module neither creates OS users/directories nor starts/stops services.
Paths and names are derived only from a validated integer Django user PK.
"""
from pathlib import PurePosixPath

from .models import PlazaJugador


MAX_PLAYERS = 5
MAX_USER_ID = 2**63 - 1
SCHEMA_VERSION = 1
USERS_DIR = PurePosixPath("/var/lib/cota_cero/users")
RUNTIME_DIR = PurePosixPath("/run")


class InstancePlanError(ValueError):
    """The slot registry is inconsistent; do not generate a deployment plan."""


def instance_spec(user_id, slot):
    if type(user_id) is not int or not 1 <= user_id <= MAX_USER_ID:
        raise InstancePlanError("Identificador de usuario fuera del rango admitido.")
    if type(slot) is not int or not 1 <= slot <= MAX_PLAYERS:
        raise InstancePlanError("Número de plaza fuera del límite admitido.")
    uid = str(user_id)
    return {
        "user_id": uid,
        "slot": slot,
        "service": f"cota-cero@{uid}.service",
        "os_user": f"ccu{uid}",
        "save_dir": str(USERS_DIR / uid / "saves"),
        "socket": str(RUNTIME_DIR / f"cota-cero-{uid}" / "uvicorn.sock"),
    }


def build_instance_plan():
    # One query: one consistent inventory of slots and the related users.
    rows = list(PlazaJugador.objects.order_by("numero").values_list(
        "numero", "usuario_id", "usuario__is_active"
    ))
    if [row[0] for row in rows] != list(range(1, MAX_PLAYERS + 1)):
        raise InstancePlanError("El registro debe tener exactamente las cinco plazas 1–5.")

    slots, instances, assigned = [], [], set()
    for slot, user_id, is_active in rows:
        if user_id is None:
            slots.append({"slot": slot, "user_id": None, "status": "free"})
            continue
        spec = instance_spec(user_id, slot)
        if user_id in assigned or type(is_active) is not bool:
            raise InstancePlanError("El registro contiene una asignación de usuario incoherente.")
        assigned.add(user_id)
        slots.append({"slot": slot, "user_id": spec["user_id"],
                      "status": "authorized" if is_active else "inactive"})
        if is_active:
            instances.append(spec)

    return {
        "schema_version": SCHEMA_VERSION,
        "max_players": MAX_PLAYERS,
        "slots": slots,
        "instances": instances,
        "summary": {
            "authorized": len(instances),
            "free": sum(row["status"] == "free" for row in slots),
            "inactive": sum(row["status"] == "inactive" for row in slots),
        },
    }
