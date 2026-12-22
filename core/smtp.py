"""Datos de un servidor SMTP: los mismos si llegan del despliegue o de la consola.

Cada función devuelve el valor normalizado o lanza ``ValueError`` con lo que "debe ser". No
repite el valor.
"""

from collections.abc import Callable, Mapping
from email.utils import formataddr, parseaddr
from ipaddress import ip_address

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from core.hosts import HOSTNAME

# Cifrado y su puerto habitual.
PORTS = {"starttls": "587", "tls": "465", "none": "25"}


def clean_host(value: str) -> str:
    host = value.strip().lower()
    try:
        return str(ip_address(host))
    except ValueError:
        if len(host) > 253 or not HOSTNAME.fullmatch(host):
            raise ValueError("debe ser un nombre de servidor o una IP, sin puerto") from None
    return host


def clean_port(value: str) -> str:
    port = value.strip()
    if not (port.isascii() and port.isdigit() and len(port) < 6 and 0 < int(port) < 65536):
        raise ValueError("debe ser un número entre 1 y 65535")
    return str(int(port))


def clean_security(value: str) -> str:
    if value not in PORTS:
        raise ValueError(f"debe ser uno de: {', '.join(PORTS)}")
    return value


def clean_username(value: str) -> str:
    return _printable(value.strip())


def clean_password(value: str) -> str:
    return _printable(value)


def clean_sender(value: str) -> str:
    """Una dirección, o ``Nombre <dirección>`` para que el mensaje no diga «KronIAM»."""
    sender = value.strip()
    name, address = parseaddr(sender) if sender.endswith(">") else ("", sender)
    try:
        validate_email(address)
    except ValidationError:
        raise ValueError("debe ser una dirección de correo, o Nombre <dirección>") from None
    _printable(sender)
    return formataddr((name, address)) if name else address


def _printable(value: str) -> str:
    # ``smtplib`` solo envía ASCII, y un salto de línea sería otra orden.
    if len(value) > 1024 or not value.isascii() or not (value.isprintable() or not value):
        raise ValueError("debe tener solo letras, cifras y signos ASCII")
    return value


def problems(values: Mapping[str, str]) -> dict[str, str]:
    """Lo que falla entre campos que por separado son válidos."""
    if values["username"] and not values["password"]:
        return {"password": "hace falta si hay usuario"}
    if values["password"] and not values["username"]:
        return {"username": "hace falta si hay contraseña"}
    if values["username"] and values["security"] == "none":
        return {"security": "tiene que haberlo si hay contraseña: viajaría a la vista"}
    return {}


FIELDS: dict[str, Callable[[str], str]] = {
    "host": clean_host,
    "port": clean_port,
    "security": clean_security,
    "username": clean_username,
    "password": clean_password,
    "sender": clean_sender,
}
