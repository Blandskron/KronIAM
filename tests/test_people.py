"""Personas en la consola: ciclo de vida, roles y límite de delegación."""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from conftest import PASSWORD
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.utils import timezone
from processes import run_together

from accounts.models import PasswordLink, User
from audit.models import AuditEvent
from authorization import people
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import RoleAssignment
from authorization.people import (
    AlreadyAssignedError,
    LastOwnerError,
    NotAssignedError,
    NotMemberError,
    OwnAccountError,
    StatusError,
)
from authorization.services import is_platform_owner
from organizations.models import Membership, Organization

NEW = "otra frase larga y distinta"
FORM = {"password": NEW, "password_again": NEW}
Status = User.Status


@pytest.fixture
def luis(owner: User) -> User:
    """Persona activa dada de alta por la propietaria."""
    user, _, _ = people.create(owner, "luis@x.org", "Luis")
    user.set_password(PASSWORD)
    user.status = Status.ACTIVE
    user.save()
    return user


def organization() -> Organization:
    return Organization.objects.get(is_default=True)


def roles(user: User) -> set[str]:
    found = RoleAssignment.objects.across_organizations().filter(user=user)
    return set(found.values_list("role__code", flat=True))


def assignment(user: User, code: str) -> RoleAssignment:
    return RoleAssignment.objects.across_organizations().get(user=user, role__code=code)


def actions(user: User) -> list[str]:
    events = AuditEvent.objects.filter(subject_id=user.pk).order_by("pk")
    return list(events.values_list("action", flat=True))


def url(user: User, action: str = "") -> str:
    return f"/console/people/{user.pk}/{action}"


def text(response: Any) -> str:
    return str(response.content.decode())


# Alta


def test_new_person_sets_a_password_and_logs_in_without_roles(owner_client: Client) -> None:
    form = {"email": " Luis@X.org ", "display_name": "Luis"}
    page = text(owner_client.post("/console/people/new/", form))

    found = re.search(r'id="link">(/recover/[\w-]{43}/)<', page)
    assert found
    link = found[1]
    luis = User.objects.get(email="luis@x.org")
    assert (luis.status, luis.is_superuser, roles(luis)) == (Status.INVITED, False, set())
    membership = Membership.objects.in_organization(organization()).get(user=luis)
    assert membership.status == Membership.Status.ACTIVE
    # El enlace no vuelve a aparecer ni se guarda.
    token = link.split("/")[2]
    assert token not in text(owner_client.get(url(luis)))
    assert token not in str(list(PasswordLink.objects.values()))

    visitor = Client()
    credentials = {"email": "luis@x.org", "password": NEW}
    assert visitor.post("/login/", credentials).status_code == 200
    assert visitor.post(link, FORM)["Location"] == "/login/"
    assert visitor.get(link).status_code == 404
    assert visitor.post("/login/", credentials)["Location"] == "/"
    assert "Tu cuenta" in text(visitor.get("/", follow=True))
    assert visitor.get("/console/").status_code == 404
    assert actions(luis) == [
        *("user.created", "password.link_issued"),
        # El primer intento, antes de fijar la contraseña, se rechaza.
        *("session.started", "password.changed", "user.activated", "session.started"),
    ]
    events = AuditEvent.objects.filter(subject_id=luis.pk)
    assert "luis" not in str(list(events.values())).lower()


def test_repeated_email_is_explained(owner_client: Client, luis: User) -> None:
    page = owner_client.post("/console/people/new/", {"email": "LUIS@x.org"})

    assert "Ya existe un usuario con ese correo" in text(page)
    assert User.objects.count() == 2


def test_nobody_registers_on_their_own(client: Client, owner: User) -> None:
    form = {"email": "x@x.org", "display_name": "X", "code": "X", **FORM}
    for path in ("/login/", "/setup/", "/recover/x/", "/theme/", "/", "/console/people/new/"):
        client.post(path, form)
    for path in ("/signup/", "/register/", "/accounts/signup/"):
        assert client.post(path, form).status_code == 404

    assert User.objects.get() == owner


# Suspensión y baja


