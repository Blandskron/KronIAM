"""Punto de entrada de la orden ``kroniam``."""

import os
import sys
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management import execute_from_command_line

from core.config import ConfigurationError
from core.logs import request_id

ROOT = Path(__file__).parent.parent
# Las que crean una instalación.
CREATES = {"local", "migrate", "serve"}


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    _use_source_folder(command)
    try:
        settings.INSTALLED_APPS  # noqa: B018 - fuerza la carga para dar un error legible
    except ConfigurationError as error:
        sys.exit(str(error))
    if command in CREATES and not settings.KRONIAM.data_dir.is_dir():
        sys.exit("KRONIAM_DATA_DIR no existe o no es un directorio.")
    # Une los registros y los eventos de auditoría de una misma orden.
    request_id.set(uuid.uuid4().hex)
    # Las órdenes se escriben con guion y Python nombra sus módulos con guion bajo.
    arguments = [*sys.argv[:1], *(a.replace("-", "_") for a in sys.argv[1:2] if a[:1] != "-")]
    execute_from_command_line(arguments + sys.argv[len(arguments) :])


def _use_source_folder(command: str) -> None:
    """Desde el código, los datos van a ``data/`` si no se dice otra cosa.

    La imagen lleva el paquete instalado, sin ``pyproject.toml`` al lado, y usa ``/data``.
    """
    given = os.environ.get("KRONIAM_DATA_DIR") or os.environ.get("KRONIAM_DATA_DIR_FILE")
    if given or not (ROOT / "pyproject.toml").is_file():
        return
    folder = ROOT / "data"
    if command in CREATES:
        folder.mkdir(mode=0o700, exist_ok=True)
    os.environ["KRONIAM_DATA_DIR"] = str(folder)
