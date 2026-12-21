# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""Helper centralizado para emitir, leer y limpiar la cookie HttpOnly del refresh token.

El refresh token nunca viaja en el cuerpo de las respuestas: solo existe en esta cookie (``AUTH_COOKIE_PATH``
permite acotarla a la ruta pública del servicio). El access token es corto y vive en la memoria del cliente.
"""

from datetime import timedelta

from django.conf import settings

# Versiones anteriores emitían "refresh_token" en "/". Si conviviera con la nueva, el navegador enviaría ambas
# y Django se quedaría con la vieja; por eso la nueva cookie usa otro nombre y la heredada se expira siempre.
LEGACY_REFRESH_COOKIE = "refresh_token"
LEGACY_COOKIE_PATH = "/"


def get_cookie_settings() -> dict:
    """Resuelve los parámetros de cookies desde settings.SIMPLE_JWT."""
    jwt_cfg = getattr(settings, "SIMPLE_JWT", {})
    refresh_lifetime = jwt_cfg.get("REFRESH_TOKEN_LIFETIME", timedelta(days=7))
    access_lifetime = jwt_cfg.get("ACCESS_TOKEN_LIFETIME", timedelta(minutes=15))
    return {
        "access_name": jwt_cfg.get("AUTH_COOKIE", "access_token"),
        "refresh_name": jwt_cfg.get("AUTH_COOKIE_REFRESH", "kl_refresh"),
        "secure": jwt_cfg.get("AUTH_COOKIE_SECURE", not settings.DEBUG),
        "httponly": jwt_cfg.get("AUTH_COOKIE_HTTP_ONLY", True),
        "samesite": jwt_cfg.get("AUTH_COOKIE_SAMESITE", "Lax"),
        # Ruta pública del servicio vista por el navegador (detrás de nginx es /api/auth/); "/" por defecto.
        "path": jwt_cfg.get("AUTH_COOKIE_PATH", "/"),
        "access_max_age": int(access_lifetime.total_seconds()),
        "refresh_max_age": int(refresh_lifetime.total_seconds()),
    }


def set_auth_cookies(response, *, refresh_token: str | None = None) -> None:
    """Configura la cookie HttpOnly del refresh token con atributos consistentes."""
    cfg = get_cookie_settings()
    if refresh_token:
        response.set_cookie(
            key=cfg["refresh_name"],
            value=refresh_token,
            max_age=cfg["refresh_max_age"],
            path=cfg["path"],
            httponly=cfg["httponly"],
            secure=cfg["secure"],
            samesite=cfg["samesite"],
        )
    _expire_legacy(response, cfg)


def _expire_legacy(response, cfg: dict) -> None:
    if cfg["refresh_name"] != LEGACY_REFRESH_COOKIE:
        response.delete_cookie(LEGACY_REFRESH_COOKIE, path=LEGACY_COOKIE_PATH, samesite=cfg["samesite"])


def read_refresh_cookie(request) -> str | None:
    """Refresh token de la cookie HttpOnly (único origen aceptado)."""
    return request.COOKIES.get(get_cookie_settings()["refresh_name"]) or None


def clear_auth_cookies(response) -> None:
    """Elimina la cookie de refresh, la heredada y la de access que emitían versiones anteriores."""
    cfg = get_cookie_settings()
    response.delete_cookie(cfg["refresh_name"], path=cfg["path"], samesite=cfg["samesite"])
    _expire_legacy(response, cfg)
    response.delete_cookie(cfg["access_name"], path=LEGACY_COOKIE_PATH, samesite=cfg["samesite"])
