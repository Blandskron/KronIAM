"""El Compose de producción, con TLS de verdad: Caddy con su CA local en vez de Let's Encrypt.

Necesita Docker y ``KRONIAM_TEST_IMAGE``. Se conecta a ``127.0.0.1`` pero presenta el nombre
del dominio, como haría un navegador, y valida el certificado con la CA de Caddy.
"""

import base64
import http.client
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from containers import IMAGE

PRODUCTION = Path(__file__).parent.parent / "deploy/production"
DOMAIN = "kroniam.localhost"

pytestmark = pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


class ToDomain(http.client.HTTPSConnection):
    """Conecta con el puerto local, pero el TLS y el Host son los del dominio."""

    def connect(self) -> None:
        raw = socket.create_connection(("127.0.0.1", self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)  # type: ignore[attr-defined]


@dataclass
class Deployment:
    folder: Path
    project: str
    https: int
    plain: int
    authority: ssl.SSLContext | None = None
    # Una red propia por prueba, para no chocar con otra instalación del equipo.
    subnet: str = field(default_factory=lambda: f"172.31.{secrets.randbelow(250) + 1}.0/24")

    def compose(self, *arguments: str, check: bool = True) -> str:
        environment = os.environ | {
            "KRONIAM_IMAGE": IMAGE.partition(":")[0],
            "KRONIAM_VERSION": IMAGE.partition(":")[2],
            "KRONIAM_DOMAIN": DOMAIN,
            "KRONIAM_TLS": "internal",
            "KRONIAM_HTTP_PORT": f"127.0.0.1:{self.plain}",
            "KRONIAM_HTTPS_PORT": f"127.0.0.1:{self.https}",
            "KRONIAM_EDGE_SUBNET": self.subnet,
        }
        result = subprocess.run(
            ["docker", "compose", "--project-name", self.project, *arguments],
            cwd=self.folder,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            timeout=300,
        )
        if check:
            assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout + result.stderr

    def get(self, path: str) -> tuple[int, http.client.HTTPMessage, str]:
        assert self.authority
        connection = ToDomain(DOMAIN, self.https, context=self.authority, timeout=20)
        try:
            connection.request("GET", path, headers={"Host": DOMAIN})
            answer = connection.getresponse()
            return answer.status, answer.headers, answer.read().decode()
        finally:
            connection.close()


def write_secrets(folder: Path) -> None:
    """Lo que la guía crea con openssl, generado aquí. Nunca valores fijos."""
    folder.mkdir()
    password = secrets.token_urlsafe(32)
    values = {
        "db_password": password,
        "database_url": f"postgresql://kroniam:{password}@db:5432/kroniam",
        "master_key": base64.b64encode(secrets.token_bytes(32)).decode(),
        "secret_key": secrets.token_urlsafe(48),
    }
    for name, value in values.items():
        (folder / name).write_text(value, encoding="utf-8")


@pytest.fixture(scope="module")
def deployment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Deployment]:
    folder = tmp_path_factory.mktemp("produccion")
    for name in ("compose.yaml", "Caddyfile"):
        shutil.copy(PRODUCTION / name, folder / name)
    write_secrets(folder / "secrets")
    found = Deployment(folder, f"kroniam-test-{secrets.token_hex(4)}", free_port(), free_port())
    try:
        found.compose("up", "--detach", "--wait", "--wait-timeout", "240")
        root = folder / "root.crt"
        for _ in range(60):
            copied = found.compose(
                "cp", "proxy:/data/caddy/pki/authorities/local/root.crt", str(root), check=False
            )
            if root.exists():
                break
            time.sleep(1)
        assert root.exists(), copied
        found.authority = ssl.create_default_context(cafile=str(root))
        # Lo que hace la guía tras levantarlo: crear el propietario desde la terminal.
        found.compose(
            "exec", "-T", "kroniam", "sh", "-c", "head -c 24 /dev/urandom | base64 > /tmp/p"
        )
        created = found.compose(
            "exec", "-T", "kroniam", "kroniam", "create-owner",
            "--email", "ana@example.org", "--password-file", "/tmp/p",
        )  # fmt: skip
        assert "Propietario: ana@example.org" in created
        yield found
    finally:
        found.compose("down", "--volumes", "--remove-orphans", check=False)


def test_it_answers_over_tls_with_a_valid_certificate(deployment: Deployment) -> None:
    status, headers, body = deployment.get("/health/ready")

    assert status == 200, body
    assert headers["Strict-Transport-Security"].startswith("max-age=")


def test_kroniam_knows_it_is_behind_https(deployment: Deployment) -> None:
    status, _, body = deployment.get("/.well-known/openid-configuration")
    assert status == 200, body
    metadata = json.loads(body)
    assert metadata["issuer"] == f"https://{DOMAIN}"
    assert metadata["token_endpoint"] == f"https://{DOMAIN}/oauth/token"

    status, headers, body = deployment.get("/login/")
    assert status == 200, body
    # La cookie solo se envía por HTTPS: KronIAM creyó a Caddy, que está en la red de confianza.
    assert "Secure" in headers["Set-Cookie"]


def test_plain_http_goes_to_https(deployment: Deployment) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", deployment.plain, timeout=20)
    connection.request("GET", "/login/", headers={"Host": DOMAIN})
    answer = connection.getresponse()
    answer.read()
    connection.close()

    assert answer.status in {301, 308}
    assert answer.headers["Location"] == f"https://{DOMAIN}/login/"


def test_only_the_proxy_is_published(deployment: Deployment) -> None:
    published = deployment.compose("ps", "--format", "json")
    services = [json.loads(line) for line in published.splitlines() if line.startswith("{")]
    ports = {s["Service"]: [p for p in s["Publishers"] if p["PublishedPort"]] for s in services}

    assert ports["kroniam"] == []
    assert ports["db"] == []
    assert {p["TargetPort"] for p in ports["proxy"]} == {80, 443}


def test_it_runs_on_postgresql_with_the_production_profile(deployment: Deployment) -> None:
    engine = deployment.compose(
        "exec", "-T", "kroniam", "kroniam", "shell", "--command",
        "from django.conf import settings; from django.db import connection; "
        "print(connection.vendor, settings.KRONIAM.profile)",
    )  # fmt: skip
    assert engine.strip().splitlines()[-1] == "postgresql production"
