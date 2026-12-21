"""Configuración mínima del esqueleto.

T1-02 la sustituye por configuración validada y T1-03 aporta la clave de Django.
Hasta entonces ``SECRET_KEY`` y ``ALLOWED_HOSTS`` quedan sin definir a propósito:
el servicio no puede atender peticiones con valores inseguros.
"""

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("KRONIAM_DATA_DIR", "/data"))

DEBUG = False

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

ROOT_URLCONF = "kroniam.urls"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "kroniam.sqlite3",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "es"
TIME_ZONE = "UTC"
USE_TZ = True
