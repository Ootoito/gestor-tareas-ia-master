"""Private queue of onboard assignment decisions, scoped to authorized players."""
from uuid import UUID
from django.db import transaction
from django.utils import timezone
from .command_bulletins import authorized_recipients, valid_text
from .models import DestinatarioComunicado, AceptacionMisionMando, RespuestaMisionMando


def decision_jobs():
    result = {}
    for uid in authorized_recipients().values_list("usuario_id", flat=True):
        rows = DestinatarioComunicado.objects.filter(usuario_id=uid,
            comunicado__mision_mando__validacion="VALID").select_related("aceptacion_mision", "respuesta_mision")
        result[str(uid)] = [{"id": str(row.comunicado_id), "state":
            "ACCEPTED" if hasattr(row, "aceptacion_mision") else
            "REJECTED" if hasattr(row, "respuesta_mision") else "PENDING"} for row in rows]
    return result


@transaction.atomic
def apply_decisions(uid, rows):
    if (type(uid) is not int or not authorized_recipients().filter(usuario_id=uid).exists()
            or type(rows) is not list or len(rows) > 100):
        raise ValueError("Lote inválido")
    seen = set()
    for row in rows:
        if type(row) is not dict or set(row) != {"id", "decision", "body", "request_id"}:
            raise ValueError("Respuesta inválida")
        for field in ("id", "request_id"):
            if type(row[field]) is not str or str(UUID(row[field])) != row[field]:
                raise ValueError("Identidad inválida")
        if (row["id"] in seen or row["decision"] not in ("ACCEPT", "REJECT")
                or not valid_text(row["body"], 2000, True)):
            raise ValueError("Respuesta inválida")
        seen.add(row["id"])
        target = DestinatarioComunicado.objects.select_for_update().filter(usuario_id=uid,
            comunicado_id=row["id"], comunicado__mision_mando__validacion="VALID").first()
        if target is None:
            raise ValueError("Asignación no autorizada")
        prior = RespuestaMisionMando.objects.filter(destino=target).first()
        if prior:
            if (prior.decision, prior.texto, str(prior.solicitud)) != (row["decision"], row["body"], row["request_id"]):
                raise ValueError("Respuesta contradictoria")
            continue
        if AceptacionMisionMando.objects.filter(destino=target).exists():
            raise ValueError("Asignación ya aceptada")
        if RespuestaMisionMando.objects.filter(solicitud=row["request_id"]).exists():
            raise ValueError("Solicitud ya utilizada")
        # A trusted onboard reply proves actual receipt and reading, even if the
        # previous bulletin acknowledgement was delayed.
        now = timezone.now()
        target.recibido_en = target.recibido_en or now
        target.leido_en = target.leido_en or now
        target.save(update_fields=["recibido_en", "leido_en"])
        RespuestaMisionMando.objects.create(destino=target, decision=row["decision"],
             texto=row["body"], solicitud=row["request_id"])
        if row["decision"] == "ACCEPT":
            AceptacionMisionMando.objects.create(destino=target, solicitada_en=now)
    return [row["id"] for row in rows]
