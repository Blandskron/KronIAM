from typing import Any

from django.conf import settings
from django.core.management.base import CommandError
from django.core.management.commands import migrate
from django.db import Error, connection
from django.db.migrations.recorder import MigrationRecorder

from core import keys
from core.config import ConfigurationError
from installation import services


def database_in_use() -> bool:
    return MigrationRecorder(connection).has_table()


class Command(migrate.Command):
    """``migrate`` de Django: antes asegura las claves y después prepara la instalación."""

    def handle(self, *args: Any, **options: Any) -> None:
        only_reports = options["check_unapplied"] or options["plan"]
        if not only_reports:
            try:
                found = keys.ensure(settings.KRONIAM, database_in_use)
            except ConfigurationError as error:
                raise CommandError(str(error)) from None
            except Error as error:
                raise CommandError(
                    f"Base de datos inaccesible ({type(error).__name__}); no se ha creado nada."
                ) from None
            if settings.KRONIAM_KEYS is None:
                # Acaban de crearse: este proceso arrancó sin ellas.
                settings.KRONIAM_KEYS = found
                settings.SECRET_KEY = found.secret
        super().handle(*args, **options)
        if only_reports or options["app_label"]:
            return
        try:
            services.prepare()
        except ConfigurationError as error:
            raise CommandError(str(error)) from None
