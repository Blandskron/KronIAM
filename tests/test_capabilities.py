"""Motor de capacidades (T4-02) y correo SMTP con prueba (T4-03)."""

import json
import re
import socket
import ssl
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings as live
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import Client
from pytest_django import Settings
from smtp_box import Mailbox, certificate, mailbox

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from audit.models import AuditEvent
from audit.services import CLI, Actor
from authorization.models import RoleAssignment
from authorization.services import system_role
from capabilities import email, services
from capabilities.catalog import CATALOG
from capabilities.definitions import Capability, CheckError, Field, Values
from capabilities.email import EMAIL
from capabilities.models import CapabilityRevision, CapabilityState
from capabilities.services import CapabilityError, InvalidValuesError, State
from core.config import ConfigurationError, load
from core.crypto import Key, Keyring

SECRET = "centinela-secreta"
URL = "/console/capabilities/email/"


class Fake:
    """Una capacidad de mentira: su prueba falla si se le dice."""

    failure = ""
    deployed: Values = {}  # noqa: RUF012
    seen: Values = {}  # noqa: RUF012

    def check(self, values: Values, recipient: str) -> None:
        self.seen = values
        if self.failure:
            raise CheckError(self.failure)


@pytest.fixture
def fake() -> Fake:
    return Fake()


