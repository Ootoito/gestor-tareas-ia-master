from django import forms

from .models import RegistroSubmarino


class RoleForm(forms.Form):
    activo = forms.BooleanField(required=False, label="Permiso habilitado")
    anterior = forms.BooleanField(required=False, widget=forms.HiddenInput)
    confirmar = forms.BooleanField(label="Confirmo el cambio de permiso")


class FleetForm(forms.ModelForm):
    revision = forms.CharField(widget=forms.HiddenInput, max_length=80)
    confirmar = forms.BooleanField(label="Confirmo el registro declarado de flota")

    class Meta:
        model = RegistroSubmarino
        fields = ("numeral", "modelo")
        labels = {"numeral": "Numeral declarado", "modelo": "Modelo declarado"}


class MotorForm(forms.Form):
    accion = forms.ChoiceField(label="Acción solicitada")
    usuario_id = forms.IntegerField(widget=forms.HiddenInput, min_value=1)
    revision = forms.CharField(widget=forms.HiddenInput, max_length=80)
    confirmar = forms.BooleanField(label="Confirmo la solicitud al gestor de instancias")

    def __init__(self, *args, desired, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["accion"].choices = (
            [("stop", "Detener motor"), ("restart", "Reiniciar motor")] if desired
            else [("start", "Arrancar motor")]
        )
