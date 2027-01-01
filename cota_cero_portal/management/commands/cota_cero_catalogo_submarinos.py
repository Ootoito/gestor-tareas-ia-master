"""Private read-only export of the latest published revision of each model."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import OuterRef, Subquery

from cota_cero_portal.models import RevisionSubmarino
from cota_cero_portal.submarine_catalog import export_document

MAX_MODELS = 128
MAX_BYTES = 2 * 1024 * 1024


class Command(BaseCommand):
    help = "Exporta únicamente la última revisión publicada por modelo (JSON)."

    def handle(self, *args, **options):
        published = RevisionSubmarino.objects.filter(publicada_en__isnull=False)
        latest = published.filter(modelo_id=OuterRef("modelo_id")).order_by("-numero")
        rows = list(published.filter(pk=Subquery(latest.values("pk")[:1]))
                    .exclude(modelo__codigo="S-90").select_related("modelo")
                    .order_by("modelo__codigo")[:MAX_MODELS + 1])
        if len(rows) > MAX_MODELS:
            raise CommandError("Catálogo demasiado grande.")
        try:
            models = [export_document(row) for row in rows]
            raw = json.dumps({"schema_version": 1, "models": models}, ensure_ascii=True,
                             allow_nan=False, separators=(",", ":"))
        except (ValueError, TypeError, KeyError) as exc:
            raise CommandError("Publicación incompatible.") from exc
        if len(raw.encode("ascii")) + 1 > MAX_BYTES:
            raise CommandError("Catálogo demasiado grande.")
        self.stdout.write(raw)
