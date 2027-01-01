"""Consulta de la auditoría, conservación y mantenimiento."""

import re
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from architecture import packages
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.core.management import CommandError, call_command
from django.db import transaction
from django.test import Client
from django.utils import timezone
from pytest_django import Settings

from accounts.models import PasswordLink, User, UserSession
from accounts.services import issue_password_link
from audit.catalog import ACTIONS
from audit.models import AuditEvent
from audit.services import CLI, SYSTEM, Actor, Outcome, record
from authorization.auditing import events
from config import gunicorn
from core.config import ConfigurationError, load
from core.models import AttemptCounter
from installation import maintenance

ROOT = Path(__file__).parent.parent


def text(response: Any) -> str:
    return str(response.content.decode())


@transaction.atomic
def happened(when: datetime | None = None, action: str = "user.updated", **data: Any) -> AuditEvent:
    """Un hecho, fechado si se pide: solo la prueba puede hacerlo."""
    event = record(action, **({"actor": CLI} | data))
    if when:
        table = AuditEvent._meta.db_table
        with transaction.get_connection().cursor() as cursor:
            key = AuditEvent._meta.pk.get_db_prep_value(event.pk, transaction.get_connection())
            cursor.execute(
                f"UPDATE {table} SET created_at = %s WHERE id = %s",  # noqa: S608
                [when.replace(tzinfo=None) if is_sqlite() else when, key],
            )
    return event


def is_sqlite() -> bool:
    return bool(transaction.get_connection().vendor == "sqlite")


# Consulta


def test_filters(owner: User, person: User) -> None:
    by_owner = happened(actor=Actor.user(owner.pk), subject_id=person.pk)
    failed = happened(action="session.started", actor=SYSTEM, outcome=Outcome.FAILURE)
    old = happened(datetime(2026, 1, 15, 23, 30, tzinfo=UTC))

    def found(**criteria: Any) -> set[AuditEvent]:
        return set(events(owner, **criteria)) & {by_owner, failed, old}

    assert found() == {by_owner, failed, old}
    assert found(actor_id=owner.pk) == {by_owner}
    assert found(subject_id=person.pk) == {by_owner}
    assert found(action="session.started") == {failed}
    assert found(outcome="failure") == {failed}
    assert found(until=datetime(2026, 2, 1, tzinfo=UTC)) == {old}
    assert found(since=datetime(2026, 2, 1, tzinfo=UTC)) == {by_owner, failed}
    assert found(actor_id=owner.pk, outcome="failure") == set()


def test_only_who_may_read_it(owner: User, person: User) -> None:
    with pytest.raises(PermissionDenied):
        events(person)


def test_console_page(owner_client: Client, person: User) -> None:
    owner = User.objects.get(email="ana@x.org")
    happened(actor=Actor.user(owner.pk), subject_id=person.pk)
    happened(datetime(2026, 1, 15, 23, 30, tzinfo=UTC), "backup.created")
    url = "/console/audit/"

    page = text(owner_client.get(url))
    assert "Datos cambiados" in page
    assert "a eva@x.org" in page
    assert "Copia creada" in page
    # Correo, en cualquier caja, o identificador.
    for who in ("EVA@x.org", str(person.pk)):
        page = text(owner_client.get(url, {"subject_id": who}))
        assert "Datos cambiados</a>" in page
        assert "Copia creada</a>" not in page
    # Los días son completos.
    day = {"since": "2026-01-15", "until": "2026-01-15"}
    page = text(owner_client.get(url, day))
    assert "Copia creada</a>" in page
    assert "Datos cambiados</a>" not in page
    assert "Ningún hecho coincide" in text(owner_client.get(url, {"until": "2026-01-14"}))


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({"actor_id": "nadie@x.org"}, "No hay nadie con ese correo"),
        ({"actor_id": "\0"}, "nulos"),
        ({"since": "ayer"}, "fecha válida"),
        ({"action": "x"}, "opción válida"),
        ({"until": "9999-12-31", "since": "0001-01-01"}, "Instancia inicializada"),
        ({"before": "x"}, "Instancia inicializada"),
    ],
)
def test_console_with_odd_filters(
    owner_client: Client, query: dict[str, str], message: str
) -> None:
    response = owner_client.get("/console/audit/", query)

    assert response.status_code == 200
    assert message in text(response)


def test_console_pages_do_not_repeat(owner_client: Client) -> None:
    for _ in range(55):
        happened()
    url, seen = "/console/audit/?action=user.updated", []
    for expected in (50, 5):
        page = text(owner_client.get(url))
        found = re.findall(r'href="/console/audit/([\w-]{36})/"', page)
        assert len(found) == expected
        seen += found
        following = re.search(r'href="(\?[^"]+)">Anteriores', page)
        assert (following is not None) is (expected == 50)
        if following:
            url = "/console/audit/" + following[1].replace("&amp;", "&")
            assert "action=user.updated" in url
    assert len(set(seen)) == 55


def test_event_page(owner_client: Client, person: User) -> None:
    deleted = uuid4()
    event = happened(
        actor=Actor.user(deleted), subject_id=person.pk, metadata={"via": "<b>", "count": 3}
    )

    page = text(owner_client.get(f"/console/audit/{event.pk}/"))

    # De quien se dio de baja solo queda el identificador.
    assert str(deleted) in page
    assert "eva@x.org" in page
    assert "&lt;b&gt;" in page
    assert "<b>" not in page
    assert owner_client.get(f"/console/audit/{deleted}/").status_code == 404


