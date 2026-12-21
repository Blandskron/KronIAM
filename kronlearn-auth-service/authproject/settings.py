# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Configuración principal de Django para el proyecto `authproject`.

Este archivo centraliza la configuración de:
    - Seguridad (SECRET_KEY, JWT con claves RSA, CORS, CSRF, cookies seguras).
    - Base de datos (PostgreSQL, configurable por variables de entorno).
    - Aplicaciones instaladas y middleware.
    - REST Framework + drf-spectacular (OpenAPI/Swagger).
    - Internacionalización, archivos estáticos y validadores de contraseñas.

Notas:
    - Todas las variables sensibles se cargan desde `.env`.
    - JWT usa firma asimétrica (RS256) con claves en `/keys`.
    - No exponer nunca `SECRET_KEY` ni claves privadas en repositorios.
"""

from pathlib import Path
from datetime import timedelta
import os
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

# Cargar variables de entorno desde .env
load_dotenv(BASE_DIR / ".env")

# Modo debug configurable por .env
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

# Clave secreta desde .env (fail-fast en producción)
SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG or os.getenv("USE_SQLITE") == "1":
        import secrets

        SECRET_KEY = secrets.token_urlsafe(48)
    else:
        raise RuntimeError("SECRET_KEY debe configurarse cuando DEBUG=false")

# Hosts permitidos
ALLOWED_HOSTS = [
    h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]

# Aplicaciones
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "accounts.apps.AccountsConfig",
    "docs",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# DRF
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.ScopedRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "login": os.getenv("THROTTLE_RATE_LOGIN", "20/minute"),
        "register": os.getenv("THROTTLE_RATE_REGISTER", "10/minute"),
        "refresh": os.getenv("THROTTLE_RATE_REFRESH", "60/minute"),
        "password_reset": os.getenv("THROTTLE_RATE_PASSWORD_RESET", "5/minute"),
    },
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

ENABLE_API_DOCS = os.getenv(
    "ENABLE_API_DOCS", "true" if DEBUG else "false"
).lower() in ("1", "true", "yes")

SPECTACULAR_SETTINGS = {
    "TITLE": "Auth API",
    "DESCRIPTION": "API de gestión de usuarios (login, logout, roles y permisos)",
    "VERSION": "1.0.0",
}

# CORS / CSRF
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:4200,http://127.0.0.1:4200",
    ).split(",")
    if o.strip()
]

# Ensure http://localhost (port 80) is allowed in local/dev Docker frontend
if DEBUG or os.getenv("ALLOW_LOCAL_CORS", "false").lower() in ("1", "true", "yes"):
    for _local_origin in ("http://localhost", "http://127.0.0.1"):
        if _local_origin not in CORS_ALLOWED_ORIGINS:
            CORS_ALLOWED_ORIGINS.append(_local_origin)

CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = [
    "accept",
    "accept-encoding",
    "authorization",
    "content-type",
    "dnt",
    "origin",
    "user-agent",
    "x-csrftoken",
    "x-requested-with",
    "x-trace-id",
]
CORS_ALLOW_METHODS = [
    "DELETE",
    "GET",
    "OPTIONS",
    "PATCH",
    "POST",
    "PUT",
]
CSRF_TRUSTED_ORIGINS = CORS_ALLOWED_ORIGINS

# ==============================
# JWT con clave privada/pública RSA
# ==============================
JWT_PRIVATE_KEY_PATH = Path(os.getenv("JWT_PRIVATE_KEY_PATH", str(BASE_DIR / "keys" / "jwt_private.pem")))
JWT_PUBLIC_KEY_PATH = Path(os.getenv("JWT_PUBLIC_KEY_PATH", str(BASE_DIR / "keys" / "jwt_public.pem")))

JWT_PRIVATE_KEY = JWT_PRIVATE_KEY_PATH.read_bytes() if JWT_PRIVATE_KEY_PATH.is_file() else b""
JWT_PUBLIC_KEY = JWT_PUBLIC_KEY_PATH.read_bytes() if JWT_PUBLIC_KEY_PATH.is_file() else b""

if not DEBUG and os.getenv("USE_SQLITE") != "1":
    if not JWT_PRIVATE_KEY or not JWT_PUBLIC_KEY:
        raise RuntimeError(
            "JWT_PRIVATE_KEY_PATH y JWT_PUBLIC_KEY_PATH deben apuntar a claves RSA válidas cuando DEBUG=false"
        )

JWT_ISSUER = os.getenv("JWT_ISSUER", "kronlearn-auth-service")
ACCESS_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_LIFETIME_MINUTES", "15"))
REFRESH_DAYS = int(os.getenv("JWT_REFRESH_TOKEN_LIFETIME_DAYS", "7"))
COOKIE_SECURE = os.getenv("AUTH_COOKIE_SECURE", "True").lower() in ("1", "true", "yes")
COOKIE_SAMESITE = os.getenv("AUTH_COOKIE_SAMESITE", "Lax")

SIMPLE_JWT = {
    "ALGORITHM": "RS256",
    "SIGNING_KEY": JWT_PRIVATE_KEY,
    "VERIFYING_KEY": JWT_PUBLIC_KEY,
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=ACCESS_MINUTES),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=REFRESH_DAYS),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_COOKIE": "access_token",
    "AUTH_COOKIE_REFRESH": "kl_refresh",
    "AUTH_COOKIE_SECURE": COOKIE_SECURE,
    "AUTH_COOKIE_HTTP_ONLY": True,
    "AUTH_COOKIE_SAMESITE": COOKIE_SAMESITE,
    "AUTH_COOKIE_PATH": os.getenv("AUTH_COOKIE_PATH", "/"),
}

ROOT_URLCONF = "authproject.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "authproject.wsgi.application"

# Base de datos
if os.getenv("USE_SQLITE") == "1":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
else:
    _pg_pass = os.getenv("POSTGRES_PASSWORD", "")
    if not _pg_pass and not DEBUG:
        raise RuntimeError("POSTGRES_PASSWORD debe configurarse cuando DEBUG=false")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("POSTGRES_DB", "user_kronlearn_db"),
            "USER": os.getenv("POSTGRES_USER", "postgres"),
            "PASSWORD": _pg_pass or "changeme",
            "HOST": os.getenv("POSTGRES_HOST", "localhost"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        }
    }

# Cabeceras y cookies de seguridad en producción
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SECURE = COOKIE_SECURE
CSRF_COOKIE_SECURE = COOKIE_SECURE
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if not DEBUG and COOKIE_SECURE:
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# Validación de contraseñas
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internacionalización
LANGUAGE_CODE = os.getenv("DJANGO_LANGUAGE_CODE", "es")
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Archivos estáticos
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_ROOT = BASE_DIR / "staticfiles"
