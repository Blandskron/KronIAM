"""Direcciones que registra una aplicación."""

from collections.abc import Iterable
from urllib.parse import urlsplit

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
    return all(uri.startswith("https://") or _is_local(uri) for uri in uris)


def _problem(uri: str) -> str | None:
    try:
        parts = urlsplit(uri)
        valid = bool(parts.hostname) and parts.port != 0
    except ValueError:
        return f"'{uri}' no es una dirección válida."
    if not valid or not uri.isascii() or not uri.isprintable() or " " in uri:
        return f"'{uri}' no es una dirección válida."
    if parts.scheme != "https" and not (parts.scheme == "http" and _is_local(uri)):
        return f"'{uri}' debe usar https:// salvo en localhost."
    if "#" in uri or "@" in parts.netloc or "*" in uri or "\\" in uri:
        return f"'{uri}' no puede llevar fragmento, credenciales ni comodines."
    return None


def _is_local(uri: str) -> bool:
    try:
        found = urlsplit(uri).hostname
    except ValueError:
        return False
    return found in {host.strip("[]") for host in LOCAL_HOSTS}


def origin_of(uri: str) -> str:
    """El origen como lo envía un navegador: esquema y servidor en minúsculas, sin puerto por
    defecto."""
    parts = urlsplit(uri)
    scheme, host = parts.scheme.lower(), (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    default = {"http": 80, "https": 443}.get(scheme)
    port = f":{parts.port}" if parts.port and parts.port != default else ""
    return f"{scheme}://{host}{port}"


def canonical(uri: str) -> str:
    """El recurso con el servidor en minúsculas y sin el puerto por defecto (RFC 3986, 6.2).

    La ruta no se toca: con barra final y sin ella son dos recursos. Lo que no sea una
    dirección se devuelve igual, así que no coincide con ninguno registrado.
    """
    if _problem(uri):
        return uri
    return origin_of(uri) + uri.split("://", 1)[1][len(urlsplit(uri).netloc) :]
