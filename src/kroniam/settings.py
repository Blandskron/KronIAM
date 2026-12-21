"""Ajustes de Django derivados de la configuración validada.

T1-03 aporta ``SECRET_KEY``. Hasta entonces queda sin definir a propósito: lo que
la necesite falla en lugar de usar un valor conocido.
"""

import os

from kroniam.core.config import load
from kroniam.core.logs import logging_config

KRONIAM = load(os.environ)

DEBUG = False
ALLOWED_HOSTS = list(KRONIAM.allowed_hosts)

# Solo llega de un proxy declarado: ProxyHeadersMiddleware borra las demás.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "kroniam.core",
    "kroniam.audit",
    "kroniam.accounts",
    "kroniam.organizations",
    "kroniam.authorization",
    "kroniam.installation",
    "kroniam.console",
]

MIDDLEWARE = [
    "kroniam.core.middleware.ProxyHeadersMiddleware",
    "kroniam.core.middleware.RequestLogMiddleware",
    "kroniam.core.middleware.HostMiddleware",
]

ROOT_URLCONF = "kroniam.urls"
WSGI_APPLICATION = "kroniam.wsgi.application"

DATABASES = {"default": KRONIAM.database}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

# Argon2id con los parámetros de Django, por encima del mínimo de OWASP. Sin
# alternativas: no hay contraseñas antiguas que leer.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 15},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "display_name")},
    },
]

LOGGING = logging_config(KRONIAM.log_level)

LANGUAGE_CODE = "es"
TIME_ZONE = "UTC"
USE_TZ = True
