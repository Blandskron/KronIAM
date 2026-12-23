"""Inicialización de la instancia: ocurre una sola vez (docs/09-imagen-y-operacion.md)."""

import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from importlib.metadata import version

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts.models import User
from audit.services import ANONYMOUS, CLI, SYSTEM, Actor, Outcome, record
from authorization.services import grant_platform_owner
from core import instance, limits
from core.config import ConfigurationError, Profile
from installation.models import InstallationState
from organizations.models import Membership, Organization

logger = logging.getLogger("kroniam.installation")

State = InstallationState.State

CODE_LIFETIME = timedelta(minutes=30)
# 28 caracteres de 32 posibles: 140 bits. Sin I, L, O ni U, que se confunden.
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 28
MOUNTED_CODE_MIN_LENGTH = 20
# Para toda la instancia: por dirección IP se podría esquivar.
CODE_LIMIT = limits.Limit("installation.setup_code", 10, timedelta(minutes=15))
CODE_SUBJECT = "instance"


class Status(Enum):
    UNINITIALIZED = "uninitialized"
    INITIALIZED = "initialized"
    BLOCKED = "blocked"


class InstallationError(Exception):
    message = ""

    def __init__(self) -> None:
        super().__init__(self.message)


class AlreadyInitializedError(InstallationError):
    message = "La instancia ya está inicializada."


class BlockedError(InstallationError):
    message = (
        "La instalación está bloqueada: el volumen pertenece a una instancia ya inicializada y "
        "esta base de datos no es la suya. Restaura la base correcta."
    )


class InvalidCodeError(InstallationError):
    """El mismo mensaje para un código erróneo, caducado, sustituido o ya usado."""

    message = "El código no es válido o ha caducado."


class TooManyAttemptsError(InstallationError):
    message = "Demasiados intentos. Espera o genera otro código con 'kroniam setup-code'."

    def __init__(self, retry_after: int) -> None:
        super().__init__()
        self.retry_after = retry_after


@dataclass(frozen=True)
class Owner:
    email: str
    password: str = field(repr=False)
    name: str = ""

    def validate(self) -> None:
        user = User(email=self.email, display_name=self.name)
        user.set_unusable_password()
        user.full_clean()
        validate_password(self.password, user)


def status() -> Status:
    # Primero el volumen: el marcador se escribe después de confirmar en la base.
    identity = instance.read(settings.KRONIAM)
    marked = identity is not None and identity.initialized_at is not None
    row = InstallationState.objects.first()
    if row is None or row.state != State.INITIALIZED:
        return Status.BLOCKED if marked else Status.UNINITIALIZED
    if identity and marked and identity.instance_id != row.instance_id:
        return Status.BLOCKED
    return Status.INITIALIZED


def public_url() -> str | None:
    """URL pública vigente: la del despliegue o la confirmada en el asistente."""
    if url := settings.KRONIAM.public_url:
        return str(url)
    return InstallationState.objects.values_list("public_url", flat=True).first() or None


def require_uninitialized() -> None:
    match status():
        case Status.INITIALIZED:
            raise AlreadyInitializedError
        case Status.BLOCKED:
            raise BlockedError


def prepare() -> Status:
    """Pasos de cada arranque, con la base ya migrada. Se puede repetir."""
    current = status()
    code = settings.KRONIAM.setup_code
    if current is Status.INITIALIZED:
        _write_marker()
        if code:
            logger.warning("KRONIAM_SETUP_CODE ya no se usa: puedes retirarlo.")
    elif current is Status.UNINITIALIZED and code:
        _load_mounted_code(code)
    elif current is Status.BLOCKED:
        logger.error(BlockedError.message)
    return current


def setup_link(code: str, port: int = 8080) -> str:
    """El asistente con el código puesto. Sin URL pública, el puerto de los ejemplos."""
    return f"{settings.KRONIAM.public_url or f'http://localhost:{port}'}/setup/?code={code}"


def invitation(port: int = 8080) -> str | None:
    """El enlace para crear al propietario que enseña el arranque, o ``None`` si no toca.

    Solo en una prueba local. En producción los registros suelen acabar en otro sitio y un
    código en ellos daría la instancia a quien los lea (ADR-25).
    """
    configuration = settings.KRONIAM
    exposed = configuration.profile is Profile.PRODUCTION or (
        configuration.public_url or ""
    ).startswith("https:")
    if status() is not Status.UNINITIALIZED or configuration.setup_code or exposed:
        return None
    code, _ = issue_code()
    return setup_link(code, port)


# Código de instalación


