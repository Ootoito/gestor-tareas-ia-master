from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from cota_cero_portal.models import CuentaCotaCero, PlazaJugador, ControlMotor, RegistroSubmarino, RolAlmirante

User = get_user_model()
PW = "Vela-Marea-93-XP!"
NEW = "Bruma-Estela-53-Z!"


@override_settings(AUTH_PASSWORD_VALIDATORS=[
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
])
class AdminUserTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username="control", password=PW)
        cls.shared = User.objects.create_user(username="compartida", password=PW)
        cls.other = User.objects.create_user(username="ajena", password=PW)
        cls.staff = User.objects.create_user(username="personal", is_staff=True, password=PW)
        cls.managed = User.objects.create_user(username="exclusiva", password=PW)
        CuentaCotaCero.objects.create(usuario=cls.managed, exclusiva=True)
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.shared)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.managed)
        ControlMotor.objects.create(usuario=cls.managed, ejecutar=False)
        RolAlmirante.objects.create(usuario=cls.shared)
        RegistroSubmarino.objects.create(usuario=cls.managed, numeral="S-7", modelo="S-90")

    def setUp(self):
        self.client.force_login(self.admin)

    def url(self, action="", user=None):
        name = "administracion_usuario_" + action if action else "administracion_usuarios"
        return reverse("cota_cero_portal:" + name, args=[user.pk] if user else [])

    def create_data(self, username="nuevo", password=PW):
        return {"username": username, "first_name": "Nuevo", "last_name": "Jugador",
                "password1": password, "password2": password, "exclusiva": "on"}

    def reset_data(self, pw=NEW):
        return {"new_password1": pw, "new_password2": pw, "confirmar": "on"}

    def slot(self, user, anterior, plaza):
        return self.client.post(self.url("plaza", user), {"anterior": anterior, "plaza": plaza, "confirmar": "on"})

    def test_create_and_list_without_slot(self):
        self.assertEqual(self.client.get(self.url("nuevo")).status_code, 200)
        result = self.client.post(self.url("nuevo"), self.create_data(), follow=True)
        self.assertContains(result, "Cuenta creada sin plaza")
        self.assertNotContains(result, PW)
        u = User.objects.get(username="nuevo")
        self.assertTrue(u.check_password(PW))
        self.assertNotEqual(u.password, PW)
        self.assertTrue(u.cuenta_cota_cero.exclusiva)
        self.assertFalse(u.is_staff or u.is_superuser)
        self.assertFalse(PlazaJugador.objects.filter(usuario=u).exists())
        self.assertContains(result, "nuevo")
        self.assertEqual(self.slot(u, 0, 3).status_code, 302)
        self.assertEqual(PlazaJugador.objects.get(pk=3).usuario_id, u.pk)

    def test_invalid_creation_no_account_or_slot(self):
        for data in (self.create_data("compartida"), self.create_data("debil", "123"), {**self.create_data("sin-confirmar"), "exclusiva": ""}):
            self.assertEqual(self.client.post(self.url("nuevo"), data).status_code, 200)
        self.assertFalse(User.objects.filter(username__in=["debil", "sin-confirmar"]).exists())
        self.assertEqual(PlazaJugador.objects.exclude(usuario=None).count(), 2)

    def test_link_exact_and_no_upgrade(self):
        self.assertEqual(self.client.post(self.url("vincular"), {"username": "ajena", "confirmar": "on"}).status_code, 302)
        self.assertFalse(CuentaCotaCero.objects.get(usuario=self.other).exclusiva)
        self.other.refresh_from_db()
        self.assertTrue(self.other.check_password(PW))
        self.assertFalse(PlazaJugador.objects.filter(usuario=self.other).exists())
        self.assertEqual(self.client.post(self.url("vincular"), {"username": "exclusiva", "confirmar": "on"}).status_code, 302)
        self.assertTrue(CuentaCotaCero.objects.get(usuario=self.managed).exclusiva)
        self.assertEqual(self.client.post(self.url("vincular"), {"username": "AJENA", "confirmar": "on"}).status_code, 200)

    def test_edit_deactivate_and_reactivate_preserve_relations(self):
        endpoint = self.url("editar", self.managed)
        self.assertEqual(self.client.post(endpoint, {"first_name": "Mar", "last_name": "Azul", "confirmar": "on"}).status_code, 302)
        self.managed.refresh_from_db()
        self.assertFalse(self.managed.is_active)
        self.assertEqual(self.managed.first_name, "Mar")
        self.assertEqual(PlazaJugador.objects.get(pk=2).usuario_id, self.managed.pk)
        self.assertFalse(ControlMotor.objects.get(usuario=self.managed).ejecutar)
        self.assertTrue(RegistroSubmarino.objects.filter(usuario=self.managed).exists())
        self.assertEqual(self.client.post(endpoint, {"first_name": "Mar", "last_name": "Azul", "is_active": "on", "confirmar": "on"}).status_code, 302)
        self.managed.refresh_from_db()
        self.assertTrue(self.managed.is_active)

    def test_password_validated_hashed_and_old_rejected(self):
        endpoint = self.url("contrasena", self.managed)
        self.assertEqual(self.client.post(endpoint, self.reset_data("short")).status_code, 200)
        self.managed.refresh_from_db()
        self.assertTrue(self.managed.check_password(PW))
        result = self.client.post(endpoint, self.reset_data(), follow=True)
        self.assertContains(result, "Contraseña restablecida")
        self.assertNotContains(result, NEW)
        self.managed.refresh_from_db()
        self.assertTrue(self.managed.check_password(NEW))
        self.assertFalse(self.managed.check_password(PW))

    def test_protected_account_and_outside_scope(self):
        for user, code in ((self.shared, 403), (self.other, 404), (self.admin, 404)):
            for action in ("editar", "contrasena"):
                self.assertEqual(self.client.get(self.url(action, user)).status_code, code)
                self.assertEqual(self.client.post(self.url(action, user), self.reset_data()).status_code, code)
        self.shared.refresh_from_db()
        self.assertTrue(self.shared.check_password(PW))

    def test_elevated_managed_accounts_cannot_be_modified(self):
        group = Group.objects.create(name="otra-app")
        self.managed.groups.add(group)
        self.assertEqual(self.client.post(self.url("contrasena", self.managed), self.reset_data()).status_code, 403)
        self.managed.groups.clear()
        self.managed.user_permissions.add(Permission.objects.first())
        self.assertEqual(self.client.get(self.url("editar", self.managed)).status_code, 403)
        self.managed.user_permissions.clear()
        User.objects.filter(pk=self.managed.pk).update(is_staff=True)
        self.assertEqual(self.client.get(self.url("editar", self.managed)).status_code, 403)

    def test_slots_no_eviction_outside_range_or_stale(self):
        for requested in (1, 6, -1):
            self.assertEqual(self.slot(self.managed, 2, requested).status_code, 200)
        self.assertEqual(self.slot(self.managed, 0, 3).status_code, 409)
        self.assertEqual(PlazaJugador.objects.get(pk=1).usuario_id, self.shared.pk)
        self.assertEqual(PlazaJugador.objects.get(pk=2).usuario_id, self.managed.pk)
        self.assertEqual(self.slot(self.managed, 2, 3).status_code, 302)
        self.assertIsNone(PlazaJugador.objects.get(pk=2).usuario_id)
        self.assertEqual(PlazaJugador.objects.get(pk=3).usuario_id, self.managed.pk)
        self.assertEqual(self.slot(self.managed, 3, 0).status_code, 302)
        self.assertFalse(PlazaJugador.objects.filter(usuario=self.managed).exists())
        self.assertTrue(ControlMotor.objects.filter(usuario=self.managed).exists())
        self.assertTrue(RegistroSubmarino.objects.filter(usuario=self.managed).exists())
        self.assertContains(self.client.get(self.url()), "exclusiva")

    def test_releasing_shared_remains_listed_and_preserves_role(self):
        self.assertEqual(self.slot(self.shared, 1, 0).status_code, 302)
        self.assertFalse(CuentaCotaCero.objects.get(usuario=self.shared).exclusiva)
        self.assertTrue(RolAlmirante.objects.get(usuario=self.shared).activo)
        self.assertContains(self.client.get(self.url()), "compartida")

    def test_inactive_cannot_assign(self):
        User.objects.filter(pk=self.managed.pk).update(is_active=False)
        self.assertEqual(self.slot(self.managed, 2, 3).status_code, 200)
        self.assertEqual(PlazaJugador.objects.get(pk=2).usuario_id, self.managed.pk)
        self.assertEqual(self.slot(self.managed, 2, 0).status_code, 302)

    def test_permissions_csrf_and_methods(self):
        routes = [self.url("nuevo"), self.url("vincular")] + [self.url(a, self.managed) for a in ("editar", "contrasena", "plaza")]
        for user in (self.shared, self.staff, self.other):
            self.client.force_login(user)
            for url in routes:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        for url in routes:
            self.assertEqual(client.post(url, {}).status_code, 403)
            self.assertEqual(client.put(url, {}).status_code, 403)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.put(url, {}).status_code, 405)
        self.assertFalse(User.objects.filter(username="nuevo").exists())

    def test_search_scoped_and_query_retained(self):
        response = self.client.get(self.url(), {"q": "exclusiva"})
        self.assertContains(response, "exclusiva")
        self.assertNotContains(response, "<strong>compartida</strong>")
        response = self.client.get(self.url(), {"q": "ajena"})
        self.assertContains(response, "No hay cuentas vinculadas que coincidan.")

        for i in range(26):
            u = User.objects.create_user(username="grupo-prueba-%02d" % i)
            CuentaCotaCero.objects.create(usuario=u)
        response = self.client.get(self.url(), {"q": "grupo-prueba"})
        self.assertContains(response, "?page=2&amp;q=grupo-prueba")
        self.assertEqual(len(response.context["page"]), 25)
        response = self.client.get(self.url(), {"q": "grupo-prueba", "page": "2"})
        self.assertEqual(len(response.context["page"]), 1)
