from collections.abc import Callable
from functools import partial
from uuid import UUID

from django.http import HttpRequest

from authorization.services import refuse_lockout
from capabilities import catalog
from capabilities.definitions import Capability, Field, Values
from core.hosts import HOSTNAME
from installation.services import public_url
from social_access import flow
from social_access.providers import is_https


def _google_id(value: str) -> str:
    value = value.strip()
    if not value.isascii() or not value.endswith(".apps.googleusercontent.com"):
        raise ValueError("debe ser el que da Google y acabar en .apps.googleusercontent.com")
    return value


def _guid(value: str) -> str:
    try:
        return str(UUID(value.strip()))
    except ValueError:
        raise ValueError("debe ser el identificador que da Microsoft, como 1a2b3c4d-…") from None


def _tenant(value: str) -> str:
    value = value.strip().lower()
    if value in {"common", "organizations", "consumers"}:
        return value
    try:
        return str(UUID(value))
    except ValueError:
        raise ValueError(
            "debe ser el identificador de tu directorio, o common, organizations o consumers"
        ) from None


def _text(value: str) -> str:
    value = value.strip()
    if not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("debe ser el que da el proveedor, sin espacios")
    return value


def _issuer(value: str) -> str:
    # Sin tocar la barra final: el emisor se compara carácter a carácter.
    value = value.strip()
    if not is_https(value) or "?" in value:
        raise ValueError("debe empezar por https:// y ser la dirección exacta del emisor")
    return value


def _label(value: str) -> str:
    value = " ".join(value.split())
    if not 0 < len(value) <= 40:
        raise ValueError("debe tener entre 1 y 40 caracteres")
    return value


def _domains(value: str) -> str:
    found = sorted({part.lower() for part in value.replace(",", " ").split()})
    if not all(HOSTNAME.fullmatch(domain) and "." in domain for domain in found):
        raise ValueError("debe ser una lista de dominios, como example.org")
    return " ".join(found)


def _missing() -> tuple[str, ...]:
    if public_url():
        return ()
    return ("Define KRONIAM_PUBLIC_URL: el proveedor solo vuelve a una dirección registrada.",)


def _given(code: str) -> tuple[tuple[str, str], ...]:
    return (("Dirección de vuelta", flow.callback_url(code)),) if public_url() else ()


def _trial(code: str, request: HttpRequest, revision: UUID, values: Values) -> str:
    return flow.start(request, code, "trial", values, target=str(revision))


def _provider(
    code: str,
    name: str,
    where: str,
    fields: tuple[Field, ...],
    client_id: Callable[[str], str] = _text,
    bound: frozenset[str] = frozenset(),
) -> Capability:
    return Capability(
        code=code,
        name=name,
        summary=(
            f"Permite entrar con {name} a quien haya vinculado su cuenta desde «Tu cuenta». {where}"
        ),
        fields=(
            *fields,
            Field("client_id", "ID de cliente", client_id),
            Field("client_secret", "Secreto de cliente", _text, secret=True),
        ),
        bound=bound | {"client_id"},
        trial=partial(_trial, code),
        trial_help=(
            f"La prueba te lleva a {name} para que entres con tu cuenta. "
            "No crea usuarios, no vincula nada ni abre sesión."
        ),
        failures=flow.FAILURES,
        missing=_missing,
        given=partial(_given, code),
        before_off=refuse_lockout,
    )


CAPABILITIES = (
    _provider(
        catalog.GOOGLE,
        "Google",
        "Con «Registro abierto» activo, también crear una cuenta nueva. Necesita un cliente "
        "OAuth de tipo «Aplicación web», que se crea en la consola de Google Cloud.",
        (),
        _google_id,
    ),
    _provider(
        catalog.MICROSOFT,
        "Microsoft",
        "Necesita una aplicación registrada en Microsoft Entra, con la dirección de vuelta en "
        "la plataforma «Web».",
        (
            Field(
                "tenant",
                "Directorio (inquilino)",
                _tenant,
                default="organizations",
                help=(
                    "El identificador del tuyo limita el acceso a él. «organizations» admite "
                    "cualquier empresa; «consumers», cuentas personales; «common», todas."
                ),
            ),
        ),
        _guid,
    ),
    _provider(
        catalog.GITHUB,
        "GitHub",
        "Necesita una OAuth App, que se crea en los ajustes de desarrollador de GitHub. No "
        "sirve para crear cuentas nuevas.",
        (),
    ),
    _provider(
        catalog.OIDC,
        "OpenID Connect",
        "Sirve cualquier proveedor compatible, como Keycloak, Authentik u otro KronIAM.",
        (
            Field("label", "Nombre en el botón", _label),
            Field("issuer", "Emisor", _issuer, help="Por ejemplo, https://sso.example.org."),
            Field(
                "domains",
                "Dominios de correo de los que responde",
                _domains,
                required=False,
                help=(
                    "Con «Registro abierto», quien tenga un correo verificado de estos dominios "
                    "puede crear su cuenta. Déjalo vacío si no gestiona ninguno."
                ),
            ),
        ),
        bound=frozenset({"issuer"}),
    ),
)
