from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.shortcuts import get_object_or_404, redirect, render

from .forms import (
    AeronaveForm,
    ContenidoDCSForm,
    MisionDCSForm,
    VersionMisionDCSForm,
    DocumentoMisionDCSForm,
)
from .models import Aeronave, ContenidoDCS, MisionDCS, VersionMisionDCS, DocumentoMisionDCS


# ============================================================
# PERMISOS DE GESTIÓN DCS
# ============================================================

def usuario_dcs_admin(user):
    return (
        user.is_authenticated
        and (
            user.is_superuser
            or user.groups.filter(name="DCSAdmin").exists()
        )
    )


def dcs_admin_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("dcs:gestion_login")

        if not usuario_dcs_admin(request.user):
            return render(
                request,
                "dcs/gestion/sin_permisos.html",
                status=403,
            )

        return view_func(request, *args, **kwargs)

    return wrapper


# ============================================================
# LOGIN / LOGOUT
# ============================================================

def gestion_login(request):
    if usuario_dcs_admin(request.user):
        return redirect("dcs:gestion")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        user = authenticate(
            request,
            username=username,
            password=password,
        )

        if user is None:
            messages.error(
                request,
                "Usuario o contraseña incorrectos.",
            )

        elif not usuario_dcs_admin(user):
            messages.error(
                request,
                "Este usuario no tiene acceso a la gestión DCS.",
            )

        else:
            login(request, user)
            return redirect("dcs:gestion")

    return render(
        request,
        "dcs/gestion/login.html",
    )


@dcs_admin_required
def gestion_logout(request):
    logout(request)
    return redirect("dcs:gestion_login")


# ============================================================
# PANEL PRINCIPAL
# ============================================================

@dcs_admin_required
def gestion_panel(request):
    aeronaves = (
        Aeronave.objects
        .prefetch_related("contenidos__misiones")
        .order_by("orden", "nombre")
    )

    contexto = {
        "aeronaves": aeronaves,
        "total_aeronaves": Aeronave.objects.count(),
        "total_contenidos": ContenidoDCS.objects.count(),
        "total_misiones": MisionDCS.objects.count(),
    }

    return render(
        request,
        "dcs/gestion/panel.html",
        contexto,
    )


# ============================================================
# GESTIÓN DE UNA AERONAVE
# ============================================================

@dcs_admin_required
def gestion_aeronave(request, aeronave_id):
    aeronave = get_object_or_404(
        Aeronave.objects.prefetch_related("contenidos__misiones"),
        pk=aeronave_id,
    )

    contenidos = (
        aeronave.contenidos
        .all()
        .order_by("orden", "titulo")
    )

    return render(
        request,
        "dcs/gestion/aeronave.html",
        {
            "aeronave": aeronave,
            "contenidos": contenidos,
        },
    )

# ============================================================
# EDITAR AERONAVE
# ============================================================

@dcs_admin_required
def gestion_aeronave_nueva(request):
    if request.method == "POST":
        form = AeronaveForm(request.POST, request.FILES)
        if form.is_valid():
            aeronave = form.save()
            messages.success(request, f'Aeronave "{aeronave.nombre}" creada correctamente.')
            return redirect("dcs:gestion_aeronave", aeronave_id=aeronave.id)
    else:
        ultimo_orden = Aeronave.objects.order_by("-orden").values_list("orden", flat=True).first()
        form = AeronaveForm(initial={"activo": True, "orden": (ultimo_orden or 0) + 10})

    return render(request, "dcs/gestion/aeronave_form.html", {
        "form": form,
        "aeronave": None,
        "es_nuevo": True,
    })


@dcs_admin_required
def gestion_aeronave_editar(request, aeronave_id):
    aeronave = get_object_or_404(
        Aeronave,
        pk=aeronave_id,
    )

    if request.method == "POST":
        form = AeronaveForm(
            request.POST,
            request.FILES,
            instance=aeronave,
        )

        if form.is_valid():
            aeronave = form.save()

            messages.success(
                request,
                f'Aeronave "{aeronave.nombre}" actualizada correctamente.',
            )

            return redirect(
                "dcs:gestion_aeronave",
                aeronave_id=aeronave.id,
            )

    else:
        form = AeronaveForm(
            instance=aeronave,
        )

    return render(
        request,
        "dcs/gestion/aeronave_form.html",
        {
            "form": form,
            "aeronave": aeronave,
        },
    )
# ============================================================
# CREAR CONTENIDO
# ============================================================

