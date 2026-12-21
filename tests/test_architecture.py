from graphlib import TopologicalSorter
from pathlib import Path

import pytest
from architecture import ALLOWED, violations

import kroniam

ROOT = Path(kroniam.__file__).parent


def test_product_respects_the_rules() -> None:
    assert violations(ROOT) == []


def test_every_module_has_rules() -> None:
    assert {path.parent.name for path in ROOT.glob("*/__init__.py")} == set(ALLOWED)


def test_allowed_dependencies_have_no_cycles() -> None:
    tuple(TopologicalSorter(ALLOWED).static_order())


@pytest.mark.parametrize(
    ("file", "code"),
    [
        ("core/x.py", "import kroniam.accounts"),
        ("core/x.py", "from kroniam.accounts import models"),
        ("core/x.py", "from kroniam import accounts"),
        ("core/x.py", "from ..accounts import models"),
        ("core/x.py", "from .. import accounts"),
        ("core/x.py", "def f():\n    import kroniam.accounts"),
        ("core/x.py", "import importlib\nimportlib.import_module('kroniam.accounts')"),
        ("core/sub/x.py", "from ...accounts import models"),
        ("accounts/x.py", "from kroniam.console import views"),
        ("accounts/x.py", "from kroniam.settings import DEBUG"),
        ("accounts/x.py", "from users.models import Tenant"),
        ("accounts/x.py", "from Auth.users import models"),
        ("settings.py", "import rest_framework_simplejwt"),
        ("settings.py", "KEYS = '../auth-1/keys'"),
        ("unknown/x.py", ""),
    ],
)
def test_forbidden_code_is_detected(tmp_path: Path, file: str, code: str) -> None:
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")

    assert len(violations(tmp_path)) == 1


@pytest.mark.parametrize(
    ("file", "code"),
    [
        ("accounts/x.py", "import kroniam\nfrom kroniam.core import clock"),
        ("accounts/x.py", "from . import models\nfrom ..audit import services"),
        ("accounts/x.py", "import uuid\nfrom django.db import models"),
        ("urls.py", "from kroniam.console import views"),
    ],
)
def test_permitted_code_is_accepted(tmp_path: Path, file: str, code: str) -> None:
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")

    assert violations(tmp_path) == []