@transaction.atomic
def issue_code() -> tuple[str, datetime]:
    """Emite un código nuevo, invalida el anterior y reinicia los intentos."""
    require_uninitialized()
    characters = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    code = "-".join(characters[i : i + 4] for i in range(0, CODE_LENGTH, 4))
    expires_at = timezone.now() + CODE_LIFETIME
    _ensure_row()
    changed = InstallationState.objects.filter(state=State.UNINITIALIZED).update(
        code_hash=_hash(code), code_expires_at=expires_at
    )
    if not changed:
        raise AlreadyInitializedError
    limits.reset(CODE_LIMIT, CODE_SUBJECT)
    record("installation.code_issued", actor=CLI)
    return code, expires_at


@transaction.atomic
def _load_mounted_code(code: str) -> None:
    if len(_normalize(code)) < MOUNTED_CODE_MIN_LENGTH:
        raise ConfigurationError(
            [f"KRONIAM_SETUP_CODE necesita al menos {MOUNTED_CODE_MIN_LENGTH} letras o cifras."]
        )
    code_hash = _hash(code)
    _ensure_row()
    changed = (
        InstallationState.objects.filter(state=State.UNINITIALIZED)
        .exclude(mounted_code_hash=code_hash)
        .update(
            code_hash=code_hash,
            mounted_code_hash=code_hash,
            code_expires_at=timezone.now() + CODE_LIFETIME,
        )
    )
    if changed:
        record("installation.code_issued", actor=SYSTEM)


def _normalize(code: str) -> str:
    """Acepta minúsculas, espacios, guiones y las letras que se confunden con cifras."""
    text = "".join(c for c in code.upper() if c.isalnum())
    return text.translate(str.maketrans("OIL", "011"))


def _hash(code: str) -> str:
    return salted_hmac("installation.code", _normalize(code), algorithm="sha256").hexdigest()


# Inicialización


def initialize_with_code(code: str, owner: Owner, public_url: str = "") -> User:
    """Inicializa desde el navegador, donde solo el código demuestra el control."""
    # Antes de gastar un intento: una contraseña débil no debe agotar el código.
    owner.validate()
    decision = limits.attempt(CODE_LIMIT, CODE_SUBJECT)
    if not decision.allowed:
        raise TooManyAttemptsError(decision.retry_after)

    valid_code = Q(code_hash=_hash(code), code_expires_at__gt=timezone.now())
    try:
        return _initialize(owner, ANONYMOUS, valid_code, public_url)
    except AlreadyInitializedError:
        with transaction.atomic():
            record("installation.initialized", actor=ANONYMOUS, outcome=Outcome.FAILURE)
        raise InvalidCodeError from None


def initialize_from_cli(owner: Owner) -> User:
    """Inicializa sin código: quien ejecuta órdenes ya controla el servidor."""
    owner.validate()
    return _initialize(owner, CLI)


def _initialize(
    owner: Owner, actor: Actor, condition: Q | None = None, public_url: str = ""
) -> User:
    require_uninitialized()
    identity = instance.read(settings.KRONIAM)
    if identity is None:
        raise ConfigurationError(["Falta instance.json. Ejecuta antes 'kroniam migrate'."])

    with transaction.atomic(durable=True):
        _ensure_row()
        # Una sola sentencia comprueba el código, lo consume y decide quién gana.
        changed = InstallationState.objects.filter(
            condition or Q(), state=State.UNINITIALIZED
        ).update(
            state=State.INITIALIZED,
            instance_id=identity.instance_id,
            initialized_at=timezone.now(),
            initialized_version=version("kroniam"),
            public_url=public_url,
            code_hash="",
            code_expires_at=None,
            mounted_code_hash="",
        )
        if changed != 1:
            raise AlreadyInitializedError
        user = _create_owner(owner)
        limits.reset(CODE_LIMIT, CODE_SUBJECT)
        record("installation.initialized", actor=actor, subject_id=user.pk)
    _write_marker()
    return user


def _create_owner(owner: Owner) -> User:
    # ``is_superuser`` solo abre Django Admin; la autoridad la da el rol.
    user = User.objects.create_user(
        owner.email,
        owner.password,
        display_name=owner.name,
        status=User.Status.ACTIVE,
        is_superuser=True,
    )
    organization = Organization.objects.create(
        name="Organización principal", slug="principal", is_default=True
    )
    Membership.objects.create(user=user, organization=organization, status=Membership.Status.ACTIVE)
    grant_platform_owner(user)
    return user


def _ensure_row() -> None:
    InstallationState.objects.bulk_create([InstallationState()], ignore_conflicts=True)


def _write_marker() -> None:
    """Refleja en el volumen que la base está inicializada. Si falla, lo repite ``prepare``."""
    row = InstallationState.objects.get()
    identity = instance.read(settings.KRONIAM)
    if row.instance_id is None or row.initialized_at is None:
        return
    if identity and identity.initialized_at:
        return
    try:
        instance.mark_initialized(settings.KRONIAM, row.instance_id, row.initialized_at)
    except OSError as error:
        logger.error(
            "No se pudo escribir el marcador; se reintentará en el próximo arranque",
            extra={"reason": type(error).__name__},
        )
