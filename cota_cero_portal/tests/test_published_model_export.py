"""Private catalogue transport: published revisions only."""
import io
import json
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from cota_cero_portal.models import ModeloSubmarino, RevisionSubmarino
from cota_cero_portal.submarine_catalog import new_template_parameters


class PublishedModelExportTests(TestCase):
    def row(self, code, number, published, family="DE"):
        model, _ = ModeloSubmarino.objects.get_or_create(codigo=code, defaults={"familia":family})
        return RevisionSubmarino.objects.create(modelo=model, numero=number,
            nombre="Clase ficticia", parametros=new_template_parameters(family),
            publicada_en=timezone.now() if published else None)

    def test_latest_published_only(self):
        self.row("FIC-01",1,True)
        self.row("FIC-01",2,True)
        self.row("FIC-01",3,False)
        self.row("FIC-02",1,False)
        self.row("FIC-03",1,True,"NUC")
        self.row("S-90",999,True,"AIP")
        out=io.StringIO()
        call_command("cota_cero_catalogo_submarinos",stdout=out)
        payload=json.loads(out.getvalue())
        assert payload["schema_version"]==1
        assert [(r["model_id"],r["version"]) for r in payload["models"]]==[("FIC-01",2),("FIC-03",1)]

    def test_empty(self):
        out=io.StringIO()
        call_command("cota_cero_catalogo_submarinos",stdout=out)
        assert json.loads(out.getvalue())=={"schema_version":1,"models":[]}
