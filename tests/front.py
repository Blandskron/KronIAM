"""Un front propio: habla solo con la API, como un navegador en el mismo origen.

Cada respuesta se compara con el esquema, así que ninguna prueba deja pasar una diferencia
entre lo que se documenta y lo que hay.
"""

import json
import re
from functools import cache
from typing import Any

from django.test import Client
from django.urls import resolve
from jsonschema import Draft202012Validator, FormatChecker

from accounts.models import User
from api.schema import openapi

API = "/api/v1/"


class Front:
    def __init__(self, user: User | None = None, **extra: Any) -> None:
        self.http = Client(enforce_csrf_checks=True, **extra)
        self.token = ""
        if user is not None:
            self.http.force_login(user)

    def get(self, path: str, *, status: int = 200) -> Any:
        return self.call("get", path, status=status)

    def post(self, path: str, body: Any = None, *, status: int = 200) -> Any:
        return self.call("post", path, body, status=status)

    def put(self, path: str, body: Any = None, *, status: int = 204) -> Any:
        return self.call("put", path, body, status=status)

    def patch(self, path: str, body: Any = None, *, status: int = 200) -> Any:
        return self.call("patch", path, body, status=status)

    def delete(self, path: str, *, status: int = 204) -> Any:
        return self.call("delete", path, status=status)

    def refused(self, method: str, path: str, body: Any = None, *, status: int) -> str:
        """El código con el que responde a lo que no se puede."""
        return str(self.call(method, path, body, status=status)["code"])

    def headers(self, *, reads: bool = False) -> dict[str, str]:
        if reads:
            return {}
        if not self.token:
            self.get("auth/")
        return {"X-CSRFToken": self.token}

    def call(self, method: str, path: str, body: Any = None, *, status: int) -> Any:
        url = path if path.startswith("/") else API + path
        if method == "get":
            response = self.http.get(url, headers=self.headers(reads=True))
        else:
            data = {} if body is None else {"data": json.dumps(body)}
            response = getattr(self.http, method)(
                url, content_type="application/json", headers=self.headers(), **data
            )
        assert response.status_code == status, (method, url, response.status_code, response.content)
        found = conforms(method, url, response)
        if isinstance(found, dict) and "csrf_token" in found:
            self.token = found["csrf_token"]
        return found


class Agent(Front):
    """Un servicio o un agente: lo mismo con su token, sin cookies ni CSRF."""

    def __init__(self, token: str, **extra: Any) -> None:
        super().__init__(**extra)
        self.bearer = {"Authorization": f"Bearer {token}"}
        # Las operaciones que ha llamado, como están en ``test_contract.OPERATIONS``.
        self.called: set[tuple[str, str]] = set()

    def headers(self, *, reads: bool = False) -> dict[str, str]:
        return self.bearer

    def call(self, method: str, path: str, body: Any = None, *, status: int) -> Any:
        route = resolve((path if path.startswith("/") else API + path).split("?")[0]).route
        self.called.add(("/" + route, method))
        return super().call(method, path, body, status=status)


def conforms(method: str, url: str, response: Any) -> Any:
    """Comprueba la respuesta contra el esquema y la devuelve."""
    documented = _documented(method, url)["responses"].get(str(response.status_code))
    assert documented, f"{method} {url} no documenta {response.status_code}: {response.content}"
    if not response.content:
        assert "content" not in documented, f"{method} {url} documenta un cuerpo que no llega"
        return None
    assert "content" in documented, f"{method} {url} no documenta este cuerpo: {response.content}"
    ((kind, media),) = documented["content"].items()
    assert response["Content-Type"].startswith(kind), (method, url, response["Content-Type"])
    if kind == "text/html":
        return None
    body = json.loads(response.content)
    root = {**media["schema"], "components": _components()}
    errors = Draft202012Validator(root, format_checker=FormatChecker()).iter_errors(body)
    # Sin el esquema entero, que no deja ver qué falla.
    found = [f"{'/'.join(map(str, error.absolute_path))}: {error.message}" for error in errors]
    assert not found, f"{method} {url} no responde lo que documenta: {found}"
    return body


def _documented(method: str, url: str) -> Any:
    path = url.split("?", maxsplit=1)[0]
    route = re.sub(r"<\w+:(\w+)>", r"{\1}", "/" + resolve(path).route)
    return openapi()["paths"][route][method]


@cache
def _components() -> Any:
    return _closed(openapi()["components"])


def _closed(node: Any) -> Any:
    """El esquema sin admitir campos que no enumera."""
    if isinstance(node, list):
        return [_closed(item) for item in node]
    if not isinstance(node, dict):
        return node
    extra = {"additionalProperties": False} if isinstance(node.get("properties"), dict) else {}
    return extra | {key: _closed(value) for key, value in node.items()}
