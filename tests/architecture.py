"""Reglas de dependencias entre módulos (docs/05-arquitectura-y-dominio.md)."""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

# Módulo -> módulos de KronIAM que puede importar, además de sí mismo.
ALLOWED: dict[str, set[str]] = {
    "core": set(),
    "audit": {"core"},
    "capabilities": {"core", "audit"},
    "accounts": {"core", "audit", "capabilities"},
    "organizations": {"core", "accounts", "audit"},
    "authorization": {"core", "accounts", "organizations", "audit"},
    "api": {"core", "accounts", "audit", "organizations", "authorization", "applications"}
    | {"capabilities", "oidc", "installation", "email_access", "social_access", "passkeys"}
    | {"invitations", "account_portal"},
    "installation": {"core", "audit", "accounts", "organizations", "authorization"}
    | {"applications", "capabilities"},
    "applications": {"core", "audit", "accounts", "organizations", "authorization"},
    "oidc": {"core", "audit", "accounts", "organizations", "authorization", "applications"}
    | {"installation", "capabilities"},
    "account_portal": {"core", "audit", "accounts", "organizations", "authorization"}
    | {"applications", "capabilities", "oidc", "email_access", "social_access", "passkeys"},
    "email_access": {"core", "audit", "capabilities", "accounts", "organizations", "installation"},
    "social_access": {"core", "audit", "capabilities", "accounts", "authorization"}
    | {"installation", "email_access"},
    "passkeys": {"core", "audit", "capabilities", "accounts", "authorization"}
    | {"installation", "email_access"},
    "importing": {"core", "audit", "accounts", "organizations", "authorization"}
    | {"installation", "social_access"},
    "invitations": {"core", "audit", "capabilities", "accounts", "organizations"}
    | {"authorization", "installation", "email_access"},
    "console": {"core", "audit", "accounts", "organizations", "authorization", "installation"}
    | {"applications", "capabilities", "oidc", "invitations"},
}
# Compone la aplicación: puede importar todo y ningún módulo puede importarlo.
ALLOWED["config"] = set(ALLOWED)

# Paquetes externos admitidos. Todo lo demás se rechaza.
THIRD_PARTY = {
    *("cryptography", "django", "drf_spectacular", "jwcrypto", "oauth2_provider", "oauthlib"),
    *("allauth", "fido2", "psycopg", "qrcode", "requests", "rest_framework", "urllib3"),
}


def packages(root: Path) -> set[str]:
    """Paquetes de Python situados directamente en ``root``."""
    return {path.parent.name for path in root.glob("[!.]*/__init__.py")}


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
            yield node.lineno, base
        elif isinstance(node, ast.Call) and (target := _dynamic_import(node)):
            yield node.lineno, target


def violations(root: Path) -> list[str]:
    """Infracciones de los módulos situados en ``root``, la raíz del repositorio."""
    found: list[str] = []
    for module in sorted(packages(root)):
        if module not in ALLOWED:
            found.append(f"{module}: módulo sin reglas")
            continue
        for path in sorted((root / module).rglob("*.py")):
            relative = path.relative_to(root)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for line, target in _imports(tree, [*relative.parts[:-1]]):
                where = f"{relative.as_posix()}:{line}"
                top = target.partition(".")[0]
                if top in ALLOWED:
                    if top != module and top not in ALLOWED[module]:
                        found.append(f"{where}: {module} no puede importar {target!r}")
                elif top not in sys.stdlib_module_names | THIRD_PARTY:
                    found.append(f"{where}: paquete no admitido {target!r}")
    return found
