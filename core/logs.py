"""Registros JSON por salida estándar, con los secretos y los correos ocultos.

Se ocultan los valores cuyo nombre los delata y los formatos conocidos. Un secreto
suelto en un texto, sin nombre al lado, no se puede reconocer: no debe registrarse.
"""

import json
import logging
import re
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

HIDDEN = "[oculto]"

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
# La traza de quien llama (W3C Trace Context). La escribe el cliente: sirve para buscar, no prueba
# nada. La identidad de la petición es siempre ``request_id``.
trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)

SENSITIVE_WORDS = frozenset(
    {
        "assertion",
        "authorization",
        "code",
        "codes",
        "contraseña",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "csrftoken",
        "key",
        "keys",
        "otp",
        "passwd",
        "password",
        "passwords",
        "pin",
        "pwd",
        "secret",
        "secrets",
        "sessionid",
        "token",
        "tokens",
    }
)
NOT_SENSITIVE = frozenset({"status_code", "error_code", "exit_code", "key_id"})

_WORDS = re.compile(r"[^\W_]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_HEADER = re.compile(
    r"(?i)\b((?:proxy-)?authorization|(?:set-)?cookie)(['\"]?[ \t]*[:=][ \t]*)[^\r\n]+"
)
_BEARER = re.compile(r"(?i)\b(bearer[ \t]+)[\w.~+/=-]+")
_URL_PASSWORD = re.compile(r"(://[^\s/:@]*:)[^\s@]+@")
_JWT = re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*")
# Un error de la base cita el valor repetido, que puede ser el correo de una persona.
_EMAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]{1,64}@(?:[\w-]+\.)+[^\W\d_][\w-]+")
_NAME = re.compile(r"([\w-]+)['\"]?[ \t]*[:=][ \t]*")
_VALUE = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|[^\s&]+")
_GUNICORN_REQUEST = re.compile(
    r"Error handling request|Invalid request from ip=[^\s:]*(:+[^\s:]+)*"
)
_STANDARD = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


def is_sensitive(name: str) -> bool:
    normalized = _CAMEL.sub("_", name).lower().replace("-", "_")
    return normalized not in NOT_SENSITIVE and not SENSITIVE_WORDS.isdisjoint(
        _WORDS.findall(normalized)
    )


def redact_text(text: str) -> str:
    text = _HEADER.sub(rf"\1\2{HIDDEN}", text)
    text = _BEARER.sub(rf"\1{HIDDEN}", text)
    text = _URL_PASSWORD.sub(rf"\1{HIDDEN}@", text)
    text = _JWT.sub(HIDDEN, text)
    return _EMAIL.sub(HIDDEN, _redact_pairs(text))


def _redact_pairs(text: str) -> str:
    """Oculta el valor de ``nombre=valor`` y ``nombre: valor`` si el nombre es sensible."""
    parts: list[str] = []
    position = 0
    while name := _NAME.search(text, position):
        parts.append(text[position : name.end()])
        position = name.end()
        if is_sensitive(name[1]) and (value := _VALUE.match(text, position)):
            parts.append(HIDDEN)
            position = value.end()
    return "".join([*parts, text[position:]])


def redact(value: Any) -> Any:
    """Copia serializable de ``value`` sin secretos. De otros objetos solo queda su tipo."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {str(k): HIDDEN if is_sensitive(str(k)) else redact(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [redact(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return f"<{type(value).__name__}>"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": self._message(record),
        }
        if current := request_id.get():
            entry["request_id"] = current
        if trace := trace_id.get():
            entry["trace_id"] = trace
        for name, value in vars(record).items():
            if name not in _STANDARD and name not in entry and name != "request":
                entry[name] = HIDDEN if is_sensitive(name) else redact(value)
        if record.exc_info:
            entry["exception"] = redact_text(self.formatException(record.exc_info))
        # Solo ASCII: válido con cualquier codificación de la salida estándar.
        return json.dumps(entry)

    @staticmethod
    def _message(record: logging.LogRecord) -> str:
        if isinstance(record.args, Mapping):
            try:
                message = str(record.msg) % redact(record.args)
            except TypeError, ValueError:
                message = str(record.msg)
        else:
            message = record.getMessage()
        if record.name == "gunicorn.error" and (text := _GUNICORN_REQUEST.match(message)):
            # Detrás va la URL completa o lo que envió el cliente, con sus secretos.
            message = text[0]
        # Django escribe la ruta completa, que puede llevar un enlace de un solo uso.
        path = getattr(getattr(record, "request", None), "path", None)
        if path and path != "/":
            message = message.replace(path, "[ruta]")
        return redact_text(message)


def logging_config(level: str) -> dict[str, Any]:
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": JsonFormatter}},
        "handlers": {
            "stdout": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
                "formatter": "json",
            }
        },
        "root": {"handlers": ["stdout"], "level": level},
        "loggers": {
            "django": {"handlers": [], "level": "INFO", "propagate": True},
            # Registra los parámetros de cada consulta.
            "django.db.backends": {"level": "WARNING"},
            # Repite cada petición con su cadena de consulta.
            "django.server": {"handlers": [], "level": "ERROR", "propagate": True},
        },
    }
