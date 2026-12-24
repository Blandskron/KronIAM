"""Correo por el servidor SMTP de cada instalación."""

import smtplib
import socket
import ssl
from contextlib import suppress
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend

from capabilities.definitions import Capability, CheckError, Field, Values
from core import smtp

# Segundos de espera en cada paso de la conexión.
TIMEOUT = 10

FAILURES = {
    "authentication": "El servidor no acepta el usuario o la contraseña.",
    "certificate": "El certificado del servidor no es válido para ese nombre.",
    "connection": "No se puede conectar con el servidor. Revisa el nombre y el puerto.",
    "disconnected": "El servidor cortó la conexión. Revisa el puerto y el cifrado.",
    "name": "No se encuentra ningún servidor con ese nombre.",
    "recipient": "El servidor no acepta enviar a tu dirección.",
    "rejected": "El servidor rechazó el mensaje.",
    "sender": "El servidor no acepta ese remitente.",
    "timeout": "El servidor no responde a tiempo.",
    "tls": "No se pudo cifrar la conexión. Revisa el puerto y el cifrado.",
    "unsupported": "El servidor no admite el cifrado o el acceso elegidos.",
}


def deliver(values: Values, to: str, subject: str, body: str) -> None:
    """Envía un mensaje. Tarda lo que tarde el servidor: nunca dentro de una transacción."""
    connection = EmailBackend(
        host=values["host"],
        port=int(values["port"]),
        username=values["username"],
        password=values["password"],
        use_tls=values["security"] == "starttls",
        use_ssl=values["security"] == "tls",
        timeout=TIMEOUT,
        # Django 6.1 lo pide para usar solo estos valores; la 5.2 no lo mira.
        alias="kroniam",
    )
    name, address = parseaddr(values["sender"])
    sender = formataddr((name or "KronIAM", address))
    try:
        connection.send_messages([EmailMessage(subject, body, sender, [to])])
    except OSError as error:
        # Sin encadenar: el error puede repetir lo que se envió.
        raise CheckError(_reason(error)) from None
    finally:
        # Django la deja abierta si falla al cifrar o al entrar.
        with suppress(OSError):
            connection.close()


def _reason(error: OSError) -> str:
    if isinstance(error.__context__, TimeoutError):
        # ``smtplib`` cuenta un servidor callado como una desconexión.
        return "timeout"
    # El orden importa: todos son ``OSError`` y unos heredan de otros.
    kinds: tuple[tuple[type[OSError], str], ...] = (
        (smtplib.SMTPAuthenticationError, "authentication"),
        (smtplib.SMTPSenderRefused, "sender"),
        (smtplib.SMTPRecipientsRefused, "recipient"),
        (smtplib.SMTPNotSupportedError, "unsupported"),
        (smtplib.SMTPServerDisconnected, "disconnected"),
        (smtplib.SMTPException, "rejected"),
        (ssl.SSLCertVerificationError, "certificate"),
        (ssl.SSLError, "tls"),
        (socket.gaierror, "name"),
        (TimeoutError, "timeout"),
    )
    return next((reason for kind, reason in kinds if isinstance(error, kind)), "connection")


def _check(values: Values, to: str) -> None:
    deliver(
        values,
        to,
        "Prueba de correo de KronIAM",
        "KronIAM puede enviar correo con esta configuración.\n\n"
        "Recibes este mensaje porque pediste la prueba en la consola.\n",
    )


def _deployed() -> Values:
    values: Values = settings.KRONIAM.smtp
    return values


EMAIL = Capability(
    code="email",
    name="Correo SMTP",
    summary=(
        "Conecta tu servidor de correo. Con él, cada persona puede verificar su dirección, "
        "y puedes activar la recuperación, el registro y el código por correo."
    ),
    fields=(
        Field("host", "Servidor", smtp.clean_host, help="Por ejemplo, smtp.example.org."),
        Field("port", "Puerto", smtp.clean_port, default=smtp.PORTS["starttls"]),
        Field(
            "security",
            "Cifrado",
            smtp.clean_security,
            default="starttls",
            choices=(
                ("starttls", "STARTTLS, casi siempre en el puerto 587"),
                ("tls", "TLS desde el principio, casi siempre en el 465"),
                ("none", "Sin cifrar, solo para un servidor propio sin contraseña"),
            ),
        ),
        Field("username", "Usuario", smtp.clean_username, required=False, private=True),
        Field("password", "Contraseña", smtp.clean_password, required=False, secret=True),
        Field(
            "sender",
            "Remitente",
            smtp.clean_sender,
            private=True,
            help="Por ejemplo, KronFlow <hola@example.org>: es lo que verán tus usuarios. "
            "Tu servidor tiene que admitir la dirección.",
        ),
    ),
    check=_check,
    failures=FAILURES,
    deployed=_deployed,
    rule=smtp.problems,
    bound=frozenset({"host", "port", "security", "username"}),
)
