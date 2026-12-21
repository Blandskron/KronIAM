import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from django.db import connection, transaction
from django.utils import timezone

from core.limits import Decision, Limit, attempt, purge, reset
from core.models import AttemptCounter

LIMIT = Limit("test", attempts=10, window=timedelta(minutes=15))
WORKER = """
import os, sys
from datetime import timedelta
import django
django.setup()
from django.conf import settings
from django.db import connection
settings.SECRET_KEY = os.environ["TEST_SECRET"]
connection.settings_dict["NAME"] = os.environ["TEST_DB_NAME"]
from core.limits import Limit, attempt
limit = Limit("test", attempts=10, window=timedelta(minutes=15))
connection.ensure_connection()
print("listo", flush=True)
sys.stdin.read(1)
print(sum(attempt(limit, "ana@x.org").allowed for _ in range(10)))
"""

type Clock = Callable[[timedelta], None]


@pytest.fixture
def advance(monkeypatch: pytest.MonkeyPatch) -> Clock:
    current = timezone.now()

    def now() -> datetime:
        return current

    def move(step: timedelta) -> None:
        nonlocal current
        current += step

    monkeypatch.setattr(timezone, "now", now)
    return move


def allowed(times: int, subject: str = "ana@x.org", limit: Limit = LIMIT) -> int:
    return sum(attempt(limit, subject).allowed for _ in range(times))


# Concurrencia


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("previous", ["none", "expired"])
def test_fifty_simultaneous_attempts_allow_exactly_ten(previous: str) -> None:
    if previous == "expired":
        allowed(10)
        AttemptCounter.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    workers = 50
    barrier = Barrier(workers)

    def run(_: int) -> Decision:
        try:
            connection.ensure_connection()
            barrier.wait(30)
            return attempt(LIMIT, "ana@x.org")
        finally:
            connection.close()

    with ThreadPoolExecutor(workers) as pool:
        decisions = list(pool.map(run, range(workers)))

    assert sum(d.allowed for d in decisions) == 10
    assert all(0 < d.retry_after <= 900 for d in decisions if not d.allowed)
    assert AttemptCounter.objects.get().count == 10


@pytest.fixture
def workers(settings: object) -> Iterator[list[subprocess.Popen[str]]]:
    env = os.environ | {
        "DJANGO_SETTINGS_MODULE": "kroniam_test_settings",
        "PYTHONPATH": os.pathsep.join(sys.path),
        "TEST_SECRET": str(getattr(settings, "SECRET_KEY", "")),
        "TEST_DB_NAME": str(connection.settings_dict["NAME"]),
    }
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", WORKER],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    yield processes
    for process in processes:
        process.kill()
        process.communicate()


@pytest.mark.django_db(transaction=True)
def test_processes_share_the_count(workers: list[subprocess.Popen[str]]) -> None:
    for process in workers:
        assert process.stdout
        assert process.stdout.readline().strip() == "listo"
    for process in workers:
        assert process.stdin
        process.stdin.write("x")
        process.stdin.flush()
    totals = [int(process.communicate(timeout=60)[0]) for process in workers]

    assert sum(totals) == 10


# Ventana


@pytest.mark.django_db
def test_window_ends(advance: Clock) -> None:
    assert allowed(12) == 10
    advance(timedelta(minutes=14, seconds=59))
    assert attempt(LIMIT, "ana@x.org") == Decision(allowed=False, retry_after=1)

    advance(timedelta(seconds=1))

    assert allowed(12) == 10


@pytest.mark.django_db
def test_rejected_attempts_do_not_extend_the_window(advance: Clock) -> None:
    allowed(10)
    for _ in range(3):
        advance(timedelta(minutes=5))
        decision = attempt(LIMIT, "ana@x.org")

    assert decision.allowed


@pytest.mark.django_db
def test_subjects_and_limits_are_independent() -> None:
    assert allowed(11) == 10
    assert attempt(LIMIT, "eva@x.org").allowed
    assert attempt(Limit("other", 10, LIMIT.window), "ana@x.org").allowed


@pytest.mark.django_db
def test_reset() -> None:
    allowed(10)
    attempt(LIMIT, "eva@x.org")

    reset(LIMIT, "ana@x.org")

    assert allowed(11) == 10
    assert AttemptCounter.objects.count() == 2


@pytest.mark.django_db
def test_purge_only_deletes_finished_windows(advance: Clock) -> None:
    allowed(10)
    advance(timedelta(minutes=10))
    allowed(10, "eva@x.org")
    advance(timedelta(minutes=5))

    assert purge() == 1
    assert allowed(1, "eva@x.org") == 0


# Transacción y privacidad


@pytest.mark.django_db(transaction=True)
def test_attempt_cannot_be_reverted_with_its_operation() -> None:
    with transaction.atomic(), pytest.raises(RuntimeError):
        attempt(LIMIT, "ana@x.org")


@pytest.mark.django_db
def test_table_does_not_contain_subjects() -> None:
    for subject in ("ana@x.org", "203.0.113.9"):
        attempt(LIMIT, subject)

    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM core_attemptcounter")
        rows = cursor.fetchall()
    text = repr(rows)
    assert len(rows) == 2
    assert not any(part in text for part in ("ana", "x.org", "203.0", "test"))


@pytest.mark.django_db
def test_key_depends_on_the_secret_key(settings: object) -> None:
    attempt(LIMIT, "ana@x.org")
    settings.SECRET_KEY = "o" * 60  # type: ignore[attr-defined]
    attempt(LIMIT, "ana@x.org")

    assert AttemptCounter.objects.count() == 2


@pytest.mark.parametrize(("attempts", "seconds"), [(0, 1), (1, 0)])
def test_invalid_limit_is_rejected(attempts: int, seconds: int) -> None:
    with pytest.raises(ValueError, match="límite"):
        Limit("x", attempts, timedelta(seconds=seconds))