@pytest.fixture
def one(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> Capability:
    capability = Capability(
        code="one",
        name="Una",
        summary="",
        fields=(
            Field("host", "Servidor"),
            Field("key", "Clave", required=False, secret=True),
            Field("note", "Nota", required=False, private=True),
        ),
        check=fake.check,
        failures={"broken": "No responde."},
        deployed=lambda: fake.deployed,
        bound=frozenset({"host"}),
    )
    monkeypatch.setitem(CATALOG, "one", capability)
    return capability


@pytest.fixture
def two(one: Capability, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> Capability:
    """Depende de la primera."""
    capability = replace(one, code="two", name="Dos", requires=("one",))
    monkeypatch.setitem(CATALOG, "two", capability)
    return capability


def state(capability: Capability) -> State:
    return services.status(capability).state


def turn_on(capability: Capability, **values: str) -> CapabilityRevision:
    services.add(capability, CLI)
    services.configure(capability, values, CLI)
    assert services.check(capability, CLI, "ana@x.org") == ""
    services.activate(capability, CLI)
    revision = services.latest(capability)[1]
    assert revision
    return revision


# Estados


def test_the_seven_states(owner: User, one: Capability, fake: Fake) -> None:
    assert state(one) is State.AVAILABLE
    services.add(one, CLI)
    assert state(one) is State.UNCONFIGURED
    services.configure(one, {"host": "a"}, CLI)
    assert state(one) is State.INCOMPLETE
    assert services.status(one).reasons == ("Falta probarla.",)
    fake.failure = "broken"
    assert services.check(one, CLI, "") == "No responde."
    assert state(one) is State.INCOMPLETE
    assert services.status(one).reasons == ("La prueba falla: No responde.",)
    fake.failure = ""
    services.check(one, CLI, "")
    assert state(one) is State.READY
    services.activate(one, CLI)
    assert state(one) is State.ACTIVE
    fake.failure = "broken"
    services.check(one, CLI, "")
    since = services.status(one).failing_since
    assert state(one) is State.FAILING
    assert services.status(one).failure == "No responde."
    # Sigue diciendo desde cuándo, no la última vez.
    services.check(one, CLI, "")
    assert services.status(one).failing_since == since
    fake.failure = ""
    services.check(one, CLI, "")
    assert state(one) is State.ACTIVE
    services.deactivate(one, CLI)
    assert state(one) is State.DISABLED
    # Conserva los datos: se puede activar otra vez sin escribir nada.
    services.activate(one, CLI)
    assert state(one) is State.ACTIVE
    assert len(State) == 7


def test_nothing_untested_can_be_activated(owner: User, one: Capability, fake: Fake) -> None:
    with pytest.raises(CapabilityError):
        services.activate(one, CLI)
    services.add(one, CLI)
    with pytest.raises(CapabilityError, match="Falta Servidor"):
        services.check(one, CLI, "")
    services.configure(one, {"host": "a"}, CLI)
    with pytest.raises(CapabilityError, match="Falta probarla"):
        services.activate(one, CLI)
    services.check(one, CLI, "")
    # Lo probado son estos datos, no los siguientes.
    services.configure(one, {"host": "b"}, CLI)
    with pytest.raises(CapabilityError, match="Falta probarla"):
        services.activate(one, CLI)
    # Tampoco si cambia lo que fija el despliegue.
    services.check(one, CLI, "")
    fake.deployed = {"host": "c"}
    assert state(one) is State.INCOMPLETE


def test_a_change_does_not_touch_what_works(owner: User, one: Capability, fake: Fake) -> None:
    turn_on(one, host="a")
    services.configure(one, {"host": "roto"}, CLI)
    fake.failure = "broken"
    services.check(one, CLI, "")

    current = services.status(one)
    assert (current.state, current.pending) == (State.ACTIVE, True)
    active = CapabilityState.objects.get(pk="one").active
    assert services.resolve(one, active).values["host"] == "a"


def test_dependencies(owner: User, one: Capability, two: Capability) -> None:
    services.add(two, CLI)
    services.configure(two, {"host": "x"}, CLI)
    assert "Necesita «Una» activa." in services.status(two).reasons
    turn_on(one, host="a")
    services.check(two, CLI, "")
    services.activate(two, CLI)

    with pytest.raises(CapabilityError, match="La necesita: Dos"):
        services.deactivate(one, CLI)
    services.deactivate(two, CLI)
    services.deactivate(one, CLI)
    assert state(one) is State.DISABLED


# Volver atrás


def test_rollback_goes_to_the_last_that_worked(owner: User, one: Capability, fake: Fake) -> None:
    first = turn_on(one, host="a", key="k1")
    with pytest.raises(CapabilityError, match="No hay una configuración anterior"):
        services.restore(one, CLI)
    services.configure(one, {"host": "nunca-probada", "key": "x"}, CLI)
    second = turn_on(one, host="b", key="k2")
    fake.failure = "broken"
    services.check(one, CLI, "")
    assert state(one) is State.FAILING

    assert services.restore(one, CLI).pk == first.pk

    assert second.pk > first.pk
    resolved, revision = services.latest(one)
    assert revision
    assert revision.pk == first.pk
    assert (resolved.values["host"], resolved.values["key"]) == ("a", "k1")
    assert state(one) is State.ACTIVE


def test_rollback_discards_a_pending_change(owner: User, one: Capability) -> None:
    turn_on(one, host="a")
    good = turn_on(one, host="b")
    services.configure(one, {"host": "c"}, CLI)

    assert services.restore(one, CLI).pk == good.pk
    assert not services.status(one).pending


def test_rollback_from_the_terminal(
    owner: User, one: Capability, capsys: pytest.CaptureFixture[str]
) -> None:
    turn_on(one, host="a")
    turn_on(one, host="b")

    call_command("config", "rollback", "one")
    call_command("config", "list")

    output = capsys.readouterr().out
    assert "Recuperada la configuración" in output
    assert "one: Activa" in output
    assert services.latest(one)[0].values["host"] == "a"
    with pytest.raises(CommandError, match="No hay una configuración anterior"):
        call_command("config", "rollback", "one")


def test_old_revisions_are_forgotten_but_not_the_used_one(owner: User, one: Capability) -> None:
    used = turn_on(one, host="a", key="k")
    for number in range(services.HISTORY + 5):
        services.configure(one, {"host": f"h{number}"}, CLI)

    kept = CapabilityRevision.objects.filter(code="one")
    assert kept.count() == services.HISTORY + 1
    assert kept.filter(pk=used.pk).exists()


# Secretos y precedencia


def test_a_secret_never_travels_to_another_server(owner: User, one: Capability) -> None:
    turn_on(one, host="a", key=SECRET, note="n")
    # Vacío la conserva; un cambio de servidor, no.
    services.configure(one, {"host": "a", "note": "otra"}, CLI)
    assert services.latest(one)[0].values["key"] == SECRET
    services.configure(one, {"host": "ladron", "note": "otra"}, CLI)
    assert services.latest(one)[0].values["key"] == ""


def test_secrets_are_encrypted_and_not_audited(owner: User, one: Capability) -> None:
    turn_on(one, host="a", key=SECRET, note="alguien@x.org")
    turn_on(one, host="b", key=SECRET + "2", note="alguien@x.org")

    rows = json.dumps(list(CapabilityRevision.objects.values("values", "secrets")))
    assert SECRET not in rows
    assert '"key": "v1.' in rows
    events = AuditEvent.objects.filter(target_type="capability", target_id="one")
    logged = json.dumps(list(events.values_list("metadata", flat=True)))
    assert SECRET not in logged
    assert "alguien@x.org" not in logged
    changed = events.filter(action="capability.changed").latest("id").metadata
    assert changed == {"fields": ["host", "key"], "changes": {"host": {"from": "a", "to": "b"}}}


def test_a_secret_of_another_field_or_a_lost_key_is_not_used(
    owner: User, one: Capability, settings: Settings
) -> None:
    turn_on(one, host="a", key=SECRET)
    assert settings.KRONIAM_KEYS
    settings.KRONIAM_KEYS = replace(settings.KRONIAM_KEYS, master=Keyring((Key.generate(),)))

    current = services.status(one)

    assert current.state is State.INCOMPLETE
    assert "No se puede leer lo guardado en Clave" in current.reasons[0]
    # Se arregla escribiéndola otra vez.
    services.configure(one, {"host": "a", "key": "nueva"}, CLI)
    assert services.latest(one)[0].values["key"] == "nueva"


def test_the_deployment_wins(owner: User, one: Capability, fake: Fake) -> None:
    turn_on(one, host="consola", key="k")
    fake.deployed = {"host": "despliegue"}

    services.configure(one, {"host": "ignorado", "note": "n"}, CLI)
    services.check(one, CLI, "")

    assert fake.seen["host"] == "despliegue"
    assert services.latest(one)[0].managed == {"host"}
    # Al retirarlo vuelve lo que había.
    fake.deployed = {}
    assert services.latest(one)[0].values["host"] == "consola"


def test_state_and_active_revision_agree(owner: User, one: Capability) -> None:
    turn_on(one, host="a")
    with pytest.raises(IntegrityError), transaction.atomic():
        CapabilityState.objects.filter(pk="one").update(active=None)


# Variables del despliegue


def test_smtp_from_the_environment(tmp_path: Path) -> None:
    file = tmp_path / "p"
    file.write_text(f"{SECRET}\n", encoding="utf-8")
    env = {
        "KRONIAM_SMTP_HOST": "SMTP.example.org",
        "KRONIAM_SMTP_SECURITY": "tls",
        "KRONIAM_SMTP_USERNAME": "u",
        "KRONIAM_SMTP_PASSWORD_FILE": str(file),
    }
    config = load(env)

    assert config.smtp == {
        **{"host": "smtp.example.org", "port": "465", "security": "tls"},
        **{"username": "u", "password": SECRET},
    }
    assert SECRET not in repr(config)
    assert load({}).smtp == {}
    assert load({"KRONIAM_SMTP_SENDER": "a@x.org"}).smtp == {"sender": "a@x.org"}
    named = load({"KRONIAM_SMTP_SENDER": "KronFlow <a@x.org>"}).smtp
    assert named == {"sender": "KronFlow <a@x.org>"}


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"PORT": "25"}, "exigen KRONIAM_SMTP_HOST"),
        ({"PASSWORD": SECRET}, "exigen KRONIAM_SMTP_HOST"),
        ({"HOST": "a b"}, "KRONIAM_SMTP_HOST debe ser"),
        ({"HOST": "a:25"}, "KRONIAM_SMTP_HOST debe ser"),
        ({"HOST": "a", "PORT": "0"}, "KRONIAM_SMTP_PORT debe ser"),
        ({"HOST": "a", "SECURITY": "ssl"}, "KRONIAM_SMTP_SECURITY debe ser"),
        ({"HOST": "a", "SENDER": "x"}, "KRONIAM_SMTP_SENDER debe ser"),
        ({"HOST": "a", "USERNAME": "u"}, "KRONIAM_SMTP_PASSWORD: hace falta"),
        ({"HOST": "a", "PASSWORD": SECRET, "PASSWORD_FILE": "x"}, "a la vez"),
        (
            {"HOST": "a", "USERNAME": "u", "PASSWORD": SECRET, "SECURITY": "none"},
            "KRONIAM_SMTP_SECURITY: tiene que haberlo",
        ),
    ],
)
def test_wrong_smtp_stops_the_start(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigurationError, match=message) as caught:
        load({f"KRONIAM_SMTP_{name}": value for name, value in env.items()})
    assert SECRET not in str(caught.value)


