"""Archivos cifrados con una contraseña, para sacar datos del servidor.

Argon2id deriva una clave por archivo y AES-256-GCM lo cifra y autentica entero, sin
cargarlo en memoria. Formato: cabecera, sal, nonce, contenido cifrado y etiqueta.
Los parámetros son fijos por versión: no se obedece a un archivo sin autenticar.
"""

import secrets
from typing import IO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher
from cryptography.hazmat.primitives.ciphers.algorithms import AES
from cryptography.hazmat.primitives.ciphers.modes import GCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

MAGIC = b"KRONIAM-SEALED-1\n"
SALT_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
HEADER_BYTES = len(MAGIC) + SALT_BYTES + NONCE_BYTES
CHUNK = 1024 * 1024


class SealError(Exception):
    """El archivo no se puede abrir."""


def _derive(password: str, salt: bytes) -> bytes:
    # Segunda recomendación de RFC 9106: 64 MiB y 3 pasadas.
    kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=64 * 1024)
    return kdf.derive(password.encode())


class Writer:
    """Cifra lo que se escribe. Sin ``finish`` el archivo no es válido."""

    def __init__(self, file: IO[bytes], password: str) -> None:
        salt, nonce = secrets.token_bytes(SALT_BYTES), secrets.token_bytes(NONCE_BYTES)
        header = MAGIC + salt + nonce
        self._file = file
        self._encryptor = Cipher(AES(_derive(password, salt)), GCM(nonce)).encryptor()
        self._encryptor.authenticate_additional_data(header)
        file.write(header)

    def write(self, data: bytes) -> int:
        self._file.write(self._encryptor.update(data))
        return len(data)

    def finish(self) -> None:
        self._file.write(self._encryptor.finalize())
        self._file.write(self._encryptor.tag)


class Reader:
    """Descifra un archivo. Antes de entregar nada lo recorre entero y lo autentica."""

    def __init__(self, file: IO[bytes], password: str) -> None:
        self._file = file
        size = file.seek(0, 2)
        file.seek(0)
        self._header = file.read(HEADER_BYTES)
        if not self._header.startswith(MAGIC) or size < HEADER_BYTES + TAG_BYTES:
            raise SealError("El archivo no es una copia de KronIAM que esta versión entienda.")
        self._end = size - TAG_BYTES
        file.seek(self._end)
        self._tag = file.read(TAG_BYTES)
        self._key = _derive(password, self._header[len(MAGIC) : len(MAGIC) + SALT_BYTES])
        self._start()
        self.finish()
        self._start()

    def _start(self) -> None:
        nonce = self._header[-NONCE_BYTES:]
        self._decryptor = Cipher(AES(self._key), GCM(nonce, self._tag)).decryptor()
        self._decryptor.authenticate_additional_data(self._header)
        self._file.seek(HEADER_BYTES)

    def read(self, size: int) -> bytes:
        return self._decryptor.update(self._file.read(min(size, self._end - self._file.tell())))

    def finish(self) -> None:
        """Lee lo que quede y vuelve a comprobar la etiqueta."""
        while self.read(CHUNK):
            pass
        try:
            self._decryptor.finalize()
        except InvalidTag:
            raise SealError("La contraseña no es correcta o la copia está alterada.") from None
