import os
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from cota_cero_portal.models import PlazaJugador


class GatewayCsrfTests(TestCase):
    secret = "b" * 64
    origin = "https://testserver"

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.jugador = User.objects.create_user(username="cc_csrf_jugador")
        cls.otro = User.objects.create_user(username="cc_csrf_otro")
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.jugador)

    def setUp(self):
        env = patch.dict(os.environ, {"COTA_CERO_GATEWAY_SECRET": self.secret})
        env.start()
        self.addCleanup(env.stop)
        self.client = Client(enforce_csrf_checks=True)
        self.gateway = reverse("cota_cero_portal:gateway_verificar")
        self.csrf = reverse("cota_cero_portal:csrf_jugador")

    def token(self, client=None):
        client = client or self.client
        response = client.get(self.csrf, secure=True)
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    def escribir(self, token=None, method="POST", client=None, **headers):
        client = client or self.client
        arguments = {
            "HTTP_X_COTA_GATEWAY_SECRET": self.secret,
            "HTTP_X_COTA_ORIGINAL_METHOD": method,
            "HTTP_ORIGIN": self.origin,
        }
        if token is not None:
            arguments["HTTP_X_CSRFTOKEN"] = token
        arguments.update(headers)
        arguments = {key: value for key, value in arguments.items() if value is not None}
        return client.post(self.gateway, data=b"", content_type="application/octet-stream",
                           secure=True, **arguments)

    def rechazo(self, response, status):
        self.assertEqual(response.status_code, status)
        self.assertNotIn("X-Cota-User-Id", response)
        self.assertNotIn("X-Cota-Player-Slot", response)
        self.assertNotIn("Location", response)

    def autorizado(self, response):
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["X-Cota-User-Id"], str(self.jugador.pk))
        self.assertEqual(response["X-Cota-Player-Slot"], "1")
        self.assertIn("no-store", response["Cache-Control"])

    def test_token_solo_para_jugadores(self):
        r = self.client.get(self.csrf, secure=True)
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("csrf_token", r.json())
        self.client.force_login(self.otro)
        r = self.client.get(self.csrf, secure=True)
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("csrf_token", r.json())

    def test_token_enmascarado_no_cacheable(self):
        self.client.force_login(self.jugador)
        r = self.client.get(self.csrf, secure=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["csrf_token"]), 64)
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIn("Cookie", r["Vary"])
        self.assertNotIn("Access-Control-Allow-Origin", r)

    def test_metodos_de_escritura_con_token(self):
        self.client.force_login(self.jugador)
        token = self.token()
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                self.autorizado(self.escribir(token, method))

    def test_sin_token(self):
        self.client.force_login(self.jugador)
        self.token()
        self.rechazo(self.escribir(), 403)

    def test_token_incorrecto(self):
        self.client.force_login(self.jugador)
        self.token()
        self.rechazo(self.escribir("z" * 64), 403)

    def test_token_de_otra_sesion(self):
        self.client.force_login(self.jugador)
        self.token()
        other = Client(enforce_csrf_checks=True)
        other.force_login(self.jugador)
        self.rechazo(self.escribir(self.token(other)), 403)

    @override_settings(CSRF_USE_SESSIONS=False)
    def test_sin_cookie_csrf(self):
        self.client.force_login(self.jugador)
        token = self.token()
        self.client.cookies.pop(settings.CSRF_COOKIE_NAME, None)
        self.rechazo(self.escribir(token), 403)

    def test_origen_externo(self):
        self.client.force_login(self.jugador)
        self.rechazo(self.escribir(self.token(), HTTP_ORIGIN="https://otro.example"), 403)

    @override_settings(CSRF_TRUSTED_ORIGINS=["https://otra-app.example"])
    def test_origen_confiable_de_otra_app_tambien_denegado(self):
        self.client.force_login(self.jugador)
        self.rechazo(self.escribir(self.token(), HTTP_ORIGIN="https://otra-app.example"), 403)

    def test_https_sin_origin_ni_referer(self):
        self.client.force_login(self.jugador)
        self.rechazo(self.escribir(self.token(), HTTP_ORIGIN=None), 403)

    def test_https_referer_mismo_origen(self):
        self.client.force_login(self.jugador)
        # Omitimos por completo la cabecera Origin (no un valor vacío).
        token = self.token()
        r = self.client.post(self.gateway, data=b"", content_type="application/octet-stream",
                             secure=True, HTTP_REFERER=self.origin + "/cota-cero/juego/",
                             HTTP_X_COTA_GATEWAY_SECRET=self.secret,
                             HTTP_X_COTA_ORIGINAL_METHOD="PUT", HTTP_X_CSRFTOKEN=token)
        self.autorizado(r)

    def test_escritura_sin_secreto(self):
        self.client.force_login(self.jugador)
        self.rechazo(self.escribir(self.token(), HTTP_X_COTA_GATEWAY_SECRET=""), 404)

    def test_revocacion_con_token_valido(self):
        self.client.force_login(self.jugador)
        token = self.token()
        self.autorizado(self.escribir(token))
        PlazaJugador.objects.filter(pk=1).update(usuario=None)
        self.rechazo(self.escribir(token), 403)
        self.assertEqual(self.client.get(self.csrf, secure=True).status_code, 403)

    def test_get_no_puede_autorizar_escritura(self):
        self.client.force_login(self.jugador)
        r = self.client.get(self.gateway, secure=True, HTTP_X_COTA_GATEWAY_SECRET=self.secret,
                            HTTP_X_COTA_ORIGINAL_METHOD="DELETE", HTTP_X_CSRFTOKEN=self.token())
        self.rechazo(r, 403)

    def test_post_no_puede_autorizar_get(self):
        self.client.force_login(self.jugador)
        self.rechazo(self.escribir(self.token(), method="GET"), 403)

    def test_cuerpo_no_se_admite_en_subpeticion(self):
        self.client.force_login(self.jugador)
        token = self.token()
        r = self.client.post(self.gateway, data={"csrfmiddlewaretoken": token},
                             secure=True, HTTP_ORIGIN=self.origin,
                             HTTP_X_COTA_GATEWAY_SECRET=self.secret,
                             HTTP_X_COTA_ORIGINAL_METHOD="POST", HTTP_X_CSRFTOKEN=token)
        self.rechazo(r, 403)

    @override_settings(CSRF_USE_SESSIONS=True)
    def test_csrf_almacenado_en_sesion(self):
        self.client.force_login(self.jugador)
        self.autorizado(self.escribir(self.token()))

    @override_settings(CSRF_COOKIE_HTTPONLY=True)
    def test_cookie_httponly(self):
        self.client.force_login(self.jugador)
        self.autorizado(self.escribir(self.token()))
