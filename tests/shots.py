"""Rehace las capturas del README y de la página: ``uv run python tests/shots.py``.

Levanta una instalación nueva con personas inventadas y la recorre con Google Chrome, en claro
y en oscuro. No compara nada: las capturas de referencia son las de ``test_screens.py``.
"""

import base64
import hashlib
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from PIL import Image
from playwright.sync_api import BrowserContext, ViewportSize, sync_playwright
from running import free_port, kroniam, migrate, server

OUT = Path(__file__).parent.parent / "docs" / "images"
PASSWORD = "caballo grapa correcto bateria"
SIZE: ViewportSize = {"width": 1280, "height": 800}
SEED = """
from accounts.models import User
from applications import roles
from applications.services import ClientKind, add_client, give, register
from audit.services import CLI
from authorization import groups, organizations, people
from capabilities import services as capabilities
from capabilities.catalog import CATALOG
from invitations import services as invitations
from organizations.models import Organization
ana = User.objects.get()
User.objects.update(display_name="Ana Torres")
home = Organization.objects.get(is_default=True)
Organization.objects.update(name="Librería Norte", slug="libreria-norte")
home.refresh_from_db()
for code in ("passkeys", "invitations"):
    capabilities.add(CATALOG[code], CLI)
    capabilities.activate(CATALOG[code], CLI)
team = groups.create(ana, home, "Tienda")
for email, name in (
    ("bruno@example.org", "Bruno Díaz"),
    ("carla@example.org", "Carla Ruiz"),
    ("diego@example.org", "Diego Vega"),
):
    person, _, _ = people.create(ana, email, name)
    groups.add_member(ana, team, person)
people.assign_role(ana, User.objects.get(email="bruno@example.org"), "org.admin", home)
invitations.invite(ana, home, "elena@example.org")
organizations.set_policies(ana, home, False, 24)
organizations.create(ana, "Taller Sur", "taller-sur")
app = register(ana, home, "pedidos", "Pedidos", "https://pedidos.example.org")
roles.define(ana, app, "editor", "Editor")
roles.define(ana, app, "lector", "Lector")
client, _ = add_client(ana, app, "Web", ClientKind.WEB, ["https://pedidos.example.org/callback"])
add_client(ana, app, "Panel", ClientKind.FRONTEND, ["https://panel.example.org/"])
print(client.client_id, app.pk, home.pk)
"""


def save(context: BrowserContext, address: str, name: str) -> None:
    page = context.new_page()
    page.goto(address)
    page.evaluate("document.fonts.ready.then(() => document.activeElement?.blur())")
    image = Image.open(BytesIO(page.screenshot())).convert("RGB")
    image.save(OUT / f"{name}.webp", quality=82, method=6)
    page.close()


def main() -> None:
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder, port = Path(name), free_port()
        origin = f"http://localhost:{port}"
        data = {"KRONIAM_DATA_DIR": name, "KRONIAM_PUBLIC_URL": origin}
        secret = folder / "password"
        secret.write_text(PASSWORD, encoding="utf-8")
        for step in (
            migrate(**data),
            kroniam(
                "create-owner", "--email", "ana@example.org", "--password-file", str(secret), **data
            ),
            seeded := kroniam("shell", "--command", SEED, **data),
        ):
            assert step.returncode == 0, step.stderr
        client, application, home = seeded.stdout.split()[-3:]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(b"v" * 64).digest()).decode()
        query = {
            "client_id": client,
            "response_type": "code",
            "redirect_uri": "https://pedidos.example.org/callback",
            "scope": "openid profile email roles",
            "state": "s",
            "nonce": "n",
            "code_challenge": challenge.rstrip("="),
            "code_challenge_method": "S256",
        }
        pages = {
            "permiso": f"/oauth/authorize?{urlencode(query)}",
            "consola": "/console/",
            "personas": "/console/people/",
            "organizacion": f"/console/organizations/{home}/",
            "aplicacion": f"/console/applications/{application}/",
            "capacidades": "/console/capabilities/",
            "auditoria": "/console/audit/",
            "cuenta": "/account/",
        }
        with (
            server(folder / "log", TEST_PORT=str(port), **data),
            sync_playwright() as playwright,
        ):
            chrome = playwright.chromium.launch(channel="chrome")
            first = chrome.new_context(viewport=SIZE)
            page = first.new_page()
            page.goto(f"{origin}/login/")
            page.fill("[name=email]", "ana@example.org")
            page.fill("[name=password]", PASSWORD)
            page.click("main button[type=submit]")
            page.wait_for_url(f"{origin}/**")
            page.goto(f"{origin}/console/")
            state = first.storage_state()
            for theme, suffix in (("light", ""), ("dark", "-oscuro")):
                look: dict[str, Any] = {
                    "viewport": SIZE,
                    "device_scale_factor": 2,
                    "color_scheme": theme,
                }
                outside, inside = (
                    chrome.new_context(**look),
                    chrome.new_context(**look, storage_state=state),
                )
                save(outside, f"{origin}/login/", f"acceso{suffix}")
                for title, path in pages.items():
                    save(inside, origin + path, f"{title}{suffix}")
            chrome.close()


if __name__ == "__main__":
    main()
