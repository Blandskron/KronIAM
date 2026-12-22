"""Invitaciones a una organización (T5-02): hash, caducidad, un uso y correo coincidente."""

import re
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from conftest import PASSWORD
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone
from processes import run_together
from pytest_django import Settings
from smtp_box import Mailbox, mailbox, read

from account_portal.personal_data import export
from accounts.models import User
from accounts.services import InvalidLinkError, TooManyLoginsError
from audit.models import AuditEvent
from audit.services import CLI
from authorization import organizations as registry
from authorization import people
from authorization.models import RoleAssignment
from authorization.organizations import AlreadyMemberError
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, INVITATIONS
from capabilities.email import EMAIL
from capabilities.services import CapabilityError
from installation import maintenance
from invitations import services
from organizations.models import Invitation, Membership, Organization

pytestmark = pytest.mark.django_db
ORIGIN = "https://id.example.org"
BROWSER: dict[str, Any] = {"HTTP_HOST": "id.example.org", "HTTP_X_FORWARDED_PROTO": "https"}
NEW = "otra frase larga y distinta"
FORM = {"display_name": "Luis", "password": NEW, "password_again": NEW}


@pytest.fixture
def acme(owner: User, settings: Settings) -> Organization:
    """Una organización y las invitaciones activas, sin correo."""
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ORIGIN)
    settings.ALLOWED_HOSTS = ["*"]
    capabilities.add(CATALOG[INVITATIONS], CLI)
    capabilities.activate(CATALOG[INVITATIONS], CLI)
    return registry.create(owner, "Acme", "acme")


@pytest.fixture
def box(acme: Organization) -> Iterator[Mailbox]:
    with mailbox() as found:
        capabilities.add(EMAIL, CLI)
        values = {"host": "127.0.0.1", "port": str(found.port), "security": "none"}
        capabilities.configure(EMAIL, values | {"sender": "iam@example.org"}, CLI)
        assert capabilities.check(EMAIL, CLI, "ana@x.org") == ""
        capabilities.activate(EMAIL, CLI)
        found.messages.clear()
        yield found


def visitor(user: User | None = None) -> Client:
    client = Client(**BROWSER)
    if user:
        client.force_login(user)
    return client


def invited(actor: User, organization: Organization, email: str) -> str:
    token = services.invite(actor, organization, email).token
    assert token
    return f"/invitation/{token}/"


def is_member(organization: Organization, email: str) -> bool:
    rows = Membership.objects.in_organization(organization)
    return rows.filter(user__email=email, status=Membership.Status.ACTIVE).exists()


def test_a_new_person_creates_the_account_only_for_that_email(
    owner: User, acme: Organization
) -> None:
    url = invited(owner, acme, "luis@x.org")
    # Mirar el enlace no hace nada: hay programas de correo que los abren.
    assert "luis@x.org" in visitor().get(url).content.decode()
    assert not User.objects.filter(email="luis@x.org").exists()

    answer = visitor().post(url, FORM | {"email": "otra@x.org"})

    assert answer["Location"] == "/login/"
    luis = User.objects.get(email="luis@x.org")
    assert (luis.status, luis.display_name) == (User.Status.ACTIVE, "Luis")
    assert luis.check_password(NEW)
    # Se entregó en mano: no demuestra que reciba el correo.
    assert luis.email_verified_at is None
    mine = Membership.objects.across_organizations().filter(user=luis)
    assert [m.organization for m in mine] == [acme]
    assert not RoleAssignment.objects.across_organizations().filter(user=luis).exists()
    # Un solo uso.
    assert visitor().get(url).status_code == 404
    assert visitor().post(url, FORM).status_code == 404


