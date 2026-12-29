from .models import PlazaJugador


def plaza_autorizada(usuario):
    """Consultar la autorización actual en cada petición, no en la sesión."""
    if not usuario.is_authenticated or not usuario.is_active:
        return None
    return PlazaJugador.objects.filter(usuario_id=usuario.pk, numero__range=(1, 5)).first()
