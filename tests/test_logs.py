import json
import logging
import sys
from typing import Any

import pytest
from django.http import HttpRequest

from core.logs import HIDDEN, JsonFormatter, is_sensitive

SENTINEL = "centinela-7f3a"


def render(message: object, *args: object, **extra: Any) -> dict[str, Any]:
    record = logging.makeLogRecord(
        {"msg": message, "args": args, "levelname": "INFO", "name": "prueba", **extra}
    )
    entry: dict[str, Any] = json.loads(JsonFormatter().format(record))
    return entry


@pytest.mark.parametrize(
    "text",
    [
        f"Authorization: Bearer {SENTINEL}",
        f"authorization=Basic {SENTINEL}",
        f"{{'Authorization': 'Basic {SENTINEL}', 'x': 1}}",
        f"Cookie: a=1; sessionid={SENTINEL}",
        f"Set-Cookie: sid={SENTINEL}; Path=/",
        f"enviado Bearer {SENTINEL}",
        f"password={SENTINEL}",
        f"password=a,{SENTINEL}",
        f"user=ana,password={SENTINEL}",
        f"contraseña: {SENTINEL}",
        f'{{"new_password": "con espacios {SENTINEL}"}}',
        f"/callback?state=1&code={SENTINEL}&x=2",
        f"setup-code = {SENTINEL}",
        f"clientSecret={SENTINEL}",
        f"postgresql://u:{SENTINEL}@h/d",
        f"client_assertion={SENTINEL}&x=1",
        f"suelto eyJhbGciOiJub25lIn0.{SENTINEL}.c2ln fin",
        f"DETAIL:  Key (email)=({SENTINEL}@example.org) already exists.",
        f"fallo con ana+{SENTINEL}@correo.example.org",
    ],
)
def test_secrets_in_text_are_hidden(text: str) -> None:
    entry = render(text)

    assert SENTINEL not in json.dumps(entry)
    assert HIDDEN in entry["message"]


def test_secrets_in_arguments_are_hidden() -> None:
    assert SENTINEL not in json.dumps(render("password=%s", SENTINEL))
    record = logging.LogRecord("x", 20, "", 0, "%(token)s", ({"token": SENTINEL},), None)
    assert SENTINEL not in JsonFormatter().format(record)


def test_secrets_in_nested_fields_are_hidden() -> None:
    entry = render(
        "x",
        password=SENTINEL,
        data={"user": "ana", "items": [{"apiKey": SENTINEL}], "headers": {"Cookie": SENTINEL}},
        body=object(),
    )

    assert SENTINEL not in json.dumps(entry)
    assert entry["data"]["user"] == "ana"
    assert entry["body"] == "<object>"


def test_secrets_in_exceptions_are_hidden() -> None:
    try:
        raise ValueError(f"token={SENTINEL}")
    except ValueError:
        entry = render("fallo", exc_info=sys.exc_info())

    assert "ValueError" in entry["exception"]
    assert SENTINEL not in entry["exception"]


def test_emails_in_exceptions_are_hidden() -> None:
    """PostgreSQL cita el valor repetido en el error, y Django registra ese error entero."""
    try:
        raise ValueError(f"DETAIL:  Key (email)=({SENTINEL}@example.org) already exists.")
    except ValueError:
        entry = render("fallo", exc_info=sys.exc_info())

    assert "already exists" in entry["exception"]
    assert SENTINEL not in entry["exception"]


def test_request_path_is_hidden() -> None:
    request = HttpRequest()
    request.path = f"/recover/{SENTINEL}"

    entry = render("%s: %s", "Not Found", request.path, request=request)

    assert entry["message"] == "Not Found: [ruta]"
    assert "request" not in entry


def test_ordinary_text_is_kept() -> None:
    text = "status_code=200 method=GET, duración: 3 ms; basic configuration, kds@1.2 y a@b"

    assert render(text, status_code=200) | {"time": ""} == {
        "time": "",
        "level": "INFO",
        "logger": "prueba",
        "message": text,
        "status_code": 200,
    }


def test_one_ascii_line_per_record() -> None:
    record = logging.makeLogRecord({"msg": 'petición\n{"level": "falso"}'})

    line = JsonFormatter().format(record)

    assert "\n" not in line
    assert line.isascii()


@pytest.mark.parametrize("name", ["status_code", "tokenizer", "author", "monkey", "key_id"])
def test_similar_names_are_not_sensitive(name: str) -> None:
    assert not is_sensitive(name)
