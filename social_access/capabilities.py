from uuid import UUID

from django.http import HttpRequest

from authorization.services import has_reachable_owner, wait_turn
from capabilities import catalog
from capabilities.definitions import Capability, Field, Values
from installation.services import public_url
from social_access import google


def _client_id(value: str) -> str:
    value = value.strip()
    if not value.isascii() or not value.endswith(".apps.googleusercontent.com"):
        raise ValueError("debe ser el que da Google y acabar en .apps.googleusercontent.com")
    return value


def _secret(value: str) -> str:
    value = value.strip()
    if not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("debe ser el que da Google, sin espacios")
    return value


def _missing() -> tuple[str, ...]:
    if public_url():
        return ()
    return ("Define KRONIAM_PUBLIC_URL: Google solo vuelve a una dirección registrada.",)


def _given() -> tuple[tuple[str, str], ...]:
    return (("URI de redirección autorizada", google.callback_url()),) if public_url() else ()


def _trial(request: HttpRequest, revision: UUID, values: Values) -> str:
    return google.start(request, "trial", values, target=str(revision))


def _before_off() -> str:
    """Se pregunta ya sin Google, dentro de la transacción que lo desactiva."""
    wait_turn()
    if has_reachable_owner():
        return ""
    return (
        "Ningún propietario podría entrar: todos dependen de Google. "
        "Fija antes una contraseña para uno."
    )


GOOGLE = Capability(
    code=catalog.GOOGLE,
    name="Google",
    summary=(
        "Permite entrar con una cuenta de Google a quien la haya vinculado desde su cuenta. "
        "Con «Registro abierto» activo, también crear una cuenta nueva. Necesita un cliente "
        "OAuth de tipo «Aplicación web», que se crea en la consola de Google Cloud."
    ),
    fields=(
        Field("client_id", "ID de cliente", _client_id),
        Field("client_secret", "Secreto de cliente", _secret, secret=True),
    ),
    bound=frozenset({"client_id"}),
    trial=_trial,
    trial_help=(
        "La prueba te lleva a Google para que entres con tu cuenta. "
        "No crea usuarios, no vincula nada ni abre sesión."
    ),
    failures=google.FAILURES,
    missing=_missing,
    given=_given,
    before_off=_before_off,
)
