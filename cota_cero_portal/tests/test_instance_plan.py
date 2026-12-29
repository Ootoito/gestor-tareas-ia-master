import io
import json

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from cota_cero_portal.instance_plan import (
    InstancePlanError, build_instance_plan, instance_spec,
)
from cota_cero_portal.models import PlazaJugador


class InstancePlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.a = User.objects.create_user(username="cc_plan_a")
        cls.b = User.objects.create_user(username="cc_plan_b")
        cls.inactive = User.objects.create_user(username="cc_plan_inactive", is_active=False)
        cls.admin = User.objects.create_superuser(username="cc_plan_admin")

    def assign(self, number, user):
        PlazaJugador.objects.filter(pk=number).update(usuario=user)

    def test_empty_registry(self):
        plan = build_instance_plan()
        self.assertEqual(plan["schema_version"], 1)
        self.assertEqual(plan["max_players"], 5)
        self.assertEqual([x["slot"] for x in plan["slots"]], [1, 2, 3, 4, 5])
        self.assertEqual(plan["summary"], {"authorized": 0, "inactive": 0, "free": 5})
        self.assertEqual(plan["instances"], [])

    def test_instance_names_use_pk_not_username(self):
        self.assign(3, self.a)
        plan = build_instance_plan()
        uid = str(self.a.pk)
        self.assertEqual(plan["instances"], [{
            "user_id": uid, "slot": 3,
            "service": f"cota-cero@{uid}.service",
            "os_user": f"ccu{uid}",
            "save_dir": f"/var/lib/cota_cero/users/{uid}/saves",
            "socket": f"/run/cota-cero-{uid}/uvicorn.sock",
        }])

    def test_rename_keeps_instance(self):
        self.assign(1, self.a)
        before = build_instance_plan()
        get_user_model().objects.filter(pk=self.a.pk).update(username="renamed_cc")
        self.assertEqual(build_instance_plan(), before)

    def test_change_slot_keeps_storage_and_service(self):
        self.assign(1, self.a)
        before = build_instance_plan()["instances"][0]
        self.assign(1, None)
        self.assign(4, self.a)
        after = build_instance_plan()["instances"][0]
        self.assertEqual(after, {**before, "slot": 4})

    def test_reassign_slot_no_inherited_instance(self):
        self.assign(1, self.a)
        before = build_instance_plan()["instances"][0]
        self.assign(1, self.b)
        after = build_instance_plan()["instances"][0]
        self.assertNotEqual(before["save_dir"], after["save_dir"])
        self.assertNotEqual(before["socket"], after["socket"])
        self.assertNotEqual(before["service"], after["service"])
        self.assertEqual(after["slot"], 1)

    def test_revocation_removes_desired_instance(self):
        self.assign(1, self.a)
        self.assertEqual(len(build_instance_plan()["instances"]), 1)
        self.assign(1, None)
        self.assertEqual(build_instance_plan()["instances"], [])

    def test_inactive_accounts_do_not_require_instance(self):
        self.assign(1, self.inactive)
        plan = build_instance_plan()
        self.assertEqual(plan["slots"][0]["status"], "inactive")
        self.assertEqual(plan["summary"], {"authorized": 0, "inactive": 1, "free": 4})
        self.assertEqual(plan["instances"], [])

    def test_activation_changes_desired_inventory(self):
        self.assign(1, self.inactive)
        get_user_model().objects.filter(pk=self.inactive.pk).update(is_active=True)
        self.assertEqual(len(build_instance_plan()["instances"]), 1)

    def test_admin_requires_slot_like_other_users(self):
        self.assertEqual(build_instance_plan()["instances"], [])
        self.assign(5, self.admin)
        self.assertEqual(build_instance_plan()["instances"][0]["user_id"], str(self.admin.pk))

    def test_all_five_slots(self):
        User = get_user_model()
        for number in range(1, 6):
            self.assign(number, User.objects.create_user(username=f"cc_extra_{number}"))
        plan = build_instance_plan()
        self.assertEqual(plan["summary"]["authorized"], 5)
        self.assertEqual(len({x["service"] for x in plan["instances"]}), 5)
        self.assertEqual(len({x["save_dir"] for x in plan["instances"]}), 5)

    def test_invalid_extra_slot_fails_closed(self):
        PlazaJugador.objects.create(numero=6)
        with self.assertRaises(InstancePlanError):
            build_instance_plan()

    def test_missing_slot_fails_closed(self):
        PlazaJugador.objects.filter(pk=5).delete()
        with self.assertRaises(InstancePlanError):
            build_instance_plan()

    def test_instance_spec_rejects_malformed_pk_and_slot(self):
        for value in (None, True, 0, -1, 2**63, "../1", "1", 1.5):
            with self.subTest(value=value), self.assertRaises(InstancePlanError):
                instance_spec(value, 1)
        for value in (0, 6, True, "1"):
            with self.subTest(slot=value), self.assertRaises(InstancePlanError):
                instance_spec(1, value)

    def test_command_json_matches_plan(self):
        self.assign(2, self.a)
        output = io.StringIO()
        call_command("cota_cero_instancias", "--json", stdout=output)
        self.assertEqual(json.loads(output.getvalue()), build_instance_plan())
        self.assertNotIn(self.a.username, output.getvalue())

    def test_command_text_read_only_and_desired_not_running(self):
        self.assign(1, self.a)
        self.assign(2, self.inactive)
        before = list(PlazaJugador.objects.values_list("numero", "usuario_id", "actualizada_en"))
        output = io.StringIO()
        call_command("cota_cero_instancias", stdout=output)
        text = output.getvalue()
        self.assertIn("Solo lectura", text)
        self.assertIn(f"cota-cero@{self.a.pk}.service", text)
        self.assertIn("Autorizadas: 1/5 | Libres: 3 | Inactivas: 1", text)
        self.assertNotIn(f"cota-cero@{self.inactive.pk}.service", text)
        self.assertEqual(before, list(PlazaJugador.objects.values_list("numero", "usuario_id", "actualizada_en")))

    def test_command_corrupt_inventory_returns_error_without_plan(self):
        PlazaJugador.objects.create(numero=6)
        output = io.StringIO()
        with self.assertRaises(CommandError):
            call_command("cota_cero_instancias", "--json", stdout=output)
        self.assertEqual(output.getvalue(), "")
