"""Punto de entrada de la orden ``kroniam``."""

import os
import sys

from django.conf import settings
from django.core.management import execute_from_command_line

from kroniam.core.config import ConfigurationError


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "kroniam.settings")
    try:
        settings.INSTALLED_APPS  # noqa: B018 - fuerza la carga para dar un error legible
    except ConfigurationError as error:
        sys.exit(str(error))
    execute_from_command_line()
