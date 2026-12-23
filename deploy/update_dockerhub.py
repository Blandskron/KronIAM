"""Pone en Docker Hub la descripción y la ficha de ``docs/dockerhub.md``.

Uso: ``python deploy/update_dockerhub.py [--repository blandskron/kroniam] [--check]``

Lee ``DOCKERHUB_USERNAME`` y ``DOCKERHUB_TOKEN``, un token personal de Docker Hub que permita leer,
escribir y borrar: es lo que exige para cambiar la ficha. ``--check`` solo comprueba los límites,
sin red ni token. Lo ejecuta el flujo ``dockerhub.yml``.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

PAGE = Path(__file__).resolve().parent.parent / "docs" / "dockerhub.md"
SUMMARY = (
    "Open-source, self-hosted IAM for apps, microservices and AI agents. "
    "Auth, RBAC and multi-tenancy."
)
API = "https://hub.docker.com/v2"
# En bytes, los de Docker Hub.
SUMMARY_LIMIT, PAGE_LIMIT = 100, 25_000

type Send = Callable[[str, str, dict[str, str], str], dict[str, Any]]


class Refused(Exception):
    """No se ha cambiado nada. El mensaje dice por qué, sin el token."""


def send(method: str, url: str, body: dict[str, str], token: str) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(  # noqa: S310
        url, json.dumps(body).encode(), headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            found: dict[str, Any] = json.load(response)
            return found
    except urllib.error.HTTPError as error:
        raise Refused(f"Docker Hub respondió {error.code} a {method} {url}.") from None
    except urllib.error.URLError as error:
        raise Refused(f"No se pudo llegar a Docker Hub: {error.reason}.") from None


def read() -> str:
    page = PAGE.read_text(encoding="utf-8")
    for name, text, limit in (("descripción", SUMMARY, SUMMARY_LIMIT), ("ficha", page, PAGE_LIMIT)):
        if (size := len(text.encode())) > limit:
            raise Refused(f"La {name} ocupa {size} bytes y Docker Hub admite {limit}.")
    return page


def main(argv: list[str] | None = None, call: Send = send) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repository", default="blandskron/kroniam")
    parser.add_argument("--check", action="store_true", help="Solo comprueba los límites.")
    args = parser.parse_args(argv)
    try:
        page = read()
        if args.check:
            print("La descripción y la ficha caben en Docker Hub.")
            return 0
        user, secret = (os.environ.get(f"DOCKERHUB_{name}", "") for name in ("USERNAME", "TOKEN"))
        if not user or not secret:
            raise Refused("Faltan DOCKERHUB_USERNAME y DOCKERHUB_TOKEN.")
        signed = call("POST", f"{API}/auth/token", {"identifier": user, "secret": secret}, "")
        body = {"description": SUMMARY, "full_description": page}
        call("PATCH", f"{API}/repositories/{args.repository}/", body, signed["access_token"])
    except Refused as reason:
        print(reason, file=sys.stderr)
        return 1
    print(f"Ficha actualizada: https://hub.docker.com/r/{args.repository}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
