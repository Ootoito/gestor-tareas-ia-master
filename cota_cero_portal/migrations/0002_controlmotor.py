from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("cota_cero_portal", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ControlMotor",
            fields=[
                ("usuario", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    primary_key=True, related_name="control_motor_cota_cero",
                    serialize=False, to=settings.AUTH_USER_MODEL)),
                ("ejecutar", models.BooleanField(default=True)),
                ("reinicio_token", models.UUIDField(blank=True, editable=False, null=True)),
                ("solicitado_en", models.DateTimeField(auto_now=True)),
                ("solicitado_por", models.ForeignKey(
                    blank=True, editable=False, null=True,
                    on_delete=django.db.models.deletion.SET_NULL, related_name="+",
                    to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "control del motor",
                "verbose_name_plural": "controles de motores",
            },
        ),
    ]
