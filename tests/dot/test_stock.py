"""Qué hace DOT 3.4.2 con los ajustes seguros. Las carencias llevan ``gap`` en el nombre."""

import json
from threading import Barrier, Thread

import pytest
from django.contrib.auth.hashers import identify_hasher
from django.core.checks import run_checks
from django.db import connection
from django.test import Client as Http
from jwcrypto import jwk, jwt
from oauth2_provider.models import AccessToken, Grant, RefreshToken
from oauth2_provider.oauth2_validators import OAuth2Validator
from oauth2_provider.settings import oauth2_settings

from accounts.models import User
from dot.conftest import API, CALLBACK, OTHER, params_of
from dot.keys import new_key
from dot.models import Client
from dot.settings import ISSUER

pytestmark = pytest.mark.django_db


def claims_of(id_token):
    keys = jwk.JWKSet.from_json(Http().get("/oauth/jwks.json").content.decode())
    token = jwt.JWT(jwt=id_token, key=keys, algs=["RS256"])
    return json.loads(token.header), json.loads(token.claims)


def error_of(response):
    """El flujo implícito devuelve el error en el fragmento."""
    return params_of(response["Location"].replace("#", "?"))["error"]


# Ajustes y descubrimiento


def test_the_security_checks_have_nothing_to_say():
    found = run_checks(include_deployment_checks=True)
    assert [m for m in found if str(m.id).startswith("oauth2_provider")] == []


def test_discovery_publishes_the_root_issuer_and_only_what_is_allowed():
    data = Http().get("/.well-known/openid-configuration", HTTP_HOST="localhost").json()
    assert data["issuer"] == ISSUER
    assert {v.startswith(ISSUER) for k, v in data.items() if k.endswith(("_endpoint", "_uri"))} == {
        True
    }
    assert data["response_types_supported"] == ["code"]
    assert data["code_challenge_methods_supported"] == ["S256"]
    assert data["authorization_response_iss_parameter_supported"] is True
    oauth = Http().get("/.well-known/oauth-authorization-server", HTTP_HOST="localhost").json()
    assert oauth["issuer"] == ISSUER
    assert set(oauth["grant_types_supported"]) == {
        "authorization_code",
        "refresh_token",
        "client_credentials",
    }


def test_gap_without_a_configured_issuer_it_comes_from_the_request(configure):
    configure(OIDC_ISS_ENDPOINT=lambda: None)
    data = Http().get("/.well-known/openid-configuration", HTTP_HOST="127.0.0.1").json()
    assert data["issuer"] == "http://127.0.0.1"


def test_gap_a_setting_is_read_once_until_reload(configure):
    current = ["https://uno.example.org"]
    configure(OIDC_ISS_ENDPOINT=lambda: current[0])
    assert oauth2_settings.OIDC_ISS_ENDPOINT == "https://uno.example.org"
    current[0] = "https://dos.example.org"
    assert oauth2_settings.OIDC_ISS_ENDPOINT == "https://uno.example.org"
    oauth2_settings.reload()
    assert oauth2_settings.OIDC_ISS_ENDPOINT == "https://dos.example.org"


def test_gap_discovery_offers_hs256():
    data = Http().get("/.well-known/openid-configuration").json()
    assert data["id_token_signing_alg_values_supported"] == ["RS256", "HS256"]


# Código de autorización y PKCE


def test_the_code_flow_works_with_our_user(stock):
    back = stock.authorize()
    assert back["Location"].startswith(CALLBACK + "?")
    params = params_of(back["Location"])
    assert (params["state"], params["iss"]) == ("s1", ISSUER)
    data = stock.redeem(params["code"]).json()
    assert data["expires_in"] == 600
    header, claims = claims_of(data["id_token"])
    assert header["kid"]
    assert claims["iss"] == ISSUER
    assert claims["aud"] == stock.client.client_id
    assert claims["sub"] == str(stock.user.pk)
    assert claims["nonce"] == "n1"
    assert claims["exp"] - claims["iat"] in range(299, 302)
    assert stock.user.email not in json.dumps(claims)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"code_challenge": None, "code_challenge_method": None}, "invalid_request"),
        ({"code_challenge": "v" * 64, "code_challenge_method": "plain"}, "invalid_request"),
        # RFC 7636: sin método es ``plain``.
        ({"code_challenge": "v" * 64, "code_challenge_method": None}, "invalid_request"),
        ({"response_type": "token"}, "unauthorized_client"),
        ({"response_type": "id_token"}, "unauthorized_client"),
        ({"scope": "openid admin"}, "invalid_scope"),
    ],
)
def test_an_unsafe_request_is_rejected(stock, changes, error):
    assert error_of(stock.authorize(**changes)) == error
    assert not Grant.objects.exists()


