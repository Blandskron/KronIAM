"""Pruebas de la imagen real. Necesitan Docker y ``KRONIAM_TEST_IMAGE=kroniam:<versión>``."""

import html
import http.client
import json
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import build_image
import check_image
import pytest
from containers import IMAGE, POSTGRES, Lab, docker, state, wait_healthy
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jwcrypto import jwt
from relying import CALLBACK, REGISTER, VERIFIER, challenge
from running import Browser

PASSWORD = "caballo grapa correcto bateria"
SENTINEL = "centinela-91bc"
# Lo más estricto que se puede pedir a un contenedor sin que deje de funcionar.
HARDENED = ["--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--tmpfs=/tmp"]

pytestmark = pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")


def entries(container: str) -> list[dict[str, object]]:
    """Registros del contenedor: todas las líneas deben ser JSON, menos el enlace inicial."""
    welcome = r"\n?─{78}\nKronIAM está listo.*?─{78}\n"
    logs = re.sub(welcome, "", docker("logs", container), flags=re.DOTALL)
    return [json.loads(line) for line in logs.splitlines() if line]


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
    # Los dos procesos que atienden se ocupan del mantenimiento diario.
    names = docker("exec", container, "sh", "-c", "cat /proc/[0-9]*/task/*/comm")
    assert names.split().count("kroniam-mainten") == 2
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
    # El de las guías, u otro si ese está ocupado.
    ports = (8000, int(os.environ.get("KRONIAM_TEST_PORT", "8080")), 9123)
    publish = [f"--publish=127.0.0.1:{port}:8000" for port in ports]
    first = lab.run(*publish, f"--volume={volume}:/data")
    wait_healthy(first)
    for port in ports:
        assert get(port, "/health/ready") == (200, '{"status": "ok"}')
        status, page = get(port, "/setup/")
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


# T3-03, T3-04


def test_an_application_uses_it_to_log_in(lab: Lab) -> None:
    container = lab.run("--publish=127.0.0.1::8000", *HARDENED, f"--volume={lab.volume()}:/data")
    wait_healthy(container)
    create_owner(container)
    port = published(container)
    browser = Browser(port)
    code = REGISTER.format(origin=browser.base, callback=CALLBACK)
    registered = docker("exec", container, "kroniam", "shell", "--command", code)
    client_id, secret = registered.split()[-2:]

    browser.post("/login/", email="ana@x.org", password=PASSWORD)
    query = {"client_id": client_id, "response_type": "code", "redirect_uri": CALLBACK}
    query |= {"scope": "openid", "code_challenge": challenge(), "code_challenge_method": "S256"}
    page = browser.post(f"/oauth/authorize?{urlencode(query)}", decision="allow")
    link = re.search(r'<a href="([^"]+)">Continuar', page)
    assert link
    answer = parse_qs(urlsplit(html.unescape(link[1])).query)
    assert answer["iss"] == [browser.base]

    form = {"grant_type": "authorization_code", "code": answer["code"][0]}
    form |= {"client_id": client_id, "client_secret": secret, "redirect_uri": CALLBACK}
    body = urlencode(form | {"code_verifier": VERIFIER}).encode()
    with urllib.request.urlopen(
        f"http://localhost:{port}/oauth/token", body, timeout=20
    ) as response:
        token = jwt.JWT(jwt=json.load(response)["id_token"])
    kid = json.loads(token.token.objects["protected"])["kid"]

    # Los dos procesos del servidor ven la clave nueva sin reiniciar.
    new = docker("exec", container, "kroniam", "keys", "rotate").split()[0]
    for _ in range(12):
        keys = json.loads(get(port, "/oauth/jwks.json")[1])["keys"]
        assert [key["kid"] for key in keys] == [kid, new]


# T3-13

PROBE = """
import json, sys, urllib.error, urllib.request
answers = {}
for name, url, host in json.loads(sys.argv[1]):
    request = urllib.request.Request(url, headers={"Host": host} if host else {})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            answers[name] = [response.status, response.read().decode()]
    except urllib.error.HTTPError as error:
        answers[name] = [error.code, ""]
    except OSError as error:
        answers[name] = [0, type(error).__name__]
print(json.dumps(answers))
"""


