"""Accesos denegados: quedan en la auditoría, sin que insistir la llene.

Se anotan en la puerta de la consola o de la API, cuando ya no hay ninguna transacción: lo que
un servicio escribiera al rechazar algo se desharía con lo demás.
"""

from datetime import timedelta
from uuid import UUID

from django.db import transaction

from accounts.models import User
from audit.services import ANONYMOUS, Actor, Outcome, record
from authorization.catalog import Permission
from core import limits
from organizations.models import Organization

ONCE = limits.Limit("access-denied", 1, timedelta(hours=1))


def note(
    who: User | UUID,
    permission: Permission,
    organization: Organization | None = None,
    *,
    beyond_role: bool = False,
) -> None:
    """Una vez por hora para cada quien, permiso y organización.

    ``who`` es una persona o el identificador de una aplicación. ``beyond_role`` es de quien
    tiene el permiso, pero quiso dar o quitar más de lo que su propio rol alcanza.
    """
    person = who if isinstance(who, User) else None
    place = organization.pk if organization else None
    subject = f"{person.pk if person else who} {permission} {place} {beyond_role}"
    if not limits.attempt(ONCE, subject).allowed:
        return
    with transaction.atomic():
        record(
            "access.denied",
            actor=Actor.user(person.pk) if person else ANONYMOUS,
            outcome=Outcome.DENIED,
            target=None if person else ("application", who),
            organization_id=place,
            metadata={"permission": permission} | ({"beyond_role": True} if beyond_role else {}),
        )
