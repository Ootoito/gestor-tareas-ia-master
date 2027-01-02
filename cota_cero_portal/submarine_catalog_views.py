"""Private design workspace. Published documents do not feed a running engine."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Subquery
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe
from django.views.decorators.vary import vary_on_cookie

from .admin_audit import audit
from .models import ModeloSubmarino, RevisionSubmarino
from .services import diseno_submarinos_autorizado, es_administrador_tecnico
from .submarine_catalog import new_template_parameters, parameter_schema, export_document, catalogue_coverage, validate_parameters
from .submarine_catalog_forms import CreateModelForm, RevisionForm, PublishForm, NewRevisionForm, SYSTEM_LABELS
from .optional_systems import system_declarations
from .station_layout import station_layout


def designer(view):
    @never_cache
    @vary_on_cookie
    @login_required(login_url="cota_cero_portal:login")
    @require_http_methods(["GET", "HEAD", "POST"])
    @csrf_protect
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not diseno_submarinos_autorizado(request.user):
            return render(request, "cota_cero_portal/administracion_denegada.html", status=403)
        return view(request, *args, **kwargs)
    return wrapped


def page(request, status=200, **context):
    return render(request, "cota_cero_portal/submarine_catalog.html", {
        "technical_admin": es_administrador_tecnico(request.user), **context,
    }, status=status)


def record(request, action, revision):
    audit(request.user, request.user, action, f"Modelo {revision.modelo.codigo}, versión {revision.numero}.")


@designer
@require_safe
def catalogue(request):
    versions = RevisionSubmarino.objects.filter(modelo_id=OuterRef("pk"))
    models = ModeloSubmarino.objects.annotate(
        published_version=Subquery(versions.filter(publicada_en__isnull=False).values("numero")[:1]),
        draft_version=Subquery(versions.filter(publicada_en__isnull=True).values("numero")[:1]),
    )
    search = request.GET.get("q", "").strip()[:80]
    if search:
        models = models.filter(codigo__icontains=search)
    return page(request, screen="catalogue", models=Paginator(models, 25).get_page(request.GET.get("page")), search=search)


@designer
def create_model(request):
    form = CreateModelForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                model = form.save()
                rev = RevisionSubmarino.objects.create(modelo=model, numero=1, nombre=form.cleaned_data["nombre"],
                    parametros=new_template_parameters(model.familia), actualizado_por=request.user)
                record(request, "catalogo_alta", rev)
            messages.success(request, "Borrador creado. Revisa los parámetros de plantilla antes de publicarlo.")
            return redirect("cota_cero_portal:catalogo_revision", codigo=model.codigo, numero=rev.numero)
        except IntegrityError:
            form.add_error("codigo", "El código ya está registrado.")
    return page(request, screen="create", form=form)


@designer
@require_safe
def model_detail(request, codigo):
    model = get_object_or_404(ModeloSubmarino, codigo=codigo)
    return page(request, screen="detail", model=model, versions=Paginator(model.versiones.all(), 25).get_page(request.GET.get("page")),
                draft=model.versiones.filter(publicada_en__isnull=True).first())


def locked_model(codigo):
    return get_object_or_404(ModeloSubmarino.objects.select_for_update(), codigo=codigo)


@designer
def new_revision(request, codigo):
    if request.method == "POST":
        form = NewRevisionForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                model = locked_model(codigo)
                draft = model.versiones.filter(publicada_en__isnull=True).first()
                if draft:
                    messages.info(request, "Ya existe un borrador de este modelo.")
                    return redirect("cota_cero_portal:catalogo_revision", codigo=codigo, numero=draft.numero)
                previous = model.versiones.filter(publicada_en__isnull=False).first()
                if previous is None:
                    raise Http404
                rev = RevisionSubmarino.objects.create(modelo=model, numero=previous.numero + 1,
                    nombre=previous.nombre, descripcion=previous.descripcion, parametros=previous.parametros,
                    actualizado_por=request.user)
                record(request, "catalogo_version", rev)
            return redirect("cota_cero_portal:catalogo_revision", codigo=codigo, numero=rev.numero)
    else:
        form = NewRevisionForm()
    model = get_object_or_404(ModeloSubmarino, codigo=codigo)
    return page(request, screen="new_version", model=model, form=form)



COVERAGE_LABELS = {
    "NOT_INSTALLED": "No instalado",
    "AGGREGATE": "Estado y recursos de grupo",
    "INDIVIDUAL_STATE": "Disponibilidad individual; recursos comunes",
    "DECLARED_ONLY": "Cantidad informativa",
    "UNSPECIFIED": "Sin especificar",
}
ORIGIN_LABELS = {"DECLARED": "Declarado", "INFERRED": "Inferido por compatibilidad",
                 "UNSPECIFIED": "Sin especificar"}
EQUIPMENT_LABELS = {"diesel": "Grupos diésel", "aip": "Unidades AIP", "nuclear": "Reactores",
                    "battery": "Grupos de baterías", "motor": "Motores", "shaft": "Ejes"}


def coverage_context(family, parameters, source):
    try:
        capabilities = catalogue_coverage(family, parameters)
    except ValidationError:
        return {"coverage_error": True, "coverage_source": source}
    return {"coverage_rows": [
        {"label": EQUIPMENT_LABELS[key], "count": item["count"],
         "coverage": COVERAGE_LABELS[item["coverage"]], "origin": ORIGIN_LABELS[item["origin"]]}
        for key, item in capabilities.items()
    ], "coverage_source": source}


def systems_context(family, parameters, source):
    try:
        # Validate all parameters before presenting a declaration.
        validate_parameters(family, parameters)
        declarations = system_declarations(parameters)
    except (ValidationError, ValueError):
        return {"systems_error": True, "systems_source": source}
    rows = []
    for key, item in declarations.items():
        state = ("Sin especificar" if item["installed"] is None else
                 "Función existente (inferida)" if item["origin"] == "INFERRED" else
                 "Instalado" if item["installed"] else "No instalado")
        rows.append({"label": SYSTEM_LABELS[key], "state": state})
    return {"systems_rows": rows, "systems_source": source,
            "systems_declared": "installed_systems" in parameters,
            "station_design": station_layout(parameters)}


def initial(rev):
    return {**rev.parametros, "nombre": rev.nombre, "descripcion": rev.descripcion, "edicion": rev.edicion}


@designer
def revision_detail(request, codigo, numero):
    with transaction.atomic():
        model = locked_model(codigo)
        rev = get_object_or_404(model.versiones, numero=numero)
        published = rev.publicada_en is not None
        try:
            schema = parameter_schema(rev.parametros)
            legacy = schema == 1
        except ValidationError:
            return page(request, 409, screen="conflict", model=model, conflict="Los parámetros guardados no tienen un formato admitido.")
        form = RevisionForm(request.POST if request.method == "POST" else None,
                            family=model.familia, initial=initial(rev), legacy_readonly=published and legacy, published=published)
        status = 200
        coverage = coverage_context(model.familia, rev.parametros, "Versión guardada")
        systems = systems_context(model.familia, rev.parametros, "Versión guardada")
        preview = False
        if request.method == "POST":
            if published:
                return page(request, 409, screen="conflict", model=model, conflict="Las versiones publicadas no se modifican. Crea un borrador nuevo.")
            if form.is_valid():
                if form.cleaned_data["edicion"] != rev.edicion:
                    form.add_error(None, "El borrador ha cambiado. Recarga antes de editar.")
                    status = 409
                elif request.POST.get("intent") == "preview":
                    coverage = coverage_context(model.familia, form.cleaned_data["parameters"], "Borrador sin guardar")
                    systems = systems_context(model.familia, form.cleaned_data["parameters"], "Borrador sin guardar")
                    preview = True
                else:
                    rev.nombre = form.cleaned_data["nombre"]
                    rev.descripcion = form.cleaned_data["descripcion"]
                    rev.parametros = form.cleaned_data["parameters"]
                    rev.edicion += 1
                    rev.actualizado_por = request.user
                    rev.save()
                    record(request, "catalogo_editar", rev)
                    messages.success(request, "Borrador validado y guardado.")
                    return redirect("cota_cero_portal:catalogo_revision", codigo=codigo, numero=numero)
        if published:
            for field in form.fields.values():
                field.disabled = True
        return page(request, status, screen="revision", model=model, rev=rev, form=form, published=published, legacy=legacy,
                    preview=preview, **coverage, **systems)


@designer
def publish(request, codigo, numero):
    with transaction.atomic():
        model = locked_model(codigo)
        rev = get_object_or_404(model.versiones, numero=numero)
        form = PublishForm(request.POST if request.method == "POST" else None, initial={"edicion": rev.edicion})
        if rev.publicada_en:
            return page(request, 409, screen="conflict", model=model, conflict="La versión ya está publicada.")
        try:
            schema = parameter_schema(rev.parametros)
        except ValidationError:
            return page(request, 409, screen="conflict", model=model, conflict="Los parámetros guardados no tienen un formato admitido.")
        if schema == 1:
            return page(request, 409, screen="conflict", model=model, conflict="Completa el reparto del pañol en el borrador y guárdalo antes de publicar.")
        status = 200
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["edicion"] != rev.edicion:
                form.add_error(None, "El borrador ha cambiado. Recarga y revisa sus datos.")
                status = 409
            else:
                try:
                    catalogue_coverage(model.familia, rev.parametros)
                except ValidationError as error:
                    form.add_error(None, error)
                else:
                    rev.publicada_en = timezone.now()
                    rev.publicada_por = request.user
                    rev.save(update_fields=["publicada_en", "publicada_por"])
                    record(request, "catalogo_publicar", rev)
                    messages.success(request, "Versión publicada. Estará disponible para nuevas partidas si el motor confirma su compatibilidad.")
                    return redirect("cota_cero_portal:catalogo_revision", codigo=codigo, numero=numero)
        return page(request, status, screen="publish", model=model, rev=rev, form=form,
                    **coverage_context(model.familia, rev.parametros, "Versión guardada"))


@designer
@require_safe
def download(request, codigo, numero):
    rev = get_object_or_404(RevisionSubmarino.objects.select_related("modelo"),
        modelo__codigo=codigo, numero=numero, publicada_en__isnull=False)
    try:
        document = export_document(rev)
    except ValidationError:
        return page(request, 409, screen="conflict", model=rev.modelo, conflict="La versión publicada no supera la validación del formato.")
    response = JsonResponse(document, json_dumps_params={"ensure_ascii": False, "allow_nan": False, "indent": 2})
    response["Content-Disposition"] = f'attachment; filename="{rev.modelo.codigo}_v{numero}.json"'
    return response
