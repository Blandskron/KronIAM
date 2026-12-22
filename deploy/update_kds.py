"""Rehace la copia de KronDesignSystem desde una versión exacta publicada en npm, sin Node.

Uso: ``python deploy/update_kds.py --version 0.1.0-alpha.1 [--integrity sha512-…]``

Descarga el paquete del registro, comprueba su integridad SHA-512 contra la que publica el
registro y, si se da ``--integrity``, también contra esa. Copia solo los archivos que usa
KronIAM y escribe ``origin.json`` con sus SHA-256, que comprueban las pruebas. La copia no se
edita: lo que falte va en la capa propia ([ADR-18](../docs/06-decisiones.md#adr-18)).
"""

import argparse
import base64
import hashlib
import io
import json
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import quote

PACKAGE = "@blandskron/design-system"
REGISTRY = "https://registry.npmjs.org"
TARGET = Path(__file__).resolve().parent.parent / "core" / "static" / "kds"
# Destino en la copia y origen en el paquete. Nada más entra en la imagen.
FILES = {
    "LICENSE": "package/LICENSE",
    "core.css": "package/dist/core.css",
    "brands/kroniam.css": "package/dist/brands/kroniam.css",
    "assets/inter.woff2": "package/dist/assets/inter.woff2",
    "assets/inter.LICENSE": "package/dist/assets/inter.LICENSE",
    "assets/jetbrains-mono.woff2": "package/dist/assets/jetbrains-mono.woff2",
    "assets/jetbrains-mono.LICENSE": "package/dist/assets/jetbrains-mono.LICENSE",
}


class Refused(Exception):
    """No se toca la copia. El mensaje dice por qué."""


def integrity_of(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


def fetch(url: str) -> bytes:
    if not url.startswith("https://"):
        raise Refused(f"Solo HTTPS: {url}")
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
        return bytes(response.read())


def published(version: str) -> tuple[str, str]:
    """Dirección del paquete e integridad que publica el registro para esa versión."""
    meta = json.loads(fetch(f"{REGISTRY}/{quote(PACKAGE, safe='@')}/{quote(version)}"))
    if meta.get("version") != version:
        raise Refused(f"El registro no tiene la versión exacta {version}.")
    return meta["dist"]["tarball"], meta["dist"]["integrity"]


def copy(tarball: bytes, version: str, integrity: str, target: Path) -> dict[str, str]:
    """Comprueba el paquete y deja en ``target`` solo lo que usa KronIAM."""
    if not integrity.startswith("sha512-") or integrity_of(tarball) != integrity:
        raise Refused("El paquete no coincide con su integridad SHA-512.")
    staging = Path(tempfile.mkdtemp(prefix="kds-"))
    try:
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
            manifest = json.load(_member(archive, "package/package.json"))
            if (manifest.get("name"), manifest.get("version")) != (PACKAGE, version):
                raise Refused("El paquete no es la versión pedida.")
            hashes = {}
            for name, source in sorted(FILES.items()):
                data = _member(archive, source).read()
                (staging / name).parent.mkdir(parents=True, exist_ok=True)
                (staging / name).write_bytes(data)
                hashes[name] = hashlib.sha256(data).hexdigest()
        origin = {"package": PACKAGE, "version": version, "integrity": integrity, "sha256": hashes}
        (staging / "origin.json").write_text(json.dumps(origin, indent=2) + "\n", encoding="ascii")
        # Solo se sustituye la copia cuando todo ha salido bien.
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(staging, target)
        return hashes
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _member(archive: tarfile.TarFile, name: str) -> io.BufferedReader:
    try:
        member = archive.getmember(name)
    except KeyError:
        raise Refused(f"Al paquete le falta {name}.") from None
    extracted = archive.extractfile(member) if member.isfile() else None
    if extracted is None:
        raise Refused(f"{name} no es un archivo.")
    return extracted  # type: ignore[return-value]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", required=True, help="versión exacta, sin rangos")
    parser.add_argument("--integrity", help="sha512-… esperada, si ya se conoce")
    options = parser.parse_args(argv)
    try:
        url, integrity = published(options.version)
        if options.integrity and options.integrity != integrity:
            raise Refused("El registro publica otra integridad que la indicada.")
        before = _hashes(TARGET)
        after = copy(fetch(url), options.version, integrity, TARGET)
    except Refused as reason:
        print(f"{reason} La copia no ha cambiado.", file=sys.stderr)
        return 1
    changed = sorted(
        name for name in after.keys() | before.keys() if after.get(name) != before.get(name)
    )
    print(f"KDS {options.version}: " + (", ".join(changed) if changed else "sin cambios") + ".")
    return 0


def _hashes(target: Path) -> dict[str, str]:
    origin = target / "origin.json"
    if not origin.exists():
        return {}
    return dict(json.loads(origin.read_text(encoding="ascii"))["sha256"])


if __name__ == "__main__":
    sys.exit(main())
