"""Pruebas de la imagen real. Necesitan Docker y ``KRONIAM_TEST_IMAGE=kroniam:<versión>``."""

import http.client
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

import build_image
import check_image
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from running import Browser

from installation import backup

IMAGE = os.environ.get("KRONIAM_TEST_IMAGE", "")
POSTGRES = (
    "postgres:18-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5"
)
PASSWORD = "caballo grapa correcto bateria"
SENTINEL = "centinela-91bc"
# Lo más estricto que se puede pedir a un contenedor sin que deje de funcionar.
HARDENED = ["--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--tmpfs=/tmp"]

pytestmark = pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")


def docker(*arguments: str, check: bool = True, stdin: str = "") -> str:
    result = subprocess.run(
        ["docker", *arguments], input=stdin, capture_output=True, encoding="utf-8", timeout=120
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


class Lab:
    """Contenedores, redes y volúmenes de una prueba, con un prefijo propio."""

    def __init__(self) -> None:
        self.prefix = f"kroniam-test-{uuid.uuid4().hex[:8]}"
        self.containers: list[str] = []
        self.volumes: list[str] = []
        self.networks: list[str] = []

    def volume(self) -> str:
        name = f"{self.prefix}-v{len(self.volumes)}"
        docker("volume", "create", name)
        self.volumes.append(name)
        return name

    def network(self) -> str:
        name = f"{self.prefix}-n{len(self.networks)}"
        docker("network", "create", name)
        self.networks.append(name)
        return name

    def run(self, *options: str, image: str = IMAGE, command: tuple[str, ...] = ()) -> str:
        name = f"{self.prefix}-c{len(self.containers)}"
        self.containers.append(name)
        docker("run", "--detach", "--name", name, *options, image, *command)
        return name

    def close(self) -> None:
        for name in self.containers:
            docker("rm", "--force", "--volumes", name, check=False)
        for name in self.volumes:
            docker("volume", "rm", name, check=False)
        for name in self.networks:
            docker("network", "rm", name, check=False)


@pytest.fixture
def lab() -> Iterator[Lab]:
    lab = Lab()
    yield lab
    lab.close()


def state(container: str, field: str) -> str:
    return docker("inspect", "--format", f"{{{{.State.{field}}}}}", container).strip()


def wait_healthy(container: str) -> None:
    for _ in range(180):
        if state(container, "Health.Status") == "healthy":
            return
        assert state(container, "Running") == "true", docker("logs", container)
        time.sleep(0.5)
    raise AssertionError(docker("logs", container))


def entries(container: str) -> list[dict[str, object]]:
    """Registros del contenedor: todas las líneas deben ser JSON."""
    return [json.loads(line) for line in docker("logs", container).splitlines()]


def published(container: str) -> int:
    return int(docker("port", container, "8000/tcp").splitlines()[0].rpartition(":")[2])


def get(port: int, path: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(f"http://localhost:{port}{path}", timeout=20) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read().decode()


def create_owner(container: str) -> None:
    docker("exec", "-i", container, "sh", "-c", "cat > /tmp/p", stdin=PASSWORD)
    command = ("kroniam", "create-owner", "--email", "ana@x.org", "--password-file", "/tmp/p")
    docker("exec", container, *command)


# T1-12


def test_runs_without_network_privileges_nor_writable_root(lab: Lab) -> None:
    container = lab.run("--network=none", *HARDENED, f"--volume={lab.volume()}:/data")
    wait_healthy(container)

    assert docker("exec", container, "id", "-u").strip() == "10001"
    assert "Read-only" in docker("exec", container, "touch", "/opt/x", check=False)
    modes = docker("exec", container, "stat", "-c", "%a %n", "/data", "/data/keys/master.key")
    assert modes.split() == ["700", "/data", "600", "/data/keys/master.key"]
    code = docker("exec", container, "kroniam", "setup-code").splitlines()
    assert any(len(line) == 34 for line in code)
    # Los estáticos salen de la imagen y Gunicorn no necesita escribir en ningún otro sitio.
    probe = "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000{}').status)"
    for path in ("/setup/", "/static/kds/core.css", "/static/admin/css/base.css"):
        assert docker("exec", container, "python", "-c", probe.format(path)).strip() == "200"
    assert not [e for e in entries(container) if e["level"] in {"WARNING", "ERROR", "CRITICAL"}]


def test_logs_never_contain_the_path(lab: Lab) -> None:
    container = lab.run("--publish=127.0.0.1::8000")
    wait_healthy(container)
    create_owner(container)
    port = published(container)

    assert get(port, f"/recover/{SENTINEL}/?token={SENTINEL}")[0] == 404
    for raw in (f"GET /{SENTINEL} HTTP/9.9\r\n\r\n", f"{SENTINEL}\r\n\r\n"):
        with socket.create_connection(("127.0.0.1", port), timeout=10) as connection:
            connection.sendall(raw.encode())
            connection.recv(1024)

    requests = [e for e in entries(container) if e["logger"] == "kroniam.request"]
    assert "recover/<str:token>/" in [e["route"] for e in requests]
    assert SENTINEL not in docker("logs", container)


def test_sigterm_finishes_the_request_in_progress(lab: Lab) -> None:
    container = lab.run("--publish=127.0.0.1::8000")
    wait_healthy(container)
    body = b"theme=dark"
    connection = http.client.HTTPConnection("localhost", published(container), timeout=30)
    connection.putrequest("POST", "/theme/")
    connection.putheader("Content-Type", "application/x-www-form-urlencoded")
    connection.putheader("Content-Length", str(len(body)))
    connection.endheaders(body[:4])
    time.sleep(1)  # La vista ya espera el resto del cuerpo.

    docker("kill", "--signal=TERM", container)
    start = time.monotonic()
    time.sleep(3)
    assert state(container, "Running") == "true"
    connection.send(body[4:])
    response = connection.getresponse()
    page = response.read().decode()
    connection.close()

    # Sin testigo CSRF la respuesta es 403, pero completa y del producto.
    assert response.status == 403
    assert "La página ha caducado" in page
    assert docker("wait", container).strip() == "0"
    assert time.monotonic() - start < 30


def test_two_containers_migrate_postgresql_once(lab: Lab) -> None:
    network, keys = lab.network(), lab.volume()
    secret = uuid.uuid4().hex
    options = [f"--network={network}", f"--volume={keys}:/data", *HARDENED]
    url = f"KRONIAM_DATABASE_URL=postgresql://postgres:{secret}@database/postgres"
    # KronIAM arranca antes que la base y la espera.
    containers = [lab.run(*options, "--env", url) for _ in range(2)]
    database = lab.run(
        *(f"--network={network}", "--network-alias=database", "--tmpfs=/var/lib/postgresql"),
        *("--env", f"POSTGRES_PASSWORD={secret}"),
        image=POSTGRES,
    )
    for container in containers:
        wait_healthy(container)

    query = "SELECT count(*), count(DISTINCT (app, name)) FROM django_migrations"
    total, distinct = (
        docker("exec", database, "psql", "-U", "postgres", "-Atc", query).strip().split("|")
    )
    applied = sorted(
        int(str(e["migrations_applied"]))
        for c in containers
        for e in entries(c)
        if "migrations_applied" in e
    )
    assert total == distinct
    assert applied == [0, int(total)]
    messages = [e["message"] for c in containers for e in entries(c)]
    assert "Esperando a la base de datos" in messages
    assert secret not in "".join(docker("logs", c) for c in containers)

    # Con otro volumen no inventa claves: sería otra instancia sobre la misma base.
    stranger = lab.run(f"--network={network}", "--env", url)
    assert docker("wait", stranger).strip() == "1"
    assert "falta alguna de sus claves" in docker("logs", stranger)


def test_configuration_errors_stop_the_container(lab: Lab) -> None:
    container = lab.run("--env=KRONIAM_PROFILE=production", "--env=KRONIAM_PORT=x")

    assert docker("wait", container).strip() == "1"
    logs = docker("logs", container)
    for name in ("KRONIAM_PUBLIC_URL", "KRONIAM_DATABASE_URL", "KRONIAM_PORT"):
        assert name in logs
    assert "Traceback" not in logs


# T1-13


def test_image_check_passes() -> None:
    assert check_image.check(IMAGE) == []


def test_image_check_finds_a_key_deleted_in_a_later_layer(tmp_path: Path) -> None:
    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    (tmp_path / "notas.txt").write_bytes(pem)
    (tmp_path / "Dockerfile").write_text(
        f"FROM {IMAGE}\nUSER 0\nCOPY notas.txt /srv/notas.txt\nRUN rm /srv/notas.txt\n",
        encoding="ascii",
    )
    tag = f"kroniam-test:{uuid.uuid4().hex[:8]}"
    docker("build", "--provenance=false", "--tag", tag, str(tmp_path))
    try:
        docker("save", "--output", str(tmp_path / "image.tar"), tag)
    finally:
        docker("rmi", tag, check=False)

    found = list(check_image.scan_layers(tmp_path / "image.tar"))

    assert [f.partition(": ")[2] for f in found] == ["srv/notas.txt: clave privada"]


# T1-15


def test_same_image_on_any_port_keeps_its_data(lab: Lab) -> None:
    volume = lab.volume()
    ports = (8000, 8080, 9123)
    publish = [f"--publish=127.0.0.1:{port}:8000" for port in ports]
    first = lab.run(*publish, f"--volume={volume}:/data")
    wait_healthy(first)
    for port in ports:
        assert get(port, "/health/ready") == (200, '{"status": "ok"}')
        status, page = get(port, "/")
        assert status == 200
        assert f'value="http://localhost:{port}"' in page
    create_owner(first)

    # Se elimina y se recrea en otro puerto, también por dentro.
    docker("rm", "--force", first)
    second = lab.run(
        *("--publish=127.0.0.1:9123:9000", "--env=KRONIAM_PORT=9000", f"--volume={volume}:/data")
    )
    wait_healthy(second)
    assert get(9123, "/setup/")[0] == 404
    browser = Browser(9123)
    assert "Hola" in browser.post("/login/", email="ana@x.org", password=PASSWORD)

    # Etiqueta, metadatos, paquete y página Sistema dicen la misma versión.
    version = IMAGE.rpartition(":")[2]
    assert build_image.reference() == IMAGE
    label = '{{index .Config.Labels "org.opencontainers.image.version"}}'
    assert docker("inspect", "--format", label, IMAGE).strip() == version
    code = "from importlib.metadata import version; print(version('kroniam'))"
    assert docker("exec", second, "python", "-c", code).strip() == version
    assert f"<td>{version}</td>" in browser.get("/console/system/")


# T1-14


def test_local_backup_restores_in_an_empty_volume(lab: Lab, tmp_path: Path) -> None:
    first = lab.run("--publish=127.0.0.1::8000", *HARDENED)
    wait_healthy(first)
    create_owner(first)
    password = ("--password-file", "/tmp/p")
    docker("exec", first, "kroniam", "backup", "create", "/data/copia.kronbackup", *password)
    docker("cp", f"{first}:/data/copia.kronbackup", str(tmp_path))
    (tmp_path / "p").write_text(PASSWORD, encoding="ascii")
    docker("rm", "--force", "--volumes", first)

    volume = lab.volume()
    docker(
        *("run", "--rm", "--user=0", "--entrypoint=install"),
        *(f"--volume={volume}:/data", f"--volume={tmp_path}:/copia:ro", IMAGE),
        *("-o", "10001", "-g", "10001", "-m", "600"),
        *("/copia/copia.kronbackup", "/copia/p", "/data/"),
    )
    output = docker(
        *("run", "--rm", "--network=none", *HARDENED, f"--volume={volume}:/data", IMAGE),
        *("backup", "restore", "/data/copia.kronbackup", "--password-file", "/data/p"),
    )
    assert "Restaurada" in output
    second = lab.run("--publish=127.0.0.1::8000", *HARDENED, f"--volume={volume}:/data")
    wait_healthy(second)
    assert get(published(second), "/setup/")[0] == 404
    login = Browser(published(second)).post("/login/", email="ana@x.org", password=PASSWORD)
    assert "Hola" in login


def test_postgresql_guide(lab: Lab, tmp_path: Path) -> None:
    """Sigue los pasos de docs/09-imagen-y-operacion.md con dos servidores distintos."""
    network, secret = lab.network(), uuid.uuid4().hex

    def database(alias: str) -> str:
        return lab.run(
            *(f"--network={network}", f"--network-alias={alias}", "--tmpfs=/var/lib/postgresql"),
            *("--env", f"POSTGRES_PASSWORD={secret}", "--env", "POSTGRES_DB=kroniam"),
            image=POSTGRES,
        )

    def kroniam(alias: str, volume: str) -> str:
        return lab.run(
            *(f"--network={network}", "--publish=127.0.0.1::8000", *HARDENED),
            *("--env", f"KRONIAM_DATABASE_URL=postgresql://postgres:{secret}@{alias}/kroniam"),
            f"--volume={volume}:/data",
        )

    old_database = database("vieja")
    old = kroniam("vieja", lab.volume())
    wait_healthy(old)
    create_owner(old)
    browser = Browser(published(old))
    browser.post("/login/", email="ana@x.org", password=PASSWORD)
    link = docker("exec", old, "kroniam", "recover", "owner", "--email", "ana@x.org").split()[0]

    # Copiar
    docker(
        *("exec", old_database, "pg_dump", "-U", "postgres", "-Fc", "-f", "/tmp/kroniam.dump"),
        *(f"--exclude-table-data={model._meta.db_table}" for model in backup.EPHEMERAL),
        "kroniam",
    )
    docker("cp", f"{old_database}:/tmp/kroniam.dump", str(tmp_path))
    docker("cp", f"{old}:/data/keys", str(tmp_path))
    docker("cp", f"{old}:/data/instance.json", str(tmp_path))
    docker("rm", "--force", old, old_database)

    # Restaurar
    new_database = database("nueva")
    docker("cp", str(tmp_path / "kroniam.dump"), f"{new_database}:/tmp/kroniam.dump")
    ready = ("exec", new_database, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
    for _ in range(60):
        if "accepting" in docker(*ready, check=False):
            break
        time.sleep(0.5)
    docker(
        *("exec", new_database, "pg_restore", "-U", "postgres", "-d", "kroniam", "--no-owner"),
        *("--exit-on-error", "--single-transaction", "/tmp/kroniam.dump"),
    )
    volume = lab.volume()
    script = (
        "cp -r /copia/keys /copia/instance.json /data/"
        " && chown -R 10001:10001 /data/keys /data/instance.json"
        " && chmod 700 /data/keys && chmod 600 /data/keys/* /data/instance.json"
    )
    docker(
        *("run", "--rm", "--user=0", "--entrypoint=sh", f"--volume={volume}:/data"),
        *(f"--volume={tmp_path}:/copia:ro", IMAGE, "-c", script),
    )
    new = kroniam("nueva", volume)
    wait_healthy(new)

    port = published(new)
    assert get(port, "/setup/")[0] == 404
    browser.base = f"http://localhost:{port}"
    assert 'name="password"' in browser.get("/console/")
    assert get(port, link)[0] == 404
    assert "Hola" in browser.post("/login/", email="ana@x.org", password=PASSWORD)
