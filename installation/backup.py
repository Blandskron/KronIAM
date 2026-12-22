"""Copia, comprobación y restauración del perfil local (docs/09-imagen-y-operacion.md).

La copia es un tar comprimido y cifrado con la misma disposición que el volumen: base,
claves e ``instance.json``. PostgreSQL se copia con ``pg_dump``.
"""

import json
import os
import sqlite3
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db import connection, transaction
from oauth2_provider.models import AccessToken, IDToken, RefreshToken, get_grant_model

from accounts.models import EXPIRING, UserSession
from audit.services import CLI, record
from core import files, instance, keys, sealed
from core.config import Config, ConfigurationError
from core.crypto import DecryptionError
from installation.models import InstallationState
from installation.recovery import NotInitializedError
from installation.services import BlockedError, Status, status
from installation.startup import unknown_migrations
from organizations.models import Invitation

DATABASE = "kroniam.sqlite3"
IDENTITY = "instance.json"
MASTER = f"keys/{keys.MASTER_FILE}"
SECRET = f"keys/{keys.SECRET_FILE}"
MANIFEST = "manifest.json"
# La base va la última: sin ella, lo demás solo puede dejar la instalación bloqueada.
MEMBERS = (IDENTITY, MASTER, SECRET, DATABASE)
OCCUPIED = (*MEMBERS, f"{DATABASE}-wal", f"{DATABASE}-shm", f"{DATABASE}-journal")

PASSWORD_MIN_LENGTH = 15
CHECK_CONTEXT = "backup.check"
# Accesos vigentes. Al restaurar se borran: uno retirado después de la copia reviviría.
EPHEMERAL: tuple[Any, ...] = (
    *(UserSession, Session, *EXPIRING, Invitation),
    *(get_grant_model(), AccessToken, RefreshToken, IDToken),
)


class BackupError(Exception):
    """La operación no se puede hacer. El mensaje es para quien opera el servidor."""


@dataclass(frozen=True)
class Summary:
    created_at: datetime
    version: str
    instance_id: UUID


def create(target: Path, password: str) -> Summary:
    """Copia la instalación en ``target``, que no debe existir, y comprueba el resultado."""
    _require_local()
    if len(password) < PASSWORD_MIN_LENGTH:
        raise BackupError(
            f"La contraseña de la copia necesita al menos {PASSWORD_MIN_LENGTH} caracteres."
        )
    match status():
        case Status.UNINITIALIZED:
            raise NotInitializedError
        case Status.BLOCKED:
            raise BlockedError
    if target.exists():
        raise BackupError(f"'{target}' ya existe. Elige otro nombre.")

    partial = target.with_name(f"{target.name}.partial")
    with _workspace() as folder:
        _snapshot(folder / DATABASE)
        # Después de la base: así están todas las claves con las que se cifró.
        _export_files(folder)
        try:
            descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise BackupError(
                f"'{partial}' ya existe: hay otra copia en curso o quedó a medias. "
                "Si no hay ninguna, bórralo."
            ) from None
        try:
            with os.fdopen(descriptor, "wb") as file:
                _pack(folder, sealed.Writer(file, password))
                file.flush()
                os.fsync(file.fileno())
            summary = verify(partial, password)
            partial.rename(target)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    with transaction.atomic():
        record("backup.created", actor=CLI)
    return summary


def verify(source: Path, password: str) -> Summary:
    """Abre la copia y comprueba que se podría restaurar con esta versión."""
    with _unpacked(source, password) as (_, summary):
        return summary


def restore(source: Path, password: str) -> Summary:
    """Restaura en un volumen vacío y deja la instalación lista para arrancar."""
    _require_local()
    config: Config = settings.KRONIAM
    if not config.data_dir.is_dir():
        raise ConfigurationError(["KRONIAM_DATA_DIR no existe o no es un directorio."])
    _require_empty(config)
    with _unpacked(source, password) as (folder, summary):
        placed = _members_to_place(config, folder)
        _revoke_access(folder / DATABASE)
        _place(folder, config.data_dir, placed)
    # Pone al día una copia de una versión anterior y termina como cualquier arranque.
    call_command("migrate", interactive=False, verbosity=0)
    with transaction.atomic():
        record(
            "backup.restored",
            actor=CLI,
            metadata={
                "backup_created_at": summary.created_at.isoformat(),
                "backup_version": summary.version,
            },
        )
    return summary


