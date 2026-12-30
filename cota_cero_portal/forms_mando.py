from django import forms
from django.contrib.auth import get_user_model

from .command_bulletins import authorized_recipients, valid_text


class ComunicadoForm(forms.Form):
    identificador = forms.UUIDField(widget=forms.HiddenInput)
    prioridad = forms.ChoiceField(choices=[("NORMAL", "Normal"),
                                            ("PRIORITY", "Prioritario"),
                                            ("URGENT", "Urgente")])
    asunto = forms.CharField(max_length=120)
    texto = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows": 6}))
    todos = forms.BooleanField(required=False, label="Toda la flota autorizada")
    destinatarios = forms.ModelMultipleChoiceField(queryset=get_user_model().objects.none(),
        required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["destinatarios"].queryset = get_user_model().objects.filter(
            pk__in=authorized_recipients().values("usuario_id")).select_related(
                "registro_submarino_cota_cero").order_by(get_user_model().USERNAME_FIELD)
        def label(user):
            registro = getattr(user, "registro_submarino_cota_cero", None)
            return f"{registro.numeral} · {user.get_username()}" if registro else user.get_username()
        self.fields["destinatarios"].label_from_instance = label

    def clean(self):
        data = super().clean()
        if data.get("todos") and data.get("destinatarios"):
            raise forms.ValidationError("Elige toda la flota o destinatarios individuales, no ambos.")
        if not data.get("todos") and not data.get("destinatarios"):
            raise forms.ValidationError("Selecciona destinatarios.")
        if "asunto" in data and not valid_text(data["asunto"], 120):
            self.add_error("asunto", "Asunto inválido.")
        if "texto" in data:
            data["texto"] = data["texto"].replace("\r\n", "\n").replace("\r", "\n")
            if not valid_text(data["texto"], 4000, True):
                self.add_error("texto", "Texto inválido.")
        return data
