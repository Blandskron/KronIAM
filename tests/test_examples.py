"""Los ejemplos de ``examples/`` contra la imagen real, en Chrome.

Necesitan Docker, ``KRONIAM_TEST_IMAGE``, Google Chrome, Node.js y red para instalar las
dependencias de cada ejemplo. KronIAM atiende en ``localhost`` y, para los servidores en
contenedor, en la dirección interna ``http://kroniam:8000``.
"""

import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import IO

import pytest
from containers import IMAGE, Lab, docker, wait_healthy
from playwright.sync_api import Browser, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from test_own_front import tour

EXAMPLES = Path(__file__).parent.parent / "examples"
EMAIL = "ana@x.org"
NAME = "Ana"
PASSWORD = "caballo grapa correcto bateria"
INTERNAL = "http://kroniam:8000"

pytestmark = pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def local(port: int) -> str:
    return f"http://localhost:{port}"


def call(url: str, token: str = "") -> tuple[int, str]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        request = urllib.request.Request(url, headers=headers)  # noqa: S310 - solo http local
        with urllib.request.urlopen(request, timeout=20) as r:  # noqa: S310
            return r.status, r.read().decode()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read().decode()


@dataclass
class Stack:
    """KronIAM en un contenedor y los ejemplos alrededor."""

    lab: Lab
    folder: Path
    processes: ExitStack
    kroniam: str = ""
    container: str = ""
    servers: str = ""
    ports: dict[str, int] = field(default_factory=dict)
    clients: dict[str, tuple[str, str]] = field(default_factory=dict)

    def url(self, name: str) -> str:
        return local(self.ports[name])

    def register(self, manifest: str) -> None:
        """Registra con la orden de la terminal y guarda identificador y secreto de cada cliente."""
        docker("exec", "-i", self.container, "sh", "-c", "cat > /tmp/app.toml", stdin=manifest)
        output = docker("exec", self.container, "kroniam", "register-application", "/tmp/app.toml")
        for name, client_id in re.findall(r"Cliente ([\w-]+): client_id (\S+)", output):
            found = docker("exec", self.container, "cat", f"/tmp/{name}.secret", check=False)
            secret = found.strip() if "No such file" not in found else ""
            self.clients[name] = (client_id, secret)

    def environment(self, **values: str) -> dict[str, str]:
        base = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "KRONIAM_"))}
        return base | values

    def start(self, name: str, command: list[str], cwd: Path, **values: str) -> None:
        log: IO[bytes] = (self.folder / f"{name}.log").open("wb")
        process = subprocess.Popen(
            command, cwd=cwd, env=self.environment(**values), stdout=log, stderr=log
        )
        self.processes.callback(log.close)
        self.processes.callback(process.wait, 20)
        self.processes.callback(process.terminate)
        self.wait(name, process)

    def wait(self, name: str, process: subprocess.Popen[bytes] | None = None) -> None:
        for _ in range(240):
            try:
                with urllib.request.urlopen(f"{self.url(name)}/", timeout=2):  # noqa: S310
                    return
            except urllib.error.HTTPError as error:
                error.close()
                return
            except OSError:
                if process and process.poll() is not None:
                    break
                time.sleep(0.5)
        log = self.folder / f"{name}.log"
        raise AssertionError(log.read_text(errors="replace") if log.exists() else name)

    def python(self, example: str) -> Path:
        """Un entorno propio con las dependencias fijadas del ejemplo."""
        venv = self.folder / f"venv-{example}"
        if not venv.exists():
            uv = shutil.which("uv") or "uv"
            run([uv, "venv", "--quiet", "--python", "3.14", str(venv)])
            requirements = EXAMPLES / example / "requirements.txt"
            run([uv, "pip", "install", "--quiet", "--python", str(venv), "-r", str(requirements)])
        return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def run(command: list[str], cwd: Path | None = None) -> None:
    result = subprocess.run(command, cwd=cwd, capture_output=True, encoding="utf-8", timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr


TAREAS = """
code = "tareas"
name = "Tareas"
resource = "{api}"

[[clients]]
name = "django"
kind = "web"
redirect_uris = ["{django}/callback"]
post_logout_redirect_uris = ["{django}/"]
secret_file = "django.secret"

[[clients]]
name = "django-contenedor"
kind = "web"
redirect_uris = ["{container}/callback"]
secret_file = "django-contenedor.secret"

[[clients]]
name = "frontend"
kind = "frontend"
redirect_uris = ["{frontend}/"]

[[clients]]
name = "api"
kind = "api"
secret_file = "api.secret"
"""

NOTAS = """
code = "notas"
name = "Notas"
resource = "{api}"

[[clients]]
name = "node"
kind = "web"
redirect_uris = ["{node}/callback"]
secret_file = "node.secret"

[[clients]]
name = "notas-api"
kind = "api"
secret_file = "notas-api.secret"
"""


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    lab = Lab()
    with ExitStack() as processes:
        processes.callback(lab.close)
        names = (
            "kroniam",
            "django",
            "container",
            "frontend",
            "api",
            "notas-api",
            "api-mal",
            "node",
            "m5",
        )
        found = Stack(lab, tmp_path_factory.mktemp("ejemplos"), processes)
        found.ports = {name: free_port() for name in names}
        found.kroniam = found.url("kroniam")
        found.servers = lab.network()
        found.container = lab.run(
            f"--network={found.servers}",
            "--network-alias=kroniam",
            f"--publish=127.0.0.1:{found.ports['kroniam']}:8000",
            f"--env=KRONIAM_PUBLIC_URL={found.kroniam}",
            f"--env=KRONIAM_INTERNAL_URL={INTERNAL}",
            f"--volume={lab.volume()}:/data",
        )
        wait_healthy(found.container)
        docker("exec", "-i", found.container, "sh", "-c", "cat > /tmp/p", stdin=PASSWORD)
        owner = ("create-owner", "--email", EMAIL, "--name", NAME, "--password-file", "/tmp/p")
        docker("exec", found.container, "kroniam", *owner)
        found.register(
            TAREAS.format(
                api=found.url("api"),
                django=found.url("django"),
                container=found.url("container"),
                frontend=found.url("frontend"),
            )
        )
        found.register(NOTAS.format(api=found.url("notas-api"), node=found.url("node")))
        yield found


def through_kroniam(page: Page, stack: Stack, back_to: str) -> None:
    """Lo que hace la persona en KronIAM: entrar si hace falta, permitir y continuar."""
    page.wait_for_url(f"{stack.kroniam}/**")
    if "/login/" in page.url:
        page.fill("[name=email]", EMAIL)
        page.fill("[name=password]", PASSWORD)
        page.press("[name=password]", "Enter")
    page.get_by_role("button", name="Permitir").click()
    leave(page, back_to)


def leave(page: Page, back_to: str) -> None:
    """La página «Un momento» sigue sola; si no, la persona pulsa «Continuar»."""
    try:
        page.wait_for_url(f"{back_to}/**", timeout=5000)
    except PlaywrightTimeout:
        with contextlib.suppress(PlaywrightTimeout):
            # Pudo seguir sola justo entonces.
            page.get_by_role("link", name="Continuar").click(timeout=2000)
        page.wait_for_url(f"{back_to}/**")


def test_django_outside_a_container(chrome: Browser, stack: Stack) -> None:
    client_id, secret = stack.clients["django"]
    python = stack.python("django")
    stack.start(
        "django",
        [str(python), "app.py"],
        EXAMPLES / "django",
        KRONIAM_ISSUER=stack.kroniam,
        CLIENT_ID=client_id,
        CLIENT_SECRET=secret,
        APP_URL=stack.url("django"),
        SECRET_KEY=os.urandom(32).hex(),
    )
    page = chrome.new_page()

    page.goto(stack.url("django"))
    page.get_by_role("link", name="Entrar con KronIAM").click()
    through_kroniam(page, stack, stack.url("django"))

    expect(page.locator("#greeting")).to_have_text(f"Hola, {NAME}")
    # Salir pasa por KronIAM, que pregunta y vuelve al retorno registrado.
    page.get_by_role("link", name="Salir").click()
    page.wait_for_url(f"{stack.kroniam}/**")
    page.get_by_role("button", name="Cerrar sesión").click()
    leave(page, stack.url("django"))
    expect(page.get_by_role("link", name="Entrar con KronIAM")).to_be_visible()
    page.close()


def test_django_in_a_container_reads_the_internal_address(chrome: Browser, stack: Stack) -> None:
    """Riesgo de E3: que una biblioteca de terceros rechace el descubrimiento interno."""
    client_id, secret = stack.clients["django-contenedor"]
    image = f"{stack.lab.prefix}-django"
    run(["docker", "build", "--quiet", "--tag", image, str(EXAMPLES / "django")])
    stack.processes.callback(docker, "image", "rm", "--force", image, check=False)
    port = stack.ports["container"]
    stack.lab.run(
        f"--network={stack.servers}",
        f"--publish=127.0.0.1:{port}:{port}",
        "--read-only",
        "--cap-drop=ALL",
        f"--env=KRONIAM_ISSUER={stack.kroniam}",
        f"--env=KRONIAM_SERVER_URL={INTERNAL}",
        f"--env=CLIENT_ID={client_id}",
        f"--env=CLIENT_SECRET={secret}",
        f"--env=APP_URL={stack.url('container')}",
        f"--env=SECRET_KEY={os.urandom(32).hex()}",
        image=image,
    )
    stack.wait("container")
    page = chrome.new_page()

    page.goto(stack.url("container"))
    page.get_by_role("link", name="Entrar con KronIAM").click()
    through_kroniam(page, stack, stack.url("container"))

    expect(page.locator("#greeting")).to_have_text(f"Hola, {NAME}")
    page.close()


def api(stack: Stack, name: str, client: str, origins: str = "", resource: str = "") -> None:
    client_id, secret = stack.clients[client]
    stack.start(
        name,
        [
            str(stack.python("fastapi")),
            "-m",
            "uvicorn",
            "api:app",
            "--port",
            str(stack.ports[name]),
        ],
        EXAMPLES / "fastapi",
        KRONIAM_SERVER_URL=stack.kroniam,
        CLIENT_ID=client_id,
        CLIENT_SECRET=secret,
        RESOURCE=resource or stack.url(name),
        ALLOWED_ORIGINS=origins,
    )


def test_a_frontend_redeems_its_code_from_another_origin(chrome: Browser, stack: Stack) -> None:
    api(stack, "api", "api", origins=stack.url("frontend"))
    api(stack, "notas-api", "notas-api")
    site = stack.folder / "frontend"
    shutil.copytree(EXAMPLES / "frontend", site)
    config = {
        "issuer": stack.kroniam,
        "client_id": stack.clients["frontend"][0],
        "redirect_uri": f"{stack.url('frontend')}/",
        "resource": stack.url("api"),
        "api_url": stack.url("api"),
    }
    (site / "config.json").write_text(json.dumps(config), encoding="utf-8")
    port = str(stack.ports["frontend"])
    stack.start("frontend", [sys.executable, "-m", "http.server", port, "-b", "127.0.0.1"], site)
    page = chrome.new_page()

    page.goto(stack.url("frontend"))
    page.get_by_role("button", name="Entrar con KronIAM").click()
    with page.expect_response(f"{stack.kroniam}/oauth/token") as exchange:
        through_kroniam(page, stack, stack.url("frontend"))

    answer = exchange.value
    assert answer.status == 200
    assert answer.headers["access-control-allow-origin"] == stack.url("frontend")
    expect(page.locator("#greeting")).to_have_text(f"Hola, {NAME}")
    # La primera llamada lee además el descubrimiento de KronIAM.
    expect(page.locator("#api")).to_contain_text("API 200", timeout=20000)
    token = answer.json()["access_token"]
    # T3-08: el token pedido para la API de Tareas no vale en la de Notas.
    assert call(f"{stack.url('api')}/me", token)[0] == 200
    status, body = call(f"{stack.url('notas-api')}/me", token)
    assert status == 401, body
    # Con las credenciales de otra aplicación por error, la audiencia lo descubre.
    api(stack, "api-mal", "api", resource=stack.url("notas-api"))
    status, body = call(f"{stack.url('api-mal')}/me", token)
    assert status == 401, body
    page.close()


def test_node_with_openid_client(chrome: Browser, stack: Stack) -> None:
    folder = EXAMPLES / "node"
    npm = shutil.which("npm")
    node = shutil.which("node")
    if not npm or not node:
        pytest.skip("sin Node.js")
    run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=folder)
    client_id, secret = stack.clients["node"]
    stack.start(
        "node",
        [node, "server.mjs"],
        folder,
        KRONIAM_ISSUER=stack.kroniam,
        CLIENT_ID=client_id,
        CLIENT_SECRET=secret,
        APP_URL=stack.url("node"),
    )
    page = chrome.new_page()

    page.goto(stack.url("node"))
    page.get_by_role("link", name="Entrar con KronIAM").click()
    through_kroniam(page, stack, stack.url("node"))

    expect(page.locator("#greeting")).to_have_text(f"Hola, {NAME}")
    page.close()


