"""Procesos que comparten la base y las claves de la prueba y arrancan a la vez."""

import os
import subprocess
import sys

from django.conf import settings
from django.db import connection

PREPARE = """
import os, sys
from pathlib import Path
from dataclasses import replace
import django
django.setup()
from django.conf import settings
from django.db import connection
from core.crypto import Key, Keyring
settings.SECRET_KEY = os.environ["TEST_SECRET"]
master = Keyring((Key.decode(os.environ["TEST_MASTER"]),))
settings.KRONIAM_KEYS = replace(settings.KRONIAM_KEYS, master=master)
settings.KRONIAM = replace(settings.KRONIAM, data_dir=Path(os.environ["TEST_DATA_DIR"]))
connection.settings_dict["NAME"] = os.environ["TEST_DB_NAME"]
connection.ensure_connection()
"""
WAIT = """
print("listo", flush=True)
sys.stdin.read(1)
"""


def run_together(imports: str, code: str, count: int) -> list[str]:
    """Ejecuta ``code`` en ``count`` procesos simultáneos y devuelve sus salidas."""
    env = os.environ | {
        "DJANGO_SETTINGS_MODULE": "kroniam_test_settings",
        "PYTHONPATH": os.pathsep.join(sys.path),
        "TEST_SECRET": settings.SECRET_KEY,
        "TEST_MASTER": os.environ["KRONIAM_MASTER_KEY"],
        "TEST_DATA_DIR": str(settings.KRONIAM.data_dir),
        "TEST_DB_NAME": str(connection.settings_dict["NAME"]),
    }
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", PREPARE + imports + WAIT + code],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(count)
    ]
    try:
        for process in processes:
            assert process.stdout
            assert process.stdout.readline().strip() == "listo"
        for process in processes:
            assert process.stdin
            process.stdin.write("x")
            process.stdin.flush()
        return [process.communicate(timeout=90)[0] for process in processes]
    finally:
        for process in processes:
            process.kill()
            process.communicate()