@pytest.mark.parametrize("grant", [Client.GRANT_IMPLICIT, Client.GRANT_PASSWORD])
def test_a_client_registered_for_a_forbidden_grant_cannot_use_it(new_app, grant):
    app = new_app(authorization_grant_type=grant)
    assert error_of(app.authorize(response_type="token")) == "unauthorized_client"
    answer = app.token(grant_type="password", username=app.user.email, password="x")  # noqa: S106
    assert answer.status_code in {400, 401}
    assert not AccessToken.objects.exists()


@pytest.mark.parametrize(
    "uri",
    [
        CALLBACK + "/",
        CALLBACK + "?a=1",
        CALLBACK + "#a",
        "http://app.example.org/callback",
        "https://app.example.org:8443/callback",
        "https://x@app.example.org/callback",
        "https://app.example.org.evil.org/callback",
    ],
)
def test_the_redirect_has_to_be_exact(stock, uri):
    response = stock.authorize(redirect_uri=uri)
    assert response.status_code == 400
    assert "Location" not in response


def test_gap_a_loopback_address_accepts_any_port(new_app):
    """RFC 8252 lo pide para programas de escritorio; ``localhost`` sí es exacto."""
    app = new_app(redirect_uris="http://127.0.0.1:8000/cb http://localhost:8000/cb")
    assert app.authorize(redirect_uri="http://127.0.0.1:9999/cb").status_code == 302
    assert app.authorize(redirect_uri="http://localhost:9999/cb").status_code == 400


def test_a_public_client_works_without_a_secret(new_app):
    app = new_app(client_type=Client.CLIENT_PUBLIC)
    app.secret = ""
    data = app.tokens()
    assert app.refresh(data["refresh_token"]).status_code == 200
    # Sin secreto no puede consultar tokens.
    assert app.introspect(data["access_token"]).status_code == 403


def test_the_code_works_once_and_with_its_verifier_and_redirect(stock):
    assert stock.redeem(stock.code(), code_verifier="x" * 64).json()["error"] == "invalid_grant"
    other = stock.redeem(stock.code(), redirect_uri=CALLBACK + "2")
    assert other.json()["error"] in {"invalid_grant", "invalid_request"}
    code = stock.code()
    first = stock.redeem(code).json()
    assert stock.redeem(code).json()["error"] == "invalid_grant"
    # Carencia: RFC 6749 aconseja retirar lo emitido con un código repetido.
    assert stock.introspect(first["access_token"]).json()["active"] is True


def test_a_code_of_another_client_is_rejected(stock, new_app):
    assert new_app().redeem(stock.code()).json()["error"] == "invalid_grant"


def test_gap_an_error_response_has_no_issuer(stock):
    denied = stock.browser.post("/oauth/authorize", stock.query())
    params = params_of(denied["Location"])
    assert params["error"] == "access_denied"
    assert "iss" not in params


# Qué queda guardado


def test_secrets_and_tokens_are_not_stored(stock):
    data = stock.tokens(scope="openid offline_access")
    stock.client.refresh_from_db()
    assert identify_hasher(stock.client.client_secret).algorithm == "argon2"
    assert AccessToken.objects.get().token == ""
    assert RefreshToken.objects.get().token == ""
    assert data["access_token"]
    assert data["refresh_token"]


def test_gap_the_code_is_stored_as_is(stock):
    code = stock.code()
    assert Grant.objects.get().code == code


# Recursos y audiencia


def test_the_audience_follows_the_resource(stock):
    token = stock.tokens()["access_token"]
    assert stock.introspect(token).json()["aud"] == [API]


def test_the_token_request_cannot_widen_the_resource(stock):
    refresh = stock.tokens()["refresh_token"]
    for answer in (
        stock.redeem(stock.code(), resource=OTHER),
        stock.refresh(refresh, resource=OTHER),
    ):
        assert answer.status_code == 400
        assert json.loads(answer.content)["error"] == "invalid_target"
        # Carencia: el cuerpo es JSON, pero lo anuncia como HTML.
        assert answer["Content-Type"].startswith("text/html")


def test_gap_any_resource_is_accepted_and_none_means_all(stock):
    foreign = stock.tokens(resource=OTHER)["access_token"]
    assert stock.introspect(foreign).json()["aud"] == [OTHER]
    free = stock.tokens(resource=None)["access_token"]
    assert "aud" not in stock.introspect(free).json()
    # Y sin recurso en la autorización, el canje puede elegir cualquiera.
    late = stock.redeem(stock.code(resource=None), resource=OTHER).json()["access_token"]
    assert stock.introspect(late).json()["aud"] == [OTHER]


