from django.core.exceptions import ValidationError
from django.core.validators import validate_email


def normalize_email(value: str) -> str:
    """Forma única de un correo: sin espacios alrededor y en minúsculas.

    Solo se admite ASCII. Así ambos motores comparan igual y no se confunden
    letras parecidas de otros alfabetos.
    """
    email = value.strip()
    if not email.isascii():
        raise ValidationError("El correo solo admite caracteres ASCII.", code="email_not_ascii")
    email = email.lower()
    validate_email(email)
    return email
