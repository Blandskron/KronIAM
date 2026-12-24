import re
from typing import Any

import pytest
from django.apps import apps
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction

from accounts.models import User
from authorization.models import Role, RoleAssignment, Scope
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db

PASSPHRASE = "caballo grapa correcto bateria"


def rejects(operation: Any) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        operation()


def codes(password: str, user: User | None = None) -> set[str | None]:
    try:
        validate_password(password, user)
    except ValidationError as error:
        return {e.code for e in error.error_list}
    return set()


# Usuario


def test_same_email_with_other_case_is_rejected() -> None:
    user = User.objects.create_user("  Ana@X.org ")

    assert user.email == "ana@x.org"
    with pytest.raises(ValidationError):
        User.objects.create_user("ANA@x.ORG")


def test_database_rejects_the_same_email_without_the_manager() -> None:
    User.objects.create_user("ana@x.org")

    rejects(lambda: User.objects.create(email="Ana@X.org"))
    rejects(lambda: User.objects.create(email="ana@x.org"))
    rejects(lambda: User.objects.bulk_create([User(email="Ana@X.org")]))
    other = User.objects.create_user("eva@x.org")
    rejects(lambda: User.objects.filter(pk=other.pk).update(email="ANA@X.ORG"))


@pytest.mark.parametrize("email", ["", "ana", "ana@", "an\u0430@x.org", "ana@\u212a.org"])
def test_invalid_email_is_rejected(email: str) -> None:
    with pytest.raises(ValidationError):
        User.objects.create_user(email)


def test_identifier_is_a_random_uuid() -> None:
    user = User.objects.create_user("ana@x.org")

    assert user.pk.version == 4
    assert User.objects.get(pk=user.pk) == user


def test_password_uses_argon2id_above_the_owasp_minimum() -> None:
    user = User.objects.create_user("ana@x.org", PASSPHRASE)

    found = re.match(r"argon2\$argon2id\$v=19\$m=(\d+),t=(\d+),p=(\d+)\$", user.password)
    assert found
    memory, time, parallelism = map(int, found.groups())
    assert memory >= 19 * 1024
    assert time >= 2
    assert parallelism >= 1


@pytest.mark.parametrize("status", User.Status.values)
def test_only_active_users_can_log_in(status: str) -> None:
    user = User.objects.create_user("ana@x.org", PASSPHRASE, status=status)

    expected = user if status == "active" else None
    assert authenticate(username="ANA@x.org", password=PASSPHRASE) == expected


def test_user_is_closed_by_default() -> None:
    user = User.objects.create_user("ana@x.org")

    assert user.status == User.Status.INVITED
    assert not user.has_usable_password()
    assert not user.is_superuser
    assert not user.is_staff
    assert not RoleAssignment.objects.across_organizations().filter(user=user).exists()


def test_login_with_an_invalid_email_fails_cleanly() -> None:
    assert authenticate(username="no es un correo", password=PASSPHRASE) is None


def test_there_is_no_generic_way_to_create_a_superuser() -> None:
    assert not hasattr(User.objects, "create_superuser")


# Contraseñas


def test_password_length() -> None:
    assert codes("x7Kp2mQz9LwR4t") == {"password_too_short"}
    assert codes("x7Kp2mQz9LwR4tB") == set()
    phrase = "una frase larga con espacios y eñes que nadie más usaría jamás.."
    assert len(phrase) == 64
    assert codes(phrase) == set()


def test_common_and_similar_passwords_are_rejected() -> None:
    assert "password_too_common" in codes("password123")
    assert codes("1qaz2wsx3edc4rfv") == {"password_too_common"}
    user = User(email="maria.fernandez@example.org")
    assert codes("maria.fernandez1", user) == {"password_too_similar"}


def test_rejected_password_creates_nothing() -> None:
    with pytest.raises(ValidationError):
        User.objects.create_user("ana@x.org", "corta")

    assert not User.objects.exists()


# Organización y roles


@pytest.fixture
def user() -> User:
    return User.objects.create_user("ana@x.org")


@pytest.fixture
def organization() -> Organization:
    return Organization.objects.create(name="Acme", slug="acme")


def test_only_one_default_organization(organization: Organization) -> None:
    Organization.objects.create(name="Uno", slug="uno", is_default=True)

    rejects(lambda: Organization.objects.create(name="Dos", slug="dos", is_default=True))
    rejects(lambda: Organization.objects.create(name="Otra", slug="acme"))
    rejects(lambda: Organization.objects.create(name="Otra", slug="ACME"))


def test_one_membership_per_organization(user: User, organization: Organization) -> None:
    membership = Membership.objects.create(user=user, organization=organization)

    assert membership.status == Membership.Status.INVITED
    rejects(lambda: Membership.objects.create(user=user, organization=organization))


def test_unknown_status_is_rejected(user: User, organization: Organization) -> None:
    rejects(lambda: User.objects.filter(pk=user.pk).update(status="x"))
    rejects(lambda: Organization.objects.filter(pk=organization.pk).update(status="x"))
    rejects(lambda: Membership.objects.create(user=user, organization=organization, status="x"))


def test_assignment_matches_the_scope_of_its_role(user: User, organization: Organization) -> None:
    platform = Role.objects.create(code="platform.x", name="X", scope=Scope.PLATFORM)
    local = Role.objects.create(code="org.x", name="X", scope=Scope.ORGANIZATION)
    create = RoleAssignment.objects.create

    rejects(lambda: create(user=user, role=platform, organization=organization))
    rejects(lambda: create(user=user, role=local))
    # Declarar otro ámbito no sirve: se toma siempre del rol.
    rejects(lambda: create(user=user, role=local, scope=Scope.PLATFORM))

    create(user=user, role=platform)
    create(user=user, role=local, organization=organization)
    rejects(lambda: create(user=user, role=platform))
    rejects(lambda: create(user=user, role=local, organization=organization))


def test_deleting_does_not_cascade(user: User, organization: Organization) -> None:
    Membership.objects.create(user=user, organization=organization)

    with pytest.raises(models.ProtectedError):
        organization.delete()
    with pytest.raises(models.ProtectedError):
        user.delete()


def test_migrations_create_no_data() -> None:
    names = ("accounts", "organizations", "authorization")
    found = [m.__name__ for n in names for m in apps.get_app_config(n).get_models()]

    models = {
        "User",
        "PasswordLink",
        "RecoveryLink",
        "VerificationLink",
        "EmailChangeLink",
        "SignupLink",
        "LoginCode",
        "UserSession",
        "TotpUse",
        "Organization",
        "Membership",
        "Invitation",
        "Role",
        "RoleAssignment",
        "Group",
        "GroupMember",
        "GroupRole",
    }
    assert set(found) == models
    for name in names:
        for model in apps.get_app_config(name).get_models():
            assert not model._base_manager.exists()
