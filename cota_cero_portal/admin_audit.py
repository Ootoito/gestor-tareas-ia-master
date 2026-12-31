"""Audit successful panel changes in the same transaction. No form dumps."""
from .models import AuditoriaAdministracion

ACTIONS = {
    "cuenta_alta": "Alta de cuenta",
    "cuenta_vincular": "Vinculación de cuenta",
    "cuenta_editar": "Edición de cuenta",
    "cuenta_contrasena": "Restablecimiento de contraseña",
    "plaza": "Cambio de plaza",
    "rol_almirante": "Rol de Almirante",
    "rol_diseno": "Permiso de diseño",
    "flota": "Registro de flota",
    "motor_start": "Solicitud de arranque",
    "motor_stop": "Solicitud de parada",
    "motor_restart": "Solicitud de reinicio",
    "catalogo_alta": "Alta de modelo",
    "catalogo_version": "Nueva versión de modelo",
    "catalogo_editar": "Edición de borrador",
    "catalogo_publicar": "Publicación de modelo",
}


def audit(actor, target, action, detail):
    if action not in ACTIONS:
        raise ValueError("Acción de auditoría desconocida")
    return AuditoriaAdministracion.objects.create(
        actor_id_original=actor.pk, actor_nombre=actor.get_username()[:150],
        usuario_id_original=target.pk, usuario_nombre=target.get_username()[:150],
        accion=action, detalle=detail[:500],
    )
