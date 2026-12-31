"""Centro de Mando: autorización independiente, revocación y límites."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.admin.models import LogEntry
from django.test import Client, TestCase
from django.urls import reverse

from cota_cero_portal.models import ControlMotor, PlazaJugador, RolAlmirante


class CentroMandoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.jugador = User.objects.create_user(username="comandante")
        cls.almirante = User.objects.create_user(username="almirante")
        cls.otro = User.objects.create_user(username="sin_permiso")
        cls.admin = User.objects.create_superuser(username="admin_mando")
        cls.staff = User.objects.create_user(username="staff_mando", is_staff=True)
        cls.staff.user_permissions.set(
            Permission.objects.filter(content_type__app_label="cota_cero_portal")
        )
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.jugador)
        cls.rol = RolAlmirante.objects.create(usuario=cls.almirante)

    def setUp(self):
        self.home = reverse("cota_cero_portal:home")
        self.mando = reverse("cota_cero_portal:centro_mando")
        self.roles = reverse("admin:cota_cero_portal_rolalmirante_changelist")
        self.alta = reverse("admin:cota_cero_portal_rolalmirante_add")
        self.cambio = reverse("admin:cota_cero_portal_rolalmirante_change",
                              args=[self.rol.pk])
        self.baja = reverse("admin:cota_cero_portal_rolalmirante_delete",
                            args=[self.rol.pk])

    def test_anonimo_redirigido(self):
        respuesta = self.client.get(self.mando)
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(respuesta.url.startswith(reverse("cota_cero_portal:login")))

    def test_jugador_staff_y_otro_no_autorizados(self):
        for usuario in (self.jugador, self.otro, self.staff):
            with self.subTest(usuario=usuario.username):
                self.client.force_login(usuario)
                self.assertContains(self.client.get(self.mando,
                    HTTP_X_COTA_USER_ID=str(self.admin.pk),
                    HTTP_X_COTA_ROLE="ALMIRANTE"), "Acceso no autorizado", status_code=403)
                self.assertNotContains(self.client.get(self.home), self.mando,
                                       status_code=200 if usuario == self.jugador else 403)

    def test_almirante_sin_plaza_ni_staff(self):
        self.client.force_login(self.almirante)
        response = self.client.get(self.mando)
        self.assertContains(response, "Almirante")
        self.assertContains(response, "Sin plaza de jugador")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("Cookie", response["Vary"])
        self.assertNotContains(response, reverse("cota_cero_portal:administracion_roles"))
        home = self.client.get(self.home)
        self.assertContains(home, self.mando)
        self.assertNotContains(home, "/cota-cero/juego/")
        self.assertEqual(self.client.get(reverse("cota_cero_portal:identidad_jugador")).status_code, 403)
        self.assertEqual(self.client.get(reverse("cota_cero_portal:csrf_jugador")).status_code, 403)
        self.assertFalse(ControlMotor.objects.exists())

    def test_almirante_con_plaza_conserva_juego(self):
        PlazaJugador.objects.filter(pk=2).update(usuario=self.almirante)
        self.client.force_login(self.almirante)
        with patch.dict("os.environ", {"COTA_CERO_ONLINE_ENABLED": "1"}):
            self.assertContains(self.client.get(self.home), "/cota-cero/juego/")
        self.assertContains(self.client.get(self.mando), "Plaza 2 asignada")
        self.assertEqual(self.client.get(reverse("cota_cero_portal:identidad_jugador")).status_code, 200)
        PlazaJugador.objects.filter(pk=2).update(usuario=None)
        self.assertEqual(self.client.get(self.mando).status_code, 200)

    def test_revocacion_inmediata_y_reactivacion(self):
        self.client.force_login(self.almirante)
        self.assertEqual(self.client.get(self.mando).status_code, 200)
        RolAlmirante.objects.filter(pk=self.rol.pk).update(activo=False)
        self.assertEqual(self.client.get(self.mando).status_code, 403)
        self.assertEqual(self.client.get(self.home).status_code, 403)
        RolAlmirante.objects.filter(pk=self.rol.pk).update(activo=True)
        self.assertEqual(self.client.get(self.mando).status_code, 200)

    def test_cuenta_inactiva(self):
        self.client.force_login(self.almirante)
        get_user_model().objects.filter(pk=self.almirante.pk).update(is_active=False)
        self.assertIn(self.client.get(self.mando).status_code, (302, 403))

    def test_superusuario_mando_no_juego_automatico(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.mando), reverse("cota_cero_portal:administracion_roles"))
        self.assertContains(self.client.get(self.home), self.mando)
        self.assertNotContains(self.client.get(self.home), "/cota-cero/juego/")
        self.assertFalse(RolAlmirante.objects.filter(usuario=self.admin).exists())

    def test_mando_solo_lectura(self):
        self.client.force_login(self.almirante)
        self.assertEqual(self.client.head(self.mando).status_code, 200)
        for method in ("post", "put", "delete", "patch"):
            self.assertEqual(getattr(self.client, method)(self.mando).status_code, 405)
        self.assertFalse(ControlMotor.objects.exists())

    def test_admin_concede_revoca_y_audita_sin_modificar_plazas(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.roles).status_code, 200)
        self.assertEqual(self.client.post(self.alta, {
            "usuario": self.otro.pk, "activo": "on", "_save": "Guardar"
        }).status_code, 302)
        nuevo = RolAlmirante.objects.get(usuario=self.otro)
        self.assertEqual(nuevo.actualizado_por_id, self.admin.pk)
        self.assertTrue(nuevo.activo)
        self.assertEqual(self.client.post(self.cambio, {
            "usuario": self.jugador.pk, "_save": "Guardar"
        }).status_code, 302)
        self.rol.refresh_from_db()
        self.assertEqual(self.rol.usuario_id, self.almirante.pk)
        self.assertFalse(self.rol.activo)
        self.assertEqual(self.rol.actualizado_por_id, self.admin.pk)
        self.assertTrue(LogEntry.objects.filter(user=self.admin,
            content_type__app_label="cota_cero_portal",
            content_type__model="rolalmirante").exists())
        self.assertEqual(PlazaJugador.objects.get(pk=1).usuario_id, self.jugador.pk)

    def test_no_borrar_rol_desde_admin(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.baja).status_code, 403)
        self.assertEqual(self.client.post(self.baja, {"post": "yes"}).status_code, 403)
        self.assertTrue(RolAlmirante.objects.filter(pk=self.rol.pk).exists())

    def test_staff_con_permiso_modelo_no_puede_administrar_rol(self):
        self.client.force_login(self.staff)
        for url in (self.roles, self.alta, self.cambio, self.baja):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(self.alta, {
            "usuario": self.staff.pk, "activo": "on"
        }).status_code, 403)
        self.assertFalse(RolAlmirante.objects.filter(usuario=self.staff).exists())

    def test_almirante_no_administra_roles_o_instancias(self):
        self.client.force_login(self.almirante)
        self.assertIn(self.client.get(self.roles).status_code, (302, 403))
        self.assertIn(self.client.post(self.alta, {
            "usuario": self.otro.pk, "activo": "on"
        }).status_code, (302, 403))
        self.assertIn(self.client.get(reverse(
            "admin:cota_cero_portal_panel_instancias")).status_code, (302, 403))
        self.assertFalse(RolAlmirante.objects.filter(usuario=self.otro).exists())

    def test_alta_admin_exige_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.alta, {
            "usuario": self.otro.pk, "activo": "on"
        }).status_code, 403)
        self.assertFalse(RolAlmirante.objects.filter(usuario=self.otro).exists())

    def test_admin_no_otorga_a_cuenta_inactiva_ni_duplica(self):
        self.client.force_login(self.admin)
        get_user_model().objects.filter(pk=self.otro.pk).update(is_active=False)
        self.assertEqual(self.client.post(self.alta, {
            "usuario": self.otro.pk, "activo": "on"
        }).status_code, 200)
        self.assertFalse(RolAlmirante.objects.filter(usuario=self.otro).exists())
        self.assertEqual(self.client.post(self.alta, {
            "usuario": self.almirante.pk, "activo": "on"
        }).status_code, 200)
        self.assertEqual(RolAlmirante.objects.filter(usuario=self.almirante).count(), 1)
