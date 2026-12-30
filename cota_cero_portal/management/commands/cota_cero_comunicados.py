"""Bounded command-line protocol for the trusted server manager."""
import json
import sys
from django.core.management.base import BaseCommand, CommandError
from cota_cero_portal.command_bulletins import pending_batches, apply_receipts


class Command(BaseCommand):
    help = "Cola y acuses de comunicados ficticios, solo para el gestor del servidor."

    def add_arguments(self, parser):
        parser.add_argument("--acuse", action="store_true")

    def handle(self, *args, **options):
        if not options["acuse"]:
            self.stdout.write(json.dumps(pending_batches(), ensure_ascii=True))
            return
        try:
            raw = sys.stdin.read(100_001)
            if len(raw) > 100_000:
                raise ValueError("Lote demasiado grande")
            data = json.loads(raw)
            if type(data) is not dict or set(data) != {"user_id", "receipts"}:
                raise ValueError("Acuse inválido")
            apply_receipts(data["user_id"], data["receipts"])
        except (ValueError, TypeError, RecursionError, KeyError) as exc:
            raise CommandError("Acuse rechazado.") from exc
        self.stdout.write("OK")
