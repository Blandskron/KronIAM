import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from importing.services import ImportingError, apply
from installation.management.errors import readable_errors
from installation.services import Status, status

WORDS = {
    "created": "nuevos",
    "updated": "ampliados",
    "unchanged": "sin cambios",
    "suspended": "suspendidos",
    "conflict": "con conflicto",
}


class Command(BaseCommand):
    help = (
        "Importa personas, organizaciones, membresías y vínculos de un archivo JSONL. Todo o "
        "nada; repetirlo no duplica. Escribe una línea JSON por registro, con su identificador."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "file",
            type=Path,
            help="Archivo JSONL sin contraseñas ni secretos, o - para leer la entrada.",
        )
        parser.add_argument(
            "--source",
            required=True,
            metavar="ORIGEN",
            help="Nombre del sistema de origen. El mismo en cada repetición.",
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Dice qué pasaría, sin escribir nada."
        )
        parser.add_argument(
            "--suspend-missing",
            action="store_true",
            help="Suspende a quien se importó de este origen y ya no está en el archivo.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        with readable_errors():
            if status() is not Status.INITIALIZED:
                raise CommandError("La instancia no está inicializada: usa antes create-owner.")
            try:
                outcomes = apply(
                    options["file"],
                    options["source"],
                    dry_run=options["dry_run"],
                    suspend_missing=options["suspend_missing"],
                )
            except ImportingError as error:
                raise CommandError(str(error)) from None
        for outcome in outcomes:
            self.stdout.write(json.dumps(asdict(outcome), ensure_ascii=False))
        counts = Counter(outcome.result for outcome in outcomes)
        summary = ", ".join(f"{counts[key]} {word}" for key, word in WORDS.items() if counts[key])
        if counts["conflict"]:
            raise CommandError(f"No se ha importado nada: {summary}.")
        prefix = "Ensayo, no se ha escrito nada" if options["dry_run"] else "Importado"
        self.stderr.write(f"{prefix}: {summary}.")
