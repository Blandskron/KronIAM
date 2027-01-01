"""El front de ``examples/propio`` en Chrome: KronIAM queda detrás y el navegador no lo ve."""

import http.client
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from axe_playwright_python.sync_playwright import Axe  # type: ignore[import-untyped]
from kroniam_test_settings import TEST_DB
from playwright.sync_api import Browser, Page, Route, expect
from running import free_port, kroniam, migrate, server
from test_browser import WCAG, age_sessions, watch

EXAMPLE = Path(__file__).parent.parent / "examples/propio"
OWNER = "ana@x.org"
PASSWORD = "caballo grapa correcto bateria"
# Lo que Chrome escribe cuando la API dice que no, que aquí es parte del recorrido.
REFUSED = re.compile(r"the server responded with a status of 40[013]")

pytestmark = pytest.mark.skipif(TEST_DB != "sqlite", reason="independiente del motor")


class Handler(SimpleHTTPRequestHandler):
    """Lo mismo que su ``Caddyfile``: la página, y la API en el mismo origen."""

    policy = re.search(
        r'Content-Security-Policy "([^"]+)"', (EXAMPLE / "Caddyfile").read_text(encoding="utf-8")
    )

    def __init__(self, *args: Any, behind: int, **kwargs: Any) -> None:
        self.behind = behind
        super().__init__(*args, directory=str(EXAMPLE / "web"), **kwargs)

    def do_GET(self) -> None:
        if self.path.startswith(("/api/v1/", "/login/with/")):
            return self.forward()
        if not Path(self.translate_path(self.path)).is_file():
            self.path = "/index.html"
        return super().do_GET()

    def forward(self) -> None:
        connection = http.client.HTTPConnection("127.0.0.1", self.behind, timeout=15)
        sent = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        own = {"X-Forwarded-For": self.client_address[0], "X-Forwarded-Proto": "http"}
        connection.request(self.command, self.path, sent or None, dict(self.headers) | own)
        answer = connection.getresponse()
        body = answer.read()
        self.send_response(answer.status)
        for name, value in answer.getheaders():
            if name.lower() not in {"connection", "content-length", "date", "server"}:
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        super().end_headers()
        self.wfile.write(body)
        connection.close()

    do_POST = do_PUT = do_PATCH = do_DELETE = forward

    def end_headers(self) -> None:
        assert self.policy
        self.send_header("Content-Security-Policy", self.policy[1])
        super().end_headers()

    def log_message(self, *args: Any) -> None:
        pass


@contextmanager
def front(port: int, behind: int) -> Iterator[None]:
    with ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, behind=behind)) as running:
        threading.Thread(target=running.serve_forever, daemon=True).start()
        yield
        running.shutdown()


def accessible(page: Page) -> None:
    results = Axe().run(page, options=WCAG)
    assert results.violations_count == 0, results.generate_report()


def fill(page: Page, form: str, button: str, **values: str) -> None:
    here = page.locator(f"form[name={form}]")
    for name, value in values.items():
        field = here.locator(f"[name={name}]")
        if field.evaluate("e => e.tagName") == "SELECT":
            field.select_option(label=value)
        else:
            field.fill(value)
    here.get_by_role("button", name=button, exact=True).click()


