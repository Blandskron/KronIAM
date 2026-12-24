"""``kroniam config apply``: las capacidades desde un archivo, sin la consola (ADR-29)."""

import logging
import ssl
from collections.abc import Iterator
from dataclasses import replace
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from pytest_django import Settings
from smtp_box import Mailbox, certificate, mailbox
from test_email_access import ORIGIN

from accounts.models import User
from audit.models import AuditEvent
from audit.services import CLI
from capabilities import manifest, services
from capabilities.catalog import CATALOG, GOOGLE, RECOVERY, SIGNUP
from capabilities.email import EMAIL
from capabilities.models import CapabilityRevision, CapabilityState
from capabilities.services import CapabilityError, State

SECRET = "centinela-secreta"
GOOGLE_ID = "123.apps.googleusercontent.com"


@pytest.fixture(autouse=True)
def installed(owner: User, settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ORIGIN)


@pytest.fixture
def box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Mailbox]:
    """Un servidor con cifrado y contraseña, como el de verdad."""
    context, trusted = certificate(tmp_path)
    original = ssl.create_default_context
    monkeypatch.setattr(
        ssl, "create_default_context", lambda *a, **k: original(cafile=str(trusted))
    )
    (tmp_path / "smtp-password").write_text(SECRET + "\n", encoding="utf-8")
    with mailbox(context) as found:
        found.password = SECRET
        yield found


def mail(box: Mailbox, **changes: str) -> str:
    values = {
        "host": '"127.0.0.1"',
        "port": str(box.port),
        "security": '"starttls"',
        "username": '"kroniam"',
        "password_file": '"smtp-password"',
        "sender": '"Notas <hola@example.org>"',
    } | changes
    lines = [f"{name} = {value}" for name, value in values.items() if value]
    return "\n".join(["[email]", *lines, ""])


def run(folder: Path, text: str) -> list[str]:
    path, out = folder / "config.toml", StringIO()
    path.write_text(text, encoding="utf-8")
    call_command("config", "apply", str(path), stdout=out)
    return out.getvalue().splitlines()


def fails(folder: Path, text: str) -> str:
    with pytest.raises(CommandError) as error:
        run(folder, text)
    return str(error.value)


def snapshot() -> tuple[object, ...]:
    return (
        list(CapabilityState.objects.order_by("code").values()),
        list(CapabilityRevision.objects.order_by("pk").values()),
    )


TO = 'test_recipient = "ops@example.org"\n'


@pytest.mark.django_db
def test_one_order_and_repeating_it(tmp_path: Path, box: Mailbox) -> None:
    # El orden del archivo no importa: el correo va antes.
    text = TO + "[signup]\n[recovery]\n" + mail(box)
    assert run(tmp_path, text) == [
        "Correo SMTP: añadida.",
        "Correo SMTP: datos guardados.",
        "Correo SMTP: probada.",
        "Recuperación por correo: añadida.",
        "Registro abierto: añadida.",
        "Correo SMTP: activada.",
        "Recuperación por correo: activada.",
        "Registro abierto: activada.",
    ]
    assert all(services.in_use(code) for code in ("email", SIGNUP, RECOVERY))
    assert [to for to, _ in box.messages] == ["ops@example.org"]
    events = AuditEvent.objects.filter(action__startswith="capability.")
    assert set(events.values_list("actor_type", flat=True)) == {"cli"}
    assert events.filter(action="capability.checked", outcome="success").count() == 1

    before, count = snapshot(), events.count()
    assert run(tmp_path, text) == ["Sin cambios."]
    assert (snapshot(), events.count(), len(box.messages)) == (before, count, 1)


@pytest.mark.django_db
def test_a_failed_test_changes_nothing(tmp_path: Path, box: Mailbox) -> None:
    good = TO + mail(box)
    run(tmp_path, good)
    before = snapshot()
    (tmp_path / "otra").write_text("no-es-esa", encoding="utf-8")
    bad = TO + mail(box, **{"password_file": '"otra"'}) + "[signup]\n"
    assert "no acepta el usuario o la contraseña" in fails(tmp_path, bad)
    # Tampoco se añadió el registro, y el correo sigue enviando con lo de antes.
    assert snapshot() == before
    assert services.status(EMAIL).state is State.ACTIVE
    failed = AuditEvent.objects.get(action="capability.checked", outcome="failure")
    assert (failed.actor_type, failed.metadata) == ("cli", {"reason": "authentication"})
    # Repetirla vuelve a probar: un fallo no se salta insistiendo.
    assert "La prueba falla" in fails(tmp_path, bad)


