from copy import deepcopy

from django import forms
from django.core.exceptions import ValidationError

from .models import ModeloSubmarino
from .submarine_catalog import EQUIPMENT_FIELDS, default_equipment
from .optional_systems import SYSTEM_KEYS
from .submarine_catalog import GROUPS, NUMBER_FIELDS, FLAGS, CAPACITY_FIELDS, LAUNCHER_FIELDS, CRUISE_SYSTEMS, MAX_CATALOG_CAPACITY, validate_parameters

# Order follows the stable schema, with human-readable names for the editor.
SYSTEM_LABELS = {
    "sonar_passive": "Sonar pasivo",
    "sonar_active": "Sonar activo",
    "periscope_optical": "Periscopio óptico",
    "mast_optronic": "Mástil optrónico",
    "radar": "Radar",
    "radio_mast": "Antena de mástil",
    "radio_buoy": "Antena de boya",
    "navigation_chart": "Carta de navegación",
    "navigation_instruments": "Instrumentación de navegación",
    "safety_monitoring": "Supervisión de seguridad",
}
SYSTEM_MODE_LEGACY = "LEGACY"
SYSTEM_MODE_DECLARED = "DECLARED"
SYSTEM_CHOICES = (("", "Seleccionar"), ("YES", "Instalado"), ("NO", "No instalado"))


class CreateModelForm(forms.ModelForm):
    nombre = forms.CharField(label="Nombre de la clase", max_length=80)

    class Meta:
        model = ModeloSubmarino
        fields = ("codigo", "familia")
        labels = {"codigo": "Código permanente", "familia": "Familia de propulsión"}


