"""Paso de SQLite a PostgreSQL (T4-09): copia todas las filas tal como están.

Las claves y la identidad siguen en el volumen, así que los identificadores, las contraseñas,
los clientes y los tokens valen igual. El archivo de SQLite no se modifica: es la vuelta atrás.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from itertools import batched
from typing import Any

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.core.management.color import no_style
from django.core.management.commands import migrate
from django.db import DatabaseError, connections, models, transaction
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

from audit.services import CLI, record
from core import instance
from core.config import Config
from installation.backup import DATABASE
from installation.models import InstallationState
from installation.startup import migration_lock, unknown_migrations

SOURCE = "sqlite_source"
BATCH = 500


class MoveError(Exception):
    """No se ha pasado nada. El mensaje es para quien opera el servidor."""


def move() -> dict[str, int]:
    """Copia la base local en la configurada, que debe estar vacía. Devuelve filas por tabla."""
    target = connections["default"]
    if target.vendor != "postgresql":
        raise MoveError("Define KRONIAM_DATABASE_URL con la base de PostgreSQL de destino.")
    with _source(settings.KRONIAM), migration_lock():
        _require_same_instance()
        _require_current_schema()
        _require_empty(target)
        # El de Django: el propio prepararía una instalación nueva.
        call_command(migrate.Command(), interactive=False, verbosity=0)
        # La primera transacción impide que nadie escriba en el origen mientras se copia.
        with transaction.atomic(using=SOURCE), transaction.atomic(durable=True):
            try:
                counts = _copy(target)
            except DatabaseError as error:
                raise MoveError(
                    f"PostgreSQL no admite un dato de la base local ({type(error).__name__})."
                ) from None
            record("database.moved", actor=CLI, metadata={"rows": sum(counts.values())})
    return counts


@contextmanager
def _source(config: Config) -> Iterator[None]:
    path = config.data_dir / DATABASE
    if not path.is_file():
        raise MoveError(f"No hay ninguna base de SQLite en '{path}'.")
    connections.settings[SOURCE] = connections.configure_settings(
        {
            "default": {},
            SOURCE: {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": path,
                "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 5},
            },
        }
    )[SOURCE]
    try:
        yield
    finally:
        connections[SOURCE].close()
        del connections[SOURCE]
        del connections.settings[SOURCE]


def _require_same_instance() -> None:
    identity = instance.read(settings.KRONIAM)
    try:
        row = InstallationState.objects.using(SOURCE).first()
    except DatabaseError:
        row = None
    if (
        identity is None
        or row is None
        or row.state != InstallationState.State.INITIALIZED
        or row.instance_id != identity.instance_id
    ):
        raise MoveError("La base de SQLite no es la de una instancia inicializada en este volumen.")


def _require_current_schema() -> None:
    applied = MigrationRecorder(connections[SOURCE]).applied_migrations()
    if unknown_migrations(applied):
        raise MoveError("La base de SQLite es de una versión más nueva de KronIAM.")
    if MigrationLoader(None, ignore_no_migrations=True).disk_migrations.keys() - set(applied):
        raise MoveError(
            "La base de SQLite es de una versión anterior. Arranca antes esta versión con ella."
        )


def _require_empty(target: Any) -> None:
    tables = target.introspection.table_names()
    if not tables:
        return
    # Un intento anterior que falló deja las tablas creadas y sin nadie.
    if MigrationRecorder(target).has_table():
        try:
            if not apps.get_model("accounts", "User")._base_manager.exists():
                return
        except DatabaseError:
            pass
    raise MoveError("La base de PostgreSQL no está vacía. Usa una nueva; no se ha cambiado nada.")


def _copy(target: Any) -> dict[str, int]:
    found = [
        model
        for model in apps.get_models(include_auto_created=True)
        if model._meta.managed and not model._meta.proxy
    ]
    quote = target.ops.quote_name
    counts = {}
    with target.cursor() as cursor:
        # Lo que las migraciones ponen de serie viene también del origen.
        cursor.execute(f"TRUNCATE {', '.join(quote(m._meta.db_table) for m in found)}")
        # Las claves foráneas se comprueban al confirmar: el orden no importa.
        for model in found:
            counts[model._meta.db_table] = _copy_table(model)
        for statement in target.ops.sequence_reset_sql(no_style(), found):
            cursor.execute(statement)
        # Ahora, y no al confirmar: así el fallo se explica.
        target.check_constraints()
    return counts


def _copy_table(model: type[models.Model]) -> int:
    fields = [f for f in model._meta.local_concrete_fields if not f.generated]
    names = [f.attname for f in fields]
    # El gestor base: el propio puede ocultar filas o negarse a escribir.
    origin, copy = model._base_manager.using(SOURCE), model._base_manager.using("default")
    total = 0
    for rows in batched(origin.iterator(chunk_size=BATCH), BATCH, strict=False):
        # ``raw``: sin fechas automáticas ni nada que cambie lo guardado.
        copy._insert(rows, fields=fields, using="default", raw=True)  # type: ignore[attr-defined]
        written = copy.in_bulk([row.pk for row in rows])
        for row in rows:
            same = written.get(row.pk)
            if same is None or any(getattr(row, n) != getattr(same, n) for n in names):
                raise MoveError(f"Una fila de {model._meta.db_table} no se ha copiado igual.")
        total += len(rows)
    if copy.count() != total or origin.count() != total:
        raise MoveError(f"No coincide el número de filas de {model._meta.db_table}.")
    return total
