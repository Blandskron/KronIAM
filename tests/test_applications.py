"""Registro de aplicaciones: autoridad, organizaciones, retornos exactos y secretos."""

from typing import Any

import pytest
from django.contrib.auth.hashers import check_password, identify_hasher
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from accounts.models import User
from applications import services
from applications.models import Application, ApplicationAccess, Client
from applications.services import ClientKind
from audit.models import AuditEvent
from authorization.models import RoleAssignment
from authorization.services import system_role
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
CALLBACK = "https://app.example.org/callback"


@pytest.fixture
def home(owner: User) -> Organization:
    return Organization.objects.get(is_default=True)


@pytest.fixture
def other(owner: User) -> Organization:
    return Organization.objects.create(name="Otra", slug="otra")


@pytest.fixture
def notes(owner: User, home: Organization) -> Application:
    return services.register(owner, home, "notas", "Notas", "https://notas.example.org/api")


def administrator(organization: Organization, email: str = "admin@x.org") -> User:
    user = User.objects.create_user(email, status=User.Status.ACTIVE)
    active = Membership.Status.ACTIVE
    Membership.objects.create(user=user, organization=organization, status=active)
    RoleAssignment.objects.create(
        user=user, role=system_role("org.admin"), organization=organization
    )
    return user


def test_registering_gives_it_to_its_own_organization(
    notes: Application, home: Organization, other: Organization
) -> None:
    assert ApplicationAccess.objects.in_organization(home).get().application == notes
    assert not ApplicationAccess.objects.in_organization(other).exists()
    actions = AuditEvent.objects.filter(target_id=str(notes.pk)).values_list("action", flat=True)
    assert set(actions) == {"application.created", "application.given"}


@pytest.mark.parametrize(
    ("code", "resource", "field"),
    [
        ("kroniam", "", "code"),
        ("Notas", "", "code"),
        ("con:dos", "", "code"),
        ("notas", "", "code"),
        ("nueva", "https://notas.example.org/api", "resource"),
        ("nueva", "notas", "resource"),
        ("nueva", "http://api.example.org", "resource"),
        ("nueva", "https://api.example.org/#x", "resource"),
    ],
)
def test_invalid_application_is_rejected(
    owner: User, home: Organization, notes: Application, code: str, resource: str, field: str
) -> None:
    with pytest.raises(ValidationError) as error:
        services.register(owner, home, code, "Nueva", resource)
    assert set(error.value.message_dict) == {field}


def test_who_administers_an_organization_only_manages_its_applications(
    owner: User, notes: Application, home: Organization, other: Organization
) -> None:
    mine, foreign = administrator(home), administrator(other, "otro@x.org")
    client, _ = services.add_client(mine, notes, "Web", ClientKind.WEB, [CALLBACK])
    forbidden: list[Any] = [
        lambda: services.register(foreign, home, "x", "X"),
        lambda: services.applications(foreign, home),
        lambda: services.set_active(foreign, notes, False),
        lambda: services.add_client(foreign, notes, "Web", ClientKind.WEB, [CALLBACK]),
        lambda: services.set_redirects(foreign, client, [CALLBACK]),
        lambda: services.renew_secret(foreign, client),
        lambda: services.set_client_enabled(foreign, client, False),
        lambda: services.withdraw(foreign, notes, home),
        # Darla a otra exige autoridad en ambas: ni quien la da ni quien la recibe bastan.
        lambda: services.give(mine, notes, other),
        lambda: services.give(foreign, notes, other),
    ]
    before = AuditEvent.objects.count()
    for operation in forbidden:
        with pytest.raises(PermissionDenied):
            operation()
    assert AuditEvent.objects.count() == before
    assert list(services.applications(mine, home)) == [notes]


def test_an_application_belongs_to_one_organization_and_serves_several(
    owner: User, notes: Application, home: Organization, other: Organization
) -> None:
    eva = User.objects.create_user("eva@x.org", status=User.Status.ACTIVE)
    Membership.objects.create(user=eva, organization=other, status=Membership.Status.ACTIVE)

    def enters() -> bool:
        return services.can_enter(User.objects.get(pk=eva.pk), notes)

    assert not enters()
    services.give(owner, notes, other)
    services.give(owner, notes, other)
    assert enters()

    # Hace falta que la persona, la organización y la pertenencia estén activas.
    for rows in (
        User.objects.filter(pk=eva.pk),
        Organization.objects.filter(pk=other.pk),
        Membership.objects.in_organization(other),
    ):
        rows.update(status="suspended")
        assert not enters()
        rows.update(status="active")
        assert enters()

    services.withdraw(owner, notes, other)
    assert not enters()
    assert list(services.applications(owner, home)) == [notes]