def test_gap_userinfo_rejects_a_token_for_an_api(stock):
    def ask(token):
        header = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        return Http().get("/oauth/userinfo", **header).status_code

    assert ask(stock.tokens(resource=None)["access_token"]) == 200
    assert ask(stock.tokens()["access_token"]) == 401


# Introspección, renovación y revocación


def test_gap_any_client_reads_any_token_and_the_email(stock, new_app):
    seen = new_app(resources=[OTHER]).introspect(stock.tokens()["access_token"]).json()
    assert seen["active"] is True
    assert seen["username"] == stock.user.email
    assert {"sub", "iss"}.isdisjoint(seen)


def test_reusing_a_refresh_token_revokes_the_family(stock):
    first = stock.tokens()
    second = stock.refresh(first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert stock.introspect(first["access_token"]).json() == {"active": False}
    assert stock.introspect(second["access_token"]).json()["active"] is True
    assert stock.refresh(first["refresh_token"]).json()["error"] == "invalid_grant"
    assert stock.introspect(second["access_token"]).json() == {"active": False}
    assert stock.refresh(second["refresh_token"]).json()["error"] == "invalid_grant"


def test_revoking_the_access_token_revokes_its_refresh_token(stock):
    data = stock.tokens()
    secret = {"client_id": stock.client.client_id, "client_secret": stock.secret}
    Http().post("/oauth/revoke", secret | {"token": data["access_token"]})
    assert stock.introspect(data["access_token"]).json() == {"active": False}
    assert stock.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"


def test_gap_a_suspended_user_keeps_everything(stock):
    code, data = stock.code(), stock.tokens()
    User.objects.filter(pk=stock.user.pk).update(status=User.Status.SUSPENDED)
    assert stock.introspect(data["access_token"]).json()["active"] is True
    assert stock.refresh(data["refresh_token"]).status_code == 200
    assert stock.redeem(code).status_code == 200


def test_a_disabled_client_cannot_ask_for_tokens(stock):
    code, data = stock.code(), stock.tokens()
    Client.objects.update(enabled=False)
    assert stock.redeem(code).status_code == 401
    assert stock.refresh(data["refresh_token"]).status_code == 401


class Together(OAuth2Validator):
    """Hace que dos renovaciones se validen antes de que ninguna guarde."""

    barrier = None

    def save_bearer_token(self, *args, **kwargs):
        if Together.barrier:
            Together.barrier.wait(20)
        super().save_bearer_token(*args, **kwargs)


def refresh_twice(app, token):
    answers = []

    def run():
        try:
            response = app.refresh(token)
            answers.append((response.status_code, json.loads(response.content)))
        except AccessToken.DoesNotExist:
            # En un servidor, una respuesta 500.
            answers.append((500, {}))
        finally:
            connection.close()

    threads = [Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return sorted(answers, key=lambda answer: answer[0])


@pytest.mark.django_db(transaction=True)
def test_gap_the_second_of_two_simultaneous_refreshes_fails_with_500(stock, configure):
    token = stock.tokens()["refresh_token"]
    configure(OAUTH2_VALIDATOR_CLASS="dot.test_stock.Together")
    Together.barrier = Barrier(2)
    try:
        answers = refresh_twice(stock, token)
    finally:
        Together.barrier = None
    assert [status for status, _ in answers] == [200, 500]


# Claves


def test_rotating_the_key_keeps_the_current_id_tokens(stock, configure, settings):
    old_key = settings.OAUTH2_PROVIDER["OIDC_RSA_PRIVATE_KEY"]
    old = stock.tokens()["id_token"]
    new = new_key()
    configure(OIDC_RSA_PRIVATE_KEY=lambda: new, OIDC_RSA_PRIVATE_KEYS_INACTIVE=[old_key])
    recent = stock.tokens()["id_token"]
    assert claims_of(old)[0]["kid"] != claims_of(recent)[0]["kid"]
    # Carencia: DOT solo reconoce los firmados con la clave actual (T3-10).
    assert OAuth2Validator()._load_id_token(recent) is not None
    assert OAuth2Validator()._load_id_token(old) is None


# Lo que no trae


@pytest.mark.parametrize(
    "grant",
    [
        "urn:ietf:params:oauth:grant-type:token-exchange",
        "urn:ietf:params:oauth:grant-type:jwt-bearer",
    ],
)
def test_there_is_no_token_exchange_nor_jwt_grant(stock, grant):
    assert stock.token(grant_type=grant).json()["error"] == "unsupported_grant_type"


def test_there_is_no_private_key_jwt(stock):
    kind = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
    answer = Http().post(
        "/oauth/token",
        {
            "client_id": stock.client.client_id,
            "client_assertion_type": kind,
            "client_assertion": "a.b.c",
            "grant_type": "authorization_code",
            "code": stock.code(),
        },
    )
    assert answer.json()["error"] == "invalid_client"