def probe(lab: Lab, network: str, requests: list[tuple[str, str, str]]) -> dict[str, list[Any]]:
    """Peticiones desde otro contenedor de la red, como haría un servidor o un navegador."""
    options = (f"--network={network}", "--entrypoint=python", *HARDENED)
    container = lab.run(*options, command=("-c", PROBE, json.dumps(requests)))
    assert docker("wait", container).strip() == "0", docker("logs", container)
    result: dict[str, list[Any]] = json.loads(docker("logs", container))
    return result


def test_servers_reach_it_by_the_internal_address(lab: Lab) -> None:
    browsers, servers = lab.network(), lab.network()
    issuer, internal = "https://id.example.org", "http://kroniam:8000"
    environment = (
        "--env",
        f"KRONIAM_PUBLIC_URL={issuer}",
        "--env",
        f"KRONIAM_INTERNAL_URL={internal}",
    )
    container = lab.run(
        f"--network={browsers}",
        "--network-alias=id.example.org",
        *environment,
        *HARDENED,
        f"--volume={lab.volume()}:/data",
    )
    docker("network", "connect", "--alias=kroniam", servers, container)
    wait_healthy(container)
    create_owner(container)

    inside = probe(
        lab,
        servers,
        [
            ("discovery", f"{internal}/.well-known/openid-configuration", ""),
            ("jwks", f"{internal}/oauth/jwks.json", ""),
            ("login", f"{internal}/login/", ""),
            ("console", f"{internal}/console/", ""),
            ("public", "http://id.example.org:8000/login/", "id.example.org"),
        ],
    )
    assert inside["discovery"][0] == 200
    metadata = json.loads(inside["discovery"][1])
    assert metadata["issuer"] == issuer
    assert metadata["authorization_endpoint"] == f"{issuer}/oauth/authorize"
    assert metadata["token_endpoint"] == f"{internal}/oauth/token"
    assert metadata["jwks_uri"] == f"{internal}/oauth/jwks.json"
    assert inside["jwks"][0] == 200
    assert inside["login"][0] == 400
    assert inside["console"][0] == 400
    # La red de los servidores no alcanza la dirección pública.
    assert inside["public"][0] == 0

    outside = probe(
        lab,
        browsers,
        [
            ("internal", f"{internal}/.well-known/openid-configuration", ""),
            ("discovery", "http://id.example.org:8000/.well-known/openid-configuration", ""),
        ],
    )
    # Los navegadores no ven la dirección interna, y por la pública todo sigue igual.
    assert outside["internal"][0] == 0
    assert outside["discovery"][0] == 200
    assert json.loads(outside["discovery"][1])["token_endpoint"] == f"{issuer}/oauth/token"


# T3-12

APPLICATION = """
code = "notas"
name = "Notas"

[[roles]]
code = "editor"
name = "Editor"

[[clients]]
name = "web"
kind = "web"
redirect_uris = ["https://notas.example.org/callback"]
secret_file = "web.secret"
"""


def test_an_application_is_registered_from_the_terminal(lab: Lab) -> None:
    container = lab.run(*HARDENED, "--network=none", f"--volume={lab.volume()}:/data")
    wait_healthy(container)
    register = ("kroniam", "register-application", "/tmp/notas.toml")
    # Antes de inicializar, un fallo; después, «ya inicializada» se distingue de él.
    assert "create-owner" in docker("exec", container, *register, check=False)
    create_owner(container)
    again = ("kroniam", "create-owner", "--email", "eva@x.org", "--password-file", "/tmp/p")
    result = subprocess.run(["docker", "exec", container, *again], capture_output=True, check=False)
    assert result.returncode == 3
    exists_ok = docker("exec", container, *again, "--exists-ok")
    assert "ya está inicializada" in exists_ok

    docker("exec", "-i", container, "sh", "-c", "cat > /tmp/notas.toml", stdin=APPLICATION)
    first = docker("exec", container, *register)
    assert "Aplicación notas registrada." in first
    assert docker("exec", container, "stat", "-c", "%a", "/tmp/web.secret").strip() == "600"
    secret = docker("exec", container, "cat", "/tmp/web.secret").strip()
    assert secret not in first
    assert docker("exec", container, *register).splitlines()[0] == "Sin cambios."
