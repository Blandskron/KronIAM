from typing import Any

from django.conf import settings
from django.core.management.base import CommandError
from django.core.management.commands import migrate
from django.db import Error, connection
from django.db.migrations.recorder import MigrationRecorder

from kroniam.core import keys
from kroniam.core.config import ConfigurationError


def database_in_use() -> bool:
    return MigrationRecorder(connection).has_table()


class Command(migrate.Command):
    """``migrate`` de Django, que antes asegura las claves de la instancia."""

    def handle(self, *args: Any, **options: Any) -> None:
        if not (options["check_unapplied"] or options["plan"]):
            try:
                keys.ensure(settings.KRONIAM, database_in_use)
            except ConfigurationError as error:
                raise CommandError(str(error)) from None
            except Error as error:
                raise CommandError(
                    f"Base de datos inaccesible ({type(error).__name__}); no se ha creado nada."
                ) from None
        super().handle(*args, **options)
