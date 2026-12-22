from typing import Any

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from accounts.forms import EmailField, NewPasswordForm
from accounts.models import User
from core.config import LOCAL_HOSTS, parse_public_url
from core.forms import UnrepeatedInput
from installation.services import Owner


class SetupForm(NewPasswordForm):
    code = forms.CharField(
        label="Código de instalación",
        max_length=200,
        widget=UnrepeatedInput(
            attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false"}
        ),
    )
    name = forms.CharField(
        label="Nombre",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    email = EmailField(label="Correo", widget=forms.EmailInput(attrs={"autocomplete": "username"}))
    public_url = forms.CharField(
        label="Dirección de KronIAM",
        max_length=255,
        help_text="La que escribirán las personas y las aplicaciones. "
        "Cambiarla después obliga a actualizar cada aplicación conectada.",
        widget=forms.URLInput(attrs={"autocomplete": "off"}),
    )
    confirm_url = forms.BooleanField(
        label="Confirmo que esta es la dirección correcta",
        error_messages={"required": "Confirma la dirección para continuar."},
    )

    field_order = ("code", "name", "email", "password", "password_again", "public_url")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        linked = self.initial.get("code")
        if linked and self.data.get("code", linked) == linked:
            # Viene en el enlace: quien lo abrió ya lo tiene, y no hay que escribirlo otra vez.
            self.fields["code"].widget = forms.TextInput(attrs=self.fields["code"].widget.attrs)
        if url := settings.KRONIAM.public_url:
            # La fija el despliegue: no hay nada que preguntar.
            self.initial["public_url"] = url
            self.fields["public_url"].disabled = True
            self.fields["public_url"].widget = forms.HiddenInput()
            del self.fields["confirm_url"]

    def clean_public_url(self) -> str:
        value: str = self.cleaned_data["public_url"]
        if settings.KRONIAM.public_url:
            return value
        try:
            url, host = parse_public_url(value)
        except ValueError:
            url, host = None, None
        if url is None:
            raise ValidationError(
                "Escribe solo el esquema, el host y el puerto, como http://localhost:8080."
            )
        if host not in LOCAL_HOSTS or not url.startswith("http://"):
            # Los hosts admitidos y la protección de las cookies se fijan al arrancar.
            raise ValidationError(
                "Para usar HTTPS u otro nombre, define KRONIAM_PUBLIC_URL en el despliegue, "
                "reinicia y vuelve a esta página."
            )
        return url

    def get_user(self) -> User:
        return User(
            email=self.cleaned_data.get("email", ""),
            display_name=self.cleaned_data.get("name", ""),
        )

    def owner(self) -> Owner:
        data = self.cleaned_data
        return Owner(data["email"], data["password"], data["name"])
