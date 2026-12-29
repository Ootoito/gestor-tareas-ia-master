import io
import json
import os
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, SimpleTestCase
from django.urls import reverse

from cota_cero_portal.models import ControlMotor, PlazaJugador
from cota_cero_portal.motor_control import build_control_plan
from cota_cero_portal.motor_status import parse_status


class MotorControlTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser(username="admin_motor", password="test-pass")
        cls.staff = User.objects.create_user(username="staff_motor", is_staff=True)
        cls.a = User.objects.create_user(username="player_a")
        cls.b = User.objects.create_user(username="player_b")
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.a)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.b)

    def setUp(self):
        self.url = reverse("admin:cota_cero_portal_panel_instancias")

    def action(self, action, slot=1, uid=None):
        return self.client.post(self.url, {"slot":slot, "user_id":uid or self.a.pk, "action":action})

    def test_existing_players_default_running(self):
        self.assertEqual([x["desired_running"] for x in build_control_plan()["instances"]], [True, True])
        self.assertFalse(ControlMotor.objects.exists())

    def test_superuser_panel_link_and_unknown_status(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("admin:cota_cero_portal_plazajugador_changelist")),
                            "Gestionar instancias")
        with patch("cota_cero_portal.admin.read_status", return_value={}):
            response = self.client.get(self.url)
        self.assertContains(response, "Sin datos recientes")
        self.assertContains(response, "player_a")
        self.assertContains(response, "2 de 5 plazas")
        self.assertFalse(ControlMotor.objects.exists())

    def test_observed_restart_matches_current_token(self):
        self.client.force_login(self.admin)
        self.action("restart")
        token=str(ControlMotor.objects.get(usuario=self.a).reinicio_token)
        data={str(self.a.pk):{"state":"running","memory_bytes":47185920,"cpu_ns":2000000000,
                             "restarts":0,"restart_token":token,"restart_result":"indeterminate"}}
        with patch("cota_cero_portal.admin.read_status",return_value=data):
            self.assertContains(self.client.get(self.url),"Reinicio no confirmado")
        data[str(self.a.pk)]["restart_token"]="00000000-0000-0000-0000-000000000001"
        with patch("cota_cero_portal.admin.read_status",return_value=data):
            self.assertNotContains(self.client.get(self.url),"Reinicio no confirmado")

    def test_non_superuser_cannot_access_or_post(self):
        for user, code in ((self.a,302), (self.staff,403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, code)
            self.assertEqual(self.action("stop").status_code, code)
        self.assertFalse(ControlMotor.objects.exists())

    def test_csrf_required(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.admin)
        self.assertEqual(c.post(self.url, {"slot":1,"user_id":self.a.pk,"action":"stop"}).status_code, 403)
        self.assertFalse(ControlMotor.objects.exists())

    def test_stop_and_start(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.action("stop").status_code, 302)
        control = ControlMotor.objects.get(usuario=self.a)
        self.assertFalse(control.ejecutar)
        self.assertEqual(control.solicitado_por, self.admin)
        self.assertFalse(build_control_plan()["instances"][0]["desired_running"])
        self.assertTrue(build_control_plan()["instances"][1]["desired_running"])
        self.assertEqual(self.action("start").status_code, 302)
        control.refresh_from_db()
        self.assertTrue(control.ejecutar)

    def test_restart_generates_unique_request(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.action("restart").status_code, 302)
        first = ControlMotor.objects.get(usuario=self.a).reinicio_token
        self.assertIsNotNone(first)
        self.assertEqual(self.action("restart").status_code, 302)
        second = ControlMotor.objects.get(usuario=self.a).reinicio_token
        self.assertNotEqual(first, second)
        self.assertEqual(build_control_plan()["instances"][0]["restart_token"], str(second))
        self.action("stop")
        self.assertIsNone(ControlMotor.objects.get(usuario=self.a).reinicio_token)
        self.assertEqual(self.action("restart").status_code, 409)

    def test_stale_form_and_invalid_action(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.action("stop", slot=2).status_code, 409)
        self.assertEqual(self.action("shell").status_code, 400)
        self.assertFalse(ControlMotor.objects.exists())

    def test_revocation_removes_desired_instance_and_does_not_inherit(self):
        self.client.force_login(self.admin)
        self.action("stop")
        PlazaJugador.objects.filter(pk=1).update(usuario=None)
        self.assertEqual(len(build_control_plan()["instances"]),1)
        self.assertEqual(self.action("start").status_code,409)
        PlazaJugador.objects.filter(pk=2).update(usuario=None)
        PlazaJugador.objects.filter(pk=1).update(usuario=self.b)
        self.assertTrue(build_control_plan()["instances"][0]["desired_running"])
        self.assertTrue(ControlMotor.objects.filter(usuario=self.a).exists())

    def test_inactive_not_controllable(self):
        self.client.force_login(self.admin)
        get_user_model().objects.filter(pk=self.a.pk).update(is_active=False)
        self.assertEqual(self.action("start").status_code, 409)
        self.assertEqual(len(build_control_plan()["instances"]), 1)

    def test_stop_gateway_denies_but_portal_remains_authorized(self):
        ControlMotor.objects.create(usuario=self.a, ejecutar=False)
        self.client.force_login(self.a)
        with patch.dict(os.environ, {"COTA_CERO_GATEWAY_SECRET":"a"*64,"COTA_CERO_ONLINE_ENABLED":"1"}):
            self.assertEqual(self.client.get(reverse("cota_cero_portal:gateway_verificar"),
                HTTP_X_COTA_GATEWAY_SECRET="a"*64, HTTP_X_COTA_ORIGINAL_METHOD="GET").status_code,403)
            self.assertEqual(self.client.get(reverse("cota_cero_portal:csrf_jugador")).status_code,403)
            response=self.client.get(reverse("cota_cero_portal:home"))
            self.assertContains(response,"Acceso autorizado")
            self.assertNotContains(response,"/cota-cero/juego/")

    def test_game_link_opt_in(self):
        self.client.force_login(self.a)
        with patch.dict(os.environ, {"COTA_CERO_ONLINE_ENABLED":"1"}):
            self.assertContains(self.client.get(reverse("cota_cero_portal:home")), 'href="/cota-cero/juego/"')
        with patch.dict(os.environ, {"COTA_CERO_ONLINE_ENABLED":"0"}):
            self.assertNotContains(self.client.get(reverse("cota_cero_portal:home")), 'href="/cota-cero/juego/"')

    def test_command_read_only(self):
        output=io.StringIO()
        call_command("cota_cero_estado_deseado",stdout=output)
        self.assertEqual(json.loads(output.getvalue()),build_control_plan())
        self.assertFalse(ControlMotor.objects.exists())


class StatusTests(SimpleTestCase):
    def test_valid_status_and_metrics(self):
        now=datetime.now(timezone.utc)
        data={"schema_version":1,"generated_at":now.isoformat(),
              "instances":{"4":{"state":"running","memory_bytes":100,"cpu_ns":20,"restarts":0}}}
        self.assertEqual(parse_status(json.dumps(data),now)["4"]["memory_bytes"],100)
        data["instances"]["4"]["memory_bytes"]=True
        self.assertIsNone(parse_status(json.dumps(data),now)["4"]["memory_bytes"])

    def test_stale_and_invalid_status_fail_closed(self):
        now=datetime.now(timezone.utc)
        data={"schema_version":1,"generated_at":(now-timedelta(seconds=181)).isoformat(),
              "instances":{"4":{"state":"running"}}}
        self.assertEqual(parse_status(json.dumps(data),now),{})
        data["generated_at"]=now.isoformat()
        data["instances"]={"../../4":{"state":"running"}}
        self.assertEqual(parse_status(json.dumps(data),now),{})
        self.assertEqual(parse_status("bad",now),{})
