"""Proceso real, con la configuración del producto y un servidor HTTP."""

import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

SENTINEL = "centinela-91bc"
SERVE = """
import sys
from wsgiref.simple_server import make_server
from kroniam.wsgi import application
make_server("127.0.0.1", int(sys.argv[1]), application).serve_forever()
"""


def environment(**extra: str) -> dict[str, str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "KRONIAM_"))}
    return clean | {"PYTHONUTF8": "1"} | extra


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def get(port: int, path: str, **headers: str) -> int:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request("GET", path, headers=headers)
        return connection.getresponse().status
    finally:
        connection.close()


@contextmanager
def server(log: Path, **extra: str) -> Iterator[int]:
    port = free_port()
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-c", SERVE, str(port)],
            env=environment(**extra),
            stdout=output,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(150):
                try:
                    get(port, "/health/live")
                    break
                except OSError:
                    assert process.poll() is None, "el servidor terminó"
                    time.sleep(0.1)
            yield port
        finally:
            process.terminate()
            process.wait(10)


def test_ready_after_migrating_and_sqlite_uses_wal(tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    with server(tmp_path / "log", **data) as port:
        assert get(port, "/health/ready") == 503
        subprocess.run(
            [sys.executable, "-m", "kroniam", "migrate", "--verbosity", "0"],
            env=environment(**data),
            check=True,
            timeout=60,
        )
        assert get(port, "/health/ready") == 200

    with closing(sqlite3.connect(tmp_path / "kroniam.sqlite3")) as database:
        assert database.execute("PRAGMA journal_mode").fetchone() == ("wal",)


@pytest.mark.parametrize("engine", ["sqlite", "postgresql"])
def test_without_database_live_is_200_and_ready_503(tmp_path: Path, engine: str) -> None:
    extra = {"KRONIAM_DATA_DIR": str(tmp_path / "ausente")}
    if engine == "postgresql":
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

    with server(log, KRONIAM_DATA_DIR=str(tmp_path), KRONIAM_LOG_LEVEL="DEBUG") as port:
        secrets = {"Authorization": f"Bearer {SENTINEL}", "Cookie": f"sessionid={SENTINEL}"}
        assert get(port, f"/{SENTINEL}?code={SENTINEL}", **secrets) == 404
        assert get(port, "/", Host="malo.example") == 400
        assert get(port, f"/health/live?password={SENTINEL}", **secrets) == 200

    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    requests = [e for e in entries if e["logger"] == "kroniam.request"]
    assert [e["status_code"] for e in requests][-3:] == [404, 400, 200]
    assert requests[-1]["route"] == "health/live"
    assert len({e["request_id"] for e in requests}) == len(requests)
    assert SENTINEL not in log.read_text(encoding="utf-8")


def test_command_stops_with_a_readable_error() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "kroniam", "check"],
        env=environment(KRONIAM_PROFILE="production"),
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )

    assert result.returncode == 1
    assert "KRONIAM_PUBLIC_URL" in result.stderr
    assert "KRONIAM_DATABASE_URL" in result.stderr
    assert "Traceback" not in result.stderr
