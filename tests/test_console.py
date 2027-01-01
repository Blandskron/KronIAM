import hashlib
import json
import re
from pathlib import Path

from django.db import connection
from django.test import Client
from relying import App

from accounts.models import User
from applications import administration, machines, permissions, roles
from applications import services as registry
from audit.models import AuditEvent
from audit.services import CLI
from authorization import groups
from authorization.models import RoleAssignment
from capabilities import services as capabilities
from capabilities.email import EMAIL
from console.admin import site
from core import signing
from core.models import SigningKey
from oidc.models import Consent
from organizations.models import Organization

ROOT = Path(__file__).parent.parent
KDS = ROOT / "core" / "static" / "kds"
CONSOLE = ["/console/", "/console/system/", "/django-admin/", "/django-admin/accounts/user/"]


def test_anonymous_is_asked_to_log_in(client: Client, owner: User) -> None:
    for path in CONSOLE[:2]:
        assert client.get(path)["Location"] == f"/login/?next={path}"
    response = client.get("/django-admin/", follow=True)
    assert response.redirect_chain[-1][0] == "/login/?next=/django-admin/"


def test_the_front_page_says_where_everything_is(client: Client, owner: User) -> None:
    page = client.get("/").content.decode()
    for address in ("/login/?next=/", "/api/docs/", "/api/redoc/", "/api/v1/openapi.json"):
        assert f'href="{address}"' in page
        assert client.get(address).status_code == 200
    assert "docs/guias/integrar.md" in page
    assert "create-owner" not in page
    assert owner.email not in page


def test_ordinary_user_gets_404(client: Client, person: User) -> None:
    # ``is_superuser`` por sí solo no concede nada.
    User.objects.filter(pk=person.pk).update(is_superuser=True)
    client.force_login(person)

    assert client.get("/")["Location"] == "/account/"
    for path in CONSOLE:
        response = client.get(path, follow=True)
        assert response.status_code == 404
        assert "Página no encontrada" in response.content.decode()


def test_expired_role_closes_the_console(owner_client: Client) -> None:
    assert owner_client.get("/")["Location"] == "/console/"
    RoleAssignment.objects.across_organizations().update(expires_at="2000-01-01T00:00:00Z")

    for path in CONSOLE:
        assert owner_client.get(path, follow=True).status_code == 404


def test_system_page_shows_the_real_state(owner_client: Client) -> None:
    html = owner_client.get("/console/system/").content.decode()

    engine = {"sqlite": "SQLite", "postgresql": "PostgreSQL"}[connection.vendor]
    number = ".".join(str(n) for n in connection.get_database_version())
    for value in ("Local", f"{engine} {number}", "Sin confirmar", "Sin configurar"):
        assert f"<td>{value}</td>" in html
    home = owner_client.get("/console/").content.decode()
    assert ("Base SQLite" in home) == (connection.vendor == "sqlite")


def test_the_tools_follow_the_theme(owner_client: Client) -> None:
    owner_client.post("/theme/", {"theme": "dark"})
    for path in ("/django-admin/", "/api/docs/"):
        html = owner_client.get(path).content.decode()
        assert re.search(r'kroniam/theme\.js" data-theme="dark"', html), path
    admin = owner_client.get("/django-admin/").content.decode()
    # Ni el selector de Django ni su guion, que recuerda otra elección.
    assert "theme-toggle" not in admin
    assert "admin/js/theme" not in admin


def test_django_admin_is_read_only(owner_client: Client, owner: User) -> None:
    application = App.create(owner, owner, resource="https://api.example.org").client
    Consent.objects.create(user=owner, client=application, scope="openid")
    signing.active()
    home = Organization.objects.get(is_default=True)
    team = groups.create(owner, home, "Equipo")
    groups.add_member(owner, team, owner)
    groups.grant(owner, team, "org.admin")
    editor = roles.define(owner, application.application, "editor", "Editor")
    roles.grant_to_group(owner, editor, team)
    permissions.define(owner, application.application, "notas:leer", "Leer")
    service, _ = registry.add_client(
        owner, application.application, "Servicio", registry.ClientKind.SERVICE, []
    )
    machines.grant_role(owner, service, editor)
    agent, _ = registry.add_client(
        *(owner, application.application, "Altas", registry.ClientKind.SERVICE, []),
        manages_kroniam=True,
    )
    administration.set_permissions(owner, home, agent, ["kroniam:members:read"])
    capabilities.add(EMAIL, CLI)
    events = AuditEvent.objects.count()
    for model in site._registry:
        base = f"/django-admin/{model._meta.app_label}/{model._meta.model_name}/"
        row = model._base_manager.first()
        assert row, model
        page = owner_client.get(f"{base}{row.pk}/change/")
        assert page.status_code == 200
        assert 'name="_save"' not in page.content.decode()
        for path in ("add/", f"{row.pk}/change/", f"{row.pk}/delete/"):
            assert owner_client.post(f"{base}{path}", {"post": "yes"}).status_code == 403
        owner_client.post(base, {"action": "delete_selected", "_selected_action": str(row.pk)})
        assert model._base_manager.filter(pk=row.pk).exists()
    assert AuditEvent.objects.count() == events


def test_django_admin_shows_no_secrets(owner_client: Client, owner: User) -> None:
    page = owner_client.get(f"/django-admin/accounts/user/{owner.pk}/change/").content.decode()

    assert owner.email in page
    assert owner.password.startswith("argon2")
    assert "argon2" not in page
    # Tampoco el resumen del secreto de un cliente ni la clave de firma, aunque esté cifrada.
    client = App.create(owner, owner).client
    signing.active()
    key = SigningKey.objects.get()
    page = owner_client.get(
        f"/django-admin/applications/client/{client.pk}/change/"
    ).content.decode()
    assert client.client_id in page
    assert "client_secret$" not in page
    page = owner_client.get(f"/django-admin/core/signingkey/{key.pk}/change/").content.decode()
    assert key.private_key not in page
    # La contraseña no se cambia sin auditoría, y se sale por el camino de siempre.
    for path in ("password_change/", "password_change/done/"):
        assert owner_client.get(f"/django-admin/{path}").status_code == 404
    owner_client.post("/django-admin/logout/")
    assert owner_client.get("/console/").status_code == 302
    assert AuditEvent.objects.filter(action="session.ended").exists()


# Sistema de diseño


def test_design_system_is_the_published_one() -> None:
    origin = json.loads((KDS / "origin.json").read_text(encoding="ascii"))
    files = {
        path.relative_to(KDS).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in KDS.rglob("*")
        if path.is_file() and path.name != "origin.json"
    }

    assert files == origin["sha256"]


def test_interface_adds_no_colors_nor_inline_code() -> None:
    css = (ROOT / "core/static/kroniam/app.css").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-f]{3,8}\b|\b(rgb|hsl|oklch|color-mix)a?\(", css, re.IGNORECASE)
    used = set(re.findall(r"var\((--[\w-]+)", css))
    assert used <= set(re.findall(r"(--[\w-]+):", (KDS / "core.css").read_text(encoding="utf-8")))

    templates = list(ROOT.glob("[!.]*/templates/**/*.html"))
    assert len(templates) > 10
    for path in templates:
        html = path.read_text(encoding="utf-8")
        assert not re.search(r"<style|\sstyle=|\son\w+=|<script(?! src=)|https?://", html), path