@pytest.mark.django_db
def test_an_error_midway_leaves_nothing(
    tmp_path: Path, box: Mailbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Falla lo último, cuando lo demás ya estaba escrito."""
    real = services.activate

    def broken(capability: object, actor: object) -> None:
        if capability is CATALOG[SIGNUP]:
            raise CapabilityError("Se rompió.")
        real(capability, actor)  # type: ignore[arg-type]

    monkeypatch.setattr(services, "activate", broken)
    message = fails(tmp_path, TO + mail(box) + "[signup]\n")
    assert message == "Registro abierto: Se rompió."
    assert snapshot() == ([], [])
    assert not AuditEvent.objects.filter(action__startswith="capability.").exists()


@pytest.mark.django_db
def test_someone_changes_it_meanwhile(
    tmp_path: Path, box: Mailbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Solo se activa lo que se probó."""
    run(tmp_path, TO + mail(box))
    real = services.rehearse

    def slow(*args: object) -> str:
        proof = real(*args)  # type: ignore[arg-type]
        values = dict(services.latest(EMAIL)[0].values) | {"sender": "otro@example.org"}
        services.configure(EMAIL, values, CLI)
        return proof

    monkeypatch.setattr(services, "rehearse", slow)
    text = TO + mail(box, sender="", username='"nuevo"')
    assert "ha cambiado mientras tanto" in fails(tmp_path, text)
    used = services.current("email")
    assert used is not None
    assert used[1]["username"] == "kroniam"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"password_file": '"no-existe"'}, "no se puede leer el archivo de 'password_file'"),
        ({"password_file": '"vacio"'}, "está vacío"),
        ({"password_file": '""'}, "la ruta de un archivo"),
        ({"password_file": "", "password": f'"{SECRET}"'}, "no va en este archivo"),
        ({"password_file": ""}, "Contraseña: hace falta"),
        ({"port": "99999"}, "Puerto: debe ser"),
        ({"port": "true"}, "'port' debe ser un texto"),
        ({"servidor": '"x"'}, "no tiene el dato 'servidor'"),
        ({"enabled": '"si"'}, "'enabled' debe ser true o false"),
    ],
)
def test_what_is_wrong_is_said_before_touching_anything(
    tmp_path: Path, box: Mailbox, changes: dict[str, str], message: str
) -> None:
    (tmp_path / "vacio").write_text("\n", encoding="utf-8")
    error = fails(tmp_path, TO + mail(box, **changes))
    assert message in error
    assert SECRET not in error
    assert snapshot() == ([], [])
    assert not box.connections


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[planes]\n", "No hay ninguna capacidad 'planes'"),
        ("signup = true\n", "[signup]"),
        ("[signup\n", "TOML"),
        ('test_recipient = "nadie"\n', "test_recipient"),
        ("[signup]\n", "necesita «Correo SMTP» activa"),
    ],
)
def test_wrong_files(tmp_path: Path, text: str, message: str) -> None:
    assert message in fails(tmp_path, text)
    assert snapshot() == ([], [])


@pytest.mark.django_db
def test_a_dependency_is_not_turned_on_by_itself(tmp_path: Path, box: Mailbox) -> None:
    text = TO + mail(box, enabled="false") + "[signup]\n"
    assert "necesita «Correo SMTP» activa" in fails(tmp_path, text)
    # Apagar lo que otra usa, tampoco; las dos a la vez, sí.
    run(tmp_path, TO + mail(box) + "[signup]\n")
    assert "La necesita: Registro abierto" in fails(tmp_path, mail(box, enabled="false"))
    assert services.in_use(SIGNUP)
    assert run(tmp_path, mail(box, enabled="false") + "[signup]\nenabled = false\n") == [
        "Registro abierto: desactivada.",
        "Correo SMTP: desactivada.",
    ]
    assert run(tmp_path, mail(box, enabled="false")) == [
        "Sin cambios.",
        "Aviso: Registro abierto: no está en el archivo; se conserva.",
    ]