def with_nginx(folder: Path) -> Path:
    """Lo que cambia en el ejemplo para servirlo con el bloque de nginx de la guía."""
    guide = (EXAMPLES.parent / "docs/guias/front.md").read_text(encoding="utf-8")
    block = re.search(r"```nginx\n(.*?)```", guide, re.DOTALL)
    assert block
    config, compose = folder / "nginx.conf", folder / "nginx.json"
    config.write_text(block[1], encoding="utf-8", newline="\n")
    mount = {
        "type": "bind",
        "source": str(config),
        "target": "/etc/nginx/conf.d/default.conf",
        "read_only": True,
    }
    front = {"image": "nginx:stable-alpine", "volumes": [mount]}
    compose.write_text(json.dumps({"services": {"front": front}}), encoding="utf-8")
    return compose


@pytest.mark.parametrize(
    ("server", "private"), [("caddy", "172.31.251.0/24"), ("nginx", "172.31.252.0/24")]
)
def test_a_front_of_your_own_with_kroniam_out_of_reach(
    chrome: Browser, tmp_path: Path, server: str, private: str
) -> None:
    """Su ``compose.yaml`` tal cual, y con nginx. KronIAM no publica ningún puerto."""
    folder, port = EXAMPLES / "propio", free_port()
    origin, name = local(port), f"kroniam-test-{uuid.uuid4().hex[:8]}"
    image, _, version = IMAGE.rpartition(":")
    values = {
        "FRONT_PORT": str(port),
        "KRONIAM_IMAGE": image,
        "KRONIAM_VERSION": version,
        "PRIVATE_SUBNET": private,
    }
    files = ["--file", "compose.yaml"]
    if server == "nginx":
        files += ["--file", str(with_nginx(tmp_path))]

    def compose(*arguments: str, stdin: str = "") -> str:
        result = subprocess.run(
            ["docker", "compose", *files, "--project-name", name, *arguments],
            cwd=folder,
            env=os.environ | values,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            timeout=300,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    try:
        compose("up", "--detach", "--wait", "--quiet-pull")
        compose("exec", "-T", "kroniam", "sh", "-c", "cat > /tmp/p", stdin=PASSWORD)
        owner = ("create-owner", "--email", EMAIL, "--password-file", "/tmp/p")
        compose("exec", "-T", "kroniam", "kroniam", *owner)
        assert compose("port", "front", "8080").strip() == f"127.0.0.1:{port}"
        found = json.loads(docker("inspect", f"{name}-kroniam-1"))[0]
        assert not any(found["NetworkSettings"]["Ports"].values())

        tour(chrome, origin)

        # Lo demás de KronIAM no se ve desde fuera: responde el front.
        for path in ("/console/", "/login/", "/oauth/jwks.json", "/api/docs/", "/setup/"):
            status, body = call(origin + path)
            assert (status, "<title>Mi front</title>" in body) == (200, True), path
        # KronIAM ve la dirección de cada persona y no la del front: los límites van por ella.
        code = (
            "from accounts.models import *; print(*[s.address for s in UserSession.objects.all()])"
        )
        shell = ("shell", "--verbosity", "0", "--command", code)
        seen = compose("exec", "-T", "kroniam", "kroniam", *shell).split()
        assert seen
        assert not [one for one in seen if ip_address(one) in ip_network(private)]
    finally:
        compose("down", "--volumes")


def test_m5_from_the_console_to_the_name(chrome: Browser, stack: Stack) -> None:
    """M5 automatizado: de la consola a ver el nombre en el ejemplo de Django.

    Mide la parte mecánica. La medición con una persona sigue la guía y se anota aparte.
    """
    page = chrome.new_page()
    began = time.monotonic()
    page.goto(f"{stack.kroniam}/console/applications/")
    page.fill("[name=email]", EMAIL)
    page.fill("[name=password]", PASSWORD)
    page.press("[name=password]", "Enter")
    page.get_by_role("link", name="Registrar aplicación").click()
    page.fill("[name=name]", "Mi aplicación")
    page.fill("[name=code]", "mia")
    page.press("[name=code]", "Enter")
    page.get_by_role("link", name="Añadir cliente").click()
    page.fill("[name=name]", "Web")
    page.check("[name=kind][value=web]")
    page.fill("[name=redirects]", f"{stack.url('m5')}/callback")
    page.get_by_role("button", name="Añadir").click()
    client_id = page.locator("#client-id").inner_text()
    secret = page.locator("#client-secret").inner_text()
    stack.start(
        "m5",
        [str(stack.python("django")), "app.py"],
        EXAMPLES / "django",
        KRONIAM_ISSUER=stack.kroniam,
        CLIENT_ID=client_id,
        CLIENT_SECRET=secret,
        APP_URL=stack.url("m5"),
        SECRET_KEY=os.urandom(32).hex(),
    )
    page.goto(stack.url("m5"))
    # Registrada como propia: de pulsar «Entrar» a la aplicación, sin página de permiso.
    page.get_by_role("link", name="Entrar con KronIAM").click()
    leave(page, stack.url("m5"))
    expect(page.locator("#greeting")).to_have_text(f"Hola, {NAME}")
    elapsed = time.monotonic() - began

    print(f"M5 automatizado: {elapsed:.1f} s")
    assert elapsed < 15 * 60
    page.close()