# Correo


@pytest.fixture
def box() -> Iterator[Mailbox]:
    with mailbox() as found:
        yield found


def plain(box: Mailbox, **extra: str) -> dict[str, str]:
    base = {"host": "127.0.0.1", "port": str(box.port), "security": "none", "username": ""}
    return base | {"password": "", "sender": "iam@example.org"} | extra


def reason(values: dict[str, str]) -> str:
    with pytest.raises(CheckError) as caught:
        email.deliver(values, "ana@x.org", "x", "y")
    assert "centinela" not in str(caught.value)
    assert caught.value.__cause__ is None
    return caught.value.reason


def test_failures_are_told_apart(box: Mailbox, monkeypatch: pytest.MonkeyPatch) -> None:
    assert reason(plain(box, security="starttls")) == "unsupported"
    box.refuse = "RCPT"
    assert reason(plain(box)) == "recipient"
    box.refuse = "MAIL"
    assert reason(plain(box)) == "sender"
    box.refuse = "DATA"
    assert reason(plain(box)) == "rejected"
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setattr(email, "TIMEOUT", 0.3)
        port = str(silent.getsockname()[1])
        assert reason(plain(box, port=port)) == "timeout"
    monkeypatch.setattr(email, "TIMEOUT", 5)
    assert reason(plain(box, port=port)) in {"connection", "timeout"}
    assert reason(plain(box, host="no-existe.invalid")) == "name"
    assert box.messages == []