def _require_local() -> None:
    if connection.vendor != "sqlite":
        raise BackupError(
            "Esta orden solo copia SQLite. Con PostgreSQL usa pg_dump y copia las claves: "
            "sigue docs/guias/copia.md."
        )


def _require_empty(config: Config) -> None:
    if any((config.data_dir / name).exists() for name in OCCUPIED):
        raise BackupError(
            f"'{config.data_dir}' ya contiene una instalación. Restaura en un volumen nuevo; "
            "no se ha cambiado nada."
        )


@contextmanager
def _workspace() -> Iterator[Path]:
    """Carpeta privada. En el volumen: tiene sitio y ya guarda estos mismos datos."""
    data_dir: Path = settings.KRONIAM.data_dir
    parent = data_dir if data_dir.is_dir() else None
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=parent) as name:
        folder = Path(name)
        (folder / "keys").mkdir(mode=0o700)
        yield folder


# Crear


def _snapshot(target: Path) -> None:
    """Copia coherente con la API de SQLite, aunque otros procesos estén escribiendo."""
    connection.ensure_connection()
    with closing(sqlite3.connect(target)) as copy:
        connection.connection.backup(copy)
        # Un solo archivo, sin WAL aparte.
        copy.execute("PRAGMA journal_mode=DELETE")


def _export_files(folder: Path) -> None:
    config: Config = settings.KRONIAM
    data = {
        IDENTITY: _read_text(config.data_dir / IDENTITY),
        MASTER: config.master_key or _read_text(config.data_dir / MASTER),
        SECRET: config.secret_key or _read_text(config.data_dir / SECRET),
    }
    for name, content in data.items():
        files.create(folder / name, content.strip())


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii")
    except FileNotFoundError:
        raise BackupError(f"Falta '{path}'. Ejecuta antes 'kroniam migrate'.") from None


def _pack(folder: Path, writer: sealed.Writer) -> None:
    identity = instance.read(replace(settings.KRONIAM, data_dir=folder))
    in_use: keys.Keys | None = settings.KRONIAM_KEYS
    if identity is None or in_use is None:
        raise ConfigurationError([keys.MISSING])
    manifest = {
        "version": version("kroniam"),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        # Demuestra al comprobar que la clave copiada es la que está en uso.
        "check": in_use.master.encrypt(str(identity.instance_id), context=CHECK_CONTEXT),
    }
    content = json.dumps(manifest).encode()
    # ``tarfile`` solo necesita ``write``.
    output: Any = writer
    with tarfile.open(fileobj=output, mode="w|gz") as archive:
        info = tarfile.TarInfo(MANIFEST)
        info.size = len(content)
        archive.addfile(info, BytesIO(content))
        for name in MEMBERS:
            info = tarfile.TarInfo(name)
            info.size = (folder / name).stat().st_size
            with (folder / name).open("rb") as member:
                archive.addfile(info, member)
    writer.finish()


# Abrir y comprobar


@contextmanager
def _unpacked(source: Path, password: str) -> Iterator[tuple[Path, Summary]]:
    try:
        file = source.open("rb")
    except OSError:
        raise BackupError(f"No se puede leer '{source}'.") from None
    with file:
        try:
            # Autentica el archivo entero antes de escribir nada.
            reader = sealed.Reader(file, password)
        except sealed.SealError as error:
            raise BackupError(str(error)) from None
        with _workspace() as folder:
            try:
                manifest = _extract(reader, folder)
                summary = _inspect(folder, manifest)
            except (
                *(tarfile.TarError, sealed.SealError, sqlite3.Error, DecryptionError),
                *(ConfigurationError, EOFError, KeyError, TypeError, ValueError),
            ) as error:
                raise BackupError(
                    f"El contenido de la copia no es válido ({type(error).__name__})."
                ) from None
            yield folder, summary


