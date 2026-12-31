from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm, SetPasswordForm


User = get_user_model()


class NewPlayerForm(UserCreationForm):
    exclusiva = forms.BooleanField(label="Confirmo que esta cuenta se crea exclusivamente para COTA CERO")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name")
        labels = {"username": "Usuario", "first_name": "Nombre", "last_name": "Apellidos"}


class LinkPlayerForm(forms.Form):
    username = forms.CharField(label="Nombre de usuario exacto de TaskPilot AI", max_length=150)
    confirmar = forms.BooleanField(label="Confirmo la vinculación; no se cambiarán las credenciales ni permisos de esta cuenta")


class EditPlayerForm(forms.ModelForm):
    confirmar = forms.BooleanField(label="Confirmo el cambio de esta cuenta exclusiva")

    class Meta:
        model = User
        fields = ("first_name", "last_name", "is_active")
        labels = {"first_name": "Nombre", "last_name": "Apellidos", "is_active": "Cuenta activa"}
        help_texts = {"is_active": "Desactivar impide iniciar sesión en TaskPilot AI y deshabilita su acceso a COTA CERO. No libera la plaza ni elimina guardados."}


class ResetPlayerForm(SetPasswordForm):
    confirmar = forms.BooleanField(label="Confirmo el restablecimiento de contraseña de esta cuenta exclusiva")


class SlotForm(forms.Form):
    plaza = forms.TypedChoiceField(label="Plaza solicitada", coerce=int)
    anterior = forms.IntegerField(widget=forms.HiddenInput, min_value=0, max_value=5)
    confirmar = forms.BooleanField(label="Confirmo el cambio de plaza")

    def __init__(self, *args, slots, current, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plaza"].choices = [(0, "Sin plaza (revocar acceso de jugador)")] + [
            (slot.numero, "Plaza %s%s" % (slot.numero, " (actual)" if slot.numero == current else ""))
            for slot in slots if slot.usuario_id is None or slot.numero == current
        ]
