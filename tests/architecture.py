"""Reglas de dependencias entre módulos (docs/05-arquitectura-y-dominio.md)."""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

PACKAGE = "kroniam"

# Módulo -> módulos de KronIAM que puede importar, además de sí mismo.
ALLOWED: dict[str, set[str]] = {
    "core": set(),
    "audit": {"core"},
    "accounts": {"core", "audit"},
    "organizations": {"core", "accounts", "audit"},
    "authorization": {"core", "accounts", "organizations", "audit"},
    "installation": {"core", "audit", "accounts", "organizations", "authorization"},
    "console": {
        "core",
        "audit",
        "accounts",
        "organizations",
        "authorization",
        "installation",
    },
}

# Paquetes externos admitidos. Todo lo demás se rechaza, y con ello los paquetes
# de las referencias (``users``, ``apps``, ``accounts``...).
THIRD_PARTY = {"django", "psycopg"}

REFERENCES = (
    "Auth",
    "auth-1",
    "kronlearn-auth-service",
    "allauth-google-github-django-main",
    "auth-google-django-main",
    "m6-l5-p2-identity-bridge-auth-django-main",
    "oauth2-jwt-django-main",
)


def _dynamic_import(node: ast.Call) -> str | None:
    """Destino de ``import_module("x")``, ``import_string("x")`` o ``__import__("x")``."""
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if name not in {"import_module", "import_string", "__import__"} or not node.args:
        return None
    arg = node.args[0]
    return arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None


def _imports(tree: ast.AST, package: list[str]) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package[: len(package) - node.level + 1]
                base = ".".join([*parent, *([node.module] if node.module else [])])
            if base == PACKAGE:
                # ``from kroniam import accounts`` depende de accounts.
                for alias in node.names:
                    yield node.lineno, f"{base}.{alias.name}"
            else:
                yield node.lineno, base
        elif isinstance(node, ast.Call) and (target := _dynamic_import(node)):
            yield node.lineno, target


def _names_reference(text: str) -> bool:
    parts = text.replace("\\", "/").split("/")
    return any(reference in parts for reference in REFERENCES)


def violations(root: Path) -> list[str]:
    """Infracciones del paquete situado en ``root`` (la carpeta ``kroniam``)."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        # Los archivos de la raíz (settings, urls, cli) componen la aplicación.
        module = relative.parts[0] if len(relative.parts) > 1 else None
        if module is not None and module not in ALLOWED:
            found.append(f"{relative.as_posix()}: módulo sin reglas {module!r}")
            continue

        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for line, target in _imports(tree, [PACKAGE, *relative.parts[:-1]]):
            where = f"{relative.as_posix()}:{line}"
            top, _, rest = target.partition(".")
            if top != PACKAGE:
                if top not in sys.stdlib_module_names | THIRD_PARTY:
                    found.append(f"{where}: paquete no admitido {target!r}")
            elif module is not None and rest:
                other = rest.split(".")[0]
                if other != module and other not in ALLOWED[module]:
                    found.append(f"{where}: {module} no puede importar {target!r}")

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _names_reference(node.value)
            ):
                found.append(f"{relative.as_posix()}:{node.lineno}: nombra una referencia")
    return found
