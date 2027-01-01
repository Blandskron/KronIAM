import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.test import Client, override_settings
from django.urls import path

from accounts.models import User
from audit.models import AppendOnlyError, AuditEvent
from audit.services import ANONYMOUS, CLI, SYSTEM, Actor, ActorType, Outcome, record
from core.logs import HIDDEN
from installation.services import Status

SENTINEL = "centinela-5e1d"


@transaction.atomic
def auditing_view(request: HttpRequest) -> HttpResponse:
    record("test.viewed", actor=ANONYMOUS)
    return HttpResponse()


urlpatterns = [path("audited", auditing_view)]


# Transacción


@pytest.mark.django_db(transaction=True)
def test_event_shares_the_fate_of_its_operation() -> None:
    def create(email: str) -> None:
        user = User.objects.create_user(email)
        record("user.created", actor=CLI, subject_id=user.pk)

    @transaction.atomic
    def create_and_fail() -> None:
        create("ana@x.org")
        raise ZeroDivisionError

    with pytest.raises(ZeroDivisionError):
        create_and_fail()
    assert not User.objects.exists()
    assert not AuditEvent.objects.exists()

    with transaction.atomic():
        create("ana@x.org")
    assert AuditEvent.objects.get().subject_id == User.objects.get().pk


@pytest.mark.django_db(transaction=True)
def test_operation_is_reverted_if_its_event_fails() -> None:
    @transaction.atomic
    def create() -> None:
        User.objects.create_user("ana@x.org")
        # Sin identificador: la base lo rechaza.
        record("user.created", actor=Actor(ActorType.USER))

    with pytest.raises(IntegrityError):
        create()

    assert not User.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_event_without_a_transaction_is_rejected() -> None:
    with pytest.raises(RuntimeError, match="transacción"):
        record("user.created", actor=CLI)

    assert not AuditEvent.objects.exists()


# Solo inserción


def replace(event: AuditEvent) -> None:
    AuditEvent(id=event.pk, action="x.y", outcome="success", actor_type="cli").save()


def modify(event: AuditEvent, **options: Any) -> None:
    event.action = "x.y"
    event.save(**options)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "operation",
    [
        modify,
        lambda e: modify(e, update_fields=["action"]),
        lambda e: modify(e, force_update=True),
        lambda e: modify(e, force_insert=True),
        lambda e: e.delete(),
        lambda e: AuditEvent.objects.update(action="x.y"),
        lambda e: AuditEvent.objects.filter(pk=e.pk).update(action="x.y"),
        lambda e: AuditEvent.objects.all().delete(),
        lambda e: AuditEvent.objects.bulk_update([e], ["action"]),
        lambda e: AuditEvent.objects.bulk_create([e]),
        lambda e: AuditEvent.objects.update_or_create(pk=e.pk, defaults={"action": "x.y"}),
    ],
)
def test_event_cannot_be_changed_or_deleted(operation: Callable[[AuditEvent], Any]) -> None:
    event = record("user.created", actor=CLI)

    with pytest.raises(AppendOnlyError):
        operation(event)

    assert AuditEvent.objects.get().action == "user.created"


@pytest.mark.django_db
def test_event_cannot_be_replaced_by_another_with_its_id() -> None:
    event = record("user.created", actor=CLI)

    with pytest.raises(IntegrityError), transaction.atomic():
        replace(event)

    assert AuditEvent.objects.get().action == "user.created"


# Contenido


@pytest.mark.django_db
@pytest.mark.parametrize("through", ["service", "model"])
def test_sensitive_metadata_is_hidden_at_any_depth(through: str) -> None:
    identifier = uuid.uuid4()
    metadata = {
        "password": SENTINEL,
        "changes": [{"smtp": {"clientSecret": SENTINEL, "host": "mail.example.org"}}],
        "note": f"token={SENTINEL}",
        "role_id": identifier,
        "until": datetime(2027, 1, 2, tzinfo=UTC),
        "count": 3,
    }
    if through == "service":
        record("config.changed", actor=CLI, metadata=metadata)
    else:
        AuditEvent.objects.create(
            action="config.changed", outcome="success", actor_type="cli", metadata=metadata
        )

    assert AuditEvent.objects.get().metadata == {
        "password": HIDDEN,
        "changes": [{"smtp": {"clientSecret": HIDDEN, "host": "mail.example.org"}}],
        "note": f"token={HIDDEN}",
        "role_id": str(identifier),
        "until": "2027-01-02T00:00:00+00:00",
        "count": 3,
    }
    assert metadata["password"] == SENTINEL


@pytest.mark.django_db
def test_event_describes_who_did_what() -> None:
    actor, organization, role = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    record(
        "role.granted",
        actor=Actor.user(actor),
        outcome=Outcome.DENIED,
        target=("role", role),
        organization_id=organization,
    )

    event = AuditEvent.objects.get()
    assert (event.actor_type, event.actor_id) == ("user", actor)
    assert (event.action, event.outcome) == ("role.granted", "denied")
    assert (event.target_type, event.target_id) == ("role", str(role))
    assert event.organization_id == organization
    assert event.correlation_id == ""


@pytest.mark.django_db
@pytest.mark.parametrize("actor", [CLI, SYSTEM, ANONYMOUS])
def test_only_users_have_an_identifier(actor: Actor) -> None:
    record("test.done", actor=actor)

    with pytest.raises(IntegrityError), transaction.atomic():
        record("test.done", actor=Actor(actor.type, uuid.uuid4()))


@pytest.mark.django_db
def test_a_service_and_an_agent_are_named_by_their_client() -> None:
    """Y de un agente se sabe quién responde. Lo impide la base, no solo el código."""
    someone = uuid.uuid4()
    record("test.done", actor=Actor(ActorType.SERVICE, client="c1"))
    record("test.done", actor=Actor(ActorType.AGENT, client="c2", responsible=someone))
    found = AuditEvent.objects.order_by("id").values_list("actor_client", "responsible_id")
    assert list(found) == [("c1", None), ("c2", someone)]
    for wrong in (
        Actor(ActorType.SERVICE),
        Actor(ActorType.SERVICE, client="c1", responsible=someone),
        Actor(ActorType.SERVICE, someone, client="c1"),
        Actor(ActorType.AGENT, client="c2"),
        Actor(ActorType.AGENT, responsible=someone),
        Actor(ActorType.USER, someone, client="c1"),
        Actor(ActorType.CLI, responsible=someone),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            record("test.done", actor=wrong)


@pytest.mark.django_db
@pytest.mark.parametrize("action", ["", "created", "User.created", "user.", "user created.x"])
def test_malformed_action_is_rejected(action: str) -> None:
    with pytest.raises(ValueError, match="no válida"):
        record(action, actor=CLI)


@pytest.mark.django_db
@override_settings(ROOT_URLCONF=__name__)
def test_event_is_correlated_with_its_request() -> None:
    with patch("installation.middleware.status", return_value=Status.INITIALIZED):
        client = Client(headers={"host": "localhost"})
        first, second = (client.get("/audited") for _ in range(2))

    found = set(AuditEvent.objects.values_list("correlation_id", flat=True))
    assert found == {first["X-Request-ID"], second["X-Request-ID"]}
    assert len(found) == 2
