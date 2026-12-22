"""Servidor SMTP mínimo para las pruebas: guarda lo que recibe y falla como se le pida."""

import base64
import ipaddress
import socketserver
import ssl
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.header import decode_header, make_header
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


@dataclass
class Mailbox:
    """Lo que hay al otro lado. ``refuse`` responde a esa orden con un error."""

    port: int = 0
    password: str = ""
    refuse: str = ""
    connections: int = 0
    messages: list[tuple[str, str]] = field(default_factory=list)
    tls: ssl.SSLContext | None = None


def read(message: str) -> tuple[str, str]:
    """Asunto y texto, vengan codificados como vengan."""
    parsed = message_from_bytes(message.encode())
    payload = parsed.get_payload(decode=True)
    assert isinstance(payload, bytes)
    return str(make_header(decode_header(parsed["Subject"]))), payload.decode()


class _Handler(socketserver.StreamRequestHandler):
    timeout = 10

    def finish(self) -> None:
        super().finish()
        self.connection.close()

    def say(self, text: str) -> None:
        self.wfile.write(text.encode() + b"\r\n")

    def handle(self) -> None:
        box: Mailbox = self.server.box  # type: ignore[attr-defined]
        box.connections += 1
        encrypted, recipient = False, ""
        self.say("220 prueba")
        while line := self.rfile.readline().decode().strip():
            verb = line.split(" ")[0].upper()
            if verb == box.refuse:
                self.say("550 5.7.1 centinela-del-servidor")
            elif verb == "EHLO":
                self.say("250-prueba")
                if box.tls and not encrypted:
                    self.say("250-STARTTLS")
                self.say("250 AUTH PLAIN")
            elif verb == "STARTTLS" and box.tls:
                self.say("220 adelante")
                try:
                    self.connection = box.tls.wrap_socket(self.connection, server_side=True)
                except OSError:
                    return
                self.rfile = self.connection.makefile("rb")
                self.wfile = self.connection.makefile("wb", buffering=0)
                encrypted = True
            elif verb == "AUTH":
                secret = base64.b64decode(line.split(" ")[2]).decode().split("\0")[2]
                self.say("235 bien" if secret == box.password else "535 centinela-del-servidor")
            elif verb == "RCPT":
                recipient = line.partition("<")[2].partition(">")[0]
                self.say("250 bien")
            elif verb == "DATA":
                self.say("354 adelante")
                lines = []
                while (text := self.rfile.readline().decode()) not in {".\r\n", ""}:
                    lines.append(text)
                box.messages.append((recipient, "".join(lines)))
                self.say("250 bien")
            elif verb == "QUIT":
                self.say("221 adiós")
                return
            else:
                self.say("250 bien")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Que el cliente corte es parte de la prueba."""


@contextmanager
def mailbox(tls: ssl.SSLContext | None = None) -> Iterator[Mailbox]:
    with _Server(("127.0.0.1", 0), _Handler) as server:
        box = Mailbox(port=server.server_address[1], tls=tls)
        server.box = box  # type: ignore[attr-defined]
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        try:
            yield box
        finally:
            server.shutdown()


def certificate(folder: Path) -> tuple[ssl.SSLContext, Path]:
    """Contexto de servidor para 127.0.0.1 y el certificado en el que habría que confiar."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "prueba")])
    now = datetime.now(UTC)
    address = x509.IPAddress(ipaddress.ip_address("127.0.0.1"))
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([address]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    public, private = folder / "smtp.pem", folder / "smtp.key"
    public.write_bytes(made.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(public, private)
    return context, public
