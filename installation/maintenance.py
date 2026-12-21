"""Limpieza periódica. La programa el operador con ``kroniam maintenance run``."""

from dataclasses import asdict, dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone

from accounts.models import PasswordLink
from audit.models import AuditEvent
from audit.services import CLI, record
from core import limits


@dataclass(frozen=True)
class Summary:
    sessions: int
    links: int
    attempts: int
    events: int


def run() -> Summary:
    """Borra lo caducado y los hechos que superan el plazo de conservación.

    Se puede repetir y ejecutar con el servidor en marcha.
    """
    now = timezone.now()
    # Lo caducado ya no servía: cada limpieza va por su cuenta y bloquea lo mínimo.
    expired = Session.objects.filter(expire_date__lte=now)
    sessions = expired.count()
    expired.delete()
    links = PasswordLink.objects.filter(expires_at__lte=now).delete()[0]
    attempts = limits.purge()
    with transaction.atomic():
        retention = timedelta(days=settings.KRONIAM.audit_retention_days)
        events = AuditEvent.objects.purge(now - retention)
        summary = Summary(sessions, links, attempts, events)
        record("maintenance.completed", actor=CLI, metadata=asdict(summary))
    return summary
