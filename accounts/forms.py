from typing import Any

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from accounts.emails import normalize_email
from accounts.models import User
from core.forms import KronForm

PASSWORD_HELP = "Al menos 15 caracteres. Una frase larga es mejor que símbolos sueltos."  # noqa: S105


class EmailField(forms.EmailField):
    def clean(self, value: Any) -> str:
        email = super().clean(value)
        # Vacío solo llega aquí si el campo es opcional.
        return normalize_email(email) if email else ""


class LoginForm(KronForm):
    email = EmailField(
        label="Correo",
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    password = forms.CharField(
        label="Contraseña",
        strip=False,
        max_length=1024,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class CodeForm(KronForm):
    """Un código de un solo uso, con los espacios que sean."""

    code = forms.CharField(
        label="Código",
        max_length=20,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "autofocus": True}
        ),
    )


class NewPasswordForm(KronForm):
    """Contraseña nueva, escrita dos veces y validada para ``user``."""

    password = forms.CharField(
        label="Contraseña",
        strip=False,
        max_length=1024,
        help_text=PASSWORD_HELP,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password_again = forms.CharField(
        label="Repite la contraseña",
        strip=False,
        max_length=1024,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args: Any, user: User | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.user = user

    def get_user(self) -> User | None:
        """Persona cuyos datos no puede repetir la contraseña."""
        return self.user

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        password, again = data.get("password"), data.get("password_again")
        if password and again and password != again:
            self.add_error("password_again", "Las contraseñas no coinciden.")
        elif password:
            try:
                validate_password(password, self.get_user())
            except ValidationError as error:
                self.add_error("password", error)
        return data