def test_encrypted_with_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    context, trusted = certificate(tmp_path)
    with mailbox(context) as box:
        box.password = SECRET
        values = plain(box, security="starttls", username="u", password=SECRET)
        # Nadie avala ese certificado: no se envía la contraseña.
        assert reason(values) == "certificate"
        original = ssl.create_default_context
        monkeypatch.setattr(
            ssl, "create_default_context", lambda *a, **k: original(cafile=str(trusted))
        )
        email.deliver(values, "ana@x.org", "Hola", "texto")
        assert reason(values | {"password": "otra"}) == "authentication"
    ((recipient, message),) = box.messages
    assert recipient == "ana@x.org"
    assert "From: KronIAM <iam@example.org>" in message


def test_every_failure_has_a_text() -> None:
    code = Path(email.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r', "([a-z]+)"\),\n', code)) | {"connection"}
    assert used == set(EMAIL.failures)


# Consola


def test_from_the_console(owner_client: Client, box: Mailbox) -> None:
    assert "Añadir capacidad" in owner_client.get("/console/capabilities/").content.decode()
    assert owner_client.post(f"{URL}add/")["Location"] == f"{URL}configure/"
    form = plain(box)
    page = owner_client.post(f"{URL}configure/", form | {"port": "x"}).content.decode()
    assert "Puerto: debe ser un número" in page
    assert owner_client.post(f"{URL}configure/", form)["Location"] == URL
    assert "Falta probarla" in owner_client.get(URL).content.decode()

    # El destinatario no se elige.
    page = owner_client.post(
        f"{URL}check/", {"to": "victima@x.org", "recipient": "victima@x.org"}, follow=True
    ).content.decode()
    assert "Mira el mensaje en ana@x.org" in page
    assert [to for to, _ in box.messages] == ["ana@x.org"]
    owner_client.post(f"{URL}activate/")
    assert state(EMAIL) is State.ACTIVE
    assert "<td>Activa</td>" in owner_client.get("/console/system/").content.decode()

    box.refuse = "MAIL"
    page = owner_client.post(f"{URL}check/", follow=True).content.decode()
    assert "El servidor no acepta ese remitente" in page
    assert "centinela" not in page
    assert "Error de conexión" in page

    # Desactivar se confirma.
    assert "Dejará de usarse" in owner_client.post(f"{URL}deactivate/").content.decode()
    assert state(EMAIL) is State.FAILING
    owner_client.post(f"{URL}deactivate/", {"confirmed": "1"})
    assert state(EMAIL) is State.DISABLED


