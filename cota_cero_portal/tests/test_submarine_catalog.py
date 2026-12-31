from copy import deepcopy

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from cota_cero_portal.models import AuditoriaAdministracion, CuentaCotaCero, ModeloSubmarino, RevisionSubmarino, PlazaJugador, RolAlmirante
from cota_cero_portal.submarine_catalog import S90, template_parameters, new_template_parameters, validate_parameters, export_document
from cota_cero_portal.services import diseno_submarinos_autorizado, mando_autorizado

User = get_user_model()


class SubmarineCatalogueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username="admin-model", password="test")
        cls.designer = User.objects.create_user(username="designer-model", password="test")
        cls.player = User.objects.create_user(username="player-model", password="test")
        cls.admiral = User.objects.create_user(username="admiral-model", password="test")
        CuentaCotaCero.objects.create(usuario=cls.designer, diseno_submarinos=True)
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.player)
        RolAlmirante.objects.create(usuario=cls.admiral)

    def setUp(self):
        self.client.force_login(self.designer)

    def url(self, route="submarinos", *args):
        return reverse("cota_cero_portal:catalogo_" + route, args=args)

    def make(self, code="FIC-01", family="DE"):
        return self.client.post(self.url("nuevo"), {"codigo": code, "familia": family, "nombre": "Clase ficticia"})

    def rev(self, code="FIC-01", version=1):
        return RevisionSubmarino.objects.get(modelo__codigo=code, numero=version)

    def payload(self, rev, **updates):
        payload = {**rev.parametros, "nombre": rev.nombre, "descripcion": rev.descripcion, "edicion": rev.edicion}
        payload.update(updates)
        for flag in ("torpedo_module", "cruise_module"):
            payload[flag] = "on" if payload[flag] else ""
        for key in ("motor_count", "rated_propulsion_kw"):
            if payload[key] is None:
                payload[key] = ""
        return payload

    def publish(self, rev):
        return self.client.post(self.url("publicar", rev.modelo.codigo, rev.numero),
                                {"edicion": rev.edicion, "confirmar": "on"})

    def test_seed_reference_and_shape(self):
        rev = self.rev("S-90")
        self.assertIsNotNone(rev.publicada_en)
        self.assertEqual(rev.parametros, S90)
        self.assertEqual(rev.modelo.familia, "AIP")
        self.assertEqual(export_document(rev)["schema_version"], 1)
        self.assertEqual(RevisionSubmarino.objects.count(), 1)
        result = self.client.get(self.url("descargar", "S-90", 1))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["parameters"], S90)
        self.assertEqual(result["Content-Disposition"], 'attachment; filename="S-90_v1.json"')

    def test_permission_and_independent_designer_home(self):
        self.assertTrue(diseno_submarinos_autorizado(self.designer))
        self.assertFalse(mando_autorizado(self.designer))
        self.assertContains(self.client.get(reverse("cota_cero_portal:home")), "Abrir editor de submarinos")
        self.assertEqual(self.client.get(reverse("cota_cero_portal:administracion")).status_code, 403)
        routes = [self.url(), self.url("nuevo"), self.url("modelo", "S-90"), self.url("revision", "S-90", 1),
                  self.url("publicar", "S-90", 1), self.url("borrador", "S-90"), self.url("descargar", "S-90", 1)]
        for account in (self.player, self.admiral):
            self.client.force_login(account)
            for url in routes:
                result = self.client.get(url)
                self.assertEqual(result.status_code, 403)
                self.assertIn("no-store", result["Cache-Control"])
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(routes[0]).status_code, 302)
        self.client.force_login(self.designer)
        CuentaCotaCero.objects.filter(usuario=self.designer).update(diseno_submarinos=False)
        self.assertEqual(self.client.get(routes[0]).status_code, 403)

    def test_admin_has_access_without_explicit_role(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertContains(self.client.get(reverse("cota_cero_portal:administracion")), self.url())

    def test_templates_valid_and_independent(self):
        for family in ("DE", "AIP", "NUC"):
            p = template_parameters(family)
            validate_parameters(family, p)
            p["length_m"] = 100
            self.assertEqual(template_parameters(family)["length_m"], 81.0)
        self.assertEqual(template_parameters("DE")["aip_capacity_units"], 0)
        self.assertEqual(template_parameters("NUC")["fuel_capacity_l"], 0)
        self.assertGreater(template_parameters("NUC")["nuclear_supply_units"], 0)

    def test_create_three_families_and_duplicate(self):
        for family in ("DE", "AIP", "NUC"):
            self.assertEqual(self.make("FIC-" + family, family).status_code, 302)
            rev = self.rev("FIC-" + family)
            self.assertIsNone(rev.publicada_en)
            self.assertEqual(rev.parametros, new_template_parameters(family))
            self.assertEqual(self.client.get(self.url("descargar", rev.modelo.codigo, 1)).status_code, 404)
        self.assertEqual(self.make("S-90").status_code, 200)
        self.assertEqual(self.make("bad<code").status_code, 200)
        self.assertEqual(ModeloSubmarino.objects.count(), 4)

    def test_edit_validate_conflict_and_atomic_published_version(self):
        self.make()
        rev = self.rev()
        url = self.url("revision", "FIC-01", 1)
        data = self.payload(rev, nombre="Clase de prueba", length_m=90)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        updated = self.rev()
        self.assertEqual(updated.edicion, 2)
        self.assertEqual(updated.parametros["length_m"], 90)
        self.assertEqual(self.client.post(url, data).status_code, 409)
        self.assertEqual(self.publish(updated).status_code, 302)
        self.assertIsNotNone(self.rev().publicada_en)
        self.assertEqual(self.client.post(url, self.payload(updated, length_m=91)).status_code, 409)
        self.assertEqual(self.rev().parametros["length_m"], 90)
        self.assertEqual(self.publish(updated).status_code, 409)

    def test_invalid_parameters_and_family_invariants(self):
        self.make()
        rev = self.rev()
        for update in ({"beam_m": 200}, {"collapse_depth_m": 1}, {"aip_capacity_units": 1},
                       {"length_m": "NaN"}, {"length_m": "Infinity"}, {"motor_count": 0},
                       {"torpedo_capacity": -1}, {"torpedo_capacity": 257}, {"torpedo_capacity": 1},
                       {"cruise_capacity": 1}, {"ballistic_capacity": 1}, {"cruise_launch_system": "INVALID"},
                       {"torpedo_capacity": 256, "torpedo_tubes": 1, "cruise_capacity": 1, "cruise_launch_system": "TUBE"},
                       {"battery_capacity_kwh": 0}):
            result = self.client.post(self.url("revision", "FIC-01", 1), self.payload(rev, **update))
            self.assertEqual(result.status_code, 200, update)
            self.assertTrue(result.context["form"].errors, update)
        self.assertEqual(self.rev().edicion, 1)
        self.assertEqual(self.rev().parametros, rev.parametros)

    def test_payload_strict_number_types_and_no_unknown_keys(self):
        for change in ({"length_m": True}, {"length_m": float("nan")}, {"unknown": 2},
                       {"inventory_budget": 2.0}, {"motor_count": 1.0}, {"fuel_capacity_l": 0},
                       {"length_m": 10**400}):
            p = template_parameters("DE")
            p.update(change)
            with self.assertRaises(ValidationError):
                validate_parameters("DE", p)

    def test_new_version_copy_immutable_previous_and_single_draft(self):
        self.make()
        rev = self.rev()
        self.publish(rev)
        original = deepcopy(self.rev().parametros)
        url = self.url("borrador", "FIC-01")
        for _ in range(2):
            self.assertEqual(self.client.post(url, {"confirmar": "on"}).status_code, 302)
        self.assertEqual(RevisionSubmarino.objects.filter(modelo=rev.modelo).count(), 2)
        newer = self.rev(version=2)
        self.assertEqual(newer.parametros, original)
        self.assertEqual(self.client.post(self.url("revision", "FIC-01", 2), self.payload(newer, length_m=90)).status_code, 302)
        self.assertEqual(self.publish(self.rev(version=2)).status_code, 302)
        self.assertEqual(self.client.get(self.url("descargar", "FIC-01", 1)).json()["parameters"], original)
        self.assertEqual(self.client.get(self.url("descargar", "FIC-01", 2)).json()["parameters"]["length_m"], 90)

    def test_publish_revalidates_no_invalid_json(self):
        self.make()
        rev = self.rev()
        rev.parametros["beam_m"] = 999
        rev.save()
        result = self.publish(rev)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.context["form"].errors)
        self.assertIsNone(self.rev().publicada_en)
        self.assertFalse(AuditoriaAdministracion.objects.filter(accion="catalogo_publicar").exists())

    def test_csrf_and_confirmation_and_no_audit_on_get(self):
        self.make()
        rev = self.rev()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.designer)
        self.assertEqual(client.post(self.url("publicar", "FIC-01", 1), {"edicion": 1, "confirmar": "on"}).status_code, 403)
        self.assertEqual(self.client.get(self.url("publicar", "FIC-01", 1)).status_code, 200)
        self.assertEqual(self.client.post(self.url("publicar", "FIC-01", 1), {"edicion": 1}).status_code, 200)
        self.assertEqual(self.client.post(self.url("publicar", "FIC-01", 1), {"edicion": 2, "confirmar": "on"}).status_code, 409)
        self.assertIsNone(self.rev().publicada_en)
        self.assertEqual(AuditoriaAdministracion.objects.count(), 1)
        self.publish(rev)
        self.assertEqual(AuditoriaAdministracion.objects.filter(accion="catalogo_publicar").count(), 1)

    def test_search_and_escaped_output(self):
        self.make()
        rev = self.rev()
        self.client.post(self.url("revision", "FIC-01", 1), self.payload(rev, nombre="<script>alert(1)</script>"))
        result = self.client.get(self.url("modelo", "FIC-01"))
        self.assertContains(result, "&lt;script&gt;")
        self.assertNotContains(result, "<script>alert(1)</script>")
        result = self.client.get(self.url(), {"q": "FIC"})
        self.assertContains(result, "FIC-01")
        self.assertNotContains(result, "S-90")

    def test_inventory_split_and_total_server_derived(self):
        self.make()
        rev = self.rev()
        url = self.url("revision", "FIC-01", 1)
        self.assertContains(self.client.get(url), "Capacidad total del pañol de armamento")
        self.assertContains(self.client.get(url), "Misiles balísticos")
        values = dict(torpedo_capacity=2, cruise_capacity=3, ballistic_capacity=1,
                      torpedo_tubes=1, ballistic_launchers=1, cruise_launch_system="VERTICAL",
                      inventory_budget=99)
        self.assertEqual(self.client.post(url, self.payload(rev, **values)).status_code, 302)
        rev = self.rev()
        self.assertEqual(rev.parametros["inventory_budget"], 6)
        self.assertTrue(rev.parametros["torpedo_module"])
        self.assertTrue(rev.parametros["cruise_module"])
        self.assertEqual(self.publish(rev).status_code, 302)
        doc = self.client.get(self.url("descargar", "FIC-01", 1)).json()
        self.assertEqual(doc["schema_version"], 2)
        self.assertEqual(doc["parameters"]["cruise_launch_system"], "VERTICAL")
        self.assertEqual(doc["parameters"]["ballistic_capacity"], 1)

    def test_legacy_revision_requires_explicit_split(self):
        original = self.client.get(self.url("descargar", "S-90", 1)).json()
        page = self.client.get(self.url("revision", "S-90", 1))
        self.assertContains(page, "formato anterior")
        self.assertNotContains(page, 'name="torpedo_capacity"')
        self.assertEqual(self.client.post(self.url("borrador", "S-90"), {"confirmar": "on"}).status_code, 302)
        rev = self.rev("S-90", 2)
        url = self.url("revision", "S-90", 2)
        result = self.client.get(url)
        self.assertIsNone(result.context["form"]["torpedo_capacity"].value())
        self.assertEqual(self.publish(rev).status_code, 409)
        self.assertEqual(self.client.post(url, self.payload(rev)).status_code, 200)
        values = dict(torpedo_capacity=0, cruise_capacity=0, ballistic_capacity=1,
                      torpedo_tubes=0, ballistic_launchers=1, cruise_launch_system="NONE")
        self.assertEqual(self.client.post(url, self.payload(rev, **values)).status_code, 302)
        rev = self.rev("S-90", 2)
        self.assertEqual(rev.parametros["inventory_budget"], 1)
        self.assertFalse(rev.parametros["torpedo_module"])
        self.assertFalse(rev.parametros["cruise_module"])
        self.assertEqual(self.publish(rev).status_code, 302)
        self.assertEqual(self.client.get(self.url("descargar", "S-90", 1)).json(), original)

    def test_schema_two_strict_and_tube_option(self):
        p = new_template_parameters("DE")
        p.update(cruise_capacity=1, cruise_module=True, inventory_budget=1, cruise_launch_system="TUBE")
        validate_parameters("DE", p)
        for change in ({"inventory_budget": 2}, {"cruise_module": False}, {"cruise_capacity": True},
                       {"torpedo_tubes": 1.5}, {"ballistic_launchers": -1}, {"cruise_launch_system": "NONE"}):
            with self.assertRaises(ValidationError):
                validate_parameters("DE", {**p, **change})

    def test_equipment_schema_three_explicit_and_versioned(self):
        self.make(family="NUC")
        rev = self.rev()
        url = self.url("revision", "FIC-01", 1)
        page = self.client.get(url)
        self.assertContains(page, "Configuración de unidades energéticas")
        self.assertEqual(page.context["form"]["reactor_count"].value(), 1)
        values = dict(diesel_generator_count=0, aip_unit_count=0,
                      reactor_count=2, battery_group_count=1, shaft_count=2)
        invalid = self.client.post(url, self.payload(rev, **{**values, "diesel_generator_count": 1}))
        self.assertEqual(invalid.status_code, 200)
        self.assertTrue(invalid.context["form"].errors)
        self.assertEqual(self.client.post(url, self.payload(rev, **values)).status_code, 302)
        rev = self.rev()
        self.assertEqual(rev.parametros["reactor_count"], 2)
        # A partial submission must not strip the declaration from an existing draft.
        missing = self.payload(rev)
        del missing["reactor_count"]
        self.assertEqual(self.client.post(url, missing).status_code, 200)
        self.assertEqual(self.rev().parametros["reactor_count"], 2)
        self.assertEqual(self.publish(rev).status_code, 302)
        doc = self.client.get(self.url("descargar", "FIC-01", 1)).json()
        self.assertEqual(doc["schema_version"], 3)
        self.assertEqual(doc["parameters"]["reactor_count"], 2)
        self.assertEqual(doc["parameters"]["shaft_count"], 2)
        self.assertEqual(self.client.post(self.url("borrador", "FIC-01"), {"confirmar": "on"}).status_code, 302)
        self.assertEqual(self.rev("FIC-01", 2).parametros["reactor_count"], 2)
        self.assertEqual(self.client.get(self.url("descargar", "FIC-01", 1)).json(), doc)

    def test_equipment_validation_family_and_counts(self):
        from cota_cero_portal.submarine_catalog import default_equipment, parameter_schema
        for family in ("DE", "AIP", "NUC"):
            p = new_template_parameters(family)
            p.update(default_equipment(family, p))
            self.assertEqual(parameter_schema(p), 3)
            validate_parameters(family, p)
            for updates in ({"shaft_count": 0}, {"battery_group_count": True}, {"reactor_count": 17},
                            {"aip_unit_count": 0 if family=="AIP" else 1}):
                with self.assertRaises(ValidationError):
                    validate_parameters(family, {**p, **updates})
