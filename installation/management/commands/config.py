from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from audit.services import CLI
from capabilities import services
from capabilities.catalog import CATALOG
from installation.management.errors import readable_errors


class Command(BaseCommand):
    help = "Consulta las capacidades y vuelve a la última configuración que funcionó."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("list", help="Estado de cada capacidad.")
        rollback = actions.add_parser(
            "rollback", help="Vuelve a la última configuración que funcionó y la usa."
        )
        rollback.add_argument("capability", choices=sorted(CATALOG))

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            if options["action"] == "list":
                for status in services.statuses():
                    self.stdout.write(f"{status.capability.code}: {status.state.value}")
                    for reason in status.reasons:
                        self.stdout.write(f"  {reason}")
                return
            try:
                revision = services.restore(CATALOG[options["capability"]], CLI)
            except services.CapabilityError as error:
                raise CommandError(str(error)) from None
        self.stdout.write(
            f"Recuperada la configuración del {revision.created_at:%Y-%m-%d %H:%M} UTC."
        )
