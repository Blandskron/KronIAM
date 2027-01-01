"""Límite de intentos por ventana fija, compartido por todos los procesos.

La comprobación y el incremento son una sola sentencia ``UPDATE``: funciona igual en
SQLite y PostgreSQL, sin Redis ni bloqueos propios de un motor (ADR-11).

Se gasta un intento **antes** de comprobar el secreto. Contar después dejaría pasar
de más con peticiones simultáneas. Si el intento acierta, ``reset`` limpia la cuenta.
"""

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Case, F, Q, Value, When
from django.utils import timezone
from django.utils.crypto import salted_hmac

from core.models import AttemptCounter


@dataclass(frozen=True)
class Limit:
    name: str
    attempts: int
    window: timedelta

    def __post_init__(self) -> None:
        if self.attempts < 1 or self.window <= timedelta():
            raise ValueError("Un límite necesita al menos un intento y una ventana positiva.")


@dataclass(frozen=True)
class Decision:
    allowed: bool
    # Segundos hasta poder reintentar; 0 si se permite.
    retry_after: int = 0


def attempt(limit: Limit, subject: str) -> Decision:
    """Gasta un intento de ``subject``, si le queda alguno.

    ``subject`` debe llegar normalizado. No se puede llamar dentro de otra transacción:
    al revertirse, el intento dejaría de contar.
    """
    key = _key(limit, subject)
    now = timezone.now()
    with transaction.atomic(durable=True):
        if _consume(key, limit, now):
            return Decision(allowed=True)
        # O no existe, o está agotado. Si otro proceso la crea antes, se respeta la suya.
        AttemptCounter.objects.bulk_create(
            [AttemptCounter(key=key, count=0, expires_at=now + limit.window)],
            ignore_conflicts=True,
        )
        if _consume(key, limit, now):
            return Decision(allowed=True)
        # Puede faltar: quien acertó a la vez acaba de llamar a ``reset``. Se niega igual, y
        # al reintentar ya encuentra la cuenta limpia.
        found = AttemptCounter.objects.filter(key=key).values_list("expires_at", flat=True)
        expires_at = found.first() or now
    # Con la hora actual: ``now`` pudo quedar atrás esperando turno para escribir.
    remaining = expires_at - timezone.now()
    return Decision(allowed=False, retry_after=max(1, math.ceil(remaining.total_seconds())))


def reset(limit: Limit, subject: str) -> None:
    """Olvida los intentos de ``subject``. Puede ir en la transacción de la operación."""
    AttemptCounter.objects.filter(key=_key(limit, subject)).delete()


def purge() -> int:
    """Borra las ventanas terminadas y devuelve cuántas había."""
    return AttemptCounter.objects.filter(expires_at__lte=timezone.now()).delete()[0]


def _consume(key: str, limit: Limit, now: datetime) -> bool:
    expired = Q(expires_at__lte=now)
    return bool(
        AttemptCounter.objects.filter(expired | Q(count__lt=limit.attempts), key=key).update(
            count=Case(When(expired, then=Value(1)), default=F("count") + 1),
            expires_at=Case(When(expired, then=Value(now + limit.window)), default=F("expires_at")),
        )
    )


def _key(limit: Limit, subject: str) -> str:
    # JSON separa ambos textos sin ambigüedad. Rotar SECRET_KEY reinicia las cuentas.
    value = json.dumps([limit.name, subject])
    return salted_hmac("core.limits", value, algorithm="sha256").hexdigest()
