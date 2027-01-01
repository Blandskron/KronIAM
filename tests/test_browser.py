"""Recorrido completo en Chrome, contra un servidor real y solo con teclado."""

import http.client
import os
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from authenticator import code as totp
from axe_playwright_python.sync_playwright import Axe  # type: ignore[import-untyped]
from kroniam_test_settings import TEST_DB
from playwright.sync_api import Browser, Error, Page, Playwright, Route, expect
from relying import REGISTER, VERIFIER, challenge
from running import free_port, kroniam, migrate, server
from smtp_box import mailbox, read

PASSWORD = "caballo grapa correcto bateria"
WCAG = {"runOnly": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]}


# El servidor usa su propia base SQLite: repetirlo con PostgreSQL no aporta nada.
pytestmark = pytest.mark.skipif(TEST_DB != "sqlite", reason="independiente del motor")


# Lo que añade el motor y no la página: WebKit informa de una cabecera opcional, y Firefox, de
# una fuente que dejó a medias al pasar a otra página (NS_BINDING_ABORTED).
NOISE = re.compile(r"not cross-origin isolated|downloadable font: download failed.*2152398850")
# En WebKit, cada captura de Playwright inyecta un estilo que la CSP bloquea. Uno de la página lo
# descubren Chrome y Firefox, que hacen los mismos recorridos.
if os.environ.get("KRONIAM_TEST_ENGINE") == "webkit":
    NOISE = re.compile(f"{NOISE.pattern}|Refused to apply a stylesheet")


def watch(page: Page, origin: str) -> list[str]:
    """Reúne errores de consola, infracciones de CSP y peticiones a otros sitios."""
    problems: list[str] = []

    def note(text: str) -> None:
        if not NOISE.search(text):
            problems.append(text)

    page.on("console", lambda m: note(m.text) if m.type in {"error", "warning"} else None)
    page.on("pageerror", lambda error: note(str(error)))
    page.on(
        "request",
        lambda r: None if r.url.startswith((origin, "data:")) else problems.append(r.url),
    )
    return problems


def assert_accessible(page: Page, shots: Path) -> None:
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
        results = Axe().run(page, options=WCAG)
        assert results.violations_count == 0, results.generate_report()
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 800})
            overflow = page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            assert overflow <= 0, f"{page.url} se desborda a {width} px: {wide(page)}"
            name = re.sub(r"\W+", "-", page.title())
            shot = shots / f"{name}-{theme}-{width}.png"
            page.screenshot(path=shot, full_page=True)


def wide(page: Page) -> object:
    """Los elementos que salen por la derecha, para saber qué desborda."""
    return page.evaluate(
        "[...document.querySelectorAll('body *')]"
        ".filter(e => e.getBoundingClientRect().right > document.documentElement.clientWidth + 1)"
        ".map(e => `${e.tagName}.${e.className}#${e.id}`).slice(0, 10)"
    )


def focused(page: Page) -> str:
    return str(
        page.evaluate("(e => e.name || e.textContent.trim().slice(0, 40))(document.activeElement)")
    )


# Firefox pone el foco automático un poco después de cargar: antes, el tabulador se cruzaría.
SETTLED = """
new Promise((done) => {
  const until = Date.now() + 3000;
  const look = () => {
    const ready = document.readyState === "complete" &&
      (!document.querySelector("[autofocus]") || document.activeElement !== document.body);
    if (ready || Date.now() > until) done(); else setTimeout(look, 20);
  };
  look();
})
"""


def tab_to(page: Page, name: str) -> None:
    page.evaluate(SETTLED)
    for step in range(31):
        # Puede tener ya el foco al abrir la página.
        if step:
            page.keyboard.press("Tab")
        if focused(page) == name:
            outline = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
            assert outline != "none" or name == "confirm_url", f"{name} sin foco visible"
            return
    raise AssertionError(f"no se llega a {name!r} con el tabulador")


def fill(page: Page, **values: str) -> None:
    for name, value in values.items():
        tab_to(page, name)
        page.keyboard.press("Control+A")
        page.keyboard.type(value)


