"""Registro de aplicaciones, sus clientes y las organizaciones que las usan.

Cada operación recibe quién la pide, comprueba su autoridad en la organización dueña y deja
su evento de auditoría.
"""

from collections.abc import Iterable
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet
from oauth2_provider.generators import generate_client_secret

from accounts.models import User
from applications.models import Application, ApplicationAccess, Client
from audit.services import Actor, record
from authorization.catalog import Permission
from authorization.services import require
from organizations.models import Membership, Organization

ClientKind = Client.Kind


def client_type(kind: str) -> str:
    return str(Client.CLIENT_PUBLIC if kind == ClientKind.FRONTEND else Client.CLIENT_CONFIDENTIAL)


def applications(actor: User, organization: Organization) -> QuerySet[Application]:
    """Las que pertenecen a la organización."""
    require(actor, Permission.APPLICATIONS_READ, organization)
    return Application.objects.in_organization(organization).order_by("name")


def application(actor: User, organization: Organization, pk: UUID) -> Application | None:
    """Una de las que pertenecen a la organización, si ``actor`` puede verlas."""
    return applications(actor, organization).filter(pk=pk).first()


def clients(actor: User, application: Application) -> QuerySet[Client]:
    require(actor, Permission.APPLICATIONS_READ, application.organization)
    return Client.objects.filter(application=application).order_by("created")


def can_enter(user: User, application: Application) -> bool:
    """Si la persona es miembro activo de alguna organización activa que la usa."""
    return user.is_active and access_organization(user, application) is not None


def access_organization(user: User, application: Application) -> Organization | None:
    """La organización por la que la persona usa la aplicación.

    Hasta que se pueda elegir (T5-07), la de por defecto si sirve y si no la más antigua.
    """
    return (
        Organization.objects.filter(
            status=Organization.Status.ACTIVE,
            application_accesses__application=application,
            memberships__user=user,
            memberships__status=Membership.Status.ACTIVE,
        )
        .order_by("-is_default", "created_at")
        .first()
    )


# Aplicación


@transaction.atomic
def register(
    actor: User, organization: Organization, code: str, name: str, resource: str = ""
) -> Application:
    """Registra la aplicación y se la da a su propia organización."""
    require(actor, Permission.APPLICATIONS_MANAGE, organization)
    application = Application(organization=organization, code=code, name=name, resource=resource)
    # Django buscaría repetidos sin decir de qué organización.
    application.full_clean(validate_unique=False, validate_constraints=False)
    _reject_duplicates(application)
    application.save(force_insert=True)
    record_change("application.created", actor, application)
    _give(actor, application, organization)
    return application


@transaction.atomic
def set_active(actor: User, application: Application, active: bool) -> None:
    """Al desactivarla nadie entra y sus tokens dejan de valer. Conserva todo lo demás."""
    current = managed(actor, application)
    status = Application.Status.ACTIVE if active else Application.Status.DISABLED
    if current.status != status:
        current.status = status
        current.save(update_fields=["status"])
        record_change("application.enabled" if active else "application.disabled", actor, current)


@transaction.atomic
def give(actor: User, application: Application, organization: Organization) -> None:
    """Permite que otra organización la use. Hace falta autoridad en las dos."""
    current = managed(actor, application)
    require(actor, Permission.APPLICATIONS_MANAGE, organization)
    _give(actor, current, organization)


@transaction.atomic
def withdraw(actor: User, application: Application, organization: Organization) -> None:
    current = managed(actor, application)
    accesses = ApplicationAccess.objects.in_organization(organization)
    if accesses.filter(application=current).delete()[0]:
        record_change("application.withdrawn", actor, current, organization)


# Cliente


