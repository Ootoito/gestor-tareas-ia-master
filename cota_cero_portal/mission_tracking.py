"""Validate and persist observations received exclusively through the manager."""
import math
from uuid import UUID
from django.db import transaction
from django.utils import timezone
from .command_bulletins import authorized_recipients
from .mission_bridge import SESSION, DIGEST
from .models import AceptacionMisionMando, SeguimientoMisionMando

TERMINAL = {"COMPLETED", "FAILED", "ABORTED", "EXPIRED"}
KEYS = {"id", "digest", "session_id", "start_session_id", "paused", "state",
        "elapsed_seconds", "time_limit_seconds", "remaining_seconds",
        "required_total", "required_completed", "optional_total", "optional_completed",
        "end_reason", "assessment", "objectives"}
OBJECTIVE = {"objective_id", "title", "required", "state",
             "activated_at_seconds", "finished_at_seconds"}


def seconds(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 604801


def valid_row(row):
    if type(row) is not dict or set(row) != KEYS:
        raise ValueError("Observación inválida")
    if (type(row["id"]) is not str or str(UUID(row["id"])) != row["id"]
            or type(row["digest"]) is not str or not DIGEST.fullmatch(row["digest"])
            or any(type(row[k]) is not str or not SESSION.fullmatch(row[k])
                   for k in ("session_id", "start_session_id"))
            or type(row["paused"]) is not bool
            or row["state"] not in TERMINAL | {"ACTIVE"}
            or any(not seconds(row[k]) for k in ("elapsed_seconds", "remaining_seconds", "time_limit_seconds"))):
        raise ValueError("Observación inválida")
    for group in ("required", "optional"):
        total, done = row[group + "_total"], row[group + "_completed"]
        if type(total) is not int or type(done) is not int or not 0 <= done <= total <= 32:
            raise ValueError("Contadores inválidos")
    if row["state"] == "ACTIVE":
        if row["assessment"] is not None or row["end_reason"] is not None:
            raise ValueError("Estado activo inválido")
    else:
        expected = ({"SUCCESS", "FULL_SUCCESS", "SUCCESS_WITH_PENDING_OPTIONALS"}
                    if row["state"] == "COMPLETED" else {row["state"]})
        if row["assessment"] not in expected:
            raise ValueError("Resultado inválido")
        if row["end_reason"] not in {"OBJECTIVES_COMPLETED", "COMPLETED_BY_PLAYER",
                "TIME_LIMIT_AFTER_SUCCESS", "REQUIRED_OBJECTIVE_FAILED", "RESTRICTION_VIOLATED",
                "EXTERNAL_FAILURE", "ABORTED_BY_PLAYER", "TIME_LIMIT"}:
            raise ValueError("Cierre inválido")
    objectives = row["objectives"]
    if type(objectives) is not list or len(objectives) > 32:
        raise ValueError("Objetivos inválidos")
    seen = set()
    for item in objectives:
        if (type(item) is not dict or set(item) != OBJECTIVE
                or type(item["objective_id"]) is not str or not 0 < len(item["objective_id"]) <= 80
                or item["objective_id"] in seen or type(item["title"]) is not str
                or not 0 < len(item["title"]) <= 200 or type(item["required"]) is not bool
                or item["state"] not in {"PENDING", "ACTIVE", "COMPLETED", "FAILED", "SKIPPED"}
                or any(item[k] is not None and not seconds(item[k])
                       for k in ("activated_at_seconds", "finished_at_seconds"))):
            raise ValueError("Objetivo inválido")
        seen.add(item["objective_id"])
    for required, group in ((True, "required"), (False, "optional")):
        subset = [o for o in objectives if o["required"] is required]
        if (len(subset) != row[group + "_total"] or
                sum(o["state"] == "COMPLETED" for o in subset) != row[group + "_completed"]):
            raise ValueError("Contadores contradictorios")
    return row


@transaction.atomic
def apply_tracking(uid, payload):
    if type(uid) is not int or not authorized_recipients().filter(usuario_id=uid).exists():
        raise ValueError("Cuenta no autorizada")
    if type(payload) is not dict or set(payload) != {"current", "terminal"}:
        raise ValueError("Lote inválido")
    terminals = payload["terminal"]
    if type(terminals) is not list or len(terminals) > 5:
        raise ValueError("Lote inválido")
    current = None if payload["current"] is None else valid_row(payload["current"])
    rows = [valid_row(r) for r in terminals]
    if any(r["state"] not in TERMINAL for r in rows):
        raise ValueError("Informe no final")
    if len({r["session_id"] for r in rows}) != len(rows):
        raise ValueError("Informe duplicado")
    now = timezone.now()
    # Lock accepted rows before touching observations for this account.
    accepted = {str(a.destino.comunicado_id): a for a in
        AceptacionMisionMando.objects.select_for_update().filter(destino__usuario_id=uid)
        .select_related("destino__comunicado__mision_mando")}
    SeguimientoMisionMando.objects.filter(aceptacion__destino__usuario_id=uid, actual=True).update(actual=False)
    for row in rows + ([current] if current else []):
        a = accepted.get(row["id"])
        if a is None:
            raise ValueError("Asignación no aceptada")
        mission = a.destino.comunicado.mision_mando
        if mission.validacion != "VALID" or mission.huella != row["digest"]:
            raise ValueError("Asignación no válida")
        if not a.iniciada_en:
            a.iniciada_en, a.sesion_inicio = now, row["start_session_id"]
            a.save(update_fields=["iniciada_en", "sesion_inicio"])
        elif a.sesion_inicio != row["start_session_id"]:
            raise ValueError("Inicio contradictorio")
        actual = current is row
        old = SeguimientoMisionMando.objects.filter(aceptacion=a, sesion=row["session_id"]).first()
        if old is not None and old.estado in TERMINAL:
            if old.datos != row:
                raise ValueError("Resultado final contradictorio")
            if actual:
                old.actual = True
                old.save(update_fields=["actual"])
            continue
        SeguimientoMisionMando.objects.update_or_create(aceptacion=a, sesion=row["session_id"],
            defaults={"estado": row["state"], "actual": actual, "observada_en": now, "datos": row})
    return [r["session_id"] for r in rows]
