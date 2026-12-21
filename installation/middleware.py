import logging

from django.db import Error, InterfaceError, OperationalError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core.config import ConfigurationError
from core.middleware import HEALTH_PATHS, GetResponse
from installation.services import Status, status

logger = logging.getLogger("kroniam.installation")


class InstallationMiddleware:
    """Mientras no está inicializada solo responden el asistente, los estáticos y la salud."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response
        # Inicializada no tiene vuelta atrás: basta comprobarlo una vez por proceso.
        self.initialized = False

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if self.initialized or request.path in HEALTH_PATHS:
            return self.get_response(request)
        try:
            current = status()
        except (Error, ConfigurationError) as error:
            return self._unavailable(request, error)
        if current is Status.INITIALIZED:
            self.initialized = True
            return self.get_response(request)
        if current is Status.BLOCKED:
            return self._message(
                request,
                "Instalación bloqueada",
                "La base de datos no corresponde a este volumen. "
                "Quien administra el servidor debe restaurar la base correcta.",
            )
        setup = reverse("setup")
        if request.path in {setup, reverse("theme")}:
            return self.get_response(request)
        if request.path == "/":
            return redirect(setup)
        return self._message(
            request, "KronIAM aún no está listo", f"Termina la instalación en {setup}."
        )

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if isinstance(exception, OperationalError | InterfaceError):
            return self._unavailable(request, exception)
        return None

    def _unavailable(self, request: HttpRequest, error: Exception) -> HttpResponse:
        # Una base que no responde nunca se interpreta como «sin inicializar».
        logger.error("Servicio no disponible", extra={"reason": type(error).__name__})
        return self._message(
            request, "Servicio no disponible", "Inténtalo de nuevo en unos minutos."
        )

    @staticmethod
    def _message(request: HttpRequest, title: str, text: str) -> HttpResponse:
        context = {"title": title, "text": text}
        return render(request, "core/message.html", context, status=503)
