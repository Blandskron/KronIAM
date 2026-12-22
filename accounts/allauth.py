"""Lo que allauth pregunta a KronIAM. Solo se usan sus piezas, nunca sus páginas (ADR-06)."""

from io import BytesIO

import qrcode
from allauth.mfa.adapter import DefaultMFAAdapter
from django.conf import settings
from qrcode.image.svg import SvgPathFillImage

from core import keys
from core.config import ConfigurationError
from core.crypto import Keyring

# allauth no dice de quién es cada secreto: el contexto es el mismo para todas las personas.
CONTEXT = "accounts.second_factor"


class SecondFactorAdapter(DefaultMFAAdapter):  # type: ignore[misc]
    def encrypt(self, text: str) -> str:
        return _master().encrypt(text, context=CONTEXT)

    def decrypt(self, encrypted_text: str) -> str:
        return _master().decrypt(encrypted_text, context=CONTEXT)

    def get_totp_issuer(self) -> str:
        """Nunca el host de la petición."""
        return "KronIAM"

    def build_totp_svg(self, url: str) -> str:
        """Con fondo blanco: sin él, el tema oscuro lo deja ilegible."""
        output = BytesIO()
        qrcode.make(url, image_factory=SvgPathFillImage).save(output)
        return output.getvalue().decode()


def _master() -> Keyring:
    if settings.KRONIAM_KEYS is None:
        raise ConfigurationError([keys.MISSING])
    master: Keyring = settings.KRONIAM_KEYS.master
    return master