def test_install_and_recover_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    code = kroniam("setup-code", **data).stdout.strip()

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)

        # Asistente
        page.goto(origin)
        assert_accessible(page, tmp_path)
        tab_to(page, "Crear mi cuenta")
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/setup/")
        expect(page.get_by_label("Dirección de KronIAM")).to_have_value(origin)
        assert_accessible(page, tmp_path)
        weak = {"password": "corta", "password_again": "corta"}
        fill(page, code=code, name="Ana", email="ana@x.org", **weak)
        page.keyboard.press("Enter")
        expect(page.get_by_text("Confirma la dirección")).to_be_visible()
        expect(page.get_by_label("Nombre")).to_have_value("Ana")
        for label in ("Código de instalación", "Repite la contraseña"):
            expect(page.get_by_label(label)).to_have_value("")
        assert_accessible(page, tmp_path)
        fill(page, code=code, password=PASSWORD, password_again=PASSWORD)
        tab_to(page, "confirm_url")
        page.keyboard.press("Space")
        page.keyboard.press("Enter")

        # Consola
        expect(page).to_have_url(f"{origin}/console/")
        expect(page.get_by_role("heading", level=1)).to_have_text("Hola, Ana")
        expect(page.get_by_text("Base SQLite de un solo nodo")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Sistema")
        page.keyboard.press("Enter")
        expect(page.get_by_role("row", name="Dirección")).to_contain_text(origin)
        assert_accessible(page, tmp_path)
        page.goto(f"{origin}/django-admin/")
        expect(page.get_by_text("Diagnóstico (solo lectura)")).to_be_visible()
        assert page.title().endswith("KronIAM")
        body = page.locator("body")
        page.emulate_media(color_scheme="light")
        expect(body).to_have_css("background-color", "rgb(255, 255, 255)")
        page.emulate_media(color_scheme="dark")
        expect(body).to_have_css("background-color", "rgb(18, 18, 18)")

        # Tema elegido a mano
        page.goto(f"{origin}/console/")
        page.emulate_media(color_scheme="light")
        tab_to(page, "theme")
        expect(page.locator(":focus")).to_have_text("Sistema")
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        # Django Admin la sigue aunque el sistema diga otra cosa.
        page.goto(f"{origin}/django-admin/")
        expect(page.locator("body")).to_have_css("background-color", "rgb(18, 18, 18)")
        page.screenshot(path=tmp_path / "admin.png")
        page.goto(f"{origin}/console/")

        # Recuperación: cierra esta sesión
        link = kroniam("recover", "owner", "--email", "ana@x.org", **data).stdout.strip()
        other = chrome.new_page()
        other_problems = watch(other, origin)
        assert link.startswith(origin)
        other.goto(link)
        assert_accessible(other, tmp_path)
        fill(other, password=PASSWORD + " nueva", password_again=PASSWORD + " nueva")
        other.keyboard.press("Enter")
        expect(other.get_by_text("Contraseña cambiada")).to_be_visible()
        page.reload()
        expect(page).to_have_url(f"{origin}/login/?next=/console/")
        page.context.clear_cookies()
        page.reload()
        assert_accessible(page, tmp_path)
        fill(page, email="ana@x.org", password=PASSWORD + " nueva")
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/console/")
        tab_to(page, "Salir")
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/login/")

        assert problems + other_problems == []
        page.close()
        other.close()


def age_sessions(data: Path) -> None:
    """Hace pasar 11 minutos para todas las sesiones de la instancia."""
    code = """
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
for row in Session.objects.all():
    session = SessionStore(row.pk)
    if "authenticated_at" in session:
        session["authenticated_at"] -= 660
        session.save()
"""
    result = kroniam("shell", "--command", code, KRONIAM_DATA_DIR=str(data))
    assert result.returncode == 0, result.stderr


def test_people_and_roles_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret = tmp_path / "password"
    secret.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        page.goto(f"{origin}/console/people/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")

        # Alta
        expect(page).to_have_url(f"{origin}/console/people/")
        assert_accessible(page, tmp_path)
        tab_to(page, "Añadir persona")
        page.keyboard.press("Enter")
        page.wait_for_url("**/new/")
        assert_accessible(page, tmp_path)
        fill(page, email="luis.apellido.muy.largo@departamento.example.org", display_name="Luis")
        page.keyboard.press("Enter")
        link = page.locator("#link").inner_text()
        assert_accessible(page, tmp_path)

        # Luis fija su contraseña y entra, sin ver la consola
        other = chrome.new_page()
        other_problems = watch(other, origin)
        other.goto(link if link.startswith("http") else origin + link)
        fill(other, password=PASSWORD + " luis", password_again=PASSWORD + " luis")
        other.keyboard.press("Enter")
        expect(other.get_by_text("Contraseña cambiada")).to_be_visible()
        fill(
            other,
            email="luis.apellido.muy.largo@departamento.example.org",
            password=PASSWORD + " luis",
        )
        other.keyboard.press("Enter")
        expect(other.get_by_role("heading", level=1)).to_have_text("Tu cuenta")
        expect(other.get_by_text("esta sesión")).to_be_visible()
        assert_accessible(other, tmp_path)
        tab_to(other, "Cambiar contraseña")
        other.keyboard.press("Enter")
        other.wait_for_url("**/password/")
        assert_accessible(other, tmp_path)
        changed = PASSWORD + " cambiada"
        fill(other, current=PASSWORD + " luis", password=changed, password_again=changed)
        other.keyboard.press("Enter")
        expect(other.get_by_text("Se han cerrado tus otras sesiones")).to_be_visible()

        # Rol
        tab_to(page, "Ver la ficha")
        page.keyboard.press("Enter")
        expect(page.get_by_role("row", name="Estado")).to_contain_text("Activo")
        tab_to(page, "role")
        page.keyboard.type("Auditor")
        tab_to(page, "Conceder rol")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Rol concedido")).to_be_visible()
        assert_accessible(page, tmp_path)
        other.goto(f"{origin}/console/people/")
        expect(other.get_by_role("heading", level=1)).to_have_text("Personas")
        expect(other.get_by_text("Añadir persona")).to_have_count(0)

        # Pasado un rato, pide la contraseña y termina lo que se había pedido
        age_sessions(tmp_path)
        tab_to(page, "Retirar")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Confirma que eres tú")
        assert_accessible(page, tmp_path)
        fill(page, confirm_password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page.get_by_text("Rol retirado")).to_be_visible()
        other.reload()
        expect(other.get_by_text("Página no encontrada")).to_be_visible()
        other_problems.clear()  # El 404 esperado.

        # Suspender cierra su sesión
        tab_to(page, "Suspender")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Cuenta suspendida")).to_be_visible()
        other.reload()
        expect(other).to_have_url(f"{origin}/login/?next=/console/people/")

        # Baja
        tab_to(page, "Dar de baja")
        page.keyboard.press("Enter")
        page.wait_for_url("**/delete/")
        assert_accessible(page, tmp_path)
        tab_to(page, "confirm")
        page.keyboard.press("Space")
        tab_to(page, "Dar de baja")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Persona dada de baja")).to_be_visible()
        expect(page.get_by_text("luis.apellido")).to_have_count(0)

        assert problems + other_problems == []
        page.close()
        other.close()


def test_audit_and_api_documentation(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret = tmp_path / "password"
    secret.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret)), **data
    )
    assert created.returncode == 0, created.stderr
    assert kroniam("maintenance", "run", **data).returncode == 0

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        page.goto(f"{origin}/console/audit/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")

        expect(page.get_by_role("link", name="Mantenimiento realizado")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Filtrar")
        page.keyboard.press("Enter")
        fill(page, actor_id="ana@x.org")
        page.keyboard.press("Enter")
        expect(page.get_by_role("link", name="Entrada")).to_be_visible()
        expect(page.get_by_role("link", name="Mantenimiento realizado")).to_have_count(0)
        assert_accessible(page, tmp_path)
        page.get_by_role("link", name="Entrada").click()
        expect(page.get_by_role("row", name="Código")).to_contain_text("session.started")
        assert_accessible(page, tmp_path)

        # Swagger UI llama a la API con la sesión, también para cambiar algo.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(f"{origin}/console/system/")
        page.get_by_role("link", name="Documentación de la API").click()
        page.get_by_role("link", name="Mi cuenta").click()
        for operation, sent, answer in (
            ("getMe", "", "kroniam:audit:read"),
            ("updateMe", '{"display_name": "Ana María"}', "Ana María"),
        ):
            block = page.locator(f"#operations-Mi_cuenta-{operation}")
            block.locator(".opblock-summary-control").click()
            block.get_by_role("button", name="Try it out").click()
            if sent:
                block.locator("textarea").fill(sent)
            block.get_by_role("button", name="Execute").click()
            table = block.locator(".live-responses-table")
            expect(table.locator(".response-col_status").last).to_contain_text("200")
            expect(table).to_contain_text(answer)
        wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        assert page.evaluate(wide) == 0
        page.screenshot(path=tmp_path / "swagger.png")
        page.emulate_media(color_scheme="dark")
        expect(page.locator("html")).to_have_class("dark-mode")
        page.screenshot(path=tmp_path / "swagger-dark.png")

        page.goto(f"{origin}/api/redoc/")
        expect(page.get_by_role("heading", name="Un hecho de la auditoría")).to_be_visible()
        page.screenshot(path=tmp_path / "redoc.png")

        # El logotipo externo de ReDoc: la política lo bloquea.
        logo = "https://cdn.redoc.ly/"
        unexpected = [problem for problem in problems if logo not in problem]
        assert not unexpected, "\n".join(unexpected)
        page.close()


@contextmanager
def application() -> Iterator[tuple[str, list[dict[str, str]]]]:
    """Una aplicación en otro origen: su dirección de vuelta y lo que le llega."""
    arrived: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            if parts.path == "/callback":
                query = parse_qs(parts.query)
                arrived.append({name: values[0] for name, values in query.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<!DOCTYPE html><title>Notas</title>")

        def log_message(self, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as found:
        thread = threading.Thread(target=found.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{found.server_address[1]}/callback", arrived
        finally:
            found.shutdown()
            thread.join()


def test_entering_an_application(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", **data) as port, application() as (callback, arrived):
        origin = f"http://127.0.0.1:{port}"
        code = REGISTER.format(origin=origin, callback=callback)
        registered = kroniam("shell", "--command", code, **data)
        assert registered.returncode == 0, registered.stderr
        client_id, secret = registered.stdout.split()[-2:]
        address = f"{origin}/oauth/authorize?" + urlencode(
            {
                "client_id": client_id,
                "response_type": "code",
                "redirect_uri": callback,
                "scope": "openid profile email",
                "state": "s1",
                "code_challenge": challenge(),
                "code_challenge_method": "S256",
            }
        )
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)

        # Contraseña, permiso y vuelta, sin que la CSP corte el camino.
        page.goto(address)
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Entrar en Notas")
        assert_accessible(page, tmp_path)
        tab_to(page, "decision")
        page.keyboard.press("Tab")
        expect(page.locator(":focus")).to_have_text("Cancelar")
        page.keyboard.press("Enter")
        expect(page).to_have_title("Notas")
        page.goto(address)
        tab_to(page, "decision")
        expect(page.locator(":focus")).to_have_text("Permitir")
        page.keyboard.press("Enter")
        expect(page).to_have_title("Notas")
        # Con el permiso dado vuelve directamente, también al salir desde el acceso.
        page.context.clear_cookies()
        page.goto(address)
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page).to_have_title("Notas")
        assert [answer.get("error", "code") for answer in arrived] == [
            "access_denied",
            "code",
            "code",
        ]
        assert {(answer["state"], answer["iss"]) for answer in arrived} == {("s1", origin)}

        # La aplicación canjea el código de servidor a servidor.
        form: dict[str, str | float | bool] = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": secret,
            "code": arrived[-1]["code"],
            "redirect_uri": callback,
            "code_verifier": VERIFIER,
        }
        assert page.request.post(f"{origin}/oauth/token", form=form).json()["id_token"]

        # Lo ve y lo retira en su cuenta.
        page.goto(f"{origin}/account/")
        expect(page.get_by_role("heading", name="Aplicaciones con permiso")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Retirar permiso")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Permiso retirado")).to_be_visible()
        expect(page.get_by_role("heading", name="Aplicaciones con permiso")).to_have_count(0)

        assert [problem for problem in problems if not problem.startswith(callback[:-9])] == []
        page.close()


def test_registering_an_application_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        confirm = f"InstallationState.objects.update(public_url={origin!r})"
        code = f"from installation.models import InstallationState; {confirm}"
        assert kroniam("shell", "--command", code, **data).returncode == 0
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        page.goto(f"{origin}/console/applications/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/console/applications/")
        assert_accessible(page, tmp_path)

        tab_to(page, "Registrar aplicación")
        page.keyboard.press("Enter")
        page.wait_for_url("**/new/")
        fill(page, name="Notas de un departamento con nombre largo", code="notas")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_contain_text("Notas de un")
        expect(page.locator("#issuer")).to_have_text(origin)
        assert_accessible(page, tmp_path)

        # Cliente web: el secreto se ve una vez, con su botón de copia.
        tab_to(page, "Añadir cliente")
        page.keyboard.press("Enter")
        page.wait_for_url("**/clients/new/")
        fill(page, name="Web")
        tab_to(page, "kind")
        page.keyboard.press("Space")
        fill(page, redirects="https://notas.example.org/callback")
        tab_to(page, "Añadir")
        page.keyboard.press("Enter")
        expect(page.locator("#client-secret")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Copiar")
        page.keyboard.press("Enter")
        expect(page.locator(":focus")).not_to_have_text("Copiar")
        tab_to(page, "Ver el cliente")
        page.keyboard.press("Enter")
        expect(page.locator("#redirect-1")).to_have_text("https://notas.example.org/callback")
        assert_accessible(page, tmp_path)
        client = page.url

        # Otro secreto sin parar la aplicación, y anular después el anterior.
        tab_to(page, "Crear otro secreto")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Crear otro secreto")
        assert_accessible(page, tmp_path)
        tab_to(page, "confirmed")
        page.keyboard.press("Enter")
        expect(page.get_by_text("El anterior vale hasta")).to_be_visible()
        assert_accessible(page, tmp_path)
        page.goto(client)
        assert_accessible(page, tmp_path)
        tab_to(page, "Anular el secreto anterior")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Anular el secreto anterior")
        tab_to(page, "confirmed")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Secreto anterior anulado.")).to_be_visible()
        expect(page.get_by_text("El anterior vale hasta")).to_have_count(0)

        # Un permiso, el rol que lo da y a quién se concede.
        page.goto(page.url.split("clients/")[0])
        fill(page, name="Leer notas", code="notas:leer")
        tab_to(page, "Crear permiso")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Permiso creado")).to_be_visible()
        tab_to(page, "Crear permiso")
        fill(page, name="Editor", code="editor")
        tab_to(page, "Crear rol")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Rol creado")).to_be_visible()
        tab_to(page, "Editor")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Editor")
        assert_accessible(page, tmp_path)
        tab_to(page, "give")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Permiso añadido")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Volver a Notas de un departamento con nombre largo"[:40])
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_contain_text("Notas de un")
        fill(page, email="ana@x.org")
        tab_to(page, "role")
        page.keyboard.type("Editor")
        tab_to(page, "Conceder rol")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Rol concedido")).to_be_visible()
        assert_accessible(page, tmp_path)
    assert not problems, problems


def test_running_organizations_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        invite = f"""
from audit.services import CLI
from capabilities import services
from capabilities.catalog import CATALOG
from installation.models import InstallationState
InstallationState.objects.update(public_url={origin!r})
services.add(CATALOG["invitations"], CLI)
services.activate(CATALOG["invitations"], CLI)
"""
        ready = kroniam("shell", "--command", invite, **data)
        assert ready.returncode == 0, ready.stderr
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        page.goto(f"{origin}/console/organizations/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/console/organizations/")
        assert_accessible(page, tmp_path)

        tab_to(page, "Crear organización")
        page.keyboard.press("Enter")
        page.wait_for_url("**/new/")
        fill(page, name="Acme, una organización con un nombre largo", slug="acme")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_contain_text("Acme, una")
        # Ya hay dos: aparece el selector, con la nueva elegida.
        expect(page.locator("#organization-select")).to_have_value(page.url.split("/")[-2])
        assert_accessible(page, tmp_path)

        tab_to(page, "Añadir miembro")
        page.keyboard.press("Enter")
        page.wait_for_url("**/members/new/")
        fill(page, email="eva@x.org", display_name="Eva")
        page.keyboard.press("Enter")
        expect(page.locator("#link")).to_contain_text("/recover/")
        assert_accessible(page, tmp_path)
        # ``focused`` da los primeros 40 caracteres del enlace.
        tab_to(page, "Volver a Acme, una organización con un nombre largo"[:40])
        page.keyboard.press("Enter")
        expect(page.get_by_text("eva@x.org · Activa")).to_be_visible()

        # Invitar, y aceptar en otro navegador creando la cuenta.
        tab_to(page, "Invitar")
        page.keyboard.press("Enter")
        page.wait_for_url("**/invitations/new/")
        assert_accessible(page, tmp_path)
        fill(page, email="luis@x.org")
        page.keyboard.press("Enter")
        expect(page.locator("#link")).to_contain_text("/invitation/")
        assert_accessible(page, tmp_path)
        guest = chrome.new_context(reduced_motion="reduce").new_page()
        complaints = watch(guest, origin)
        guest.goto(page.locator("#link").inner_text())
        assert_accessible(guest, tmp_path)
        fill(guest, display_name="Luis", password=PASSWORD, password_again=PASSWORD)
        guest.keyboard.press("Enter")
        expect(guest.get_by_text("Ya puedes entrar")).to_be_visible()
        fill(guest, email="luis@x.org", password=PASSWORD)
        guest.keyboard.press("Enter")
        expect(guest.get_by_role("heading", level=1)).to_have_text("Tu cuenta")
        tab_to(page, "Volver a Acme, una organización con un nombre largo"[:40])
        page.keyboard.press("Enter")
        expect(page.get_by_text("luis@x.org · Activa")).to_be_visible()
        assert_accessible(page, tmp_path)
        assert not complaints, complaints
        guest.context.close()

        fill(page, name="Soporte")
        tab_to(page, "Crear grupo")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Soporte")
        tab_to(page, "choice")
        page.keyboard.type("eva")
        tab_to(page, "Añadir al grupo")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Añadida al grupo")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Eliminar grupo")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Eliminar Soporte")
        assert_accessible(page, tmp_path)
        tab_to(page, "confirmed")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Grupo eliminado")).to_be_visible()
    assert not problems, problems


def test_setting_up_email_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
    )
    assert created.returncode == 0, created.stderr

    with mailbox() as box, server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        page.goto(f"{origin}/console/capabilities/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Capacidades")
        assert_accessible(page, tmp_path)

        tab_to(page, "Añadir")
        page.keyboard.press("Enter")
        page.wait_for_url("**/email/configure/")
        assert_accessible(page, tmp_path)
        fill(page, host="127.0.0.1", port=str(box.port))
        tab_to(page, "security")
        page.keyboard.type("Sin")
        fill(page, sender="iam@example.org")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Falta probarla")).to_be_visible()
        assert_accessible(page, tmp_path)

        tab_to(page, "Probar")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Mira el mensaje en ana@x.org")).to_be_visible()
        assert [to for to, _ in box.messages] == ["ana@x.org"]
        tab_to(page, "Activar")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Activada.")).to_be_visible()
        assert_accessible(page, tmp_path)
        box.refuse = "MAIL"
        tab_to(page, "Probar")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Error de conexión")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Desactivar")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Desactivar Correo SMTP")
        assert_accessible(page, tmp_path)
    assert not problems, problems


