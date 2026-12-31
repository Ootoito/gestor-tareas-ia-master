from django.conf import settings
import uuid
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
    revision_solicitud = models.PositiveBigIntegerField(default=0, editable=False)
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


class ComunicadoMando(models.Model):
    """Texto ficticio emitido explícitamente por un mando autorizado."""
    identificador = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                             null=True, related_name="comunicados_cota_cero")
    firma = models.CharField(max_length=150)
    para_todos = models.BooleanField(default=False)
    prioridad = models.CharField(max_length=8, choices=[
        ("NORMAL", "Normal"), ("PRIORITY", "Prioritario"), ("URGENT", "Urgente")])
    asunto = models.CharField(max_length=120)
    texto = models.TextField(max_length=4000)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-identificador"]


class DestinatarioComunicado(models.Model):
    comunicado = models.ForeignKey(ComunicadoMando, on_delete=models.CASCADE,
                                  related_name="destinatarios")
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                               related_name="comunicados_recibidos_cota_cero")
    recibido_en = models.DateTimeField(null=True, blank=True)
    leido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["comunicado", "usuario"],
                                    name="cc_un_destino_por_comunicado"),
        ]
        indexes = [models.Index(fields=["usuario", "leido_en", "recibido_en"],
                               name="cc_mando_destino_estado")]

    @property
    def estado(self):
        return "Leído" if self.leido_en else "Recibido" if self.recibido_en else "Pendiente"


class MisionMando(models.Model):
    """Shared assignment only, never a personal mission catalogue."""
    comunicado = models.OneToOneField(ComunicadoMando, primary_key=True,
                                    on_delete=models.CASCADE, related_name="mision_mando")
    titulo = models.CharField(max_length=100)
    documento = models.TextField(editable=False)
    huella = models.CharField(max_length=64, editable=False)
    validacion = models.CharField(max_length=8, default="PENDING", choices=[
        ("PENDING", "Pendiente de validación"),
        ("VALID", "Validada por el motor"),
        ("INVALID", "Rechazada por el motor")])
    validada_en = models.DateTimeField(null=True, blank=True)

    @property
    def briefing(self):
        import json
        return json.loads(self.documento)["briefing"]


class AceptacionMisionMando(models.Model):
    destino = models.OneToOneField(DestinatarioComunicado, primary_key=True,
                                   on_delete=models.CASCADE, related_name="aceptacion_mision")
    aceptada_en = models.DateTimeField(auto_now_add=True)
    solicitada_en = models.DateTimeField(null=True, blank=True)
    iniciada_en = models.DateTimeField(null=True, blank=True)
    sesion_inicio = models.CharField(max_length=32, blank=True)


class SeguimientoMisionMando(models.Model):
    """Observation of one fictional mission attempt; never a control channel."""
    aceptacion = models.ForeignKey(AceptacionMisionMando, on_delete=models.CASCADE,
                                   related_name="intentos")
    sesion = models.CharField(max_length=32)
    estado = models.CharField(max_length=12, choices=[
        ("ACTIVE", "En curso"), ("COMPLETED", "Completada"),
        ("FAILED", "Fallida"), ("ABORTED", "Cancelada"), ("EXPIRED", "Plazo agotado")])
    actual = models.BooleanField(default=False)
    observada_en = models.DateTimeField()
    datos = models.JSONField()

    class Meta:
        ordering = ["-observada_en", "-pk"]
        constraints = [models.UniqueConstraint(fields=["aceptacion", "sesion"],
                                               name="cc_mando_intento_unico")]


class RespuestaMisionMando(models.Model):
    """Irrevocable fictional reply received after onboard transmission."""
    destino = models.OneToOneField(DestinatarioComunicado, primary_key=True,
                                   on_delete=models.CASCADE, related_name="respuesta_mision")
    decision = models.CharField(max_length=6, choices=[("ACCEPT", "Aceptada"), ("REJECT", "Rechazada")])
    texto = models.TextField()
    solicitud = models.UUIDField(unique=True)
    recibida_en = models.DateTimeField(auto_now_add=True)


class MensajeComandante(models.Model):
    """Only explicitly addressed fictional transmissions received by Mando."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                               null=True, related_name="mensajes_al_mando_cota_cero")
    firma = models.CharField(max_length=150)
    solicitud = models.UUIDField()
    tipo = models.CharField(max_length=7, choices=[("MESSAGE", "Mensaje"), ("REPORT", "Informe")])
    asunto = models.CharField(max_length=120)
    texto = models.TextField(max_length=4000)
    enviado_simulado_en = models.DateTimeField()
    recibido_en = models.DateTimeField(auto_now_add=True)
    leido_en = models.DateTimeField(null=True, blank=True)
    respuesta = models.OneToOneField(ComunicadoMando, on_delete=models.PROTECT,
                                    null=True, blank=True, related_name="mensaje_origen")

    class Meta:
        ordering = ["-recibido_en", "-pk"]
        constraints = [models.UniqueConstraint(fields=["usuario", "solicitud"],
                                               name="cc_mensaje_comandante_unico")]


class CuentaCotaCero(models.Model):
    """Roster entry; only accounts created exclusively here are managed here."""

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="cuenta_cota_cero",
    )
    exclusiva = models.BooleanField(default=False, editable=False)
    diseno_submarinos = models.BooleanField(default=False)
    creada_en = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.usuario)


class AuditoriaAdministracion(models.Model):
    """Historial de operaciones confirmadas del panel propio, sin credenciales."""
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id_original = models.PositiveBigIntegerField()
    actor_nombre = models.CharField(max_length=150)
    usuario_id_original = models.PositiveBigIntegerField()
    usuario_nombre = models.CharField(max_length=150)
    accion = models.CharField(max_length=40, db_index=True)
    detalle = models.CharField(max_length=500)

    class Meta:
        ordering = ["-pk"]


class ModeloSubmarino(models.Model):
    """Stable catalogue identity; not the registry of commanders' submarines."""
    codigo = models.CharField(max_length=24, unique=True, validators=[
        RegexValidator(r"\A[A-Z0-9][A-Z0-9-]{0,23}\Z", "Usa letras mayúsculas, números y guiones."),
    ])
    familia = models.CharField(max_length=3, choices=[
        ("DE", "Diésel-eléctrico"), ("AIP", "Diésel-eléctrico / AIP"), ("NUC", "Nuclear"),
    ])
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["codigo"]


class RevisionSubmarino(models.Model):
    """A numbered design draft, frozen once published by catalogue workflow."""
    modelo = models.ForeignKey(ModeloSubmarino, on_delete=models.PROTECT, related_name="versiones")
    numero = models.PositiveIntegerField()
    edicion = models.PositiveIntegerField(default=1)
    nombre = models.CharField(max_length=80)
    descripcion = models.TextField(blank=True, max_length=1000)
    parametros = models.JSONField()
    actualizado_en = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="+")
    publicada_en = models.DateTimeField(null=True, blank=True)
    publicada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                      null=True, blank=True, related_name="+")
    class Meta:
        ordering = ["-numero"]
        constraints = [
            models.UniqueConstraint(fields=["modelo", "numero"], name="cc_modelo_version_unica"),
        ]
