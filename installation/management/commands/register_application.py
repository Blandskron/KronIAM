from datetime import timedelta
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from applications.manifest import ManifestError, apply, read
from applications.services import SECRET_OVERLAP
from installation.management.errors import readable_errors
from installation.services import Status, public_url, status


class Command(BaseCommand):
    help = (
        "Registra o actualiza una aplicación según un manifiesto TOML. Repetirlo no cambia "
        "nada; sin --prune no retira nada."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("manifest", type=Path, help="Archivo TOML, sin secretos.")
        parser.add_argument(
            "--prune",
            action="store_true",
            help="Retira los roles y desactiva los clientes que no estén en el manifiesto.",
        )
        parser.add_argument(
            "--renew-secret",
            action="append",
            default=[],
            metavar="CLIENTE",
            help="Crea otro secreto para ese cliente. El anterior deja de valer.",
        )
        parser.add_argument(
            "--keep-previous",
            type=int,
            default=0,
            metavar="HORAS",
            help="Horas que sigue valiendo el secreto anterior si cambia, 24 como mucho.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        keep = timedelta(hours=options["keep_previous"])
        if not timedelta() <= keep <= SECRET_OVERLAP:
            raise CommandError("--keep-previous admite de 0 a 24 horas.")
        with readable_errors():
            if status() is not Status.INITIALIZED:
                raise CommandError("La instancia no está inicializada: usa antes create-owner.")
            try:
                manifest = read(options["manifest"])
                result = apply(
                    manifest,
                    prune=options["prune"],
                    renew=frozenset(options["renew_secret"]),
                    keep=keep,
                )
            except ManifestError as error:
                raise CommandError(str(error)) from None
        for line in result.changes or ["Sin cambios."]:
            self.stdout.write(line)
        for line in result.notices:
            self.stdout.write(f"Aviso: {line}")
        self.stdout.write(f"Issuer: {public_url() or 'sin URL pública todavía'}")
        for name, client_id in result.client_ids.items():
            self.stdout.write(f"Cliente {name}: client_id {client_id}")
