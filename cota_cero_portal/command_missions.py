"""Bounded transport check for current-version fictional narrative game files.

The simulator remains the authority for semantic and bathymetric validation.
No file path, executable instructions, or simulation control is accepted here.
"""
import hashlib
import json
from django.db import transaction
from django.utils import timezone
from .command_bulletins import send_bulletin, valid_text
from .models import MisionMando, AceptacionMisionMando, DestinatarioComunicado, PlazaJugador, ComunicadoMando
from .services import mando_autorizado, plaza_autorizada

MAX_BYTES = 524288
MAX_ASSIGNMENTS = 100
ROOT = {"format", "version", "title", "briefing", "duration_seconds",
        "initial", "zones", "objectives", "triggers"}
CONDITIONS = {
    "IN_ZONE": {"zone_id"}, "HOLD_ZONE": {"zone_id", "seconds"},
    "ELAPSED": {"seconds"}, "OBJECTIVE_COMPLETED": {"objective_id"},
    "MESSAGE_READ": {"message_id"}, "REPORT_SENT": {"message_id"},
    "CHOICE_SELECTED": {"message_id", "choice_id"},
}


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Campos JSON repetidos.")
        result[key] = value
    return result


def fail():
    raise ValueError("El archivo no tiene el formato narrativo admitido. Valídalo en el editor de COTA CERO.")


def keys(value, expected):
    if type(value) is not dict or set(value) != expected:
        fail()


def rows(value):
    if type(value) is not list or len(value) > 32:
        fail()
    return value


def kind(value, options):
    if type(value) is not dict or type(value.get("kind")) is not str or value["kind"] not in options:
        fail()
    return value["kind"]


def condition(value):
    k = kind(value, CONDITIONS)
    keys(value, {"kind"} | CONDITIONS[k])


def inspect_file(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Archivo vacío o superior a 512 KiB.")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        keys(data, ROOT)
        if (data["format"] != "COTA_CERO_MISSION_DRAFT" or type(data["version"]) is not int
                or data["version"] != 5 or not valid_text(data["title"], 100)
                or not valid_text(data["briefing"].replace("\r\n", "\n").replace("\r", "\n"), 4000, True)
                or type(data["duration_seconds"]) is not int or not 60 <= data["duration_seconds"] <= 604800):
            fail()
        keys(data["initial"], {"model_id", "latitude", "longitude", "heading_deg",
                               "speed_kn", "depth_m", "battery_percent", "fuel_percent", "aip_percent"})
        for row in rows(data["zones"]):
            keys(row, {"id", "name", "latitude", "longitude", "radius_m", "visible"})
        for row in rows(data["objectives"]):
            keys(row, {"id", "name", "description", "required", "requires", "condition"})
            condition(row["condition"])
        if not any(row["required"] is True for row in data["objectives"]):
            fail()
        for row in rows(data["triggers"]):
            keys(row, {"id", "name", "condition", "action"})
            condition(row["condition"])
            action = row["action"]
            k = kind(action, {"REVEAL_ZONE", "MESSAGE"})
            if k == "REVEAL_ZONE":
                keys(action, {"kind", "zone_id"})
            else:
                keys(action, {"kind", "subject", "body", "response"})
                response = action["response"]
                rk = kind(response, {"NONE", "REPORT", "CHOICE"})
                keys(response, {"kind", "options"} if rk == "CHOICE" else {"kind"})
                if rk == "CHOICE":
                    if not 2 <= len(rows(response["options"])) <= 4:
                        fail()
                    for option in response["options"]:
                        keys(option, {"id", "label"})
        document = json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if len(document) > MAX_BYTES:
            fail()
    except (UnicodeError, RecursionError, TypeError, AttributeError, OverflowError, ValueError) as exc:
        raise ValueError("JSON de misión inválido o formato no admitido. Valídalo primero en el editor.") from exc
    return data["title"], document, hashlib.sha256(document.encode("ascii")).hexdigest()


@transaction.atomic
def assign(*, actor, identifier, raw, recipients, all_players):
    if not mando_autorizado(actor):
        raise PermissionError
    title, document, digest = inspect_file(raw)
    list(PlazaJugador.objects.select_for_update().filter(numero__range=(1, 5)).order_by("numero"))
    if (ComunicadoMando.objects.filter(pk=identifier).exists()
            and not MisionMando.objects.filter(pk=identifier).exists()):
        raise ValueError("La solicitud ya fue utilizada.")
    briefing = json.loads(document)["briefing"].replace("\r\n", "\n").replace("\r", "\n")
    intro = ("Nueva misión ficticia del Centro de Mando. Lee el comunicado y acepta o rechaza "
             "desde Comunicaciones. La respuesta se transmitirá cuando haya enlace. "
             "La partida actual no se modifica hasta que decidas iniciar la misión.\n\n"
             "BRIEFING\n")
    room = 4000 - len(intro)
    body = intro + (briefing if len(briefing) <= room else briefing[:room-45] + "\n[Briefing completo disponible en el portal]")
    bulletin = send_bulletin(actor=actor, identifier=identifier, priority="PRIORITY",
        subject="Misión asignada: " + title,
        body=body,
        recipients=recipients, all_players=all_players)
    previous = MisionMando.objects.filter(pk=bulletin.pk).first()
    if previous:
        if previous.huella != digest or previous.documento != document:
            raise ValueError("La solicitud ya fue utilizada con otro archivo.")
        return previous
    # Do not silently convert an unrelated bulletin into an assignment.
    if MisionMando.objects.count() >= MAX_ASSIGNMENTS:
        raise ValueError("El archivo de misiones de Mando está lleno. Consulta administración.")
    return MisionMando.objects.create(comunicado=bulletin, titulo=title, documento=document, huella=digest)


@transaction.atomic
def accept(*, actor, identifier):
    if not plaza_autorizada(actor):
        raise PermissionError
    row = DestinatarioComunicado.objects.select_for_update().filter(
        usuario=actor, comunicado_id=identifier, comunicado__mision_mando__validacion="VALID").first()
    if row is None:
        raise LookupError
    accepted = AceptacionMisionMando.objects.filter(destino=row).first()
    if accepted is None:
        raise ValueError("Responde desde Comunicaciones del juego.")
    if accepted.iniciada_en is None:
        accepted.solicitada_en = timezone.now()
        accepted.save(update_fields=["solicitada_en"])
    return accepted