def test_suspending_closes_sessions_for_good(owner_client: Client, luis: User) -> None:
    session = Client()
    session.post("/login/", {"email": luis.email, "password": PASSWORD})
    assert session.get("/account/").status_code == 200
    token, _ = people.issue_link(User.objects.get(email="ana@x.org"), luis)

    page = owner_client.post(url(luis, "suspend/"), follow=True)

    assert "Cuenta suspendida" in text(page)
    assert session.get("/account/").status_code == 302
    assert Session.objects.count() == 1
    assert Client().get(f"/recover/{token}/").status_code == 404
    login = {"email": luis.email, "password": PASSWORD}
    assert Client().post("/login/", login).status_code == 200

    # Volver no resucita la sesión ni el enlace.
    assert "Cuenta reactivada" in text(owner_client.post(url(luis, "reactivate/"), follow=True))
    assert session.get("/account/").status_code == 302
    assert Client().get(f"/recover/{token}/").status_code == 404
    assert Client().post("/login/", login).status_code == 302


def test_reactivating_someone_without_password_keeps_the_invitation(owner: User) -> None:
    eva, _, _ = people.create(owner, "eva@x.org")
    people.suspend(owner, eva)
    people.reactivate(owner, eva)

    eva.refresh_from_db()
    assert eva.status == Status.INVITED


def test_suspension_keeps_roles_and_deletion_removes_them(owner: User, luis: User) -> None:
    people.assign_role(owner, luis, "platform.owner")
    people.suspend(owner, luis)
    assert not is_platform_owner(luis)
    people.reactivate(owner, luis)
    assert is_platform_owner(luis)

    people.delete(owner, luis)

    luis.refresh_from_db()
    assert (luis.status, luis.display_name, roles(luis)) == (Status.DELETED, "", set())
    assert luis.email == f"{luis.pk}@deleted.invalid"
    assert not luis.has_usable_password()
    membership = Membership.objects.in_organization(organization()).get(user=luis)
    assert membership.status == Membership.Status.REVOKED
    # El correo queda libre para otra persona, con otro identificador.
    again, _, _ = people.create(owner, "luis@x.org")
    assert again.pk != luis.pk


def test_deletion_asks_for_confirmation(owner_client: Client, luis: User) -> None:
    assert "Marca la casilla" in text(owner_client.post(url(luis, "delete/"), {"confirm": ""}))
    assert User.objects.get(pk=luis.pk).status == Status.ACTIVE

    page = owner_client.post(url(luis, "delete/"), {"confirm": "on"}, follow=True)

    assert "dada de baja" in text(page)
    assert "luis@x.org" not in text(page)
    assert owner_client.get(url(luis)).status_code == 404
    for action in ("suspend/", "reactivate/", "link/", "roles/"):
        assert owner_client.post(url(luis, action)).status_code == 404


def test_status_that_does_not_fit_is_rejected(owner: User, luis: User) -> None:
    with pytest.raises(StatusError):
        people.reactivate(owner, luis)
    people.suspend(owner, luis)
    for operation in (people.suspend, people.issue_link):
        with pytest.raises(StatusError):
            operation(owner, luis)


def test_own_account_is_not_suspended_nor_deleted(owner_client: Client, owner: User) -> None:
    page = text(owner_client.get(url(owner)))
    assert "Suspender" not in page
    assert "Dar de baja" not in page
    for operation in (people.suspend, people.delete):
        with pytest.raises(OwnAccountError):
            operation(owner, owner)


# Consulta


def test_search_and_pages(owner_client: Client, luis: User) -> None:
    for n in range(55):
        User.objects.create(email=f"p{n:02}@x.org", display_name=f"Persona {n:02}")
    first = text(owner_client.get("/console/people/", {"q": "PERSONA"}))
    assert "p49@x.org" in first
    assert "p50@x.org" not in first
    assert "luis@x.org" not in first
    assert "?q=PERSONA&amp;page=2" in first
    assert "p50@x.org" in text(owner_client.get("/console/people/?q=PERSONA&page=2"))
    assert "luis@x.org" in text(owner_client.get("/console/people/", {"q": "uis@"}))
    nothing = text(owner_client.get("/console/people/", {"q": "<b>nadie"}))
    assert "Nadie coincide con «&lt;b&gt;nadie»" in nothing