@pytest.mark.django_db
def test_a_test_needs_someone_to_receive_it(tmp_path: Path, box: Mailbox) -> None:
    assert "test_recipient" in fails(tmp_path, mail(box))
    assert not box.connections


@pytest.mark.django_db
def test_what_the_file_does_not_say_is_kept(tmp_path: Path, box: Mailbox) -> None:
    run(tmp_path, TO + mail(box) + "[signup]\n")
    lines = run(tmp_path, TO + mail(box, sender="", password_file=""))
    assert lines == [
        "Sin cambios.",
        "Aviso: Correo SMTP: 'password' no está en el archivo; se conserva.",
        "Aviso: Correo SMTP: 'sender' no está en el archivo; se conserva.",
        "Aviso: Registro abierto: no está en el archivo; se conserva.",
    ]
    # Pero una contraseña guardada no se envía a otra conexión.
    moved = TO + mail(box, password_file="", username='"otro"')
    assert "Escríbela otra vez" in fails(tmp_path, moved)


@pytest.mark.django_db
def test_a_provider_still_needs_a_person(tmp_path: Path) -> None:
    """Su prueba es entrar con una cuenta: la orden la deja lista y lo dice."""
    (tmp_path / "google").write_text(SECRET, encoding="utf-8")
    text = f'[google]\nclient_id = "{GOOGLE_ID}"\nclient_secret_file = "google"\n'
    pending = "Pendiente: Google: falta que una persona la pruebe y la active en la consola."
    assert run(tmp_path, text) == ["Google: añadida.", "Google: datos guardados.", pending]
    assert run(tmp_path, text) == ["Sin cambios.", pending]
    assert not services.in_use(GOOGLE)

    google = CATALOG[GOOGLE]
    revision = services.latest(google)[1]
    assert revision
    services.finish_trial(google, revision.pk, "", CLI)
    assert run(tmp_path, text) == ["Google: activada."]
    # Otro cliente no se usa hasta probarlo: sigue el anterior.
    lines = run(tmp_path, text.replace("123.", "456."))
    assert "sigue la configuración anterior" in lines[-1]
    used = services.current(GOOGLE)
    assert used is not None
    assert used[1]["client_id"] == GOOGLE_ID


@pytest.mark.django_db
def test_the_deployment_wins(tmp_path: Path, box: Mailbox, settings: Settings) -> None:
    fixed = {"host": "127.0.0.1", "port": str(box.port), "security": "starttls"}
    fixed |= {"username": "kroniam", "password": SECRET, "sender": "iam@example.org"}
    settings.KRONIAM = replace(settings.KRONIAM, smtp=fixed)
    assert "ya lo fija el despliegue" in fails(tmp_path, TO + mail(box))
    assert run(tmp_path, TO + "[email]\n") == [
        "Correo SMTP: añadida.",
        "Correo SMTP: probada.",
        "Correo SMTP: activada.",
    ]
    assert run(tmp_path, "[email]\n") == ["Sin cambios."]


@pytest.mark.django_db
def test_no_secret_comes_out(
    tmp_path: Path, box: Mailbox, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    lines = run(tmp_path, TO + mail(box))
    box.password = "otra"
    lines.append(fails(tmp_path, TO + mail(box, sender='"b@example.org"')))
    seen = "\n".join([*lines, caplog.text, *(str(e.metadata) for e in AuditEvent.objects.all())])
    seen += str(CapabilityRevision.objects.values_list("values", "secrets"))
    assert SECRET not in seen
    # Tampoco si alguien imprime lo leído.
    assert SECRET not in repr(manifest.read(tmp_path / "config.toml"))


@pytest.mark.django_db
def test_it_needs_an_installation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from installation.management.commands import config

    monkeypatch.setattr(config, "status", lambda: None)
    assert "create-owner" in fails(tmp_path, "[signup]\n")
