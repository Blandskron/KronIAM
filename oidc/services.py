import hashlib
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from oauth2_provider.models import AccessToken, IDToken, RefreshToken

from accounts.models import User
from applications import machines, roles
from applications.models import Application, Client
from applications.permissions import given_by
from applications.services import can_use_in, organizations_using
from audit.services import ANONYMOUS, CLI, Actor, Outcome, record
from core import limits, signing
from core.models import SigningKey
from installation.services import public_url
from oidc.models import AuthorizationCode, Consent, TokenOrganization, access_of
from oidc.settings import SCOPES
from oidc.validator import ONE_FACTOR, TWO_FACTORS, api_audience
from organizations.models import Organization

MISDIRECTED = limits.Limit("token-misdirected", 1, timedelta(hours=1))


@dataclass(frozen=True)
class Grant:
    """Permiso dado a una aplicación, para mostrarlo a su dueño."""

    consent: Consent
    descriptions: list[str]


def has_consent(user: User, client: Client, scopes: list[str]) -> bool:
    consent = Consent.objects.filter(user=user, client=client).first()
    return consent is not None and set(scopes) <= consent.scopes


def skips_consent(client: Client, redirect_uri: str) -> bool:
    """Una aplicación propia no pide permiso: quien opera la plataforma responde de ella.

    Un frontend que vuelve por ``http`` a la propia máquina sí: cualquier programa puede
    escuchar en ese puerto (RFC 8252, 8.6).
    """
    impostor = client.kind == Client.Kind.FRONTEND and redirect_uri.startswith("http:")
    return client.application.first_party and not impostor


def last_organization(
    user: User, client: Client, choices: list[Organization]
) -> Organization | None:
    """La elegida la última vez, si todavía es una de las que sirven."""
    chosen = (
        Consent.objects.filter(user=user, client=client)
        .values_list("last_organization", flat=True)
        .first()
    )
    return next((o for o in choices if o.pk == chosen), None)


def give_consent(user: User, client: Client, scopes: list[str], organization: Organization) -> None:
    """Suma los alcances a los ya aceptados. Va en la transacción de quien llama."""
    consent = Consent.objects.filter(user=user, client=client).first()
    accepted = " ".join(sorted({*scopes, *(consent.scopes if consent else ())}))
    Consent.objects.update_or_create(
        user=user,
        client=client,
        defaults={"scope": accepted, "last_organization": organization.pk},
    )
    _record("consent.granted", user, client, scope=accepted, organization=str(organization.pk))


def grants(user: User) -> list[Grant]:
    rows = Consent.objects.filter(user=user).select_related("client__application")
    return [
        Grant(row, [text for scope, text in SCOPES.items() if scope in row.scopes])
        for row in rows.order_by("client__application__name", "client__name")
    ]


@transaction.atomic
def revoke_consent(user: User, consent_id: UUID) -> None:
    """Retira el permiso propio y lo ya emitido con él. La aplicación tendrá que pedirlo."""
    consent = Consent.objects.filter(pk=consent_id, user=user).first()
    if consent is None:
        return
    client = consent.client
    consent.delete()
    _withdraw(RefreshToken.objects.filter(user=user, application=client))
    for model in (AuthorizationCode, AccessToken, IDToken):
        model.objects.filter(user=user, application=client).delete()
    _record("consent.revoked", user, client)


def withdraw_tokens(user: User) -> None:
    """Lo emitido a la persona deja de valer, y no vuelve si se reactiva."""
    _withdraw(RefreshToken.objects.filter(user=user))
    AccessToken.objects.filter(user=user).delete()
    # Los ya canjeados se quedan: si vuelven, hay que reconocerlos.
    AuthorizationCode.objects.filter(user=user, used_at=None).delete()


def forget(user: User) -> None:
    """La baja es definitiva: tampoco queda a qué aplicaciones dio permiso."""
    Consent.objects.filter(user=user).delete()
    IDToken.objects.filter(user=user).delete()


def _withdraw(refresh: Any) -> None:
    """Revoca sin borrar: si alguien presenta una, se reconoce y se revoca su familia."""
    now = timezone.now()
    refresh.filter(revoked__isnull=True).update(revoked=now, updated=now)


