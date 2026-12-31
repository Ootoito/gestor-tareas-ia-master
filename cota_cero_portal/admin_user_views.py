"""Account operations scoped to COTA CERO, never delete users, saves or slots."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from django.views.decorators.vary import vary_on_cookie

from .admin_audit import audit
from .admin_user_forms import NewPlayerForm, LinkPlayerForm, EditPlayerForm, ResetPlayerForm, SlotForm
from .admin_views import SECTIONS, linked_users
from .instance_plan import MAX_PLAYERS
from .models import CuentaCotaCero, PlazaJugador
from .services import es_administrador_tecnico

User = get_user_model()


def technical_admin(view):
    @sensitive_post_parameters()
    @never_cache
    @vary_on_cookie
    @login_required(login_url="cota_cero_portal:login")
    @require_http_methods(["GET", "HEAD", "POST"])
    @csrf_protect
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not es_administrador_tecnico(request.user):
            return render(request, "cota_cero_portal/administracion_denegada.html", status=403)
        return view(request, *args, **kwargs)
    return wrapped


def exclusive_editable(user):
    # Existing shared identities and elevated accounts are never modified.
    record = getattr(user, "cuenta_cota_cero", None)
    return bool(record and record.exclusiva and not user.is_staff and not user.is_superuser
                and not user.groups.exists() and not user.user_permissions.exists())


def render_form(request, form, title, explanation, target=None, status=200, section="usuarios"):
    return render(request, "cota_cero_portal/administracion.html", {
        "section": section, "sections": SECTIONS, "admin_form": form,
        "form_title": title, "explanation": explanation, "target_user": target,
    }, status=status)


def success(request, message, section="usuarios"):
    messages.success(request, message)
    return redirect("cota_cero_portal:administracion_" + section)


def bound(request):
    return request.POST if request.method == "POST" else None


@technical_admin
@sensitive_variables()
def create_player(request):
    form = NewPlayerForm(bound(request))
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save(commit=False)
                user.is_staff = user.is_superuser = False
                user.save()
                CuentaCotaCero.objects.create(usuario=user, exclusiva=True)
                audit(request.user, user, "cuenta_alta", "Cuenta exclusiva creada sin plaza.")
            return success(request, "Cuenta creada sin plaza. Puedes autorizarla desde el listado.")
        except IntegrityError:
            form.add_error("username", "El usuario ya existe o se ha producido un conflicto.")
    return render_form(request, form, "Nueva cuenta de jugador",
        "Crea una cuenta exclusiva de COTA CERO. La plaza se asigna por separado. La contraseña no se muestra después.")


@technical_admin
def link_player(request):
    form = LinkPlayerForm(bound(request))
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = User.objects.select_for_update().filter(username=form.cleaned_data["username"]).first()
            if user is None or user.get_username() != form.cleaned_data["username"]:
                form.add_error("username", "No existe una cuenta con ese nombre exacto.")
            else:
                _, created = CuentaCotaCero.objects.get_or_create(usuario=user)
                if created:
                    audit(request.user, user, "cuenta_vincular", "Cuenta vinculada sin alterar sus credenciales o permisos.")
                return success(request, "Cuenta vinculada. Sus credenciales y permisos no se han modificado.")
    return render_form(request, form, "Vincular cuenta existente",
        "Localiza por nombre exacto una cuenta de TaskPilot AI. No modifica su identidad, contraseña ni permisos.")


def target_for_update(pk):
    # Resolve scope first; never allow editing arbitrary TaskPilot accounts by ID.
    if not linked_users().filter(pk=pk).exists():
        raise Http404
    return get_object_or_404(User.objects.select_for_update(), pk=pk)


@technical_admin
@sensitive_variables()
def change_player(request, user_id, operation):
    with transaction.atomic():
        target = target_for_update(user_id)
        if not exclusive_editable(target) or target.pk == request.user.pk:
            return render(request, "cota_cero_portal/administracion_denegada.html", status=403)
        previous_active = target.is_active
        if operation == "editar":
            form = EditPlayerForm(bound(request), instance=target)
            title = "Editar cuenta exclusiva"
            explanation = "Los permisos y la identidad de guardado no se modifican. Desactivar la cuenta puede detener su motor por reconciliación. Solicita al jugador que guarde antes de desactivarla."
        else:
            form = ResetPlayerForm(target, bound(request))
            title = "Restablecer contraseña"
            explanation = "La nueva contraseña sustituye a la anterior; las sesiones existentes quedarán invalidadas al comprobarse su autenticación."
        if request.method == "POST" and form.is_valid():
            form.save()
            if operation == "editar":
                audit(request.user, target, "cuenta_editar", "Datos de cuenta modificados; cuenta "
                      + ("activa" if previous_active else "inactiva") + " → "
                      + ("activa" if target.is_active else "inactiva") + ".")
            else:
                audit(request.user, target, "cuenta_contrasena", "Contraseña restablecida.")
            return success(request, "Cuenta actualizada." if operation == "editar" else "Contraseña restablecida.")
        return render_form(request, form, title, explanation, target)


@technical_admin
def change_slot(request, user_id):
    with transaction.atomic():
        # Lock all five rows in the same order so assignments cannot replace an
        # occupied slot or allocate two slots to one identity.
        slots = list(PlazaJugador.objects.select_for_update().order_by("numero"))
        if [slot.numero for slot in slots] != list(range(1, MAX_PLAYERS + 1)):
            return render(request, "cota_cero_portal/administracion_denegada.html", status=409)
        target = target_for_update(user_id)
        current = next((slot.numero for slot in slots if slot.usuario_id == target.pk), 0)
        form = SlotForm(bound(request), slots=slots, current=current, initial={"plaza": current, "anterior": current})
        status = 200
        if request.method == "POST" and form.is_valid():
            new = form.cleaned_data["plaza"]
            if form.cleaned_data["anterior"] != current:
                form.add_error(None, "La plaza ha cambiado. Vuelve al listado y recarga.")
                status = 409
            elif new and not target.is_active:
                form.add_error("plaza", "La cuenta está desactivada.")
            else:
                try:
                    with transaction.atomic():
                        CuentaCotaCero.objects.get_or_create(usuario=target)
                        if current != new:
                            if current:
                                old = slots[current - 1]
                                old.usuario = None
                                old.save(update_fields=["usuario", "actualizada_en"])
                            if new:
                                new_slot = slots[new - 1]
                                new_slot.usuario = target
                                new_slot.save(update_fields=["usuario", "actualizada_en"])
                            audit(request.user, target, "plaza", f"Plaza {current or 'sin plaza'} → {new or 'sin plaza'}.")
                    return success(request, "Plaza actualizada. El gestor del servidor reconciliará las instancias; no se han borrado guardados.")
                except IntegrityError:
                    form.add_error(None, "La asignación ha cambiado. Recarga el listado.")
                    status = 409
        return render_form(request, form, "Gestionar plaza",
            "Solo se ofrecen plazas libres y la plaza actual. Liberar una plaza revoca el acceso de jugador y el gestor detendrá su motor. Pide al jugador guardar antes de liberar su plaza. No borra guardados existentes ni modifica el rol de Almirante.", target, status)
