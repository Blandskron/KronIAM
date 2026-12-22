"""Chromium, Firefox y WebKit en la imagen oficial de Playwright.

Los mismos navegadores y las mismas fuentes en cualquier equipo: sin eso, las capturas de
referencia cambiarían de uno a otro.
"""

import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.metadata import version

from containers import docker
from playwright.sync_api import Browser, Playwright


@contextmanager
def running() -> Iterator[str]:
    release = version("playwright")
    name = f"kroniam-test-engines-{uuid.uuid4().hex[:8]}"
    docker(
        *("run", "--detach", "--rm", "--init", "--ipc=host", "--name", name),
        *("--publish=127.0.0.1::3000", "--user=pwuser", "--workdir=/home/pwuser"),
        f"mcr.microsoft.com/playwright:v{release}-noble",
        *("npx", "-y", f"playwright@{release}", "run-server", "--port=3000", "--host=0.0.0.0"),
    )
    try:
        port = docker("port", name, "3000/tcp").strip().rpartition(":")[2]
        for _ in range(240):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2):
                    break
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(0.5)
        yield f"ws://127.0.0.1:{port}/"
    finally:
        docker("rm", "--force", name, check=False)


def connect(playwright: Playwright, engine: str, address: str) -> Browser:
    kind = {
        "chromium": playwright.chromium,
        "firefox": playwright.firefox,
        "webkit": playwright.webkit,
    }[engine]
    # El navegador llega al servidor de la prueba, que solo escucha en este equipo.
    return kind.connect(address, expose_network="<loopback>")
