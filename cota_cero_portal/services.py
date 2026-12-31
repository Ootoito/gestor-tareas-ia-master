from .models import PlazaJugador, RolAlmirante


def plaza_autorizada(usuario):
    """Consultar la autorización actual en cada petición, no en la sesión."""
    if not usuario.is_authenticated or not usuario.is_active:
        return None
    return PlazaJugador.objects.filter(usuario_id=usuario.pk, numero__range=(1, 5)).first()


def es_administrador_tecnico(usuario):
    return bool(usuario.is_authenticated and usuario.is_active
                and usuario.is_staff and usuario.is_superuser)


def mando_autorizado(usuario):
    """Reevaluar en cada petición; no conceder plaza ni acceso técnico."""
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if es_administrador_tecnico(usuario):
        return True
    return RolAlmirante.objects.filter(usuario_id=usuario.pk, activo=True).exists()


def diseno_submarinos_autorizado(usuario):
    """Permiso de catálogo reservado al futuro editor; no concede mando ni plaza."""
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if es_administrador_tecnico(usuario):
        return True
    from .models import CuentaCotaCero
    return CuentaCotaCero.objects.filter(usuario_id=usuario.pk, diseno_submarinos=True).exists()
