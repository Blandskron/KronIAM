"""Registrar una aplicación desde la terminal con un manifiesto (T3-12)."""

import stat
import sys
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.auth.hashers import check_password
from django.core.management import CommandError, call_command

from accounts.models import User
from applications import roles
from applications.models import Application, ApplicationRole, Client, ClientPermission
from audit.models import AuditEvent
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db

MANIFEST = """
code = "notas"
name = "Notas"
resource = "https://api.notas.example.org"

[[roles]]
code = "editor"
name = "Editor"

[[roles]]
code = "lector"
name = "Lector"

[[clients]]
name = "web"
kind = "web"
redirect_uris = ["https://notas.example.org/callback"]
post_logout_redirect_uris = ["https://notas.example.org/"]
secret_file = "web.secret"

[[clients]]
name = "spa"
kind = "frontend"
redirect_uris = ["https://notas.example.org/spa"]

[[clients]]
name = "api"
kind = "api"
secret_file = "api.secret"
"""


def register(path: Path, *options: str) -> list[str]:
    out = StringIO()
    call_command("register_application", str(path), *options, stdout=out)
    return out.getvalue().splitlines()


@pytest.fixture
def manifest(owner: User, tmp_path: Path) -> Path:
    path = tmp_path / "notas.toml"
    path.write_text(MANIFEST, encoding="utf-8")
    return path


def test_it_can_say_that_the_application_is_own(manifest: Path) -> None:
    register(manifest)
    application = Application.objects.across_organizations().get(code="notas")
    assert not application.first_party
    own = MANIFEST.replace('name = "Notas"', 'name = "Notas"\nfirst_party = true', 1)
    manifest.write_text(own, encoding="utf-8")
    register(manifest)
    application.refresh_from_db()
    assert application.first_party
    manifest.write_text(own.replace("true", '"si"'), encoding="utf-8")
    with pytest.raises(CommandError, match="first_party"):
        register(manifest)


def test_the_manifest_registers_everything_once(manifest: Path) -> None:
    lines = register(manifest)
    assert lines[:7] == [
        "Aplicación notas registrada.",
        "Rol editor creado.",
        "Rol lector creado.",
        "Cliente web creado.",
        "Cliente spa creado.",
        "Cliente api creado.",
        "Issuer: sin URL pública todavía",
    ]
    application = Application.objects.across_organizations().get(code="notas")
    assert application.resource == "https://api.notas.example.org"
    clients = {c.name: c for c in Client.objects.filter(application=application)}
    assert {name: c.kind for name, c in clients.items()} == {
        "web": "web",
        "spa": "frontend",
        "api": "api",
    }
    assert f"Cliente web: client_id {clients['web'].client_id}" in lines
    # El secreto se escribe una vez, solo legible por su dueño, y en la base solo su hash.
    secret = (manifest.parent / "web.secret").read_text(encoding="utf-8").strip()
    assert len(secret) == 128
    assert check_password(secret, clients["web"].client_secret)
    assert secret not in "\n".join(lines)
    if sys.platform != "win32":
        assert stat.S_IMODE((manifest.parent / "web.secret").stat().st_mode) == 0o600
    assert not (manifest.parent / "spa.secret").exists()
    events = AuditEvent.objects.filter(action="client.created")
    assert {event.actor_type for event in events} == {"cli"}

    before = AuditEvent.objects.count()
    assert register(manifest)[0] == "Sin cambios."
    assert AuditEvent.objects.count() == before
    assert (manifest.parent / "web.secret").read_text(encoding="utf-8").strip() == secret


def test_it_says_what_changed(manifest: Path) -> None:
    register(manifest)
    text = MANIFEST.replace('name = "Notas"', 'name = "Notas 2"').replace(
        '"https://notas.example.org/"]', '"https://notas.example.org/adios"]'
    )
    manifest.write_text(text.replace('name = "Lector"', 'name = "Lectora"'), encoding="utf-8")
    assert register(manifest)[:3] == [
        "Aplicación notas: name cambiado.",
        "Rol lector: nombre cambiado.",
        "Cliente web: retornos cambiados.",
    ]


def test_nothing_is_withdrawn_unless_asked(manifest: Path, owner: User) -> None:
    register(manifest)
    home = Organization.objects.get(is_default=True)
    editor = ApplicationRole.objects.get(code="editor")
    roles.grant(owner, editor, owner, home)
    # Sin roles y solo con el primer cliente.
    shorter = MANIFEST.split("[[roles]]")[0] + "[[clients]]" + MANIFEST.split("[[clients]]")[1]
    manifest.write_text(shorter, encoding="utf-8")
    lines = register(manifest)
    assert lines[0] == "Sin cambios."
    assert "Aviso: Rol editor: no está en el manifiesto; se conserva." in lines
    assert "Aviso: Cliente spa: no está en el manifiesto; sigue activo." in lines
    assert ApplicationRole.objects.filter(code="editor").exists()

    lines = register(manifest, "--prune")
    assert "Rol editor retirado, con 1 asignaciones." in lines
    assert "Cliente spa desactivado." in lines
    assert not ApplicationRole.objects.exists()
    assert not Client.objects.get(name="spa").enabled
    assert AuditEvent.objects.filter(action="application_role.deleted").count() == 2


