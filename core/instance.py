"""Identidad de la instancia en el volumen (``instance.json``), sin secretos.

``initialized_at`` es el marcador: si está y la base no se inicializó, la base no es
la de este volumen y la instalación queda bloqueada.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from core import files
from core.config import Config, ConfigurationError

VERSION = 1


@dataclass(frozen=True)
class Identity:
    instance_id: UUID
    created_at: datetime
    initialized_at: datetime | None = None

    def dump(self) -> str:
        data = {
            "version": VERSION,
            "instance_id": str(self.instance_id),
            "created_at": self.created_at.isoformat(timespec="seconds"),
        }
        if self.initialized_at:
            data["initialized_at"] = self.initialized_at.isoformat(timespec="seconds")
        return json.dumps(data, indent=2)


def path(config: Config) -> Path:
    return config.data_dir / "instance.json"


def read(config: Config) -> Identity | None:
    try:
        data = json.loads(path(config).read_text(encoding="ascii"))
        if data["version"] != VERSION:
            raise ValueError
        initialized = data.get("initialized_at")
        return Identity(
            UUID(data["instance_id"]),
            datetime.fromisoformat(data["created_at"]),
            datetime.fromisoformat(initialized) if initialized else None,
        )
    except FileNotFoundError:
        return None
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        raise ConfigurationError(
            [f"No se puede interpretar '{path(config)}'. Restáuralo desde la copia."]
        ) from None


def create(config: Config) -> None:
    """Crea la identidad si no existe."""
    files.create(path(config), Identity(uuid4(), datetime.now(UTC)).dump())


def reset(config: Config) -> None:
    """Sustituye la identidad por otra nueva, sin marcador."""
    files.replace(path(config), Identity(uuid4(), datetime.now(UTC)).dump())


def mark_initialized(config: Config, instance_id: UUID, initialized_at: datetime) -> None:
    """Escribe el marcador. La base manda: si el volumen es nuevo, adopta su identidad."""
    current = read(config)
    created_at = current.created_at if current else datetime.now(UTC)
    files.replace(path(config), Identity(instance_id, created_at, initialized_at).dump())
