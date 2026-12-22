"""Limpieza periódica. La programa el operador con ``kroniam maintenance run``."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from oauth2_provider.models import AccessToken, IDToken, RefreshToken, get_grant_model
from oauth2_provider.settings import oauth2_settings

from accounts.models import EXPIRING
from audit.models import AuditEvent
from audit.services import CLI, record
from core import limits
from organizations.models import Invitation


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
    links = sum(
        model._default_manager.filter(expires_at__lte=now).delete()[0] for model in EXPIRING
    )
    links += Invitation.objects.across_organizations().filter(expires_at__lte=now).delete()[0]
    issued = _purge_issued(now)
    attempts = limits.purge()
    with transaction.atomic():
        retention = timedelta(days=settings.KRONIAM.audit_retention_days)
        events = AuditEvent.objects.purge(now - retention)
        summary = Summary(sessions, links, issued, attempts, events)
        record("maintenance.completed", actor=CLI, metadata=asdict(summary))
    return summary


def _purge_issued(now: datetime) -> int:
    """Códigos y tokens caducados de las aplicaciones, salvo los que otro todavía usa.

    Una renovación revocada se guarda lo que habría durado: si alguien la presenta, se
    reconoce y se revoca su familia.
    """
    deleted = 0
    lifetime = timedelta(seconds=oauth2_settings.REFRESH_TOKEN_EXPIRE_SECONDS)
    for expired in (
        get_grant_model().objects.filter(expires__lte=now),
        RefreshToken.objects.filter(
            Q(revoked__lte=now - lifetime)
            | Q(revoked__isnull=True, access_token__isnull=True)
            | Q(revoked__isnull=True, access_token__expires__lte=now - lifetime)
        ),
        AccessToken.objects.filter(expires__lte=now, refresh_token__isnull=True),
        IDToken.objects.filter(expires__lte=now, access_token__isnull=True),
    ):
        count = expired.count()
        expired.delete()
        deleted += count
    return deleted
