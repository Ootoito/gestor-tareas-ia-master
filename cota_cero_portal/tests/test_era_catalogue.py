"""Portal lifecycle of the shared synthetic game fixtures; test DB only."""
import io
import json
from pathlib import Path
from copy import deepcopy

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from cota_cero_portal.models import RevisionSubmarino, AuditoriaAdministracion
from cota_cero_portal.submarine_catalog import catalogue_coverage


FIXTURE = Path(__file__).with_name("data") / "F01.32.05_catalogo_pruebas.json"


class EraCatalogueTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username="era-qa-admin", password="isolated-test-only"))

    def route(self, name, *args):
        return reverse("cota_cero_portal:catalogo_" + name, args=args)

    def test_create_preview_publish_export_five_models(self):
        payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema_version"], 1)
        rows = payload["models"]
        self.assertEqual(len(rows), 5)
        for row in rows:
            with self.subTest(model=row["model_id"]):
                code, family = row["model_id"], row["family"]
                self.assertEqual(row["schema_version"], 3)
                self.assertEqual(row["parameters"]["inventory_budget"], 0)
                created = self.client.post(self.route("nuevo"), {
                    "codigo": code, "familia": family, "nombre": row["name"]})
                self.assertEqual(created.status_code, 302)
                rev = RevisionSubmarino.objects.get(modelo__codigo=code, numero=1)
                initial = deepcopy(rev.parametros)
                audit = AuditoriaAdministracion.objects.count()
                url = self.route("revision", code, rev.numero)
                data = {k: "" if v is None else v for k,v in row["parameters"].items()}
                data.update(nombre=row["name"], descripcion=row["description"],
                            edicion=rev.edicion, intent="preview")
                preview = self.client.post(url, data)
                self.assertTrue(preview.context["preview"], preview.context["form"].errors)
                self.assertContains(preview, "Borrador sin guardar")
                rev.refresh_from_db()
                self.assertEqual(rev.parametros, initial)
                self.assertEqual(AuditoriaAdministracion.objects.count(), audit)
                saved = self.client.post(url, {**data, "intent": "save"})
                self.assertEqual(saved.status_code, 302)
                rev.refresh_from_db()
                self.assertEqual(rev.parametros, row["parameters"])
                self.assertTrue(catalogue_coverage(family, rev.parametros))
                confirmed = self.client.post(self.route("publicar", code, rev.numero),
                    {"edicion": rev.edicion, "confirmar": "on"})
                self.assertEqual(confirmed.status_code, 302)
                self.assertEqual(self.client.get(self.route("descargar", code, 1)).json(), row)
                self.assertEqual(self.client.post(url, data).status_code, 409)
        out = io.StringIO()
        call_command("cota_cero_catalogo_submarinos", stdout=out)
        actual = json.loads(out.getvalue())
        self.assertEqual(actual["schema_version"], 1)
        self.assertEqual(sorted(actual["models"], key=lambda r:r["model_id"]),
                         sorted(rows, key=lambda r:r["model_id"]))
