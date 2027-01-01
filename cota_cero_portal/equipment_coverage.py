"""Shared read-only coverage vocabulary for fictional game equipment.

Keep this module identical in COTA CERO and TaskPilot AI.
The input is validated equipment, not engineering or operational data.
"""


def equipment_capabilities(equipment):
    """Distinguish equipment quantity, origin and implemented state."""
    capabilities = {}
    for key, field in (
        ("diesel", "diesel_generator_count"), ("aip", "aip_unit_count"),
        ("nuclear", "reactor_count"), ("battery", "battery_group_count"),
        ("motor", "motor_count"), ("shaft", "shaft_count"),
    ):
        count = equipment[field]
        if count is None:
            coverage = "UNSPECIFIED"
        elif not count:
            coverage = "NOT_INSTALLED"
        elif key in ("motor", "shaft"):
            coverage = "DECLARED_ONLY"
        elif key == "nuclear" and equipment["declared"]:
            # An individual availability flag is simulated, but supply and
            # reserve remain shared. There is no independent source control.
            coverage = "INDIVIDUAL_STATE"
        else:
            coverage = "AGGREGATE"
        origin = ("UNSPECIFIED" if count is None else
                  "DECLARED" if equipment["declared"] or key == "motor" else "INFERRED")
        capabilities[key] = {"count": count, "coverage": coverage, "origin": origin}
    return capabilities