def tour(chrome: Browser, origin: str, later: Any = None) -> None:
    """De entrar a que otra persona tenga un permiso, sin salir del front."""
    page = chrome.new_context().new_page()
    problems = watch(page, origin)
    title, status = page.locator("#title"), page.locator("#status")
    page.goto(origin)
    expect(title).to_have_text("Entrar")
    accessible(page)
    fill(page, "login", "Entrar", email=OWNER, password="otra que no es la suya")  # noqa: S106
    expect(status).to_have_text("El correo o la contraseña no son correctos.")
    fill(page, "login", "Entrar", email=OWNER, password=PASSWORD)
    expect(title).to_have_text(f"Hola, {OWNER}")
    accessible(page)

    fill(page, "group", "Crear grupo", name="Contabilidad")
    expect(page.locator("#groups")).to_have_text("Contabilidad")
    fill(page, "application", "Crear aplicación", code="tienda", name="Tienda")
    expect(page.locator("#application")).to_contain_text("Tienda")
    fill(page, "permission", "Definir permiso", code="facturas:leer", name="Ver las facturas")
    expect(page.locator("[data-list=permissions]")).to_have_text("facturas:leer")
    role = {"code": "contable", "name": "Contable", "permissions": "facturas:leer"}
    fill(page, "role", "Definir rol", **role)
    expect(page.locator("#roles")).to_have_text("Contable: facturas:leer")
    fill(page, "grant", "Dar rol al grupo", role="Contable", group="Contabilidad")
    expect(status).to_have_text("Rol concedido al grupo.")
    fill(page, "member", "Añadir", email="luis@x.org")
    expect(page.locator("#members")).to_contain_text("luis@x.org")
    invitation = page.locator("#invitation").inner_text()
    fill(page, "join", "Meter en el grupo", person="luis@x.org", group="Contabilidad")
    expect(status).to_have_text("Ya está en el grupo.")
    fill(page, "group", "Crear grupo", name="contabilidad")
    expect(status).to_contain_text("Ya hay un grupo con ese nombre.")

    # La otra persona, en su navegador, con el enlace que ha recibido.
    other = chrome.new_context().new_page()
    problems_there = watch(other, origin)
    assert invitation.startswith(f"{origin}/recover/")
    other.goto(invitation)
    expect(other.locator("#title")).to_have_text("Elegir tu contraseña")
    # El secreto no queda en la barra.
    assert other.url == f"{origin}/"
    accessible(other)
    fill(other, "link", "Guardar", password=PASSWORD)
    expect(other.locator("#status")).to_contain_text("Ya puedes entrar")
    fill(other, "login", "Entrar", email="luis@x.org", password=PASSWORD)
    expect(other.locator("#title")).to_have_text("Hola, luis@x.org")
    expect(other.locator("#admin")).to_be_hidden()
    fill(other, "can", "Ver", application="tienda")
    expect(other.locator("#can")).to_have_text("facturas:leer")
    # Ni la sesión ni el token de CSRF están al alcance de la página.
    assert other.evaluate("[document.cookie, localStorage.length, sessionStorage.length]") == [
        *("", 0, 0)
    ]
    other.get_by_role("button", name="Salir").click()
    expect(other.locator("#title")).to_have_text("Entrar")

    if later:
        # Un rato después, lo sensible pide la contraseña y sigue donde estaba.
        later()
        fill(page, "group", "Crear grupo", name="Ventas")
        expect(page.locator("#groups")).to_contain_text("Ventas")
        dialog = page.get_by_role("dialog", name="Confirma que eres tú")
        fill(page, "grant", "Dar rol al grupo", role="Contable", group="Ventas")
        dialog.get_by_role("button", name="Cancelar").click()
        expect(status).to_contain_text("Confírmala para seguir.")
        fill(page, "grant", "Dar rol al grupo", role="Contable", group="Ventas")
        accessible(page)
        dialog.get_by_label("Tu contraseña").fill(PASSWORD)
        dialog.get_by_role("button", name="Confirmar").click()
        expect(status).to_have_text("Rol concedido al grupo.")

    # Todo ha ido al front: el navegador no sabe dónde está KronIAM.
    unexpected = [one for one in problems + problems_there if not REFUSED.search(one)]
    assert not unexpected, "\n".join(unexpected)


def with_a_provider(chrome: Browser, origin: str) -> None:
    """Sale hacia Google, que aquí es simulado, y vuelve al front."""
    page = chrome.new_context().new_page()

    def cancel(route: Route) -> None:
        asked = parse_qs(urlsplit(route.request.url).query)
        back = {"state": asked["state"][0], "error": "access_denied"}
        there = f"{asked['redirect_uri'][0]}?{urlencode(back)}"
        route.fulfill(status=302, headers={"Location": there})

    page.route("https://accounts.google.com/**", cancel)
    page.goto(origin)
    page.get_by_role("button", name="Entrar con Google").click()
    expect(page.locator("#status")).to_have_text("No terminaste de entrar.")
    assert page.url == f"{origin}/"
    accessible(page)


GOOGLE_ON = """
from audit.services import CLI
from capabilities import services
from capabilities.catalog import CATALOG
google = CATALOG["google"]
services.add(google, CLI)
values = {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "GOCSPX-prueba"}
services.configure(google, values, CLI)
services.finish_trial(google, services.latest(google)[1].pk, "", CLI)
services.activate(google, CLI)
"""


def test_a_front_of_your_own_does_it_all(chrome: Browser, tmp_path: Path) -> None:
    port = free_port()
    origin = f"http://localhost:{port}"
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret = tmp_path / "password"
    secret.write_text(PASSWORD, encoding="utf-8")
    created = kroniam("create-owner", "--email", OWNER, "--password-file", str(secret), **data)
    assert created.returncode == 0, created.stderr

    public = {"KRONIAM_PUBLIC_URL": origin, "KRONIAM_TRUSTED_PROXIES": "127.0.0.1"}
    with server(tmp_path / "log", **data, **public) as behind, front(port, behind):
        tour(chrome, origin, later=lambda: age_sessions(tmp_path))
        turned = kroniam("shell", "--command", GOOGLE_ON, **data, **public)
        assert turned.returncode == 0, turned.stderr
        with_a_provider(chrome, origin)
