from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.urls import reverse

from installation import recovery
from installation.management.errors import readable_errors
from installation.services import public_url


def show_link(command: BaseCommand, token: str) -> None:
    """Solo el enlace va a la salida estándar. No se puede volver a mostrar."""
    base = public_url()
    command.stdout.write(f"{base or ''}{reverse('set-password', args=[token])}")
    command.stderr.write("Sirve una vez, caduca en 15 minutos e invalida cualquier otro.")
    if base is None:
        command.stderr.write("Añádelo a la dirección con la que abres KronIAM.")


class Command(BaseCommand):
    help = "Recupera el acceso de administrador desde el servidor."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        owner = actions.add_parser(
            "owner", help="Enlace de un uso para que un propietario fije su contraseña."
        )
        grant = actions.add_parser(
            "grant-owner", help="Hace propietario a un usuario si no queda ninguno activo."
        )
        for command in (owner, grant):
            command.add_argument("--email", required=True)
        reset = actions.add_parser(
            "reset-installation", help="Reinicia una instalación bloqueada con la base vacía."
        )
        reset.add_argument(
            "--confirm", metavar="ID", help="Identificador de la instancia, para no preguntarlo."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            match options["action"]:
                case "owner":
                    self._owner(options["email"])
                case "grant-owner":
                    user = recovery.grant_owner(options["email"])
                    self.stdout.write(f"{user.email} ya es propietario.")
                case "reset-installation":
                    self._reset(options["confirm"])

    def _owner(self, email: str) -> None:
        token, _ = recovery.owner_link(email)
        show_link(self, token)

    def _reset(self, confirmation: str | None) -> None:
        expected = recovery.blocked_instance_id()
        if confirmation is None:
            self.stderr.write(
                "Se olvidará la instancia anterior de este volumen y podrás instalar de nuevo. "
                "Si tienes copia de su base de datos, restáurala en lugar de seguir."
            )
            try:
                confirmation = input(f"Escribe {expected} para confirmar: ")
            except EOFError:
                raise CommandError("No hay terminal: usa --confirm.") from None
        recovery.reset_installation(confirmation)
        self.stdout.write("Listo. Continúa con 'kroniam setup-code' o 'kroniam create-owner'.")
