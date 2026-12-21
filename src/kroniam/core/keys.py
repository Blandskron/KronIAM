"""Claves propias de la instancia, en ``<datos>/keys`` o montadas por el operador.

Cada archivo tiene una clave por línea: la primera es la activa y las demás solo
sirven para leer lo anterior. Se crean una vez, antes que las tablas; por eso, si
hay tablas y falta una clave, se ha perdido y no se genera otra.
"""

import json
import os
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from kroniam.core.config import Config, ConfigurationError
from kroniam.core.crypto import Key, Keyring

MASTER_FILE = "master.key"
SECRET_FILE = "secret.key"  # noqa: S105 - nombre de archivo
INSTANCE_FILE = "instance.json"
# El mínimo que exige ``check --deploy``.
SECRET_MIN_LENGTH = 50

MISSING = (
    "Faltan las claves de la instancia. En una instalación nueva se crean con "
    "'kroniam migrate'. Si ya tenía datos, restaura las claves desde la copia."
)
LOST = (
    "La instalación ya tiene datos y falta alguna de sus claves. No se genera otra porque "
    "lo cifrado quedaría ilegible: restaura '{folder}' desde la copia o monta las claves."
)


@dataclass(frozen=True)
class Keys:
    master: Keyring
    secret: str = field(repr=False)
    secret_fallbacks: tuple[str, ...] = field(repr=False)


def load(config: Config) -> Keys | None:
    """Claves existentes, o ``None`` si falta alguna. Nunca crea nada."""
    folder = config.data_dir / "keys"
    master = config.master_key or _read(folder / MASTER_FILE)
    secret = config.secret_key or _read(folder / SECRET_FILE)
    problems: list[str] = []
    keyring, secret_keys = None, None
    if master is not None:
        try:
            keyring = Keyring(tuple(Key.decode(line) for line in master.split()))
        except ValueError:
            problems.append("La clave maestra no es válida: se esperan 32 bytes en base64.")
    if secret is not None:
        secret_keys = secret.split()
        if not secret_keys or any(len(k) < SECRET_MIN_LENGTH for k in secret_keys):
            problems.append(
                f"SECRET_KEY no es válida: se esperan al menos {SECRET_MIN_LENGTH} caracteres."
            )
    if problems:
        raise ConfigurationError(problems)
    if keyring is None or secret_keys is None:
        return None
    return Keys(keyring, secret_keys[0], tuple(secret_keys[1:]))


def ensure(config: Config, database_in_use: Callable[[], bool]) -> Keys:
    """Carga las claves y crea las que falten, solo si la instalación es nueva."""
    instance = config.data_dir / INSTANCE_FILE
    folder = config.data_dir / "keys"
    if not config.data_dir.is_dir():
        raise ConfigurationError(["KRONIAM_DATA_DIR no existe o no es un directorio."])

    keys = load(config)
    if keys is None and (instance.exists() or database_in_use()):
        # Otro proceso pudo crearlas entre ambas comprobaciones: siempre van primero.
        keys = load(config)
        if keys is None:
            raise ConfigurationError([LOST.format(folder=folder)])
    try:
        if keys is None:
            folder.mkdir(mode=0o700, exist_ok=True)
            if config.master_key is None:
                _create(folder / MASTER_FILE, Key.generate().encode())
            if config.secret_key is None:
                _create(folder / SECRET_FILE, secrets.token_urlsafe(64))
            # Se vuelven a leer: si dos procesos compiten, ambos usan la que ganó.
            keys = load(config)
        if not instance.exists():
            identity = {
                "version": 1,
                "instance_id": str(uuid.uuid4()),
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            _create(instance, json.dumps(identity, indent=2))
    except OSError as error:
        raise ConfigurationError(
            [f"No se puede escribir en KRONIAM_DATA_DIR ({type(error).__name__})."]
        ) from None
    if keys is None:
        raise ConfigurationError([MISSING])
    return keys


def _read(path: Path) -> str | None:
    try:
        with path.open(encoding="ascii") as file:
            if os.name == "posix" and os.fstat(file.fileno()).st_mode & 0o007:
                raise ConfigurationError(
                    [f"'{path}' es accesible para cualquier usuario; usa permisos 0600."]
                )
            return file.read()
    except FileNotFoundError:
        return None
    except OSError, UnicodeDecodeError:
        raise ConfigurationError([f"No se puede leer '{path}'."]) from None


def _create(path: Path, content: str) -> None:
    """Crea ``path`` completo o no lo crea. Si ya existe, lo respeta."""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as file:
            file.write(content + "\n")
            file.flush()
            os.fsync(file.fileno())
        try:
            # A diferencia de renombrar, enlazar falla si el destino existe.
            os.link(temporary, path)
        except FileExistsError:
            return
    finally:
        temporary.unlink()
    if os.name == "posix":
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
