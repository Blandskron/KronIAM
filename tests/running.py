"""Servidor y órdenes reales, cada uno en su proceso."""

import http.client
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MANAGE = str(Path(__file__).parent.parent / "manage.py")
SERVE = """
import sys
from wsgiref.simple_server import make_server
from config.wsgi import application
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


def migrate(**extra: str) -> subprocess.CompletedProcess[str]:
    return kroniam("migrate", "--verbosity", "0", **extra)


def kroniam(*arguments: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, MANAGE, *arguments],
        env=environment(**extra),
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
