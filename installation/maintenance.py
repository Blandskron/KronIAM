"""Limpieza periódica: la hace sola el servidor, una vez al día.

También se puede pedir con ``kroniam maintenance run``.
"""

import logging
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connections, transaction
from django.db.models import Q
from django.utils import timezone
from oauth2_provider.models import AccessToken, IDToken, RefreshToken, get_grant_model
from oauth2_provider.settings import oauth2_settings

from accounts.models import EXPIRING
from audit.models import AuditEvent
from audit.services import CLI, SYSTEM, Actor, record
from core import limits
from installation import services
from organizations.models import Invitation

logger = logging.getLogger("kroniam.maintenance")

DAILY = limits.Limit("maintenance", 1, timedelta(days=1))
# Tras arrancar, para no competir con las primeras visitas, y cada cuánto se mira si toca.
FIRST, EVERY = timedelta(minutes=5), timedelta(minutes=30)


@dataclass(frozen=True)
class Summary:
    sessions: int
    links: int
    # La auditoría oculta lo que se llame «token».
    issued: int
    attempts: int
    events: int


def keep_running(stop: threading.Event | None = None) -> threading.Thread:
    """Mira cada rato si toca, en un hilo que no impide parar el proceso."""
    stopped = stop or threading.Event()

    def loop() -> None:
        wait = FIRST
        while not stopped.wait(wait.total_seconds()):
            run_if_due()
            connections.close_all()
            wait = EVERY

    thread = threading.Thread(target=loop, name="kroniam-maintenance", daemon=True)
    thread.start()
    return thread


def run_if_due() -> bool:
    """La hace si nadie la ha hecho en un día, contando todos los procesos y réplicas."""
    try:
        ready = services.status() is services.Status.INITIALIZED
        if not ready or not limits.attempt(DAILY, "run").allowed:
            return False
        try:
            run(SYSTEM)
        except Exception:
            # Lo intenta otra vez en la siguiente vuelta, este proceso u otro.
            limits.reset(DAILY, "run")
            raise
    except Exception as error:
        # Con la base caída no se para el hilo. Solo el tipo: el texto puede llevar datos.
        logger.error("Falló el mantenimiento: %s", type(error).__name__)
        return False
    logger.info("Mantenimiento hecho")
    return True


def run(actor: Actor = CLI) -> Summary:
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
        record("maintenance.completed", actor=actor, metadata=asdict(summary))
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
