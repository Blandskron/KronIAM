"""Paso de SQLite a PostgreSQL (T4-09), con órdenes reales sobre bases reales."""

import json
import os
import shutil
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import psycopg
import pytest
from kroniam_test_settings import TEST_DB
from psycopg import sql
from running import kroniam, migrate

pytestmark = pytest.mark.skipif(TEST_DB != "postgresql", reason="necesita PostgreSQL")
PASSWORD = "caballo grapa correcto bateria"

FILL = """
import json
from accounts.models import User
from applications.services import ClientKind, add_client, register
from organizations.models import Organization
from datetime import UTC, datetime
from oidc.models import AuthorizationCode, Consent
from allauth.socialaccount.models import SocialAccount
ana = User.objects.get(email="ana@x.org")
organization = Organization.objects.get(is_default=True)
application = register(ana, organization, "notas", "Notas ñ 🙂", "https://notas.example.org")
client, secret = add_client(ana, application, "Web", ClientKind.WEB, ["https://n.example.org/cb"])
Consent.objects.create(user=ana, client=client, scope="openid email")
AuthorizationCode.objects.create(
    user=ana, application=client, code="codigo", expires=datetime(2099, 1, 1, tzinfo=UTC)
)
SocialAccount.objects.create(user=ana, provider="github", uid="1", extra_data={"label": "é"})
print(json.dumps([client.client_id, secret]))
"""
LOOK = """
import json, sys
from accounts.models import User
from applications.models import Client
from audit.models import AuditEvent
from core import signing
from oidc.models import AuthorizationCode, Consent
from allauth.socialaccount.models import SocialAccount
ana = User.objects.get(email="ana@x.org")
client = Client.objects.get()
events = AuditEvent.objects
print(json.dumps({
    "sub": str(ana.pk), "created": ana.created_at.isoformat(),
    "password": ana.check_password("caballo grapa correcto bateria"),
    "client": client.client_id, "secret": client.client_secret,
    "consent": Consent.objects.get(user=ana).granted_at.isoformat(),
    "label": SocialAccount.objects.get().extra_data["label"],
    "name": client.application.name,
    "code": AuthorizationCode.objects.filter(code="codigo").count(),
    "events": sorted(str(e.pk) for e in events.exclude(action="database.moved")),
    "keys": sorted(row.kid for row, _ in signing.published()),
}))
"""

MORE = """
from accounts.models import User
from allauth.socialaccount.models import SocialAccount
ana = User.objects.get(email="ana@x.org")
SocialAccount.objects.create(user=ana, provider="google", uid="2", extra_data={})
"""


def address(name: str) -> str:
    env = os.environ
    password = f":{env['PGPASSWORD']}" if env.get("PGPASSWORD") else ""
    host = f"{env.get('PGHOST', '127.0.0.1')}:{env.get('PGPORT', '5432')}"
    return f"postgresql://{env.get('PGUSER', 'postgres')}{password}@{host}/{name}"


@pytest.fixture
def target() -> Iterator[str]:
    name = f"kroniam_move_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(address("postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        yield address(name)
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def local(tmp_path: Path) -> dict[str, str]:
    """Una instalación de SQLite con una persona, una aplicación y lo que le dio."""
    data = tmp_path / "data"
    data.mkdir()
    env = {"KRONIAM_DATA_DIR": str(data), "KRONIAM_PUBLIC_URL": "https://id.example.org"}
    secret = tmp_path / "password"
    secret.write_text(PASSWORD, encoding="utf-8")
    assert migrate(**env).returncode == 0
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret)), **env
    )
    assert created.returncode == 0, created.stderr
    filled = kroniam("shell", "--command", FILL, **env)
    assert filled.returncode == 0, filled.stderr
    return env


def look(env: dict[str, str]) -> dict[str, object]:
    found = kroniam("shell", "--command", LOOK, **env)
    assert found.returncode == 0, found.stderr
    seen: dict[str, object] = json.loads(found.stdout.splitlines()[-1])
    return seen


def test_everything_arrives_and_the_file_stays(local: dict[str, str], target: str) -> None:
    before = look(local)
    postgres = local | {"KRONIAM_DATABASE_URL": target}
    moved = kroniam("database", "from-sqlite", **postgres)
    assert moved.returncode == 0, moved.stderr
    assert "Copiadas y comprobadas" in moved.stdout
    assert look(postgres) == before
    # Las secuencias siguen donde estaban: se puede escribir.
    added = kroniam("shell", "--command", MORE, **postgres)
    assert added.returncode == 0, added.stderr
    assert kroniam("migrate", **postgres).returncode == 0
    # Vuelta atrás: quitar la variable.
    assert look(local) == before

    again = kroniam("database", "from-sqlite", **postgres)
    assert again.returncode != 0
    assert "no está vacía" in again.stderr


def test_a_failure_leaves_nothing_and_can_be_repeated(local: dict[str, str], target: str) -> None:
    path = Path(local["KRONIAM_DATA_DIR"]) / "kroniam.sqlite3"
    # SQLite no comprueba la longitud; PostgreSQL, sí.
    with closing(sqlite3.connect(path)) as source, source:
        source.execute("UPDATE accounts_user SET display_name = ?", ("x" * 500,))
    postgres = local | {"KRONIAM_DATABASE_URL": target}
    failed = kroniam("database", "from-sqlite", **postgres)
    assert failed.returncode != 0
    assert "no admite un dato" in failed.stderr
    with psycopg.connect(target) as database:
        assert database.execute("SELECT count(*) FROM accounts_user").fetchone() == (0,)
    with closing(sqlite3.connect(path)) as source, source:
        source.execute("UPDATE accounts_user SET display_name = 'Ana'")
    assert kroniam("database", "from-sqlite", **postgres).returncode == 0


def test_what_it_refuses(local: dict[str, str], target: str, tmp_path: Path) -> None:
    postgres = local | {"KRONIAM_DATABASE_URL": target}
    assert "KRONIAM_DATABASE_URL" in kroniam("database", "from-sqlite", **local).stderr

    # Una base con tablas de otro programa.
    with psycopg.connect(target) as database:
        database.execute("CREATE TABLE ajena (id int)")
    assert "no está vacía" in kroniam("database", "from-sqlite", **postgres).stderr
    with psycopg.connect(target) as database:
        database.execute("DROP TABLE ajena")

    # La base de otra instancia.
    other = tmp_path / "otra"
    shutil.copytree(local["KRONIAM_DATA_DIR"], other)
    identity = json.loads((other / "instance.json").read_text(encoding="ascii"))
    identity["instance_id"] = str(uuid.uuid4())
    (other / "instance.json").write_text(json.dumps(identity), encoding="ascii")
    refused = kroniam("database", "from-sqlite", **postgres | {"KRONIAM_DATA_DIR": str(other)})
    assert "no es la de una instancia" in refused.stderr

    # De una versión anterior.
    path = Path(local["KRONIAM_DATA_DIR"]) / "kroniam.sqlite3"
    with closing(sqlite3.connect(path)) as source, source:
        source.execute("DELETE FROM django_migrations WHERE app = 'importing'")
    assert "versión anterior" in kroniam("database", "from-sqlite", **postgres).stderr
    path.unlink()
    assert "No hay ninguna base" in kroniam("database", "from-sqlite", **postgres).stderr
    with psycopg.connect(target) as database:
        assert database.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchone() == (0,)
