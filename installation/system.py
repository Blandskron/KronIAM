"""Estado real de la instancia. Lo enseñan la consola y la API."""

from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version
from uuid import UUID

import django
from django.conf import settings
from django.db import connection

from audit.models import AuditEvent
from capabilities import services as capabilities
from capabilities.catalog import RECOVERY
from core.config import Profile
from installation.models import InstallationState
from installation.services import public_url


@dataclass(frozen=True)
class System:
    version: str
    django: str
    profile: Profile
    # ``sqlite`` o ``postgresql``.
    database: str
    database_version: str
    public_url: str | None
    # La fija el despliegue. Si no, se confirmó al instalar.
    public_url_managed: bool
    # Los tiene toda instancia ya inicializada.
    instance_id: UUID | None
    initialized_at: datetime | None
    audit_retention_days: int
    # Solo con SQLite: la de PostgreSQL la hace el operador y aquí no consta.
    last_backup_at: datetime | None
    last_maintenance_at: datetime | None


@dataclass(frozen=True)
class Notice:
    title: str
    text: str


def system() -> System:
    config = settings.KRONIAM
    state = InstallationState.objects.get()
    return System(
        version=version("kroniam"),
        django=django.get_version(),
        profile=config.profile,
        database=connection.vendor,
        database_version=".".join(str(part) for part in connection.get_database_version()),
        public_url=public_url(),
        public_url_managed=bool(config.public_url),
        instance_id=state.instance_id,
        initialized_at=state.initialized_at,
        audit_retention_days=config.audit_retention_days,
        last_backup_at=_last("backup.created"),
        last_maintenance_at=_last("maintenance.completed"),
    )


def notices() -> list[Notice]:
    """Limitaciones que conviene conocer, según la configuración actual."""
    found = []
    if not capabilities.in_use(RECOVERY):
        found.append(
            Notice(
                "Recuperar el acceso",
                "Nadie puede recuperar su contraseña por correo: actívalo en Capacidades. "
                "Tu acceso se recupera siempre con «kroniam recover owner» en el servidor.",
            )
        )
    url = public_url()
    if url is None:
        found.append(
            Notice("Dirección sin confirmar", "Define KRONIAM_PUBLIC_URL en el despliegue.")
        )
    elif not url.startswith("https://"):
        found.append(
            Notice(
                "Conexión HTTP local",
                "Sirve para probar en este equipo. Para que entren otras personas, "
                "usa HTTPS y define KRONIAM_PUBLIC_URL.",
            )
        )
    if connection.vendor == "sqlite":
        found.append(
            Notice(
                "Base SQLite de un solo nodo",
                "Suficiente para probar. En producción usa PostgreSQL.",
            )
        )
    return found


def _last(action: str) -> datetime | None:
    found: datetime | None = (
        AuditEvent.objects.filter(action=action)
        .order_by("-id")
        .values_list("created_at", flat=True)
        .first()
    )
    return found
