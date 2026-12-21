import logging
from typing import Any

from django.conf import settings
from django.core.management.base import CommandError
from django.core.management.commands import migrate
from django.db import Error, connection
from django.db.migrations.recorder import MigrationRecorder

from core import keys
from core.config import ConfigurationError
from installation import services, startup

logger = logging.getLogger("kroniam.startup")


def database_in_use() -> bool:
    return MigrationRecorder(connection).has_table()


def applied() -> int:
    return len(MigrationRecorder(connection).applied_migrations())


class Command(migrate.Command):
    """``migrate`` de Django: antes asegura las claves y después prepara la instalación."""

    def handle(self, *args: Any, **options: Any) -> None:
        if options["check_unapplied"] or options["plan"]:
            super().handle(*args, **options)
            return
        try:
            with startup.migration_lock():
                self._ensure_keys()
                startup.require_known_schema()
                before = applied()
                super().handle(*args, **options)
                logger.info("Base al día", extra={"migrations_applied": applied() - before})
                if not options["app_label"]:
                    services.prepare()
        except (ConfigurationError, startup.StartupError) as error:
            raise CommandError(str(error)) from None

    @staticmethod
    def _ensure_keys() -> None:
        try:
            found = keys.ensure(settings.KRONIAM, database_in_use)
        except Error as error:
            raise CommandError(
                f"Base de datos inaccesible ({type(error).__name__}); no se ha creado nada."
            ) from None
        if settings.KRONIAM_KEYS is None:
            # Acaban de crearse: este proceso arrancó sin ellas.
            settings.KRONIAM_KEYS = found
            settings.SECRET_KEY = found.secret