def test_no_page_shows_the_password(owner_client: Client, person: User, box: Mailbox) -> None:
    owner_client.post(f"{URL}add/")
    form = plain(box, security="starttls", username="u", password=SECRET)
    responses = [owner_client.post(f"{URL}configure/", form | {"port": "0"})]
    responses.append(owner_client.post(f"{URL}configure/", form, follow=True))
    responses.append(owner_client.post(f"{URL}check/", follow=True))
    # Cambiar de servidor obliga a escribirla otra vez.
    moved = owner_client.post(f"{URL}configure/", form | {"host": "otro.org", "password": ""})
    assert "la guardada era para la conexión anterior" in moved.content.decode()
    responses.append(moved)
    responses += [owner_client.get(path) for path in (URL, f"{URL}configure/", "/console/audit/")]
    revision = services.latest(EMAIL)[1]
    assert revision
    assert services.latest(EMAIL)[0].values["password"] == SECRET
    admin = f"/django-admin/capabilities/capabilityrevision/{revision.pk}/change/"
    responses.append(owner_client.get(admin))
    for response in responses:
        assert response.status_code == 200
        assert SECRET not in response.content.decode()
        assert revision.secrets["password"] not in response.content.decode()
    assert "Configurada el" in owner_client.get(URL).content.decode()


@pytest.mark.parametrize("idle", [15 * 60, 60 * 60])
def test_a_late_submission_does_not_return_the_password(
    owner_client: Client, box: Mailbox, idle: int
) -> None:
    owner_client.post(f"{URL}add/")
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time()) - idle
    session.pop("console_seen_at", None)
    session.save()

    opened = owner_client.get(f"{URL}configure/").content.decode()
    late = owner_client.post(f"{URL}configure/", {"password": SECRET, "host": "a"})

    for html in (opened, late.content.decode()):
        assert "Confirma que eres tú" in html
        assert SECRET not in html
        assert 'name="confirm_method" value="GET"' in html
    answer = {"confirm_method": "GET", "confirm_password": "caballo grapa correcto bateria"}
    again = owner_client.post(f"{URL}configure/", answer, follow=True)
    assert "Configurar Correo SMTP" in again.content.decode()


def test_an_auditor_only_looks(client: Client, person: User) -> None:
    services.add(EMAIL, CLI)
    RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    client.force_login(person)

    page = client.get(URL).content.decode()

    assert "Sin configurar" in page
    assert "Acciones" not in page
    for action in ("add", "configure", "check", "activate", "deactivate", "restore"):
        assert client.post(f"{URL}{action}/").status_code == 404
    assert client.get("/console/capabilities/otra/").status_code == 404


def test_what_the_deployment_sets_is_read_only(owner_client: Client, settings: Settings) -> None:
    fixed = {"host": "smtp.x.org", "port": "587", "security": "starttls", "username": "u"}
    settings.KRONIAM = replace(settings.KRONIAM, smtp=fixed | {"password": SECRET})
    owner_client.post(f"{URL}add/")

    page = owner_client.get(f"{URL}configure/").content.decode()
    assert re.findall(r'<input type="(?:text|password)" name="(\w+)"', page) == ["sender"]
    given = {"sender": "iam@x.org", "host": "ladron.org"}
    page = owner_client.post(f"{URL}configure/", given, follow=True).content.decode()

    assert page.count("(lo fija el despliegue)") == 5
    assert SECRET not in page
    assert services.latest(EMAIL)[0].values["host"] == "smtp.x.org"
    settings.KRONIAM = replace(settings.KRONIAM, smtp=settings.KRONIAM.smtp | {"sender": "a@x.org"})
    assert owner_client.get(f"{URL}configure/")["Location"] == URL


def test_checks_are_limited(owner: User, one: Capability) -> None:
    services.add(one, CLI)
    services.configure(one, {"host": "a"}, CLI)
    actor = Actor.user(owner.pk)
    for _ in range(services.CHECK_LIMIT.attempts):
        services.check(one, actor, "")
    with pytest.raises(services.TooManyChecksError):
        services.check(one, actor, "")


@pytest.mark.parametrize(
    "values",
    [
        {"host": "a\r\nRCPT TO:<x@x.org>"},
        {"sender": "a@x.org\nBcc: b@x.org"},
        {"username": "ñ", "password": "x"},
        {"username": "u"},
        {"username": "u", "password": SECRET, "security": "none"},
        {"host": ""},
        {"security": "otra"},
    ],
)
def test_wrong_values_are_not_saved(owner: User, box: Mailbox, values: dict[str, Any]) -> None:
    services.add(EMAIL, CLI)
    with pytest.raises(InvalidValuesError) as caught:
        services.configure(EMAIL, plain(box, security="starttls") | values, CLI)
    assert SECRET not in str(caught.value.errors)
    revision = services.latest(EMAIL)[1]
    assert revision
    assert revision.values == {}
    assert live.KRONIAM.smtp == {}
