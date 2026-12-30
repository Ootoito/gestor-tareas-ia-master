from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("cota_cero_portal", "0002_controlmotor"),
    ]
    operations = [
        migrations.CreateModel(
            name="RolAlmirante",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("activo", models.BooleanField(default=True)),
                ("actualizado_en", models.DateTimeField(auto_now=True)),
                ("actualizado_por", models.ForeignKey(
                    blank=True, editable=False, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("usuario", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="rol_almirante_cota_cero",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ["usuario_id"],
                "verbose_name": "rol de Almirante",
                "verbose_name_plural": "roles de Almirante",
            },
        ),
    ]
