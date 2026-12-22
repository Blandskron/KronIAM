from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from installation.management.errors import readable_errors
from installation.services import issue_code, setup_link


class Command(BaseCommand):
    help = "Genera el código para inicializar la instancia desde el navegador."

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            code, expires_at = issue_code()
        # Solo el código va a la salida estándar. No se guarda ni se puede volver a mostrar.
        self.stdout.write(code)
        minutes = round((expires_at - timezone.now()).total_seconds() / 60)
        self.stderr.write(f"Caduca en {minutes} minutos e invalida cualquier código anterior.")
        self.stderr.write(f"Escríbelo en {setup_link('').partition('?')[0]}")
