"""La orden que rehace la copia de KronDesignSystem (T9-02), con un paquete fabricado."""

import io
import json
import tarfile
from pathlib import Path

import pytest
import update_kds


def package(version: str = "9.9.9", skip: str = "", name: str = update_kds.PACKAGE) -> bytes:
    files = {
        source: f"contenido de {target}".encode() for target, source in update_kds.FILES.items()
    }
    files["package/package.json"] = json.dumps({"name": name, "version": version}).encode()
    files["package/dist/brands/otra.css"] = b"no se copia"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, data in files.items():
            if path != skip:
                info = tarfile.TarInfo(path)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


@pytest.fixture
def target(tmp_path: Path) -> Path:
    copy = tmp_path / "kds"
    copy.mkdir()
    (copy / "core.css").write_text("anterior")
    (copy / "sobrante.css").write_text("de una versión anterior")
    return copy


def test_copies_only_what_kroniam_uses_and_records_it(target: Path) -> None:
    data = package()
    hashes = update_kds.copy(data, "9.9.9", update_kds.integrity_of(data), target)

    files = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    assert files == {*update_kds.FILES, "origin.json"}
    assert (target / "core.css").read_text() == "contenido de core.css"
    origin = json.loads((target / "origin.json").read_text(encoding="ascii"))
    assert origin == {
        "package": update_kds.PACKAGE,
        "version": "9.9.9",
        "integrity": update_kds.integrity_of(data),
        "sha256": hashes,
    }


@pytest.mark.parametrize(
    ("data", "integrity"),
    [
        (package(), update_kds.integrity_of(b"otro")),
        (package(), "sha256-x"),
        (package(version="9.9.8"), None),
        (package(name="@otro/paquete"), None),
        (package(skip="package/dist/core.css"), None),
    ],
)
def test_a_wrong_package_leaves_the_copy_as_it_was(
    target: Path, data: bytes, integrity: str | None
) -> None:
    with pytest.raises(update_kds.Refused):
        update_kds.copy(data, "9.9.9", integrity or update_kds.integrity_of(data), target)
    assert (target / "core.css").read_text() == "anterior"
    assert (target / "sobrante.css").exists()


def test_the_given_integrity_must_be_the_published_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(update_kds, "published", lambda version: ("https://x/p.tgz", "sha512-a"))
    monkeypatch.setattr(update_kds, "fetch", lambda url: pytest.fail("no debe descargar"))

    assert update_kds.main(["--version", "1.0.0", "--integrity", "sha512-b"]) == 1
    assert "otra integridad" in capsys.readouterr().err


def test_only_https() -> None:
    with pytest.raises(update_kds.Refused):
        update_kds.fetch("http://registry.npmjs.org/x")


def test_the_copy_in_the_tree_is_the_one_its_origin_names() -> None:
    origin = json.loads((update_kds.TARGET / "origin.json").read_text(encoding="ascii"))
    assert origin["package"] == update_kds.PACKAGE
    assert set(origin["sha256"]) == set(update_kds.FILES)
