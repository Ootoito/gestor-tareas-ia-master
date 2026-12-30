from uuid import uuid4
from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse

from cota_cero_portal.models import PlazaJugador, RolAlmirante, ComunicadoMando, DestinatarioComunicado
from cota_cero_portal.command_bulletins import pending_batches, apply_receipts


class BulletinTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.one = U.objects.create_user(username="comandante_uno")
        cls.two = U.objects.create_user(username="comandante_dos")
        cls.other = U.objects.create_user(username="sin_plaza")
        cls.admiral = U.objects.create_user(username="almirante")
        RolAlmirante.objects.create(usuario=cls.admiral)
        PlazaJugador.objects.filter(pk=1).update(usuario=cls.one)
        PlazaJugador.objects.filter(pk=2).update(usuario=cls.two)

    def setUp(self):
        self.url = reverse("cota_cero_portal:comunicados_mando")

    def payload(self, **kw):
        return {"identificador": str(uuid4()), "prioridad": "NORMAL",
                "asunto": "Boletín de juego", "texto": "Prueba ficticia",
                "destinatarios": [self.one.pk], **kw}

    def send(self, **kw):
        self.client.force_login(self.admiral)
        data = self.payload(**kw)
        result = self.client.post(self.url, data)
        self.assertEqual(result.status_code, 302, result.content[:1000])
        return ComunicadoMando.objects.get(pk=data["identificador"])

    def test_selective_and_receipts(self):
        msg = self.send()
        self.assertEqual(len(pending_batches()[str(self.one.pk)]), 1)
        self.assertEqual(pending_batches()[str(self.two.pk)], [])
        row = {"id": str(msg.pk), "state": "READ"}
        with self.assertRaises(ValueError):
            apply_receipts(self.two.pk, [row])
        apply_receipts(self.one.pk, [{"id": str(msg.pk), "state": "PENDING"}])
        dest = msg.destinatarios.get()
        self.assertEqual(dest.estado, "Pendiente")
        apply_receipts(self.one.pk, [{"id": str(msg.pk), "state": "RECEIVED"}])
        dest.refresh_from_db()
        self.assertEqual(dest.estado, "Recibido")
        received = dest.recibido_en
        apply_receipts(self.one.pk, [row])
        apply_receipts(self.one.pk, [{"id": str(msg.pk), "state": "PENDING"}])
        dest.refresh_from_db()
        self.assertEqual(dest.estado, "Leído")
        self.assertEqual(dest.recibido_en, received)
        self.assertEqual(pending_batches()[str(self.one.pk)], [])

    def test_all_current_and_idempotent(self):
        self.client.force_login(self.admiral)
        data = self.payload(todos="on", destinatarios=[])
        for _ in range(2):
            self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(ComunicadoMando.objects.count(), 1)
        self.assertEqual(DestinatarioComunicado.objects.count(), 2)
        data["texto"] = "Diferente"
        self.assertEqual(self.client.post(self.url, data).status_code, 400)
        self.assertEqual(ComunicadoMando.objects.count(), 1)

    def test_revocation_and_slot_replacement(self):
        msg = self.send()
        PlazaJugador.objects.filter(pk=1).update(usuario=self.other)
        self.assertNotIn(str(self.one.pk), pending_batches())
        self.assertEqual(pending_batches()[str(self.other.pk)], [])
        with self.assertRaises(ValueError):
            apply_receipts(self.one.pk, [{"id": str(msg.pk), "state": "READ"}])
        RolAlmirante.objects.filter(usuario=self.admiral).update(activo=False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_permission_and_csrf(self):
        self.client.force_login(self.one)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 403)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.admiral)
        self.assertEqual(secure.post(self.url, self.payload()).status_code, 403)
        self.assertFalse(ComunicadoMando.objects.exists())

    def test_invalid_selection_and_text(self):
        self.client.force_login(self.admiral)
        for changes in ({"destinatarios": [self.other.pk]}, {"destinatarios": []},
                        {"todos": "on"}, {"texto": "\x00"}, {"prioridad": "bogus"}):
            self.assertEqual(self.client.post(self.url, self.payload(**changes)).status_code, 400)
        self.assertFalse(ComunicadoMando.objects.exists())

    def test_history_and_priority(self):
        msg = self.send(asunto="<script>alert(1)</script>")
        urgent = self.send(prioridad="URGENT")
        self.assertEqual(pending_batches()[str(self.one.pk)][0]["id"], str(urgent.pk))
        url = reverse("cota_cero_portal:comunicado_mando", args=[msg.pk])
        r = self.client.get(url)
        self.assertContains(r, "&lt;script&gt;")
        self.assertNotContains(r, "<script>alert(1)</script>")
        self.assertIn("no-store", r["Cache-Control"])
        self.client.force_login(self.one)
        self.assertEqual(self.client.get(url).status_code, 403)
