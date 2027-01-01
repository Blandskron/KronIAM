"""La página «Sistema» de la consola."""

from datetime import datetime

from capabilities import services as capabilities
from capabilities.email import EMAIL
from core.config import Profile
from installation.system import system

DATABASES = {"sqlite": "SQLite", "postgresql": "PostgreSQL"}


def facts() -> list[tuple[str, str]]:
    found = system()
    origin = "la fija el despliegue" if found.public_url_managed else "confirmada al instalar"
    backup = "La hace el operador con pg_dump"
    if found.database == "sqlite":
        backup = _when(found.last_backup_at)
    database = DATABASES.get(found.database, found.database)
    return [
        ("Versión", found.version),
        ("Perfil", "Producción" if found.profile is Profile.PRODUCTION else "Local"),
        ("Base de datos", f"{database} {found.database_version}"),
        ("Dirección", f"{found.public_url} ({origin})" if found.public_url else "Sin confirmar"),
        ("Última copia", backup),
        ("Último mantenimiento", _when(found.last_maintenance_at)),
        ("Auditoría", f"Se conserva {found.audit_retention_days} días"),
        ("Correo", _email()),
        ("Django", found.django),
        ("Inicializada", _when(found.initialized_at)),
        ("Identificador", str(found.instance_id)),
    ]


def _email() -> str:
    state = capabilities.status(EMAIL).state
    return "Sin configurar" if state is capabilities.State.AVAILABLE else state.value


def _when(moment: datetime | None) -> str:
    return f"{moment:%Y-%m-%d %H:%M} UTC" if moment else "No consta"
