import os
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from kroniam_test_settings import TEST_DB

KRONIAM = str(Path(sysconfig.get_path("scripts")) / "kroniam")
MANAGE = str(Path(__file__).parent.parent / "manage.py")


def run(*command: str) -> subprocess.CompletedProcess[str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DJANGO_", "KRONIAM_"))
    }
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("command", [[KRONIAM], [sys.executable, MANAGE]])
def test_check_succeeds_without_configuration(command: list[str]) -> None:
    result = run(*command, "check", "--fail-level", "WARNING")

    assert result.returncode == 0, result.stderr


def test_there_is_no_default_secret_key() -> None:
    code = "from config import settings; print(hasattr(settings, 'SECRET_KEY'))"

    assert run(sys.executable, "-c", code).stdout.strip() == "False"


@pytest.mark.django_db
def test_database_is_the_requested_engine() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        assert cursor.fetchone() == (1,)
    assert connection.vendor == TEST_DB


@pytest.mark.django_db
def test_no_pending_migrations() -> None:
    call_command("makemigrations", check=True, dry_run=True, verbosity=0)
