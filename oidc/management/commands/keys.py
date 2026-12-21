from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from core import signing
from installation.management.errors import readable_errors
from oidc.services import rotate_key


class Command(BaseCommand):
    help = "Muestra y cambia las claves con las que KronIAM firma."

    def add_arguments(self, parser: CommandParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("list", help="Claves publicadas y cuál firma.")
        rotate = actions.add_parser("rotate", help="Crea otra clave. No hace falta reiniciar.")
        rotate.add_argument(
            "--compromised",
            action="store_true",
            help="La actual se ha filtrado: deja de valer ahora, con todo lo que firmó.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            if options["action"] == "rotate":
                self._rotate(options["compromised"])
            else:
                self._list()

    def _rotate(self, compromised: bool) -> None:
        try:
            key = rotate_key(compromised=compromised)
        except signing.RotationPendingError as error:
            raise CommandError(str(error)) from None
        if compromised:
            self.stdout.write(f"{key.kid} firma desde ahora. Las anteriores ya no se publican.")
            self.stdout.write(
                "Una aplicación puede recordar la clave filtrada hasta "
                f"{signing.MAX_AGE.total_seconds() / 60:.0f} minutos: reiníciala."
            )
        else:
            self.stdout.write(f"{key.kid} firmará desde {key.signs_from:%Y-%m-%d %H:%M} UTC.")

    def _list(self) -> None:
        current = signing.active().thumbprint()
        for row, _ in signing.published():
            if row.kid == current:
                state = "firma"
            elif row.signs_from > timezone.now():
                state = "siguiente"
            else:
                state = "retirándose"
            self.stdout.write(f"{row.kid}  {state}  desde {row.signs_from:%Y-%m-%d %H:%M} UTC")
