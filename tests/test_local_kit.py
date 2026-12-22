"""``deploy/local``, lo que un agente copia a un proyecto, hasta entrar en una aplicación.

Necesita Docker, ``KRONIAM_TEST_IMAGE`` y Google Chrome. Se prueba con cada intérprete que haya:
``sh`` y PowerShell.
"""

import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from containers import IMAGE, Lab, docker
from playwright.sync_api import Browser, expect
from test_examples import EMAIL, EXAMPLES, INTERNAL, PASSWORD, Stack, free_port, leave, local

KIT = Path(__file__).parent.parent / "deploy/local"
GUIDE = KIT.parent.parent / "docs/guias/agente.md"
POWERSHELL = "powershell" if shutil.which("powershell") else "pwsh"
SHELLS = {
    "sh": ["sh", "kroniam.sh"],
    "powershell": f"{POWERSHELL} -NoProfile -ExecutionPolicy Bypass -File kroniam.ps1".split(),
}


def test_the_guide_names_every_file_and_the_kit_has_no_secret() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    files = {path.name for path in KIT.iterdir()} - {"app.env"}

    assert {name for name in files if name not in guide} == set()
    # Un archivo del manifiesto que no siguiera la regla dejaría app.env sin su secreto.
    for client in tomllib.loads((KIT / "app.toml").read_text(encoding="utf-8"))["clients"]:
        assert client.get("secret_file") == f"/data/{client['name']}.secret"


@pytest.fixture
def kit(lab: Lab, tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "kroniam"
    shutil.copytree(KIT, folder, ignore=shutil.ignore_patterns("app.env"))
    # El contenedor los lee con otro usuario, y pytest crea carpetas privadas.
    tmp_path.chmod(0o755)
    for path in folder.iterdir():
        text = path.read_text(encoding="utf-8").replace("miapp", lab.prefix)
        text = re.sub(r"blandskron/kroniam:[\w.]+", IMAGE, text)
        encoding = "utf-8-sig" if path.suffix == ".ps1" else "utf-8"
        path.write_text(text.lstrip("\ufeff"), encoding=encoding, newline="\n")
    yield folder
    docker("compose", "--file", str(folder / "compose.yaml"), "down", "--volumes", check=False)


def start(shell: str, kit: Path, *arguments: str, check: bool = True) -> str:
    result = subprocess.run(
        [*SHELLS[shell], *arguments],
        cwd=kit,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert (result.returncode == 0) is check, result.stdout + result.stderr
    return result.stdout + result.stderr


@pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")
@pytest.mark.parametrize("shell", SHELLS)
def test_from_nothing_to_a_person_inside_the_application(
    shell: str, kit: Path, lab: Lab, chrome: Browser, tmp_path: Path
) -> None:
    if not shutil.which(SHELLS[shell][0]):
        pytest.skip(f"sin {shell}")
    kroniam_port, app_port = free_port(), free_port()
    kroniam, app = local(kroniam_port), local(app_port)
    (kit / ".env").write_text(f"KRONIAM_PORT={kroniam_port}\n")
    manifest = kit / "app.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8")
        .replace("http://localhost:3000/auth/callback", f"{app}/callback")
        .replace("http://localhost:3000", app),
        encoding="utf-8",
    )

    # Sin propietario ni correo no se inventa ninguno, y no deja un archivo a medias.
    assert "indica el correo" in start(shell, kit, check=False)
    assert not (kit / "app.env").exists()

    output = start(shell, kit, EMAIL)
    written = (kit / "app.env").read_bytes()
    values = dict(
        line.split("=", 1) for line in written.decode().splitlines() if not line.startswith("#")
    )
    assert values["KRONIAM_ISSUER"] == kroniam
    assert values["KRONIAM_SERVER_URL"] == INTERNAL
    assert values["KRONIAM_WEB_CLIENT_SECRET"] not in output
    link = re.search(rf"{kroniam}/recover/\S+", output)
    assert link

    # Repetirlo no cambia los datos ni da otro enlace.
    again = start(shell, kit)
    assert (kit / "app.env").read_bytes() == written
    assert "Sin cambios." in again
    assert "/recover/" not in again

    # La persona elige su contraseña y entra en una aplicación que está en la misma red.
    page = chrome.new_page()
    page.goto(link[0])
    page.locator("[type=password]").nth(0).fill(PASSWORD)
    page.locator("[type=password]").nth(1).fill(PASSWORD)
    page.locator("[type=password]").nth(1).press("Enter")
    page.wait_for_url(f"{kroniam}/login/**")

    image = f"{lab.prefix}-django"
    docker("build", "--quiet", "--tag", image, str(EXAMPLES / "django"))
    lab.run(
        f"--network={lab.prefix}-kroniam",
        f"--publish=127.0.0.1:{app_port}:{app_port}",
        f"--env-file={kit / 'app.env'}",
        f"--env=CLIENT_ID={values['KRONIAM_WEB_CLIENT_ID']}",
        f"--env=CLIENT_SECRET={values['KRONIAM_WEB_CLIENT_SECRET']}",
        f"--env=APP_URL={app}",
        f"--env=SECRET_KEY={os.urandom(32).hex()}",
        image=image,
    )
    stack = Stack(lab, tmp_path, None, ports={"app": app_port}, kroniam=kroniam)  # type: ignore[arg-type]
    stack.wait("app")
    page.goto(app)
    page.get_by_role("link", name="Entrar con KronIAM").click()
    page.wait_for_url(f"{kroniam}/login/**")
    page.fill("[name=email]", EMAIL)
    page.fill("[name=password]", PASSWORD)
    page.press("[name=password]", "Enter")
    page.get_by_role("button", name="Permitir").click()
    leave(page, app)
    expect(page.locator("#greeting")).to_have_text(f"Hola, {EMAIL}")
    page.close()
    lab.close()
    docker("image", "rm", "--force", image, check=False)
