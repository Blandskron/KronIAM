import logging
import socket
from typing import Any

from django.conf import settings
from django.core.management.base import CommandError, CommandParser
from django.core.servers import basehttp
from django.core.wsgi import get_wsgi_application

from core.config import Profile
from installation import maintenance
from installation.management.commands import serve


class Command(serve.Command):
    help = "Prepara y levanta KronIAM desde el código, solo para este equipo."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--port", type=int, default=8080, help="Por defecto, 8080.")

    def handle(self, *args: Any, **options: Any) -> None:
        config, port = settings.KRONIAM, options["port"]
        if config.profile is Profile.PRODUCTION or (config.public_url or "").startswith("https:"):
            raise CommandError("'kroniam local' es solo para probar. Usa 'kroniam serve'.")
        # Windows deja que dos programas escuchen a la vez en el mismo puerto.
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise CommandError(f"El puerto {port} está ocupado. Elige otro con --port.")
        self.prepare(port)
        self.stderr.write(f"KronIAM en http://localhost:{port}. Ctrl+C lo detiene.")
        # Escribe las rutas enteras, y algunas son secretas. Ya lo hace RequestLogMiddleware.
        logging.getLogger("django.server").disabled = True
        maintenance.keep_running()
        try:
            basehttp.run("127.0.0.1", port, get_wsgi_application(), threading=True)
        except KeyboardInterrupt:
            self.stderr.write("KronIAM detenido.")
