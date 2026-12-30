"""Registro de flota de solo lectura para mandos del juego.

La identidad de flota es declarada en el portal, no telemetría ni identidad
de una partida. Nunca se consultan guardados ni sockets de jugadores.
"""
from .instance_plan import MAX_PLAYERS
from .models import PlazaJugador
from .motor_status import read_status


STATE_LABELS = {
    "running": "En ejecución",
    "stopped": "Detenido",
    "starting": "Arrancando",
    "stopping": "Deteniéndose",
    "failed": "Error",
    "unprovisioned": "Sin preparar",
}


def fleet_rows():
    plazas = PlazaJugador.objects.filter(
        numero__range=(1, MAX_PLAYERS), usuario__is_active=True,
    ).select_related(
        "usuario", "usuario__control_motor_cota_cero",
        "usuario__registro_submarino_cota_cero",
    ).order_by("numero")
    observed = read_status()
    rows = []
    for plaza in plazas:
        usuario = plaza.usuario
        registro = getattr(usuario, "registro_submarino_cota_cero", None)
        control = getattr(usuario, "control_motor_cota_cero", None)
        state = observed.get(str(usuario.pk), {}).get("state")
        if state not in STATE_LABELS:
            state = "unknown"
        rows.append({
            "user_id": usuario.pk,
            "plaza": plaza.numero,
            "comandante": usuario.get_username(),
            "numeral": registro.numeral if registro else None,
            "modelo": registro.modelo if registro else None,
            "state": state,
            "state_label": STATE_LABELS.get(state, "Sin datos recientes"),
            "desired": control is None or control.ejecutar,
        })
    return rows
