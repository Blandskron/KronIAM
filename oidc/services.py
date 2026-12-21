from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from oauth2_provider.models import AccessToken, IDToken

from accounts.models import User
from applications.models import Client
from audit.services import CLI, Actor, record
from core import signing
from core.models import SigningKey
from oidc.models import AuthorizationCode, Consent
from oidc.settings import SCOPES


@dataclass(frozen=True)
class Grant:
    """Permiso dado a una aplicación, para mostrarlo a su dueño."""

    consent: Consent
    descriptions: list[str]


def has_consent(user: User, client: Client, scopes: list[str]) -> bool:
    consent = Consent.objects.filter(user=user, client=client).first()
    return consent is not None and set(scopes) <= consent.scopes


def give_consent(user: User, client: Client, scopes: list[str]) -> None:
    """Suma los alcances a los ya aceptados. Va en la transacción de quien llama."""
    consent = Consent.objects.filter(user=user, client=client).first()
    accepted = " ".join(sorted({*scopes, *(consent.scopes if consent else ())}))
    Consent.objects.update_or_create(user=user, client=client, defaults={"scope": accepted})
    _record("consent.granted", user, client, scope=accepted)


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
    for model in (AuthorizationCode, AccessToken, IDToken):
        model.objects.filter(user=user, application=client).delete()
    _record("consent.revoked", user, client)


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


def record_entry(user: User, client: Client) -> None:
    _record("application.entered", user, client)
