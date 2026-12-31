"""Registro de flota: lectura con rol de mando, sin acceso a las partidas."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.admin.models import LogEntry
from django.test import TestCase
from django.urls import reverse

from cota_cero_portal.models import ControlMotor, PlazaJugador, RegistroSubmarino, RolAlmirante


class FleetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.a = User.objects.create_user(username="comandante_a", email="privado@example.com")
        cls.b = User.objects.create_user(username="comandante_b")
        cls.replacement = User.objects.create_user(username="relevo")
        cls.inactive = User.objects.create_user(username="inactivo", is_active=False)
        cls.admiral = User.objects.create_user(username="almirante_flota")
        cls.admin = User.objects.create_superuser(username="admin_flota")
        cls.staff = User.objects.create_user(username="staff_flota", is_staff=True)
        cls.staff.user_permissions.set(Permission.objects.filter(
            content_type__app_label="cota_cero_portal"))
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.a)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.b)
        PlazaJugador.objects.filter(pk=3).update(usuario=cls.inactive)
        RolAlmirante.objects.create(usuario=cls.admiral)
        cls.registration = RegistroSubmarino.objects.create(
            usuario=cls.a, numeral="S-91", modelo="S-90")
        ControlMotor.objects.create(usuario=cls.b, ejecutar=False)

    def setUp(self):
        self.home = reverse("cota_cero_portal:centro_mando")
        self.add = reverse("admin:cota_cero_portal_registrosubmarino_add")
        self.change = reverse("admin:cota_cero_portal_registrosubmarino_change",
                              args=[self.registration.pk])
        self.admin_list = reverse("admin:cota_cero_portal_registrosubmarino_changelist")

    def ficha(self, user):
        return reverse("cota_cero_portal:ficha_submarino", args=[user.pk])

    def test_lista_solo_autorizados_y_estado_por_cuenta(self):
        self.client.force_login(self.admiral)
        with patch("cota_cero_portal.fleet.read_status", return_value={
            str(self.a.pk): {"state": "running", "memory_bytes": 987654321},
            str(self.inactive.pk): {"state": "running"},
            str(self.replacement.pk): {"state": "running"},
        }):
            r = self.client.get(self.home)
        self.assertContains(r, "Comandantes autorizados: 2")
        self.assertContains(r, "Motores en ejecución: 1")
        self.assertContains(r, "S-91")
        self.assertContains(r, "S-90")
        self.assertContains(r, "Sin registrar")
        self.assertContains(r, "Sin datos recientes")
        self.assertNotContains(r, "privado@example.com")
        self.assertNotContains(r, "987654321")
        self.assertNotContains(r, "inactivo")
        self.assertNotContains(r, "relevo")
        self.assertEqual(len(r.context["flota"]), 2)
        self.assertIn("no-store", r["Cache-Control"])

    def test_ficha_estado_observado_vs_solicitado(self):
        self.client.force_login(self.admiral)
        with patch("cota_cero_portal.fleet.read_status", return_value={
            str(self.b.pk): {"state": "running"},
        }):
            r = self.client.get(self.ficha(self.b))
        self.assertContains(r, "En ejecución")
        self.assertContains(r, "Detenido")
        self.assertContains(r, "Sin registrar")
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIn("Cookie", r["Vary"])
        self.assertNotContains(r, reverse("cota_cero_portal:administracion_flota"))

    def test_no_autorizados_y_cabeceras_falsas(self):
        self.assertEqual(self.client.get(self.ficha(self.a)).status_code, 302)
        for u in (self.a, self.b, self.staff, self.replacement):
            with self.subTest(user=u.username):
                self.client.force_login(u)
                self.assertEqual(self.client.get(self.home).status_code, 403)
                self.assertEqual(self.client.get(self.ficha(self.a),
                    HTTP_X_COTA_ROLE="ALMIRANTE").status_code, 403)

    def test_cuenta_revocada_y_reutilizacion_plaza(self):
        self.client.force_login(self.admiral)
        self.assertEqual(self.client.get(self.ficha(self.a)).status_code, 200)
        PlazaJugador.objects.filter(pk=1).update(usuario=self.replacement)
        self.assertEqual(self.client.get(self.ficha(self.a)).status_code, 404)
        self.assertEqual(self.client.get(self.ficha(self.inactive)).status_code, 404)
        self.assertContains(self.client.get(self.ficha(self.replacement)), "Sin registrar")
        self.assertNotContains(self.client.get(self.home), "S-91")
        self.assertTrue(RegistroSubmarino.objects.filter(usuario=self.a).exists())

    def test_revocacion_del_rol_y_metodos_de_escritura(self):
        self.client.force_login(self.admiral)
        self.assertEqual(self.client.head(self.ficha(self.a)).status_code, 200)
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.client, method)(self.ficha(self.a)).status_code, 405)
        RolAlmirante.objects.filter(usuario=self.admiral).update(activo=False)
        self.assertEqual(self.client.get(self.ficha(self.a)).status_code, 403)

    def test_administracion_registra_y_audita_sin_crear_motor(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.home), reverse("cota_cero_portal:administracion_flota"))
        self.assertEqual(self.client.post(self.add, {
            "usuario": self.b.pk, "numeral": "S-92", "modelo": "S-90",
        }).status_code, 302)
        registro = RegistroSubmarino.objects.get(usuario=self.b)
        self.assertEqual(registro.actualizado_por_id, self.admin.pk)
        self.assertTrue(LogEntry.objects.filter(user=self.admin,
            content_type__model="registrosubmarino").exists())
        self.assertFalse(ControlMotor.objects.get(usuario=self.b).ejecutar)
        self.assertEqual(self.client.post(self.change, {
            "usuario": self.b.pk, "numeral": "S-93", "modelo": "S-90"
        }).status_code, 302)
        self.registration.refresh_from_db()
        self.assertEqual(self.registration.usuario_id, self.a.pk)
        self.assertEqual(self.registration.numeral, "S-93")

    def test_administracion_no_registra_inactivos_duplicados_o_sin_plaza(self):
        self.client.force_login(self.admin)
        for user, numeral, model in (
            (self.inactive, "S-93", "S-90"),
            (self.replacement, "S-94", "S-90"),
            (self.b, "S-91", "S-90"),
            (self.b, "s-92", "S-90"),
            (self.b, "S-92", "<script>"),
        ):
            with self.subTest(user=user.username, numeral=numeral, model=model):
                r = self.client.post(self.add, {
                    "usuario": user.pk, "numeral": numeral, "modelo": model})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(RegistroSubmarino.objects.count(), 1)

    def test_almirante_y_staff_no_modifican_registro(self):
        for u in (self.admiral, self.staff):
            self.client.force_login(u)
            for url in (self.admin_list, self.add, self.change):
                self.assertIn(self.client.get(url).status_code, (302, 403))
            self.assertIn(self.client.post(self.add, {
                "usuario": self.b.pk, "numeral": "S-92", "modelo": "S-90",
            }).status_code, (302, 403))
        self.assertEqual(RegistroSubmarino.objects.count(), 1)

    def test_sin_mutacion_y_estado_desconocido(self):
        self.client.force_login(self.admiral)
        with patch("cota_cero_portal.fleet.read_status", return_value={}):
            self.assertContains(self.client.get(self.home), "Motores en ejecución: 0")
            self.assertContains(self.client.get(self.ficha(self.a)), "Sin datos recientes")
        self.assertEqual(RegistroSubmarino.objects.count(), 1)
        self.assertEqual(ControlMotor.objects.count(), 1)
