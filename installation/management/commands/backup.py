from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from installation import backup
from installation.management import passwords
from installation.management.errors import readable_errors


class Command(BaseCommand):
    help = "Copia, comprueba y restaura una instalación con SQLite."
    # Restaurar y comprobar funcionan sin instalación previa.
    requires_system_checks = ()

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        for name, text in (
            ("create", "Crea una copia cifrada con una contraseña."),
            ("verify", "Comprueba que una copia está íntegra y se puede restaurar."),
            ("restore", "Restaura una copia en un volumen vacío."),
        ):
            # Con abreviaturas, ``--password X`` valdría por ``--password-file X``.
            action = actions.add_parser(name, help=text, allow_abbrev=False)
            action.add_argument("file", type=Path, help="Archivo de la copia.")
            passwords.add_argument(action)

    def handle(self, *args: Any, **options: Any) -> None:
        action, file = options["action"], options["file"]
        try:
            with readable_errors(needs_keys=action == "create"):
                password = passwords.obtain(options["password_file"], repeat=action == "create")
                match action:
                    case "create":
                        summary = backup.create(file, password)
                        text = "Copia creada y comprobada. No sirve sin su contraseña."
                    case "verify":
                        summary = backup.verify(file, password)
                        text = "La copia está íntegra y se puede restaurar."
                    case _:
                        summary = backup.restore(file, password)
                        text = "Restaurada. Las sesiones y los enlaces anteriores ya no valen."
        except backup.BackupError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(text)
        self.stdout.write(
            f"Instancia {summary.instance_id}, copiada el {summary.created_at:%Y-%m-%d %H:%M} UTC "
            f"con KronIAM {summary.version}"
        )
