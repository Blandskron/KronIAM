"""Escritura duradera en el volumen: un archivo aparece completo o no aparece."""

import os
import uuid
from pathlib import Path


def create(path: Path, content: str) -> None:
    """Crea ``path`` con permisos 0600. Si ya existe, lo respeta."""
    temporary = _write_temporary(path, content)
    try:
        # A diferencia de renombrar, enlazar falla si el destino existe.
        os.link(temporary, path)
    except FileExistsError:
        return
    finally:
        temporary.unlink()
    _sync(path.parent)


def replace(path: Path, content: str) -> None:
    """Crea o sustituye ``path`` con permisos 0600."""
    temporary = _write_temporary(path, content)
    try:
        temporary.replace(path)
    except OSError:
        temporary.unlink()
        raise
    _sync(path.parent)


def link(source: Path, target: Path) -> None:
    """Coloca en ``target`` un archivo ya escrito del mismo volumen. Falla si existe."""
    os.link(source, target)
    _sync(target.parent)


def _write_temporary(path: Path, content: str) -> Path:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as file:
            file.write(content + "\n")
            file.flush()
            os.fsync(file.fileno())
    except OSError:
        temporary.unlink()
        raise
    return temporary


def _sync(folder: Path) -> None:
    if os.name == "posix":
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
