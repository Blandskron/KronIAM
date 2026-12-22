"""Las piezas de interfaz: la única capa que conoce KronDesignSystem (T9-02)."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from django.core.paginator import Paginator
from django.template import TemplateSyntaxError, engines
from django.test import Client, RequestFactory

from accounts.models import User

ROOT = Path(__file__).parent.parent
# La capa: las piezas, la marca y la plantilla base.
LAYER = ("core/templates/ui/", "core/templates/brand/", "core/templates/core/base.html")
# Pantallas que aún usan clases de KDS, con cuántas. Solo puede bajar: T9-04 y T9-05 la vacían.
PENDING = {
    "account_portal/templates/account_portal/base.html": 1,
    "account_portal/templates/account_portal/home.html": 16,
    "account_portal/templates/account_portal/password.html": 3,
    "accounts/templates/accounts/confirm.html": 3,
    "accounts/templates/accounts/login.html": 3,
    "accounts/templates/accounts/session.html": 2,
    "accounts/templates/accounts/set_password.html": 3,
    "console/templates/console/applications/client.html": 16,
    "console/templates/console/applications/detail.html": 32,
    "console/templates/console/applications/index.html": 2,
    "console/templates/console/applications/new.html": 3,
    "console/templates/console/applications/new_client.html": 3,
    "console/templates/console/applications/secret.html": 5,
    "console/templates/console/audit/detail.html": 1,
    "console/templates/console/audit/index.html": 5,
    "console/templates/console/base.html": 4,
    "console/templates/console/home.html": 5,
    "console/templates/console/organizations/detail.html": 27,
    "console/templates/console/organizations/group.html": 15,
    "console/templates/console/organizations/index.html": 2,
    "console/templates/console/organizations/link.html": 1,
    "console/templates/console/organizations/new.html": 3,
    "console/templates/console/organizations/new_member.html": 3,
    "console/templates/console/people/delete.html": 3,
    "console/templates/console/people/detail.html": 14,
    "console/templates/console/people/index.html": 7,
    "console/templates/console/people/link.html": 1,
    "console/templates/console/people/new.html": 3,
    "console/templates/console/system.html": 1,
    "installation/templates/installation/setup.html": 5,
    "oidc/templates/oidc/consent.html": 7,
    "oidc/templates/oidc/logout.html": 5,
}
CLASS = re.compile(r"\bk-[a-z][a-z-]*")


def render(source: str, **context: Any) -> str:
    request = RequestFactory().get("/console/people/", {"q": "ana", "page": "2"})
    return engines["django"].from_string(source).render(context, request)


def test_no_new_kds_classes_outside_the_pieces() -> None:
    found = {}
    for path in sorted(ROOT.glob("*/templates/**/*.html")):
        name = path.relative_to(ROOT).as_posix()
        if not name.startswith(LAYER) and (count := len(CLASS.findall(path.read_text("utf-8")))):
            found[name] = count
    grown = {name: count for name, count in found.items() if count > PENDING.get(name, 0)}
    assert not grown, "Usa las piezas de core/templates/ui en vez de clases k-*."
    # Si una pantalla deja de usarlas, sale de la lista.
    assert found == PENDING


def test_a_button_is_a_button_or_a_link() -> None:
    assert render('{% ui "button" label="Guardar" %}') == (
        '<button class="k-button" type="submit">Guardar</button>\n'
    )
    html = render(
        '{% ui "button" label="Claro" variant="secondary" name="t" value="" pressed=on %}', on=True
    )
    assert 'data-variant="secondary" name="t" value="" aria-pressed="true"' in html
    link = render('{% ui "button" label=label href="/x/" %}', label="<Añadir>")
    assert link == '<a class="k-button" href="/x/">&lt;Añadir&gt;</a>\n'


def test_a_piece_sees_only_what_it_is_given() -> None:
    html = render('{% ui "button" label="Ir" %}', variant="secondary", href="/fuera/")
    assert "data-variant" not in html
    assert "href" not in html


def test_alerts_and_states_carry_text() -> None:
    error = render('{% ui "alert" tone="error" %}No se pudo{% endui %}')
    assert error == '<div class="k-alert" role="alert" data-status="error">No se pudo</div>\n'
    assert 'role="status"' in render('{% ui "alert" tone="success" %}Hecho{% endui %}')
    state = render('{% ui "status" label="Suspendida" tone="warning" %}')
    assert state == '<span class="k-badge" data-status="warning">Suspendida</span>\n'


def test_a_table_scrolls_inside_itself() -> None:
    html = render('{% ui "table" labelledby="t" %}<tr><td>{{ x }}</td></tr>{% endui %}', x="<b>")
    assert html.startswith(
        '<div class="app-scroll"><table class="k-table app-wrap" aria-labelledby="t">'
    )
    assert "<td>&lt;b&gt;</td>" in html


def test_an_empty_list_explains_and_offers_the_first_action() -> None:
    html = render(
        '{% ui "empty" title="Sin aplicaciones" action="Registrar" href="/n/" %}'
        "<p>Aquí aparecen las que registres.</p>{% endui %}"
    )
    assert "<h2>Sin aplicaciones</h2>" in html
    assert "<p>Aquí aparecen las que registres.</p>" in html
    assert '<a class="k-button" href="/n/">Registrar</a>' in html


def test_pagination_keeps_the_search() -> None:
    page = Paginator(list(range(30)), 10).page(2)
    html = render('{% ui "pagination" page=page %}', page=page)
    assert 'href="?q=ana&amp;page=1"' in html
    assert 'href="?q=ana&amp;page=3"' in html
    assert "Página 2 de 3" in html
    assert render('{% ui "pagination" page=page %}', page=Paginator([1], 10).page(1)) == "\n"


def test_the_page_header_puts_title_context_and_action_in_order() -> None:
    html = render(
        '{% ui "header" title="Personas" id="p" lead="Quién entra" %}'
        '<a href="/n/">Añadir</a>{% endui %}'
    )
    assert html.index('<h1 id="p">Personas</h1>') < html.index("Añadir") < html.index("Quién entra")
    assert 'class="k-row">' not in render('{% ui "header" title="Solo" %}{% endui %}')


def test_a_confirmation_says_what_happens_and_keeps_its_token() -> None:
    html = render(
        '{% ui "confirm" label="Eliminar" cancel="/back/" hidden=extra %}'
        "<p>No se puede deshacer.</p>{% endui %}",
        extra={"next": "/x/"},
        csrf_token="tok",  # noqa: S106
    )
    assert 'name="csrfmiddlewaretoken" value="tok"' in html
    assert '<input type="hidden" name="next" value="/x/">' in html
    assert 'data-status="warning"><p>No se puede deshacer.</p>' in html
    assert html.index("Eliminar") < html.index("Volver sin hacerlo")


@pytest.mark.parametrize(
    "source",
    [
        '{% ui "boton" label="x" %}',
        "{% ui button %}",
        '{% ui "button" "x" %}',
        '{% ui "alert" %}sin cierre',
    ],
)
def test_a_wrong_piece_fails_when_the_template_loads(source: str) -> None:
    with pytest.raises(TemplateSyntaxError):
        engines["django"].from_string(source)


# Identidad (T9-01)

BRAND = ROOT / "core" / "static" / "brand"


def test_the_logo_is_the_one_the_owner_delivered() -> None:
    origin = json.loads((BRAND / "origin.json").read_text(encoding="ascii"))
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in BRAND.iterdir()
        if path.name != "origin.json"
    }
    assert files == origin["sha256"]
    # Los de la entrega, sin recomprimir ni recortar.
    assert files["on-light.webp"].startswith("b109604e7cdcd893")
    assert files["on-dark.webp"].startswith("94b00457bec6ed51")
    assert "no se incluyen en la licencia" in (BRAND / "NOTICE").read_text("utf-8").lower()


def test_the_signature_is_said_once_and_keeps_its_shape(client: Client, owner: User) -> None:
    html = client.get("/login/").content.decode()
    assert html.count('aria-label="KronIAM by BLANDSKRON"') == 1
    assert html.count("BLANDSKRON") == 1
    logos = re.findall(r"<img [^>]*>", html)
    assert len(logos) == 2
    for logo in logos:
        assert 'width="2000" height="414" alt=""' in logo
    # Sin original vectorial no hay icono de pestaña (P-04).
    assert '<link rel="icon" href="data:,">' in html


def test_each_theme_shows_only_its_variant() -> None:
    css = (ROOT / "core/static/kroniam/app.css").read_text("utf-8")
    assert '[data-theme="dark"] .app-logo[data-on="light"]' in css
    assert 'html:not([data-theme="dark"]) .app-logo[data-on="dark"]' in css
    # Ni se tiñe ni se deforma: solo se fija la altura.
    rule = re.search(r"\.app-logo \{([^}]*)\}", css)
    assert rule is not None
    assert rule.group(1).strip() == "block-size: 1.25rem; inline-size: auto;"