@transaction.atomic
def add_client(
    actor: User,
    application: Application,
    name: str,
    kind: ClientKind,
    redirects: Iterable[str],
    logouts: Iterable[str] = (),
) -> tuple[Client, str]:
    """Devuelve el cliente y su secreto, que no se vuelve a ver. Sin él si es un frontend."""
    current = managed(actor, application)
    secret = generate_client_secret()
    client = Client(
        application=current,
        name=name,
        kind=kind,
        client_type=client_type(kind),
        # También el frontend tiene uno, que nadie conoce: vacío valdría como contraseña.
        client_secret=secret,
        authorization_grant_type=Client.GRANT_AUTHORIZATION_CODE,
        algorithm=Client.RS256_ALGORITHM,
        redirect_uris=" ".join(redirects),
        post_logout_redirect_uris=" ".join(logouts),
    )
    client.full_clean()
    client.save(force_insert=True)
    record_change("client.created", actor, current, client=client)
    return client, "" if kind == ClientKind.FRONTEND else secret


@transaction.atomic
def set_redirects(
    actor: User, client: Client, redirects: Iterable[str], logouts: Iterable[str] | None = None
) -> None:
    """Retornos tras entrar y, si se indican, tras salir."""
    current = _managed_client(actor, client)
    current.redirect_uris = " ".join(redirects)
    if logouts is not None:
        current.post_logout_redirect_uris = " ".join(logouts)
    current.full_clean()
    current.save(update_fields=["redirect_uris", "post_logout_redirect_uris", "updated"])
    record_change("client.updated", actor, current.application, client=current)


@transaction.atomic
def renew_secret(actor: User, client: Client) -> str:
    """Secreto nuevo. El anterior deja de valer en el acto."""
    current = _managed_client(actor, client)
    if current.client_type != Client.CLIENT_CONFIDENTIAL:
        raise ValueError("Un frontend no tiene secreto.")
    secret: str = generate_client_secret()
    current.client_secret = secret
    current.save(update_fields=["client_secret", "updated"])
    record_change("client.secret_renewed", actor, current.application, client=current)
    return secret


@transaction.atomic
def set_client_enabled(actor: User, client: Client, enabled: bool) -> None:
    current = _managed_client(actor, client)
    if current.enabled != enabled:
        current.enabled = enabled
        current.save(update_fields=["enabled", "updated"])
        action = "client.enabled" if enabled else "client.disabled"
        record_change(action, actor, current.application, client=current)


def _reject_duplicates(application: Application) -> None:
    """El código y el recurso son únicos en la instancia. La base lo impide además."""
    everywhere = Application.objects.across_organizations()
    repeated = {
        field: ["Ya lo usa otra aplicación."]
        for field in ("code", "resource")
        if (value := getattr(application, field)) and everywhere.filter(**{field: value}).exists()
    }
    if repeated:
        raise ValidationError(repeated)


def managed(actor: User, application: Application) -> Application:
    """La aplicación tal como está ahora, si ``actor`` puede cambiarla."""
    require(actor, Permission.APPLICATIONS_MANAGE, application.organization)
    owned = Application.objects.in_organization(application.organization)
    return owned.select_for_update().get(pk=application.pk)


def _managed_client(actor: User, client: Client) -> Client:
    application = managed(actor, client.application)
    return Client.objects.get(pk=client.pk, application=application)


def _give(actor: User, application: Application, organization: Organization) -> None:
    accesses = ApplicationAccess.objects.in_organization(organization)
    if not accesses.filter(application=application).exists():
        ApplicationAccess.objects.create(application=application, organization=organization)
        record_change("application.given", actor, application, organization)


def record_change(
    action: str,
    actor: User,
    application: Application,
    organization: Organization | None = None,
    *,
    client: Client | None = None,
    role: str | None = None,
) -> None:
    metadata = {"client_id": client.client_id} if client else {"role": role} if role else None
    record(
        action,
        actor=Actor.user(actor.pk),
        target=("application", application.pk),
        organization_id=(organization or application.organization).pk,
        # ``client_id`` es público.
        metadata=metadata,
    )
