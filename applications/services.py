"""Registro de aplicaciones, sus clientes y las organizaciones que las usan.

Cada operación recibe quién la pide, comprueba su autoridad en la organización dueña y deja
su evento de auditoría.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, CharField, F, Q, QuerySet, Value, When
from django.utils import timezone
from oauth2_provider.generators import generate_client_secret
from oauth2_provider.models import get_access_token_model

from accounts.models import User
from applications.models import Application, ApplicationAccess, ApplicationPermission, Client
from applications.uris import canonical
from audit.services import record
from authorization.actors import Who, by
from authorization.catalog import Permission
from authorization.services import require
from organizations.models import Membership, Organization

ClientKind = Client.Kind
# Un agente se renueva: nadie se acuerda de uno que no caduca.
AGENT_LIFETIME = timedelta(days=365)
# Lo que puede seguir valiendo un secreto renovado: para cambiarlo, no para olvidarlo.
SECRET_OVERLAP = timedelta(hours=24)


def client_type(kind: str) -> str:
    return str(Client.CLIENT_PUBLIC if kind == ClientKind.FRONTEND else Client.CLIENT_CONFIDENTIAL)


def applications(actor: Who, organization: Organization) -> QuerySet[Application]:
    """Las que pertenecen a la organización."""
    require(actor, Permission.APPLICATIONS_READ, organization)
    return Application.objects.in_organization(organization).order_by("name")


def application(actor: Who, organization: Organization, pk: UUID) -> Application | None:
    """Una de las que pertenecen a la organización, si ``actor`` puede verlas."""
    return applications(actor, organization).filter(pk=pk).first()


def reachable(actor: Who, organization: Organization) -> QuerySet[Application]:
    """Las suyas y las que usa, aunque sean de otra."""
    require(actor, Permission.APPLICATIONS_READ, organization)
    used = ApplicationAccess.objects.in_organization(organization).values("application")
    return Application.objects.across_organizations().filter(
        Q(organization=organization) | Q(pk__in=used)
    )


def require_reach(actor: Who, application: Application, organization: Organization) -> None:
    """Que la organización sea su dueña o la use, y que ``actor`` vea sus aplicaciones."""
    if not reachable(actor, organization).filter(pk=application.pk).exists():
        raise PermissionDenied


def called(code: str) -> Application | None:
    """La activa con ese código. En una desactivada no puede nadie nada."""
    every = Application.objects.across_organizations()
    return every.filter(code=code, status=Application.Status.ACTIVE).first()


def clients(actor: Who, application: Application) -> QuerySet[Client]:
    require(actor, Permission.APPLICATIONS_READ, application.organization)
    return Client.objects.filter(application=application).order_by("created")


def can_enter(user: User, application: Application) -> bool:
    """Si la persona es miembro activo de alguna organización activa que la usa."""
    return user.is_active and access_organizations(user, application).exists()


def access_organizations(user: User, application: Application) -> QuerySet[Organization]:
    """Las organizaciones por las que la persona puede usar la aplicación ahora.

    Activas, con la aplicación habilitada y con la persona como miembro activo. Primero la
    de por defecto, después por antigüedad.
    """
    return Organization.objects.filter(
        status=Organization.Status.ACTIVE,
        application_accesses__application=application,
        memberships__user=user,
        memberships__status=Membership.Status.ACTIVE,
    ).order_by("-is_default", "created_at")


def can_use_in(user: User, application: Application, organization: Organization) -> bool:
    """Si la persona sigue pudiendo usar la aplicación por esa organización (T5-07)."""
    return (
        user.is_active
        and access_organizations(user, application).filter(pk=organization.pk).exists()
    )


# Aplicación


@transaction.atomic
def register(
    actor: Who,
    organization: Organization,
    code: str,
    name: str,
    resource: str = "",
    first_party: bool = False,
    requires_resource: bool = False,
) -> Application:
    """Registra la aplicación y se la da a su propia organización."""
    require(actor, Permission.APPLICATIONS_MANAGE, organization)
    if first_party:
        require(actor, Permission.APPLICATIONS_MANAGE)
    application = Application(
        organization=organization,
        code=code,
        name=name,
        resource=resource,
        first_party=first_party,
        requires_resource=requires_resource,
    )
    check_required_resource(application)
    # Django buscaría repetidos sin decir de qué organización.
    application.full_clean(validate_unique=False, validate_constraints=False)
    application.resource = canonical(application.resource)
    _reject_duplicates(application)
    application.save(force_insert=True)
    record_change("application.created", actor, application)
    _give(actor, application, organization)
    return application


@transaction.atomic
def set_active(actor: Who, application: Application, active: bool) -> None:
    """Al desactivarla nadie entra y sus tokens dejan de valer. Conserva todo lo demás."""
    current = managed(actor, application)
    status = Application.Status.ACTIVE if active else Application.Status.DISABLED
    if current.status != status:
        current.status = status
        current.save(update_fields=["status"])
        record_change("application.enabled" if active else "application.disabled", actor, current)


@transaction.atomic
def set_first_party(actor: User, application: Application, first_party: bool) -> None:
    """Propia: el acceso muestra su nombre y no pide permiso a la persona (ADR-25).

    Solo quien gestiona las de toda la plataforma: la contraseña se pide en su nombre.
    """
    require(actor, Permission.APPLICATIONS_MANAGE)
    current = managed(actor, application)
    if current.first_party != first_party:
        current.first_party = first_party
        current.save(update_fields=["first_party"])
        record_change("application.updated", actor, current, first_party=first_party)


@transaction.atomic
def set_requires_resource(actor: Who, application: Application, required: bool) -> None:
    """Sin ``resource`` no se emite nada: para un servidor MCP (ADR-27)."""
    current = managed(actor, application)
    if current.requires_resource != required:
        current.requires_resource = required
        check_required_resource(current)
        current.save(update_fields=["requires_resource"])
        record_change("application.updated", actor, current, extra={"requires_resource": required})


def check_required_resource(application: Application) -> None:
    if application.requires_resource and not application.resource:
        raise ValidationError({"resource": ["Hace falta para poder exigirlo."]})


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


# Permisos de KronIAM para una aplicación (T5-08)


def used_by(actor: Who, organization: Organization) -> list[tuple[ApplicationAccess, bool]]:
    """Las aplicaciones que usa la organización, y si leen su directorio."""
    require(actor, Permission.APPLICATIONS_READ, organization)
    rows = (
        ApplicationAccess.objects.in_organization(organization)
        .select_related("application__organization")
        .order_by("application__name")
    )
    reading = set(
        ApplicationPermission.objects.filter(
            access__in=rows, permission=ApplicationPermission.Code.MEMBERS_READ
        ).values_list("access_id", flat=True)
    )
    return [(row, row.pk in reading) for row in rows]


@transaction.atomic
def grant_permission(
    actor: User, organization: Organization, application: Application, permission: str
) -> None:
    """La organización deja a una aplicación que usa hacer algo en ella.

    Solo quien gestiona sus aplicaciones y tiene ese mismo permiso en ella: nadie da lo que
    no tiene.
    """
    code = ApplicationPermission.Code(permission)
    require(actor, Permission.APPLICATIONS_MANAGE, organization)
    require(actor, Permission(code.value), organization)
    access = _access(organization, application)
    _, created = ApplicationPermission.objects.get_or_create(
        access=access, permission=code, defaults={"granted_by": actor}
    )
    if created:
        record_change(
            "application.permission_granted", actor, application, organization, permission=code
        )


@transaction.atomic
def revoke_permission(
    actor: User, organization: Organization, application: Application, permission: str
) -> None:
    code = ApplicationPermission.Code(permission)
    require(actor, Permission.APPLICATIONS_MANAGE, organization)
    access = _access(organization, application)
    if ApplicationPermission.objects.filter(access=access, permission=code).delete()[0]:
        record_change(
            "application.permission_revoked", actor, application, organization, permission=code
        )


def application_may(application: Application, permission: str, organization: Organization) -> bool:
    """Si la aplicación puede hacer eso en la organización, ahora.

    Las dos activas, la organización la usa y le dio el permiso.
    """
    return (
        application.status == Application.Status.ACTIVE
        and organization.status == Organization.Status.ACTIVE
        and ApplicationPermission.objects.filter(
            access__in=ApplicationAccess.objects.in_organization(organization).filter(
                application=application
            ),
            permission=permission,
        ).exists()
    )


def organizations_using(application: Application) -> QuerySet[Organization]:
    return Organization.objects.filter(application_accesses__application=application)


def members_for(organization: Organization) -> QuerySet[Membership]:
    """Su directorio para una aplicación: sin quien salió ni las cuentas eliminadas.

    ``directory_status`` es el de la membresía, o ``suspended`` si la cuenta lo está.
    """
    suspended = Q(status=Membership.Status.SUSPENDED) | Q(user__status=User.Status.SUSPENDED)
    return (
        Membership.objects.in_organization(organization)
        .exclude(status=Membership.Status.REVOKED)
        .exclude(user__status=User.Status.DELETED)
        .select_related("user")
        .annotate(
            directory_status=Case(
                When(suspended, then=Value("suspended")),
                default=F("status"),
                output_field=CharField(),
            )
        )
    )


def _access(organization: Organization, application: Application) -> ApplicationAccess:
    """Su uso de la aplicación. Si no la usa, no existe para ella."""
    access = (
        ApplicationAccess.objects.in_organization(organization)
        .filter(application=application)
        .first()
    )
    if access is None:
        raise PermissionDenied
    return access


# Cliente


@transaction.atomic
def add_client(
    actor: User,
    application: Application,
    name: str,
    kind: ClientKind,
    redirects: Iterable[str],
    logouts: Iterable[str] = (),
    *,
    expires_at: datetime | None = None,
    responsible: User | None = None,
    manages_kroniam: bool = False,
) -> tuple[Client, str]:
    """Devuelve el cliente y su secreto, que no se vuelve a ver. Sin él si es un frontend.

    Con ``manages_kroniam``, sus tokens son para la API de KronIAM y no para la de la aplicación.
    Así no puede nada: se lo da cada organización (``applications.administration``).
    """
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
        expires_at=expires_at,
        responsible=responsible,
        manages_kroniam=manages_kroniam,
    )
    check_machine(client)
    client.full_clean()
    client.save(force_insert=True)
    record_change("client.created", actor, current, client=client)
    return client, "" if kind == ClientKind.FRONTEND else secret


@transaction.atomic
def set_redirects(
    actor: User, client: Client, redirects: Iterable[str], logouts: Iterable[str] | None = None
) -> None:
    """Retornos tras entrar y, si se indican, tras salir."""
    current = managed_client(actor, client)
    current.redirect_uris = " ".join(redirects)
    if logouts is not None:
        current.post_logout_redirect_uris = " ".join(logouts)
    current.full_clean()
    current.save(update_fields=["redirect_uris", "post_logout_redirect_uris", "updated"])
    record_change("client.updated", actor, current.application, client=current)


@transaction.atomic
def renew_secret(actor: User, client: Client, keep: timedelta = timedelta()) -> str:
    """Secreto nuevo. El anterior vale ``keep`` más: por defecto, deja de valer en el acto."""
    current = managed_client(actor, client)
    if current.client_type != Client.CLIENT_CONFIDENTIAL:
        raise ValueError("Un frontend no tiene secreto.")
    secret: str = generate_client_secret()
    until = replace_secret(current, secret, keep)
    record_change("client.secret_renewed", actor, current.application, client=current, extra=until)
    return secret


def replace_secret(client: Client, secret: str, keep: timedelta) -> dict[str, str | bool]:
    """Va en la transacción de quien llama, que lo anota con lo que devuelve.

    Nunca valen más de dos: el que ya era anterior deja de valer.
    """
    if not timedelta() <= keep <= SECRET_OVERLAP:
        raise ValueError("El secreto anterior puede valer 24 horas como mucho.")
    client.previous_secret = client.client_secret if keep else ""
    client.previous_secret_until = until = timezone.now() + keep if keep else None
    client.client_secret = secret
    client.save(update_fields=["client_secret", *_PREVIOUS, "updated"])
    if until is None:
        # Pudo filtrarse: lo que se obtuvo con él tampoco vale.
        forget_tokens(client)
        return {}
    return {"previous_until": until.isoformat()}


_PREVIOUS = ("previous_secret", "previous_secret_until")


@transaction.atomic
def forget_previous_secret(actor: User, client: Client) -> None:
    """El anterior deja de valer ya, sin esperar a su plazo."""
    current = managed_client(actor, client)
    if not current.previous_secret:
        return
    current.previous_secret, current.previous_secret_until = "", None
    current.save(update_fields=[*_PREVIOUS, "updated"])
    forget_tokens(current)
    record_change("client.previous_secret_ended", actor, current.application, client=current)


@transaction.atomic
def set_client_enabled(actor: Who, client: Client, enabled: bool) -> None:
    current = managed_client(actor, client)
    if current.enabled != enabled:
        current.enabled = enabled
        if enabled:
            check_machine(current)
        current.save(update_fields=["enabled", "updated"])
        forget_tokens(current)
        action = "client.enabled" if enabled else "client.disabled"
        record_change(action, actor, current.application, client=current)


def check_machine(client: Client) -> None:
    """Lo que un servicio o un agente necesita para estar activo ahora."""
    problems: dict[str, list[str]] = {}
    if client.manages_kroniam and not client.is_machine:
        problems["manages_kroniam"] = ["Solo lo administra un servicio o un agente."]
    elif client.is_machine and not (client.manages_kroniam or client.application.resource):
        problems["kind"] = ["La aplicación no tiene API: ponle antes un identificador de recurso."]
    if client.expires_at and not client.is_machine:
        problems["expires_at"] = ["Solo caduca un servicio o un agente."]
    elif client.expired:
        problems["expires_at"] = ["Tiene que ser una fecha futura."]
    if client.kind != ClientKind.AGENT:
        if client.responsible_id:
            problems["responsible"] = ["Solo un agente lleva responsable."]
    else:
        if client.expires_at is None:
            problems["expires_at"] = ["Un agente siempre caduca. Después se renueva."]
        elif client.expires_at > timezone.now() + AGENT_LIFETIME + timedelta(days=1):
            problems["expires_at"] = [f"Como mucho, {AGENT_LIFETIME.days} días."]
        if not client.answered_for:
            problems["responsible"] = [
                "Un agente necesita como responsable a un miembro activo de la organización."
            ]
    if problems:
        raise ValidationError(problems)


def forget_tokens(client: Client) -> None:
    """Lo emitido a un servicio o agente deja de valer, y no vuelve si se activa otra vez."""
    if client.is_machine:
        get_access_token_model().objects.filter(application=client).delete()


def _reject_duplicates(application: Application) -> None:
    """El código y el recurso son únicos en la instancia. La base lo impide además."""
    everywhere = Application.objects.across_organizations()
    repeated = {}
    if everywhere.filter(code=application.code).exists():
        repeated["code"] = ["Ya lo usa otra aplicación."]
    if resource_taken(application):
        repeated["resource"] = ["Ya lo usa otra aplicación."]
    if repeated:
        raise ValidationError(repeated)


def resource_taken(application: Application) -> bool:
    """Si otra lo usa, también escrito de otra forma: los de antes de la 1.1 se conservan."""
    if not application.resource:
        return False
    others = Application.objects.across_organizations().exclude(pk=application.pk)
    wanted = canonical(application.resource)
    return any(canonical(value) == wanted for value in others.values_list("resource", flat=True))


def managed(actor: Who, application: Application) -> Application:
    """La aplicación tal como está ahora, si ``actor`` puede cambiarla."""
    require(actor, Permission.APPLICATIONS_MANAGE, application.organization)
    owned = Application.objects.in_organization(application.organization)
    return owned.select_for_update().get(pk=application.pk)


def managed_client(actor: Who, client: Client) -> Client:
    application = managed(actor, client.application)
    return Client.objects.get(pk=client.pk, application=application)


def _give(actor: Who, application: Application, organization: Organization) -> None:
    accesses = ApplicationAccess.objects.in_organization(organization)
    if not accesses.filter(application=application).exists():
        ApplicationAccess.objects.create(application=application, organization=organization)
        record_change("application.given", actor, application, organization)


def record_change(
    action: str,
    actor: Who,
    application: Application,
    organization: Organization | None = None,
    *,
    client: Client | None = None,
    role: str | None = None,
    permission: str | None = None,
    first_party: bool | None = None,
    extra: dict[str, str | bool] | None = None,
) -> None:
    metadata: dict[str, str | bool] | None = None
    if client:
        metadata = {"client_id": client.client_id}
    elif role:
        metadata = {"role": role}
    elif permission:
        metadata = {"permission": str(permission)}
    elif first_party is not None:
        metadata = {"first_party": first_party}
    record(
        action,
        actor=by(actor),
        target=("application", application.pk),
        organization_id=(organization or application.organization).pk,
        # ``client_id`` es público.
        metadata={**(metadata or {}), **(extra or {})},
    )
