"""F01.33.02: explicit draft editing and immutable publication."""
from copy import deepcopy
from io import StringIO
import json

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.http import QueryDict
from django.test import TestCase
from django.urls import reverse

from cota_cero_portal.models import AuditoriaAdministracion, CuentaCotaCero, RevisionSubmarino
from cota_cero_portal.optional_systems import SYSTEM_KEYS
from cota_cero_portal.submarine_catalog import default_equipment, parameter_schema


class OptionalSystemsEditorTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.designer = User.objects.create_user(username="systems-designer", password="test")
        CuentaCotaCero.objects.create(usuario=self.designer, diseno_submarinos=True)
        self.player = User.objects.create_user(username="systems-player", password="test")
        self.client.force_login(self.designer)

    def route(self, name, *args):
        return reverse("cota_cero_portal:catalogo_" + name, args=args)

    def make(self, family, code):
        self.assertEqual(self.client.post(self.route("nuevo"), {
            "codigo": code, "familia": family, "nombre": "Clase ficticia"}).status_code, 302)
        return RevisionSubmarino.objects.get(modelo__codigo=code, numero=1)

    def data(self, rev, mode=None, values=None, **changes):
        p = rev.parametros
        data = {**p, **default_equipment(rev.modelo.familia, p)}
        data.update({k:v for k,v in p.items() if k != "installed_systems"})
        data.pop("installed_systems", None)
        data.update(nombre=rev.nombre, descripcion=rev.descripcion, edicion=rev.edicion)
        if mode is not None:
            data["system_mode"] = mode
        if values is not None:
            data.update({"system_" + key: "YES" if value else "NO" for key,value in values.items()})
        data.update(changes)
        return {k:"" if v is None else v for k,v in data.items()}

    def revision(self, rev):
        return self.route("revision", rev.modelo.codigo, rev.numero)

    def test_create_and_preview_all_families_then_save(self):
        for family in ("DE", "AIP", "NUC"):
            with self.subTest(family=family):
                rev = self.make(family, "SIST-" + family)
                url = self.revision(rev)
                original = deepcopy(rev.parametros)
                self.assertEqual(parameter_schema(original), 2)
                page = self.client.get(url)
                self.assertContains(page, "Sistemas y equipamiento instalado")
                self.assertEqual(page.context["form"]["system_mode"].value(), "LEGACY")
                self.assertFalse(page.context["systems_declared"])
                self.assertContains(page, "sin declaración explícita")
                self.assertEqual(len(page.context["form"].system_fields), 10)
                flags = {key: (family == "AIP" or (family == "DE" and key == "periscope_optical"))
                         for key in SYSTEM_KEYS}
                before_audit = AuditoriaAdministracion.objects.count()
                data = self.data(rev, "DECLARED", flags, intent="preview")
                result = self.client.post(url, data)
                self.assertEqual(result.status_code, 200)
                self.assertTrue(result.context["preview"], result.context["form"].errors)
                self.assertTrue(result.context["systems_declared"])
                self.assertEqual(result.context["systems_source"], "Borrador sin guardar")
                self.assertEqual(result.context["form"].cleaned_data["parameters"]["installed_systems"], flags)
                rev.refresh_from_db()
                self.assertEqual(rev.parametros, original)
                self.assertEqual(rev.edicion, 1)
                self.assertEqual(AuditoriaAdministracion.objects.count(), before_audit)
                result = self.client.post(url, {**data, "intent":"save"})
                self.assertEqual(result.status_code, 302)
                rev.refresh_from_db()
                self.assertEqual(parameter_schema(rev.parametros), 4)
                self.assertEqual(rev.parametros["installed_systems"], flags)
                self.assertEqual(rev.edicion, 2)
                self.assertEqual(AuditoriaAdministracion.objects.count(), before_audit + 1)
                after = self.client.get(url)
                self.assertContains(after, "Publicar versión guardada")
                for key in flags:
                    self.assertEqual(after.context["form"]["system_"+key].value(), "YES" if flags[key] else "NO")

    def test_explicit_missing_invalid_and_duplicate_fields_never_save(self):
        rev = self.make("DE", "SIST-INVALID")
        original = deepcopy(rev.parametros)
        url = self.revision(rev)
        flags = {key: False for key in SYSTEM_KEYS}
        base = self.data(rev, "DECLARED", flags)
        missing = dict(base); del missing["system_radar"]
        ambiguous = QueryDict(mutable=True)
        for key,value in base.items():
            ambiguous[key] = str(value)
        ambiguous.appendlist("system_radar", "YES")
        for data in (missing, {**base,"system_radar":"true"},
                     {**base,"system_mode":"LEGACY"}, {**base,"system_mode":"OTHER"},
                     {**base,"reactor_count":""}):
            with self.subTest(data_type=type(data).__name__):
                result = self.client.post(url, data)
                self.assertEqual(result.status_code, 200)
                self.assertTrue(result.context["form"].errors)
        reply = self.client.post(url, ambiguous.urlencode(), content_type="application/x-www-form-urlencoded")
        self.assertTrue(reply.context["form"].errors)
        rev.refresh_from_db()
        self.assertEqual(rev.edicion,1)
        self.assertEqual(rev.parametros, original)

    def test_edit_declared_without_downgrade_and_stale_conflict(self):
        rev = self.make("NUC","SIST-EDIT")
        flags = {key: False for key in SYSTEM_KEYS}
        url = self.revision(rev)
        self.client.post(url,self.data(rev,"DECLARED",flags))
        rev.refresh_from_db()
        edit = self.data(rev, "DECLARED", {**flags,"radio_buoy":True})
        self.assertEqual(self.client.post(url,edit).status_code,302)
        rev.refresh_from_db()
        self.assertTrue(rev.parametros["installed_systems"]["radio_buoy"])
        self.assertEqual(rev.edicion,3)
        self.assertEqual(self.client.post(url,edit).status_code,409)
        self.assertTrue(self.client.post(url,self.data(rev,"LEGACY")).context["form"].errors)
        self.assertEqual(self.client.post(url,self.data(rev,nombre="Cambio de nombre")).status_code,302)
        rev.refresh_from_db()
        self.assertEqual(parameter_schema(rev.parametros),4)
        self.assertTrue(rev.parametros["installed_systems"]["radio_buoy"])
        self.assertEqual(rev.edicion,4)

    def test_new_revision_preserves_last_playable_version_and_authorization(self):
        rev = self.make("AIP", "SIST-OLD")
        url = self.revision(rev)
        self.assertEqual(self.client.post(url,self.data(rev,"LEGACY")).status_code,302)
        rev.refresh_from_db()
        self.assertEqual(parameter_schema(rev.parametros),3)
        self.assertEqual(self.client.post(self.route("publicar","SIST-OLD",1),
            {"edicion":rev.edicion,"confirmar":"on"}).status_code,302)
        download = self.route("descargar","SIST-OLD",1)
        old_doc = self.client.get(download).json()
        old_page = self.client.get(url)
        self.assertContains(old_page,"Función existente (inferida)")
        self.assertContains(old_page,"Sin especificar")
        self.assertNotContains(old_page,'name="system_mode"')
        self.assertEqual(self.client.post(self.route("borrador","SIST-OLD"),{"confirmar":"on"}).status_code,302)
        draft = RevisionSubmarino.objects.get(modelo__codigo="SIST-OLD", numero=2)
        flags = {key: True for key in SYSTEM_KEYS}
        data = self.data(draft,"DECLARED",flags)
        self.client.force_login(self.player)
        self.assertEqual(self.client.get(self.revision(draft)).status_code,403)
        self.assertEqual(self.client.post(self.revision(draft),data).status_code,403)
        self.client.force_login(self.designer)
        self.assertEqual(self.client.post(self.revision(draft),data).status_code,302)
        draft.refresh_from_db()
        out = StringIO()
        call_command("cota_cero_catalogo_submarinos", stdout=out)
        self.assertEqual(json.loads(out.getvalue())["models"], [old_doc])
        self.client.force_login(self.player)
        self.assertEqual(self.client.post(self.route("publicar","SIST-OLD",2),
            {"edicion":draft.edicion,"confirmar":"on"}).status_code,403)
        self.client.force_login(self.designer)
        self.assertEqual(self.client.post(self.route("publicar","SIST-OLD",2),
            {"edicion":draft.edicion-1,"confirmar":"on"}).status_code,409)
        self.assertEqual(self.client.post(self.route("publicar","SIST-OLD",2),
            {"edicion":draft.edicion,"confirmar":"on"}).status_code,302)
        self.assertEqual(self.client.post(url,data).status_code,409)
        self.assertEqual(self.client.get(download).json(), old_doc)
        out = StringIO()
        call_command("cota_cero_catalogo_submarinos", stdout=out)
        new_doc = self.client.get(self.route("descargar","SIST-OLD",2)).json()
        self.assertEqual(json.loads(out.getvalue())["models"], [new_doc])
        self.assertEqual(new_doc["parameters"]["installed_systems"],flags)

    def test_legacy_and_invalid_stored_declaration_are_readable(self):
        rev = self.make("DE","SIST-CORRUPT")
        p = rev.parametros
        p.update(default_equipment("DE",p))
        p["installed_systems"] = []
        rev.save(update_fields=["parametros"])
        page = self.client.get(self.revision(rev))
        self.assertEqual(page.status_code,200)
        self.assertTrue(page.context["systems_error"])
        self.assertContains(page,"No se puede interpretar la declaración guardada.")
