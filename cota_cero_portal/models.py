from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator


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


class RolAlmirante(models.Model):
    """Autorización de mando independiente de la plaza de jugador."""

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="rol_almirante_cota_cero",
    )
    activo = models.BooleanField(default=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        blank=True, null=True, editable=False, related_name="+",
    )

    class Meta:
        ordering = ["usuario_id"]
        verbose_name = "rol de Almirante"
        verbose_name_plural = "roles de Almirante"

    def __str__(self):
        return f"Almirante: {self.usuario}"


class RegistroSubmarino(models.Model):
    """Identificación declarada de flota, vinculada a la cuenta, no a la plaza."""

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="registro_submarino_cota_cero",
    )
    numeral = models.CharField(max_length=16, unique=True, validators=[
        RegexValidator(r"\A[A-Z0-9][A-Z0-9-]{0,15}\Z",
                       "Usa letras mayúsculas, números y guiones."),
    ])
    modelo = models.CharField(max_length=24, validators=[
        RegexValidator(r"\A[A-Z0-9][A-Z0-9 -]{0,23}\Z",
                       "Usa letras mayúsculas, números, espacios y guiones."),
    ])
    actualizado_en = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+", editable=False,
    )

    class Meta:
        ordering = ["numeral"]
        verbose_name = "submarino de flota"
        verbose_name_plural = "submarinos de flota"

    def clean(self):
        super().clean()
        if self._state.adding and self.usuario_id and not PlazaJugador.objects.filter(
            usuario_id=self.usuario_id, usuario__is_active=True,
            numero__range=(1, 5),
        ).exists():
            raise ValidationError({"usuario": "El comandante no tiene una plaza autorizada activa."})

    def __str__(self):
        return self.numeral
