import logging
import os
import sys
from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import Error, connection

from core import keys
from installation import services, startup

logger = logging.getLogger("kroniam.startup")
WELCOME = """
{line}
KronIAM está listo. Abre este enlace para crear tu cuenta de administrador:

  {link}

Vale una vez y caduca en 30 minutos; al reiniciar sale otro. Si publicaste un
puerto distinto, cámbialo en la dirección.
{line}
"""


class Command(BaseCommand):
    help = "Espera a la base, migra y sirve KronIAM. Es la orden de la imagen."

    def handle(self, *args: Any, **options: Any) -> None:
        if sys.platform == "win32":
            raise CommandError("Gunicorn no funciona en Windows: usa 'kroniam local' o Docker.")
        self.prepare()
        logger.info("Sirviendo", extra={"port": settings.KRONIAM.port})
        # Sustituye a este proceso: Gunicorn recibe directamente las señales de parada.
        os.execv(  # noqa: S606
            sys.executable,
            [sys.executable, "-m", "gunicorn", "-c", "python:config.gunicorn", "config.wsgi"],
        )

    def prepare(self, port: int = 8080) -> None:
        """Deja la base lista y enseña el enlace del administrador, si toca."""
        try:
            startup.wait_for_database()
            if settings.KRONIAM.auto_migrate:
                call_command("migrate", interactive=False, verbosity=0)
            else:
                startup.require_known_schema()
        except (startup.StartupError, Error) as error:
            raise CommandError(str(error)) from None
        if settings.KRONIAM_KEYS is None:
            raise CommandError(keys.MISSING)
        if link := services.invitation(port):
            # Fuera de los registros JSON, para leerlo de un vistazo en la terminal.
            self.stderr.write(WELCOME.format(line="─" * 78, link=link))
        connection.close()
