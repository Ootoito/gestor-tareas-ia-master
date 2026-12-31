import json
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse
from cota_cero_portal.models import (PlazaJugador, RolAlmirante, MisionMando,
    ComunicadoMando, DestinatarioComunicado, AceptacionMisionMando)
from cota_cero_portal.command_missions import inspect_file, assign, MAX_BYTES
from cota_cero_portal.mission_bridge import jobs, apply_result
from cota_cero_portal.command_bulletins import pending_batches
from cota_cero_portal.mission_decisions import apply_decisions, decision_jobs


def draft():
    return {"format": "COTA_CERO_MISSION_DRAFT", "version": 5,
        "title": "Observación", "briefing": "Ejercicio ficticio de comunicaciones.",
        "duration_seconds": 3600, "initial": {"model_id": "S-90",
        "latitude": 28.45, "longitude": -16.2, "heading_deg": 0, "speed_kn": 0,
        "depth_m": 0, "battery_percent": 100, "fuel_percent": 100, "aip_percent": 100},
        "zones": [], "objectives": [{"id": "O-01", "name": "Espera",
        "description": "Esperar un minuto", "required": True, "requires": None,
        "condition": {"kind": "ELAPSED", "seconds": 60}}], "triggers": []}


def file(doc=None):
    return SimpleUploadedFile("mission.json", json.dumps(doc or draft()).encode(), content_type="application/json")


class AssignmentsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.alm = User.objects.create_user(username="almirante")
        cls.a = User.objects.create_user(username="uno")
        cls.b = User.objects.create_user(username="dos")
        cls.outside = User.objects.create_user(username="fuera")
        RolAlmirante.objects.create(usuario=cls.alm)
        PlazaJugador.objects.filter(numero=1).update(usuario=cls.a)
        PlazaJugador.objects.filter(numero=2).update(usuario=cls.b)

    def setUp(self):
        self.client.force_login(self.alm)
        self.url = reverse("cota_cero_portal:misiones_mando")
        self.id = uuid4()

    def submit(self, **kw):
        data = {"identificador": self.id, "accion": "asignar", "confirmar": "on",
                "destinatarios": [self.a.pk], "archivo": file()}
        data.update(kw)
        return self.client.post(self.url, data)

    def route(self, name):
        return reverse("cota_cero_portal:" + name, args=[self.id])

    def test_preview_no_persistence(self):
        response = self.submit(accion="validar", destinatarios=[])
        self.assertContains(response, "Formato admitido")
        self.assertFalse(ComunicadoMando.objects.exists())
        self.assertFalse(MisionMando.objects.exists())

    def test_assignment_accept_download_isolated(self):
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(MisionMando.objects.count(), 1)
        self.assertEqual(DestinatarioComunicado.objects.count(), 1)
        self.assertIn(draft()['briefing'], ComunicadoMando.objects.get().texto)
        self.assertContains(self.client.get(self.route("mision_mando")), "Pendiente")
        self.assertEqual(pending_batches()[str(self.a.pk)], [])
        self.client.force_login(self.a)
        self.assertNotContains(self.client.get(reverse("cota_cero_portal:misiones_asignadas")), "Observación")
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code, 404)
        validation = jobs()[str(self.a.pk)][0]
        self.assertEqual(validation["operation"], "validate")
        self.assertEqual(jobs()[str(self.b.pk)], [])
        result = {k: validation[k] for k in ("id", "digest", "operation")}
        result.update(state="VALID",session_id=None)
        with self.assertRaises(ValueError):
            apply_result(self.b.pk,result)
        apply_result(self.a.pk,result)
        self.assertEqual(len(pending_batches()[str(self.a.pk)]),1)
        self.assertEqual(jobs()[str(self.a.pk)],[])
        self.client.force_login(self.b)
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code, 404)
        self.assertEqual(self.client.get(self.route("descargar_mision")).status_code, 404)
        self.client.force_login(self.a)
        self.assertContains(self.client.get(reverse("cota_cero_portal:misiones_asignadas")), "Observación")
        self.assertEqual(self.client.get(self.route("descargar_mision")).status_code, 404)
        self.assertEqual(self.client.get(self.route("aceptar_mision")).status_code, 405)
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code, 409)
        reply = {"id": str(self.id), "decision": "ACCEPT", "body": "Acepto", "request_id": str(uuid4())}
        apply_decisions(self.a.pk, [reply])
        apply_decisions(self.a.pk, [reply])
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code, 302)
        self.assertEqual(AceptacionMisionMando.objects.count(), 1)
        offer = jobs()[str(self.a.pk)][0]
        self.assertEqual(offer["operation"],"offer")
        start = {k: offer[k] for k in ("id", "digest", "operation")}
        start.update(state="STARTED",session_id="a"*32)
        with self.assertRaises(ValueError):
            apply_result(self.b.pk,start)
        apply_result(self.a.pk,start)
        first = AceptacionMisionMando.objects.get().iniciada_en
        apply_result(self.a.pk,start)
        self.assertEqual(AceptacionMisionMando.objects.get().iniciada_en,first)
        with self.assertRaises(ValueError):
            apply_result(self.a.pk,{**start,"session_id":"b"*32})
        self.assertFalse(jobs()[str(self.a.pk)])
        response = self.client.get(self.route("descargar_mision"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(json.loads(response.content), draft())
        PlazaJugador.objects.filter(numero=1).update(usuario=None)
        self.assertEqual(self.client.get(self.route("descargar_mision")).status_code, 403)
        self.client.force_login(self.alm)
        self.assertContains(self.client.get(self.route("mision_mando")), "Aceptada")

    def test_all_authorized_only(self):
        self.assertEqual(self.submit(todos="on", destinatarios=[]).status_code, 302)
        self.assertEqual(set(DestinatarioComunicado.objects.values_list("usuario_id", flat=True)),
                         {self.a.pk, self.b.pk})

    def test_invalid_confirmation_and_recipient(self):
        self.assertEqual(self.submit(confirmar="").status_code, 400)
        self.assertEqual(self.submit(destinatarios=[self.outside.pk]).status_code, 400)
        self.assertEqual(self.submit(todos="on").status_code, 400)
        self.assertFalse(ComunicadoMando.objects.exists())

    def test_idempotence_cannot_change_payload(self):
        self.assertEqual(self.submit().status_code, 302)
        doc = draft()
        doc["briefing"] = "Otro texto"
        self.assertEqual(self.submit(archivo=file(doc)).status_code, 400)
        self.assertEqual(MisionMando.objects.count(), 1)
        self.assertEqual(json.loads(MisionMando.objects.get().documento), draft())

    def test_reject_bad_json(self):
        for raw in (b'{"title":1,"title":2}', b"x"*(MAX_BYTES+1),
                    b"NaN", b"[]", b"\xff"):
            with self.subTest(raw=raw[:12]), self.assertRaises(ValueError):
                inspect_file(raw)
        doc = draft()
        doc["objectives"][0]["condition"] = {"kind": "EXEC"}
        with self.assertRaises(ValueError):
            inspect_file(json.dumps(doc).encode())

    def test_role_revocation_and_csrf(self):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.alm)
        self.assertEqual(strict.post(self.url).status_code, 403)
        RolAlmirante.objects.filter(usuario=self.alm).update(activo=False)
        self.assertEqual(self.submit().status_code, 403)
        self.client.force_login(self.a)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertFalse(MisionMando.objects.exists())

    def test_quota_rolls_back_bulletin(self):
        from unittest.mock import patch
        with patch("cota_cero_portal.command_missions.MAX_ASSIGNMENTS", 0):
            self.assertEqual(self.submit().status_code, 400)
        self.assertFalse(ComunicadoMando.objects.exists())
        self.assertFalse(DestinatarioComunicado.objects.exists())

    def test_invalid_is_never_delivered(self):
        self.assertEqual(self.submit().status_code,302)
        row=jobs()[str(self.a.pk)][0]
        receipt={k:row[k] for k in ("id","digest","operation")}
        receipt.update(state="INVALID",session_id=None)
        apply_result(self.a.pk,receipt)
        self.assertFalse(pending_batches()[str(self.a.pk)])
        self.assertFalse(jobs()[str(self.a.pk)])
        self.assertContains(self.client.get(self.route("mision_mando")), "Rechazada por el motor")
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code,404)

    def test_acceptance_never_leaks_to_other_recipient(self):
        self.assertEqual(self.submit(todos="on",destinatarios=[]).status_code,302)
        row=jobs()[str(self.a.pk)][0]
        receipt={k:row[k] for k in ("id","digest","operation")}
        receipt.update(state="VALID",session_id=None)
        apply_result(self.a.pk,receipt)
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code,409)
        reply = {"id": str(self.id), "decision": "ACCEPT", "body": "Acepto", "request_id": str(uuid4())}
        apply_decisions(self.a.pk,[reply])
        self.assertEqual(len(jobs()[str(self.a.pk)]),1)
        self.assertFalse(jobs()[str(self.b.pk)])
        self.assertFalse(AceptacionMisionMando.objects.get().iniciada_en)

    def test_rejection_and_isolation(self):
        self.assertEqual(self.submit().status_code,302)
        row=jobs()[str(self.a.pk)][0]
        apply_result(self.a.pk,{**{k:row[k] for k in ("id","digest","operation")},
                               "state":"VALID","session_id":None})
        reply={"id":str(self.id),"decision":"REJECT","body":"No disponible <test>","request_id":str(uuid4())}
        with self.assertRaises(ValueError):
            apply_decisions(self.b.pk,[reply])
        self.assertEqual(decision_jobs()[str(self.a.pk)][0]["state"],"PENDING")
        apply_decisions(self.a.pk,[reply])
        apply_decisions(self.a.pk,[reply])
        with self.assertRaises(ValueError):
            apply_decisions(self.a.pk,[{**reply,"decision":"ACCEPT"}])
        self.assertEqual(decision_jobs()[str(self.a.pk)][0]["state"],"REJECTED")
        self.assertFalse(jobs()[str(self.a.pk)])
        self.assertContains(self.client.get(self.route("mision_mando")), "Rechazada")
        self.assertContains(self.client.get(self.route("mision_mando")), "&lt;test&gt;")
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.route("aceptar_mision")).status_code,409)
        self.assertEqual(self.client.get(self.route("descargar_mision")).status_code,404)

    def test_decision_cli_and_legacy_acceptance(self):
        from io import StringIO
        from unittest.mock import patch
        from django.core.management import call_command
        self.assertEqual(self.submit(todos="on",destinatarios=[]).status_code,302)
        row=jobs()[str(self.a.pk)][0]
        apply_result(self.a.pk,{**{k:row[k] for k in ("id","digest","operation")},
                               "state":"VALID","session_id":None})
        target=DestinatarioComunicado.objects.get(usuario=self.b,comunicado_id=self.id)
        AceptacionMisionMando.objects.create(destino=target) # pre-0009 acceptance
        stdout=StringIO()
        call_command("cota_cero_misiones_mando","--decisiones",stdout=stdout)
        batch=json.loads(stdout.getvalue())
        self.assertEqual(batch[str(self.b.pk)],[{"id":str(self.id),"state":"ACCEPTED"}])
        self.assertEqual(batch[str(self.a.pk)],[{"id":str(self.id),"state":"PENDING"}])
        reply={"id":str(self.id),"decision":"ACCEPT","body":"Acepto","request_id":str(uuid4())}
        body=json.dumps({"user_id":self.a.pk,"decisions":[reply]})
        for _ in range(2):
            stdout=StringIO()
            with patch("sys.stdin",StringIO(body)):
                call_command("cota_cero_misiones_mando","--respuesta",stdout=stdout)
            self.assertEqual(json.loads(stdout.getvalue()),{"ack":[str(self.id)]})
        self.assertEqual(AceptacionMisionMando.objects.count(),2)
        self.assertEqual(decision_jobs()[str(self.a.pk)],[{"id":str(self.id),"state":"ACCEPTED"}])
