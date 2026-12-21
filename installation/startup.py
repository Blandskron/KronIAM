"""Pasos del arranque que dependen de la base de datos."""

import logging
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from django.db import OperationalError, connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

logger = logging.getLogger("kroniam.startup")

DATABASE_TIMEOUT = 60.0
MIGRATION_TIMEOUT = 300.0
# Identifica el bloqueo de migración de KronIAM en PostgreSQL.
MIGRATION_LOCK = 0x4B524F4E


class StartupError(Exception):
    """El arranque no puede continuar. El mensaje es para quien opera el servidor."""


def wait_for_database(timeout: float = DATABASE_TIMEOUT) -> None:
    """Espera a que la base acepte conexiones: puede arrancar después que KronIAM."""
    deadline = time.monotonic() + timeout
    waiting = False
    while True:
        try:
            connection.ensure_connection()
            return
        except OperationalError as error:
            reason = type(error).__name__
        if time.monotonic() >= deadline:
            raise StartupError(f"La base de datos no responde ({reason}).")
        if not waiting:
            logger.warning("Esperando a la base de datos", extra={"reason": reason})
            waiting = True
        time.sleep(1)


@contextmanager
def migration_lock(timeout: float = MIGRATION_TIMEOUT) -> Iterator[None]:
    """Deja migrar a un solo proceso. SQLite es de un solo nodo y no lo necesita."""
    if connection.vendor != "postgresql":
        yield
        return
    try:
        connection.ensure_connection()
    except OperationalError as error:
        raise StartupError(
            f"Base de datos inaccesible ({type(error).__name__}); no se ha creado nada."
        ) from None
    deadline = time.monotonic() + timeout
    with connection.cursor() as cursor:
        while True:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [MIGRATION_LOCK])
            if cursor.fetchone() == (True,):
                break
            if time.monotonic() >= deadline:
                raise StartupError("Otro proceso lleva demasiado tiempo migrando la base.")
            time.sleep(0.5)
    try:
        yield
    finally:
        # Si la conexión se perdió, PostgreSQL ya soltó el bloqueo.
        if connection.is_usable():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [MIGRATION_LOCK])


def unknown_migrations(applied: Iterable[tuple[str, str]]) -> set[tuple[str, str]]:
    """Migraciones aplicadas que esta versión no conoce: son de otra más nueva."""
    known = MigrationLoader(None, ignore_no_migrations=True).disk_migrations
    return set(applied) - known.keys()


def require_known_schema() -> None:
    """Una versión antigua no debe escribir en la base que ya migró otra más nueva."""
    if unknown_migrations(MigrationRecorder(connection).applied_migrations()):
        raise StartupError(
            "La base de datos pertenece a una versión más nueva de KronIAM. "
            "Usa esa versión, o restaura la copia anterior a la actualización."
        )
