"""Bounded private queue for the trusted server-side instance manager."""
import re
from uuid import UUID
from django.db import transaction
from django.db.models.functions import Coalesce
from django.utils import timezone
from .command_bulletins import authorized_recipients
from .models import MisionMando, DestinatarioComunicado, AceptacionMisionMando

# Oldest validation jobs first; up to four recently requested offers.
# Any accepted mission can be prioritized explicitly from the portal.
MAX_VALIDATIONS = 1
MAX_OFFERS = 4
SESSION = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def job(mission, operation):
    return {"id": str(mission.pk), "digest": mission.huella,
            "document": mission.documento, "operation": operation}


def jobs():
    batches = {}
    for uid in authorized_recipients().values_list("usuario_id", flat=True):
        base = MisionMando.objects.filter(comunicado__destinatarios__usuario_id=uid)
        pending = base.filter(validacion="PENDING").order_by("comunicado__creado_en", "pk")[:MAX_VALIDATIONS]
        accepted = AceptacionMisionMando.objects.filter(destino__usuario_id=uid,
            iniciada_en__isnull=True, destino__comunicado__mision_mando__validacion="VALID"
        ).select_related("destino__comunicado__mision_mando").order_by(Coalesce("solicitada_en", "aceptada_en").desc(), "pk")[:MAX_OFFERS]
        batches[str(uid)] = [job(m, "validate") for m in pending] + [
            job(a.destino.comunicado.mision_mando, "offer") for a in accepted]
    return batches


@transaction.atomic
def apply_result(uid, row):
    if type(uid) is not int or not authorized_recipients().filter(usuario_id=uid).exists():
        raise ValueError("Cuenta no autorizada")
    if type(row) is not dict or set(row) != {"id", "digest", "operation", "state", "session_id"}:
        raise ValueError("Acuse inválido")
    if (type(row["id"]) is not str or str(UUID(row["id"])) != row["id"]
            or type(row["digest"]) is not str or not DIGEST.fullmatch(row["digest"])):
        raise ValueError("Acuse inválido")
    mission = MisionMando.objects.select_for_update().filter(pk=row["id"],
        comunicado__destinatarios__usuario_id=uid, huella=row["digest"]).first()
    if mission is None:
        raise ValueError("Asignación no autorizada")
    operation, state, session = row["operation"], row["state"], row["session_id"]
    if operation == "validate" and state in ("VALID", "INVALID") and session is None:
        if mission.validacion == "PENDING":
            mission.validacion = state
            mission.validada_en = timezone.now()
            mission.save(update_fields=["validacion", "validada_en"])
        elif mission.validacion != state:
            raise ValueError("Acuse contradictorio")
        return
    if operation != "offer" or mission.validacion != "VALID":
        raise ValueError("Operación inválida")
    accepted = AceptacionMisionMando.objects.select_for_update().filter(
        destino__comunicado_id=mission.pk, destino__usuario_id=uid).first()
    if accepted is None:
        raise ValueError("Misión no aceptada")
    if state in ("OFFERED", "INVALID") and session is None:
        return
    if state != "STARTED" or type(session) is not str or not SESSION.fullmatch(session):
        raise ValueError("Inicio inválido")
    if accepted.iniciada_en is None:
        accepted.iniciada_en = timezone.now()
        accepted.sesion_inicio = session
        accepted.save(update_fields=["iniciada_en", "sesion_inicio"])
    elif accepted.sesion_inicio != session:
        raise ValueError("Inicio contradictorio")
