from django import forms

from core.forms import KronForm


class AnswerForm(KronForm):
    """Lo que responde el dispositivo. Lo escribe ``passkey.js``."""

    credential = forms.CharField(
        max_length=20_000,
        widget=forms.HiddenInput,
        error_messages={
            "required": "Tu navegador no admite passkeys, o tiene desactivado JavaScript."
        },
    )


class NewPasskeyForm(AnswerForm):
    name = forms.CharField(
        label="Nombre",
        max_length=60,
        help_text="Para reconocerla, por ejemplo «Portátil».",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
