"""El Compose de producción, con TLS de verdad: Caddy con su CA local en vez de Let's Encrypt.

Necesita Docker y ``KRONIAM_TEST_IMAGE``. Se conecta a ``127.0.0.1`` pero presenta el nombre
del dominio, como haría un navegador, y valida el certificado con la CA de Caddy.
"""

import base64
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from containers import IMAGE

ROOT = Path(__file__).parent.parent
PRODUCTION = ROOT / "deploy/production"
FRONT = ROOT / "examples/propio"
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
    settings: dict[str, str] = field(default_factory=dict)

    def compose(self, *arguments: str, check: bool = True) -> str:
        environment = os.environ | {
            "KRONIAM_IMAGE": IMAGE.partition(":")[0],
            "KRONIAM_VERSION": IMAGE.partition(":")[2],
            "KRONIAM_DOMAIN": DOMAIN,
            "KRONIAM_TLS": "internal",
            "KRONIAM_HTTP_PORT": f"127.0.0.1:{self.plain}",
            "KRONIAM_HTTPS_PORT": f"127.0.0.1:{self.https}",
            "KRONIAM_EDGE_SUBNET": self.subnet,
            **self.settings,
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
        return self.call("GET", path)

    def call(
        self, method: str, path: str, body: Any = None, **headers: str
    ) -> tuple[int, http.client.HTTPMessage, str]:
        assert self.authority
        connection = ToDomain(DOMAIN, self.https, context=self.authority, timeout=20)
        sent = None if body is None else json.dumps(body)
        try:
            connection.request(method, path, sent, {"Host": DOMAIN, **headers})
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
    assert headers.get_all("Strict-Transport-Security") == ["max-age=31536000"]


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


def test_it_is_administered_only_from_your_network(deployment: Deployment) -> None:
    private = ("/console/", "/django-admin/", "/api/v1/auth/", "/api/docs/", "/%63onsole/")
    assert [deployment.get(path)[0] for path in private] == [302, 302, 200, 200, 302]

    deployment.settings["KRONIAM_ADMIN_FROM"] = "203.0.113.0/24 2001:db8::/32"
    deployment.compose("up", "--detach", "--wait")
    try:
        assert {deployment.get(path)[0] for path in private} == {404}
        # Lo que usan las personas y las aplicaciones sigue igual.
        for path in ("/", "/login/", "/.well-known/openid-configuration", "/oauth/jwks.json"):
            assert deployment.get(path)[0] == 200, path
    finally:
        del deployment.settings["KRONIAM_ADMIN_FROM"]


def test_your_own_front_over_tls(deployment: Deployment) -> None:
    """Lo que cambia la guía del front: dos líneas de su ``Caddyfile`` y un volumen."""
    guide = (ROOT / "docs/guias/front.md").read_text(encoding="utf-8")
    site, override = (
        re.search(rf"^```{kind}\n(.*?)^```", guide, re.MULTILINE | re.DOTALL)
        for kind in ("caddyfile", "yaml")
    )
    assert site
    assert override
    served = (FRONT / "Caddyfile").read_text(encoding="utf-8")
    assert served.count(":8080 {\n") == 1
    changed = served.replace(":8080 {\n", site[1])
    (deployment.folder / "Caddyfile").write_text(changed, encoding="utf-8", newline="\n")
    (deployment.folder / "compose.override.yaml").write_text(override[1], encoding="utf-8")
    shutil.copytree(FRONT / "web", deployment.folder / "web")
    deployment.compose("up", "--detach", "--wait", "--force-recreate", "proxy")

    # Todo lo que no es la API es la página, también donde estaba la consola.
    for path in ("/", "/console/", "/recover/x/"):
        status, headers, body = deployment.get(path)
        assert (status, "<title>Mi front</title>" in body) == (200, True), path
        assert headers.get_all("Strict-Transport-Security") == ["max-age=31536000"]
    status, headers, body = deployment.get("/api/v1/auth/")
    assert (status, json.loads(body)["status"]) == (200, "anonymous")
    assert headers.get_all("Strict-Transport-Security") == ["max-age=31536000"]

    password = deployment.compose("exec", "-T", "kroniam", "cat", "/tmp/p").strip()
    status, headers, body = deployment.call(
        *("POST", "/api/v1/auth/login/", {"email": "ana@example.org", "password": password}),
        **{
            "Content-Type": "application/json",
            "Origin": f"https://{DOMAIN}",
            "Cookie": headers["Set-Cookie"].partition(";")[0],
            "X-CSRFToken": json.loads(body)["csrf_token"],
        },
    )
    assert (status, json.loads(body)["status"]) == (200, "authenticated"), body
    session = next(c for c in headers.get_all("Set-Cookie") or [] if "_session=" in c)
    assert session.startswith("__Host-kroniam_session=")
    assert {"HttpOnly", "Secure", "SameSite=Lax"} <= {one.strip() for one in session.split(";")}
    status, _, body = deployment.call("GET", "/api/v1/me/", Cookie=session.partition(";")[0])
    assert (status, json.loads(body)["email"]) == (200, "ana@example.org")