def test_every_action_has_a_name() -> None:
    code = "\n".join(
        path.read_text(encoding="utf-8")
        for name in packages(ROOT) - {"audit"}
        for path in (ROOT / name).rglob("*.py")
        if "migrations" not in path.parts
    )
    names = r"(?:record(?:_change)?|_record_role|_check_own_password)"
    calls = names + r"\(\s*(?:request, \w+, )?\"([a-z_.]+)\""
    used = set(re.findall(calls, code)) | set(re.findall(r'"([a-z_]+\.(?:en|dis)abled)"', code))

    assert len(used) > 15
    assert used == set(ACTIONS)


# Conservación y mantenimiento


def test_maintenance_forgets_only_what_expired(
    owner: User, person: User, settings: Settings
) -> None:
    now = timezone.now()
    settings.KRONIAM = replace(settings.KRONIAM, audit_retention_days=90)
    old = happened(now - timedelta(days=91))
    recent = happened(now - timedelta(days=89))
    kept, lost = Client(), Client()
    for client in (kept, lost):
        client.force_login(person)
    Session.objects.filter(pk=lost.session.session_key).update(expire_date=now)
    issue_password_link(owner, timedelta(hours=1), CLI)
    issue_password_link(person, timedelta(hours=-1), CLI)
    AttemptCounter.objects.create(key="viejo", count=1, expires_at=now)
    AttemptCounter.objects.create(key="vigente", count=1, expires_at=now + timedelta(hours=1))

    assert maintenance.run() == maintenance.Summary(1, links=1, issued=0, attempts=1, events=1)

    assert not AuditEvent.objects.filter(pk=old.pk).exists()
    assert AuditEvent.objects.filter(pk=recent.pk).exists()
    assert UserSession.objects.get().session_id == kept.session.session_key
    assert PasswordLink.objects.get().user == owner
    assert AttemptCounter.objects.get().key == "vigente"
    event = AuditEvent.objects.get(action="maintenance.completed")
    assert event.metadata == {"sessions": 1, "links": 1, "issued": 0, "attempts": 1, "events": 1}
    # Repetirlo no borra nada más, tampoco su propio rastro.
    assert maintenance.run() == maintenance.Summary(0, 0, 0, 0, 0)
    assert AuditEvent.objects.filter(pk=event.pk).exists()


def test_purge_and_its_trace_go_together(owner: User, monkeypatch: pytest.MonkeyPatch) -> None:
    old = happened(timezone.now() - timedelta(days=400))

    def fail(*args: Any, **kwargs: Any) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(maintenance, "record", fail)
    with pytest.raises(ZeroDivisionError):
        maintenance.run()

    assert AuditEvent.objects.filter(pk=old.pk).exists()


def test_the_server_does_it_once_a_day(owner: User) -> None:
    def done() -> list[str]:
        found = AuditEvent.objects.filter(action="maintenance.completed").order_by("pk")
        return list(found.values_list("actor_type", flat=True))

    # Da igual cuántos procesos lo miren.
    assert [maintenance.run_if_due() for _ in range(3)] == [True, False, False]
    assert done() == ["system"]
    AttemptCounter.objects.update(expires_at=timezone.now())
    assert maintenance.run_if_due()
    assert done() == ["system", "system"]


def test_it_tries_again_after_a_failure(owner: User, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> int:
        raise ZeroDivisionError

    with monkeypatch.context() as broken:
        broken.setattr("core.limits.purge", fail)
        assert not maintenance.run_if_due()
    assert not AuditEvent.objects.filter(action="maintenance.completed").exists()
    assert maintenance.run_if_due()


def test_nothing_to_maintain_before_installing(db: None, volume: Path) -> None:
    assert not maintenance.run_if_due()
    assert not AuditEvent.objects.exists()


def test_every_process_of_the_server_looks_at_it(monkeypatch: pytest.MonkeyPatch) -> None:
    turns, stop = threading.Semaphore(0), threading.Event()
    monkeypatch.setattr(maintenance, "FIRST", timedelta())
    monkeypatch.setattr(maintenance, "EVERY", timedelta(milliseconds=1))
    monkeypatch.setattr(maintenance, "run_if_due", turns.release)
    thread = maintenance.keep_running(stop)
    assert thread.daemon
    assert all(turns.acquire(timeout=10) for _ in range(3))
    stop.set()
    thread.join(10)
    assert not thread.is_alive()

    started: list[bool] = []
    monkeypatch.setattr(maintenance, "keep_running", lambda: started.append(True))
    gunicorn.post_worker_init(object())
    assert started


def test_command_and_console(owner_client: Client, capsys: pytest.CaptureFixture[str]) -> None:
    assert "No consta" in text(owner_client.get("/console/system/"))
    happened(timezone.now() - timedelta(days=366))

    call_command("maintenance", "run")

    assert "1 hechos de auditoría con más de 365 días" in capsys.readouterr().out
    page = text(owner_client.get("/console/system/"))
    assert "Se conserva 365 días" in page
    assert f"{timezone.now():%Y-%m-%d}" in page.split("Último mantenimiento")[1][:60]
    with pytest.raises(CommandError):
        call_command("maintenance")


def test_retention_setting() -> None:
    def days(value: str) -> int:
        return load({"KRONIAM_AUDIT_RETENTION_DAYS": value}).audit_retention_days

    assert load({}).audit_retention_days == 365
    assert (days("30"), days("36500")) == (30, 36500)
    for wrong in ("0", "29", "36501", "-1", "x", "٣٠"):
        with pytest.raises(ConfigurationError, match="KRONIAM_AUDIT_RETENTION_DAYS"):
            days(wrong)


@pytest.mark.parametrize(
    "operation",
    [
        lambda: AuditEvent.objects.filter(action="x.y").delete(),
        lambda: AuditEvent.objects.all().update(action="x.y"),
    ],
)
def test_the_rest_of_the_code_still_cannot_delete(
    owner: User, operation: Callable[[], object]
) -> None:
    with pytest.raises(RuntimeError, match="no se puede"):
        operation()
