"""Importación de identidades (T4-14)."""

import json
import sys
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from allauth.socialaccount.models import SocialAccount
from django.core.management import call_command
from django.core.management.base import CommandError
from processes import run_together

from accounts.models import User
from audit.models import AuditEvent
from authorization import people
from authorization.models import RoleAssignment
from importing.models import ImportedRecord
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
GOOGLE = {"issuer": "https://accounts.google.com", "sub": "1001"}
ACME = {"type": "organization", "id": "o1", "slug": "acme", "name": "Acme"}
EVA = {
    "type": "person",
    "id": "u1",
    "email": "Eva@Acme.org",
    "name": "Eva",
    "organizations": ["o1"],
    "identities": [GOOGLE],
}
LUIS = {"type": "person", "id": "u2", "email": "luis@acme.org", "status": "suspended"}


@pytest.fixture
def folder(owner: User, tmp_path: Path) -> Path:
    return tmp_path


def run(folder: Path, *records: object, flags: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    path = folder / "personas.jsonl"
    lines = [r if isinstance(r, str) else json.dumps(r) for r in records]
    path.write_text("\n".join(lines), encoding="utf-8")
    out = StringIO()
    failure = None
    try:
        call_command(
            "import_users", str(path), "--source", "viejo", *flags, stdout=out, stderr=StringIO()
        )
    except CommandError as error:
        failure = error
    found = [json.loads(line) for line in out.getvalue().splitlines()]
    if failure and not found:
        raise failure
    assert bool(failure) == any(r["result"] == "conflict" for r in found)
    return found


def results(found: list[dict[str, Any]]) -> dict[str, str]:
    return {r["id"]: r["result"] for r in found}


def counts() -> tuple[int, ...]:
    models = (User, Organization, SocialAccount, ImportedRecord, AuditEvent)
    memberships = Membership.objects.across_organizations().count()
    return (*(m._default_manager.count() for m in models), memberships)


def test_everything_arrives_whatever_the_order(folder: Path) -> None:
    found = run(folder, EVA, "", LUIS, ACME)
    assert [r["line"] for r in found] == [1, 3, 4]
    assert set(results(found).values()) == {"created"}
    ids = {r["id"]: UUID(r["kroniam_id"]) for r in found}
    eva, luis = User.objects.get(pk=ids["u1"]), User.objects.get(pk=ids["u2"])
    assert (eva.email, eva.display_name, eva.status) == ("eva@acme.org", "Eva", "invited")
    assert luis.status == "suspended"
    assert not eva.has_usable_password()
    # Lo dice otro sistema: aquí no está demostrado.
    assert eva.email_verified_at is None
    acme = Organization.objects.get(pk=ids["o1"])
    assert Membership.objects.in_organization(acme).get().user == eva
    default = Organization.objects.get(is_default=True)
    assert Membership.objects.in_organization(default).filter(user=luis).exists()
    link = SocialAccount.objects.get()
    assert (link.user_id, link.provider, link.uid) == (eva.pk, "google", "1001")
    assert not RoleAssignment.objects.across_organizations().filter(user=eva).exists()


def test_they_are_activated_with_a_link(folder: Path, owner: User) -> None:
    from accounts.services import set_password_with_link

    run(folder, ACME, EVA)
    eva = User.objects.get(email="eva@acme.org")
    token, _ = people.issue_link(owner, eva)
    # ``durable`` no admite la transacción de la prueba.
    with pytest.MonkeyPatch.context() as patch:
        from django.db.transaction import Atomic

        patch.setattr(Atomic, "_ensure_durability", False, raising=False)
        set_password_with_link(token, "otra frase larga y distinta")
    eva.refresh_from_db()
    assert eva.status == "active"


def test_a_rehearsal_writes_nothing(folder: Path) -> None:
    before = counts()
    found = run(folder, ACME, EVA, flags=("--dry-run",))
    assert results(found) == {"o1": "created", "u1": "created"}
    assert all(r["kroniam_id"] == "" for r in found)
    assert counts() == before


def test_repeating_changes_nothing(folder: Path) -> None:
    first = run(folder, ACME, EVA, LUIS)
    before = counts()
    again = run(folder, ACME, EVA, LUIS)
    assert set(results(again).values()) == {"unchanged"}
    assert [r["kroniam_id"] for r in again] == [r["kroniam_id"] for r in first]
    assert counts() == before


def test_repeating_adds_but_does_not_overwrite(folder: Path) -> None:
    run(folder, ACME, EVA, LUIS)
    User.objects.filter(email="luis@acme.org").update(display_name="Luis de aquí")
    more = LUIS | {
        "email": "otro@acme.org",
        "name": "Otro",
        "organizations": ["o1"],
        "identities": [{"issuer": "https://github.com", "sub": "42"}],
    }
    (_, luis) = run(folder, ACME, more)
    assert luis["result"] == "updated"
    assert any("correo es otro" in detail for detail in luis["details"])
    user = User.objects.get(pk=luis["kroniam_id"])
    assert (user.email, user.display_name) == ("luis@acme.org", "Luis de aquí")
    assert SocialAccount.objects.get(user=user).provider == "github"


def test_an_email_that_exists_is_a_conflict_and_undoes_everything(
    folder: Path, person: User
) -> None:
    before = counts()
    found = run(folder, ACME, EVA, LUIS | {"email": "EVA@x.org"})
    assert results(found) == {"o1": "created", "u1": "created", "u2": "conflict"}
    assert found[0]["kroniam_id"] == ""
    assert counts() == before


def test_every_conflict_is_told_at_once(folder: Path, person: User) -> None:
    SocialAccount.objects.create(user=person, provider="google", uid="1001", extra_data={})
    Organization.objects.create(name="Otra", slug="acme")
    found = run(folder, ACME, EVA, LUIS | {"organizations": ["nadie"]}, LUIS)
    assert results(found)["o1"] == "conflict"
    texts = " ".join(detail for r in found for detail in r["details"])
    for part in ("«slug»", "de otra persona", "«nadie» no está", "repetido"):
        assert part in texts


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"password": "centinela"}, "No se admite «password»"),
        ({"password_hash": "centinela"}, "No se admite «password_hash»"),
        ({"totp_secret": "centinela"}, "No se admite «totp_secret»"),
        ({"roles": ["centinela"]}, "No se admite «roles»"),
        ({"email": "no es un correo"}, "correo"),
        ({"status": "active"}, "se activa con un enlace"),
        ({"identities": [{"issuer": "google", "sub": "1"}]}, "issuer"),
        ({"identities": [{"issuer": "https://x.org"}]}, "identities"),
        ({"organizations": "o1"}, "organizations"),
        ({"id": 7}, "«id» debe ser un texto"),
        ({"name": "x" * 151}, "150"),
        ({"type": "group"}, "type"),
    ],
)
def test_what_is_not_accepted(folder: Path, change: dict[str, Any], text: str) -> None:
    before = counts()
    found = run(folder, ACME, EVA | change)
    (wrong,) = [r for r in found if r["result"] == "conflict"]
    assert text in " ".join(wrong["details"])
    # Se nombra el campo, nunca su valor.
    assert "centinela" not in json.dumps(found)
    assert counts() == before


