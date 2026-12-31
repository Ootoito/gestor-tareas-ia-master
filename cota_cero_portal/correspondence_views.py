"""Mando-only mailbox and contextual replies; no player account controls."""
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe
from django.views.decorators.vary import vary_on_cookie

from .services import mando_autorizado
from .models import MensajeComandante
from .correspondence import reply


class ReplyForm(forms.Form):
    prioridad = forms.ChoiceField(choices=[("NORMAL","Normal"),("PRIORITY","Prioritario"),("URGENT","Urgente")])
    texto = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows":6}), label="Respuesta")


def denied(request):
    return render(request,"cota_cero_portal/mando_denegado.html",status=403)


@never_cache
@vary_on_cookie
@require_safe
@login_required(login_url="cota_cero_portal:login")
def inbox(request):
    if not mando_autorizado(request.user):
        return denied(request)
    rows = MensajeComandante.objects.select_related("usuario","respuesta")
    only = request.GET.get("estado")
    if only == "sin-leer":
        rows = rows.filter(leido_en__isnull=True)
    elif only == "sin-respuesta":
        rows = rows.filter(respuesta__isnull=True)
    page = Paginator(rows,20).get_page(request.GET.get("page"))
    return render(request,"cota_cero_portal/correspondencia_mando.html",{"page":page,"estado":only or ""})


@never_cache
@vary_on_cookie
@require_http_methods(["GET","HEAD","POST"])
@login_required(login_url="cota_cero_portal:login")
@csrf_protect
def detail(request, mensaje_id):
    if not mando_autorizado(request.user):
        return denied(request)
    message = get_object_or_404(MensajeComandante.objects.select_related("usuario","respuesta"),pk=mensaje_id)
    form = ReplyForm(initial={"prioridad":"NORMAL"})
    if request.method == "POST":
        action = request.POST.get("accion")
        if action == "leer":
            MensajeComandante.objects.filter(pk=mensaje_id,leido_en__isnull=True).update(leido_en=timezone.now())
            return redirect("cota_cero_portal:mensaje_comandante",mensaje_id=mensaje_id)
        if action != "responder":
            raise Http404
        form = ReplyForm(request.POST)
        if form.is_valid():
            try:
                reply(actor=request.user,message_id=mensaje_id,priority=form.cleaned_data["prioridad"],
                      body=form.cleaned_data["texto"].replace("\r\n","\n").replace("\r","\n"))
            except PermissionError:
                return denied(request)
            except ValueError as exc:
                form.add_error(None,str(exc))
            except LookupError:
                raise Http404
            else:
                return redirect("cota_cero_portal:mensaje_comandante",mensaje_id=mensaje_id)
    return render(request,"cota_cero_portal/mensaje_comandante.html",{"mensaje":message,"form":form},
                  status=400 if request.method=="POST" else 200)
