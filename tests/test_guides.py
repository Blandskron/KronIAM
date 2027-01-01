"""Demostración del hito: sigue en Chrome las guías de E1, con sus órdenes literales.

Solo cambia lo que no se puede repetir en una prueba: nombres propios, para no tocar una
instalación real, y contraseñas en un archivo, porque no hay terminal donde escribirlas.
"""

import os
import re
import shlex
import subprocess
import time
from pathlib import Path

import pytest
from containers import IMAGE, POSTGRES, Lab, docker, wait_healthy
from playwright.sync_api import Browser, expect

GUIDES = Path(__file__).parent.parent / "docs/guias"
# El de las guías, u otro si ese está ocupado.
PORT = os.environ.get("KRONIAM_TEST_PORT", "8080")
ORIGIN = f"http://localhost:{PORT}"
EMAIL = "ana@example.org"
PASSWORD = "caballo grapa correcto bateria"
BLOCK = re.compile(r"^```(\w+)\n(.*?)^```", re.MULTILINE | re.DOTALL)

pytestmark = pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")


class Reader:
    """Persona que copia y pega las órdenes de una guía."""

    def __init__(self, lab: Lab, folder: Path) -> None:
        self.prefix, self.folder = lab.prefix, folder
        suffixes = ("nuevo", "db", "db-nueva")
        lab.containers += [self.prefix, *(f"{self.prefix}-{s}" for s in suffixes)]
        lab.volumes += [f"{self.prefix}-{s}" for s in ("data", *suffixes)]
        lab.networks.append(f"{self.prefix}-red")

    def adapt(self, text: str) -> str:
        text = re.sub(r"blandskron/kroniam:[\w.]+", IMAGE, text).replace("8080", PORT)
        text = re.sub(r"postgres:18$", POSTGRES, text)
        text = re.sub(r"\bkroniam-(?=[a-z])", f"{self.prefix}-", text)
        # El contenedor «kroniam», y no la orden del mismo nombre.
        before = r"((?:exec(?: -it)?|--name|rm -f|docker cp|logs) )kroniam(?=[ :]|$)"
        text = re.sub(before, rf"\g<1>{self.prefix}", text)
        if " -it " in text:
            text = text.replace(" -it ", " ") + " --password-file /data/p"
        return text.replace("${PWD}", self.folder.as_posix())

    def blocks(self, guide: str, heading: str, kind: str) -> list[str]:
        text = (GUIDES / guide).read_text(encoding="utf-8")
        section = re.search(
            rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
        )
        assert section, heading
        found = [body for name, body in BLOCK.findall(section[1]) if name == kind]
        assert found, f"{heading}: sin bloques {kind}"
        return found

    def write_files(self, guide: str, heading: str, key: str) -> None:
        for block in self.blocks(guide, heading, "text"):
            name = block.splitlines()[0].removeprefix("# ")
            (self.folder / name).write_text(self.adapt(block.replace("<clave>", key)))

    def follow(self, guide: str, heading: str) -> str:
        """Ejecuta las órdenes de un apartado y devuelve la salida de la última."""
        output = ""
        for block in self.blocks(guide, heading, "bash"):
            for line in block.splitlines():
                output = self.run(line)
        return output

    def run(self, line: str) -> str:
        if " -it " in line and " run " in line:
            self.put_password("run", "--rm", "-v", f"{self.prefix}-nuevo:/data", "-i")
        for _ in range(120):
            result = subprocess.run(
                shlex.split(self.adapt(line)),
                cwd=self.folder,
                capture_output=True,
                encoding="utf-8",
                timeout=120,
            )
            # «Repite la orden hasta que responda».
            if result.returncode == 0 or "pg_isready" not in line:
                break
            time.sleep(0.5)
        assert result.returncode == 0, f"{line}\n{result.stderr}"
        # El enlace del arranque sale por la salida de errores.
        return (result.stdout + (result.stderr if " logs " in line else "")).strip()

    def put_password(self, *command: str) -> None:
        docker(*command, "--entrypoint=sh", IMAGE, "-c", "cat > /data/p", stdin=PASSWORD)


def link_in(logs: str) -> str:
    found = re.search(r"http://localhost:\d+(/setup/\?code=\S+)", logs)
    assert found, logs
    return ORIGIN + found[1]


def test_adding_it_to_a_compose_file(lab: Lab, chrome: Browser, tmp_path: Path) -> None:
    """Lo que se copia de la guía, del README y de la página es lo mismo, y funciona."""
    reader = Reader(lab, tmp_path)
    (example,) = reader.blocks("instalar.md", "Con Docker Compose", "yaml")
    root = GUIDES.parent.parent
    for place in ("README.md", "index.html"):
        assert example.strip() in (root / place).read_text(encoding="utf-8"), place
    file = tmp_path / "compose.yaml"
    file.write_text(reader.adapt(example), encoding="utf-8")
    compose = ("compose", "--project-name", lab.prefix, "--file", str(file))
    try:
        docker(*compose, "up", "--detach", "--wait")
        page = chrome.new_page()
        page.goto(ORIGIN)
        expect(page.get_by_role("heading", level=1)).to_have_text("KronIAM está en marcha")
        page.goto(link_in(docker(*compose, "logs", "--no-log-prefix", "kroniam")))
        page.get_by_label("Correo").fill(EMAIL)
        page.get_by_label("Contraseña", exact=True).fill(PASSWORD)
        page.get_by_label("Repite la contraseña").fill(PASSWORD)
        page.get_by_role("button", name="Crear cuenta y entrar").click()
        expect(page).to_have_url(f"{ORIGIN}/console/")
        page.close()
    finally:
        docker(*compose, "down", "--volumes", check=False)


