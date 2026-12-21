"""Recorrido completo en Chrome, contra un servidor real y solo con teclado."""

import re
from pathlib import Path

import pytest
from axe_playwright_python.sync_playwright import Axe  # type: ignore[import-untyped]
from kroniam_test_settings import TEST_DB
from playwright.sync_api import Browser, Page, expect
from running import kroniam, migrate, server

PASSWORD = "caballo grapa correcto bateria"
WCAG = {"runOnly": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]}


# El servidor usa su propia base SQLite: repetirlo con PostgreSQL no aporta nada.
pytestmark = pytest.mark.skipif(TEST_DB != "sqlite", reason="independiente del motor")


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


def test_install_and_recover_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    code = kroniam("setup-code", **data).stdout.strip()

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = chrome.new_page(reduced_motion="reduce")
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
        other = chrome.new_page()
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


def age_sessions(data: Path) -> None:
    """Hace pasar 11 minutos para todas las sesiones de la instancia."""
    code = """
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
for row in Session.objects.all():
    session = SessionStore(row.pk)
    if "authenticated_at" in session:
        session["authenticated_at"] -= 660
        session.save()
"""
    result = kroniam("shell", "--command", code, KRONIAM_DATA_DIR=str(data))
    assert result.returncode == 0, result.stderr


def test_people_and_roles_with_the_keyboard(chrome: Browser, tmp_path: Path) -> None:
    data = {"KRONIAM_DATA_DIR": str(tmp_path)}
    assert migrate(**data).returncode == 0
    secret = tmp_path / "password"
    secret.write_text(PASSWORD, encoding="utf-8")
    created = kroniam(
        *("create-owner", "--email", "ana@x.org", "--password-file", str(secret)), **data
    )
    assert created.returncode == 0, created.stderr

    with server(tmp_path / "log", **data) as port:
        origin = f"http://127.0.0.1:{port}"
        page = chrome.new_page(reduced_motion="reduce")
        problems = watch(page, origin)
        page.goto(f"{origin}/console/people/")
        fill(page, email="ana@x.org", password=PASSWORD)
        page.keyboard.press("Enter")

        # Alta
        expect(page).to_have_url(f"{origin}/console/people/")
        assert_accessible(page, tmp_path)
        tab_to(page, "Añadir persona")
        page.keyboard.press("Enter")
        page.wait_for_url("**/new/")
        assert_accessible(page, tmp_path)
        fill(page, email="luis.apellido.muy.largo@departamento.example.org", display_name="Luis")
        page.keyboard.press("Enter")
        link = page.locator("#link").inner_text()
        assert_accessible(page, tmp_path)

        # Luis fija su contraseña y entra, sin ver la consola
        other = chrome.new_page()
        other_problems = watch(other, origin)
        other.goto(link if link.startswith("http") else origin + link)
        fill(other, password=PASSWORD + " luis", password_again=PASSWORD + " luis")
        other.keyboard.press("Enter")
        expect(other.get_by_text("Contraseña cambiada")).to_be_visible()
        fill(
            other,
            email="luis.apellido.muy.largo@departamento.example.org",
            password=PASSWORD + " luis",
        )
        other.keyboard.press("Enter")
        expect(other.get_by_role("heading", level=1)).to_have_text("Tu cuenta")
        expect(other.get_by_text("esta sesión")).to_be_visible()
        assert_accessible(other, tmp_path)
        tab_to(other, "Cambiar contraseña")
        other.keyboard.press("Enter")
        other.wait_for_url("**/password/")
        assert_accessible(other, tmp_path)
        changed = PASSWORD + " cambiada"
        fill(other, current=PASSWORD + " luis", password=changed, password_again=changed)
        other.keyboard.press("Enter")
        expect(other.get_by_text("Se han cerrado tus otras sesiones")).to_be_visible()

        # Rol
        tab_to(page, "Ver la ficha")
        page.keyboard.press("Enter")
        expect(page.get_by_role("row", name="Estado")).to_contain_text("Activo")
        tab_to(page, "role")
        page.keyboard.type("Auditor")
        tab_to(page, "Conceder rol")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Rol concedido")).to_be_visible()
        assert_accessible(page, tmp_path)
        other.goto(f"{origin}/console/people/")
        expect(other.get_by_role("heading", level=1)).to_have_text("Personas")
        expect(other.get_by_text("Añadir persona")).to_have_count(0)

        # Pasado un rato, pide la contraseña y termina lo que se había pedido
        age_sessions(tmp_path)
        tab_to(page, "Retirar")
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text("Confirma que eres tú")
        assert_accessible(page, tmp_path)
        fill(page, confirm_password=PASSWORD)
        page.keyboard.press("Enter")
        expect(page.get_by_text("Rol retirado")).to_be_visible()
        other.reload()
        expect(other.get_by_text("Página no encontrada")).to_be_visible()
        other_problems.clear()  # El 404 esperado.

        # Suspender cierra su sesión
        tab_to(page, "Suspender")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Cuenta suspendida")).to_be_visible()
        other.reload()
        expect(other).to_have_url(f"{origin}/login/?next=/console/people/")

        # Baja
        tab_to(page, "Dar de baja")
        page.keyboard.press("Enter")
        page.wait_for_url("**/delete/")
        assert_accessible(page, tmp_path)
        tab_to(page, "confirm")
        page.keyboard.press("Space")
        tab_to(page, "Dar de baja")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Persona dada de baja")).to_be_visible()
        expect(page.get_by_text("luis.apellido")).to_have_count(0)

        assert problems + other_problems == []
        page.close()
        other.close()
