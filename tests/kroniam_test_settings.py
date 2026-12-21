"""Configuración de la suite. ``KRONIAM_TEST_DB`` elige ``sqlite`` o ``postgresql``."""

import atexit
import os
import secrets
import shutil
import tempfile

from core.crypto import Key

# Directorio y claves de usar y tirar: la suite nunca toca una instalación real.
_data = tempfile.mkdtemp(prefix="kroniam-test-")
atexit.register(shutil.rmtree, _data, ignore_errors=True)
for _name in [name for name in os.environ if name.startswith("KRONIAM_")]:
    if not _name.startswith("KRONIAM_TEST_"):
        del os.environ[_name]
os.environ["KRONIAM_DATA_DIR"] = _data
os.environ["KRONIAM_MASTER_KEY"] = Key.generate().encode()
os.environ["KRONIAM_SECRET_KEY"] = secrets.token_urlsafe(64)

from config.settings import *  # noqa: E402, F403

TEST_DB = os.environ.get("KRONIAM_TEST_DB", "sqlite")

if TEST_DB == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": os.environ.get("PGHOST", "127.0.0.1"),
            "PORT": os.environ.get("PGPORT", "5432"),
            "NAME": os.environ.get("PGDATABASE", "postgres"),
            "USER": os.environ.get("PGUSER", "postgres"),
            "PASSWORD": os.environ.get("PGPASSWORD", ""),
        }
    }
elif TEST_DB == "sqlite":
    # La configuración del producto sobre un archivo: en memoria no hay WAL ni bloqueos reales.
    DATABASES = {
        "default": KRONIAM.database | {"TEST": {"NAME": os.path.join(_data, "test.sqlite3")}}  # noqa: F405
    }
else:
    raise ValueError(f"KRONIAM_TEST_DB no admite {TEST_DB!r}")
