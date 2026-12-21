"""Cifrado autenticado de los secretos que se guardan en la base.

AES-256-GCM de ``cryptography``. El valor lleva el identificador de su clave, y
queda ligado a un contexto: copiado a otro campo, no se descifra.
"""

import base64
import binascii
import hashlib
import secrets
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
VERSION = "v1"


class DecryptionError(Exception):
    """El valor no se puede descifrar: está alterado o falta su clave."""


@dataclass(frozen=True)
class Key:
    material: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if len(self.material) != KEY_BYTES:
            raise ValueError(f"La clave debe tener {KEY_BYTES} bytes.")

    @property
    def id(self) -> str:
        """Identificador público. No revela la clave, que es aleatoria de 256 bits."""
        return hashlib.sha256(b"kroniam-key-id:" + self.material).hexdigest()[:16]

    @classmethod
    def generate(cls) -> Key:
        return cls(secrets.token_bytes(KEY_BYTES))

    @classmethod
    def decode(cls, text: str) -> Key:
        return cls(base64.b64decode(text, validate=True))

    def encode(self) -> str:
        return base64.b64encode(self.material).decode("ascii")


@dataclass(frozen=True)
class Keyring:
    """La primera clave cifra; todas descifran."""

    keys: tuple[Key, ...]

    def __post_init__(self) -> None:
        if not self.keys:
            raise ValueError("Hace falta al menos una clave.")

    def encrypt(self, text: str, *, context: str) -> str:
        key = self.keys[0]
        nonce = secrets.token_bytes(NONCE_BYTES)
        sealed = AESGCM(key.material).encrypt(nonce, text.encode(), _bound(key.id, context))
        payload = base64.urlsafe_b64encode(nonce + sealed).decode("ascii")
        return f"{VERSION}.{key.id}.{payload}"

    def decrypt(self, value: str, *, context: str) -> str:
        version, _, rest = value.partition(".")
        key_id, _, payload = rest.partition(".")
        if version != VERSION or not payload:
            raise DecryptionError("El valor no tiene el formato esperado.")
        key = next((k for k in self.keys if k.id == key_id), None)
        if key is None:
            raise DecryptionError("Falta la clave con la que se cifró el valor.")
        try:
            data = base64.b64decode(payload, altchars=b"-_", validate=True)
            if base64.urlsafe_b64encode(data).decode("ascii") != payload:
                raise ValueError  # base64 con bits sobrantes: solo vale una forma
            nonce, sealed = data[:NONCE_BYTES], data[NONCE_BYTES:]
            return AESGCM(key.material).decrypt(nonce, sealed, _bound(key_id, context)).decode()
        except binascii.Error, InvalidTag, ValueError:
            raise DecryptionError("El valor está alterado o es de otro contexto.") from None

    def needs_rotation(self, value: str) -> bool:
        """Indica si ``value`` no está cifrado con la clave activa."""
        return not value.startswith(f"{VERSION}.{self.keys[0].id}.")


def _bound(key_id: str, context: str) -> bytes:
    return f"{VERSION}.{key_id}.{context}".encode()
