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

# django.contrib.auth no se instala hasta que T1-04 defina el usuario propio:
# migrar antes crearía las tablas de auth.User.
INSTALLED_APPS = [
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

LOGGING = logging_config(KRONIAM.log_level)

LANGUAGE_CODE = "es"
TIME_ZONE = "UTC"
USE_TZ = True
