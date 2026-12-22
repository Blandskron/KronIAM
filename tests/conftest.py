import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import engines
import pytest
from containers import Lab
from django.http import HttpResponseBase
from django.test import Client
from playwright.sync_api import Browser, Playwright, sync_playwright
from pytest_django import Settings

from accounts.models import User
from core import background, instance
from installation.services import Owner, initialize_from_cli

PASSWORD = "caballo grapa correcto bateria"


def get_static(client: Client, path: str) -> HttpResponseBase:
    """Lee un estático y cierra su archivo."""
    response = client.get(path)
    response.close()
    return response


@pytest.fixture(autouse=True)
def immediate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lo que iría en segundo plano ocurre al momento, en la transacción de la prueba."""
    monkeypatch.setattr(background, "run", lambda task: task())


@pytest.fixture
def volume(tmp_path: Path, settings: Settings) -> Path:
    """Volumen propio de la prueba, sin inicializar."""
    settings.KRONIAM = replace(settings.KRONIAM, data_dir=tmp_path)
    instance.create(settings.KRONIAM)
    return tmp_path


@pytest.fixture
def owner(db: None, volume: Path) -> User:
    """Instancia inicializada y su propietario."""
    return initialize_from_cli(Owner("ana@x.org", PASSWORD, "Ana"))


@pytest.fixture
def person(owner: User) -> User:
    """Usuario activo sin ningún rol."""
    return User.objects.create_user("eva@x.org", PASSWORD, status=User.Status.ACTIVE)


@pytest.fixture
def owner_client(client: Client, owner: User) -> Client:
    client.force_login(owner)
    return client


@pytest.fixture
def lab() -> Iterator[Lab]:
    lab = Lab()
    yield lab
    lab.close()


@pytest.fixture(scope="module")
def playwright() -> Iterator[Playwright]:
    with sync_playwright() as found:
        yield found


@pytest.fixture(scope="module")
def chrome(playwright: Playwright) -> Iterator[Browser]:
    """El Chrome instalado, o con ``KRONIAM_TEST_ENGINE`` otro motor, en contenedor."""
    if engine := os.environ.get("KRONIAM_TEST_ENGINE"):
        with engines.running() as address:
            browser = engines.connect(playwright, engine, address)
            yield browser
            browser.close()
        return
    browser = playwright.chromium.launch(channel="chrome")
    yield browser
    browser.close()
