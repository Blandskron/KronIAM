"""API de ejemplo con FastAPI: acepta solo tokens de KronIAM emitidos para su recurso.

Pregunta a KronIAM por cada token (introspección, RFC 7662) con las credenciales de un cliente
de tipo API de la misma aplicación. KronIAM responde ``active: false`` a un token pedido para
otra aplicación. La API compara además la audiencia: así, unas credenciales de otra aplicación
puestas aquí por error no le hacen aceptar los tokens de aquella. Variables de entorno:

    KRONIAM_SERVER_URL   Por dónde alcanza esta API a KronIAM: la pública o la interna.
    CLIENT_ID            El cliente de tipo API.
    CLIENT_SECRET        Su secreto.
    RESOURCE             El identificador de recurso de la aplicación, tal como se registró.
    ALLOWED_ORIGINS      Opcional. Orígenes de los frontends que la llaman, separados por espacios.

    uvicorn api:app --port 8002
"""

import hashlib
import os
import time
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

SERVER = os.environ["KRONIAM_SERVER_URL"].rstrip("/")
CREDENTIALS = (os.environ["CLIENT_ID"], os.environ["CLIENT_SECRET"])
RESOURCE = os.environ["RESOURCE"]
# El contrato de KronIAM permite guardar una respuesta 60 s como mucho, y nunca más allá de exp.
CACHE_SECONDS = 60

app = FastAPI(title="API de ejemplo")
if origins := os.environ.get("ALLOWED_ORIGINS", "").split():
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET"],
        allow_headers=["Authorization"],
    )

bearer = HTTPBearer(auto_error=False)
_answers: dict[str, tuple[float, dict[str, Any]]] = {}
_endpoint: str | None = None


def introspection_endpoint() -> str:
    global _endpoint
    if _endpoint is None:
        metadata = httpx.get(f"{SERVER}/.well-known/openid-configuration", timeout=10).json()
        _endpoint = metadata["introspection_endpoint"]
    return _endpoint


def introspect(token: str) -> dict[str, Any]:
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    if (kept := _answers.get(key)) and kept[0] > now:
        return kept[1]
    answer = httpx.post(
        introspection_endpoint(), data={"token": token}, auth=CREDENTIALS, timeout=10
    )
    answer.raise_for_status()
    data: dict[str, Any] = answer.json()
    if data.get("active"):
        _answers[key] = (min(now + CACHE_SECONDS, data["exp"]), data)
    return data


def caller(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict[str, Any]:
    challenge = {"WWW-Authenticate": 'Bearer error="invalid_token"'}
    if credentials is None:
        raise HTTPException(401, "Falta el token.", headers={"WWW-Authenticate": "Bearer"})
    data = introspect(credentials.credentials)
    if not data.get("active") or RESOURCE not in data.get("aud", []):
        raise HTTPException(401, "Token no válido para esta API.", headers=challenge)
    return data


@app.get("/me")
def me(token: Annotated[dict[str, Any], Depends(caller)]) -> dict[str, Any]:
    """Lo que la API sabe de quien llama: nunca su correo, solo su identificador y sus roles."""
    return {
        "sub": token["sub"],
        "organization": token.get("organization"),
        "roles": token.get("roles", []),
    }
