"""Contrato HTTP de autorización del futuro proxy de COTA CERO.

La consulta interna usa GET/HEAD para métodos seguros y un POST sin cuerpo,
protegido por Django CSRF, para los métodos de escritura originales.
No reenvía peticiones ni conecta con el motor.
"""
import os
import re
from secrets import compare_digest
from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET
from django.views.decorators.vary import vary_on_cookie

from .services import plaza_autorizada
from .motor_control import motor_deseado


_SECRET_PATTERN = re.compile(r"[0-9a-f]{64}", re.ASCII)
_READ_METHODS = frozenset(("GET", "HEAD"))
_WRITE_METHODS = frozenset(("POST", "PUT", "PATCH", "DELETE"))


def _gateway_authenticated(request):
    expected = os.environ.get("COTA_CERO_GATEWAY_SECRET", "")
    supplied = request.headers.get("X-Cota-Gateway-Secret", "")
    if not (_SECRET_PATTERN.fullmatch(expected) and _SECRET_PATTERN.fullmatch(supplied)):
        return False
    return compare_digest(expected, supplied)


def _same_origin(request):
    """No ampliar el acceso del juego con CSRF_TRUSTED_ORIGINS de otras apps."""
    host = request.get_host()
    origin = request.headers.get("Origin")
    if origin is not None:
        return origin == f"{request.scheme}://{host}"
    if request.is_secure():
        try:
            referer = urlsplit(request.headers.get("Referer", ""))
        except ValueError:
            return False
        return referer.scheme == "https" and referer.netloc == host
    # Durante las pruebas HTTP en localhost sigue siendo obligatorio el token.
    return True


@never_cache
@vary_on_cookie
@csrf_protect
def verificar(request):
    """Respuesta sin cuerpo; la sesión Django es la fuente de identidad."""
    if not _gateway_authenticated(request):
        return HttpResponse(status=404)

    original = request.headers.get("X-Cota-Original-Method")
    if original in _READ_METHODS:
        if request.method not in _READ_METHODS:
            return HttpResponse(status=403)
    elif original in _WRITE_METHODS:
        # La subpetición tiene que ser un POST REAL, no un GET que afirme
        # representar un POST. Django verifica cookie/sesión, token y origen.
        if request.method != "POST":
            return HttpResponse(status=403)
        if request.META.get("CONTENT_LENGTH") not in (None, "", "0"):
            return HttpResponse(status=403)
        if request.POST or request.FILES:
            return HttpResponse(status=403)
        if not request.META.get(settings.CSRF_HEADER_NAME) or not _same_origin(request):
            return HttpResponse(status=403)
    else:
        return HttpResponse(status=403)

    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    plaza = plaza_autorizada(request.user)
    if plaza is None or not motor_deseado(request.user.pk):
        return HttpResponse(status=403)
    user_id = request.user.pk
    if type(user_id) is not int or user_id < 1:
        return HttpResponse(status=403)

    response = HttpResponse(status=204)
    response["X-Cota-User-Id"] = str(user_id)
    response["X-Cota-Player-Slot"] = str(plaza.numero)
    return response


@never_cache
@vary_on_cookie
@require_GET
def csrf_jugador(request):
    """Token CSRF de Django, accesible solo a jugadores autenticados."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "Identificación necesaria"}, status=401)
    if plaza_autorizada(request.user) is None or not motor_deseado(request.user.pk):
        return JsonResponse({"detail": "Acceso no autorizado"}, status=403)
    # get_token genera un token enmascarado y garantiza su persistencia por
    # el middleware de Django, incluso con CSRF_USE_SESSIONS/HTTPONLY.
    return JsonResponse({"csrf_token": get_token(request)})


@never_cache
@vary_on_cookie
@require_GET
def identidad_jugador(request):
    """Identidad de la sesión Django, nunca de las cabeceras del navegador."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "Identificación necesaria"}, status=401)
    if plaza_autorizada(request.user) is None or not motor_deseado(request.user.pk):
        return JsonResponse({"detail": "Acceso no autorizado"}, status=403)
    return JsonResponse({
        "username": request.user.get_username(),
        "csrf_token": get_token(request),
    })
