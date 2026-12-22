"""Aislamiento entre organizaciones: dos con datos equivalentes que no se ven."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from architecture import packages
from django.apps import apps

from accounts.models import User
from applications.models import Application, ApplicationAccess
from audit.models import AuditEvent
from authorization.models import RoleAssignment
from authorization.services import system_role
from organizations.models import (
    Membership,
    Organization,
    OrganizationManager,
    UnscopedQueryError,
)

ROOT = Path(__file__).parent.parent

# Únicos archivos que pueden cruzar organizaciones, y por qué.
CROSSING = {
    "installation/moving.py": "el paso a PostgreSQL copia la instancia entera",
    "account_portal/personal_data.py": "una persona se lleva lo suyo de todas sus organizaciones",
    "applications/roles.py": "la baja borra los roles de la persona en todas",
    "applications/services.py": "basta con que una organización de la persona la use",
    "applications/manifest.py": "el código de una aplicación es único en toda la instancia",
    "authorization/services.py": "la decisión mira a la vez la plataforma y la organización",
    "authorization/people.py": "solo quien administra la plataforma ve o cambia todos los roles",
    "authorization/organizations.py": "las organizaciones de una persona son de varias a la vez",
    "installation/maintenance.py": "borra lo caducado de toda la instancia",
    "invitations/services.py": "quien abre el enlace aún no está en la organización",
    "console/admin.py": "Django Admin diagnostica toda la instancia, solo para propietarios",
    "organizations/models.py": "lo define",
}
# Modelos con organización que no usan el gestor.
UNSCOPED = {AuditEvent: "guarda un identificador, no una clave; solo lo lee quien ve la plataforma"}


@pytest.fixture
def organizations(db: None) -> list[Organization]:
    """Dos organizaciones con un miembro propio y otro, Eva, que está en ambas."""
    eva = User.objects.create_user("eva@x.org", status=User.Status.ACTIVE)
    found = []
    for slug in ("acme", "otra"):
        organization = Organization.objects.create(name=slug.title(), slug=slug)
        member = User.objects.create_user(f"{slug}@x.org", status=User.Status.ACTIVE)
        for user in (eva, member):
            Membership.objects.create(user=user, organization=organization)
            RoleAssignment.objects.create(
                user=user, role=system_role("org.admin"), organization=organization
            )
        found.append(organization)
    RoleAssignment.objects.create(user=eva, role=system_role("platform.auditor"))
    return found


@pytest.mark.parametrize("model", [Membership, RoleAssignment])
def test_two_organizations_do_not_see_each_other(
    organizations: list[Organization], model: Any
) -> None:
    acme, other = organizations
    for mine, theirs in ((acme, other), (other, acme)):
        rows = model.objects.in_organization(mine)
        assert {row.organization_id for row in rows} == {mine.pk}
        assert {row.user.email for row in rows} == {"eva@x.org", f"{mine.slug}@x.org"}
        # Con el identificador de la otra no se llega a leer, cambiar ni borrar.
        foreign = model.objects.in_organization(theirs).first()
        assert not rows.filter(pk=foreign.pk).exists()
        assert rows.filter(pk=foreign.pk).update(organization=mine) == 0
        assert rows.filter(pk=foreign.pk).delete()[0] == 0
        assert not rows.filter(organization=theirs).exists()


@pytest.mark.parametrize(
    "query",
    [
        lambda o: Membership.objects.all(),
        lambda o: Membership.objects.filter(organization=o),
        lambda o: Membership.objects.get(pk=o.pk),
        lambda o: Membership.objects.count(),
        lambda o: Membership.objects.update(status="active"),
        lambda o: Membership.objects.get_or_create(organization=o),
        lambda o: RoleAssignment.objects.exists(),
        lambda o: RoleAssignment.objects.values_list("pk"),
        lambda o: User.objects.get(email="eva@x.org").memberships.all(),
        lambda o: User.objects.get(email="eva@x.org").role_assignments.count(),
        lambda o: o.memberships.all(),
        # Sin organización saldrían las asignaciones de plataforma.
        lambda o: RoleAssignment.objects.in_organization(None),  # type: ignore[arg-type]
        lambda o: Membership.objects.in_organization(o.pk),
    ],
)
def test_query_without_organization_fails(
    organizations: list[Organization], query: Callable[[Any], object]
) -> None:
    with pytest.raises(UnscopedQueryError):
        query(organizations[0])


def test_every_model_with_organization_uses_the_manager() -> None:
    checked = set()
    for config in apps.get_app_configs():
        if config.name not in packages(ROOT):
            continue
        for model in config.get_models():
            columns = {field.attname for field in model._meta.concrete_fields}
            if "organization_id" not in columns or model in UNSCOPED:
                continue
            assert isinstance(model._default_manager, OrganizationManager), model
            checked.add(model)
    assert {Membership, RoleAssignment, Application, ApplicationAccess} <= checked


def test_only_declared_files_cross_organizations() -> None:
    found = {
        path.relative_to(ROOT).as_posix()
        for name in packages(ROOT)
        for path in (ROOT / name).rglob("*.py")
        if any(
            word in path.read_text(encoding="utf-8")
            for word in ("across_organizations", "_base_manager")
        )
    }

    assert found == set(CROSSING)