def test_auditor_reads_without_acting(client: Client, owner: User, luis: User) -> None:
    people.assign_role(owner, luis, "platform.auditor")
    client.force_login(luis)

    assert "Añadir persona" not in text(client.get("/console/people/"))
    page = text(client.get(url(owner)))
    assert "Propietario" in page
    for word in ("Conceder", "Retirar", "Suspender", "Dar de baja", "Crear enlace"):
        assert word not in page
    for action in ("suspend/", "delete/", "link/", "roles/"):
        assert client.post(url(owner, action)).status_code == 404
    operations: list[Callable[[], object]] = [
        lambda: people.create(luis, "x@x.org"),
        lambda: people.issue_link(luis, owner),
        lambda: people.suspend(luis, owner),
        lambda: people.delete(luis, owner),
        lambda: people.assign_role(luis, luis, "platform.owner"),
        lambda: people.revoke_role(luis, owner, assignment(owner, "platform.owner").pk),
    ]
    for operation in operations:
        with pytest.raises(PermissionDenied):
            operation()
    assert roles(luis) == {"platform.auditor"}


# Roles


def test_roles_are_granted_and_revoked_from_the_console(owner_client: Client, luis: User) -> None:
    owner = User.objects.get(email="ana@x.org")
    session = Client()
    session.force_login(luis)
    assert session.get("/console/").status_code == 404

    page = owner_client.post(url(luis, "roles/"), {"role": "platform.auditor"}, follow=True)
    assert "Rol concedido" in text(page)
    # Ya concedido, no se vuelve a ofrecer.
    assert 'value="platform.auditor"' not in text(page)
    assert session.get("/console/").status_code == 200
    granted = assignment(luis, "platform.auditor")
    assert granted.granted_by == owner

    page = owner_client.post(url(luis, f"roles/{granted.pk}/revoke/"), follow=True)
    assert "Rol retirado" in text(page)
    assert session.get("/console/").status_code == 404
    events = AuditEvent.objects.filter(action__startswith="role.").order_by("pk")
    assert [(e.action, e.actor_id, e.subject_id, e.target_id) for e in events] == [
        ("role.granted", owner.pk, luis.pk, "platform.auditor"),
        ("role.revoked", owner.pk, luis.pk, "platform.auditor"),
    ]

    # En la organización por defecto, y con el registro de cuál.
    owner_client.post(url(luis, "roles/"), {"role": "org.admin"})
    assert assignment(luis, "org.admin").organization == organization()
    event = AuditEvent.objects.get(action="role.granted", target_id="org.admin")
    assert event.organization_id == organization().pk
    for role in ("platform.root", ""):
        page = owner_client.post(url(luis, "roles/"), {"role": role}, follow=True)
        assert "Elige un rol de la lista" in text(page)


def test_nobody_grants_what_they_do_not_have(owner: User, luis: User) -> None:
    eva, _, _ = people.create(owner, "eva@x.org")
    own = organization()
    other = Organization.objects.create(name="Otra", slug="otra")
    for user in (luis, eva):
        Membership.objects.create(user=user, organization=other, status=Membership.Status.ACTIVE)
    people.assign_role(owner, luis, "org.owner", own)

    assert {r.code for r in people.assignable_roles(luis, own)} == {"org.owner", "org.admin"}
    assert people.assignable_roles(luis, other) == []
    assert len(people.assignable_roles(owner, other)) == len(SYSTEM_ROLES)
    people.assign_role(luis, eva, "org.admin", own)
    # Ni a su propia cuenta, ni en otra organización, ni un rol de la plataforma.
    for target, code, where in [
        (luis, "platform.owner", None),
        (eva, "platform.auditor", None),
        (eva, "org.admin", other),
    ]:
        with pytest.raises(PermissionDenied):
            people.assign_role(luis, target, code, where)
    with pytest.raises(PermissionDenied):
        people.assign_role(eva, eva, "org.owner", own)
    # Retirar tiene el mismo límite.
    for actor, target, code in [
        (luis, owner, "platform.owner"),
        (eva, luis, "org.owner"),
    ]:
        with pytest.raises(PermissionDenied):
            people.revoke_role(actor, target, assignment(target, code).pk)
    people.revoke_role(luis, eva, assignment(eva, "org.admin").pk)
    assert roles(eva) == set()