def test_only_the_account_with_that_email_accepts(
    owner: User, person: User, acme: Organization
) -> None:
    other = User.objects.create_user("luis@x.org", PASSWORD, status=User.Status.ACTIVE)
    url = invited(owner, acme, person.email)

    # Reenviado a otra persona no sirve, y no le dice para quién es.
    for method in ("get", "post"):
        refused = getattr(visitor(other), method)(url)
        assert refused.status_code == 403
        assert person.email not in refused.content.decode()
    # Sin sesión pide entrar: nunca ofrece crear otra cuenta ni cambia la que hay.
    page = visitor().post(url, FORM).content.decode()
    assert f"/login/?next={url}" in page
    person.refresh_from_db()
    assert person.check_password(PASSWORD)
    assert not is_member(acme, person.email)
    assert not is_member(acme, other.email)

    mine = visitor(person)
    assert not is_member(acme, person.email)
    assert mine.get(url).status_code == 200
    assert not is_member(acme, person.email)
    assert mine.post(url)["Location"] == "/account/"
    assert is_member(acme, person.email)
    assert mine.post(url).status_code == 404


def test_by_email_nobody_else_sees_the_link(owner: User, acme: Organization, box: Mailbox) -> None:
    client = visitor(owner)
    page = client.post(
        f"/console/organizations/{acme.pk}/invitations/new/", {"email": "Luis@X.org"}, follow=True
    )

    text = read(box.messages[-1][1])[1]
    found = re.search(rf"{ORIGIN}(/invitation/[\w-]{{43}}/)\r?\n", text)
    assert found, text
    assert "Acme" in text
    assert found[1] not in page.content.decode()
    assert "Invitación enviada a luis@x.org" in page.content.decode()

    visitor().post(found[1], FORM)
    assert User.objects.get(email="luis@x.org").email_verified_at


def test_only_the_hash_is_stored(owner: User, acme: Organization) -> None:
    token = services.invite(owner, acme, "luis@x.org").token
    row = Invitation.objects.in_organization(acme).values().get()
    assert token not in repr(row)
    events = AuditEvent.objects.filter(action__startswith="invitation.")
    assert events.get().organization_id == acme.pk
    # Ni el enlace ni a quién se invitó, que puede no aceptar nunca.
    assert token not in repr(list(events.values()))
    assert "luis@x.org" not in repr(list(events.values()))


def test_expired_repeated_and_cancelled_do_not_work(owner: User, acme: Organization) -> None:
    first = invited(owner, acme, "luis@x.org")
    second = invited(owner, acme, "luis@x.org")
    assert visitor().get(first).status_code == 404
    assert visitor().get(second).status_code == 200

    rows = Invitation.objects.in_organization(acme)
    client = visitor(owner)
    detail = f"/console/organizations/{acme.pk}/"
    assert "luis@x.org" in client.get(detail).content.decode()
    client.post(f"{detail}invitations/{rows.get().pk}/cancel/")
    assert visitor().get(second).status_code == 404
    assert client.post(f"{detail}invitations/{acme.pk}/cancel/").status_code == 404

    third = invited(owner, acme, "luis@x.org")
    rows.update(expires_at=timezone.now())
    assert visitor().post(third, FORM).status_code == 404
    assert "luis@x.org" not in client.get(detail).content.decode()
    assert maintenance.run().links == 1
    assert not rows.exists()


def test_a_suspended_organization_admits_nobody(owner: User, acme: Organization) -> None:
    url = invited(owner, acme, "luis@x.org")
    registry.set_status(owner, acme, active=False)
    assert visitor().post(url, FORM).status_code == 404
    page = visitor(owner).post(
        f"/console/organizations/{acme.pk}/invitations/new/", {"email": "eva@x.org"}
    )
    assert "está suspendida" in page.content.decode()


def test_an_old_invitation_does_not_bring_anyone_back(
    owner: User, person: User, acme: Organization
) -> None:
    url = invited(owner, acme, person.email)
    registry.add_member(owner, acme, person.email)
    assert visitor(person).post(url).status_code == 404

    # Suspendida: ni se invita ni una invitación la reactiva.
    registry.set_member_status(owner, acme, person, active=False)
    with pytest.raises(AlreadyMemberError):
        services.invite(owner, acme, person.email)
    registry.remove_member(owner, acme, person)
    assert not Invitation.objects.in_organization(acme).exists()

    # Quien salió puede volver, pero solo con otra invitación.
    visitor(person).post(invited(owner, acme, person.email))
    assert is_member(acme, person.email)


