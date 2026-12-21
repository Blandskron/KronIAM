from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from conftest import PASSWORD
from django.contrib.auth import authenticate
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client
from django.utils import timezone
from processes import run_together
from pytest_django import Settings

from accounts.models import PasswordLink, User
from accounts.services import issue_password_link
from audit.models import AuditEvent
from audit.services import CLI
from authorization.services import is_platform_owner
from core import instance
from installation.services import Owner, Status, initialize_from_cli, issue_code, status

NEW = "otra frase larga y distinta"
FORM = {"password": NEW, "password_again": NEW}


def recover(*arguments: str) -> tuple[str, str]:
    out, err = StringIO(), StringIO()
    call_command("recover", *arguments, stdout=out, stderr=err)
    return out.getvalue().strip(), err.getvalue()


def suspend(user: User) -> None:
    User.objects.filter(pk=user.pk).update(status=User.Status.SUSPENDED)


# Enlace


def test_link_works_once_and_closes_sessions(client: Client, owner: User) -> None:
    client.force_login(owner)
    visitor = Client()
    link, err = recover("owner", "--email", "Ana@X.org")
    assert "caduca en 15 minutos" in err

    # Mirar el enlace no lo gasta, ni una contraseña débil.
    page = visitor.get(link)
    assert page.status_code == 200
    assert "ana@x.org" in page.content.decode()
    assert visitor.post(link, {"password": "corta", "password_again": "corta"}).status_code == 200
    assert client.get("/console/").status_code == 200

    response = visitor.post(link, FORM)

    assert response["Location"] == "/login/"
    assert "Contraseña cambiada" in visitor.get("/login/").content.decode()
    # No inicia sesión y cierra las anteriores.
    assert visitor.get("/console/").status_code == 302
    assert client.get("/console/").status_code == 302
    assert authenticate(username="ana@x.org", password=NEW) == owner
    for method in (visitor.get, visitor.post):
        assert method(link, FORM).status_code == 404
    events = AuditEvent.objects.filter(action__startswith="password.").order_by("pk")
    assert [(e.action, e.actor_type, e.subject_id) for e in events] == [
        ("password.link_issued", "cli", owner.pk),
        ("password.changed", "anonymous", owner.pk),
    ]


def test_changing_it_with_an_open_session_still_shows_the_notice(
    owner_client: Client, owner: User
) -> None:
    link, _ = recover("owner", "--email", owner.email)

    page = owner_client.post(link, FORM, follow=True)

    assert page.redirect_chain == [("/login/", 302)]
    assert "Contraseña cambiada" in page.content.decode()


def test_expired_replaced_and_suspended_links_fail(
    client: Client, owner: User, person: User
) -> None:
    old, _ = recover("owner", "--email", "ana@x.org")
    current, _ = recover("owner", "--email", "ana@x.org")
    assert client.get(old).status_code == 404
    assert client.get(current).status_code == 200
    PasswordLink.objects.update(expires_at=timezone.now())
    assert client.get(current).status_code == 404
    assert client.post(current, FORM).status_code == 404

    token, _ = issue_password_link(person, timedelta(minutes=1), CLI)
    suspend(person)
    assert client.post(f"/recover/{token}/", FORM).status_code == 404
    assert authenticate(username="ana@x.org", password=PASSWORD) == owner


@pytest.mark.django_db(transaction=True)
def test_simultaneous_uses_change_the_password_once(owner: User) -> None:
    token, _ = issue_password_link(owner, timedelta(minutes=15), CLI)
    imports = "from accounts.services import InvalidLinkError, set_password_with_link\n"
    code = f"""
try:
    set_password_with_link({token!r}, f"frase larga del proceso {{os.getpid()}}")
    print("cambiada")
except InvalidLinkError:
    print("rechazada")
"""
    results = [output.strip() for output in run_together(imports, code, 4)]

    assert sorted(results) == ["cambiada"] + ["rechazada"] * 3


def test_link_unlocks_the_account(client: Client, owner: User) -> None:
    for _ in range(11):
        client.post("/login/", {"email": "ana@x.org", "password": "mal"})
    link, _ = recover("owner", "--email", "ana@x.org")
    client.post(link, FORM)

    response = client.post("/login/", {"email": "ana@x.org", "password": NEW})
    assert response.status_code == 302


def test_token_is_not_stored(owner: User) -> None:
    link, _ = recover("owner", "--email", "ana@x.org")
    token = link.rstrip("/").rpartition("/")[2]

    assert len(token) == 43
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names(cursor):
            cursor.execute("SELECT * FROM " + connection.ops.quote_name(table))  # noqa: S608
            assert token not in repr(cursor.fetchall())


