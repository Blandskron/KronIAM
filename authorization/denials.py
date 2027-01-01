"""Accesos denegados: quedan en la auditoría, sin que insistir la llene.

Se anotan en la puerta de la consola o de la API, cuando ya no hay ninguna transacción: lo que
un servicio escribiera al rechazar algo se desharía con lo demás.
"""

from datetime import timedelta
from uuid import UUID

from django.db import transaction

from audit.services import ANONYMOUS, Outcome, record
from authorization.actors import Who, by
from authorization.catalog import Permission
from core import limits
from organizations.models import Organization

ONCE = limits.Limit("access-denied", 1, timedelta(hours=1))


def note(
    who: Who | UUID,
    permission: Permission,
    organization: Organization | None = None,
    *,
    beyond_role: bool = False,
) -> None:
    """Una vez por hora para cada quien, permiso y organización.

    ``who`` es quien llama o, si solo se sabe eso, el identificador de su aplicación.
    ``beyond_role`` es de quien tiene el permiso, pero quiso dar o quitar más de lo que su
    propio rol alcanza.
    """
    application = who if isinstance(who, UUID) else None
    actor = ANONYMOUS if isinstance(who, UUID) else by(who)
    place = organization.pk if organization else None
    name = application or actor.id or actor.client
    subject = f"{name} {permission} {place} {beyond_role}"
    if not limits.attempt(ONCE, subject).allowed:
        return
    with transaction.atomic():
        record(
            "access.denied",
            actor=actor,
            outcome=Outcome.DENIED,
            target=("application", application) if application else None,
            organization_id=place,
            metadata={"permission": permission} | ({"beyond_role": True} if beyond_role else {}),
        )
