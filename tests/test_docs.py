"""Ningún enlace de la documentación lleva a un archivo o un apartado que no existe."""

import re
from functools import cache
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).parent.parent
PAGES = [
    *ROOT.glob("*.md"),
    *(ROOT / "docs").rglob("*.md"),
    ROOT / "llms.txt",
    ROOT / "index.html",
]
# Lo que leen quienes no han clonado el repositorio.
PUBLIC = re.compile(
    r"https://(?:raw\.githubusercontent\.com/Blandskron/KronIAM"
    r"|github\.com/Blandskron/KronIAM/(?:blob|tree))/main/([^\s\"')`$]*)"
)
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)


@cache
def anchors(page: Path) -> set[str]:
    """Los apartados como los nombra GitHub."""
    text = FENCE.sub("", page.read_text(encoding="utf-8"))
    titles = re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    plain = [re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title).strip().lower() for title in titles]
    return {re.sub(r"[^\w\- ]", "", title).replace(" ", "-") for title in plain}


def broken(page: Path) -> list[str]:
    text = page.read_text(encoding="utf-8")
    links = [(ROOT, link.rstrip(".,:")) for link in PUBLIC.findall(text)]
    if page.suffix == ".md":
        local = re.findall(r"\]\((?!https?:|mailto:)([^)\s]+)\)", FENCE.sub("", text))
        links += [(page.parent, link) for link in local]
    wrong = []
    for base, link in links:
        name, _, anchor = unquote(link).partition("#")
        target = base / name if name else page
        if not target.exists() or (
            anchor and target.suffix == ".md" and anchor not in anchors(target)
        ):
            wrong.append(link)
    return wrong


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.relative_to(ROOT).as_posix())
def test_every_link_leads_somewhere(page: Path) -> None:
    assert broken(page) == []


def test_every_guide_is_in_the_index() -> None:
    index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert [g.name for g in (ROOT / "docs/guias").iterdir() if f"guias/{g.name}" not in index] == []
