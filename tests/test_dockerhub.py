"""La ficha de Docker Hub, sin red: dice lo mismo que las guías y no enseña el token."""

import re
from pathlib import Path
from typing import Any

import pytest
import update_dockerhub

ROOT = Path(__file__).parent.parent
TOKEN = "centinela-91bc"


@pytest.fixture
def signed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKERHUB_USERNAME", "ana")
    monkeypatch.setenv("DOCKERHUB_TOKEN", TOKEN)


def test_it_fits_and_needs_no_token_to_know(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKERHUB_TOKEN", raising=False)

    assert update_dockerhub.main(["--check"], call=lambda *_: pytest.fail("sin red")) == 0
    assert update_dockerhub.main([], call=lambda *_: pytest.fail("sin red")) == 1


def test_the_page_stands_on_its_own() -> None:
    page = update_dockerhub.read()
    # Docker Hub no resuelve enlaces relativos.
    assert re.findall(r"\]\((?!https://)[^)]*\)", page) == []
    example = re.search(r"```yaml\n(services:.*?)```", page, re.DOTALL)
    assert example
    assert example[1] in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.usefixtures("signed")
def test_it_changes_only_the_texts() -> None:
    sent: list[tuple[str, str, dict[str, str], str]] = []

    def call(method: str, url: str, body: dict[str, str], token: str) -> dict[str, Any]:
        sent.append((method, url, body, token))
        return {"access_token": "corto"}

    assert update_dockerhub.main([], call=call) == 0
    assert [(m, u, t) for m, u, _, t in sent] == [
        ("POST", "https://hub.docker.com/v2/auth/token", ""),
        ("PATCH", "https://hub.docker.com/v2/repositories/blandskron/kroniam/", "corto"),
    ]
    assert set(sent[1][2]) == {"description", "full_description"}


@pytest.mark.usefixtures("signed")
def test_a_refusal_does_not_show_the_token(capsys: pytest.CaptureFixture[str]) -> None:
    def call(*_: object) -> dict[str, Any]:
        raise update_dockerhub.Refused("Docker Hub respondió 401.")

    assert update_dockerhub.main([], call=call) == 1
    output = capsys.readouterr()
    assert "401" in output.err
    assert TOKEN not in output.out + output.err