def test_owner_link_is_only_for_active_owners(owner: User, person: User) -> None:
    for email in ("eva@x.org", "nadie@x.org", "no es un correo"):
        with pytest.raises(CommandError, match="ningún propietario activo"):
            recover("owner", "--email", email)
    suspend(owner)
    with pytest.raises(CommandError, match="ningún propietario activo"):
        recover("owner", "--email", "ana@x.org")
    assert not PasswordLink.objects.exists()


# Conceder


def test_grant_owner_only_without_an_active_owner(owner: User, person: User) -> None:
    with pytest.raises(CommandError, match="Ya hay un propietario activo"):
        recover("grant-owner", "--email", "eva@x.org")
    assert not is_platform_owner(person)

    suspend(owner)
    with pytest.raises(CommandError, match="ningún usuario activo"):
        recover("grant-owner", "--email", "nadie@x.org")
    recover("grant-owner", "--email", "eva@x.org")

    person = User.objects.get(pk=person.pk)
    assert is_platform_owner(person)
    assert person.is_superuser
    assert User.objects.count() == 2
    event = AuditEvent.objects.get(action="platform_owner.granted")
    assert (event.actor_type, event.subject_id) == ("cli", person.pk)
    with pytest.raises(CommandError, match="Ya hay un propietario activo"):
        recover("grant-owner", "--email", "eva@x.org")


@pytest.mark.django_db(transaction=True)
def test_simultaneous_grants_make_one_owner(owner: User) -> None:
    for n in range(4):
        User.objects.create_user(f"u{n}@x.org", PASSWORD, status=User.Status.ACTIVE)
    suspend(owner)
    imports = "import random\nfrom installation.recovery import OwnerExistsError, grant_owner\n"
    code = """
try:
    grant_owner(f"u{random.randrange(4)}@x.org")
    print("concedido")
except OwnerExistsError:
    print("rechazado")
"""
    results = [output.strip() for output in run_together(imports, code, 4)]

    assert sorted(results) == ["concedido"] + ["rechazado"] * 3


# Reiniciar una instalación bloqueada


@pytest.fixture
def blocked(db: None, volume: Path, settings: Settings) -> str:
    identifier = uuid4()
    instance.mark_initialized(settings.KRONIAM, identifier, timezone.now())
    assert status() is Status.BLOCKED
    return str(identifier)


def test_reset_needs_the_written_confirmation(blocked: str) -> None:
    with pytest.raises(CommandError, match="no coincide"):
        recover("reset-installation", "--confirm", "si")
    with patch("builtins.input", side_effect=EOFError), pytest.raises(CommandError, match="--conf"):
        recover("reset-installation")
    assert status() is Status.BLOCKED

    with patch("builtins.input", return_value=blocked):
        recover("reset-installation")

    assert status() is Status.UNINITIALIZED
    event = AuditEvent.objects.get(action="installation.reset")
    assert (event.actor_type, event.target_id) == ("cli", blocked)
    issue_code()
    initialize_from_cli(Owner("ana@x.org", PASSWORD))


def test_reset_is_undone_if_the_volume_fails(blocked: str) -> None:
    with (
        patch("core.files.replace", side_effect=PermissionError),
        pytest.raises(CommandError, match="No se puede escribir"),
    ):
        recover("reset-installation", "--confirm", blocked)

    assert status() is Status.BLOCKED
    assert not AuditEvent.objects.exists()


def test_no_command_reopens_an_initialized_instance(
    owner: User, client: Client, settings: Settings
) -> None:
    identity = instance.read(settings.KRONIAM)
    assert identity
    with pytest.raises(CommandError, match="no está bloqueada"):
        recover("reset-installation", "--confirm", str(identity.instance_id))
    recover("owner", "--email", "ana@x.org")
    assert client.get("/setup/").status_code == 404

    # Ni cuando el volumen es de otra instancia.
    other = uuid4()
    instance.mark_initialized(settings.KRONIAM, other, timezone.now())
    with pytest.raises(CommandError, match="es de otra instancia"):
        recover("reset-installation", "--confirm", str(other))
    with pytest.raises(CommandError, match="bloqueada"):
        recover("owner", "--email", "ana@x.org")
    assert status() is Status.BLOCKED


@pytest.mark.django_db
@pytest.mark.usefixtures("volume")
def test_recovering_needs_an_initialized_instance() -> None:
    for action in ("owner", "grant-owner"):
        with pytest.raises(CommandError, match="no está inicializada"):
            recover(action, "--email", "ana@x.org")
