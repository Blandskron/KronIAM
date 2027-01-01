import json
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from processes import run_together
from pytest_django import Settings

from accounts.models import User
from audit.models import AuditEvent
from authorization.models import Role, RoleAssignment
from core import instance
from core.config import ConfigurationError
from core.logs import JsonFormatter
from installation import services
from installation.models import InstallationState
from installation.services import (
    AlreadyInitializedError,
    BlockedError,
    InvalidCodeError,
    Owner,
    Status,
    TooManyAttemptsError,
    initialize_from_cli,
    initialize_with_code,
    issue_code,
    prepare,
    status,
)
from organizations.models import Membership, Organization

PASSPHRASE = "caballo grapa correcto bateria"
ANA = Owner("Ana@X.org", PASSPHRASE, "Ana")
MOUNTED = "codigo-montado-por-el-operador"


@pytest.fixture(autouse=True)
def volume(tmp_path: Path, settings: Settings) -> Path:
    settings.KRONIAM = replace(settings.KRONIAM, data_dir=tmp_path)
    instance.create(settings.KRONIAM)
    return tmp_path


def marked(volume: Path) -> bool:
    return "initialized_at" in json.loads((volume / "instance.json").read_text(encoding="ascii"))


def assert_nothing_created() -> None:
    for model in (User, Organization, Membership, Role, RoleAssignment):
        assert not model._base_manager.exists(), model
    assert not AuditEvent.objects.filter(outcome="success", action__endswith="ized").exists()
    assert status() is Status.UNINITIALIZED


# Inicialización


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["code", "cli"])
def test_initialization_creates_the_owner(volume: Path, settings: Settings, path: str) -> None:
    assert status() is Status.UNINITIALIZED

    user = (
        initialize_with_code(issue_code()[0], ANA) if path == "code" else initialize_from_cli(ANA)
    )

    assert status() is Status.INITIALIZED
    assert marked(volume)
    assert authenticate(username="ana@x.org", password=PASSPHRASE) == user
    organization = Organization.objects.get()
    assert organization.is_default
    assert Membership.objects.in_organization(organization).get(user=user).status == "active"
    assignment = RoleAssignment.objects.across_organizations().get(user=user)
    assert (assignment.role.code, assignment.scope) == ("platform.owner", "platform")
    event = AuditEvent.objects.get(action="installation.initialized")
    assert (event.outcome, event.subject_id) == ("success", user.pk)
    assert event.actor_type == ("anonymous" if path == "code" else "cli")
    row = InstallationState.objects.get()
    assert row.code_hash == ""
    identity = instance.read(settings.KRONIAM)
    assert identity
    assert row.instance_id == identity.instance_id


@pytest.mark.django_db(transaction=True)
def test_twenty_simultaneous_attempts_create_one_owner() -> None:
    code, _ = issue_code()
    imports = """
from concurrent.futures import ThreadPoolExecutor
from installation.services import Owner, initialize_with_code
"""
    body = f"""
def run(n):
    try:
        initialize_with_code({code!r}, Owner(f"u{{os.getpid()}}-{{n}}@x.org", {PASSPHRASE!r}))
        return "creado"
    except Exception as error:
        return type(error).__name__
    finally:
        connection.close()
with ThreadPoolExecutor(5) as pool:
    print(*pool.map(run, range(5)))
"""
    # La última línea: en Windows, escribir el marcador mientras otro lo lee falla y se anota.
    results = " ".join(out.splitlines()[-1] for out in run_together(imports, body, 4)).split()

    assert len(results) == 20
    assert results.count("creado") == 1
    assert set(results) <= {"creado", "InvalidCodeError", "TooManyAttemptsError"}
    assert User.objects.count() == Organization.objects.count() == 1
    assert RoleAssignment.objects.across_organizations().count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "step",
    [
        "installation.services.User.objects.create_user",
        "installation.services.Organization.objects.create",
        "installation.services.Membership.objects.create",
        "authorization.services.Role.objects.get_or_create",
        "installation.services.grant_platform_owner",
        "installation.services.limits.reset",
        "installation.services.record",
    ],
)
def test_failure_at_any_step_leaves_nothing(volume: Path, step: str) -> None:
    code, _ = issue_code()

    with patch(step, side_effect=ZeroDivisionError), pytest.raises(ZeroDivisionError):
        initialize_with_code(code, ANA)

    assert_nothing_created()
    assert not marked(volume)
    # El código no se perdió: la siguiente vez funciona.
    initialize_with_code(code, ANA)
    assert status() is Status.INITIALIZED