def test_joining_and_entering_by_email_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    """Con el envío en segundo plano de verdad: registro, código, verificación y recuperación."""
    port = free_port()
    origin = f"http://localhost:{port}"
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")

    with mailbox() as box:
        data = {
            "KRONIAM_DATA_DIR": str(tmp_path),
            "KRONIAM_PUBLIC_URL": origin,
            "KRONIAM_SMTP_HOST": "127.0.0.1",
            "KRONIAM_SMTP_PORT": str(box.port),
            "KRONIAM_SMTP_SECURITY": "none",
            "KRONIAM_SMTP_SENDER": "iam@example.org",
        }
        assert migrate(**data).returncode == 0
        created = kroniam(
            *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
        )
        assert created.returncode == 0, created.stderr

        def received(count: int, pattern: str) -> str:
            for _ in range(100):
                if len(box.messages) >= count:
                    break
                time.sleep(0.1)
            found = re.search(pattern, read(box.messages[count - 1][1])[1])
            assert found, box.messages
            return found[0]

        with server(tmp_path / "log", TEST_PORT=str(port), **data):
            page = chrome.new_page(reduced_motion="reduce")
            problems = watch(page, origin)
            page.goto(f"{origin}/console/capabilities/")
            fill(page, email="ana@x.org", password=PASSWORD)
            page.keyboard.press("Enter")
            expect(page.get_by_role("heading", level=1)).to_have_text("Capacidades")
            assert_accessible(page, tmp_path)
            for code, steps in {
                "email": ("Añadir", "Probar", "Activar"),
                "recovery": ("Añadir", "Activar"),
                "signup": ("Añadir", "Activar"),
                "login-code": ("Añadir", "Activar"),
            }.items():
                page.goto(f"{origin}/console/capabilities/{code}/")
                for step in steps:
                    tab_to(page, step)
                    page.keyboard.press("Enter")
                    page.wait_for_load_state()
                    expect(page.get_by_role("button", name=step, exact=True)).to_have_count(
                        1 if step == "Probar" else 0
                    )
                expect(page.get_by_text("Activada.")).to_be_visible()
            assert_accessible(page, tmp_path)
            page.context.clear_cookies()

            page.goto(f"{origin}/login/")
            assert_accessible(page, tmp_path)
            tab_to(page, "Crear una cuenta")
            page.keyboard.press("Enter")
            page.wait_for_url("**/signup/")
            assert_accessible(page, tmp_path)
            fill(page, email="luis@x.org")
            page.keyboard.press("Enter")
            expect(page.get_by_role("heading", level=1)).to_have_text("Mira tu correo")
            assert_accessible(page, tmp_path)
            page.goto(received(2, rf"{origin}/signup/[\w-]+/"))
            assert_accessible(page, tmp_path)
            fill(page, display_name="Luis", password=PASSWORD, password_again=PASSWORD)
            page.keyboard.press("Enter")
            expect(page.get_by_text("Cuenta creada")).to_be_visible()

            tab_to(page, "Entrar con un código por correo")
            page.keyboard.press("Enter")
            page.wait_for_url("**/login/code/")
            assert_accessible(page, tmp_path)
            fill(page, email="luis@x.org")
            page.keyboard.press("Enter")
            page.wait_for_url("**/login/code/enter/")
            fill(page, code="1")
            page.keyboard.press("Enter")
            expect(page.get_by_text("El código no es correcto")).to_be_visible()
            assert_accessible(page, tmp_path)
            fill(page, code=received(3, r"\d{4} \d{4}"))
            page.keyboard.press("Enter")
            expect(page.get_by_role("heading", level=1)).to_have_text("Tu cuenta")
            expect(page.get_by_text("Verificado")).to_be_visible()
            page.context.clear_cookies()

            page.goto(f"{origin}/account/")
            fill(page, email="ana@x.org", password=PASSWORD)
            page.keyboard.press("Enter")
            expect(page.get_by_role("heading", level=1)).to_have_text("Tu cuenta")
            tab_to(page, "Verificar correo")
            page.keyboard.press("Enter")
            expect(page.get_by_text("Te hemos enviado un enlace")).to_be_visible()
            assert_accessible(page, tmp_path)
            page.goto(received(4, rf"{origin}/account/email/[\w-]+/"))
            assert_accessible(page, tmp_path)
            tab_to(page, "Verificar")
            page.keyboard.press("Enter")
            expect(page.get_by_text("Correo verificado.")).to_be_visible()

            tab_to(page, "Cambiar correo")
            page.keyboard.press("Enter")
            page.wait_for_url("**/account/email/change/")
            assert_accessible(page, tmp_path)
            fill(page, email="ana@nueva.example.org")
            page.keyboard.press("Enter")
            expect(page.get_by_role("heading", level=1)).to_have_text("Mira tu correo")
            page.goto(received(5, rf"{origin}/account/email/change/[\w-]+/"))
            assert_accessible(page, tmp_path)
            tab_to(page, "Cambiar correo")
            page.keyboard.press("Enter")
            expect(page.get_by_text("Correo cambiado.")).to_be_visible()
            expect(page.get_by_text("Correo: ana@nueva.example.org")).to_be_visible()
            received(6, "usa ahora otro correo")
            page.context.clear_cookies()

            page.goto(f"{origin}/login/")
            tab_to(page, "He olvidado la contraseña")
            page.keyboard.press("Enter")
            page.wait_for_url("**/recover/")
            assert_accessible(page, tmp_path)
            fill(page, email="luis@x.org")
            page.keyboard.press("Enter")
            expect(page.get_by_role("heading", level=1)).to_have_text("Mira tu correo")
            page.goto(received(7, rf"{origin}/recover/[\w-]+/"))
            fill(page, password=PASSWORD + " nueva", password_again=PASSWORD + " nueva")
            page.keyboard.press("Enter")
            expect(page.get_by_text("Contraseña cambiada")).to_be_visible()
    assert not problems, problems


