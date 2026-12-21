"""Claves con las que KronIAM firma: RSA de 3072 bits, para RS256.

Están en la base, cifradas con la clave maestra: así todos los procesos ven la misma, rotar
no exige reiniciar y la copia ya las incluye. El estado de cada una sale de la fecha desde
la que firma, sin nada que ejecutar a su hora.
"""

from datetime import timedelta
from functools import lru_cache
from itertools import pairwise

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from jwcrypto import jwk

from core import keys
from core.config import ConfigurationError
from core.crypto import Keyring
from core.models import SigningKey

BITS = 3072
# Cuánto puede guardar una aplicación las claves públicas.
MAX_AGE = timedelta(hours=1)
# Una clave nueva se publica antes de firmar: para entonces ya la conocen todas.
LEAD = timedelta(hours=2)
# La anterior sigue publicada hasta mucho después de caducar lo último que firmó.
RETAIN = timedelta(hours=1)


class RotationPendingError(Exception):
    def __init__(self) -> None:
        super().__init__("Ya hay una clave nueva esperando su hora.")


def active() -> jwk.JWK:
    """La clave que firma ahora. La primera vez la crea."""
    row = SigningKey.objects.filter(signs_from__lte=timezone.now()).order_by("-signs_from").first()
    # Si dos procesos crean cada uno la suya, ambas se publican y firma la última.
    return _open(row or _create())


def published() -> list[tuple[SigningKey, jwk.JWK]]:
    """Las que alguien puede necesitar para comprobar una firma, la más antigua primero."""
    active()
    rows = list(SigningKey.objects.order_by("signs_from"))
    limit = timezone.now() - RETAIN
    current = [row for row, successor in pairwise(rows) if successor.signs_from > limit]
    return [(row, _open(row)) for row in [*current, rows[-1]]]


@transaction.atomic
def rotate(*, compromised: bool = False) -> SigningKey:
    """Crea la clave siguiente y borra las que ya nadie necesita.

    Con ``compromised`` firma desde ahora y las anteriores dejan de valer en el acto.
    """
    if compromised:
        SigningKey.objects.all().delete()
        return _create()
    kept = [row.pk for row, _ in published()]
    SigningKey.objects.exclude(pk__in=kept).delete()
    if SigningKey.objects.filter(signs_from__gt=timezone.now()).exists():
        raise RotationPendingError
    return _create(LEAD)


def _create(lead: timedelta = timedelta()) -> SigningKey:
    key = jwk.JWK.generate(kty="RSA", size=BITS)
    kid = key.thumbprint()
    return SigningKey.objects.create(
        kid=kid,
        private_key=_master().encrypt(key.export(), context=_context(kid)),
        signs_from=timezone.now() + lead,
    )


def _open(row: SigningKey) -> jwk.JWK:
    return _decrypt(row.kid, row.private_key)


@lru_cache(maxsize=8)
def _decrypt(kid: str, value: str) -> jwk.JWK:
    """En memoria porque abrir una clave RSA es lento."""
    return jwk.JWK.from_json(_master().decrypt(value, context=_context(kid)))


def _master() -> Keyring:
    if settings.KRONIAM_KEYS is None:
        raise ConfigurationError([keys.MISSING])
    return settings.KRONIAM_KEYS.master


def _context(kid: str) -> str:
    return f"core.signing_key:{kid}"