def test_only_who_manages_members_invites(owner: User, person: User, acme: Organization) -> None:
    registry.add_member(owner, acme, person.email)
    new = f"/console/organizations/{acme.pk}/invitations/new/"
    with pytest.raises(PermissionDenied):
        services.invite(person, acme, "luis@x.org")
    assert visitor(person).get(new).status_code == 404

    people.assign_role(owner, person, "org.admin", acme)
    assert visitor(person).post(new, {"email": "luis@x.org"}).status_code == 200
    default = Organization.objects.get(is_default=True)
    with pytest.raises(PermissionDenied):
        services.invite(person, default, "luis@x.org")


def test_it_does_not_say_who_has_an_account(owner: User, person: User, acme: Organization) -> None:
    """A quien invita se le responde igual, también si la cuenta está suspendida."""
    new = f"/console/organizations/{acme.pk}/invitations/new/"
    User.objects.create_user("sus@x.org", PASSWORD, status=User.Status.SUSPENDED)
    pages = set()
    for email in (person.email, "sus@x.org", "nadie@x.org"):
        text = visitor(owner).post(new, {"email": email}).content.decode()
        text = re.sub(r"/invitation/[\w-]{43}/", "", text).replace(email, "")
        pages.add(re.sub(r"csrf\S+ value=\S+|\d+:\d\d", "", text))
    assert len(pages) == 1


def test_limits(owner: User, acme: Organization, box: Mailbox) -> None:
    for _ in range(5):
        services.invite(owner, acme, "luis@x.org")
    with pytest.raises(TooManyLoginsError):
        services.invite(owner, acme, "luis@x.org")
    new = f"/console/organizations/{acme.pk}/invitations/new/"
    assert visitor(owner).post(new, {"email": "luis@x.org"}).status_code == 429
    assert len(box.messages) == 5


def test_switched_off_it_does_not_exist(owner: User, acme: Organization) -> None:
    url = invited(owner, acme, "luis@x.org")
    new = f"/console/organizations/{acme.pk}/invitations/new/"
    capabilities.deactivate(CATALOG[INVITATIONS], CLI)

    client = visitor(owner)
    assert visitor().get(url).status_code == client.get(new).status_code == 404
    detail = client.get(f"/console/organizations/{acme.pk}/")
    assert "Invitaciones pendientes" not in detail.content.decode()
    # Al volver a activarla, las anteriores siguen sin valer.
    capabilities.activate(CATALOG[INVITATIONS], CLI)
    assert visitor().get(url).status_code == 404


def test_it_needs_the_public_address(owner: User, settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=None)
    from installation.models import InstallationState

    InstallationState.objects.update(public_url="")
    capabilities.add(CATALOG[INVITATIONS], CLI)
    with pytest.raises(CapabilityError):
        capabilities.activate(CATALOG[INVITATIONS], CLI)


def test_own_data_includes_and_forgets_invitations(
    owner: User, person: User, acme: Organization
) -> None:
    invited(owner, acme, person.email)
    invited(owner, acme, "luis@x.org")
    assert [i["organization"] for i in export(person)["invitations"]] == ["Acme"]

    people.delete_own(person)
    left = Invitation.objects.in_organization(acme)
    assert [i.email for i in left] == ["luis@x.org"]


def test_a_failure_does_not_spend_it(owner: User, acme: Organization) -> None:
    url = invited(owner, acme, "luis@x.org")
    assert visitor().post(url, FORM | {"password_again": "x"}).status_code == 200
    assert not User.objects.filter(email="luis@x.org").exists()
    with pytest.raises(InvalidLinkError):
        services.find("x")
    assert visitor().post(url, FORM)["Location"] == "/login/"


@pytest.mark.django_db(transaction=True)
def test_used_at_once_only_one_enters(owner: User, acme: Organization) -> None:
    token = services.invite(owner, acme, "luis@x.org").token
    code = f"""
try:
    services.sign_up({token!r}, "", {NEW!r})
    print("bien")
except InvalidLinkError:
    print("no")
"""
    imports = "from accounts.services import InvalidLinkError\nfrom invitations import services\n"
    assert sorted("".join(run_together(imports, code, 4)).split()) == ["bien", "no", "no", "no"]
    assert is_member(acme, "luis@x.org")
