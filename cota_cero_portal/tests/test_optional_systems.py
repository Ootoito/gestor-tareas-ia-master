"""Schema 4 declaration and immutable publication workflow."""
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cota_cero_portal.models import ModeloSubmarino, RevisionSubmarino
from cota_cero_portal.optional_systems import SYSTEM_KEYS, system_declarations, system_states
from cota_cero_portal.submarine_catalog import (
    catalogue_coverage, default_equipment, export_document, new_template_parameters,
    parameter_schema, template_parameters, validate_parameters,
)
from cota_cero_portal.submarine_catalog_forms import RevisionForm

ROWS = json.loads((Path(__file__).parent / "data/F01.33.01_sistemas_pruebas.json").read_text(
    encoding="utf-8"))["models"]


class OptionalSystemTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="system-admin", password="test")
        self.client.force_login(self.admin)

    def test_strict_contract_for_each_family(self):
        for row in ROWS:
            p = deepcopy(row["parameters"])
            with self.subTest(family=row["family"]):
                self.assertEqual(parameter_schema(p), 4)
                self.assertEqual(validate_parameters(row["family"], p), p)
                self.assertEqual(catalogue_coverage(row["family"], p),
                                 catalogue_coverage(row["family"], {k:v for k,v in p.items() if k != "installed_systems"}))
                expected = p["installed_systems"].copy()
                self.assertEqual({k:v["installed"] for k,v in system_declarations(p).items()}, expected)
                for bad in (None, {}, [], True, 1, "true"):
                    with self.assertRaises(ValidationError):
                        validate_parameters(row["family"], {**p, "installed_systems": bad})
                for bad in (0, 1, None, "false"):
                    with self.assertRaises(ValidationError):
                        validate_parameters(row["family"], {**p, "installed_systems": {**expected, "radar": bad}})
                for bad in ({k:v for k,v in expected.items() if k != "radar"}, {**expected, "extra": False}):
                    with self.assertRaises(ValidationError):
                        validate_parameters(row["family"], {**p, "installed_systems": bad})

    def test_legacy_templates_remain_unchanged(self):
        for family in ("DE", "AIP", "NUC"):
            v1 = template_parameters(family)
            v2 = new_template_parameters(family)
            v3 = {**v2, **default_equipment(family, v2)}
            for schema, p in enumerate((v1,v2,v3), 1):
                old = deepcopy(p)
                self.assertEqual(parameter_schema(p), schema)
                self.assertEqual(system_declarations(p)["radar"], {"installed":None,"origin":"UNSPECIFIED"})
                self.assertEqual(system_states(p)["sonar_active"]["state"],"INSTALLED_UNASSESSED")
                self.assertEqual(p, old)

    def test_editor_preserves_declaration_without_trusting_post(self):
        row = ROWS[0]
        p = deepcopy(row["parameters"])
        initial = {**p, "nombre": row["name"], "descripcion": "", "edicion": 1}
        payload = {k:("" if v is None else v) for k,v in initial.items() if k != "installed_systems"}
        payload["installed_systems"] = "forged"
        form = RevisionForm(payload, family=row["family"], initial=initial)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["parameters"]["installed_systems"],p["installed_systems"])
        old = deepcopy(initial); del old["installed_systems"]
        form = RevisionForm(payload, family=row["family"], initial=old)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn("installed_systems",form.cleaned_data["parameters"])

    def test_draft_export_and_publication_preserves_history(self):
        row = ROWS[0]
        model = ModeloSubmarino.objects.create(codigo=row["model_id"], familia=row["family"])
        previous = RevisionSubmarino.objects.create(modelo=model, numero=1, nombre=row["name"],
            descripcion=row["description"], parametros={k:v for k,v in row["parameters"].items()
                                                        if k != "installed_systems"},
            publicada_en=timezone.now(), publicada_por=self.admin)
        revised = {**row, "version":2}
        rev = RevisionSubmarino.objects.create(modelo=model, numero=2, nombre=row["name"],
            descripcion=row["description"], parametros=deepcopy(row["parameters"]))
        self.assertEqual(export_document(rev), revised)
        url = reverse("cota_cero_portal:catalogo_publicar", args=[model.codigo, rev.numero])
        self.assertEqual(self.client.post(url, {"edicion":1,"confirmar":"on"}).status_code,302)
        rev.refresh_from_db()
        self.assertIsNotNone(rev.publicada_en)
        out = StringIO()
        call_command("cota_cero_catalogo_submarinos", stdout=out)
        self.assertEqual(json.loads(out.getvalue())["models"], [revised])
        self.assertEqual(self.client.get(reverse("cota_cero_portal:catalogo_descargar",args=[model.codigo,1])).json(),export_document(previous))
        self.assertEqual(self.client.get(reverse("cota_cero_portal:catalogo_descargar",args=[model.codigo,2])).json(),revised)

    def test_export_three_published_families_exactly_and_reject_invalid(self):
        for row in ROWS:
            model = ModeloSubmarino.objects.create(codigo=row["model_id"], familia=row["family"])
            rev = RevisionSubmarino.objects.create(modelo=model, numero=row["version"], nombre=row["name"],
                descripcion=row["description"], parametros=deepcopy(row["parameters"]))
            url = reverse("cota_cero_portal:catalogo_publicar", args=[model.codigo, rev.numero])
            self.assertEqual(self.client.post(url, {"edicion":rev.edicion,"confirmar":"on"}).status_code,302)
            rev.refresh_from_db()
            self.assertIsNotNone(rev.publicada_en)
            self.assertEqual(export_document(rev),row)
        row = ROWS[0]
        bad = deepcopy(row["parameters"])
        bad["installed_systems"]["radar"] = 1
        model = ModeloSubmarino.objects.create(codigo="SIST-INVALID-QA",familia=row["family"])
        rev = RevisionSubmarino.objects.create(modelo=model,numero=1,nombre="Incompatible",parametros=bad)
        result = self.client.post(reverse("cota_cero_portal:catalogo_publicar",args=[model.codigo,1]),
            {"edicion":rev.edicion,"confirmar":"on"})
        self.assertEqual(result.status_code,200)
        self.assertTrue(result.context["form"].errors)
        rev.refresh_from_db()
        self.assertIsNone(rev.publicada_en)
        out = StringIO()
        call_command("cota_cero_catalogo_submarinos",stdout=out)
        self.assertEqual(json.loads(out.getvalue()),{"schema_version":1,
            "models":sorted(ROWS,key=lambda row:row["model_id"])})
