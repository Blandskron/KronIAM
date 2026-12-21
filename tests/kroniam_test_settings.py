"""Configuración de la suite. ``KRONIAM_TEST_DB`` elige ``sqlite`` o ``postgresql``."""

import os
import secrets

from kroniam.settings import *  # noqa: F403

SECRET_KEY = secrets.token_urlsafe(50)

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
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
else:
    raise ValueError(f"KRONIAM_TEST_DB no admite {TEST_DB!r}")
