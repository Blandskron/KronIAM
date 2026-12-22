"""Pasa un plan de la suite de conformidad de la OpenID Foundation a KronIAM (T3-11).

KronIAM corre con el Compose de producción, con TLS de la CA local de Caddy, en el dominio
``kroniam.test``. La suite, ya construida en su carpeta, corre con su propio Compose; su
servidor alcanza a Caddy por ese nombre en una red compartida. Nada de esto se publica.

    KRONIAM_TEST_IMAGE=kroniam:<versión> uv run python tests/conformance/run.py \\
        --suite <carpeta de conformance-suite> --out docs/conformidad/<versión>

Pasarla no es estar certificado: la certificación la concede la OpenID Foundation.
"""

import argparse
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent.parent
DOMAIN = "kroniam.test"
ISSUER = f"https://{DOMAIN}"
SUITE = "https://localhost.emobix.co.uk:8443"
ALIAS = "kroniam"
CALLBACK = f"{SUITE}/test/a/{ALIAS}/callback"
PLAN = (
    "oidcc-basic-certification-test-plan"
    "[server_metadata=discovery][client_registration=static_client]"
)
USER = "conformidad@kroniam.test"


def run(*command: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, encoding="utf-8", timeout=900
    )
    if result.returncode != 0:
        raise SystemExit(f"{' '.join(command)}\n{result.stdout}\n{result.stderr}")
    return result.stdout


class KronIAM:
    """El Compose de producción en una carpeta temporal, con secretos generados ahora."""

    def __init__(self, image: str, folder: Path) -> None:
        self.folder, self.project = folder, f"kroniam-conformidad-{secrets.token_hex(3)}"
        for name in ("compose.yaml", "Caddyfile"):
            shutil.copy(ROOT / "deploy/production" / name, folder / name)
        keys = folder / "secrets"
        keys.mkdir()
        password = secrets.token_urlsafe(32)
        for name, value in {
            "db_password": password,
            "database_url": f"postgresql://kroniam:{password}@db:5432/kroniam",
            "master_key": base64.b64encode(secrets.token_bytes(32)).decode(),
            "secret_key": secrets.token_urlsafe(48),
        }.items():
            (keys / name).write_text(value, encoding="utf-8")
        self.env = os.environ | {
            "KRONIAM_IMAGE": image.partition(":")[0],
            "KRONIAM_VERSION": image.partition(":")[2],
            "KRONIAM_DOMAIN": DOMAIN,
            "KRONIAM_TLS": "internal",
            "KRONIAM_HTTP_PORT": "127.0.0.1:0",
            "KRONIAM_HTTPS_PORT": "127.0.0.1:0",
            "KRONIAM_EDGE_SUBNET": f"172.31.{secrets.randbelow(250) + 1}.0/24",
        }

    def compose(self, *arguments: str) -> str:
        return run("docker", "compose", "--project-name", self.project, *arguments,
                   cwd=self.folder, env=self.env)  # fmt: skip

    def kroniam(self, *arguments: str) -> str:
        return self.compose("exec", "-T", "kroniam", *arguments)

    def up(self) -> None:
        self.compose("up", "--detach", "--wait", "--wait-timeout", "240")

    def down(self) -> None:
        subprocess.run(
            ["docker", "compose", "--project-name", self.project, "down", "--volumes"],
            cwd=self.folder, env=self.env, capture_output=True, timeout=300,
        )  # fmt: skip

    def prepare(self) -> dict[str, str]:
        """La persona de prueba y una aplicación con dos clientes web hacia la suite."""
        password = secrets.token_urlsafe(18)
        self.kroniam("sh", "-c", f"umask 077; printf %s '{password}' > /data/conformidad.p")
        self.kroniam("kroniam", "create-owner", "--email", USER, "--password-file",
                     "/data/conformidad.p")  # fmt: skip
        found = {"password": password}
        manifest = [
            'code = "conformidad"',
            'name = "Suite de conformidad"',
        ]
        for name in ("primero", "segundo"):
            value = secrets.token_urlsafe(32)
            found[name] = value
            self.kroniam("sh", "-c", f"umask 077; printf %s '{value}' > /data/{name}.secret")
            manifest += [
                "[[clients]]",
                f'name = "{name}"',
                'kind = "web"',
                f'redirect_uris = ["{CALLBACK}"]',
                f'secret_file = "{name}.secret"',
            ]
        text = "\n".join(manifest) + "\n"
        self.kroniam("sh", "-c", f"cat > /data/conformidad.toml <<'EOF'\n{text}EOF")
        output = self.kroniam("kroniam", "register-application", "/data/conformidad.toml")
        for line in output.splitlines():
            if line.startswith("Cliente "):
                name, _, client_id = line.removeprefix("Cliente ").partition(": client_id ")
                found[f"{name}_id"] = client_id
        self.kroniam("rm", "/data/conformidad.p", "/data/primero.secret", "/data/segundo.secret")
        return found

    def proxy(self) -> str:
        return self.compose("ps", "--quiet", "proxy").strip()


