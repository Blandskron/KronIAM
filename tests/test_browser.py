"""Recorrido completo en Chrome, contra un servidor real y solo con teclado."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from axe_playwright_python.sync_playwright import Axe  # type: ignore[import-untyped]
from kroniam_test_settings import TEST_DB
from playwright.sync_api import Browser, Page, expect, sync_playwright
from running import kroniam, migrate, server

PASSWORD = "caballo grapa correcto bateria"
WCAG = {"runOnly": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]}


# El servidor usa su propia base SQLite: repetirlo con PostgreSQL no aporta nada.
pytestmark = pytest.mark.skipif(TEST_DB != "sqlite", reason="independiente del motor")


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        # El Chrome instalado: no descarga otro.
        browser = playwright.chromium.launch(channel="chrome")
        yield browser
        browser.close()


def watch(page: Page, origin: str) -> list[str]:
    """Reúne errores de consola, infracciones de CSP y peticiones a otros sitios."""
    problems: list[str] = []
    page.on(
        "console", lambda m: problems.append(m.text) if m.type in {"error", "warning"} else None
    )
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on(
        "request",
        lambda r: None if r.url.startswith((origin, "data:")) else problems.append(r.url),
    )
    return problems


def assert_accessible(page: Page, shots: Path) -> None:
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
        results = Axe().run(page, options=WCAG)
        assert results.violations_count == 0, results.generate_report()
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 800})
            overflow = page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            assert overflow <= 0, f"{page.url} se desborda a {width} px"
            name = re.sub(r"\W+", "-", page.title())
            page.screenshot(path=shots / f"{name}-{theme}-{width}.png", full_page=True)


def focused(page: Page) -> str:
    return str(
        page.evaluate("(e => e.name || e.textContent.trim().slice(0, 40))(document.activeElement)")
    )


def tab_to(page: Page, name: str) -> None:
    for _ in range(30):
        page.keyboard.press("Tab")
        if focused(page) == name:
            outline = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
            assert outline != "none" or name == "confirm_url", f"{name} sin foco visible"
            return
    raise AssertionError(f"no se llega a {name!r} con el tabulador")


def fill(page: Page, **values: str) -> None:
    for name, value in values.items():
        tab_to(page, name)
        page.keyboard.press("Control+A")
        page.keyboard.type(value)


def test_install_and_recover_with_the_keyboard(browser: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    code = kroniam("setup-code", **data).stdout.strip()

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = browser.new_page(reduced_motion="reduce")
        problems = watch(page, origin)

        # Asistente
        page.goto(origin)
        expect(page).to_have_url(f"{origin}/setup/")
        expect(page.get_by_label("Dirección de KronIAM")).to_have_value(origin)
        assert_accessible(page, tmp_path)
        weak = {"password": "corta", "password_again": "corta"}
        fill(page, code=code, name="Ana", email="ana@x.org", **weak)
        page.keyboard.press("Enter")
        expect(page.get_by_text("Confirma la dirección")).to_be_visible()
        expect(page.get_by_label("Nombre")).to_have_value("Ana")
        for label in ("Código de instalación", "Repite la contraseña"):
            expect(page.get_by_label(label)).to_have_value("")
        assert_accessible(page, tmp_path)
        fill(page, code=code, password=PASSWORD, password_again=PASSWORD)
        tab_to(page, "confirm_url")
        page.keyboard.press("Space")
        page.keyboard.press("Enter")

        # Consola
        expect(page).to_have_url(f"{origin}/console/")
        expect(page.get_by_role("heading", level=1)).to_have_text("Hola, Ana")
        expect(page.get_by_text("Base SQLite de un solo nodo")).to_be_visible()
        assert_accessible(page, tmp_path)
        tab_to(page, "Sistema")
        page.keyboard.press("Enter")
        expect(page.get_by_role("row", name="Dirección")).to_contain_text(origin)
        assert_accessible(page, tmp_path)
        page.goto(f"{origin}/django-admin/")
        expect(page.get_by_text("Diagnóstico (solo lectura)")).to_be_visible()
        assert page.title().endswith("KronIAM")

        # Tema elegido a mano
        page.goto(f"{origin}/console/")
        page.emulate_media(color_scheme="light")
        tab_to(page, "theme")
        expect(page.locator(":focus")).to_have_text("Tema del sistema")
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")

        # Recuperación: cierra esta sesión
        link = kroniam("recover", "owner", "--email", "ana@x.org", **data).stdout.strip()
        other = browser.new_page()
        other_problems = watch(other, origin)
        assert link.startswith(origin)
        other.goto(link)
        assert_accessible(other, tmp_path)
        fill(other, password=PASSWORD + " nueva", password_again=PASSWORD + " nueva")
        other.keyboard.press("Enter")
        expect(other.get_by_text("Contraseña cambiada")).to_be_visible()
        page.reload()
        expect(page).to_have_url(f"{origin}/login/?next=/console/")
        page.context.clear_cookies()
        page.reload()
        assert_accessible(page, tmp_path)
        fill(page, email="ana@x.org", password=PASSWORD + " nueva")
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/console/")
        tab_to(page, "Salir")
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{origin}/login/")

        assert problems + other_problems == []
        page.close()
        other.close()