@dcs_admin_required
def gestion_contenido_nuevo(request, aeronave_id):
    aeronave = get_object_or_404(
        Aeronave,
        pk=aeronave_id,
    )

    if request.method == "POST":
        form = ContenidoDCSForm(
            request.POST,
            request.FILES,
            aeronave=aeronave,
        )

        if form.is_valid():
            contenido = form.save(commit=False)
            contenido.aeronave = aeronave
            contenido.save()

            messages.success(
                request,
                f'Contenido "{contenido.titulo}" creado correctamente.',
            )

            return redirect(
                "dcs:gestion_aeronave",
                aeronave_id=aeronave.id,
            )

    else:
        ultimo_orden = (
            aeronave.contenidos
            .order_by("-orden")
            .values_list("orden", flat=True)
            .first()
        )

        form = ContenidoDCSForm(
            aeronave=aeronave,
            initial={
                "estado": ContenidoDCS.ESTADO_DESARROLLO,
                "activo": True,
                "orden": (ultimo_orden or 0) + 10,
            },
        )

    return render(
        request,
        "dcs/gestion/contenido_form.html",
        {
            "form": form,
            "contenido": None,
            "aeronave": aeronave,
            "es_nuevo": True,
        },
    )


# ============================================================
# EDITAR CONTENIDO
# ============================================================

@dcs_admin_required
def gestion_contenido_editar(request, contenido_id):
    contenido = get_object_or_404(
        ContenidoDCS.objects.select_related("aeronave"),
        pk=contenido_id,
    )

    aeronave = contenido.aeronave

    if request.method == "POST":
        form = ContenidoDCSForm(
            request.POST,
            request.FILES,
            instance=contenido,
            aeronave=aeronave,
        )

        if form.is_valid():
            contenido = form.save()

            messages.success(
                request,
                f'Contenido "{contenido.titulo}" actualizado correctamente.',
            )

            return redirect(
                "dcs:gestion_aeronave",
                aeronave_id=aeronave.id,
            )

    else:
        form = ContenidoDCSForm(
            instance=contenido,
            aeronave=aeronave,
        )

    return render(
        request,
        "dcs/gestion/contenido_form.html",
        {
            "form": form,
            "contenido": contenido,
            "aeronave": aeronave,
            "es_nuevo": False,
        },
    )


# ============================================================
# ELIMINAR CONTENIDO
# ============================================================

@dcs_admin_required
def gestion_contenido_eliminar(request, contenido_id):
    contenido = get_object_or_404(
        ContenidoDCS.objects.select_related("aeronave"),
        pk=contenido_id,
    )

    aeronave = contenido.aeronave
    numero_misiones = contenido.misiones.count()
    puede_eliminar = numero_misiones == 0

    if request.method == "POST":
        if not puede_eliminar:
            messages.error(
                request,
                (
                    f'No se puede eliminar "{contenido.titulo}" '
                    f'porque contiene {numero_misiones} '
                    f'{"misión" if numero_misiones == 1 else "misiones"}.'
                ),
            )

            return redirect(
                "dcs:gestion_aeronave",
                aeronave_id=aeronave.id,
            )

        titulo = contenido.titulo
        contenido.delete()

        messages.success(
            request,
            f'Contenido "{titulo}" eliminado correctamente.',
        )

        return redirect(
            "dcs:gestion_aeronave",
            aeronave_id=aeronave.id,
        )

    return render(
        request,
        "dcs/gestion/contenido_confirmar_eliminar.html",
        {
            "contenido": contenido,
            "aeronave": aeronave,
            "numero_misiones": numero_misiones,
            "puede_eliminar": puede_eliminar,
        },
    )


# ============================================================
# LISTADO DE MISIONES
# ============================================================

@dcs_admin_required
def gestion_misiones(request, contenido_id):
    contenido = get_object_or_404(
        ContenidoDCS.objects.select_related("aeronave"),
        pk=contenido_id,
    )

    misiones = (
        contenido.misiones
        .prefetch_related("versiones")
        .order_by("orden", "numero")
    )

    return render(
        request,
        "dcs/gestion/misiones.html",
        {
            "aeronave": contenido.aeronave,
            "contenido": contenido,
            "misiones": misiones,
        },
    )


# ============================================================
# EDITAR MISIÓN
# ============================================================

