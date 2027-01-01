"""Cada pantalla contra su captura de referencia (T9-06), en la imagen oficial de Playwright.

``KRONIAM_TEST_SCREENS=1`` las compara; ``accept`` guarda las nuevas como referencia, que se
revisan en el diff antes de confirmarlas. No es una declaración de conformidad con WCAG.
"""

import os
import re
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import engines
import pytest
from kroniam_test_settings import TEST_DB
from PIL import Image, ImageChops
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, expect
from running import free_port, kroniam, migrate, server
from test_browser import SETTLED, wide

MODE = os.environ.get("KRONIAM_TEST_SCREENS", "")
pytestmark = pytest.mark.skipif(
    not MODE or TEST_DB != "sqlite", reason="necesita KRONIAM_TEST_SCREENS"
)
REFERENCES = Path(__file__).parent / "screens"
PASSWORD = "caballo grapa correcto bateria"
SIZES = {"mobile": (375, 812), "desktop": (1280, 800)}
# Diferencia de color que se nota, y cuántos píxeles pueden tenerla.
THRESHOLD, TOLERANCE = 32, 0.0005

SEED = """
from datetime import UTC, datetime
from accounts.models import User
from applications import machines, permissions, roles
from applications.models import Client
from applications.services import ClientKind, add_client, register, set_first_party
from audit.services import CLI
from authorization import groups, organizations, people
from capabilities import services as capabilities
from capabilities.catalog import CATALOG
from invitations import services as invitations
from oidc.models import Consent
from organizations.models import Organization
ana = User.objects.get(email="ana@x.org")
default = Organization.objects.get(is_default=True)
eva, _, _ = people.create(ana, "eva@x.org", "Eva")
people.assign_role(ana, eva, "org.admin", default)
group = groups.create(ana, default, "Equipo")
groups.add_member(ana, group, eva)
application = register(ana, default, "notas", "Notas", "https://notas.example.org")
set_first_party(ana, application, True)
client, _ = add_client(ana, application, "Web", ClientKind.WEB, ["https://n.example.org/cb"])
Client.objects.filter(pk=client.pk).update(client_id="a" * 40)
editor = roles.define(ana, application, "editor", "Editor")
for code, name in (("notas:leer", "Leer notas"), ("notas:escribir", "Escribir notas")):
    permissions.define(ana, application, code, name)
permissions.assign(ana, editor, ["notas:leer"])
ends = datetime(2100, 1, 1, tzinfo=UTC)
machine, _ = add_client(ana, application, "Informes", ClientKind.SERVICE, [], expires_at=ends)
# Un número propio, para distinguir su página de la de un cliente web.
Client.objects.filter(pk=machine.pk).update(id=900, client_id="b" * 40)
machines.grant_role(ana, Client.objects.get(pk=900), editor)
Consent.objects.create(user=ana, client=client, scope="openid email")
capabilities.add(CATALOG["passkeys"], CLI)
capabilities.activate(CATALOG["passkeys"], CLI)
capabilities.add(CATALOG["invitations"], CLI)
capabilities.activate(CATALOG["invitations"], CLI)
invitations.invite(ana, default, "luis@x.org")
capabilities.add(CATALOG["google"], CLI)
"""

PUBLIC = ("/", "/login/", "/login/passkey/", "/no-existe/")
# Lo que ve quien entra desde una aplicación propia (ADR-25).
OWN = "/login/?next=/oauth/authorize%3Fclient_id%3D" + "a" * 40
# Con la sesión de un propietario. ``*`` es un identificador, y ``#``, un número.
PRIVATE = (
    *("/account/", "/account/data/", "/account/data/delete/", "/account/passkeys/"),
    *("/account/password/", "/account/second-factor/"),
    *("/console/", "/console/people/", "/console/people/*/", "/console/people/new/"),
    *("/console/applications/", "/console/applications/*/", "/console/applications/new/"),
    *("/console/applications/*/clients/#/", "/console/applications/*/clients/new/"),
    "/console/applications/*/roles/*/",
    # Una cuenta de servicio.
    "/console/applications/*/clients/900/",
    *("/console/organizations/", "/console/organizations/*/", "/console/organizations/new/"),
    *("/console/organizations/*/groups/*/", "/console/organizations/*/members/new/"),
    *("/console/organizations/*/invitations/new/", "/console/organizations/*/policies/"),
    *("/console/audit/", "/console/audit/*/", "/console/system/", "/console/capabilities/"),
    *("/console/capabilities/google/", "/console/capabilities/google/configure/"),
    *("/console/capabilities/passkeys/",),
)
# Las demás capacidades usan la misma pantalla; la API la dibujan Swagger UI y ReDoc.
SKIPPED = re.compile(r"/console/capabilities/(?!google|passkeys)[a-z-]+/|/api/|/django-admin/")
SETUP = "/setup/"

