from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def crear_plazas_iniciales(apps, schema_editor):
    Plaza = apps.get_model("cota_cero_portal", "PlazaJugador")
    alias = schema_editor.connection.alias
    for numero in range(1, 6):
        Plaza.objects.using(alias).get_or_create(numero=numero)


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="PlazaJugador",
            fields=[
                ("numero", models.PositiveSmallIntegerField(primary_key=True, serialize=False)),
                ("actualizada_en", models.DateTimeField(auto_now=True)),
                ("usuario", models.OneToOneField(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="plaza_cota_cero", to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ["numero"],
                "verbose_name": "plaza de jugador",
                "verbose_name_plural": "plazas de jugadores",
                "constraints": [models.CheckConstraint(
                    condition=models.Q(numero__gte=1), name="cc_plaza_numero_positivo"
                )],
            },
        ),
        migrations.RunPython(crear_plazas_iniciales, migrations.RunPython.noop),
    ]
