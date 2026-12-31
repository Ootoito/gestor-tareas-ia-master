"""Persistent fictional bulletin queue; independent of game sessions."""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from uuid import UUID

from .models import ComunicadoMando, DestinatarioComunicado, PlazaJugador
from .services import mando_autorizado

MAX_UNREAD = 100
MAX_HISTORY = 5000
PRIORITIES = {"NORMAL", "PRIORITY", "URGENT"}


def authorized_recipients():
    return PlazaJugador.objects.filter(numero__range=(1, 5), usuario__is_active=True)


def valid_text(value, limit, multiline=False):
    return (type(value) is str and value.strip() and len(value) <= limit
            and not any((ord(c) < 32 and not (multiline and c in "\n\t"))
                        or 0x7f <= ord(c) <= 0x9f or 0xd800 <= ord(c) <= 0xdfff
                        for c in value))


@transaction.atomic
def send_bulletin(*, actor, identifier, priority, subject, body, recipients, all_players):
    if not mando_autorizado(actor):
        raise PermissionError
    if (not isinstance(identifier, UUID) or priority not in PRIORITIES
            or not valid_text(subject, 120) or not valid_text(body, 4000, True)):
        raise ValueError("Comunicado inválido.")
    # Serialize selection and quotas across senders by locking the five plazas.
    plazas = list(PlazaJugador.objects.select_for_update().filter(
        numero__range=(1, 5)).order_by("numero"))
    active = set(authorized_recipients().values_list("usuario_id", flat=True))
    previous = ComunicadoMando.objects.filter(pk=identifier).first()
    if previous is not None:
        old_ids = set(previous.destinatarios.values_list("usuario_id", flat=True))
        if (previous.autor_id == actor.pk and previous.prioridad == priority
                and previous.asunto == subject and previous.texto == body
                and previous.para_todos == all_players
                and (all_players or old_ids == set(recipients))):
            return previous
        raise ValueError("La solicitud ya fue utilizada.")
    selected = active if all_players else set(recipients)
    if not plazas or not selected or not selected <= active:
        raise ValueError("Selecciona comandantes actualmente autorizados.")
    if ComunicadoMando.objects.count() >= MAX_HISTORY:
        raise ValueError("Historial de comunicados lleno. Consulta con administración.")
    for uid in selected:
        if DestinatarioComunicado.objects.filter(usuario_id=uid, leido_en__isnull=True).exclude(comunicado__mision_mando__validacion="INVALID").count() >= MAX_UNREAD:
            raise ValueError("Un destinatario tiene demasiados comunicados sin leer.")
    comunicado = ComunicadoMando.objects.create(
        identificador=identifier, autor=actor, firma=actor.get_username(), para_todos=all_players,
        prioridad=priority, asunto=subject, texto=body)
    DestinatarioComunicado.objects.bulk_create([
        DestinatarioComunicado(comunicado=comunicado, usuario_id=uid) for uid in sorted(selected)])
    return comunicado


def pending_batches():
    """Only not-yet-read messages for still-authorized accounts."""
    from django.db.models import Case, When, Value, IntegerField
    result = {}
    for uid in authorized_recipients().values_list("usuario_id", flat=True):
        rows = (DestinatarioComunicado.objects.filter(usuario_id=uid, leido_en__isnull=True)
                .filter(Q(comunicado__mision_mando__isnull=True) |
                        Q(comunicado__mision_mando__validacion="VALID"))
                .select_related("comunicado")
                .annotate(rank=Case(When(comunicado__prioridad="URGENT", then=Value(0)),
                                    When(comunicado__prioridad="PRIORITY", then=Value(1)),
                                    default=Value(2), output_field=IntegerField()))
                .order_by("rank", "comunicado__creado_en", "comunicado_id")[:MAX_UNREAD])
        result[str(uid)] = [{"id": str(r.comunicado_id), "priority": r.comunicado.prioridad,
                             "subject": r.comunicado.asunto, "body": r.comunicado.texto}
                            for r in rows]
    return result


@transaction.atomic
def apply_receipts(user_id, receipts):
    # All rows must correspond to this still-authorized account; no regression.
    if type(user_id) is not int or not authorized_recipients().filter(usuario_id=user_id).exists():
        raise ValueError("Destinatario no autorizado.")
    if type(receipts) is not list or len(receipts) > MAX_UNREAD:
        raise ValueError("Acuses inválidos.")
    seen = set()
    now = timezone.now()
    for item in receipts:
        if type(item) is not dict or set(item) != {"id", "state"} or item["state"] not in ("PENDING", "RECEIVED", "READ"):
            raise ValueError("Acuse inválido.")
        identifier = item["id"]
        if type(identifier) is not str or str(UUID(identifier)) != identifier or identifier in seen:
            raise ValueError("Acuse inválido.")
        seen.add(identifier)
        row = DestinatarioComunicado.objects.select_for_update().filter(
            comunicado_id=identifier, usuario_id=user_id).first()
        if row is None:
            raise ValueError("Comunicado no corresponde al destinatario.")
        changed = []
        if item["state"] in ("RECEIVED", "READ") and row.recibido_en is None:
            row.recibido_en = now
            changed.append("recibido_en")
        if item["state"] == "READ" and row.leido_en is None:
            row.leido_en = now
            changed.append("leido_en")
        if changed:
            row.save(update_fields=changed)