# Lo que cambia en cada ejecución se escribe siempre igual.
STEADY = r"""
() => {
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const fix = (text) => text
    .replace(/[0-9a-f]{8}-[0-9a-f-]{27}/g, "00000000-0000-0000-0000-000000000000")
    .replace(/\b[A-Za-z0-9]{40}\b/g, "a".repeat(40)).replace(/\b[0-9a-f]{32}\b/g, "0".repeat(32))
    .replace(/\d{4}-\d\d-\d\d/g, "2026-01-01").replace(/\d\d:\d\d(:\d\d)?/g, "00:00")
    .replace(/localhost:\d+/g, "localhost:8000").replace(/\d+\.\d+\.\d+(\.dev\d+)?/g, "0.0.0");
  while (walk.nextNode()) walk.currentNode.nodeValue = fix(walk.currentNode.nodeValue);
  for (const field of document.querySelectorAll("input:not([type=hidden])"))
    if (/\d{4}-\d\d-\d\d|localhost:|[0-9a-f]{8}-/.test(field.value)) field.value = fix(field.value);
  document.activeElement?.blur();
}
"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    folder = tmp_path_factory.mktemp("screens")
    port = free_port()
    origin = f"http://localhost:{port}"
    data = {"KRONIAM_DATA_DIR": str(folder), "KRONIAM_PUBLIC_URL": origin}
    secret = folder / "password"
    secret.write_text(PASSWORD, encoding="utf-8")
    assert migrate(**data).returncode == 0
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret)), **data
    )
    assert created.returncode == 0, created.stderr
    seeded = kroniam("shell", "--command", SEED, **data)
    assert seeded.returncode == 0, seeded.stderr
    with server(folder / "log", TEST_PORT=str(port), **data):
        yield origin


@pytest.fixture(scope="module")
def chromium(playwright: Playwright) -> Iterator[Browser]:
    with engines.running() as address:
        browser = engines.connect(playwright, "chromium", address)
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def empty(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Una instancia sin inicializar, para el asistente."""
    folder = tmp_path_factory.mktemp("setup")
    port = free_port()
    data = {"KRONIAM_DATA_DIR": str(folder)}
    assert migrate(**data).returncode == 0
    with server(folder / "log", TEST_PORT=str(port), **data):
        yield f"http://localhost:{port}"


@pytest.fixture(scope="module")
def signed_in(chromium: Browser, site: str) -> Iterator[BrowserContext]:
    """Una sola sesión para todas: cada acceso añadiría un evento a la auditoría."""
    context = chromium.new_context(reduced_motion="reduce")
    page = context.new_page()
    page.goto(f"{site}/login/")
    page.fill("[name=email]", "ana@x.org")
    page.fill("[name=password]", PASSWORD)
    page.press("[name=password]", "Enter")
    # Lleva a la consola o a la cuenta, según lo que pueda hacer.
    expect(page).not_to_have_url(re.compile("/login/"))
    page.close()
    yield context
    context.close()


@pytest.fixture(scope="module")
def links(signed_in: BrowserContext, site: str) -> dict[str, str]:
    """La primera dirección de cada forma a la que se llega pulsando enlaces."""
    page = signed_in.new_page()
    found: dict[str, str] = {}
    pending = ["/account/", "/console/"]
    while pending:
        url = pending.pop(0)
        if url == "/" or SKIPPED.match(url) or shape(url) in found:
            continue
        found[shape(url)] = url
        answer = page.goto(site + url)
        assert answer
        assert answer.status == 200, url
        targets = page.eval_on_selector_all(
            "a[href]", "all => all.map(a => a.getAttribute('href'))"
        )
        pending += [t.split("#")[0].split("?")[0] for t in targets if t.startswith("/")]
    page.close()
    return found


def shape(url: str) -> str:
    url = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "*", url)
    return re.sub(r"/(?!900/)\d+/", "/#/", url)


def test_every_screen_is_in_the_list(links: dict[str, str]) -> None:
    assert set(links) == set(PRIVATE)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", SIZES)