def test_permission_to_assign_is_not_enough(
    owner: User, luis: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    people.assign_role(owner, luis, "org.owner", organization())
    own = SYSTEM_ROLES["org.owner"]
    wider = replace(own, code="org.x", permissions=own.permissions | {Permission.AUDIT_READ})
    monkeypatch.setitem(SYSTEM_ROLES, "org.x", wider)

    with pytest.raises(PermissionDenied):
        people.assign_role(luis, luis, "org.x", organization())


def test_assignment_conflicts(owner: User, luis: User) -> None:
    other = Organization.objects.create(name="Otra", slug="otra")
    with pytest.raises(NotMemberError):
        people.assign_role(owner, luis, "org.admin", other)
    with pytest.raises(ValueError, match="organización"):
        people.assign_role(owner, luis, "org.admin")
    with pytest.raises(ValueError, match="organización"):
        people.assign_role(owner, luis, "platform.auditor", other)

    people.assign_role(owner, luis, "platform.auditor")
    with pytest.raises(AlreadyAssignedError):
        people.assign_role(owner, luis, "platform.auditor")
    # Uno caducado sí se puede volver a conceder, y vuelve a valer.
    RoleAssignment.objects.across_organizations().filter(user=luis).update(
        expires_at=timezone.now() - timedelta(days=1)
    )
    people.assign_role(owner, luis, "platform.auditor")
    granted = assignment(luis, "platform.auditor")
    assert granted.expires_at is None

    # El identificador de otra persona no sirve.
    with pytest.raises(NotAssignedError):
        people.revoke_role(owner, owner, granted.pk)
    people.revoke_role(owner, luis, granted.pk)
    with pytest.raises(NotAssignedError):
        people.revoke_role(owner, luis, granted.pk)


# Último propietario


def test_last_owner_is_never_lost(owner_client: Client, owner: User, luis: User) -> None:
    last = f"roles/{assignment(owner, 'platform.owner').pk}/revoke/"
    page = owner_client.post(url(owner, last), follow=True)
    assert "Es el último propietario activo" in text(page)
    # Un propietario suspendido no cuenta como relevo.
    people.assign_role(owner, luis, "platform.owner")
    people.suspend(owner, luis)
    with pytest.raises(LastOwnerError):
        people.revoke_role(owner, owner, assignment(owner, "platform.owner").pk)
    assert is_platform_owner(owner)

    people.reactivate(owner, luis)
    page = owner_client.post(url(owner, last), follow=True)
    # Ya no ve la consola, y no recibe un error.
    assert page.status_code == 200
    assert "Tu cuenta" in text(page)
    assert is_platform_owner(luis)
    assert not is_platform_owner(owner)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("operation", ["revoke", "suspend", "delete"])
def test_two_owners_cannot_remove_each_other_at_once(
    owner: User, luis: User, operation: str
) -> None:
    people.assign_role(owner, luis, "platform.owner")
    pair = [str(owner.pk), str(luis.pk)]
    imports = """
import random
from django.core.exceptions import PermissionDenied
from accounts.models import User
from authorization import people
from authorization.models import RoleAssignment
"""
    code = f"""
a, b = random.sample(list(User.objects.filter(pk__in={pair!r})), 2)
role = RoleAssignment.objects.across_organizations().get(user=b, role__code="platform.owner").pk
try:
    if {operation!r} == "revoke":
        people.revoke_role(a, b, role)
    else:
        getattr(people, {operation!r})(a, b)
    print("hecho")
except (PermissionDenied, people.PeopleError) as error:
    print(type(error).__name__)
"""
    # La lectura inicial puede llegar tarde: entonces el proceso falla sin cambiar nada.
    results = [output.strip() for output in run_together(imports, code, 6)]

    assert results.count("hecho") == 1, results
    assert is_platform_owner(owner) != is_platform_owner(luis)


def test_failed_operation_changes_nothing(owner: User) -> None:
    before = AuditEvent.objects.count()
    with pytest.raises(ValidationError):
        people.create(owner, "ana@x.org")

    assert (User.objects.count(), AuditEvent.objects.count()) == (1, before)
