"""Versions 1, 2, 3 and 4 of the fictional, inert COTA CERO catalogue document.

No execution, weapon trajectories, operating procedures, or real vessel data.
Names mirror legacy game parameters so a later adapter can be tested explicitly.
"""
from math import isfinite

from .optional_systems import validate_installed_systems

from django.core.exceptions import ValidationError

from .equipment_coverage import equipment_capabilities

SCHEMA_VERSION = 4
FAMILIES = (
    ("DE", "Diésel-eléctrico"),
    ("AIP", "Diésel-eléctrico / AIP"),
    ("NUC", "Nuclear"),
)

# Each entry: key, label, lower and upper bounds (game configuration limits).
# Bounds are software validation limits, not engineering specifications.
GROUPS = (
    ("Dimensiones y desplazamiento", (
        ("length_m", "Eslora (m)", 1, 1000),
        ("beam_m", "Manga (m)", 1, 500),
        ("surface_displacement_t", "Desplazamiento en superficie (t)", 1, 1000000),
        ("submerged_displacement_t", "Desplazamiento sumergido (t)", 1, 1000000),
    )),
    ("Propulsión y movimiento", (
        ("max_surface_speed_kn", "Velocidad máxima en superficie (kn)", 0.1, 100),
        ("max_submerged_speed_kn", "Velocidad máxima sumergido (kn)", 0.1, 100),
        ("acceleration_m_s2", "Aceleración de simulación (m/s²)", 0.001, 10),
        ("deceleration_m_s2", "Deceleración de simulación (m/s²)", 0.001, 10),
        ("passive_drag_time_constant_s", "Constante de inercia (s)", 0.1, 100000),
    )),
    ("Gobierno horizontal", (
        ("max_rudder_angle_deg", "Ángulo máximo de timón (°)", 0.1, 90),
        ("rudder_speed_deg_s", "Velocidad de timón (°/s)", 0.1, 100),
        ("max_turn_rate_deg_s", "Giro máximo de simulación (°/s)", 0.001, 90),
        ("turn_reference_speed_kn", "Velocidad de referencia (kn)", 0.1, 100),
        ("turn_inertia_time_constant_s", "Constante de giro (s)", 0.1, 100000),
    )),
    ("Planos e inclinación", (
        ("max_bow_plane_angle_deg", "Ángulo máximo de planos proa (°)", 0.1, 90),
        ("max_stern_plane_angle_deg", "Ángulo máximo de planos popa (°)", 0.1, 90),
        ("bow_plane_speed_deg_s", "Velocidad planos proa (°/s)", 0.1, 100),
        ("stern_plane_speed_deg_s", "Velocidad planos popa (°/s)", 0.1, 100),
        ("dive_plane_reference_speed_kn", "Velocidad de referencia de planos (kn)", 0.1, 100),
        ("max_pitch_angle_deg", "Inclinación longitudinal máxima (°)", 0.1, 90),
        ("max_pitch_rate_deg_s", "Variación máxima de inclinación (°/s)", 0.001, 90),
        ("pitch_inertia_time_constant_s", "Constante de inclinación (s)", 0.1, 100000),
    )),
    ("Lastre y flotabilidad", (
        ("main_ballast_capacity_t", "Capacidad de lastre principal (t)", 0.1, 1000000),
        ("ballast_flooding_time_s", "Tiempo de inundación (s)", 0.1, 100000),
        ("ballast_blowing_time_s", "Tiempo de soplado (s)", 0.1, 100000),
        ("neutral_ballast_percentage", "Lastre neutro (%)", 0, 100),
        ("vertical_inertia_time_constant_s", "Constante de movimiento vertical (s)", 0.1, 100000),
        ("max_buoyancy_ascent_speed_m_s", "Ascenso por flotabilidad (m/s)", 0.001, 100),
        ("max_buoyancy_descent_speed_m_s", "Descenso por flotabilidad (m/s)", 0.001, 100),
    )),
    ("Límites de profundidad del escenario", (
        ("periscope_depth_m", "Cota periscópica (m)", 0.1, 10000),
        ("caution_depth_m", "Profundidad de precaución (m)", 0.1, 10000),
        ("max_operating_depth_m", "Profundidad operativa máxima (m)", 0.1, 10000),
        ("collapse_depth_m", "Umbral de fallo del casco (m)", 0.1, 10000),
    )),
    ("Recursos y energía de simulación", (
        ("battery_capacity_kwh", "Capacidad de batería (kWh)", 0, 10000000),
        ("fuel_capacity_l", "Reserva de combustible (l)", 0, 10000000),
        ("aip_capacity_units", "Reserva AIP (unidades abstractas)", 0, 10000000),
        ("auxiliary_power_kw", "Consumo auxiliar (kW)", 0, 1000000),
        ("propulsion_power_at_10_kn_kw", "Carga de referencia de propulsión (kW)", 0.001, 1000000),
        ("diesel_power_kw", "Potencia diésel de simulación (kW)", 0, 1000000),
        ("diesel_fuel_l_per_hour", "Consumo diésel de simulación (l/h)", 0, 1000000),
        ("aip_power_kw", "Potencia AIP de simulación (kW)", 0, 1000000),
        ("aip_units_per_hour", "Consumo AIP (unidades/h)", 0, 1000000),
        ("nuclear_supply_units", "Reserva nuclear abstracta (unidades)", 0, 10000000),
    )),
)
NUMBER_FIELDS = {key: (title, low, high) for _, fields in GROUPS for key, title, low, high in fields}
OPTIONAL_FIELDS = {"motor_count", "rated_propulsion_kw"}
FLAGS = {"torpedo_module", "cruise_module"}
EXPECTED = set(NUMBER_FIELDS) | OPTIONAL_FIELDS | FLAGS | {"inventory_budget"}
CAPACITY_FIELDS = ("torpedo_capacity", "cruise_capacity", "ballistic_capacity")
LAUNCHER_FIELDS = ("torpedo_tubes", "ballistic_launchers")
CRUISE_SYSTEMS = (("NONE", "No instalado"), ("TUBE", "Tubo"), ("VERTICAL", "Lanzador vertical"))
MAX_CATALOG_CAPACITY = 256  # catalogue data limit only; runtime remains unchanged
EXPECTED_V2 = EXPECTED | set(CAPACITY_FIELDS) | set(LAUNCHER_FIELDS) | {"cruise_launch_system"}
EQUIPMENT_FIELDS = ("diesel_generator_count", "aip_unit_count", "reactor_count", "battery_group_count", "shaft_count")
EXPECTED_V3 = EXPECTED_V2 | set(EQUIPMENT_FIELDS)
EXPECTED_V4 = EXPECTED_V3 | {"installed_systems"}