@pytest.mark.django_db
def test_second_initialization_changes_nothing() -> None:
    initialize_from_cli(ANA)

    with pytest.raises(AlreadyInitializedError):
        initialize_from_cli(Owner("eva@x.org", PASSPHRASE))
    with pytest.raises(AlreadyInitializedError):
        issue_code()

    assert User.objects.count() == 1


# Código


def wrong() -> str:
    issue_code()
    return "0000-" * 6 + "0000"


def replaced() -> str:
    code, _ = issue_code()
    issue_code()
    return code


def expired() -> str:
    code, expires_at = issue_code()
    InstallationState.objects.update(code_expires_at=expires_at - timedelta(minutes=30, seconds=1))
    return code


def used() -> str:
    code, _ = issue_code()
    initialize_with_code(code, Owner("eva@x.org", PASSPHRASE))
    return code


def empty() -> str:
    return ""


@pytest.mark.django_db
@pytest.mark.parametrize("prepare_code", [wrong, replaced, expired, used, empty])
def test_unusable_codes_give_the_same_answer(prepare_code: Callable[[], str]) -> None:
    code = prepare_code()
    users = User.objects.count()

    with pytest.raises(InvalidCodeError) as caught:
        initialize_with_code(code, ANA)

    assert str(caught.value) == "El código no es válido o ha caducado."
    assert User.objects.count() == users
    failure = AuditEvent.objects.get(outcome="failure")
    assert (failure.action, failure.actor_type) == ("installation.initialized", "anonymous")


@pytest.mark.django_db
def test_code_has_enough_entropy_and_tolerates_typing() -> None:
    code, expires_at = issue_code()

    assert len(code.replace("-", "")) == 28
    assert set(code) <= set(services.CODE_ALPHABET + "-")
    assert timedelta(minutes=29) < expires_at - timezone.now() <= timedelta(minutes=30)
    typed = code.lower().replace("-", " ").replace("0", "o").replace("1", "l")
    initialize_with_code(f" {typed} ", ANA)


@pytest.mark.django_db(transaction=True)
def test_failed_attempts_count_and_a_new_code_resets_them() -> None:
    code, _ = issue_code()
    for _ in range(10):
        with pytest.raises(InvalidCodeError):
            initialize_with_code("incorrecto", ANA)

    with pytest.raises(TooManyAttemptsError) as caught:
        initialize_with_code(code, ANA)
    assert 0 < caught.value.retry_after <= 900
    assert_nothing_created()

    initialize_with_code(issue_code()[0], ANA)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "owner", [Owner("ana@x.org", "corta"), Owner("no es un correo", PASSPHRASE)]
)
def test_invalid_owner_does_not_spend_the_code(owner: Owner) -> None:
    code, _ = issue_code()
    for _ in range(12):
        with pytest.raises(ValidationError):
            initialize_with_code(code, owner)

    initialize_with_code(code, ANA)


# Volumen


@pytest.mark.django_db
def test_empty_database_with_a_marked_volume_is_blocked(settings: Settings) -> None:
    code, _ = issue_code()
    instance.mark_initialized(settings.KRONIAM, uuid4(), timezone.now())

    assert status() is prepare() is Status.BLOCKED
    with pytest.raises(BlockedError):
        issue_code()
    with pytest.raises(BlockedError):
        initialize_from_cli(ANA)
    with pytest.raises(BlockedError):
        initialize_with_code(code, ANA)
    assert not User.objects.exists()