def destination(page: Page, url: str) -> str:
    """A dónde redirige esa dirección, con la sesión del navegador y sin seguirla."""
    parts = urlsplit(url)
    cookies = "; ".join(f"{c['name']}={c['value']}" for c in page.context.cookies())
    connection = http.client.HTTPConnection("127.0.0.1", parts.port or 80, timeout=20)
    try:
        connection.request("GET", parts.path, headers={"Host": parts.netloc, "Cookie": cookies})
        return connection.getresponse().getheader("Location") or ""
    finally:
        connection.close()


def test_second_factor_and_google_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    """Activarlo, entrar con él, exigirlo a todos y salir hacia Google, que aquí es simulado."""
    port = free_port()
    origin = f"http://localhost:{port}"
    data = {"KRONIAM_DATA_DIR": str(tmp_path), "KRONIAM_PUBLIC_URL": origin}
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")
    assert migrate(**data).returncode == 0
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", TEST_PORT=str(port), **data):
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        title = page.get_by_role("heading", level=1)
        page.goto(f"{origin}/account/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        page.wait_for_url("**/account/")
        expect(page.get_by_text("Sin activar")).to_be_visible()
        tab_to(page, "Activar el segundo factor")
        page.keyboard.press("Enter")
        expect(title).to_have_text("Activar el segundo factor")
        # La política de contenido deja ver el QR.
        assert page.locator("main img").evaluate("image => image.naturalWidth") > 0
        assert_accessible(page, tmp_path)
        secret = page.locator("#secret").inner_text()
        fill(page, code=totp(secret))
        page.keyboard.press("Enter")
        expect(title).to_have_text("Guarda tus códigos de recuperación")
        codes = page.locator("li > code").all_inner_texts()
        assert len(codes) == 10
        assert_accessible(page, tmp_path)
        tab_to(page, "Ya los he guardado")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Te quedan 10 códigos")).to_be_visible()
        assert_accessible(page, tmp_path)

        for step in ("Añadir", "Activar"):
            page.goto(f"{origin}/console/capabilities/second-factor/")
            tab_to(page, step)
            page.keyboard.press("Enter")
            expect(page.get_by_role("button", name=step, exact=True)).to_have_count(0)
        expect(page.get_by_text("Activada.")).to_be_visible()

        page.goto(f"{origin}/console/capabilities/google/")
        tab_to(page, "Añadir")
        page.keyboard.press("Enter")
        expect(title).to_have_text("Configurar Google")
        expect(page.get_by_text(f"{origin}/login/with/google/callback/")).to_be_visible()
        assert_accessible(page, tmp_path)
        fill(page, client_id="1-a.apps.googleusercontent.com", client_secret="GOCSPX-prueba")  # noqa: S106
        page.keyboard.press("Enter")
        expect(page.get_by_text("Falta probarla")).to_be_visible()
        assert_accessible(page, tmp_path)
        assert not problems, problems

        # Sin salir a la red: donde iría Google hay una página vacía.
        left: list[Route] = []
        page.route("**/leave/*/", left.append)
        tab_to(page, "Probar")
        page.keyboard.press("Enter")
        for _ in range(200):
            if left:
                break
            page.wait_for_timeout(50)
        assert left, page.inner_text("main")
        address = destination(page, left[0].request.url)
        left[0].fulfill(body="<!DOCTYPE html><title>Google</title>", content_type="text/html")
        expect(page).to_have_title("Google")
        assert address.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        # Vuelve como si la persona cancelara allí.
        back = {"state": parse_qs(urlsplit(address).query)["state"][0], "error": "access_denied"}
        page.goto(f"{origin}/login/with/google/callback/?{urlencode(back)}")
        expect(page.get_by_text("La prueba falla: No se completó").first).to_be_visible()
        assert_accessible(page, tmp_path)

        page.context.clear_cookies()
        page.goto(f"{origin}/account/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        page.wait_for_url("**/login/second-factor/")
        assert_accessible(page, tmp_path)
        fill(page, code=codes[0])
        page.keyboard.press("Enter")
        expect(page.get_by_text("Te quedan 9.")).to_be_visible()
        assert_accessible(page, tmp_path)
    assert not problems, problems


@pytest.mark.parametrize("channel", ["chrome", "msedge"])
def test_passkeys_with_the_keyboard(playwright: Playwright, channel: str, tmp_path: Path) -> None:
    """Crear una y entrar con ella, con el dispositivo virtual de cada navegador."""
    port = free_port()
    origin = f"http://localhost:{port}"
    data = {"KRONIAM_DATA_DIR": str(tmp_path), "KRONIAM_PUBLIC_URL": origin}
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD, encoding="utf-8")
    assert migrate(**data).returncode == 0
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret_file)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", TEST_PORT=str(port), **data):
        try:
            browser = playwright.chromium.launch(channel=channel)
        except Error:
            if os.environ.get("CI") and channel == "chrome":
                raise
            pytest.skip(f"No está {channel}")
        page = browser.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        title = page.get_by_role("heading", level=1)
        devtools = page.context.new_cdp_session(page)
        devtools.send("WebAuthn.enable")
        device = devtools.send(
            "WebAuthn.addVirtualAuthenticator",
            {
                "options": {
                    "protocol": "ctap2",
                    "transport": "internal",
                    "hasResidentKey": True,
                    "hasUserVerification": True,
                    "isUserVerified": True,
                    "automaticPresenceSimulation": True,
                }
            },
        )["authenticatorId"]

        page.goto(f"{origin}/console/capabilities/passkeys/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")
        for step, after in (("Añadir", "Activar"), ("Activar", "Desactivar")):
            expect(page.get_by_role("button", name=step, exact=True)).to_be_visible()
            tab_to(page, step)
            page.keyboard.press("Enter")
            expect(page.get_by_role("button", name=after, exact=True)).to_be_visible()
            page.goto(f"{origin}/console/capabilities/passkeys/")
        page.goto(f"{origin}/account/")
        assert_accessible(page, tmp_path)
        tab_to(page, "Crear una passkey")
        page.keyboard.press("Enter")
        expect(title).to_have_text("Crear una passkey")
        assert_accessible(page, tmp_path)
        fill(page, name="Portátil")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Passkey creada")).to_be_visible()
        assert_accessible(page, tmp_path)

        # El mismo dispositivo no crea otra: lo dice el navegador.
        page.goto(f"{origin}/account/passkeys/")
        fill(page, name="Otra vez")
        page.keyboard.press("Enter")
        expect(page.get_by_text("ya tiene una passkey")).to_be_visible()

        page.context.clear_cookies()
        page.goto(f"{origin}/account/")
        tab_to(page, "Entrar con una passkey")
        page.keyboard.press("Enter")
        expect(title).to_have_text("Entrar con una passkey")
        assert_accessible(page, tmp_path)
        # Quien no pasa la huella o el PIN no entra.
        verified = {"authenticatorId": device, "isUserVerified": False}
        devtools.send("WebAuthn.setUserVerified", verified)
        tab_to(page, "Continuar")
        page.keyboard.press("Enter")
        expect(page.get_by_text("No se ha completado")).to_be_visible()
        assert_accessible(page, tmp_path)
        devtools.send("WebAuthn.setUserVerified", verified | {"isUserVerified": True})
        tab_to(page, "Continuar")
        page.keyboard.press("Enter")
        page.wait_for_url("**/account/")
        expect(page.get_by_text("Usada el")).to_be_visible()
        assert not problems, problems
        browser.close()
