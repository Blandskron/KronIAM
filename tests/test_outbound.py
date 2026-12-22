"""Peticiones que no llegan a la red privada, con un servidor TLS de verdad."""

import http.server
import socket
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import requests
from smtp_box import certificate

from core import outbound


@dataclass
class Site:
    port: int
    ca: Path
    body: bytes = b'{"ok": true}'
    status: int = 200
    location: str = ""
    asked: list[str] = field(default_factory=list)

    def url(self, host: str = "127.0.0.1") -> str:
        return f"https://{host}:{self.port}/"


@pytest.fixture
def site(tmp_path: Path) -> Iterator[Site]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found.asked.append(self.path)
            self.send_response(found.status)
            if found.location:
                self.send_header("Location", found.location)
            self.send_header("Content-Length", str(len(found.body)))
            self.end_headers()
            self.wfile.write(found.body)

        def log_message(self, *args: object) -> None:
            pass

    context, ca = certificate(tmp_path)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        found = Site(server.server_address[1], ca)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield found
        server.shutdown()
        thread.join()


@pytest.mark.parametrize(
    "address",
    [
        *("127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0"),  # noqa: S104
        *("100.64.0.1", "224.0.0.1", "255.255.255.255", "::1", "::", "fe80::1", "fd00::1"),
        *("ff02::1", "::ffff:127.0.0.1", "64:ff9b::a00:1", "2002:7f00:1::", "fe80::1%eth0"),
    ],
)
def test_what_is_not_public(address: str) -> None:
    assert not outbound.is_public(address)


@pytest.mark.parametrize("address", ["93.184.215.14", "2606:4700::1111"])
def test_what_is_public(address: str) -> None:
    assert outbound.is_public(address)


def test_a_private_server_is_never_reached(site: Site) -> None:
    for host in ("localhost", "127.0.0.1"):
        with pytest.raises(requests.ConnectionError):
            outbound.session().get(site.url(host), verify=str(site.ca))
    assert site.asked == []


def test_the_deployment_can_allow_one_by_name(site: Site) -> None:
    answer = outbound.session(allowed=("127.0.0.1",)).get(site.url(), verify=str(site.ca))
    assert answer.json() == {"ok": True}
    # Solo ese nombre.
    with pytest.raises(requests.ConnectionError):
        outbound.session(allowed=("127.0.0.1",)).get(site.url("localhost"), verify=str(site.ca))


def test_the_certificate_is_still_checked(site: Site) -> None:
    with pytest.raises(requests.exceptions.SSLError):
        outbound.session(allowed=("127.0.0.1",)).get(site.url())


def test_a_name_that_changes_does_not_get_through(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pública al comprobarla y privada al conectar: se usa la que se comprueba al conectar."""
    answers = iter(["93.184.215.14", "127.0.0.1"])

    def resolve(host: str, port: int, **_: object) -> list[object]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), port))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    outbound.addresses("trampa.example", 443)
    with pytest.raises(requests.ConnectionError):
        outbound.session().get(site.url("trampa.example"), verify=str(site.ca))
    assert site.asked == []


def test_one_private_address_among_several_is_enough_to_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [(0, 0, 0, "", (ip, 443)) for ip in ("93.184.215.14", "10.0.0.1")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: found)
    with pytest.raises(outbound.PrivateAddressError):
        outbound.addresses("dos.example", 443)


def test_no_redirects_no_plain_http_and_no_endless_answers(site: Site) -> None:
    session = outbound.session(allowed=("127.0.0.1",))
    with pytest.raises(requests.ConnectionError):
        session.get(site.url().replace("https", "http"))
    site.status, site.location = 302, "/otra"
    with pytest.raises(requests.TooManyRedirects):
        session.get(site.url(), verify=str(site.ca))
    assert site.asked == ["/"]
    site.status, site.location, site.body = 200, "", b"x" * (outbound.MAX_BYTES + 1)
    with pytest.raises(requests.ConnectionError):
        session.get(site.url(), verify=str(site.ca))


def test_a_proxy_of_the_environment_is_not_used(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    answer = outbound.session(allowed=("127.0.0.1",)).get(site.url(), verify=str(site.ca))
    assert answer.status_code == 200
