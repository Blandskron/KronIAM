"""El teléfono de la persona: calcula códigos con otra implementación que la de KronIAM."""

import re
import time
from base64 import b32decode
from typing import Any

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from django.test import Client

from accounts.models import TotpUse, User


def code(secret: str, steps: int = 0) -> str:
    """El código de ahora, o el de ``steps`` periodos después."""
    totp = TOTP(b32decode(secret), 6, SHA1(), 30, enforce_key_length=False)  # noqa: S303
    return totp.generate(int(time.time()) + steps * 30).decode()


def secret_in(response: Any) -> str:
    found = re.search(r'<code class="app-code" id="secret">([A-Z2-7]+)</code>', body(response))
    assert found, body(response)
    return found[1]


def body(response: Any) -> str:
    return str(response.content.decode())


def enroll(browser: Client, **extra: Any) -> tuple[str, list[str]]:
    """Activa el segundo factor de quien tiene la sesión: su secreto y sus códigos."""
    secret = secret_in(browser.get("/account/second-factor/", **extra))
    page = browser.post("/account/second-factor/", {"code": code(secret)}, **extra)
    codes = re.findall(r"<li><code>(\d{4} \d{4})</code></li>", body(page))
    assert len(codes) == 10, body(page)
    return secret, codes


def forget_uses(user: User) -> None:
    """Como si hubiera pasado un rato desde el último código."""
    TotpUse.objects.filter(user=user).update(counter=0)