def test_a_file_that_is_not_jsonl(folder: Path) -> None:
    (wrong,) = run(folder, "{mal")
    assert wrong["details"] == ["No es JSON válido."]
    with pytest.raises(CommandError, match="ningún registro"):
        run(folder)


def test_it_reads_the_standard_input(owner: User, monkeypatch: pytest.MonkeyPatch) -> None:
    """En el contenedor, de solo lectura, no hay dónde dejar el archivo."""
    lines = f"{json.dumps(ACME)}\r\n{json.dumps(EVA, ensure_ascii=False)}\r\n"
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(lines.encode()), encoding="ascii"))
    call_command("import_users", "-", "--source", "viejo", stdout=StringIO(), stderr=StringIO())
    assert User.objects.filter(email="eva@acme.org").exists()


def test_nobody_is_suspended_unless_asked(folder: Path, person: User) -> None:
    run(folder, ACME, EVA, LUIS)
    User.objects.filter(email="eva@acme.org").update(status="active")
    run(folder, ACME, LUIS)
    assert User.objects.get(email="eva@acme.org").status == "active"
    found = run(folder, ACME, LUIS, flags=("--suspend-missing", "--dry-run"))
    assert results(found)["u1"] == "suspended"
    assert User.objects.get(email="eva@acme.org").status == "active"
    run(folder, ACME, LUIS, flags=("--suspend-missing",))
    assert User.objects.get(email="eva@acme.org").status == "suspended"
    # Quien no vino de ese origen no se toca.
    assert User.objects.get(pk=person.pk).status == "active"
    # Y al volver al archivo no se reactiva sola.
    run(folder, ACME, EVA, LUIS)
    assert User.objects.get(email="eva@acme.org").status == "suspended"


def test_the_last_owner_is_never_suspended(folder: Path, owner: User) -> None:
    ImportedRecord.objects.create(
        source="viejo", kind="person", external_id="u9", local_id=owner.pk
    )
    with pytest.raises(CommandError, match="último propietario"):
        run(folder, LUIS, flags=("--suspend-missing",))
    owner.refresh_from_db()
    assert owner.status == "active"
    assert not User.objects.filter(email="luis@acme.org").exists()


def test_who_was_deleted_here_does_not_come_back(folder: Path, owner: User) -> None:
    run(folder, ACME, EVA)
    people.delete(owner, User.objects.get(email="eva@acme.org"))
    found = run(folder, ACME, EVA)
    assert results(found)["u1"] == "unchanged"
    assert not User.objects.filter(email="eva@acme.org").exists()
    assert not SocialAccount.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_two_at_once_do_not_collide(folder: Path) -> None:
    path = folder / "personas.jsonl"
    path.write_text("\n".join(map(json.dumps, (ACME, EVA, LUIS))), encoding="utf-8")
    outputs = run_together(
        "from pathlib import Path\nfrom importing.services import apply\n",
        f"found = apply(Path({str(path)!r}), 'viejo', dry_run=False, suspend_missing=False)\n"
        "print(*sorted({o.result for o in found}))",
        4,
    )
    assert sorted(output.strip() for output in outputs) == ["created", *["unchanged"] * 3]
    assert User.objects.filter(email="eva@acme.org").count() == 1