@dcs_admin_required
def gestion_mision_editar(request, mision_id):
    mision = get_object_or_404(
        MisionDCS.objects.select_related(
            "contenido",
            "contenido__aeronave",
        ),
        pk=mision_id,
    )

    if request.method == "POST":
        form = MisionDCSForm(
            request.POST,
            instance=mision,
            contenido=mision.contenido,
        )

        if form.is_valid():
            form.save()

            messages.success(
                request,
                f'Misión "{mision.titulo}" actualizada correctamente.',
            )

            return redirect(
                "dcs:gestion_misiones",
                contenido_id=mision.contenido.id,
            )

    else:
        form = MisionDCSForm(instance=mision, contenido=mision.contenido)

    return render(
        request,
        "dcs/gestion/mision_form.html",
        {
            "form": form,
            "mision": mision,
            "contenido": mision.contenido,
            "aeronave": mision.contenido.aeronave,
            "es_nueva": False,
        },
    )


# ============================================================
# CREAR MISIÓN
# ============================================================

@dcs_admin_required
def gestion_mision_nueva(request, contenido_id):
    contenido = get_object_or_404(
        ContenidoDCS.objects.select_related("aeronave"),
        pk=contenido_id,
    )

    if request.method == "POST":
        form = MisionDCSForm(request.POST, contenido=contenido)

        if form.is_valid():
            mision = form.save(commit=False)
            mision.contenido = contenido
            mision.save()

            messages.success(
                request,
                f'Misión "{mision.titulo}" creada correctamente.',
            )

            return redirect(
                "dcs:gestion_misiones",
                contenido_id=contenido.id,
            )

    else:
        ultimo_numero = (
            contenido.misiones
            .order_by("-numero")
            .values_list("numero", flat=True)
            .first()
        )

        ultimo_orden = (
            contenido.misiones
            .order_by("-orden")
            .values_list("orden", flat=True)
            .first()
        )

        form = MisionDCSForm(
            contenido=contenido,
            initial={
                "numero": (ultimo_numero or 0) + 1,
                "orden": (ultimo_orden or 0) + 1,
                "activo": True,
            }
        )

    return render(
        request,
        "dcs/gestion/mision_form.html",
        {
            "form": form,
            "mision": None,
            "contenido": contenido,
            "aeronave": contenido.aeronave,
            "es_nueva": True,
        },
    )


# ============================================================
# ELIMINAR MISIÓN
# ============================================================

@dcs_admin_required
def gestion_mision_eliminar(request, mision_id):
    mision = get_object_or_404(
        MisionDCS.objects.select_related(
            "contenido",
            "contenido__aeronave",
        ),
        pk=mision_id,
    )

    contenido = mision.contenido
    aeronave = contenido.aeronave

    if request.method == "POST":
        titulo = mision.titulo
        numero = mision.numero

        mision.delete()

        messages.success(
            request,
            f'Misión {numero:02d} "{titulo}" eliminada correctamente.',
        )

        return redirect(
            "dcs:gestion_misiones",
            contenido_id=contenido.id,
        )

    return render(
        request,
        "dcs/gestion/mision_confirmar_eliminar.html",
        {
            "mision": mision,
            "contenido": contenido,
            "aeronave": aeronave,
        },
    )

# ============================================================
# VERSIONES DE MISIÓN
# ============================================================

@dcs_admin_required
def gestion_versiones_mision(request, mision_id):
    mision = get_object_or_404(
        MisionDCS.objects.select_related(
            "contenido", "contenido__aeronave"
        ).prefetch_related("versiones"),
        pk=mision_id,
    )
    versiones = mision.versiones.all().order_by("orden", "id")
    return render(
        request,
        "dcs/gestion/versiones_mision.html",
        {
            "mision": mision,
            "contenido": mision.contenido,
            "aeronave": mision.contenido.aeronave,
            "versiones": versiones,
        },
    )


@dcs_admin_required
def gestion_version_mision_nueva(request, mision_id):
    mision = get_object_or_404(
        MisionDCS.objects.select_related(
            "contenido", "contenido__aeronave"
        ),
        pk=mision_id,
    )

    if request.method == "POST":
        form = VersionMisionDCSForm(request.POST, mision=mision)
        if form.is_valid():
            version = form.save(commit=False)
            version.mision = mision
            version.save()
            messages.success(
                request,
                f'Versión "{version.nombre}" creada correctamente.',
            )
            return redirect(
                "dcs:gestion_versiones_mision", mision_id=mision.id
            )
    else:
        ultimo_orden = (
            mision.versiones.order_by("-orden")
            .values_list("orden", flat=True)
            .first()
        )
        form = VersionMisionDCSForm(
            mision=mision,
            initial={
                "activo": True,
                "orden": (ultimo_orden or 0) + 1,
            },
        )

    return render(
        request,
        "dcs/gestion/version_mision_form.html",
        {
            "form": form,
            "version": None,
            "mision": mision,
            "contenido": mision.contenido,
            "aeronave": mision.contenido.aeronave,
            "es_nueva": True,
        },
    )


