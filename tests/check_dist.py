"""Comprueba que los paquetes construidos solo contienen el producto.

Uso: ``python tests/check_dist.py dist``
"""

import sys
import tarfile
import zipfile
from pathlib import Path

PACKAGES = {
    "account_portal",
    "accounts",
    "api",
    "applications",
    "audit",
    "authorization",
    "capabilities",
    "email_access",
    "config",
    "console",
    "core",
    "installation",
    "oidc",
    "organizations",
    "social_access",
    "passkeys",
    "importing",
    "invitations",
}
ASSETS = {
    "static": (".css", ".js", ".woff2", ".webp", "LICENSE", "NOTICE", "origin.json"),
    "templates": (".html",),
}
SDIST_METADATA = {"PKG-INFO", "pyproject.toml", ".gitignore", "README.md", "LICENSE", "NOTICE"}


def _is_product(name: str) -> bool:
    parts = name.split("/")
    if parts[0] not in PACKAGES:
        return False
    if len(parts) > 2 and parts[1] in ASSETS:
        return name.endswith(ASSETS[parts[1]])
    return name.endswith(".py")


def unexpected(archive: Path) -> list[str]:
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as wheel:
            names = wheel.namelist()
        return [n for n in names if not _is_product(n) and ".dist-info/" not in n]
    with tarfile.open(archive) as sdist:
        names = [m.name.partition("/")[2] for m in sdist.getmembers() if not m.isdir()]
    return [n for n in names if not _is_product(n) and n not in SDIST_METADATA]


def main(folder: Path) -> int:
    archives = [*folder.glob("*.whl"), *folder.glob("*.tar.gz")]
    if len(archives) != 2:
        print(f"Se esperaban un wheel y un sdist en {folder}; hay {len(archives)}")
        return 1
    bad = [f"{a.name}: {name}" for a in archives for name in unexpected(a)]
    print("\n".join(bad) or "Solo contienen el producto")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
