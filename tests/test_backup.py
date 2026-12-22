import base64
import io
import shutil
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest
from conftest import PASSWORD
from running import Browser, get, kroniam, migrate, server

from core import sealed
from installation import backup

ROOT = Path(__file__).parent.parent
BACKUP_PASSWORD = "una frase solo para la copia"


def install(root: Path, **extra: str) -> Path:
    """Instalación inicializada, en su propio directorio de datos."""
    data = root / "data"
    data.mkdir()
    (root / "p").write_text(PASSWORD, encoding="utf-8")
    (root / "b").write_text(BACKUP_PASSWORD, encoding="utf-8")
    env = {"KRONIAM_DATA_DIR": str(data), **extra}
    assert migrate(**env).returncode == 0
    owner = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(root / "p")), **env
    )
    assert owner.returncode == 0, owner.stderr
    return data


def run(action: str, file: Path, data: Path, password: Path, **extra: str) -> tuple[int, str]:
    result = kroniam(
        *("backup", action, str(file), "--password-file", str(password)),
        **{"KRONIAM_DATA_DIR": str(data), **extra},
    )
    assert "Traceback" not in result.stderr
    return result.returncode, result.stdout + result.stderr


def contents(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


@pytest.fixture(scope="module")
def saved(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Carpeta con una instalación en ``data``, su copia en ``copia`` y las contraseñas."""
    root = tmp_path_factory.mktemp("backup")
    data = install(root)
    code, output = run("create", root / "copia", data, root / "b")
    assert code == 0, output
    return root


@pytest.fixture
def empty(tmp_path: Path) -> Path:
    folder = tmp_path / "vacia"
    folder.mkdir()
    return folder


# Una persona entra en una aplicación y queda un código sin canjear.
ENTER = """
from datetime import timedelta
from django.utils import timezone
from oauth2_provider.models import AccessToken
from accounts.models import User
from applications.services import ClientKind, add_client, register
from core import signing
from oidc.models import AuthorizationCode
from organizations.models import Organization
ana, later = User.objects.get(), timezone.now() + timedelta(days=1)
notes = register(ana, Organization.objects.get(), "notas", "Notas")
client, _ = add_client(ana, notes, "Web", ClientKind.WEB, ["https://app.example.org/"])
AuthorizationCode.objects.create(user=ana, application=client, code="x", expires=later)
AccessToken.objects.create(user=ana, application=client, token="x", expires=later)
signing.active()
"""


def test_restores_users_but_not_what_was_open(tmp_path: Path, empty: Path) -> None:
    data = install(tmp_path)
    env = {"KRONIAM_DATA_DIR": str(data)}
    with server(tmp_path / "log1", **env) as port:
        browser = Browser(port)
        assert "Hola" in browser.post("/login/", email="ana@x.org", password=PASSWORD)
        link = kroniam("recover", "owner", "--email", "ana@x.org", **env).stdout.strip()
        assert get(port, link) == 200
        entered = kroniam("shell", "--command", ENTER, **env)
        assert entered.returncode == 0, entered.stderr
        # Con el servidor en marcha.
        code, output = run("create", tmp_path / "copia", data, tmp_path / "b")
        assert code == 0, output
        assert "Ninguna" not in browser.get("/console/system/")

    code, output = run("verify", tmp_path / "copia", empty, tmp_path / "b")
    assert (code, contents(empty)) == (0, {}), output
    code, output = run("restore", tmp_path / "copia", empty, tmp_path / "b")
    assert code == 0, output

    assert {"instance.json", "keys/master.key", "keys/secret.key"} <= contents(empty).keys()
    assert not list(empty.glob(".backup-*"))
    for name in ("instance.json", "keys/master.key", "keys/secret.key"):
        assert (empty / name).read_text().split() == (data / name).read_text().split()
    with server(tmp_path / "log2", KRONIAM_DATA_DIR=str(empty)) as port:
        assert get(port, "/health/ready") == 200
        assert get(port, "/setup/") == 404
        browser.base = f"http://localhost:{port}"
        assert 'name="password"' in browser.get("/console/")
        assert get(port, link) == 404
        assert "Hola" in browser.post("/login/", email="ana@x.org", password=PASSWORD)
        # Antes de matar el servidor: Windows tarda en soltar la memoria compartida de SQLite.
        with closing(sqlite3.connect(empty / backup.DATABASE)) as database:
            query = "SELECT count(*) FROM audit_auditevent WHERE action = 'backup.restored'"
            assert database.execute(query).fetchone() == (1,)
            for table, rows in (
                ("oidc_authorizationcode", 0),
                ("oauth2_provider_accesstoken", 0),
                # Las aplicaciones y la clave con la que se firma sí vuelven.
                ("applications_client", 1),
                ("core_signingkey", 1),
            ):
                count = database.execute(f"SELECT count(*) FROM {table}")  # noqa: S608
                assert count.fetchone() == (rows,), table


def test_copy_during_writes_is_consistent(tmp_path: Path) -> None:
    data = install(tmp_path)
    stop, written = threading.Event(), 0

    def write() -> None:
        nonlocal written
        with closing(sqlite3.connect(data / backup.DATABASE, timeout=20)) as database:
            while not stop.is_set():
                with database:  # Cada transacción escribe dos filas.
                    for _ in range(2):
                        database.execute("INSERT INTO prueba VALUES (?, ?)", (written, "x" * 5000))
                written += 1

    with closing(sqlite3.connect(data / backup.DATABASE)) as database, database:
        database.execute("CREATE TABLE prueba (n INTEGER, texto TEXT)")
    writer = threading.Thread(target=write)
    writer.start()
    try:
        code, output = run("create", tmp_path / "copia", data, tmp_path / "b")
    finally:
        stop.set()
        writer.join()
    assert code == 0, output

    empty = tmp_path / "vacia"
    empty.mkdir()
    assert run("restore", tmp_path / "copia", empty, tmp_path / "b")[0] == 0
    with closing(sqlite3.connect(empty / backup.DATABASE)) as database:
        assert database.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        rows = database.execute("SELECT n, count(*) FROM prueba GROUP BY n ORDER BY n").fetchall()
    assert rows == [(n, 2) for n in range(len(rows))]
    assert 0 < len(rows) < written


@pytest.mark.parametrize(
    "existing", ["kroniam.sqlite3", "kroniam.sqlite3-wal", "instance.json", "keys/master.key"]
)
def test_never_restores_over_something(saved: Path, empty: Path, existing: str) -> None:
    (empty / "keys").mkdir()
    content = base64.b64encode(b"x" * 32)
    (empty / existing).write_bytes(content)
    (empty / existing).chmod(0o600)

    code, output = run("restore", saved / "copia", empty, saved / "b")

    assert code == 1
    assert "ya contiene una instalación" in output
    assert contents(empty) == {existing: content}


def test_rejects_a_wrong_password_or_altered_copy_without_writing(
    saved: Path, empty: Path, tmp_path: Path
) -> None:
    altered = bytearray((saved / "copia").read_bytes())
    altered[len(altered) // 2] ^= 1
    (tmp_path / "alterada").write_bytes(altered)
    (tmp_path / "otra").write_text("esta no es la contraseña", encoding="utf-8")
    (tmp_path / "nada").write_bytes(b"hola")

    for file, password, message in (
        (tmp_path / "alterada", saved / "b", "alterada"),
        (saved / "copia", tmp_path / "otra", "contraseña no es correcta"),
        (tmp_path / "nada", saved / "b", "no es una copia"),
        (tmp_path / "no-existe", saved / "b", "No se puede leer"),
    ):
        for action in ("verify", "restore"):
            code, output = run(action, file, empty, password)
            assert (code, list(empty.iterdir())) == (1, [])
            assert message in output


def test_every_part_of_the_file_is_authenticated() -> None:
    file = io.BytesIO()
    writer = sealed.Writer(file, "clave")
    writer.write(b"centinela" * 100)
    writer.finish()
    good = file.getvalue()
    reader = sealed.Reader(io.BytesIO(good), "clave")
    assert reader.read(10_000) == b"centinela" * 100
    assert b"centinela" not in good

    # Magia, sal, nonce, contenido y etiqueta; y un archivo cortado o alargado.
    positions = (0, 20, 40, sealed.HEADER_BYTES + 5, len(good) - 1)
    altered = [good[:p] + bytes([good[p] ^ 1]) + good[p + 1 :] for p in positions]
    for data in (*altered, good[:-1], good + b"x", good[: sealed.HEADER_BYTES], b""):
        with pytest.raises(sealed.SealError):
            sealed.Reader(io.BytesIO(data), "clave")


def test_create_refuses_bad_conditions(saved: Path, tmp_path: Path) -> None:
    (tmp_path / "corta").write_text("corta", encoding="utf-8")
    before = (saved / "copia").read_bytes()
    code, output = run("create", saved / "copia", saved / "data", saved / "b")
    assert (code, "ya existe" in output) == (1, True)
    assert (saved / "copia").read_bytes() == before
    code, output = run("create", tmp_path / "x", saved / "data", tmp_path / "corta")
    assert (code, "al menos 15" in output) == (1, True)

    new = tmp_path / "nueva"
    new.mkdir()
    assert migrate(KRONIAM_DATA_DIR=str(new)).returncode == 0
    code, output = run("create", tmp_path / "x", new, saved / "b")
    assert (code, "no está inicializada" in output) == (1, True)
    assert not (tmp_path / "x").exists()


def test_a_copy_that_this_version_cannot_restore_is_not_kept(saved: Path, tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(saved / "data", data)
    with closing(sqlite3.connect(data / backup.DATABASE)) as database, database:
        database.execute(
            "INSERT INTO django_migrations (app, name, applied)"
            " VALUES ('accounts', '9999_del_futuro', '2030-01-01')"
        )

    code, output = run("create", tmp_path / "copia", data, saved / "b")

    assert (code, "versión más nueva" in output) == (1, True)
    assert not list(tmp_path.glob("copia*"))
    assert not list(data.glob(".backup-*"))


def test_mounted_master_key(tmp_path: Path, empty: Path) -> None:
    mine, other = (base64.b64encode(bytes([n]) * 32).decode() for n in (1, 2))
    data = install(tmp_path, KRONIAM_MASTER_KEY=mine)
    code, output = run("create", tmp_path / "copia", data, tmp_path / "b", KRONIAM_MASTER_KEY=mine)
    assert code == 0, output

    args = (tmp_path / "copia", empty, tmp_path / "b")
    code, output = run("restore", *args, KRONIAM_MASTER_KEY=other)
    assert (code, "no es la de la copia" in output, contents(empty)) == (1, True, {})
    # Con la clave montada no se duplica en el volumen.
    assert run("restore", *args, KRONIAM_MASTER_KEY=mine)[0] == 0
    assert "keys/master.key" not in contents(empty)

    # Sin montarla, se restaura la de la copia.
    third = tmp_path / "tercera"
    third.mkdir()
    assert run("restore", tmp_path / "copia", third, tmp_path / "b")[0] == 0
    assert (third / "keys/master.key").read_text().strip() == mine


def test_placing_files_undoes_everything_on_conflict(tmp_path: Path) -> None:
    source, target = tmp_path / "a", tmp_path / "b"
    (source / "keys").mkdir(parents=True)
    target.mkdir()
    for name in backup.MEMBERS:
        (source / name).write_text(name)
    (target / backup.DATABASE).write_text("ajeno")

    with pytest.raises(backup.BackupError, match="Otro proceso"):
        backup._place(source, target, list(backup.MEMBERS))

    assert contents(target) == {backup.DATABASE: b"ajeno"}


def test_postgresql_points_to_the_guide(saved: Path, empty: Path) -> None:
    url = "postgresql://u:centinela@127.0.0.1:1/x"

    code, output = run("restore", saved / "copia", empty, saved / "b", KRONIAM_DATABASE_URL=url)

    assert (code, "pg_dump" in output, "centinela" in output) == (1, True, False)


def test_postgresql_guide_leaves_out_every_live_access() -> None:
    text = (ROOT / "docs/guias/copia.md").read_text(encoding="utf-8")

    for model in backup.EPHEMERAL:
        assert f"--exclude-table-data={model._meta.db_table}" in text
