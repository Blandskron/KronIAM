from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from installation import recovery
from installation.management.commands.recover import show_link
from installation.management.errors import readable_errors


class Command(BaseCommand):
    help = "Devuelve el acceso local a un propietario desde el servidor."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        restore = actions.add_parser(
            "restore-local",
            help="Retira su segundo factor, cierra sus sesiones y da un enlace para su contraseña.",
        )
        restore.add_argument("--email", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            token, _ = recovery.restore_local(options["email"])
        show_link(self, token)
