"""Contraseñas en la terminal: nunca como argumento, que queda en el historial."""

import getpass
import sys
from argparse import ArgumentParser
from pathlib import Path

from django.core.management.base import CommandError


def add_argument(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--password-file",
        type=Path,
        help="Archivo con la contraseña. Sin él, se pide sin mostrarla.",
    )


def obtain(file: Path | None, *, repeat: bool) -> str:
    """Contraseña del archivo o de la terminal, pidiéndola dos veces si es nueva."""
    if file is not None:
        try:
            return file.read_text(encoding="utf-8").rstrip("\r\n")
        except OSError, UnicodeDecodeError:
            raise CommandError("No se puede leer el archivo de --password-file.") from None
    if not sys.stdin.isatty():
        raise CommandError(
            "No hay terminal para pedir la contraseña: usa --password-file, o 'docker exec -it'."
        )
    password = getpass.getpass("Contraseña: ")
    if repeat and password != getpass.getpass("Repite la contraseña: "):
        raise CommandError("Las contraseñas no coinciden.")
    return password
