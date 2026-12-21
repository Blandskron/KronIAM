"""Limpieza periódica. La programa el operador con ``kroniam maintenance run``."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone
from oauth2_provider.models import AccessToken, IDToken, get_grant_model

from accounts.models import PasswordLink
from audit.models import AuditEvent
from audit.services import CLI, record
from core import limits


@dataclass(frozen=True)
class Summary:
    sessions: int
    links: int
    # La auditoría oculta lo que se llame «token».
    issued: int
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
    issued = _purge_issued(now)
    attempts = limits.purge()
    with transaction.atomic():
        retention = timedelta(days=settings.KRONIAM.audit_retention_days)
        events = AuditEvent.objects.purge(now - retention)
        summary = Summary(sessions, links, issued, attempts, events)
        record("maintenance.completed", actor=CLI, metadata=asdict(summary))
    return summary


def _purge_issued(now: datetime) -> int:
    """Códigos y tokens caducados de las aplicaciones, salvo los que otro todavía usa."""
    deleted = 0
    for expired in (
        get_grant_model().objects.filter(expires__lte=now),
        AccessToken.objects.filter(expires__lte=now, refresh_token__isnull=True),
        IDToken.objects.filter(expires__lte=now, access_token__isnull=True),
    ):
        count = expired.count()
        expired.delete()
        deleted += count
    return deleted