def default_equipment(family, parameters):
    return dict(diesel_generator_count=int(family != "NUC"),
                aip_unit_count=int(family == "AIP"), reactor_count=int(family == "NUC"),
                battery_group_count=int(parameters["battery_capacity_kwh"] > 0), shaft_count=None)

DIESEL = ("fuel_capacity_l", "diesel_power_kw", "diesel_fuel_l_per_hour")
AIP = ("aip_capacity_units", "aip_power_kw", "aip_units_per_hour")


def parameter_schema(parameters):
    if type(parameters) is dict:
        if set(parameters) == EXPECTED:
            return 1
        if set(parameters) == EXPECTED_V2:
            return 2
        if set(parameters) == EXPECTED_V3:
            return 3
        if set(parameters) == EXPECTED_V4:
            return 4
    raise ValidationError("Conjunto de parámetros no admitido.")


def validate_parameters(family, parameters):
    version = parameter_schema(parameters)
    if family not in dict(FAMILIES):
        raise ValidationError("Familia o conjunto de parámetros no admitido.")
    for key, (title, low, high) in NUMBER_FIELDS.items():
        value = parameters[key]
        if type(value) not in (int, float) or not low <= value <= high or not isfinite(value):
            raise ValidationError(f"{title}: valor numérico fuera de los límites del catálogo.")
    count = parameters["motor_count"]
    if count is not None and (type(count) is not int or not 1 <= count <= 100):
        raise ValidationError("Número de motores: entero positivo o sin especificar.")
    power = parameters["rated_propulsion_kw"]
    if power is not None and (type(power) not in (int, float) or not 0 < power <= 1000000 or not isfinite(power)):
        raise ValidationError("Potencia nominal: valor positivo o sin especificar.")
    for key in FLAGS:
        if type(parameters[key]) is not bool:
            raise ValidationError("Los módulos deben ser booleanos.")
    budget = parameters["inventory_budget"]
    if type(budget) is not int or not 0 <= budget <= (24 if version == 1 else MAX_CATALOG_CAPACITY):
        raise ValidationError("La capacidad total del pañol está fuera del límite del catálogo.")
    if version == 1:
        if bool(budget) != any(parameters[key] for key in FLAGS):
            raise ValidationError("La capacidad y los módulos habilitados deben ser coherentes.")
    else:
        for key in CAPACITY_FIELDS + LAUNCHER_FIELDS:
            value = parameters[key]
            if type(value) is not int or not 0 <= value <= MAX_CATALOG_CAPACITY:
                raise ValidationError("Capacidades y cantidades declaradas deben ser enteros no negativos.")
        if budget != sum(parameters[key] for key in CAPACITY_FIELDS):
            raise ValidationError("La capacidad total debe ser la suma de las tres capacidades.")
        if parameters["torpedo_module"] != bool(parameters["torpedo_capacity"]) or parameters["cruise_module"] != bool(parameters["cruise_capacity"]):
            raise ValidationError("Los módulos heredados deben coincidir con las capacidades declaradas.")
        if type(parameters["cruise_launch_system"]) is not str or parameters["cruise_launch_system"] not in dict(CRUISE_SYSTEMS):
            raise ValidationError("Sistema de crucero no admitido.")
        if parameters["cruise_capacity"] and parameters["cruise_launch_system"] == "NONE":
            raise ValidationError("Selecciona un sistema declarado para el módulo de crucero.")
        if parameters["torpedo_capacity"] and not parameters["torpedo_tubes"]:
            raise ValidationError("Indica los tubos declarados para el módulo de torpedos.")
        if parameters["ballistic_capacity"] and not parameters["ballistic_launchers"]:
            raise ValidationError("Indica los lanzadores declarados para el módulo balístico.")
    p = parameters
    if not p["beam_m"] < p["length_m"] or p["submerged_displacement_t"] < p["surface_displacement_t"]:
        raise ValidationError("La manga debe ser menor que la eslora y el desplazamiento sumergido no inferior al de superficie.")
    if not p["periscope_depth_m"] < p["caution_depth_m"] <= p["max_operating_depth_m"] < p["collapse_depth_m"]:
        raise ValidationError("Las cotas deben mantener el orden periscópica, precaución, operativa y fallo del casco.")
    if family in ("DE", "AIP"):
        if not p["battery_capacity_kwh"] or not all(p[k] > 0 for k in DIESEL) or p["nuclear_supply_units"]:
            raise ValidationError("La familia convencional requiere batería y diésel, sin reserva nuclear.")
    elif any(p[k] for k in DIESEL) or not p["nuclear_supply_units"]:
        raise ValidationError("La familia nuclear requiere reserva abstracta nuclear y valores diésel nulos.")
    if family == "AIP":
        if not all(p[k] > 0 for k in AIP):
            raise ValidationError("La familia AIP requiere reserva, potencia y consumo AIP positivos.")
    elif any(p[k] for k in AIP):
        raise ValidationError("Solo la familia AIP admite recursos AIP.")
    if version >= 3:
        expected = default_equipment(family, p)
        for key in EQUIPMENT_FIELDS:
            value = p[key]
            if key == "shaft_count" and value is None:
                continue
            if type(value) is not int or not 0 <= value <= 16:
                raise ValidationError("Número de unidades: entero entre 0 y 16.")
            if key == "shaft_count":
                if value == 0:
                    raise ValidationError("Número de ejes: positivo o sin especificar.")
            elif bool(value) != bool(expected[key]):
                raise ValidationError("Cantidad de equipos incompatible con familia y recursos: " + key)
    if version == 4:
        try:
            validate_installed_systems(p["installed_systems"])
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
    return parameters


