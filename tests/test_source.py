"""KronIAM levantado desde el código, sin la imagen publicada (docs/guias/instalar.md)."""

import http.client
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from containers import IMAGE, docker
from running import Browser, environment, free_port, get

ROOT = Path(__file__).parent.parent
PASSWORD = "caballo grapa correcto bateria"
PACKAGES = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"][
    "build"
]["targets"]["wheel"]["packages"]


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    """Como quien descarga el código: sin Git y en otra carpeta."""
    folder = tmp_path / "KronIAM"
    ignore = shutil.ignore_patterns("__pycache__")
    for package in PACKAGES:
        shutil.copytree(ROOT / package, folder / package, ignore=ignore)
    for name in ("manage.py", "pyproject.toml", "uv.lock", "LICENSE", "NOTICE", "Dockerfile"):
        shutil.copy(ROOT / name, folder)
    for name in ("compose.yaml", ".dockerignore"):
        shutil.copy(ROOT / name, folder)
    return folder


def run(copy: Path, *arguments: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "manage.py", *arguments],
        cwd=copy,
        env=environment(**extra),
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )


@contextmanager
def started(copy: Path, port: int, *command: str, **extra: str) -> Iterator[Path]:
    log = copy / "log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "manage.py", *command],
            cwd=copy,
            env=environment(**extra),
            stdout=output,
            stderr=output,
        )
        try:
            wait(port, process, log)
            yield log
        finally:
            process.terminate()
            process.wait(30)


def wait(port: int, process: subprocess.Popen[bytes], log: Path) -> None:

    for _ in range(600):
        assert process.poll() is None, log.read_text(encoding="utf-8")
        try:
            if get(port, "/health/ready") == 200:
                return
        except OSError, http.client.HTTPException:
            pass
        time.sleep(0.1)
    raise AssertionError(log.read_text(encoding="utf-8"))


def create_owner(port: int, log: str) -> str:
    """Abre el enlace del arranque y entra en la consola."""
    found = re.search(rf"http://localhost:{port}(/setup/\?code=\S+)", log)
    assert found, log
    browser = Browser(port)
    data = {"email": "ana@x.org", "password": PASSWORD, "password_again": PASSWORD}
    code = found[1].partition("=")[2]
    address = {"public_url": f"http://localhost:{port}", "confirm_url": "on"}
    browser.post(found[1], code=code, **data, **address)
    return browser.get("/console/")


def test_one_command_from_the_code(copy: Path) -> None:
    port = free_port()
    with started(copy, port, "local", "--port", str(port)) as log:
        text = log.read_text(encoding="utf-8")
        assert "Consola" in create_owner(port, text)
        assert get(port, "/static/brand/kroniam-on-light.webp") == 200
        taken = run(copy, "local", "--port", str(port))
        assert taken.returncode == 1
        assert "está ocupado" in taken.stderr
        code = text.partition("?code=")[2].split()[0]
        # Solo en el enlace: ni la ruta ni el código pasan a los registros.
        assert log.read_text(encoding="utf-8").count(code) == 1

    assert (copy / "data/kroniam.sqlite3").is_file()
    # Las demás órdenes usan los mismos datos, y al volver no hay otro enlace.
    again = run(copy, "create-owner", "--email", "eva@x.org", "--exists-ok")
    assert again.returncode == 0, again.stderr
    with started(copy, port, "local", "--port", str(port)) as log:
        assert "?code=" not in log.read_text(encoding="utf-8")


def test_it_does_not_replace_the_production_server(copy: Path) -> None:
    result = run(copy, "local", KRONIAM_PUBLIC_URL="https://id.example.org")

    assert result.returncode == 1
    assert "kroniam serve" in result.stderr


def test_a_missing_folder_is_told(copy: Path) -> None:
    result = run(copy, "migrate", KRONIAM_DATA_DIR=str(copy / "nada"))

    assert result.returncode == 1
    assert "KRONIAM_DATA_DIR no existe" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="Gunicorn no funciona en Windows")
def test_the_real_server_from_the_code(copy: Path) -> None:
    port = free_port()
    address = f"http://localhost:{port}"
    extra = {"KRONIAM_PORT": str(port), "KRONIAM_PUBLIC_URL": address}
    with started(copy, port, "serve", **extra) as log:
        assert "Consola" in create_owner(port, log.read_text(encoding="utf-8"))


@pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")
def test_compose_builds_it_from_the_code(copy: Path) -> None:
    port, project = free_port(), f"kroniam-test-{os.getpid()}"
    # Otra etiqueta: no pisa la de quien ya lo use así en este equipo.
    file = copy / "compose.yaml"
    text = file.read_text(encoding="utf-8").replace("kroniam:codigo", f"{project}:codigo")
    file.write_text(text, encoding="utf-8")
    (copy / ".env").write_text(f"KRONIAM_PORT={port}\n")
    compose = ("compose", "--project-name", project, "--project-directory", str(copy))
    try:
        # La construcción puede tardar más que las demás órdenes.
        subprocess.run(["docker", *compose, "build"], check=True, capture_output=True, timeout=600)
        docker(*compose, "up", "--detach", "--wait")
        logs = docker(*compose, "logs", "--no-log-prefix", "kroniam")
        assert "Consola" in create_owner(port, logs)
    finally:
        docker(*compose, "down", "--volumes", "--rmi", "local", check=False)
        docker("image", "rm", f"{project}:codigo", check=False)
