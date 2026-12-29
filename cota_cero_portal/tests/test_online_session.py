from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from cota_cero_portal.models import ControlMotor, PlazaJugador


class OnlineSessionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.first = User.objects.create_user(username="Wladimir")
        cls.second = User.objects.create_user(username="Wladi")
        cls.other = User.objects.create_user(username="otro", is_staff=True)
        cls.admin = User.objects.create_superuser(username="admin")
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.first)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.second)

    def test_identity_follows_session_and_ignores_spoofed_headers(self):
        for user in (self.first, self.second):
            self.client.force_login(user)
            response = self.client.get(reverse("cota_cero_portal:identidad_jugador"),
                HTTP_X_COTA_USER_ID=str(self.admin.pk), HTTP_X_COTA_PLAYER_SLOT="5")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["username"], user.username)
            self.assertRegex(response.json()["csrf_token"], r"^[A-Za-z0-9]{64}$")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertIn("Cookie", response["Vary"])

    def test_identity_requires_active_authorized_running_player(self):
        url = reverse("cota_cero_portal:identidad_jugador")
        self.assertEqual(self.client.get(url).status_code, 401)
        for user in (self.other, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.first)
        ControlMotor.objects.create(usuario=self.first, ejecutar=False)
        self.assertEqual(self.client.get(url).status_code, 403)
        ControlMotor.objects.filter(usuario=self.first).update(ejecutar=True)
        PlazaJugador.objects.filter(pk=1).update(usuario=None)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.second)
        get_user_model().objects.filter(pk=self.second.pk).update(is_active=False)
        self.assertIn(self.client.get(url).status_code, (401, 403))

    def test_identity_is_read_only(self):
        self.client.force_login(self.first)
        self.assertEqual(self.client.post(reverse("cota_cero_portal:identidad_jugador")).status_code, 405)

    def test_logout_uses_csrf_and_preserves_motor_and_slot(self):
        for use_sessions in (False, True):
            with self.subTest(use_sessions=use_sessions), override_settings(
                CSRF_USE_SESSIONS=use_sessions, CSRF_COOKIE_HTTPONLY=True
            ):
                client = Client(enforce_csrf_checks=True)
                client.force_login(self.first)
                control, _ = ControlMotor.objects.get_or_create(usuario=self.first)
                before = (control.ejecutar, control.reinicio_token, control.solicitado_en)
                identity = client.get(reverse("cota_cero_portal:identidad_jugador")).json()
                logout = reverse("cota_cero_portal:logout")
                self.assertEqual(client.get(logout).status_code, 405)
                self.assertEqual(client.post(logout).status_code, 403)
                self.assertRedirects(client.post(logout, {
                    "csrfmiddlewaretoken": identity["csrf_token"],
                }), reverse("cota_cero_portal:login"))
                self.assertEqual(client.get(reverse("cota_cero_portal:identidad_jugador")).status_code, 401)
                control.refresh_from_db()
                self.assertEqual((control.ejecutar, control.reinicio_token, control.solicitado_en), before)
                self.assertEqual(PlazaJugador.objects.get(pk=1).usuario_id, self.first.pk)

    def test_panel_link_only_active_superuser_not_slot_dependent(self):
        panel = reverse("admin:cota_cero_portal_panel_instancias")
        for user, status in ((self.first, 200), (self.other, 403), (self.admin, 403)):
            self.client.force_login(user)
            response = self.client.get(reverse("cota_cero_portal:home"))
            self.assertEqual(response.status_code, status)
            self.assertEqual(panel in response.content.decode(), user == self.admin)
