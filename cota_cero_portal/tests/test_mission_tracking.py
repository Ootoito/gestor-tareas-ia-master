from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from uuid import uuid4
import json
from .test_command_missions import draft
from cota_cero_portal.command_missions import assign
from cota_cero_portal.mission_decisions import apply_decisions
from cota_cero_portal.models import PlazaJugador, RolAlmirante, SeguimientoMisionMando
from cota_cero_portal.mission_tracking import apply_tracking


class TrackingTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.alm = User.objects.create_user(username="mando")
        self.a = User.objects.create_user(username="uno")
        self.b = User.objects.create_user(username="dos")
        RolAlmirante.objects.create(usuario=self.alm)
        PlazaJugador.objects.filter(numero=1).update(usuario=self.a)
        PlazaJugador.objects.filter(numero=2).update(usuario=self.b)
        self.m = assign(actor=self.alm, identifier=uuid4(), raw=json.dumps(draft()).encode(),
                        recipients=[self.a.pk], all_players=False)
        self.m.validacion = "VALID"
        self.m.save()
        apply_decisions(self.a.pk, [{"id":str(self.m.pk),"decision":"ACCEPT","body":"Acepto","request_id":str(uuid4())}])
        self.row = dict(id=str(self.m.pk), digest=self.m.huella, session_id="a"*32,
            start_session_id="a"*32, paused=False, state="ACTIVE", elapsed_seconds=2,
            time_limit_seconds=3600, remaining_seconds=3598, required_total=1,
            required_completed=0, optional_total=0, optional_completed=0,
            end_reason=None, assessment=None, objectives=[dict(objective_id="O-01",
            title="Espera", required=True, state="ACTIVE", activated_at_seconds=0,
            finished_at_seconds=None)])

    def send(self, current=None, terminal=None, uid=None):
        return apply_tracking(uid or self.a.pk, dict(current=current, terminal=terminal or []))

    def test_history_retry_and_restoration(self):
        self.send(self.row)
        self.assertTrue(SeguimientoMisionMando.objects.get().actual)
        final = {**self.row, "state": "ABORTED", "assessment": "ABORTED",
                 "end_reason": "ABORTED_BY_PLAYER"}
        self.assertEqual(self.send(final, [final]), ["a"*32])
        first = SeguimientoMisionMando.objects.get().observada_en
        self.send(None, [final])
        self.assertEqual(SeguimientoMisionMando.objects.get().observada_en, first)
        other = {**self.row, "session_id": "b"*32}
        self.send(other)
        self.assertEqual(SeguimientoMisionMando.objects.count(), 2)
        self.assertEqual(SeguimientoMisionMando.objects.get(actual=True).sesion, "b"*32)
        self.send()
        self.assertFalse(SeguimientoMisionMando.objects.filter(actual=True).exists())
        self.client.force_login(self.alm)
        url = reverse("cota_cero_portal:mision_mando", args=[self.m.pk])
        self.assertContains(self.client.get(url), "Cancelada")
        self.assertContains(self.client.get(url), "Ya no es la partida observada")
        report_url = reverse("cota_cero_portal:informe_mando", args=[
            SeguimientoMisionMando.objects.get(estado="ABORTED").pk])
        self.assertContains(self.client.get(report_url), "Cancelada")
        self.client.force_login(self.a)
        self.assertContains(self.client.get(report_url), "Cancelada")
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(report_url).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_freshness_and_reject_wrong_identity(self):
        self.send(self.row)
        with self.assertRaises(ValueError):
            self.send(self.row, uid=self.b.pk)
        with self.assertRaises(ValueError):
            self.send({**self.row, "latitude": 1})
        with self.assertRaises(ValueError):
            self.send({**self.row, "required_completed": 1})
        self.assertTrue(SeguimientoMisionMando.objects.get().actual)
        self.client.force_login(self.alm)
        url = reverse("cota_cero_portal:mision_mando", args=[self.m.pk])
        self.assertContains(self.client.get(url), "En curso")
        SeguimientoMisionMando.objects.update(observada_en=timezone.now()-timedelta(minutes=3))
        self.assertContains(self.client.get(url), "Sin datos recientes")
