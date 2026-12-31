"""CLI only; never exposed as a web view."""
import json
import sys
from django.core.management.base import BaseCommand, CommandError
from cota_cero_portal.mission_bridge import jobs, apply_result
from cota_cero_portal.mission_tracking import apply_tracking


class Command(BaseCommand):
    help = "Cola de misiones de Mando y acuses del gestor."

    def add_arguments(self, parser):
        parser.add_argument("--acuse", action="store_true")
        parser.add_argument("--seguimiento", action="store_true")

    def handle(self, *args, **options):
        if options["seguimiento"]:
            try:
                raw = sys.stdin.read(262145)
                if len(raw) > 262144:
                    raise ValueError("Lote demasiado grande")
                data = json.loads(raw)
                if type(data) is not dict or set(data) != {"user_id", "tracking"}:
                    raise ValueError("Lote inválido")
                result = apply_tracking(data["user_id"], data["tracking"])
            except (ValueError, TypeError, RecursionError, KeyError, OverflowError) as exc:
                raise CommandError("Seguimiento rechazado.") from exc
            self.stdout.write(json.dumps({"ack": result}))
            return
        if not options["acuse"]:
            self.stdout.write(json.dumps(jobs(), ensure_ascii=True))
            return
        try:
            raw = sys.stdin.read(4097)
            if len(raw) > 4096:
                raise ValueError("Acuse demasiado grande")
            data = json.loads(raw)
            if type(data) is not dict or set(data) != {"user_id", "receipt"}:
                raise ValueError("Acuse inválido")
            apply_result(data["user_id"], data["receipt"])
        except (ValueError, TypeError, RecursionError, KeyError) as exc:
            raise CommandError("Acuse rechazado.") from exc
        self.stdout.write("OK")
