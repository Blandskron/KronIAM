"""Servidor y órdenes reales, cada uno en su proceso."""

import http.client
import http.cookiejar
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MANAGE = str(Path(__file__).parent.parent / "manage.py")
SERVE = """
import sys
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, make_server
from config.wsgi import application
# Con hilos: un navegador abre conexiones por adelantado, y una sin usar bloquearía las demás.
class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True
make_server("127.0.0.1", int(sys.argv[1]), application, Server).serve_forever()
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
    port = int(extra.pop("TEST_PORT", "0")) or free_port()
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
                # En un puerto libre Windows puede conectar consigo mismo.
                except OSError, http.client.HTTPException:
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
        # Migrar son 90 pasos: medio minuto en un portátil, y más si hace otras cosas a la vez.
        timeout=180,
    )


class Browser:
    """Cliente con cookies que rellena formularios."""

    def __init__(self, port: int) -> None:
        self.base = f"http://localhost:{port}"
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def get(self, path: str) -> str:
        with self.opener.open(self.base + path, timeout=20) as response:
            return str(response.read().decode())

    def post(self, path: str, **data: str) -> str:
        token = re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', self.get(path))
        assert token
        form = urllib.parse.urlencode(data | {"csrfmiddlewaretoken": token[1]}).encode()
        with self.opener.open(self.base + path, form, timeout=20) as response:
            return str(response.read().decode())