@pytest.mark.django_db
def test_database_of_another_instance_is_blocked(settings: Settings) -> None:
    initialize_from_cli(ANA)
    instance.mark_initialized(settings.KRONIAM, uuid4(), timezone.now())

    assert status() is prepare() is Status.BLOCKED


@pytest.mark.django_db
def test_marker_is_rebuilt_on_the_next_start(volume: Path) -> None:
    with patch("core.files.replace", side_effect=PermissionError):
        initialize_from_cli(ANA)
    assert not marked(volume)
    assert status() is Status.INITIALIZED

    prepare()

    assert marked(volume)


@pytest.mark.django_db
def test_new_volume_adopts_the_identity_of_the_database(volume: Path, settings: Settings) -> None:
    initialize_from_cli(ANA)
    (volume / "instance.json").unlink()
    instance.create(settings.KRONIAM)

    assert prepare() is Status.INITIALIZED

    identity = instance.read(settings.KRONIAM)
    assert identity
    assert identity.instance_id == InstallationState.objects.get().instance_id


def test_corrupt_identity_is_not_ignored(volume: Path, settings: Settings) -> None:
    for content in ("", "[]", '{"version": 2}', '{"version": 1, "instance_id": "x"}'):
        (volume / "instance.json").write_text(content, encoding="ascii")
        with pytest.raises(ConfigurationError, match=r"instance\.json"):
            instance.read(settings.KRONIAM)


# Otros caminos y límites de la base


@pytest.mark.django_db
def test_creating_users_never_initializes_nor_grants_roles() -> None:
    User.objects.create_user("ana@x.org", PASSPHRASE, status=User.Status.ACTIVE)
    User.objects.create(email="eva@x.org")

    assert not RoleAssignment.objects.across_organizations().exists()
    assert status() is Status.UNINITIALIZED


@pytest.mark.django_db
def test_database_allows_one_consistent_row() -> None:
    issue_code()

    with pytest.raises(IntegrityError), transaction.atomic():
        InstallationState.objects.create(id=2)
    with pytest.raises(IntegrityError), transaction.atomic():
        InstallationState.objects.update(state="initialized")


# Código montado


@pytest.fixture
def mounted(settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, setup_code=MOUNTED)


@pytest.mark.django_db
@pytest.mark.usefixtures("mounted")
def test_mounted_code_works_and_is_then_ignored(caplog: pytest.LogCaptureFixture) -> None:
    prepare()
    initialize_with_code(MOUNTED, ANA)

    prepare()

    assert "ya no se usa" in caplog.text
    assert MOUNTED not in caplog.text
    assert InstallationState.objects.get().code_hash == ""


@pytest.mark.django_db
@pytest.mark.usefixtures("mounted")
def test_restarting_does_not_renew_a_mounted_code(settings: Settings) -> None:
    prepare()
    expires_at = InstallationState.objects.get().code_expires_at
    prepare()
    assert InstallationState.objects.get().code_expires_at == expires_at

    # Tampoco recupera su sitio tras emitir otro por la terminal.
    code, _ = issue_code()
    prepare()
    with pytest.raises(InvalidCodeError):
        initialize_with_code(MOUNTED, ANA)

    # Uno distinto sí se carga.
    settings.KRONIAM = replace(settings.KRONIAM, setup_code=MOUNTED + "-nuevo")
    prepare()
    with pytest.raises(InvalidCodeError):
        initialize_with_code(code, ANA)
    initialize_with_code(MOUNTED + "-nuevo", ANA)


@pytest.mark.django_db
def test_short_mounted_code_is_rejected(settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, setup_code="centinela")

    with pytest.raises(ConfigurationError, match="KRONIAM_SETUP_CODE") as caught:
        prepare()

    assert "centinela" not in str(caught.value)


# Órdenes


