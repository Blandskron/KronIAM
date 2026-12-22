"""Estado real de la instancia, para la consola."""

from dataclasses import dataclass
from importlib.metadata import version

import django
from django.conf import settings
from django.db import connection

from audit.models import AuditEvent
from capabilities import services as capabilities
from capabilities.catalog import RECOVERY
from capabilities.email import EMAIL
from core.config import Profile
from installation.models import InstallationState
from installation.services import public_url


@dataclass(frozen=True)
class Notice:
    title: str
    text: str


def facts() -> list[tuple[str, str]]:
    config = settings.KRONIAM
    state = InstallationState.objects.get()
    origin = "la fija el despliegue" if config.public_url else "confirmada al instalar"
    url = public_url()
    return [
        ("Versión", version("kroniam")),
        ("Perfil", "Producción" if config.profile is Profile.PRODUCTION else "Local"),
        ("Base de datos", _database()),
        ("Dirección", f"{url} ({origin})" if url else "Sin confirmar"),
        ("Última copia", _last_backup()),
        ("Último mantenimiento", _last("maintenance.completed")),
        ("Auditoría", f"Se conserva {config.audit_retention_days} días"),
        ("Correo", _email()),
        ("Django", django.get_version()),
        ("Inicializada", f"{state.initialized_at:%Y-%m-%d %H:%M} UTC"),
        ("Identificador", str(state.instance_id)),
    ]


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


def _email() -> str:
    state = capabilities.status(EMAIL).state
    return "Sin configurar" if state is capabilities.State.AVAILABLE else state.value


def _last_backup() -> str:
    if connection.vendor != "sqlite":
        return "La hace el operador con pg_dump"
    return _last("backup.created")


def _last(action: str) -> str:
    event = AuditEvent.objects.filter(action=action).order_by("-id").first()
    return f"{event.created_at:%Y-%m-%d %H:%M} UTC" if event else "No consta"


def _database() -> str:
    names = {"sqlite": "SQLite", "postgresql": "PostgreSQL"}
    number = ".".join(str(part) for part in connection.get_database_version())
    return f"{names.get(connection.vendor, connection.vendor)} {number}"
