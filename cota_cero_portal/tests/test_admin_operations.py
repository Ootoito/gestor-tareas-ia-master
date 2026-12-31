from unittest.mock import patch
from datetime import datetime, timezone

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from cota_cero_portal.models import AuditoriaAdministracion, CuentaCotaCero, ControlMotor, PlazaJugador, RegistroSubmarino, RolAlmirante
from cota_cero_portal.services import diseno_submarinos_autorizado, mando_autorizado, plaza_autorizada, es_administrador_tecnico

User = get_user_model()


class AdministrationOperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username="admin-ops", password="test")
        cls.player = User.objects.create_user(username="player-ops", password="test")
        cls.other = User.objects.create_user(username="other-ops")
        cls.unlinked = User.objects.create_user(username="unlinked-ops")
        CuentaCotaCero.objects.create(usuario=cls.player, exclusiva=True)
        CuentaCotaCero.objects.create(usuario=cls.other)
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.player)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.other)

    def setUp(self):
        self.client.force_login(self.admin)

    def url(self, route, arg=None):
        return reverse("cota_cero_portal:administracion_" + route, args=[] if arg is None else [arg])

    def role(self, route, target, enabled=True, previous=False):
        return self.client.post(self.url(route, target.pk), {
            "activo": "on" if enabled else "", "anterior": str(previous), "confirmar": "on",
        })

    def post_fleet(self, target, numeral, model="S-90", rev=None):
        url = self.url("flota_editar", target.pk)
        if rev is None:
            rev = self.client.get(url).context["admin_form"].initial["revision"]
        return self.client.post(url, {"numeral": numeral, "modelo": model, "revision": rev, "confirmar": "on"})

    def motor(self, slot, action, rev=None, uid=None):
        url = self.url("motor", slot)
        if rev is None:
            form = self.client.get(url).context["admin_form"]
            rev, uid = form.initial["revision"], form.initial["usuario_id"]
        return self.client.post(url, {"accion": action, "revision": rev, "usuario_id": uid, "confirmar": "on"})

    def test_role_grant_revoke_and_designer_independent(self):
        self.assertEqual(self.role("rol_almirante", self.player).status_code, 302)
        self.assertTrue(mando_autorizado(self.player))
        self.assertEqual(RolAlmirante.objects.get(usuario=self.player).actualizado_por, self.admin)
        self.assertEqual(self.role("rol_diseno", self.other).status_code, 302)
        self.assertTrue(diseno_submarinos_autorizado(self.other))
        self.assertTrue(diseno_submarinos_autorizado(self.admin))
        self.assertFalse(mando_autorizado(self.other))
        self.assertFalse(es_administrador_tecnico(self.other))
        self.assertEqual(self.role("rol_almirante", self.player, False, True).status_code, 302)
        self.assertFalse(mando_autorizado(self.player))
        self.assertEqual(self.role("rol_diseno", self.other, False, True).status_code, 302)
        self.assertFalse(diseno_submarinos_autorizado(self.other))
        self.assertEqual(AuditoriaAdministracion.objects.count(), 4)
        self.assertTrue(plaza_autorizada(self.player))

    def test_inactive_and_stale_roles(self):
        User.objects.filter(pk=self.other.pk).update(is_active=False)
        self.assertEqual(self.role("rol_diseno", self.other).status_code, 200)
        self.assertFalse(diseno_submarinos_autorizado(self.other))
        self.assertEqual(self.role("rol_almirante", self.player).status_code, 302)
        self.assertEqual(self.role("rol_almirante", self.player, False, False).status_code, 409)
        self.assertTrue(mando_autorizado(self.player))
        self.assertEqual(AuditoriaAdministracion.objects.count(), 1)

    def test_role_does_not_make_admin_or_player(self):
        PlazaJugador.objects.filter(usuario=self.other).update(usuario=None)
        self.assertEqual(self.role("rol_diseno", self.other).status_code, 302)
        self.assertIsNone(plaza_autorizada(self.other))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url("auditoria")).status_code, 403)

    def test_fleet_create_edit_duplicate_and_stale(self):
        self.assertEqual(self.post_fleet(self.player, "S-91").status_code, 302)
        row = RegistroSubmarino.objects.get(usuario=self.player)
        self.assertEqual(row.actualizado_por, self.admin)
        self.assertEqual(self.post_fleet(self.other, "S-91").status_code, 200)
        self.assertFalse(RegistroSubmarino.objects.filter(usuario=self.other).exists())
        self.assertEqual(self.post_fleet(self.player, "S-92", rev="sin-registro").status_code, 409)
        self.assertEqual(self.post_fleet(self.player, "S-93").status_code, 302)
        self.assertEqual(RegistroSubmarino.objects.get(usuario=self.player).numeral, "S-93")
        self.assertEqual(self.post_fleet(self.player, "<script>").status_code, 200)
        self.assertEqual(AuditoriaAdministracion.objects.filter(accion="flota").count(), 2)

    def test_new_registry_requires_active_slot(self):
        PlazaJugador.objects.filter(usuario=self.player).update(usuario=None)
        self.assertEqual(self.client.get(self.url("flota_editar", self.player.pk)).status_code, 403)
        self.assertEqual(self.client.get(self.url("flota_editar", self.unlinked.pk)).status_code, 404)
        self.assertEqual(RegistroSubmarino.objects.count(), 0)

    @patch("django.utils.timezone.now", return_value=datetime(2026, 12, 31, 12, tzinfo=timezone.utc))
    def test_motor_requests_restart_replay_and_desired(self, _clock):
        self.assertEqual(self.motor(1, "stop").status_code, 302)
        control = ControlMotor.objects.get(usuario=self.player)
        self.assertFalse(control.ejecutar)
        self.assertIsNone(control.reinicio_token)
        self.assertEqual(self.motor(1, "restart").status_code, 200)
        self.assertEqual(self.motor(1, "start").status_code, 302)
        control.refresh_from_db()
        self.assertTrue(control.ejecutar)
        stamp = str(control.revision_solicitud)
        self.assertEqual(self.motor(1, "restart", stamp, self.player.pk).status_code, 302)
        control.refresh_from_db()
        token = control.reinicio_token
        self.assertIsNotNone(token)
        self.assertEqual(self.motor(1, "restart", stamp, self.player.pk).status_code, 409)
        control.refresh_from_db()
        self.assertEqual(control.reinicio_token, token)
        self.assertEqual(AuditoriaAdministracion.objects.count(), 3)
        self.assertEqual(control.revision_solicitud, 3)

    @patch("django.utils.timezone.now", return_value=datetime(2026, 12, 31, 12, tzinfo=timezone.utc))
    def test_motor_stale_form_after_stop_start_and_legacy_admin(self, _clock):
        self.assertEqual(self.motor(1, "restart").status_code, 302)
        control = ControlMotor.objects.get(usuario=self.player)
        old_revision = str(control.revision_solicitud)
        old_time = control.solicitado_en
        self.assertEqual(self.motor(1, "stop").status_code, 302)
        # The old Django admin also goes through the shared request service.
        legacy = reverse("admin:cota_cero_portal_panel_instancias")
        self.assertEqual(self.client.post(legacy, {
            "slot": 1, "user_id": self.player.pk, "action": "start",
        }).status_code, 302)
        control.refresh_from_db()
        self.assertTrue(control.ejecutar)
        self.assertEqual(control.solicitado_en, old_time)
        self.assertEqual(control.revision_solicitud, 3)
        self.assertEqual(self.motor(1, "restart", old_revision, self.player.pk).status_code, 409)
        control.refresh_from_db()
        self.assertIsNone(control.reinicio_token)
        self.assertEqual(control.revision_solicitud, 3)
        self.assertEqual(AuditoriaAdministracion.objects.count(), 2)

    def test_motor_reassigned_slot_cannot_control_other(self):
        rev = self.client.get(self.url("motor", 1)).context["admin_form"].initial["revision"]
        PlazaJugador.objects.filter(pk=2).update(usuario=None)
        PlazaJugador.objects.filter(pk=1).update(usuario=self.other)
        self.assertEqual(self.motor(1, "stop", rev, self.player.pk).status_code, 409)
        self.assertFalse(ControlMotor.objects.exists())
        self.assertEqual(AuditoriaAdministracion.objects.count(), 0)

    def test_observed_status_and_restart_confirmation(self):
        self.assertEqual(self.motor(1, "restart").status_code, 302)
        token = ControlMotor.objects.get(usuario=self.player).reinicio_token
        with patch("cota_cero_portal.admin_views.read_status", return_value={
            str(self.player.pk): {"state": "running", "restart_token": str(token), "restart_result": "done", "memory_bytes": 2**20}
        }):
            result = self.client.get(self.url("instancias"))
        self.assertContains(result, "Reinicio aplicado")
        self.assertContains(result, "MiB")
        with patch("cota_cero_portal.admin_views.read_status", return_value={}):
            self.assertNotContains(self.client.get(self.url("instancias")), "Reinicio aplicado")
            self.assertContains(self.client.get(self.url("instancias")), "Reinicio sin confirmación reciente")

    def test_prior_user_operations_audited_no_passwords(self):
        response = self.client.post(self.url("usuario_nuevo"), {
            "username": "audited", "first_name": "", "last_name": "", "password1": "Marea-93-secret", "password2": "Marea-93-secret", "exclusiva": "on",
        })
        self.assertEqual(response.status_code, 302)
        new_user = User.objects.get(username="audited")
        self.assertEqual(self.client.post(self.url("usuario_plaza", new_user.pk), {"plaza": 3, "anterior": 0, "confirmar": "on"}).status_code, 302)
        self.assertEqual(self.client.post(self.url("usuario_editar", new_user.pk), {"first_name": "A", "is_active": "on", "confirmar": "on"}).status_code, 302)
        self.assertEqual(self.client.post(self.url("usuario_contrasena", new_user.pk), {"new_password1": "Estela-93-secret", "new_password2": "Estela-93-secret", "confirmar": "on"}).status_code, 302)
        self.assertEqual(self.client.post(self.url("usuario_vincular"), {"username": "unlinked-ops", "confirmar": "on"}).status_code, 302)
        self.assertEqual(set(AuditoriaAdministracion.objects.values_list("accion", flat=True)),
                         {"cuenta_alta", "cuenta_editar", "cuenta_contrasena", "cuenta_vincular", "plaza"})
        result = self.client.get(self.url("auditoria"), {"accion": "cuenta_contrasena"})
        self.assertEqual(len(result.context["page"]), 1)
        self.assertNotContains(result, "Estela-93-secret")
        self.assertNotIn("Marea-93-secret", str(list(AuditoriaAdministracion.objects.values())))
        self.assertNotIn(new_user.password, str(list(AuditoriaAdministracion.objects.values())))

    def test_audit_failure_rolls_back_motor(self):
        with patch("cota_cero_portal.admin_operations_views.audit", side_effect=RuntimeError("test")):
            with self.assertRaises(RuntimeError):
                self.motor(1, "stop")
        self.assertFalse(ControlMotor.objects.exists())

    def test_protection_csrf_and_read_only_audit(self):
        self.assertEqual(self.role("rol_almirante", self.player).status_code, 302)
        urls = [self.url("rol_almirante", self.player.pk), self.url("rol_diseno", self.player.pk),
                self.url("flota_editar", self.player.pk), self.url("motor", 1), self.url("auditoria")]
        self.client.force_login(self.player)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        for url in urls:
            self.assertEqual(client.post(url, {}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url("auditoria"), {}).status_code, 405)
        self.assertEqual(AuditoriaAdministracion.objects.count(), 1)

    def test_audit_search_pagination_and_confirmation(self):
        from cota_cero_portal.admin_audit import audit
        for _ in range(26):
            audit(self.admin, self.player, "motor_start", "Solicitud.")
        result = self.client.get(self.url("auditoria"), {"q": "player-ops", "accion": "motor_start"})
        self.assertEqual(len(result.context["page"]), 25)
        self.assertContains(result, "page=2&amp;q=player-ops&amp;accion=motor_start")
        result = self.client.get(self.url("auditoria"), {"q": "player-ops", "accion": "motor_start", "page": 2})
        self.assertEqual(len(result.context["page"]), 1)
        self.assertEqual(self.client.post(self.url("rol_diseno", self.player.pk), {"activo": "on"}).status_code, 200)
        self.assertFalse(diseno_submarinos_autorizado(self.player))
        self.assertEqual(AuditoriaAdministracion.objects.count(), 26)