def test_screens_look_the_same(
    chromium: Browser,
    signed_in: BrowserContext,
    site: str,
    empty: str,
    links: dict[str, str],
    size: str,
    theme: str,
    tmp_path: Path,
) -> None:
    out = Path(os.environ.get("KRONIAM_TEST_SCREENS_OUT") or tmp_path)
    changed = []
    visitor = chromium.new_context(reduced_motion="reduce")
    outside, inside = visitor.new_page(), signed_in.new_page()
    targets = [(outside, site, url, url) for url in PUBLIC] + [(outside, site, "/own-login/", OWN)]
    targets += [(outside, empty, SETUP, SETUP), (outside, empty, "/front-empty/", "/")]
    targets += [(inside, site, name, links[name]) for name in PRIVATE]
    for page in (outside, inside):
        page.set_viewport_size({"width": SIZES[size][0], "height": SIZES[size][1]})
        page.emulate_media(color_scheme=theme, reduced_motion="reduce")  # type: ignore[arg-type]
    for page, origin, name, url in targets:
        page.goto(origin + url)
        page.evaluate("document.fonts.ready")
        page.evaluate(SETTLED)
        page.evaluate(STEADY)
        # El secreto del segundo factor y su QR son distintos cada vez.
        secret = [page.locator("main img"), page.locator("#secret")]
        shot = page.screenshot(full_page=True, mask=secret, mask_color="#888888")
        file = f"{file_name(name)}-{size}-{theme}.png"
        if problem := compare(shot, REFERENCES / file):
            out.mkdir(parents=True, exist_ok=True)
            (out / file).write_bytes(shot)
            changed.append(f"{file}: {problem}")
    visitor.close()
    inside.close()
    assert not changed, "\n".join([f"Capturas nuevas en {out}", *changed])


def file_name(shape: str) -> str:
    text = shape.replace("*", "uno").replace("#", "uno").strip("/")
    return text.replace("/", "-") or "inicio"


def compare(shot: bytes, reference: Path) -> str:
    """Qué cambia, o vacío. Con ``accept`` guarda la nueva si es distinta."""
    problem = "no hay referencia"
    now = Image.open(BytesIO(shot)).convert("RGB")
    if reference.exists():
        before = Image.open(reference).convert("RGB")
        if before.size != now.size:
            problem = f"medía {before.size} y mide {now.size}"
        else:
            bands = ImageChops.difference(before, now).split()
            worst = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
            count = sum(worst.histogram()[THRESHOLD:])
            problem = ""
            if count > TOLERANCE * now.width * now.height:
                problem = f"{count} píxeles distintos"
    if problem and MODE == "accept":
        reference.parent.mkdir(exist_ok=True)
        # Sin paleta: con 256 colores, los bordes de los logotipos cambian los de estado.
        now.save(reference, optimize=True)
        return ""
    return problem


def test_zoom_forced_colors_and_motion(
    signed_in: BrowserContext, site: str, links: dict[str, str]
) -> None:
    page = signed_in.new_page()
    problems = []
    for name in PRIVATE:
        # 1280 px al 400 %.
        page.set_viewport_size({"width": 320, "height": 200})
        page.emulate_media(reduced_motion="reduce", forced_colors="none")
        page.goto(site + links[name])
        if not fits(page):
            problems.append(f"{name} se desborda al 400 %: {wide(page)}")
        if moving := page.evaluate(MOVING):
            problems.append(f"{name} se mueve: {moving}")
        page.emulate_media(forced_colors="active")
        if invisible := page.evaluate(INVISIBLE):
            problems.append(f"{name} no distingue sin colores propios: {invisible}")
    page.close()
    assert not problems, "\n".join(problems)


def fits(page: Page) -> bool:
    return bool(
        page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
    )


MOVING = """
[...document.querySelectorAll("*")].filter((e) => {
  const style = getComputedStyle(e);
  const all = `${style.transitionDuration}, ${style.animationDuration}`.split(", ");
  return Math.max(...all.map(parseFloat)) > 0.01;
}).map((e) => e.className || e.tagName).slice(0, 5)
"""
# Con contraste forzado no hay fondos propios: un control sin borde parece texto.
INVISIBLE = """
[...document.querySelectorAll("button, input:not([type=hidden]), select, textarea")]
  .filter((e) => e.offsetParent && !["checkbox", "radio"].includes(e.type))
  .filter((e) => getComputedStyle(e).borderStyle === "none" || !e.getBoundingClientRect().height)
  .map((e) => `${e.tagName}.${e.className} ${e.textContent.trim().slice(0, 20)}`).slice(0, 5)
"""