class RevisionForm(forms.Form):
    nombre = forms.CharField(label="Nombre de la clase", max_length=80)
    descripcion = forms.CharField(label="Descripción", max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    edicion = forms.IntegerField(min_value=1, max_value=2147483647, widget=forms.HiddenInput)
    motor_count = forms.IntegerField(label="Número de motores (opcional)", required=False, min_value=1, max_value=100)
    rated_propulsion_kw = forms.FloatField(label="Potencia nominal de simulación (kW, opcional)", required=False, min_value=0.001, max_value=1000000)
    torpedo_module = forms.BooleanField(label="Módulo de torpedos (formato anterior)", required=False)
    cruise_module = forms.BooleanField(label="Módulo de crucero (formato anterior)", required=False)
    inventory_budget = forms.IntegerField(label="Capacidad total del pañol de armamento", required=False, disabled=True)

    def __init__(self, *args, family, legacy_readonly=False, published=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family
        self.legacy_readonly = legacy_readonly
        self.has_equipment = "reactor_count" in self.initial
        self.has_systems = "installed_systems" in self.initial
        self.system_fields = []
        if not published:
            # Declaration is explicit opt-in for existing v1–3 drafts. Once
            # recorded, it cannot be silently removed or downgraded.
            choices = ((SYSTEM_MODE_LEGACY, "Conservar formato anterior"),
                       (SYSTEM_MODE_DECLARED, "Declarar los sistemas instalados"))
            if self.has_systems:
                choices = choices[1:]
            self.fields["system_mode"] = forms.ChoiceField(
                label="Configuración de sistemas", choices=choices, required=False)
            self.initial["system_mode"] = SYSTEM_MODE_DECLARED if self.has_systems else SYSTEM_MODE_LEGACY
            for key in SYSTEM_KEYS:
                field = "system_" + key
                self.fields[field] = forms.ChoiceField(label=SYSTEM_LABELS[key],
                    choices=SYSTEM_CHOICES, required=False)
                if self.has_systems:
                    stored = self.initial["installed_systems"]
                    value = stored.get(key) if isinstance(stored, dict) else None
                    self.initial[field] = "YES" if value is True else "NO" if value is False else ""
                self.system_fields.append(self[field])
        if not legacy_readonly:
            self.fields.pop("torpedo_module")
            self.fields.pop("cruise_module")
            for key, label in (
                ("torpedo_capacity", "Torpedos"),
                ("cruise_capacity", "Misiles de crucero"),
                ("ballistic_capacity", "Misiles balísticos"),
                ("torpedo_tubes", "N.º de tubos lanzatorpedos"),
                ("ballistic_launchers", "N.º de lanzadores de misiles balísticos"),
            ):
                self.fields[key] = forms.IntegerField(label=label, min_value=0, max_value=MAX_CATALOG_CAPACITY)
            self.fields["cruise_launch_system"] = forms.ChoiceField(label="Sistema de lanzamiento de misiles de crucero", choices=(("", "Seleccionar"), *CRUISE_SYSTEMS))
        labels = ("Grupos generadores diésel", "Unidades AIP", "Reactores",
                  "Grupos de baterías", "Ejes (opcional)")
        if not legacy_readonly:
            for key, label in zip(EQUIPMENT_FIELDS, labels):
                self.fields[key] = forms.IntegerField(label=label, required=False, min_value=0, max_value=16)
            if not published and "reactor_count" not in self.initial and "battery_capacity_kwh" in self.initial:
                self.initial.update(default_equipment(family, self.initial))
            for key in EQUIPMENT_FIELDS[:-1]:
                self.fields[key].help_text = "0 si no está instalado. La cantidad no multiplica la potencia ni la reserva."
            self.fields["reactor_count"].help_text = "Disponibilidad individual en perfiles con unidades declaradas; recursos comunes."
            self.fields["shaft_count"].help_text = "Cantidad informativa; vacío si no se especifica."
        self.fields["motor_count"].help_text = "Cantidad informativa; no crea mandos independientes."
        self.fields["rated_propulsion_kw"].help_text = "Valor nominal declarado, independiente de la carga de referencia de simulación."
        for key, (title, low, high) in NUMBER_FIELDS.items():
            self.fields[key] = forms.FloatField(label=title, min_value=low, max_value=high,
                                                widget=forms.NumberInput(attrs={"step": "any"}))
        self.sections = [
            ("Identificación", [self["nombre"], self["descripcion"]]),
            *[(title, [self[key] for key, *_ in fields]) for title, fields in GROUPS],
            ("Propulsión declarada", [self["motor_count"], self["rated_propulsion_kw"]]),
            *([] if legacy_readonly else [("Configuración de unidades energéticas",
                  [self[key] for key in EQUIPMENT_FIELDS])]),
            *(([("Pañol de armamento · formato anterior", [self["inventory_budget"], self["torpedo_module"], self["cruise_module"]])])
                if legacy_readonly else [
                    ("Pañol de armamento", [self["inventory_budget"], *[self[key] for key in CAPACITY_FIELDS]]),
                    ("Configuración declarada de lanzadores", [*[self[key] for key in LAUNCHER_FIELDS], self["cruise_launch_system"]]),
                ]),
        ]

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        parameters = {key: data[key] for key in list(NUMBER_FIELDS) + ["motor_count", "rated_propulsion_kw"]}
        if self.legacy_readonly:
            parameters.update({key: data[key] for key in ["inventory_budget"] + sorted(FLAGS)})
        else:
            parameters.update({key: data[key] for key in CAPACITY_FIELDS + LAUNCHER_FIELDS + ("cruise_launch_system",)})
            parameters.update(inventory_budget=sum(parameters[key] for key in CAPACITY_FIELDS),
                              torpedo_module=bool(parameters["torpedo_capacity"]),
                              cruise_module=bool(parameters["cruise_capacity"]))
        if not self.legacy_readonly and (self.has_equipment or any(data.get(k) is not None for k in EQUIPMENT_FIELDS)):
            if any(data.get(k) is None for k in EQUIPMENT_FIELDS[:-1]):
                self.add_error(None, "Completa las cuatro cantidades energéticas, con 0 para las no instaladas.")
                return data
            parameters.update({key: data[key] for key in EQUIPMENT_FIELDS})
        # Browsers submit one value per select. Reject ambiguous submissions.
        if hasattr(self.data, "getlist"):
            for name in ("system_mode", *("system_" + key for key in SYSTEM_KEYS)):
                if name in self.fields and len(self.data.getlist(name)) > 1:
                    self.add_error(name, "No se admiten valores repetidos.")
            if self.errors:
                return data
        mode = data.get("system_mode")
        values = {key: data.get("system_" + key, "") for key in SYSTEM_KEYS}
        if mode == SYSTEM_MODE_DECLARED:
            missing = [key for key, value in values.items() if not value]
            if missing:
                for key in missing:
                    self.add_error("system_" + key, "Indica si el equipo está instalado.")
                return data
            if not all(key in parameters for key in EQUIPMENT_FIELDS):
                self.add_error(None, "Completa las cantidades energéticas antes de declarar los sistemas.")
                return data
            parameters["installed_systems"] = {key: value == "YES" for key, value in values.items()}
        elif any(values.values()):
            self.add_error("system_mode", "Selecciona la declaración de sistemas para guardar estos valores.")
            return data
        elif self.has_systems:
            # Backwards compatibility for older requests without the new
            # controls. A declared draft cannot lose its declaration.
            parameters["installed_systems"] = deepcopy(self.initial["installed_systems"])
        try:
            validate_parameters(self.family, parameters)
        except ValidationError as error:
            self.add_error(None, error)
        else:
            data["parameters"] = parameters
        return data


class PublishForm(forms.Form):
    edicion = forms.IntegerField(min_value=1, max_value=2147483647, widget=forms.HiddenInput)
    confirmar = forms.BooleanField(label="Confirmo la publicación de esta versión del catálogo")


class NewRevisionForm(forms.Form):
    confirmar = forms.BooleanField(label="Confirmo la creación de un nuevo borrador")