# Baseline from the existing COTA CERO S-90 fictional game, not a real vessel.
S90 = {
    "length_m": 81.0, "beam_m": 7.3, "surface_displacement_t": 2700.0, "submerged_displacement_t": 3000.0,
    "max_surface_speed_kn": 12.0, "max_submerged_speed_kn": 19.0, "acceleration_m_s2": 0.025,
    "deceleration_m_s2": 0.035, "passive_drag_time_constant_s": 180.0,
    "max_rudder_angle_deg": 35.0, "rudder_speed_deg_s": 5.0, "max_turn_rate_deg_s": 1.5,
    "turn_reference_speed_kn": 12.0, "turn_inertia_time_constant_s": 15.0,
    "max_bow_plane_angle_deg": 30.0, "max_stern_plane_angle_deg": 30.0,
    "bow_plane_speed_deg_s": 4.0, "stern_plane_speed_deg_s": 5.0, "dive_plane_reference_speed_kn": 12.0,
    "max_pitch_angle_deg": 20.0, "max_pitch_rate_deg_s": 1.0, "pitch_inertia_time_constant_s": 20.0,
    "main_ballast_capacity_t": 300.0, "ballast_flooding_time_s": 90.0, "ballast_blowing_time_s": 120.0,
    "neutral_ballast_percentage": 98.0, "vertical_inertia_time_constant_s": 15.0,
    "max_buoyancy_ascent_speed_m_s": 2.0, "max_buoyancy_descent_speed_m_s": 0.5,
    "periscope_depth_m": 15.0, "caution_depth_m": 250.0, "max_operating_depth_m": 300.0, "collapse_depth_m": 400.0,
    "battery_capacity_kwh": 10000.0, "fuel_capacity_l": 50000.0, "aip_capacity_units": 100.0,
    "auxiliary_power_kw": 60.0, "propulsion_power_at_10_kn_kw": 400.0, "diesel_power_kw": 800.0,
    "diesel_fuel_l_per_hour": 100.0, "aip_power_kw": 200.0, "aip_units_per_hour": 1.0,
    "nuclear_supply_units": 0.0, "motor_count": None, "rated_propulsion_kw": None,
    "torpedo_module": True, "cruise_module": True, "inventory_budget": 24,
}