def test_a_secret_can_be_supplied_and_renewed(manifest: Path) -> None:
    mine = "s" * 40
    (manifest.parent / "web.secret").write_text(mine + "\n", encoding="utf-8")
    register(manifest)
    assert check_password(mine, Client.objects.get(name="web").client_secret)
    # Cambiarlo en el archivo lo cambia en KronIAM.
    (manifest.parent / "web.secret").write_text("t" * 40, encoding="utf-8")
    assert "Cliente web: secreto cambiado." in register(manifest)
    # Si se pierde, no se inventa otro sin pedirlo.
    (manifest.parent / "web.secret").unlink()
    with pytest.raises(CommandError, match="--renew-secret web"):
        register(manifest)
    assert "Cliente web: secreto cambiado." in register(manifest, "--renew-secret", "web")
    renewed = (manifest.parent / "web.secret").read_text(encoding="utf-8").strip()
    client = Client.objects.get(name="web")
    assert check_password(renewed, client.client_secret)
    assert not client.previous_secret

    # Sin corte: el anterior vale unas horas más, también si se cambia en el archivo.
    register(manifest, "--renew-secret", "web", "--keep-previous", "2")
    client.refresh_from_db()
    assert client.previous_secret_works
    assert check_password(renewed, client.previous_secret)
    assert register(manifest)[0] == "Sin cambios."
    with pytest.raises(CommandError, match="de 0 a 24"):
        register(manifest, "--keep-previous", "25")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            ('secret_file = "web.secret"', 'secret = "abc"'),
            "Clave desconocida en un cliente: secret",
        ),
        (('kind = "api"', 'kind = "movil"'), "web, frontend, api, service o agent"),
        (('secret_file = "api.secret"', ""), "necesita secret_file"),
        (('code = "notas"', 'code = "Notas"'), "minúsculas"),
        (('code = "lector"', 'code = "editor"'), "repetido"),
        (("https://notas.example.org/callback", "http://notas.example.org/c"), "invalid_scheme"),
        (('kind = "api"', 'kind = "api"\nredirect_uris = ["https://x.org/"]'), "retornos"),
        (('name = "Notas"', 'name = "Notas"\norganization = "nada"'), "No existe"),
        (('code = "notas"', "code = "), "TOML"),
        (('kind = "api"', 'kind = "api"\nkroniam_permissions = []'), "solo un servicio o un"),
        (
            ('kind = "api"', 'kind = "service"\nroles = []\nkroniam_permissions = []'),
            "no lleva roles",
        ),
        (
            ('kind = "api"', 'kind = "service"\nkroniam_permissions = ["kroniam:roles:assign"]'),
            "no se le puede dar kroniam:roles:assign",
        ),
    ],
)
def test_a_wrong_manifest_changes_nothing(
    manifest: Path, change: tuple[str, str], message: str
) -> None:
    manifest.write_text(MANIFEST.replace(*change, 1), encoding="utf-8")
    with pytest.raises(CommandError, match=message):
        register(manifest)
    assert not Application.objects.across_organizations().exists()
    assert not Client.objects.exists()


def test_a_client_keeps_its_kind(manifest: Path) -> None:
    register(manifest)
    manifest.write_text(
        MANIFEST.replace('kind = "frontend"', 'kind = "web"\nsecret_file = "spa.secret"'),
        encoding="utf-8",
    )
    with pytest.raises(CommandError, match="no cambia de tipo"):
        register(manifest)


def test_it_declares_a_service_that_administers_kroniam(manifest: Path) -> None:
    """Lo que dice es lo que puede en la organización dueña, y nada más (ADR-32)."""
    service = """
[[clients]]
name = "altas"
kind = "service"
secret_file = "altas.secret"
kroniam_permissions = ["kroniam:members:manage"]
"""
    manifest.write_text(MANIFEST + service, encoding="utf-8")
    assert "Cliente altas: permisos en KronIAM cambiados." in register(manifest)
    client = Client.objects.get(name="altas")
    given = ClientPermission.objects.filter(client=client)
    assert client.manages_kroniam
    both = ["kroniam:members:manage", "kroniam:members:read"]
    assert sorted(given.values_list("permission", flat=True)) == both
    event = AuditEvent.objects.get(action="client.permissions_changed")
    assert (event.actor_type, event.metadata["added"]) == ("cli", " ".join(both))
    assert register(manifest)[0] == "Sin cambios."

    less = service.replace("members:manage", "applications:read")
    manifest.write_text(MANIFEST + less, encoding="utf-8")
    register(manifest)
    assert list(given.values_list("permission", flat=True)) == ["kroniam:applications:read"]
    # Con quién habla no cambia: un secreto repartido no gana otro destino.
    other = service.replace('kroniam_permissions = ["kroniam:members:manage"]', "roles = []")
    manifest.write_text(MANIFEST + other, encoding="utf-8")
    with pytest.raises(CommandError, match="ya administra KronIAM, y eso no cambia"):
        register(manifest)


def test_it_needs_an_initialized_instance(tmp_path: Path, db: None) -> None:
    path = tmp_path / "notas.toml"
    path.write_text(MANIFEST, encoding="utf-8")
    with pytest.raises(CommandError, match="create-owner"):
        register(path)


def test_an_application_of_another_organization_is_not_taken(manifest: Path, owner: User) -> None:
    register(manifest)
    other = Organization.objects.create(name="Otra", slug="otra")
    Membership.objects.create(user=owner, organization=other, status="active")
    text = MANIFEST.replace('name = "Notas"', 'name = "Notas"\norganization = "otra"', 1)
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(CommandError, match="otra organización"):
        register(manifest)
