import tomllib
from graphlib import TopologicalSorter
from pathlib import Path

import pytest
from architecture import ALLOWED, packages, violations
from check_dist import PACKAGES

ROOT = Path(__file__).parent.parent


def test_product_respects_the_rules() -> None:
    assert violations(ROOT) == []


def test_every_module_has_rules_and_is_distributed() -> None:
    build = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]
    targets = build["build"]["targets"]

    assert packages(ROOT) == set(ALLOWED) == PACKAGES
    assert set(targets["wheel"]["packages"]) == PACKAGES
    assert set(targets["sdist"]["only-include"]) == PACKAGES


def test_allowed_dependencies_have_no_cycles() -> None:
    tuple(TopologicalSorter(ALLOWED).static_order())


def write(root: Path, file: str, code: str) -> None:
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    (root / file.partition("/")[0] / "__init__.py").touch()
    path.write_text(code, encoding="utf-8")


@pytest.mark.parametrize(
    ("file", "code"),
    [
        ("core/x.py", "import accounts"),
        ("core/x.py", "import accounts.models"),
        ("core/x.py", "from accounts.models import User"),
        ("core/x.py", "from accounts import models"),
        ("core/x.py", "def f():\n    import accounts"),
        ("core/x.py", "import importlib\nimportlib.import_module('accounts.models')"),
        ("core/sub/x.py", "from accounts import models"),
        ("accounts/x.py", "from console import views"),
        ("accounts/x.py", "from config.settings import DEBUG"),
        ("accounts/x.py", "from users.models import Tenant"),
        ("config/settings.py", "import rest_framework_simplejwt"),
        ("unknown/x.py", ""),
    ],
)
def test_forbidden_code_is_detected(tmp_path: Path, file: str, code: str) -> None:
    write(tmp_path, file, code)

    assert len(violations(tmp_path)) == 1


@pytest.mark.parametrize(
    ("file", "code"),
    [
        ("accounts/x.py", "from core import clock"),
        ("accounts/x.py", "from . import models\nfrom .models import User"),
        ("accounts/sub/x.py", "from ..models import User"),
        ("accounts/x.py", "import uuid\nfrom django.db import models"),
        ("config/urls.py", "from console import views"),
    ],
)
def test_permitted_code_is_accepted(tmp_path: Path, file: str, code: str) -> None:
    write(tmp_path, file, code)

    assert violations(tmp_path) == []