def _extract(reader: sealed.Reader, folder: Path) -> dict[str, Any]:
    """Escribe solo los archivos esperados; los nombres del tar no eligen el destino."""
    manifest: dict[str, Any] = {}
    pending = set(MEMBERS)
    # ``tarfile`` solo necesita ``read``.
    source: Any = reader
    with tarfile.open(fileobj=source, mode="r|gz") as archive:
        for member in archive:
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError(member.name)
            if member.name == MANIFEST:
                manifest = json.load(stream)
                continue
            pending.remove(member.name)
            descriptor = os.open(folder / member.name, os.O_WRONLY | os.O_CREAT | _BINARY, 0o600)
            with os.fdopen(descriptor, "wb") as output:
                while chunk := stream.read(sealed.CHUNK):
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
    reader.finish()
    if pending:
        raise ValueError
    return manifest


_BINARY = getattr(os, "O_BINARY", 0)


def _inspect(folder: Path, manifest: dict[str, Any]) -> Summary:
    config = replace(settings.KRONIAM, data_dir=folder, master_key=None, secret_key=None)
    identity, found = instance.read(config), keys.load(config)
    if identity is None or found is None:
        raise ValueError
    checked = found.master.decrypt(manifest["check"], context=CHECK_CONTEXT)
    with closing(sqlite3.connect(folder / DATABASE)) as database:
        if database.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("La base de datos de la copia está dañada.")
        if database.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("La base de datos de la copia tiene referencias rotas.")
        applied = database.execute("SELECT app, name FROM django_migrations").fetchall()
        table = InstallationState._meta.db_table
        row = database.execute(f'SELECT state, instance_id FROM "{table}"').fetchone()  # noqa: S608
    if unknown_migrations(applied):
        raise BackupError(
            f"La copia es de una versión más nueva de KronIAM ({manifest['version']}). "
            "Usa esa versión para restaurarla."
        )
    if row != (InstallationState.State.INITIALIZED, identity.instance_id.hex) or checked != str(
        identity.instance_id
    ):
        raise BackupError("La base, las claves y la identidad de la copia no se corresponden.")
    return Summary(
        datetime.fromisoformat(manifest["created_at"]), manifest["version"], identity.instance_id
    )


# Restaurar


def _members_to_place(config: Config, folder: Path) -> list[str]:
    """Las claves montadas por el operador mandan, si sirven para leer la copia."""
    names = list(MEMBERS)
    if config.master_key is not None:
        if not set(_read_text(folder / MASTER).split()) <= set(config.master_key.split()):
            raise BackupError(
                "La clave maestra montada no es la de la copia. Monta la original, o retírala "
                "para usar la de la copia."
            )
        names.remove(MASTER)
    if config.secret_key is not None:
        names.remove(SECRET)
    return names


def _revoke_access(path: Path) -> None:
    with closing(sqlite3.connect(path)) as database:
        existing = {n for (n,) in database.execute("SELECT name FROM sqlite_master")}
        with database:
            for model in EPHEMERAL:
                # Una versión anterior puede no tener todavía la tabla.
                if model._meta.db_table in existing:
                    database.execute(f'DELETE FROM "{model._meta.db_table}"')  # noqa: S608


def _place(folder: Path, data_dir: Path, names: list[str]) -> None:
    """Coloca los archivos sin pisar nada. Si falla uno, retira los anteriores."""
    placed: list[Path] = []
    (data_dir / "keys").mkdir(mode=0o700, exist_ok=True)
    try:
        for name in names:
            files.link(folder / name, data_dir / name)
            placed.append(data_dir / name)
    except OSError as error:
        for path in reversed(placed):
            path.unlink()
        if isinstance(error, FileExistsError):
            raise BackupError(
                "Otro proceso está usando el volumen. No se ha cambiado nada."
            ) from None
        raise