def configuration(found: dict[str, str]) -> dict[str, object]:
    """Lo que la suite necesita: el descubrimiento, dos clientes y cómo entrar y aceptar."""
    login = {
        "task": "Entrar",
        "optional": True,
        "match": f"{ISSUER}/login/*",
        "commands": [
            ["text", "name", "email", USER, "optional"],
            ["text", "name", "password", found["password"], "optional"],
            ["click", "css", "form button"],
        ],
    }
    consent = {
        "task": "Permitir",
        "optional": True,
        "match": f"{ISSUER}/oauth/authorize*",
        "commands": [["click", "css", "button[value=allow]", "optional"]],
    }
    leave = {
        "task": "Continuar",
        "optional": True,
        "match": f"{ISSUER}/oauth/authorize*",
        "commands": [["click", "xpath", "//a[text()='Continuar']", "optional"]],
    }
    done = {
        "task": "Vuelta a la suite",
        "match": "*/test/*/callback*",
        "commands": [["wait", "id", "submission_complete", 10]],
    }
    return {
        "alias": ALIAS,
        "description": "KronIAM",
        "server": {"discoveryUrl": f"{ISSUER}/.well-known/openid-configuration"},
        "client": {"client_id": found["primero_id"], "client_secret": found["primero"]},
        "client2": {"client_id": found["segundo_id"], "client_secret": found["segundo"]},
        "client_secret_post": {
            "client_id": found["primero_id"],
            "client_secret": found["primero"],
        },
        "browser": [
            {"match": f"{ISSUER}/oauth/authorize*", "tasks": [login, consent, leave, done]},
            {"match": f"{ISSUER}/login/*", "tasks": [login, consent, leave, done]},
        ],
    }


def wait_for_suite() -> None:
    import ssl

    unchecked = ssl.create_default_context()
    unchecked.check_hostname = False
    unchecked.verify_mode = ssl.CERT_NONE  # El certificado propio de la suite, en local.
    for _ in range(180):
        try:
            with urllib.request.urlopen(f"{SUITE}/api/runner/available", context=unchecked):  # noqa: S310
                return
        except OSError:
            time.sleep(2)
    raise SystemExit("La suite no respondió")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--keep", action="store_true", help="No bajar nada al terminar")
    options = parser.parse_args()
    image = os.environ.get("KRONIAM_TEST_IMAGE")
    if not image:
        raise SystemExit("Falta KRONIAM_TEST_IMAGE")
    suite = options.suite.resolve()
    options.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as temporary:
        kroniam = KronIAM(image, Path(temporary))
        try:
            kroniam.up()
            found = kroniam.prepare()
            run("docker", "compose", "--project-name", "conformidad", "up", "--detach",
                cwd=suite)  # fmt: skip
            # La suite llega a Caddy por el nombre del dominio.
            network = "conformidad_default"
            subprocess.run(["docker", "network", "disconnect", network, kroniam.proxy()],
                           capture_output=True)  # fmt: skip
            run("docker", "network", "connect", "--alias", DOMAIN, network, kroniam.proxy())
            wait_for_suite()
            config = Path(temporary) / "config.json"
            config.write_text(json.dumps(configuration(found), indent=2), encoding="utf-8")
            result = subprocess.run(
                [
                    "uv", "run", "--no-project", "--with-requirements",
                    str(suite / "scripts/requirements.txt"), "python",
                    str(suite / "scripts/run-test-plan.py"), "--no-parallel",
                    "--export-dir", str(options.out.resolve()), PLAN, config.name,
                ],
                # Relativa: el guion de la suite parte los argumentos por «:», también «C:».
                cwd=config.parent,
                env=os.environ
                | {
                    "CONFORMANCE_SERVER": f"{SUITE}/",
                    "CONFORMANCE_DEV_MODE": "1",
                    # Todas las pruebas, aunque fallen seguidas: el resultado se publica entero.
                    "CONFORMANCE_MAX_CONSECUTIVE_FAILURES": "1000",
                },
                capture_output=True, encoding="utf-8", timeout=7200,
            )  # fmt: skip
            (options.out / "salida.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
            print(result.stdout[-4000:])
            print(result.stderr[-2000:], file=sys.stderr)
            return result.returncode
        finally:
            if not options.keep:
                kroniam.down()
                subprocess.run(["docker", "compose", "--project-name", "conformidad", "down"],
                               cwd=suite, capture_output=True)  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
