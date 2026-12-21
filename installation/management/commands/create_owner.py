from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from installation.management import passwords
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
        passwords.add_argument(parser)

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            # Antes de pedir nada.
            require_uninitialized()
            password = passwords.obtain(options["password_file"], repeat=True)
            user = initialize_from_cli(Owner(options["email"], password, options["name"]))
        self.stdout.write(f"Instancia inicializada. Propietario: {user.email}")
