"""Contrato HTTP del gateway, sin Nginx ni proceso de simulación."""
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from cota_cero_portal.models import PlazaJugador


class GatewayTests(TestCase):
    # Credencial ficticia exclusiva de la batería de pruebas.
    secret = "a" * 64

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.jugador = User.objects.create_user(username="cc_jugador")
        cls.otro = User.objects.create_user(username="cc_otro")
        cls.admin = User.objects.create_superuser(username="cc_admin")
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.jugador)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.otro)

    def setUp(self):
        self.env = patch.dict(os.environ, {"COTA_CERO_GATEWAY_SECRET": self.secret})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.url = reverse("cota_cero_portal:gateway_verificar")
        self.client = Client(enforce_csrf_checks=True)

    def consultar(self, original="GET", **headers):
        values = {
            "HTTP_X_COTA_GATEWAY_SECRET": self.secret,
            "HTTP_X_COTA_ORIGINAL_METHOD": original,
        }
        values.update(headers)
        return self.client.get(self.url, **values)

    def assert_rechazo(self, response, status):
        self.assertEqual(response.status_code, status)
        self.assertNotIn("X-Cota-User-Id", response)
        self.assertNotIn("X-Cota-Player-Slot", response)
        self.assertNotIn("Location", response)
        self.assertIn("no-store", response["Cache-Control"])

    def test_autorizacion_devuelve_pk_y_plaza(self):
        self.client.force_login(self.jugador)
        r = self.consultar()
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r.content, b"")
        self.assertEqual(r["X-Cota-User-Id"], str(self.jugador.pk))
        self.assertEqual(r["X-Cota-Player-Slot"], "1")
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIn("Cookie", r["Vary"])

    def test_segundo_usuario_obtiene_su_propia_identidad(self):
        self.client.force_login(self.otro)
        r = self.consultar()
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r["X-Cota-User-Id"], str(self.otro.pk))
        self.assertEqual(r["X-Cota-Player-Slot"], "2")

    def test_anonimo(self):
        self.assert_rechazo(self.consultar(), 401)

    def test_usuario_sin_plaza(self):
        self.client.force_login(self.admin)
        self.assert_rechazo(self.consultar(), 403)

    def test_usuario_desactivado(self):
        self.client.force_login(self.jugador)
        get_user_model().objects.filter(pk=self.jugador.pk).update(is_active=False)
        r = self.consultar()
        self.assertIn(r.status_code, (401, 403))
        self.assert_rechazo(r, r.status_code)

    def test_revocacion_sin_cerrar_sesion(self):
        self.client.force_login(self.jugador)
        self.assertEqual(self.consultar().status_code, 204)
        PlazaJugador.objects.filter(pk=1).update(usuario=None)
        self.assert_rechazo(self.consultar(), 403)

    def test_reasignacion_no_transfiere_identidad(self):
        self.client.force_login(self.jugador)
        PlazaJugador.objects.filter(pk=1).update(usuario=self.admin)
        self.assert_rechazo(self.consultar(), 403)
        self.client.force_login(self.admin)
        r = self.consultar()
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r["X-Cota-User-Id"], str(self.admin.pk))
        self.assertEqual(r["X-Cota-Player-Slot"], "1")

    def test_plaza_fuera_del_limite_no_autoriza(self):
        PlazaJugador.objects.create(numero=6, usuario=self.admin)
        self.client.force_login(self.admin)
        self.assert_rechazo(self.consultar(), 403)

    def test_cabeceras_identidad_suplantadas_son_ignoradas(self):
        self.client.force_login(self.jugador)
        r = self.consultar(HTTP_X_COTA_USER_ID=str(self.otro.pk),
                           HTTP_X_COTA_PLAYER_SLOT="2")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r["X-Cota-User-Id"], str(self.jugador.pk))
        self.assertEqual(r["X-Cota-Player-Slot"], "1")

    def test_cabecera_identidad_sin_sesion_no_autoriza(self):
        self.assert_rechazo(self.consultar(HTTP_X_COTA_USER_ID=str(self.jugador.pk)), 401)

    def test_acceso_directo_sin_secreto(self):
        self.client.force_login(self.jugador)
        self.assert_rechazo(self.client.get(self.url), 404)

    def test_secreto_incorrecto_o_malformado(self):
        self.client.force_login(self.jugador)
        for value in ("b" * 64, "", "a" * 63, "á" * 64):
            with self.subTest(value=value):
                self.assert_rechazo(self.consultar(HTTP_X_COTA_GATEWAY_SECRET=value), 404)

    def test_sin_configuracion_no_autoriza(self):
        self.client.force_login(self.jugador)
        os.environ.pop("COTA_CERO_GATEWAY_SECRET")
        self.assert_rechazo(self.consultar(), 404)

    def test_configuracion_malformada_no_autoriza(self):
        self.client.force_login(self.jugador)
        os.environ["COTA_CERO_GATEWAY_SECRET"] = "inseguro"
        self.assert_rechazo(self.consultar(HTTP_X_COTA_GATEWAY_SECRET="inseguro"), 404)

    def test_metodos_originales_unsafe_o_ausentes_denegados(self):
        self.client.force_login(self.jugador)
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "", "get"):
            with self.subTest(method=method):
                self.assert_rechazo(self.consultar(original=method), 403)

    def test_head(self):
        self.client.force_login(self.jugador)
        r = self.client.head(self.url, HTTP_X_COTA_GATEWAY_SECRET=self.secret,
                             HTTP_X_COTA_ORIGINAL_METHOD="HEAD")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r["X-Cota-User-Id"], str(self.jugador.pk))

    def test_post_directo_no_autorizado_aunque_tenga_cabeceras(self):
        self.client.force_login(self.jugador)
        r = self.client.post(self.url, HTTP_X_COTA_GATEWAY_SECRET=self.secret,
                             HTTP_X_COTA_ORIGINAL_METHOD="GET")
        # Django puede rechazarlo ya en su middleware CSRF.
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("X-Cota-User-Id", r)

    def test_logout_invalida_acceso(self):
        self.client.force_login(self.jugador)
        self.client.logout()
        self.assert_rechazo(self.consultar(), 401)
