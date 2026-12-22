"""Aplicación Django de ejemplo que entra con KronIAM por OpenID Connect, con Authlib.

Un solo archivo, sin base de datos: la sesión va en una cookie firmada. Se configura con
variables de entorno:

    KRONIAM_ISSUER       La URL pública de KronIAM, la que abre el navegador.
    KRONIAM_SERVER_URL   Opcional. Por dónde la alcanza este servidor si no es la pública,
                         por ejemplo la dirección interna de una red de Docker.
    CLIENT_ID            El cliente web registrado en KronIAM.
    CLIENT_SECRET        Su secreto.
    APP_URL              La URL de esta aplicación, p. ej. http://localhost:8001.
    SECRET_KEY           La clave de Django de esta aplicación, no la de KronIAM.

    python app.py        Atiende en el puerto de APP_URL.
"""

import os
import sys
from html import escape
from urllib.parse import urlencode, urlsplit

from django.conf import settings

ISSUER = os.environ["KRONIAM_ISSUER"].rstrip("/")
SERVER = os.environ.get("KRONIAM_SERVER_URL", ISSUER).rstrip("/")
APP_URL = os.environ["APP_URL"].rstrip("/")

settings.configure(
    DEBUG=False,
    SECRET_KEY=os.environ["SECRET_KEY"],
    ALLOWED_HOSTS=[urlsplit(APP_URL).hostname],
    ROOT_URLCONF=__name__,
    MIDDLEWARE=["django.contrib.sessions.middleware.SessionMiddleware"],
    SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=APP_URL.startswith("https://"),
    # Lax: la cookie tiene que volver con la redirección desde KronIAM.
    SESSION_COOKIE_SAMESITE="Lax",
    # Los errores, a la consola: sin esto, DEBUG=False los manda solo por correo.
    LOGGING={
        "version": 1,
        "handlers": {"console": {"class": "logging.StreamHandler"}},
        "loggers": {"django": {"handlers": ["console"], "level": "WARNING"}},
    },
)

import django  # noqa: E402

django.setup()

from authlib.integrations.django_client import OAuth  # noqa: E402
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect  # noqa: E402
from django.urls import path  # noqa: E402

oauth = OAuth()
oauth.register(
    "kroniam",
    client_id=os.environ["CLIENT_ID"],
    client_secret=os.environ["CLIENT_SECRET"],
    # El descubrimiento leído por la dirección interna da las rutas de servidor a servidor
    # por esa dirección y deja la de autorización en la pública (ADR-16). Authlib compara el
    # emisor con la URL leída; ``issuer`` le dice cuál esperar, y lo sigue comprobando.
    server_metadata_url=f"{SERVER}/.well-known/openid-configuration",
    issuer=ISSUER,
    client_kwargs={"scope": "openid profile email", "code_challenge_method": "S256"},
)


def page(body: str) -> HttpResponse:
    return HttpResponse(f"<!DOCTYPE html><title>Ejemplo Django</title><main>{body}</main>")


def home(request: HttpRequest) -> HttpResponse:
    user = request.session.get("user")
    if not user:
        return page('<h1>Ejemplo Django</h1><p><a href="/login">Entrar con KronIAM</a></p>')
    name = escape(user.get("name") or user["email"] or user["sub"])
    return page(f'<h1 id="greeting">Hola, {name}</h1><p><a href="/logout">Salir</a></p>')


def login(request: HttpRequest) -> HttpResponse:
    return oauth.kroniam.authorize_redirect(request, f"{APP_URL}/callback")


def callback(request: HttpRequest) -> HttpResponse:
    # Comprueba el estado, el verificador PKCE, el emisor, la audiencia, el nonce y la firma.
    token = oauth.kroniam.authorize_access_token(request)
    claims = token["userinfo"]
    request.session.cycle_key()
    request.session["user"] = {
        "sub": claims["sub"],
        "name": claims.get("name", ""),
        "email": claims.get("email", ""),
    }
    request.session["id_token"] = token["id_token"]
    return HttpResponseRedirect("/")


def logout(request: HttpRequest) -> HttpResponse:
    """Cierra la sesión aquí y pide a KronIAM que cierre la suya (RP-Initiated Logout)."""
    hint = request.session.get("id_token", "")
    request.session.flush()
    end = oauth.kroniam.load_server_metadata()["end_session_endpoint"]
    query = {"post_logout_redirect_uri": f"{APP_URL}/", "client_id": os.environ["CLIENT_ID"]}
    if hint:
        query["id_token_hint"] = hint
    return HttpResponseRedirect(f"{end}?{urlencode(query)}")


urlpatterns = [
    path("", home),
    path("login", login),
    path("callback", callback),
    path("logout", logout),
]

if __name__ == "__main__":
    from django.core.management import execute_from_command_line

    port = urlsplit(APP_URL).port or 80
    address = os.environ.get("LISTEN", "127.0.0.1")
    execute_from_command_line([sys.argv[0], "runserver", f"{address}:{port}", "--noreload"])
