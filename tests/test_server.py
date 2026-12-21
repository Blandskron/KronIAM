"""Proceso real, con la configuración del producto y un servidor HTTP."""

import http.client
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from running import MANAGE, environment, free_port, get, kroniam, migrate, server

from core import keys
from core.config import load

SENTINEL = "centinela-91bc"


def create_keys(folder: Path) -> None:
    keys.ensure(load({"KRONIAM_DATA_DIR": str(folder)}), lambda: False)


def test_server_does_not_start_without_keys(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import config.wsgi"],
        env=environment(KRONIAM_DATA_DIR=str(tmp_path)),
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )

    assert result.returncode != 0
    assert "Faltan las claves de la instancia" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_lost_keys_are_not_replaced(tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    assert migrate(**data).returncode == 0
    shutil.rmtree(tmp_path / "keys")
    (tmp_path / "instance.json").unlink()

    result = migrate(**data)

    assert result.returncode != 0
    assert "falta alguna de sus claves" in result.stderr
    assert not (tmp_path / "keys").exists()


def test_new_installation_with_a_mounted_code(tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    # La primera migración crea las claves y ya las necesita para guardar el código.
    first = migrate(KRONIAM_SETUP_CODE="codigo-montado-" + SENTINEL, **data)
    assert first.returncode == 0
    assert SENTINEL not in first.stdout + first.stderr

    result = kroniam("setup-code", **data)

    assert result.returncode == 0
    assert len(result.stdout.strip()) == 34
    assert "Caduca en 30 minutos" in result.stderr


def test_unreachable_database_creates_no_keys(tmp_path: Path) -> None:
    url = f"postgresql://u:{SENTINEL}@127.0.0.1:{free_port()}/d"

    result = migrate(KRONIAM_DATA_DIR=str(tmp_path), KRONIAM_DATABASE_URL=url)

    assert result.returncode != 0
    assert "Base de datos inaccesible" in result.stderr
    assert SENTINEL not in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_ready_after_migrating_and_sqlite_uses_wal(tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    create_keys(tmp_path)
    with server(tmp_path / "log", **data) as port:
        assert get(port, "/health/ready") == 503
        assert migrate(**data).returncode == 0
        assert get(port, "/health/ready") == 200

    with closing(sqlite3.connect(tmp_path / "kroniam.sqlite3")) as database:
        assert database.execute("PRAGMA journal_mode").fetchone() == ("wal",)


@pytest.mark.parametrize("engine", ["sqlite", "postgresql"])
def test_without_database_live_is_200_and_ready_503(tmp_path: Path, engine: str) -> None:
    extra = {"KRONIAM_DATA_DIR": str(tmp_path)}
    create_keys(tmp_path)
    if engine == "sqlite":
        (tmp_path / "kroniam.sqlite3").mkdir()
    else:
        url = f"postgresql://u:{SENTINEL}@127.0.0.1:{free_port()}/d"
        extra["KRONIAM_DATABASE_URL"] = url
    log = tmp_path / "log"

    with server(log, **extra) as port:
        assert get(port, "/health/live") == 200
        assert get(port, "/health/ready") == 503

    text = log.read_text(encoding="utf-8")
    assert "base de datos inaccesible" in text
    assert SENTINEL not in text


def test_logs_are_json_without_secrets(tmp_path: Path) -> None:
    log = tmp_path / "log"
    create_keys(tmp_path)

    with server(log, KRONIAM_DATA_DIR=str(tmp_path), KRONIAM_LOG_LEVEL="DEBUG") as port:
        secrets = {"Authorization": f"Bearer {SENTINEL}", "Cookie": f"sessionid={SENTINEL}"}
        assert get(port, f"/{SENTINEL}?code={SENTINEL}", **secrets) == 503
        assert get(port, "/", Host="malo.example") == 400
        assert get(port, f"/health/live?password={SENTINEL}", **secrets) == 200

    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    requests = [e for e in entries if e["logger"] == "kroniam.request"]
    assert [e["status_code"] for e in requests][-3:] == [503, 400, 200]
    assert requests[-1]["route"] == "health/live"
    assert len({e["request_id"] for e in requests}) == len(requests)
    assert SENTINEL not in log.read_text(encoding="utf-8")


def test_command_stops_with_a_readable_error() -> None:
    result = subprocess.run(
        [sys.executable, MANAGE, "check"],
        env=environment(KRONIAM_PROFILE="production"),
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )

    assert result.returncode == 1
    assert "KRONIAM_PUBLIC_URL" in result.stderr
    assert "KRONIAM_DATABASE_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_https_deployment_sends_protected_cookies(tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path), "KRONIAM_PUBLIC_URL": "https://id.example.org"}
    assert migrate(**data).returncode == 0
    with server(tmp_path / "log", **data) as port:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        with closing(connection):
            connection.request("GET", "/setup/", headers={"Host": "id.example.org"})
            response = connection.getresponse()
            cookie = response.getheader("Set-Cookie") or ""

    assert response.status == 200
    assert cookie.startswith("__Host-kroniam_csrf=")
    assert {"Secure", "HttpOnly", "Path=/"} <= {part.strip() for part in cookie.split(";")}
    assert "Domain" not in cookie


def test_rotating_the_signing_key_needs_no_restart(tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path), "KRONIAM_PUBLIC_URL": "http://localhost:8080"}
    assert migrate(**data).returncode == 0
    (tmp_path / "password").write_text("caballo grapa correcto bateria", encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "a@x.org", "--password-file", str(tmp_path / "password")),
        **data,
    )
    assert created.returncode == 0, created.stderr

    def published(port: int) -> list[str]:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        with closing(connection):
            connection.request("GET", "/oauth/jwks.json", headers={"Host": "localhost"})
            keys = json.load(connection.getresponse())["keys"]
        return [key["kid"] for key in keys]

    with server(tmp_path / "log", **data) as port:
        first = published(port)
        planned = kroniam("keys", "rotate", **data)
        assert planned.returncode == 0, planned.stderr
        assert published(port) == [*first, planned.stdout.split()[0]]
        again = kroniam("keys", "rotate", **data)
        assert again.returncode == 1
        assert "Traceback" not in again.stderr
        urgent = kroniam("keys", "rotate", "--compromised", **data)
        assert published(port) == [urgent.stdout.split()[0]]