def introspect(value: str, caller: Client) -> dict[str, Any]:
    """Contrato de introspección (docs/guias/contrato.md): solo para la aplicación de la audiencia.

    Lo que no se puede usar ahora responde igual que lo que no existe.
    """
    inactive = {"active": False}
    resource = caller.application.resource
    if "\0" in value or not resource:
        return inactive
    token = (
        AccessToken.objects.select_related(
            "user", "application__application", "kroniam_access__organization"
        )
        .filter(token_checksum=hashlib.sha256(value.encode()).hexdigest())
        .first()
    )
    if not (token and token.is_valid()):
        return inactive
    if resource not in token.resource:
        _note_misdirected(token, caller.application)
        return inactive
    if token.user is None:
        return _introspect_machine(token) or inactive
    user, application = token.user, token.application.application
    access = access_of(token)
    if access is None or not access.admitted:
        return inactive
    organization = access.organization
    if not can_use_in(user, application, organization):
        return inactive
    if not token.application.is_usable(None):
        return inactive
    codes = roles.codes(user, application, organization)
    return _active(token, str(user.pk), "person", organization, codes) | _login(access)


def _note_misdirected(token: Any, application: Application) -> None:
    """Una API recibió un token de otra: quien la llama se equivoca, o alguien lo reenvía.

    Una vez por hora para cada cliente y cada API, para que repetirlo no llene la auditoría.
    """
    client: Client = token.application
    if not limits.attempt(MISDIRECTED, f"{client.pk} {application.pk}").allowed:
        return
    with transaction.atomic():
        record(
            "token.misdirected",
            actor=ANONYMOUS,
            outcome=Outcome.DENIED,
            subject_id=token.user_id,
            target=("application", application.pk),
            organization_id=application.organization_id,
            metadata={"client_id": client.client_id},
        )


def _login(access: TokenOrganization) -> dict[str, Any]:
    """Cuándo y cómo entró la persona (RFC 9470), por si la API exige más en una operación.

    Renovar no lo cambia. Falta en lo emitido antes de guardarlo.
    """
    if access.authenticated_at is None:
        return {}
    return {
        "auth_time": int(access.authenticated_at.timestamp()),
        "acr": TWO_FACTORS if access.second_factor else ONE_FACTOR,
    }


def _introspect_machine(token: Any) -> dict[str, Any] | None:
    """Un servicio o un agente, en la organización dueña de la aplicación. ``sub`` es él."""
    client: Client = token.application
    organization = client.application.organization
    if (
        not client.has_roles
        or not client.is_usable(None)
        or not organizations_using(client.application).filter(pk=organization.pk).exists()
    ):
        return None
    codes = machines.role_codes(client)
    return _active(token, client.client_id, client.kind, organization, codes)


def _active(
    token: Any, sub: str, subject_type: str, organization: Organization, codes: list[str]
) -> dict[str, Any]:
    return {
        "active": True,
        "iss": public_url(),
        "sub": sub,
        "subject_type": subject_type,
        "aud": token.resource,
        "client_id": token.application.client_id,
        "scope": token.scope,
        "iat": int(token.created.timestamp()),
        "exp": int(token.expires.timestamp()),
        "organization": str(organization.pk),
        "roles": codes,
        "permissions": given_by(token.application.application, codes),
    }


def service_caller(value: str) -> Client | None:
    """El dueño de un token de credenciales de cliente vigente para KronIAM: una API, o un
    servicio o un agente que lo administra.

    Solo el que no es de una persona, con la audiencia de KronIAM y de un cliente que se
    puede usar. Qué puede hacer lo decide cada organización (``application_may`` y
    ``applications.administration``).
    """
    if "\0" in value:
        return None
    token = (
        AccessToken.objects.select_related("application__application__organization")
        .filter(token_checksum=hashlib.sha256(value.encode()).hexdigest(), user=None)
        .first()
    )
    if token is None or not token.is_valid() or api_audience() not in token.resource:
        return None
    client: Client = token.application
    if not (client.kind == Client.Kind.API or client.manages_kroniam):
        return None
    return client if client.is_usable(None) else None


@transaction.atomic
def rotate_key(*, compromised: bool) -> SigningKey:
    key = signing.rotate(compromised=compromised)
    record(
        "signing_key.rotated",
        actor=CLI,
        target=("signing_key", key.kid),
        metadata={"compromised": compromised},
    )
    return key


def _record(action: str, user: User, client: Client, **extra: str) -> None:
    record(
        action,
        actor=Actor.user(user.pk),
        subject_id=user.pk,
        target=("application", client.application_id),
        organization_id=client.application.organization_id,
        metadata={"client_id": client.client_id, **extra},
    )


def record_entry(user: User, client: Client, organization: Organization) -> None:
    _record("application.entered", user, client, organization=str(organization.pk))
