import json
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from cota_cero_portal.command_bulletins import pending_batches, apply_receipts
from cota_cero_portal.correspondence import receive_messages, reply
from cota_cero_portal.models import MensajeComandante, PlazaJugador, RolAlmirante


class CorrespondenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.alm = User.objects.create_user(username="almirante")
        cls.a = User.objects.create_user(username="uno")
        cls.b = User.objects.create_user(username="dos")
        cls.outside = User.objects.create_user(username="externo")
        RolAlmirante.objects.create(usuario=cls.alm)
        PlazaJugador.objects.filter(numero=1).update(usuario=cls.a)
        PlazaJugador.objects.filter(numero=2).update(usuario=cls.b)

    def sample(self):
        return {"id":str(uuid4()),"kind":"REPORT","subject":"Parte ficticio",
                "body":"Texto <script>prueba</script>","sent_at":"2026-12-31T12:00:00+00:00"}

    def test_ingest_idempotent_scoped_and_cli(self):
        row = self.sample()
        with self.assertRaises(ValueError):
            receive_messages(self.outside.pk,[row])
        for _ in range(2):
            out = StringIO()
            data = json.dumps({"user_id":self.a.pk,"messages":[row]})
            with patch("sys.stdin",StringIO(data)):
                call_command("cota_cero_correspondencia",stdout=out)
            self.assertEqual(json.loads(out.getvalue()),{"ack":[row["id"]]})
        self.assertEqual(MensajeComandante.objects.count(),1)
        with self.assertRaises(ValueError):
            receive_messages(self.a.pk,[{**row,"body":"otro"}])
        receive_messages(self.b.pk,[row])
        self.assertEqual(MensajeComandante.objects.count(),2)

    def test_invalid_batch_rolls_back(self):
        row = self.sample()
        with self.assertRaises(ValueError):
            receive_messages(self.a.pk,[row,{**self.sample(),"sent_at":"2026-12-31T12:00:00"}])
        self.assertFalse(MensajeComandante.objects.exists())

    def test_mando_access_read_reply_and_delivery(self):
        row = self.sample()
        receive_messages(self.a.pk,[row])
        msg = MensajeComandante.objects.get()
        inbox = reverse("cota_cero_portal:correspondencia_mando")
        detail = reverse("cota_cero_portal:mensaje_comandante",args=[msg.pk])
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(inbox).status_code,403)
        self.assertEqual(self.client.get(detail).status_code,403)
        self.assertEqual(self.client.post(detail,{"accion":"responder","prioridad":"NORMAL","texto":"No autorizado"}).status_code,403)
        self.client.force_login(self.alm)
        self.assertContains(self.client.get(inbox),"Parte ficticio")
        self.assertContains(self.client.get(detail),"&lt;script&gt;")
        msg.refresh_from_db()
        self.assertIsNone(msg.leido_en)
        self.assertEqual(self.client.post(detail,{"accion":"leer"}).status_code,302)
        data = {"accion":"responder","prioridad":"NORMAL","texto":"Recibido, comandante."}
        self.assertEqual(self.client.post(detail,data).status_code,302)
        self.assertEqual(self.client.post(detail,data).status_code,302)
        msg.refresh_from_db()
        self.assertIsNotNone(msg.leido_en)
        self.assertEqual(msg.respuesta.destinatarios.count(),1)
        self.assertEqual(msg.respuesta.destinatarios.first().usuario_id,self.a.pk)
        self.assertFalse(pending_batches()[str(self.b.pk)])
        batch = pending_batches()[str(self.a.pk)]
        self.assertEqual(len(batch),1)
        apply_receipts(self.a.pk,[{"id":batch[0]["id"],"state":"READ"}])
        self.assertFalse(pending_batches()[str(self.a.pk)])
        self.assertEqual(self.client.post(detail,{**data,"texto":"otra"}).status_code,400)

    def test_revoked_player_cannot_receive_reply(self):
        receive_messages(self.a.pk,[self.sample()])
        msg = MensajeComandante.objects.get()
        PlazaJugador.objects.filter(usuario=self.a).update(usuario=None)
        with self.assertRaises(ValueError):
            reply(actor=self.alm,message_id=msg.pk,priority="NORMAL",body="Respuesta")
