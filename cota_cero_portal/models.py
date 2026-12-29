from django.conf import settings
from django.db import models


class PlazaJugador(models.Model):
    """Una fila equivale a una plaza disponible; no se crean plazas desde la web."""

    numero = models.PositiveSmallIntegerField(primary_key=True)
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="plaza_cota_cero",
    )
    actualizada_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["numero"]
        verbose_name = "plaza de jugador"
        verbose_name_plural = "plazas de jugadores"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(numero__gte=1), name="cc_plaza_numero_positivo"
            ),
        ]

    def __str__(self):
        return f"Plaza {self.numero}"


class ControlMotor(models.Model):
    """Estado deseado por identidad, nunca por plaza reutilizable."""

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True,
        related_name="control_motor_cota_cero",
    )
    ejecutar = models.BooleanField(default=True)
    reinicio_token = models.UUIDField(null=True, blank=True, editable=False)
    solicitado_en = models.DateTimeField(auto_now=True)
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", editable=False,
    )

    class Meta:
        verbose_name = "control del motor"
        verbose_name_plural = "controles de motores"
