from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from cota_cero_portal.models import ControlMotor, PlazaJugador, RegistroSubmarino, RolAlmirante


class AdminAreaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser(username="admin-area", password="test")
        cls.player = User.objects.create_user(username="jugador-observado")
        cls.admiral = User.objects.create_user(username="almirante-area")
        cls.staff = User.objects.create_user(username="staff-area", is_staff=True)
        cls.unrelated = User.objects.create_user(username="cuenta-ajena")
        cls.inactive = User.objects.create_user(username="jugador-inactivo", is_active=False)
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.player)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.inactive)
        RolAlmirante.objects.create(usuario=cls.admiral)
        RegistroSubmarino.objects.create(usuario=cls.player, numeral="S-91", modelo="S-90")
        ControlMotor.objects.create(usuario=cls.player, ejecutar=False)

    routes = ("administracion", "administracion_usuarios", "administracion_roles",
              "administracion_flota", "administracion_instancias", "administracion_auditoria")

    def url(self, route="administracion"):
        return reverse("cota_cero_portal:" + route)

    def test_all_routes_require_technical_admin(self):
        for route in self.routes:
            self.client.logout()
            self.assertEqual(self.client.get(self.url(route)).status_code, 302)
            for user in (self.player, self.admiral, self.staff, self.unrelated):
                self.client.force_login(user)
                with patch("cota_cero_portal.admin_views.read_status") as reader:
                    result = self.client.get(self.url(route))
                    self.assertContains(result, "Acceso administrativo no autorizado", status_code=403)
                    self.assertNotContains(result, self.player.username, status_code=403)
                    self.assertIn("no-store", result["Cache-Control"])
                    reader.assert_not_called()

    def test_navigation_only_admin_and_read_only(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("cota_cero_portal:home")), self.url())
        for route in self.routes:
            result = self.client.get(self.url(route))
            self.assertEqual(result.status_code, 200)
            self.assertIn("no-store", result["Cache-Control"])
            self.assertIn("Cookie", result["Vary"])
            for target in self.routes:
                self.assertContains(result, self.url(target))
            self.assertEqual(self.client.head(self.url(route)).status_code, 200)
            self.assertEqual(self.client.post(self.url(route), {"ejecutar": True}).status_code, 405)
        self.assertFalse(ControlMotor.objects.get(usuario=self.player).ejecutar)
        self.client.force_login(self.player)
        self.assertNotContains(self.client.get(reverse("cota_cero_portal:home")), self.url())

    def test_requested_and_observed_are_independent(self):
        self.client.force_login(self.admin)
        with patch("cota_cero_portal.admin_views.read_status", return_value={
            str(self.player.pk): {"state": "running"},
        }):
            result = self.client.get(self.url())
        self.assertEqual(result.context["metrics"], {
            "assigned": 2, "authorized": 1, "requested": 0, "running": 1,
            "unknown": 1, "capacity": 5, "admirals": 1, "fleet": 1,
        })
        self.assertEqual(result.context["instances"][0]["state_label"], "En ejecución")
        self.assertFalse(result.context["instances"][0]["desired"])
        self.assertEqual(result.context["instances"][1]["state_label"], "Sin datos recientes")
        self.assertContains(result, "Cuenta desactivada")
        with patch("cota_cero_portal.admin_views.read_status", return_value={}):
            result = self.client.get(self.url("administracion_instancias"))
        self.assertEqual(result.context["metrics"]["running"], 0)
        self.assertEqual(result.context["metrics"]["unknown"], 2)

    def test_inventory_scoped_and_escaped(self):
        self.client.force_login(self.admin)
        result = self.client.get(self.url("administracion_usuarios"))
        self.assertContains(result, self.player.username)
        self.assertContains(result, self.admiral.username)
        self.assertNotContains(result, self.unrelated.username)
        self.assertContains(self.client.get(self.url("administracion_flota")), "S-91")
        self.assertContains(self.client.get(self.url("administracion_roles")), self.admiral.username)
        malicious = get_user_model().objects.create_user(username="<script>alert(1)</script>")
        RolAlmirante.objects.create(usuario=malicious)
        result = self.client.get(self.url("administracion_usuarios"))
        self.assertContains(result, "&lt;script&gt;")
        self.assertNotContains(result, "<script>alert(1)</script>")

    def test_revocation_immediate(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        get_user_model().objects.filter(pk=self.admin.pk).update(is_superuser=False)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_pagination(self):
        for index in range(30):
            user = get_user_model().objects.create_user(username="extra-%02d" % index)
            RolAlmirante.objects.create(usuario=user)
        self.client.force_login(self.admin)
        for route in ("administracion_usuarios", "administracion_roles"):
            result = self.client.get(self.url(route))
            self.assertEqual(len(result.context["page"]), 25)
            self.assertContains(result, "Siguiente")
            result = self.client.get(self.url(route), {"page": 2})
            self.assertTrue(result.context["page"].has_previous())
            self.assertContains(result, "Anterior")
