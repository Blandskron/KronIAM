from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser

from installation import maintenance
from installation.management.errors import readable_errors


class Command(BaseCommand):
    help = "Borra lo caducado y aplica el plazo de conservación de la auditoría."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("run", help="La hace ahora. El servidor ya la hace solo una vez al día.")

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            done = maintenance.run()
        days = settings.KRONIAM.audit_retention_days
        self.stdout.write(
            f"Borrado: {done.sessions} sesiones, {done.links} enlaces, {done.issued} códigos "
            f"o tokens y {done.attempts} contadores caducados; {done.events} hechos de auditoría "
            f"con más de {days} días."
        )
