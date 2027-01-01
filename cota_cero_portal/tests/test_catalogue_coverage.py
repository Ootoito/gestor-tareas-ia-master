"""Administrative coverage is read-only and agrees with game vocabulary."""
from copy import deepcopy

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from cota_cero_portal.models import RevisionSubmarino, AuditoriaAdministracion
from cota_cero_portal.submarine_catalog import (
    catalogue_coverage, default_equipment, template_parameters, new_template_parameters,
)


class CoverageTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username="coverage-admin", password="test"))

    def route(self, name, *args):
        return reverse("cota_cero_portal:catalogo_" + name, args=args)

    def test_all_families_schemas_and_unknown_counts(self):
        for family in ("DE", "AIP", "NUC"):
            for schema in (1, 2, 3):
                with self.subTest(family=family, schema=schema):
                    p = template_parameters(family) if schema == 1 else new_template_parameters(family)
                    if schema == 3:
                        p.update(default_equipment(family, p))
                        if family == "NUC":
                            p.update(reactor_count=2, battery_capacity_kwh=0, battery_group_count=0)
                    p["motor_count"] = 2
                    original = deepcopy(p)
                    caps = catalogue_coverage(family, p)
                    self.assertEqual(p, original)
                    self.assertEqual(caps["motor"], {"count": 2, "origin": "DECLARED", "coverage": "DECLARED_ONLY"})
                    self.assertEqual(caps["shaft"], {"count": None, "origin": "UNSPECIFIED", "coverage": "UNSPECIFIED"})
                    self.assertEqual(caps["aip"]["coverage"], "AGGREGATE" if family == "AIP" else "NOT_INSTALLED")
                    self.assertEqual(caps["diesel"]["coverage"], "NOT_INSTALLED" if family == "NUC" else "AGGREGATE")
                    self.assertEqual(caps["nuclear"]["coverage"], "INDIVIDUAL_STATE" if family == "NUC" and schema == 3 else "AGGREGATE" if family == "NUC" else "NOT_INSTALLED")
                    self.assertEqual(caps["battery"]["origin"], "DECLARED" if schema == 3 else "INFERRED")

    def test_preview_validation_and_immutable_publication(self):
        self.client.post(self.route("nuevo"), {"codigo": "FIC-COB", "familia": "NUC", "nombre": "Clase ficticia"})
        rev = RevisionSubmarino.objects.get(modelo__codigo="FIC-COB")
        url = self.route("revision", "FIC-COB", 1)
        original = deepcopy(rev.parametros)
        audit_count = AuditoriaAdministracion.objects.count()
        self.assertContains(self.client.get(url), "Inferido por compatibilidad")
        data = {**original, "nombre": rev.nombre, "descripcion": "", "edicion": rev.edicion,
                **default_equipment("NUC", original), "reactor_count": 2, "shaft_count": 2,
                "motor_count": 2, "rated_propulsion_kw": "", "intent": "preview"}
        result = self.client.post(url, data)
        self.assertContains(result, "Borrador sin guardar")
        self.assertContains(result, "Disponibilidad individual; recursos comunes")
        self.assertTrue(result.context["preview"])
        self.assertEqual(next(row for row in result.context["coverage_rows"] if row["label"] == "Reactores")["count"], 2)
        rev.refresh_from_db()
        self.assertEqual(rev.parametros, original)
        self.assertEqual(rev.edicion, 1)
        self.assertEqual(AuditoriaAdministracion.objects.count(), audit_count)
        bad = self.client.post(url, {**data, "diesel_generator_count": 1})
        self.assertTrue(bad.context["form"].errors)
        self.assertFalse(bad.context["preview"])
        self.assertContains(bad, "Versión guardada")
        self.assertEqual(self.client.post(url, {**data, "edicion": 2}).status_code, 409)
        self.assertEqual(self.client.post(url, {**data, "intent": "save"}).status_code, 302)
        rev.refresh_from_db()
        self.assertEqual(rev.parametros["reactor_count"], 2)
        publish_url = self.route("publicar", "FIC-COB", 1)
        self.assertContains(self.client.get(publish_url), "Disponibilidad individual; recursos comunes")
        self.assertEqual(self.client.post(publish_url, {"edicion": rev.edicion, "confirmar": "on"}).status_code, 302)
        self.assertContains(self.client.get(url), "Versión publicada (solo lectura)")
        self.assertNotContains(self.client.get(url), "Comprobar sin guardar")
        self.assertEqual(self.client.post(url, data).status_code, 409)
        self.assertEqual(self.client.get(self.route("descargar", "FIC-COB", 1)).json()["parameters"]["reactor_count"], 2)

    def test_legacy_revision_is_rendered_without_upgrade(self):
        rev = RevisionSubmarino.objects.get(modelo__codigo="S-90")
        original = deepcopy(rev.parametros)
        self.assertContains(self.client.get(self.route("revision", "S-90", rev.numero)), "Inferido por compatibilidad")
        rev.refresh_from_db()
        self.assertEqual(rev.parametros, original)