# Clientes


def test_the_secret_is_shown_once_and_stored_hashed(owner: User, notes: Application) -> None:
    client, secret = services.add_client(owner, notes, "Web", ClientKind.WEB, [CALLBACK])
    client.refresh_from_db()
    assert len(secret) == 128
    assert secret not in client.client_secret
    assert identify_hasher(client.client_secret).algorithm == "client_secret"
    assert check_password(secret, client.client_secret)

    renewed = services.renew_secret(owner, client)
    client.refresh_from_db()
    assert check_password(renewed, client.client_secret)
    assert not check_password(secret, client.client_secret)
    assert secret[:20] not in str(list(AuditEvent.objects.values()))


def test_a_frontend_has_no_usable_secret(owner: User, notes: Application) -> None:
    client, secret = services.add_client(owner, notes, "SPA", ClientKind.FRONTEND, [CALLBACK])
    client.refresh_from_db()
    assert secret == ""
    assert not check_password("", client.client_secret)
    with pytest.raises(ValueError, match="no tiene secreto"):
        services.renew_secret(owner, client)


def test_passwords_never_use_the_fast_hasher(owner: User) -> None:
    owner.set_password("otra frase bastante larga")
    assert identify_hasher(owner.password).algorithm == "argon2"


@pytest.mark.parametrize(
    "uri",
    [
        "http://app.example.org/callback",
        "https://*.example.org/callback",
        "https://ana@app.example.org/callback",
        "https://app.example.org/callback#x",
        "https://app.example.org/callback#",
        "https:///callback",
        "https://app.example.org:x/callback",
        "https://app.example.org\\@evil.example/",
        "//app.example.org/callback",
        "/callback",
        "miapp:/callback",
        "javascript:alert(1)",
        "https://áé.example.org/",
        "http://localhost.example.org/callback",
        "http://[::1/callback",
        "https://[::1/callback",
    ],
)
def test_unsafe_redirects_are_rejected(owner: User, notes: Application, uri: str) -> None:
    for redirects in ([uri], [CALLBACK, uri]):
        with pytest.raises(ValidationError):
            services.add_client(owner, notes, "Web", ClientKind.WEB, redirects)
    assert not Client.objects.exists()


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000"])
def test_http_is_only_for_this_machine(owner: User, notes: Application, host: str) -> None:
    uri = f"http://{host}/callback"
    client, _ = services.add_client(owner, notes, "Web", ClientKind.WEB, [CALLBACK, uri])
    assert client.redirect_uri_allowed(uri)
    # Exacto, también el puerto.
    assert not client.redirect_uri_allowed(uri.replace("8000", "9000"))


def test_a_client_needs_a_redirect(owner: User, notes: Application) -> None:
    with pytest.raises(ValidationError):
        services.add_client(owner, notes, "Web", ClientKind.WEB, [])
    client, _ = services.add_client(owner, notes, "Web", ClientKind.WEB, [CALLBACK])
    with pytest.raises(ValidationError):
        services.set_redirects(owner, client, ["http://app.example.org/"])
    services.set_redirects(owner, client, ["https://nueva.example.org/"])
    client.refresh_from_db()
    assert client.redirect_uris == "https://nueva.example.org/"


@pytest.mark.parametrize(
    "change",
    [
        {"authorization_grant_type": "password"},
        {"authorization_grant_type": "implicit"},
        {"algorithm": "HS256"},
        {"hash_client_secret": False},
    ],
)
def test_the_database_refuses_what_is_not_offered(
    owner: User, notes: Application, change: dict[str, Any]
) -> None:
    client, _ = services.add_client(owner, notes, "Web", ClientKind.WEB, [CALLBACK])
    with pytest.raises(IntegrityError), transaction.atomic():
        Client.objects.filter(pk=client.pk).update(**change)


def test_a_client_is_usable_only_if_everything_above_it_is(owner: User, notes: Application) -> None:
    client, _ = services.add_client(owner, notes, "Web", ClientKind.WEB, [CALLBACK])

    def usable() -> bool:
        return Client.objects.get(pk=client.pk).is_usable(None)

    assert usable()
    services.set_client_enabled(owner, client, False)
    assert not usable()
    services.set_client_enabled(owner, client, True)
    services.set_active(owner, notes, False)
    assert not usable()
    services.set_active(owner, notes, True)
    assert usable()
    Organization.objects.update(status="suspended")
    assert not usable()
