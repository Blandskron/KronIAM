"""Direcciones que registra una aplicación."""

from collections.abc import Iterable
from urllib.parse import SplitResult, urlsplit

from django.core.exceptions import ValidationError

from core.config import LOCAL_HOSTS


def validate_redirects(uris: Iterable[str], field: str = "redirect_uris") -> None:
    """Retornos completos, sin comodines, y ``http`` solo para la propia máquina."""
    problems = [message for uri in uris if (message := _problem(uri))]
    if problems:
        raise ValidationError({field: problems})


def validate_resource(value: str) -> None:
    if message := _problem(value):
        raise ValidationError(message)


def only_this_machine(uris: Iterable[str]) -> bool:
    return all(uri.startswith("https://") or _is_local(urlsplit(uri)) for uri in uris)


def _problem(uri: str) -> str | None:
    try:
        parts = urlsplit(uri)
        valid = bool(parts.hostname) and parts.port != 0
    except ValueError:
        return f"'{uri}' no es una dirección válida."
    if not valid or not uri.isascii() or not uri.isprintable() or " " in uri:
        return f"'{uri}' no es una dirección válida."
    if parts.scheme != "https" and not (parts.scheme == "http" and _is_local(parts)):
        return f"'{uri}' debe usar https:// salvo en localhost."
    if "#" in uri or "@" in parts.netloc or "*" in uri or "\\" in uri:
        return f"'{uri}' no puede llevar fragmento, credenciales ni comodines."
    return None


def _is_local(parts: SplitResult) -> bool:
    return parts.hostname in {host.strip("[]") for host in LOCAL_HOSTS}
