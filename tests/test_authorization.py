"""Decisión de acceso: rol, ámbito, caducidad y suspensión."""

import re
from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import Client
from django.utils import timezone

from accounts.models import User
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import Role, RoleAssignment, Scope
from authorization.services import is_allowed, is_platform_owner, system_role
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db

READ = Permission.MEMBERS_READ
PAST, FUTURE = timedelta(seconds=-1), timedelta(hours=1)


@pytest.fixture
def acme() -> Organization:
    return Organization.objects.create(name="Acme", slug="acme")


@pytest.fixture
def ana(acme: Organization) -> User:
    """Persona activa, miembro activo de Acme y sin roles."""
    user = User.objects.create_user("ana@x.org", status=User.Status.ACTIVE)
    join(user, acme)
    return user


def join(user: User, organization: Organization) -> None:
    Membership.objects.create(user=user, organization=organization, status=Membership.Status.ACTIVE)


def assign(
    user: User, code: str, organization: Organization, lasts: timedelta | None = None
) -> None:
    """Da el rol en su ámbito: la organización solo cuenta si el rol es de organización."""
    local = SYSTEM_ROLES[code].scope == Scope.ORGANIZATION
    RoleAssignment.objects.create(
        user=user,
        role=system_role(code),
        organization=organization if local else None,
        expires_at=timezone.now() + lasts if lasts else None,
    )


# Rol, permiso, ¿en la plataforma?, ¿en Acme, donde tiene el rol?, ¿en otra organización suya?
@pytest.mark.parametrize(
    ("role", "permission", "platform", "own", "other"),
    [
        (None, "system:read", False, False, False),
        (None, "members:read", False, False, False),
        ("platform.owner", "roles:assign", True, True, True),
        ("platform.owner", "users:manage", True, True, True),
        ("platform.auditor", "audit:read", True, True, True),
        ("platform.auditor", "members:read", True, True, True),
        ("platform.auditor", "members:manage", False, False, False),
        ("platform.auditor", "users:manage", False, False, False),
        ("platform.auditor", "roles:assign", False, False, False),
        ("org.owner", "roles:assign", False, True, False),
        ("org.owner", "members:manage", False, True, False),
        ("org.owner", "users:read", False, False, False),
        ("org.owner", "system:read", False, False, False),
        ("org.admin", "members:manage", False, True, False),
        ("org.admin", "roles:assign", False, False, False),
        ("org.admin", "audit:read", False, False, False),
        ("platform.auditor", "policies:manage", False, False, False),
        ("org.owner", "policies:manage", False, True, False),
        ("org.admin", "policies:manage", False, False, False),
    ],
)
def test_role_and_scope(
    ana: User,
    acme: Organization,
    role: str | None,
    permission: str,
    platform: bool,
    own: bool,
    other: bool,
) -> None:
    another = Organization.objects.create(name="Otra", slug="otra")
    join(ana, another)
    if role:
        assign(ana, role, acme)
    asked = Permission(f"kroniam:{permission}")

    assert is_allowed(ana, asked) is platform
    assert is_allowed(ana, asked, acme) is own
    assert is_allowed(ana, asked, another) is other


@pytest.mark.parametrize("role", ["platform.auditor", "org.admin"])
@pytest.mark.parametrize(("lasts", "allowed"), [(None, True), (FUTURE, True), (PAST, False)])
def test_expiry(
    ana: User, acme: Organization, role: str, lasts: timedelta | None, allowed: bool
) -> None:
    assign(ana, role, acme, lasts)

    assert is_allowed(ana, READ, acme) is allowed


@pytest.mark.parametrize("status", ["invited", "suspended", "deleted"])
@pytest.mark.parametrize("role", ["platform.owner", "org.owner"])
def test_only_active_people_are_allowed(
    ana: User, acme: Organization, role: str, status: str
) -> None:
    assign(ana, role, acme)
    assert is_allowed(ana, READ, acme)

    # El objeto en memoria sigue diciendo que está activa.
    User.objects.filter(pk=ana.pk).update(status=status)
    assert ana.is_active
    assert not is_allowed(ana, READ, acme)
    assert not is_platform_owner(ana)


@pytest.mark.parametrize("status", ["invited", "suspended", "revoked", None])
def test_organization_role_needs_an_active_membership(
    ana: User, acme: Organization, status: str | None
) -> None:
    assign(ana, "org.owner", acme)
    # Seguir activa en otra organización no cuenta.
    join(ana, Organization.objects.create(name="Otra", slug="otra"))
    memberships = Membership.objects.in_organization(acme)
    if status:
        memberships.update(status=status)
    else:
        memberships.delete()

    assert not is_allowed(ana, READ, acme)


def test_suspended_organization_leaves_only_the_platform(ana: User, acme: Organization) -> None:
    assign(ana, "org.owner", acme)
    Organization.objects.update(status=Organization.Status.SUSPENDED)
    assert not is_allowed(ana, READ, acme)

    # Quien administra la instancia tiene que poder reactivarla.
    assign(ana, "platform.owner", acme)
    assert is_allowed(ana, READ, acme)


def test_denies_what_it_does_not_know(ana: User, acme: Organization) -> None:
    # Un rol que no está en el catálogo no concede nada, se llame como se llame.
    unknown = Role.objects.create(code="platform.root", name="X", scope=Scope.PLATFORM)
    RoleAssignment.objects.create(user=ana, role=unknown)
    User.objects.filter(pk=ana.pk).update(is_superuser=True)
    ana.refresh_from_db()
    for permission in Permission:
        for subject in (ana, AnonymousUser(), None, ana.pk, User()):
            assert not is_allowed(subject, permission)
            assert not is_allowed(subject, permission, acme)

    assign(ana, "platform.owner", acme)
    assert not is_allowed(ana, "kroniam:x:read")  # type: ignore[arg-type]


def test_roles_of_another_person_do_not_count(ana: User, acme: Organization) -> None:
    eva = User.objects.create_user("eva@x.org", status=User.Status.ACTIVE)
    join(eva, acme)
    assign(ana, "platform.owner", acme)
    assign(ana, "org.owner", acme)

    assert not is_allowed(eva, READ, acme)
    assert not is_platform_owner(eva)


def test_catalog_is_well_formed() -> None:
    for permission in Permission:
        assert re.fullmatch(r"kroniam:[a-z]+:[a-z]+", permission)
        assert permission in SYSTEM_ROLES["platform.owner"].permissions
    for code, role in SYSTEM_ROLES.items():
        assert code == role.code
        assert code.startswith("platform." if role.scope == Scope.PLATFORM else "org.")


def test_system_role_row_is_created_once() -> None:
    first = system_role("platform.auditor")

    assert system_role("platform.auditor") == first
    assert (first.scope, first.is_system) == (Scope.PLATFORM, True)


def test_auditor_sees_the_console_but_not_django_admin(client: Client, person: User) -> None:
    RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    client.force_login(person)

    assert client.get("/")["Location"] == "/console/"
    page = client.get("/console/system/")
    assert page.status_code == 200
    assert "Django Admin" not in page.content.decode()
    assert client.get("/django-admin/", follow=True).status_code == 404
