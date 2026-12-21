import getpass
import sys
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from installation.management.errors import readable_errors
from installation.services import Owner, initialize_from_cli, require_uninitialized


class Command(BaseCommand):
    help = "Inicializa la instancia y crea a su propietario, sin navegador."

    def create_parser(self, prog_name: str, subcommand: str, **kwargs: Any) -> CommandParser:
        # Con abreviaturas, ``--password X`` valdría por ``--password-file X`` y dejaría la
        # contraseña en el historial.
        return super().create_parser(prog_name, subcommand, allow_abbrev=False, **kwargs)

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True, help="Correo del propietario.")
        parser.add_argument("--name", default="", help="Nombre visible.")
        parser.add_argument(
            "--password-file",
            type=Path,
            help="Archivo con la contraseña. Sin él, se pide sin mostrarla.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            # Antes de pedir nada.
            require_uninitialized()
            file: Path | None = options["password_file"]
            password = self._ask() if file is None else self._read(file)
            user = initialize_from_cli(Owner(options["email"], password, options["name"]))
        self.stdout.write(f"Instancia inicializada. Propietario: {user.email}")

    @staticmethod
    def _read(file: Path) -> str:
        try:
            return file.read_text(encoding="utf-8").rstrip("\r\n")
        except OSError, UnicodeDecodeError:
            raise CommandError("No se puede leer el archivo de --password-file.") from None

    @staticmethod
    def _ask() -> str:
        if not sys.stdin.isatty():
            raise CommandError(
                "No hay terminal para pedir la contraseña: usa --password-file, "
                "o 'docker exec -it'."
            )
        password = getpass.getpass("Contraseña: ")
        if password != getpass.getpass("Repite la contraseña: "):
            raise CommandError("Las contraseñas no coinciden.")
        return password