def template_parameters(family):
    p = S90.copy()
    if family != "AIP":
        p.update({k: 0.0 for k in AIP})
    if family == "NUC":
        p.update({k: 0.0 for k in DIESEL})
        p["nuclear_supply_units"] = 100.0
    return validate_parameters(family, p)


def new_template_parameters(family):
    # No assumed loadout or launcher counts in a new model.
    p = template_parameters(family)
    p.update({key: 0 for key in CAPACITY_FIELDS + LAUNCHER_FIELDS})
    p.update(inventory_budget=0, torpedo_module=False, cruise_module=False, cruise_launch_system="NONE")
    return validate_parameters(family, p)


def export_document(revision):
    return {
        "format": "COTA_CERO_SUBMARINE_MODEL",
        "schema_version": parameter_schema(revision.parametros),
        "model_id": revision.modelo.codigo,
        "family": revision.modelo.familia,
        "version": revision.numero,
        "name": revision.nombre,
        "description": revision.descripcion,
        "parameters": validate_parameters(revision.modelo.familia, revision.parametros),
    }


def catalogue_coverage(family, parameters):
    """Read-only projection of an admissible catalogue revision."""
    validate_parameters(family, parameters)
    declared = parameter_schema(parameters) >= 3
    equipment = default_equipment(family, parameters)
    if declared:
        equipment = {key: parameters[key] for key in equipment}
    equipment.update(motor_count=parameters["motor_count"], declared=declared)
    return equipment_capabilities(equipment)