@pytest.mark.parametrize("engine", ["SQLite", "PostgreSQL"])
def test_milestone_following_the_guides(
    engine: str, lab: Lab, chrome: Browser, tmp_path: Path
) -> None:
    reader = Reader(lab, tmp_path)
    page = chrome.new_page()

    # Instalar
    if engine == "SQLite":
        reader.follow("instalar.md", "1. Arranca KronIAM")
    else:
        reader.write_files("instalar.md", "Con PostgreSQL", key=lab.prefix.replace("-", ""))
        reader.follow("instalar.md", "Con PostgreSQL")
    wait_healthy(reader.prefix)
    page.goto(link_in(reader.follow("instalar.md", "2. Crea tu cuenta de administrador")))
    page.get_by_label("Nombre").fill("Ana")
    page.get_by_label("Correo").fill(EMAIL)
    page.get_by_label("Contraseña", exact=True).fill(PASSWORD)
    page.get_by_label("Repite la contraseña").fill(PASSWORD)
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Crear cuenta y entrar").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Hola, Ana")
    page.goto(f"{ORIGIN}/console/system/")
    expect(page.get_by_role("row", name="Base de datos")).to_contain_text(engine)

    # Mantenimiento
    assert "Borrado: 0 sesiones" in reader.follow("auditoria.md", "Mantenimiento")
    page.reload()
    row = page.get_by_role("row", name="Último mantenimiento")
    expect(row).not_to_contain_text("No consta")

    # Recrear el contenedor conserva hasta la sesión
    if engine == "SQLite":
        reader.follow("instalar.md", "Parar, borrar y recrear")
    else:
        reader.run("docker rm -f kroniam")
        reader.run(reader.blocks("instalar.md", "Con PostgreSQL", "bash")[0].splitlines()[-1])
    wait_healthy(reader.prefix)
    page.goto(f"{ORIGIN}/console/")
    expect(page.get_by_role("heading", level=1)).to_have_text("Hola, Ana")

    # Recuperar el acceso
    changed = f"{PASSWORD} nueva"
    page.goto(reader.follow("recuperar.md", "Olvidaste la contraseña"))
    page.get_by_label("Contraseña", exact=True).fill(changed)
    page.get_by_label("Repite la contraseña").fill(changed)
    page.keyboard.press("Enter")
    expect(page.get_by_text("Contraseña cambiada")).to_be_visible()

    def log_in() -> None:
        page.goto(f"{ORIGIN}/console/")
        page.get_by_label("Correo").fill(EMAIL)
        page.get_by_label("Contraseña").fill(changed)
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Hola, Ana")

    log_in()

    # Copiar, perder la instalación y restaurarla en otra vacía
    unused_link = reader.follow("recuperar.md", "Olvidaste la contraseña")
    if engine == "SQLite":
        docker("exec", "-i", reader.prefix, "sh", "-c", "cat > /data/p", stdin=PASSWORD)
    reader.follow("copia.md", f"{engine}: copiar")
    docker("rm", "--force", reader.prefix)
    docker("volume", "rm", f"{reader.prefix}-data")
    if engine == "PostgreSQL":
        docker("rm", "--force", f"{reader.prefix}-db")
        settings = tmp_path / "app.env"
        old, new = f"@{reader.prefix}-db/", f"@{reader.prefix}-db-nueva/"
        settings.write_text(settings.read_text().replace(old, new))
    reader.follow("copia.md", f"{engine}: restaurar")
    wait_healthy(f"{reader.prefix}-nuevo")

    # La sesión y el enlace anteriores no valen, y el asistente sigue cerrado
    page.goto(f"{ORIGIN}/console/")
    expect(page).to_have_url(f"{ORIGIN}/login/?next=/console/")
    for path in (unused_link, f"{ORIGIN}/setup/"):
        response = page.goto(path)
        assert response
        assert response.status == 404
    log_in()
    page.close()


def test_moving_to_postgresql_and_back(lab: Lab, chrome: Browser, tmp_path: Path) -> None:
    reader = Reader(lab, tmp_path)
    reader.follow("instalar.md", "1. Arranca KronIAM")
    wait_healthy(reader.prefix)
    docker("exec", "-i", reader.prefix, "sh", "-c", "cat > /tmp/p", stdin=PASSWORD)
    owner = ("create-owner", "--email", EMAIL, "--password-file", "/tmp/p")
    docker("exec", reader.prefix, "kroniam", *owner)
    page = chrome.new_page()
    page.goto(f"{ORIGIN}/login/")
    page.get_by_label("Correo").fill(EMAIL)
    page.get_by_label("Contraseña").fill(PASSWORD)
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", level=1)).to_have_text("Hola")

    def uses(engine: str) -> None:
        """Con la misma sesión: nadie vuelve a entrar."""
        wait_healthy(reader.prefix)
        page.goto(f"{ORIGIN}/console/system/")
        expect(page.get_by_role("row", name="Base de datos")).to_contain_text(engine)

    uses("SQLite")
    reader.write_files("instalar.md", "Con PostgreSQL", key=lab.prefix.replace("-", ""))
    reader.follow("copia.md", "Pasar a PostgreSQL: preparar la base")
    moved = reader.follow("copia.md", "Pasar a PostgreSQL: pasar los datos")
    assert "Copiadas y comprobadas" in moved
    reader.follow("copia.md", "Pasar a PostgreSQL: arrancar")
    uses("PostgreSQL")
    reader.follow("copia.md", "Volver a SQLite")
    uses("SQLite")
    page.close()
