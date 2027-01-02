"""Pure presentation layout for optional game equipment, mirrored in the portal.

No measurements, performance, runtime commands or state changes. A declared
profile can be displayed as a design or as the active game configuration.
"""
from .optional_systems import system_declarations

# Stable groups; core navigation, energy and safety logic are never removed.
GROUPS = (
    ("helm", "Timonel", "/timonel", True, (
        ("navigation_instruments", "Instrumentación de navegación", True),
        ("safety_monitoring", "Presentación de supervisión de seguridad", True),
    )),
    ("energy", "Energía", "/energia", True, ()),
    ("chart", "Carta mundial", "/carta", False, (
        ("navigation_chart", "Carta de navegación", True),
    )),
    ("sonar", "Sonar", "/sonar", False, (
        ("sonar_passive", "Sonar pasivo", True),
        ("sonar_active", "Sonar activo", True),
    )),
    ("communications", "Comunicaciones", "/comunicaciones", True, (
        ("radio_mast", "Antena de mástil", True),
        ("radio_buoy", "Antena de boya", True),
    )),
    ("observation", "Observación exterior", None, False, (
        ("periscope_optical", "Periscopio óptico", False),
        ("mast_optronic", "Mástil optrónico", False),
        ("radar", "Radar", False),
    )),
)

STATE_LABELS = {
    "LEGACY": "Función disponible actualmente (inferida)",
    "PLANNED": "Instalado · disponible al iniciar partida",
    "AVAILABLE": "Instalado · función disponible",
    "ABSENT": "No instalado",
    "UNKNOWN": "Sin especificar",
    "UNIMPLEMENTED": "Instalado · sin interfaz implementada",
}
GROUP_LABELS = {
    "CORE": "Estación básica conservada",
    "AVAILABLE": "Disponible actualmente",
    "PREVIEW": "Disponible según diseño",
    "ABSENT": "No instalada",
    "UNIMPLEMENTED": "Sin interfaz implementada",
    "UNKNOWN": "Sin equipamiento especificado",
}


def station_layout(parameters, *, active=False):
    """Return a fresh layout. Never infer installation or health for v4.

    `href` is provided for existing playable station pages, not declared designs.
    `visible_in_design` is the proposed layout, independent of activation.
    Communications retain the historical log and helm retains core controls.
    There is no route for external observation yet.
    """
    declarations = system_declarations(parameters)
    declared = "installed_systems" in parameters
    preview = declared and not active
    groups = []
    for key, label, route, core, definitions in GROUPS:
        systems = []
        for system, title, interface in definitions:
            item = declarations[system]
            installed = item["installed"]
            state = ("UNKNOWN" if installed is None else
                     "ABSENT" if not installed else
                     "UNIMPLEMENTED" if not interface else
                     "PLANNED" if preview else "AVAILABLE" if declared else "LEGACY")
            systems.append({"key": system, "label": title, **item,
                            "state": state, "state_label": STATE_LABELS[state],
                            "visible_in_design": installed is True and interface})
        visible = core or any(item["visible_in_design"] for item in systems)
        state = ("CORE" if core else
                 "PREVIEW" if visible and preview else
                 "AVAILABLE" if visible else
                 "UNIMPLEMENTED" if any(item["state"] == "UNIMPLEMENTED" for item in systems) else
                 "UNKNOWN" if any(item["state"] == "UNKNOWN" for item in systems) else "ABSENT")
        groups.append({"key": key, "label": label, "core": core,
                       "state": state, "state_label": GROUP_LABELS[state],
                       "visible_in_design": visible,
                       "href": route if visible and not preview else None,
                       "systems": systems})
    return {"preview": preview, "groups": groups}
