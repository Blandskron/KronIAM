import logging
from collections.abc import Iterator
from unittest.mock import patch

import pytest
from django.db import OperationalError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.test import Client, override_settings
from django.urls import path

from core.config import load
from core.logs import trace_id
from installation.services import Status

PROXIED = load({"KRONIAM_TRUSTED_PROXIES": "10.0.0.0/8"})


def echo(request: HttpRequest) -> HttpResponse:
    return JsonResponse(
        {
            "client": request.META["REMOTE_ADDR"],
            "secure": request.is_secure(),
            "host": request.get_host(),
            "forwarded": sorted(n for n in request.META if "FORWARDED" in n),
        }
    )


urlpatterns = [path("echo", echo)]


@pytest.fixture
def client() -> Iterator[Client]:
    with (
        override_settings(ROOT_URLCONF=__name__, KRONIAM=PROXIED, ALLOWED_HOSTS=["localhost"]),
        patch("installation.middleware.status", return_value=Status.INITIALIZED),
    ):
        yield Client(headers={"host": "localhost"}, raise_request_exception=False)


FORWARDED = {
    "x-forwarded-for": "198.51.100.7",
    "x-forwarded-proto": "https",
    "x-forwarded-host": "malo.example",
    "forwarded": "for=198.51.100.7;proto=https",
}


def test_untrusted_forwarded_headers_are_ignored(client: Client) -> None:
    seen = client.get("/echo", headers=FORWARDED, REMOTE_ADDR="192.0.2.1").json()

    assert seen == {
        "client": "192.0.2.1",
        "secure": False,
        "host": "localhost",
        "forwarded": [],
    }


def test_trusted_proxy_sets_client_and_scheme_but_not_host(client: Client) -> None:
    seen = client.get("/echo", headers=FORWARDED, REMOTE_ADDR="10.0.0.1").json()

    assert seen == {
        "client": "198.51.100.7",
        "secure": True,
        "host": "localhost",
        "forwarded": ["HTTP_X_FORWARDED_PROTO"],
    }


@pytest.mark.parametrize(
    ("forwarded_for", "expected"),
    [
        ("203.0.113.9, 198.51.100.7", "198.51.100.7"),
        ("203.0.113.9, 198.51.100.7, 10.0.0.2", "198.51.100.7"),
        ("198.51.100.7, basura, 10.0.0.2", "10.0.0.2"),
        ("", "10.0.0.1"),
    ],
)
def test_client_cannot_forge_its_address(client: Client, forwarded_for: str, expected: str) -> None:
    headers = {"x-forwarded-for": forwarded_for}
    seen = client.get("/echo", headers=headers, REMOTE_ADDR="10.0.0.1").json()

    assert seen["client"] == expected


def test_proto_forged_by_the_client_is_ignored(client: Client) -> None:
    headers = {"x-forwarded-proto": "https, http"}

    assert not client.get("/echo", headers=headers, REMOTE_ADDR="10.0.0.1").json()["secure"]


TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (f"00-{TRACE}-00f067aa0ba902b7-01", TRACE),
        (f"00-{TRACE.upper()}-00f067aa0ba902b7-01", None),
        (f"00-{'0' * 32}-00f067aa0ba902b7-01", None),
        (f"00-{TRACE}-{'0' * 16}-01", None),
        (f"ff-{TRACE}-00f067aa0ba902b7-01", None),
        (f"00-{TRACE}-00f067aa0ba902b7-01-ana@example.org", None),
        ("token=centinela", None),
        (None, None),
    ],
)
def test_the_trace_of_the_caller_is_logged_only_if_well_formed(
    client: Client, header: str | None, expected: str | None
) -> None:
    seen: list[str | None] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            seen.append(trace_id.get())

    logger, handler = logging.getLogger("kroniam.request"), Keep()
    logger.addHandler(handler)
    try:
        client.get("/echo", headers={"traceparent": header} if header else {})
    finally:
        logger.removeHandler(handler)

    assert seen == [expected]
    assert trace_id.get() is None


@pytest.mark.parametrize("target", ["/echo", "/no-existe"])
def test_unknown_host_gets_400(client: Client, target: str) -> None:
    assert client.get(target, headers={"host": "malo.example"}).status_code == 400


@pytest.mark.django_db
def test_health_is_ok_for_any_host() -> None:
    client = Client(headers={"host": "10.2.3.4:8000"})

    for target in ("/health/live", "/health/ready"):
        response = client.get(target)
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert "no-store" in response["Cache-Control"]
        assert client.post(target).status_code == 405


@pytest.mark.django_db
def test_ready_fails_with_pending_migrations() -> None:
    with patch("core.health.MigrationExecutor.migration_plan", return_value=[("x", False)]):
        assert Client().get("/health/ready").status_code == 503


@override_settings(KRONIAM_KEYS=None)
def test_ready_fails_without_keys() -> None:
    assert Client().get("/health/ready").status_code == 503


def test_ready_does_not_explain_the_failure() -> None:
    with patch("core.health.MigrationExecutor", side_effect=OperationalError("db.interna")):
        response = Client().get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