def command(name: str, *arguments: str) -> tuple[str, str]:
    out, err = StringIO(), StringIO()
    call_command(name, *arguments, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


@pytest.fixture
def password_file(tmp_path: Path) -> str:
    file = tmp_path / "password"
    file.write_text(PASSPHRASE + "\n", encoding="utf-8")
    return str(file)


@pytest.mark.django_db
def test_setup_code_shows_the_code_only_in_the_terminal(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    out, err = command("setup_code")

    code = out.strip()
    assert code not in err
    logs = "".join(JsonFormatter().format(r) for r in caplog.records)
    with connection.cursor() as cursor:
        dump = ""
        for table in connection.introspection.table_names(cursor):
            cursor.execute("SELECT * FROM " + connection.ops.quote_name(table))  # noqa: S608
            dump += repr(cursor.fetchall())
    for secret in (code, code.replace("-", "")):
        assert secret not in logs
        assert secret not in dump
    initialize_with_code(code, ANA)


@pytest.mark.django_db
def test_create_owner_from_a_file(password_file: str) -> None:
    command("create_owner", "--email", "Ana@X.org", "--password-file", password_file)

    assert authenticate(username="ana@x.org", password=PASSPHRASE)


@pytest.mark.django_db
def test_create_owner_tells_already_initialized_apart(password_file: str) -> None:
    command("create_owner", "--email", "ana@x.org", "--password-file", password_file)
    with pytest.raises(CommandError) as caught:
        command("create_owner", "--email", "eva@x.org", "--password-file", password_file)
    assert caught.value.returncode == 3
    out, _ = command("create_owner", "--email", "eva@x.org", "--exists-ok")
    assert "ya está inicializada" in out
    assert not User.objects.filter(email="eva@x.org").exists()


@pytest.mark.django_db
def test_create_owner_asks_for_the_password() -> None:
    with (
        patch("sys.stdin.isatty", return_value=True),
        patch("getpass.getpass", side_effect=[PASSPHRASE, "otra", PASSPHRASE, PASSPHRASE]),
    ):
        with pytest.raises(CommandError, match="no coinciden"):
            command("create_owner", "--email", "ana@x.org")
        assert_nothing_created()
        out, _ = command("create_owner", "--email", "ana@x.org")

    assert PASSPHRASE not in out
    assert status() is Status.INITIALIZED


@pytest.mark.django_db
def test_create_owner_without_a_terminal_needs_a_file() -> None:
    with (
        patch("sys.stdin.isatty", return_value=False),
        pytest.raises(CommandError, match="--password-file"),
    ):
        command("create_owner", "--email", "ana@x.org")


@pytest.mark.django_db
@pytest.mark.parametrize("option", ["--password", "--pass", "--password="])
def test_password_is_not_accepted_as_an_argument(option: str, password_file: str) -> None:
    with pytest.raises(CommandError, match="unrecognized arguments"):
        command("create_owner", "--email", "ana@x.org", option + password_file)
    with pytest.raises(CommandError, match="unrecognized arguments"):
        command("create_owner", "--email", "ana@x.org", option, password_file)

    assert_nothing_created()


@pytest.mark.django_db
def test_create_owner_explains_a_weak_password(tmp_path: Path) -> None:
    file = tmp_path / "password"
    file.write_text("corta", encoding="utf-8")

    with pytest.raises(CommandError, match="15"):
        command("create_owner", "--email", "ana@x.org", "--password-file", str(file))

    assert_nothing_created()


@pytest.mark.django_db
def test_commands_fail_when_already_initialized(password_file: str) -> None:
    initialize_from_cli(ANA)

    def snapshot() -> list[Any]:
        models = (User, RoleAssignment, AuditEvent, InstallationState)
        return [list(m._base_manager.values()) for m in models]

    before = snapshot()
    with pytest.raises(CommandError, match="ya está inicializada"):
        command("setup_code")
    with pytest.raises(CommandError, match="ya está inicializada"):
        command("create_owner", "--email", "eva@x.org", "--password-file", password_file)

    assert snapshot() == before
