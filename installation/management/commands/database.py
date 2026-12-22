from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from installation.management.errors import readable_errors
from installation.moving import MoveError, move
from installation.startup import StartupError


class Command(BaseCommand):
    help = "Pasa la instalación de SQLite a PostgreSQL."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser(
            "from-sqlite",
            help=(
                "Copia la base de SQLite del volumen en la de KRONIAM_DATABASE_URL, que debe "
                "estar vacía. Con el servidor parado. No modifica el archivo de SQLite."
            ),
        )

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            try:
                counts = move()
            except (MoveError, StartupError) as error:
                raise CommandError(str(error)) from None
        for table, rows in sorted(counts.items()):
            if rows:
                self.stdout.write(f"{rows:>8}  {table}")
        self.stdout.write(f"Copiadas y comprobadas {sum(counts.values())} filas.")
