"""Las carencias que se cierran heredando de DOT, sin bifurcarlo."""

from contextlib import nullcontext
from threading import Barrier

import pytest
from django.core.exceptions import ValidationError
from django.test import Client as Http
from oauth2_provider.models import AccessToken

from accounts.models import User
from dot.conftest import API, OTHER, params_of
from dot.extension import Validator
from dot.models import Client
from dot.settings import ISSUER
from dot.test_stock import claims_of, refresh_twice

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("resource", [None, OTHER, f"{API} {OTHER}"])
def test_only_a_registered_resource_is_accepted(extended, resource):
    params = params_of(extended.authorize(resource=resource)["Location"])
    assert params["error"] == "invalid_target"
    assert (params["state"], params["iss"]) == ("s1", ISSUER)


def test_skipping_the_consent_applies_the_same_rule(new_app, configure):
    configure(OAUTH2_VALIDATOR_CLASS="dot.extension.Validator")
    app = new_app(extended=True, skip_authorization=True)
    good = app.browser.get("/extended/authorize", app.query())
    assert params_of(good["Location"])["code"]
    bad = app.browser.get("/extended/authorize", app.query(resource=OTHER))
    assert params_of(bad["Location"])["error"] == "invalid_target"


def test_a_service_needs_a_registered_resource(new_app, configure):
    configure(OAUTH2_VALIDATOR_CLASS="dot.extension.Validator")
    app = new_app(extended=True, authorization_grant_type=Client.GRANT_CLIENT_CREDENTIALS)
    for wrong in ({}, {"resource": OTHER}):
        answer = app.token(grant_type="client_credentials", **wrong)
        assert answer.json()["error"] == "invalid_target"
    assert not AccessToken.objects.exists()
    token = app.token(grant_type="client_credentials", resource=API).json()["access_token"]
    seen = app.introspect(token).json()
    assert (seen["aud"], seen["sub"]) == ([API], app.client.client_id)


def test_only_the_audience_can_read_the_token(extended, new_app):
    token = extended.tokens()["access_token"]
    seen = extended.introspect(token).json()
    assert seen["sub"] == str(extended.user.pk)
    assert (seen["iss"], seen["aud"]) == (ISSUER, [API])
    assert "username" not in seen
    assert new_app(extended=True, resources=[OTHER]).introspect(token).json() == {"active": False}
    assert Http().post("/extended/introspect", {"token": token}).status_code == 403


@pytest.mark.parametrize(
    ("uri", "valid"),
    [
        ("http://127.0.0.1:8000/callback", True),
        ("http://localhost:8000/callback", True),
        ("http://app.example.org/callback", False),
        ("miapp:/callback", False),
    ],
)
def test_http_is_only_for_this_machine(new_app, uri, valid):
    with nullcontext() if valid else pytest.raises(ValidationError):
        app = new_app(redirect_uris=uri)
        assert params_of(app.authorize(redirect_uri=uri)["Location"])["code"]


def test_errors_of_the_token_endpoint_are_json(extended):
    answer = extended.redeem(extended.code(), resource=OTHER)
    assert answer.json()["error"] == "invalid_target"
    assert answer["Cache-Control"] == "no-store"


def test_a_suspended_user_loses_everything_at_once(extended):
    code, data = extended.code(), extended.tokens()
    User.objects.filter(pk=extended.user.pk).update(status=User.Status.SUSPENDED)
    assert extended.introspect(data["access_token"]).json() == {"active": False}
    assert extended.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"
    assert extended.redeem(code).json()["error"] == "invalid_grant"


def test_the_email_needs_its_scope(extended):
    assert "email" not in claims_of(extended.tokens()["id_token"])[1]
    with_email = claims_of(extended.tokens(scope="openid email")["id_token"])[1]
    assert with_email["email"] == extended.user.email


class Together(Validator):
    barrier = None

    def save_bearer_token(self, *args, **kwargs):
        if Together.barrier:
            Together.barrier.wait(20)
        super().save_bearer_token(*args, **kwargs)


@pytest.mark.django_db(transaction=True)
def test_only_one_of_two_simultaneous_refreshes_wins(extended, configure):
    token = extended.tokens()["refresh_token"]
    configure(OAUTH2_VALIDATOR_CLASS="dot.test_extension.Together")
    Together.barrier = Barrier(2)
    try:
        answers = refresh_twice(extended, token)
    finally:
        Together.barrier = None
    assert [status for status, _ in answers] == [200, 400]
    assert answers[0][1]["access_token"]
    assert answers[1][1]["error"] == "invalid_grant"
