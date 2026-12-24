from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from audit.services import CLI
from capabilities import services
from capabilities.catalog import CATALOG
from capabilities.manifest import ManifestError, apply, read
from installation.management.errors import readable_errors
from installation.services import Status, status


class Command(BaseCommand):
    help = "Consulta y aplica las capacidades, y vuelve a la última configuración que funcionó."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("list", help="Estado de cada capacidad.")
        declared = actions.add_parser(
            "apply",
            help="Deja las capacidades como dice un archivo TOML. Repetirlo no cambia nada.",
        )
        declared.add_argument("manifest", type=Path, help="Archivo TOML, sin secretos.")
        rollback = actions.add_parser(
            "rollback", help="Vuelve a la última configuración que funcionó y la usa."
        )
        rollback.add_argument("capability", choices=sorted(CATALOG))

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            if options["action"] == "list":
                for item in services.statuses():
                    self.stdout.write(f"{item.capability.code}: {item.state.value}")
                    for reason in item.reasons:
                        self.stdout.write(f"  {reason}")
                return
            if options["action"] == "apply":
                self._apply(options["manifest"])
                return
            try:
                revision = services.restore(CATALOG[options["capability"]], CLI)
            except services.CapabilityError as error:
                raise CommandError(str(error)) from None
        self.stdout.write(
            f"Recuperada la configuración del {revision.created_at:%Y-%m-%d %H:%M} UTC."
        )

    def _apply(self, path: Path) -> None:
        if status() is not Status.INITIALIZED:
            raise CommandError("La instancia no está inicializada: usa antes create-owner.")
        try:
            result = apply(read(path))
        except ManifestError as error:
            raise CommandError(str(error)) from None
        for line in result.changes or ["Sin cambios."]:
            self.stdout.write(line)
        for line in result.notices:
            self.stdout.write(f"Aviso: {line}")
        for line in result.pending:
            self.stdout.write(f"Pendiente: {line}")
