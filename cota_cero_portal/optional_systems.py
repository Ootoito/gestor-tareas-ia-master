"""Declarative fictional game equipment, independent of propulsion.

This file is mirrored between the simulator and portal. It changes no
station behaviour, measurements, physics or resource consumption.
"""

# Ordered, stable identifiers; no quantitative sensor performance.
SYSTEM_KEYS = (
    "sonar_passive", "sonar_active", "periscope_optical", "mast_optronic",
    "radar", "radio_mast", "radio_buoy", "navigation_chart",
    "navigation_instruments", "safety_monitoring",
)

# Only software features already offered to legacy profiles. Unknown
# equipment is not described as absent, nor claimed to work.
_LEGACY_AVAILABLE = frozenset((
    "sonar_passive", "sonar_active", "radio_mast", "radio_buoy",
    "navigation_chart", "navigation_instruments", "safety_monitoring",
))


def validate_installed_systems(value):
    """Require a complete boolean declaration; no defaults for new profiles."""
    if type(value) is not dict or set(value) != set(SYSTEM_KEYS):
        raise ValueError("La declaración de sistemas debe incluir exactamente todos los equipos.")
    if any(type(value[key]) is not bool for key in SYSTEM_KEYS):
        raise ValueError("La presencia de cada sistema debe ser un booleano.")
    return {key: value[key] for key in SYSTEM_KEYS}


def system_declarations(parameters):
    """Return a fresh projection, never rewrite a published document."""
    if "installed_systems" in parameters:
        declared = validate_installed_systems(parameters["installed_systems"])
        return {key: {"installed": declared[key], "origin": "DECLARED"} for key in SYSTEM_KEYS}
    return {key: {"installed": True if key in _LEGACY_AVAILABLE else None,
                  "origin": "INFERRED" if key in _LEGACY_AVAILABLE else "UNSPECIFIED"}
            for key in SYSTEM_KEYS}


def system_states(parameters, operational=None):
    """Pure projection of optional explicit runtime health, not a simulator.

    No health is inferred from installation. Future runtime code must supply
    observations for installed systems only. Absence and unknown are distinct.
    """
    declarations = system_declarations(parameters)
    if operational is None:
        operational = {}
    if type(operational) is not dict or any(
        key not in declarations or declarations[key]["installed"] is not True
        or type(value) is not bool for key, value in operational.items()
    ):
        raise ValueError("Estado operativo incompatible con los sistemas instalados.")
    result = {}
    for key, item in declarations.items():
        installed = item["installed"]
        state = ("UNSPECIFIED" if installed is None else
                 "NOT_INSTALLED" if not installed else
                 "INSTALLED_UNASSESSED" if key not in operational else
                 "OPERATIONAL" if operational[key] else "INOPERATIVE")
        result[key] = {**item, "state": state}
    return result
