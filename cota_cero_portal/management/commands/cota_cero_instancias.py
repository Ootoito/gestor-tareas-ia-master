import json

from django.core.management.base import BaseCommand, CommandError

from cota_cero_portal.instance_plan import InstancePlanError, build_instance_plan


class Command(BaseCommand):
    help = "Consulta las plazas e instancias deseadas de COTA CERO. No modifica el sistema."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", dest="as_json",
                            help="Devuelve el plan JSON para la futura reconciliación.")

    def handle(self, *args, **options):
        try:
            plan = build_instance_plan()
        except InstancePlanError as exc:
            raise CommandError(str(exc)) from exc

        if options["as_json"]:
            self.stdout.write(json.dumps(plan, ensure_ascii=False, indent=2))
            return

        self.stdout.write("COTA CERO - Inventario de instancias deseadas")
        self.stdout.write("Solo lectura: no comprueba ni modifica servicios del sistema.")
        self.stdout.write("")
        states = {"free": "LIBRE", "inactive": "USUARIO INACTIVO",
                  "authorized": "AUTORIZADA"}
        by_slot = {instance["slot"]: instance for instance in plan["instances"]}
        for row in plan["slots"]:
            uid = row["user_id"] if row["user_id"] is not None else "-"
            self.stdout.write(f"Plaza {row['slot']}: {states[row['status']]} | Usuario ID: {uid}")
            if row["slot"] in by_slot:
                instance = by_slot[row["slot"]]
                self.stdout.write(f"  Servicio: {instance['service']}")
                self.stdout.write(f"  Usuario OS: {instance['os_user']}")
                self.stdout.write(f"  Guardados: {instance['save_dir']}")
                self.stdout.write(f"  Socket: {instance['socket']}")
        summary = plan["summary"]
        self.stdout.write("")
        self.stdout.write(
            f"Autorizadas: {summary['authorized']}/{plan['max_players']} | "
            f"Libres: {summary['free']} | Inactivas: {summary['inactive']}"
        )