@dcs_admin_required
def gestion_version_mision_editar(request, version_id):
    version = get_object_or_404(
        VersionMisionDCS.objects.select_related(
            "mision",
            "mision__contenido",
            "mision__contenido__aeronave",
        ),
        pk=version_id,
    )
    mision = version.mision

    if request.method == "POST":
        form = VersionMisionDCSForm(
            request.POST, instance=version, mision=mision
        )
        if form.is_valid():
            version = form.save()
            messages.success(
                request,
                f'Versión "{version.nombre}" actualizada correctamente.',
            )
            return redirect(
                "dcs:gestion_versiones_mision", mision_id=mision.id
            )
    else:
        form = VersionMisionDCSForm(instance=version, mision=mision)

    return render(
        request,
        "dcs/gestion/version_mision_form.html",
        {
            "form": form,
            "version": version,
            "mision": mision,
            "contenido": mision.contenido,
            "aeronave": mision.contenido.aeronave,
            "es_nueva": False,
        },
    )


@dcs_admin_required
def gestion_version_mision_eliminar(request, version_id):
    version = get_object_or_404(
        VersionMisionDCS.objects.select_related(
            "mision",
            "mision__contenido",
            "mision__contenido__aeronave",
        ),
        pk=version_id,
    )
    mision = version.mision

    if request.method == "POST":
        nombre = version.nombre
        version.delete()
        messages.success(
            request,
            f'Versión "{nombre}" eliminada correctamente.',
        )
        return redirect(
            "dcs:gestion_versiones_mision", mision_id=mision.id
        )

    return render(
        request,
        "dcs/gestion/version_mision_confirmar_eliminar.html",
        {
            "version": version,
            "mision": mision,
            "contenido": mision.contenido,
            "aeronave": mision.contenido.aeronave,
        },
    )


# ============================================================
# DOCUMENTOS EXTERNOS DE CADA MISIÓN
# ============================================================

@dcs_admin_required
def gestion_documentos_mision(request, mision_id):
    mision = get_object_or_404(MisionDCS.objects.select_related("contenido__aeronave"), pk=mision_id)
    return render(request, "dcs/gestion/documentos_mision.html", {
        "mision": mision, "contenido": mision.contenido,
        "documentos": mision.documentos.all(),
    })


@dcs_admin_required
def gestion_documento_mision_nuevo(request, mision_id):
    mision = get_object_or_404(MisionDCS.objects.select_related("contenido__aeronave"), pk=mision_id)
    if request.method == "POST":
        form = DocumentoMisionDCSForm(request.POST)
        if form.is_valid():
            documento = form.save(commit=False)
            documento.mision = mision
            documento.save()
            messages.success(request, "Documento añadido correctamente.")
            return redirect("dcs:gestion_documentos_mision", mision_id=mision.id)
    else:
        ultimo = mision.documentos.order_by("-orden").values_list("orden", flat=True).first()
        form = DocumentoMisionDCSForm(initial={"activo": True, "orden": (ultimo or 0) + 1})
    return render(request, "dcs/gestion/documento_mision_form.html", {"form": form, "mision": mision, "documento": None})


@dcs_admin_required
def gestion_documento_mision_editar(request, documento_id):
    documento = get_object_or_404(DocumentoMisionDCS.objects.select_related("mision__contenido__aeronave"), pk=documento_id)
    mision = documento.mision
    form = DocumentoMisionDCSForm(request.POST or None, instance=documento)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Documento actualizado correctamente.")
        return redirect("dcs:gestion_documentos_mision", mision_id=mision.id)
    return render(request, "dcs/gestion/documento_mision_form.html", {"form": form, "mision": mision, "documento": documento})


@dcs_admin_required
def gestion_documento_mision_eliminar(request, documento_id):
    documento = get_object_or_404(DocumentoMisionDCS.objects.select_related("mision__contenido__aeronave"), pk=documento_id)
    mision = documento.mision
    if request.method == "POST":
        documento.delete()
        messages.success(request, "Documento eliminado correctamente.")
        return redirect("dcs:gestion_documentos_mision", mision_id=mision.id)
    return render(request, "dcs/gestion/documento_mision_confirmar_eliminar.html", {"documento": documento, "mision": mision})
