"""Actualiza la copia versionada del esquema de la API: ``uv run python tests/openapi.py``."""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
COPY = ROOT / "docs/api/openapi-v1.json"


def text() -> str:
    from api.schema import openapi

    return json.dumps(openapi(), ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    import django

    sys.path.append(str(ROOT))
    os.environ["DJANGO_SETTINGS_MODULE"] = "kroniam_test_settings"
    django.setup()
    COPY.parent.mkdir(exist_ok=True)
    COPY.write_text(text(), encoding="utf-8", newline="\n")
