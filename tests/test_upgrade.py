"""Actualizar con datos desde versiones publicadas y pasar a PostgreSQL, con la imagen."""

import html
import json
import platform
import re
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from containers import IMAGE, POSTGRES, Lab, docker, wait_healthy
from jwcrypto import jwk, jwt
from relying import CALLBACK, REGISTER, VERIFIER, challenge
from running import Browser, free_port
from test_image import HARDENED, PASSWORD, create_owner

# La primera que se publicó, solo para amd64, y la estable que se usa hoy.
FIRST = "blandskron/kroniam:0.3.0.dev1"
STABLE = "blandskron/kroniam:1.0.1"
pytestmark = [
    pytest.mark.skipif(not IMAGE, reason="sin KRONIAM_TEST_IMAGE"),
    pytest.mark.skipif(platform.machine() in {"aarch64", "arm64"}, reason=f"{FIRST} es amd64"),
]


class Arrived(Exception):
    pass


class StopAtTheApplication(urllib.request.HTTPRedirectHandler):
    """La dirección de vuelta no existe: basta con lo que lleva."""

    def redirect_request(self, *args: Any) -> urllib.request.Request | None:
        if args[-1].startswith(CALLBACK):
            raise Arrived(args[-1])
        return super().redirect_request(*args)


def visitor(port: int) -> Browser:
    browser = Browser(port)
    cookies = urllib.request.HTTPCookieProcessor()
    browser.opener = urllib.request.build_opener(cookies, StopAtTheApplication())
    return browser


@dataclass
class Relying:
    """La aplicación: solo sabe el issuer, su ID y su secreto."""

    port: int
    client_id: str = ""
    secret: str = ""

    @property
    def issuer(self) -> str:
        return f"http://localhost:{self.port}"

    def token(self, **form: str) -> dict[str, Any]:
        data = urlencode(form | {"client_id": self.client_id, "client_secret": self.secret})
        url = f"{self.issuer}/oauth/token"
        with urllib.request.urlopen(url, data.encode(), timeout=20) as response:  # noqa: S310
            found: dict[str, Any] = json.load(response)
        return found

    def enter(self, browser: Browser, *, consent: bool) -> dict[str, Any]:
        query = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": CALLBACK,
            "scope": "openid email",
            "code_challenge": challenge(),
            "code_challenge_method": "S256",
        }
        path = f"/oauth/authorize?{urlencode(query)}"
        try:
            page = browser.post(path, decision="allow") if consent else browser.get(path)
        except Arrived as arrived:
            url = str(arrived)
        else:
            link = re.search(r'<a href="([^"]+)">Continuar', page)
            assert link, "debería volver sin preguntar"
            url = html.unescape(link[1])
        answer = parse_qs(urlsplit(url).query)
        assert "code" in answer, answer
        code = answer["code"][0]
        return self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=CALLBACK,
            code_verifier=VERIFIER,
        )

    def claims(self, id_token: str) -> dict[str, Any]:
        """Comprobado con las claves que publica ahora."""
        with urllib.request.urlopen(f"{self.issuer}/oauth/jwks.json", timeout=20) as response:  # noqa: S310
            keys = jwk.JWKSet.from_json(response.read().decode())
        token = jwt.JWT(jwt=id_token, key=keys, check_claims={"iss": self.issuer})
        found: dict[str, Any] = json.loads(token.claims)
        return found


@pytest.mark.parametrize("published", [FIRST, STABLE])
@pytest.mark.parametrize("engine", ["SQLite", "PostgreSQL"])
def test_everything_still_works_after_upgrading(lab: Lab, engine: str, published: str) -> None:
    network, volume = lab.network(), lab.volume()
    database = lab.run(f"--network={network}", "--env=POSTGRES_PASSWORD=x", image=POSTGRES)
    url = f"--env=KRONIAM_DATABASE_URL=postgresql://postgres:x@{database}/postgres"
    app = Relying(free_port())
    options = [
        *HARDENED,
        *(f"--network={network}", f"--volume={volume}:/data"),
        *(f"--publish=127.0.0.1:{app.port}:8000", f"--env=KRONIAM_PUBLIC_URL={app.issuer}"),
    ]
    postgres = [*options, url]

    old = lab.run(*(options if engine == "SQLite" else postgres), image=published)
    wait_healthy(old)
    create_owner(old)
    code = REGISTER.format(origin=app.issuer, callback=CALLBACK)
    registered = docker("exec", old, "kroniam", "shell", "--command", code)
    app.client_id, app.secret = registered.split()[-2:]
    browser = visitor(app.port)
    browser.post("/login/", email="ana@x.org", password=PASSWORD)
    first = app.enter(browser, consent=True)
    before = app.claims(first["id_token"])
    docker("rm", "--force", old)

    new = lab.run(*(options if engine == "SQLite" else postgres))
    wait_healthy(new)
    renewed = still_works(app, browser, first, before)

    if engine == "SQLite":
        docker("rm", "--force", new)
        moved = docker(
            *("run", "--rm", *HARDENED, f"--network={network}", f"--volume={volume}:/data"),
            *(f"--env=KRONIAM_PUBLIC_URL={app.issuer}", url, IMAGE, "database", "from-sqlite"),
        )
        assert "Copiadas y comprobadas" in moved
        other = lab.run(*postgres)
        wait_healthy(other)
        still_works(app, browser, renewed, before)


def still_works(
    app: Relying, browser: Browser, last: dict[str, Any], before: dict[str, Any]
) -> dict[str, Any]:
    # Lo firmado antes se comprueba con lo que se publica ahora.
    assert app.claims(last["id_token"])["sub"] == before["sub"]
    # La sesión, el permiso y el secreto siguen: vuelve sin preguntar.
    again = app.claims(app.enter(browser, consent=False)["id_token"])
    assert (again["sub"], again["email"]) == (before["sub"], before["email"])
    renewed = app.token(grant_type="refresh_token", refresh_token=last["refresh_token"])
    # Y la contraseña, desde otro navegador.
    fresh = visitor(app.port)
    fresh.post("/login/", email="ana@x.org", password=PASSWORD)
    assert app.claims(app.enter(fresh, consent=False)["id_token"])["sub"] == before["sub"]
    return last | renewed
