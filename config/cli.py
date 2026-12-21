"""Punto de entrada de la orden ``kroniam``."""

import os
import sys
import uuid

from django.conf import settings
from django.core.management import execute_from_command_line

from core.config import ConfigurationError
from core.logs import request_id


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        settings.INSTALLED_APPS  # noqa: B018 - fuerza la carga para dar un error legible
    except ConfigurationError as error:
        sys.exit(str(error))
    # Une los registros y los eventos de auditoría de una misma orden.
    request_id.set(uuid.uuid4().hex)
    # Las órdenes se escriben con guion y Python nombra sus módulos con guion bajo.
    arguments = [*sys.argv[:1], *(a.replace("-", "_") for a in sys.argv[1:2] if a[:1] != "-")]
    execute_from_command_line(arguments + sys.argv[len(arguments) :])
