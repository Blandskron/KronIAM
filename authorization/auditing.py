"""Consulta de la auditoría, para la consola y la API."""

from datetime import datetime
from uuid import UUID

from accounts.models import User
from audit.models import AuditEvent, AuditEventQuerySet
from authorization.catalog import Permission
from authorization.services import require


def events(
    actor: User,
    *,
    actor_id: UUID | None = None,
    actor_client: str = "",
    responsible_id: UUID | None = None,
    subject_id: UUID | None = None,
    action: str = "",
    outcome: str = "",
    since: datetime | None = None,
    until: datetime | None = None,
) -> AuditEventQuerySet:
    """Hechos de toda la instancia, del más reciente al más antiguo, ambas fechas incluidas."""
    require(actor, Permission.AUDIT_READ)
    criteria = {
        "actor_id": actor_id,
        "actor_client": actor_client,
        "responsible_id": responsible_id,
        "subject_id": subject_id,
        "action": action,
        "outcome": outcome,
        "created_at__gte": since,
        "created_at__lte": until,
    }
    # El identificador es un UUIDv7: ordena por fecha y no deja empates al paginar.
    return AuditEvent.objects.filter(**{k: v for k, v in criteria.items() if v}).order_by("-id")
