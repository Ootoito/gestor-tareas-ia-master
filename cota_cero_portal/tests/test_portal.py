from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from cota_cero_portal.models import PlazaJugador


class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.jugador = User.objects.create_user(username="jugador", password="test-pass-123")
        cls.otro = User.objects.create_user(username="otro", password="test-pass-456")
        cls.admin = User.objects.create_superuser(
            username="admin_cc", email="test@example.invalid", password="test-pass-789"
        )
        cls.staff = User.objects.create_user(
            username="staff_cc", password="test-pass-000", is_staff=True
        )
        cls.staff.user_permissions.set(
            Permission.objects.filter(content_type__app_label="cota_cero_portal")
        )
        plaza = PlazaJugador.objects.get(pk=1)
        plaza.usuario = cls.jugador
        plaza.save()

    def test_cinco_plazas_iniciales(self):
        self.assertEqual(list(PlazaJugador.objects.values_list("numero", flat=True)), [1, 2, 3, 4, 5])

    def test_usuario_no_puede_ocupar_dos_plazas(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlazaJugador.objects.filter(pk=2).update(usuario=self.jugador)

    def test_anonimo_redirigido(self):
        respuesta = self.client.get(reverse("cota_cero_portal:home"))
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(respuesta.url.startswith(reverse("cota_cero_portal:login")))

    def test_autorizado_sin_perfil_gestor(self):
        self.client.force_login(self.jugador)
        respuesta = self.client.get(reverse("cota_cero_portal:home"))
        self.assertContains(respuesta, "Acceso autorizado")
        self.assertContains(respuesta, "todavía no está habilitada")
        self.assertIn("no-store", respuesta["Cache-Control"])

    def test_no_autorizado(self):
        self.client.force_login(self.otro)
        self.assertContains(self.client.get(reverse("cota_cero_portal:home")), "Acceso no autorizado", status_code=403)

    def test_superusuario_no_es_jugador_por_defecto(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse("cota_cero_portal:home"))
        self.assertContains(respuesta, "Acceso al mando autorizado")
        self.assertNotContains(respuesta, "/cota-cero/juego/")
        self.assertEqual(self.client.get(reverse("cota_cero_portal:identidad_jugador")).status_code, 403)

    def test_revocacion_inmediata(self):
        self.client.force_login(self.jugador)
        self.assertEqual(self.client.get(reverse("cota_cero_portal:home")).status_code, 200)
        PlazaJugador.objects.filter(pk=1).update(usuario=None)
        self.assertEqual(self.client.get(reverse("cota_cero_portal:home")).status_code, 403)

    def test_usuario_desactivado(self):
        self.client.force_login(self.jugador)
        get_user_model().objects.filter(pk=self.jugador.pk).update(is_active=False)
        self.assertNotEqual(self.client.get(reverse("cota_cero_portal:home")).status_code, 200)

    def test_login_con_cuenta_existente(self):
        respuesta = self.client.post(
            reverse("cota_cero_portal:login"),
            {"username": "jugador", "password": "test-pass-123", "next": "https://example.invalid/"},
        )
        self.assertRedirects(respuesta, reverse("cota_cero_portal:home"))
        self.assertEqual(self.client.get(reverse("cota_cero_portal:home")).status_code, 200)

    def test_login_incorrecto(self):
        respuesta = self.client.post(
            reverse("cota_cero_portal:login"), {"username": "jugador", "password": "incorrecta"}
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_solo_post(self):
        self.client.force_login(self.jugador)
        url = reverse("cota_cero_portal:logout")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse("cota_cero_portal:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_csrf_login_y_logout(self):
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(cliente.post(reverse("cota_cero_portal:login"), {}).status_code, 403)
        cliente.force_login(self.jugador)
        self.assertEqual(cliente.post(reverse("cota_cero_portal:logout")).status_code, 403)

    def test_admin_puede_asignar_y_liberar(self):
        self.client.force_login(self.admin)
        url = reverse("admin:cota_cero_portal_plazajugador_change", args=[2])
        self.assertEqual(self.client.post(url, {"usuario": self.otro.pk, "_save": "Guardar"}).status_code, 302)
        self.assertEqual(PlazaJugador.objects.get(pk=2).usuario_id, self.otro.pk)
        self.assertEqual(self.client.post(url, {"usuario": "", "_save": "Guardar"}).status_code, 302)
        self.assertIsNone(PlazaJugador.objects.get(pk=2).usuario_id)

    def test_admin_no_puede_crear_o_borrar_plazas_desde_web(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:cota_cero_portal_plazajugador_add")).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:cota_cero_portal_plazajugador_add"), {"numero": 6}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:cota_cero_portal_plazajugador_delete", args=[1]), {"post": "yes"}).status_code, 403)
        self.assertEqual(PlazaJugador.objects.count(), 5)

    def test_staff_sin_superusuario_no_administra_plazas(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("admin:cota_cero_portal_plazajugador_changelist")).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:cota_cero_portal_plazajugador_change", args=[2]), {"usuario": self.otro.pk}).status_code, 403)
        self.assertIsNone(PlazaJugador.objects.get(pk=2).usuario_id)
