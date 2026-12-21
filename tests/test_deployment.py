import json
import logging
import threading
import time
from datetime import date
from itertools import pairwise
from typing import Any
from unittest.mock import patch

import check_image
import pytest
from django.contrib.auth.hashers import Argon2PasswordHasher, make_password
from django.core.management import CommandError, call_command
from django.db import OperationalError, connection
from django.db.migrations.recorder import MigrationRecorder

from accounts import hashers
from core.logs import JsonFormatter
from installation import startup
from installation.startup import StartupError


def test_waits_for_the_database_with_a_limit(caplog: pytest.LogCaptureFixture) -> None:
    failure = OperationalError("clave=centinela")
    with (
        patch.object(connection, "ensure_connection", side_effect=[failure, failure, None]) as ask,
        patch("time.sleep"),
    ):
        startup.wait_for_database()
    assert ask.call_count == 3
    assert [r.message for r in caplog.records] == ["Esperando a la base de datos"]

    with (
        patch.object(connection, "ensure_connection", side_effect=failure),
        pytest.raises(StartupError, match="no responde") as caught,
    ):
        startup.wait_for_database(timeout=0)
    assert "centinela" not in str(caught.value) + caplog.text


@pytest.mark.django_db
def test_older_version_refuses_a_newer_database() -> None:
    startup.require_known_schema()
    MigrationRecorder(connection).record_applied("accounts", "9999_del_futuro")

    with pytest.raises(StartupError, match="versión más nueva"):
        startup.require_known_schema()
    with pytest.raises(CommandError, match="versión más nueva"):
        call_command("migrate", verbosity=0)


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="solo PostgreSQL")
def test_only_one_process_migrates() -> None:
    entered: list[float] = []

    def migrate() -> None:
        try:
            with startup.migration_lock():
                entered.append(time.monotonic())
                time.sleep(0.7)
        finally:
            connection.close()

    threads = [threading.Thread(target=migrate) for _ in range(3)]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    with pytest.raises(StartupError, match="demasiado tiempo"), startup.migration_lock(timeout=0):
        pass
    for thread in threads:
        thread.join()

    assert len(entered) == 3
    assert min(b - a for a, b in pairwise(entered)) >= 0.7


def test_password_hashes_are_bounded() -> None:
    running, peak, lock = 0, 0, threading.Lock()

    def encode(*args: Any, **kwargs: Any) -> str:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return "argon2$"

    with patch.object(Argon2PasswordHasher, "encode", encode):
        threads = [threading.Thread(target=make_password, args=("x",)) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert peak == hashers.MAX_CONCURRENT


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Error handling request GET /recover/centinela/", "Error handling request"),
        ("Error handling request /recover/centinela/", "Error handling request"),
        ("Invalid request from ip=10.0.0.1: line: 'centinela'", "Invalid request from ip=10.0.0.1"),
        ("Invalid request from ip=2001:db8::1: 'centinela'", "Invalid request from ip=2001:db8::1"),
        ("Booting worker with pid: 7", "Booting worker with pid: 7"),
    ],
)
def test_gunicorn_messages_lose_what_the_client_sent(message: str, expected: str) -> None:
    record = logging.LogRecord("gunicorn.error", logging.ERROR, "", 0, message, (), None)

    assert json.loads(JsonFormatter().format(record))["message"] == expected


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ({"id": "CVE-1", "statement": "no se usa", "expired_at": "2026-02-01"}, None),
        ({"id": "CVE-1", "expired_at": "2026-02-01"}, "motivo"),
        ({"id": "CVE-1", "statement": "no se usa"}, "expired_at"),
        ({"id": "CVE-1", "statement": "no se usa", "expired_at": "2027-01-01"}, "90 días"),
    ],
)
def test_vulnerability_exceptions_need_reason_and_date(
    entry: dict[str, str], problem: str | None
) -> None:
    document = {"vulnerabilities": [entry]}

    found = list(check_image.invalid_exceptions(document, date(2026, 1, 1)))

    assert len(found) == (problem is not None)
    assert not problem or problem in found[0]
