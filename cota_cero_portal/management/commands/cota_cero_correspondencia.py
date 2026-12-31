"""Private manager ingest. No browser endpoint for injecting messages."""
import json
import sys
from django.core.management.base import BaseCommand, CommandError
from cota_cero_portal.correspondence import receive_messages


class Command(BaseCommand):
    help = "Recibe correspondencia ficticia de una instancia de juego."

    def handle(self, *args, **options):
        try:
            raw = sys.stdin.read(250001)
            if len(raw) > 250000:
                raise ValueError("Lote demasiado grande")
            data = json.loads(raw)
            if type(data) is not dict or set(data) != {"user_id","messages"}:
                raise ValueError("Lote inválido")
            ack = receive_messages(data["user_id"], data["messages"])
        except (ValueError,TypeError,KeyError,RecursionError,OverflowError) as exc:
            raise CommandError("Correspondencia rechazada.") from exc
        self.stdout.write(json.dumps({"ack":ack}))
