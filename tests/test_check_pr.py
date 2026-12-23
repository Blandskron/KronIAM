"""Las reglas de CONTRIBUTING.md sobre el origen, la rama y el título de un pull request."""

import check_pr
import pytest

GOOD = "fix(oidc): rechazar un code repetido"


@pytest.mark.parametrize(
    ("base", "head", "fork"),
    [
        ("develop", "feature/t6-01-cuentas-servicio", False),
        ("develop", "main", False),
        ("develop", "Mi_Rama", True),
        ("main", "develop", False),
        ("main", "hotfix/42-sesion", False),
    ],
)
def test_the_allowed_paths(base: str, head: str, fork: bool) -> None:
    assert check_pr.problems(base, head, GOOD, fork=fork) == []


@pytest.mark.parametrize(
    ("base", "head", "fork"),
    [
        ("main", "feature/t6-01-cuentas-servicio", False),
        ("main", "develop", True),
        ("main", "hotfix/42-sesion", True),
        ("develop", "hotfix/42-sesion", False),
        ("develop", "develop2", False),
        ("develop", "feature/Buscar_Usuarios", False),
        ("develop", "feature/busqueda", False),
    ],
)
def test_the_refused_paths(base: str, head: str, fork: bool) -> None:
    assert check_pr.problems(base, head, GOOD, fork=fork)


@pytest.mark.parametrize(
    ("title", "valid"),
    [
        ("feat!: retirar la API v1", True),
        ("security: caducar los códigos", True),
        ("Arreglos varios", False),
        ("fix:sin espacio", False),
        ("feature: no es un tipo", False),
    ],
)
def test_the_title(title: str, valid: bool) -> None:
    assert (not check_pr.problems("main", "develop", title, fork=False)) is valid


def test_it_fails_with_the_reason(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in {"BASE": "main", "HEAD": "fix/1-a", "TITLE": GOOD, "FORK": "false"}.items():
        monkeypatch.setenv(f"PR_{name}", value)

    assert check_pr.main() == 1
    assert "develop" in capsys.readouterr().err
