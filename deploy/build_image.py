"""Construye la imagen local ``kroniam:<versión>``. No publica nada.

Uso: ``python deploy/build_image.py``
"""

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent


def reference() -> str:
    """Etiqueta que corresponde a la versión del paquete."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return f"kroniam:{project['version']}"


def main() -> int:
    tag = reference()
    # ``--load``: algunos constructores dejan el resultado solo en su caché.
    command = ["docker", "build", "--load", "--provenance=false", "--tag", tag]
    command += ["--build-arg", f"VERSION={tag.partition(':')[2]}", str(ROOT)]
    result = subprocess.run(command)
    if result.returncode == 0:
        print(tag)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
