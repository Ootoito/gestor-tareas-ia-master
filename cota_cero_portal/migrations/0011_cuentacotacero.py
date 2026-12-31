from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("cota_cero_portal", "0010_mensajecomandante"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="CuentaCotaCero",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("exclusiva", models.BooleanField(default=False, editable=False)),
                ("creada_en", models.DateTimeField(auto_now_add=True)),
                ("usuario", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                    related_name="cuenta_cota_cero", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
