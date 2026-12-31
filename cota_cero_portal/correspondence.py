"""Private per-player ingest and authorized replies through the bulletin queue."""
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone
from .command_bulletins import authorized_recipients, valid_text, send_bulletin, PRIORITIES
from .models import MensajeComandante, PlazaJugador
from .services import mando_autorizado

MAX_BATCH = 10
MAX_HISTORY = 5000


def lock_plazas():
    list(PlazaJugador.objects.select_for_update().filter(numero__range=(1, 5)).order_by("numero"))


@transaction.atomic
def receive_messages(uid, rows):
    lock_plazas()
    if type(uid) is not int or type(rows) is not list or len(rows) > MAX_BATCH:
        raise ValueError("Lote inválido.")
    plaza = authorized_recipients().select_related("usuario").filter(usuario_id=uid).first()
    if plaza is None:
        raise ValueError("Comandante no autorizado.")
    seen = set()
    for row in rows:
        if type(row) is not dict or set(row) != {"id", "kind", "subject", "body", "sent_at"}:
            raise ValueError("Mensaje inválido.")
        key = row["id"]
        if (type(key) is not str or str(UUID(key)) != key or key in seen
                or row["kind"] not in ("MESSAGE","REPORT")
                or not valid_text(row["subject"],120) or not valid_text(row["body"],4000,True)
                or type(row["sent_at"]) is not str or len(row["sent_at"]) > 40):
            raise ValueError("Mensaje inválido.")
        seen.add(key)
        stamp = datetime.fromisoformat(row["sent_at"])
        if stamp.utcoffset() != timedelta(0) or stamp.isoformat() != row["sent_at"]:
            raise ValueError("Fecha simulada inválida.")
        values = dict(tipo=row["kind"], asunto=row["subject"], texto=row["body"], enviado_simulado_en=stamp)
        prior = MensajeComandante.objects.filter(usuario_id=uid, solicitud=key).first()
        if prior:
            if any(getattr(prior,k) != v for k,v in values.items()):
                raise ValueError("Solicitud contradictoria.")
            continue
        if MensajeComandante.objects.count() >= MAX_HISTORY:
            raise ValueError("Historial de correspondencia lleno.")
        MensajeComandante.objects.create(usuario_id=uid, solicitud=key, firma=plaza.usuario.get_username(), **values)
    return [row["id"] for row in rows]


@transaction.atomic
def reply(*, actor, message_id, priority, body):
    if not mando_autorizado(actor):
        raise PermissionError
    if priority not in PRIORITIES or not valid_text(body,4000,True):
        raise ValueError("Respuesta inválida.")
    lock_plazas()
    message = MensajeComandante.objects.select_for_update().filter(pk=message_id).first()
    if message is None:
        raise LookupError
    if message.respuesta_id:
        previous = message.respuesta
        if previous.prioridad == priority and previous.texto == body:
            return previous
        raise ValueError("El mensaje ya tiene una respuesta.")
    if not authorized_recipients().filter(usuario_id=message.usuario_id).exists():
        raise ValueError("El comandante ya no tiene una plaza autorizada.")
    bulletin = send_bulletin(actor=actor, identifier=uuid4(), priority=priority,
        subject=("RE: " + message.asunto)[:120], body=body,
        recipients=[message.usuario_id], all_players=False)
    message.respuesta = bulletin
    message.leido_en = message.leido_en or timezone.now()
    message.save(update_fields=["respuesta","leido_en"])
    return bulletin
