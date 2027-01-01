from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from django.db import connection, transaction
from django.utils import timezone
from processes import run_together

from core import limits
from core.limits import Decision, Limit, attempt, purge, reset
from core.models import AttemptCounter

LIMIT = Limit("test", attempts=10, window=timedelta(minutes=15))
IMPORTS = """
from datetime import timedelta
from core.limits import Limit, attempt
limit = Limit("test", attempts=10, window=timedelta(minutes=15))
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


@pytest.mark.django_db(transaction=True)
def test_processes_share_the_count() -> None:
    code = "print(sum(attempt(limit, 'ana@x.org').allowed for _ in range(10)))"

    assert sum(int(output) for output in run_together(IMPORTS, code, 4)) == 10


@pytest.mark.django_db
def test_a_success_meanwhile_does_not_break_the_rejection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Quien acierta a la vez borra la cuenta entre el rechazo y leer cuánto le falta."""
    allowed(10)
    consume = limits._consume

    def then_reset(key: str, limit: Limit, now: datetime) -> bool:
        done = consume(key, limit, now)
        if consumed:
            reset(LIMIT, "ana@x.org")
        consumed.append(done)
        return done

    consumed: list[bool] = []
    monkeypatch.setattr(limits, "_consume", then_reset)

    assert attempt(LIMIT, "ana@x.org") == Decision(allowed=False, retry_after=1)
    assert consumed == [False, False]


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
