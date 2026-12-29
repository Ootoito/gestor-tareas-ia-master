import json

from django.core.management.base import BaseCommand, CommandError
from cota_cero_portal.instance_plan import InstancePlanError
from cota_cero_portal.motor_control import build_control_plan


class Command(BaseCommand):
    help = "Plan JSON de motores deseados. Solo lectura; no modifica el sistema."

    def handle(self, *args, **options):
        try:
            result = build_control_plan()
        except InstancePlanError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
