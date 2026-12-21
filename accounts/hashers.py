from threading import BoundedSemaphore
from typing import Any

from django.contrib.auth.hashers import Argon2PasswordHasher

# Cada cálculo ocupa unos 100 MiB. Sin tope, un hilo por petición agotaría la memoria.
MAX_CONCURRENT = 2
_slots = BoundedSemaphore(MAX_CONCURRENT)


class BoundedArgon2Hasher(Argon2PasswordHasher):
    """Argon2id de Django con un máximo de cálculos simultáneos por proceso."""

    def encode(self, *args: Any, **kwargs: Any) -> str:
        with _slots:
            return super().encode(*args, **kwargs)

    def verify(self, *args: Any, **kwargs: Any) -> bool:
        with _slots:
            return super().verify(*args, **kwargs)
