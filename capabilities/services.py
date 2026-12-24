"""Centro de configuración: estado, cambios, prueba, activación y vuelta atrás.

Lo guardado no se usa hasta probarlo y activarlo, así que un error no estropea lo que ya
funciona. Quien llama comprueba el permiso: este módulo está por debajo de ``authorization``.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac

from audit.services import Actor, Outcome, record
from capabilities.catalog import CATALOG
from capabilities.definitions import Capability, CheckError, Field, Values
from capabilities.models import CapabilityRevision, CapabilityState
from core import keys, limits
from core.config import ConfigurationError
from core.crypto import DecryptionError, Keyring

Switch = CapabilityState.Switch

# Cada prueba conecta con un servidor y envía algo.
CHECK_LIMIT = limits.Limit("capabilities.check", 10, timedelta(minutes=15))
# Revisiones que se conservan, además de las que están en uso.
HISTORY = 10


class State(Enum):
    AVAILABLE = "Disponible"
    UNCONFIGURED = "Sin configurar"
    INCOMPLETE = "Configuración incompleta"
    READY = "Lista para activar"
    ACTIVE = "Activa"
    FAILING = "Error de conexión"
    DISABLED = "Desactivada"


class CapabilityError(Exception):
    """Operación rechazada, con el motivo para quien la pide."""


class InvalidValuesError(CapabilityError):
    def __init__(self, errors: Mapping[str, str]) -> None:
        super().__init__("Hay datos que corregir.")
        self.errors = dict(errors)


class TooManyChecksError(CapabilityError):
    def __init__(self) -> None:
        super().__init__("Demasiadas pruebas seguidas. Espera unos minutos.")


@dataclass(frozen=True)
class Resolved:
    """Los datos que valen: despliegue, consola o valor por defecto, en ese orden."""

    values: Values
    managed: frozenset[str]
    unreadable: frozenset[str]


@dataclass(frozen=True)
class Draft:
    """Lo que quedaría al guardar unos datos, ya validado."""

    before: Resolved
    after: Values
    changed: tuple[Field, ...]


@dataclass(frozen=True)
class Status:
    capability: Capability
    state: State
    # Qué falta para poder activarla.
    reasons: tuple[str, ...] = ()
    failure: str = ""
    failing_since: datetime | None = None
    # Hay algo guardado que todavía no se usa.
    pending: bool = False
    can_check: bool = False
    can_activate: bool = False
    is_on: bool = False


# Consultar


def find(code: str) -> Capability | None:
    return CATALOG.get(code)


def statuses() -> list[Status]:
    return [status(capability) for capability in CATALOG.values()]


def status(capability: Capability) -> Status:
    row = _row(capability)
    if row is None:
        return Status(capability, State.AVAILABLE)
    latest = resolve(capability, row.latest)
    reasons = _problems(capability, latest)
    tested = not capability.needs_test or (
        row.latest.tested == _fingerprint(capability, latest.values)
    )
    if not reasons and not tested:
        failure = capability.failures.get(row.latest.failure, "")
        reasons = [f"La prueba falla: {failure}" if failure else "Falta probarla."]
    is_on, used = row.switch == Switch.ON, row.active
    pending = is_on and row.active_id != row.latest_id
    failing = used is not None and bool(used.failure)
    if used is not None:
        # Si el despliegue cambia y falta algo, no se puede usar aunque siga activada.
        broken = _problems(capability, resolve(capability, used))
        state = State.INCOMPLETE if broken else State.FAILING if failing else State.ACTIVE
        if not pending:
            reasons = broken
    elif row.switch == Switch.OFF:
        state = State.DISABLED
    elif capability.fields and not (row.latest.values or row.latest.secrets or latest.managed):
        state = State.UNCONFIGURED
    else:
        state = State.INCOMPLETE if reasons else State.READY
    return Status(
        capability,
        state,
        tuple(reasons),
        failure=capability.failures.get(used.failure, "") if used is not None else "",
        failing_since=used.failing_since if used is not None else None,
        pending=pending,
        can_check=capability.needs_test and not _problems(capability, latest),
        can_activate=not reasons and tested and (pending or not is_on),
        is_on=is_on,
    )


def latest(capability: Capability) -> tuple[Resolved, CapabilityRevision | None]:
    """Lo último guardado, esté en uso o no."""
    row = _row(capability)
    revision = row.latest if row else None
    return resolve(capability, revision), revision


def resolve(capability: Capability, revision: CapabilityRevision | None) -> Resolved:
    deployed = capability.deployed()
    values: dict[str, str] = {}
    unreadable: set[str] = set()
    for field in capability.fields:
        stored = field.default
        if field.name in deployed:
            stored = deployed[field.name]
        elif revision is not None and not field.secret:
            stored = revision.values.get(field.name, field.default)
        elif revision is not None and field.name in revision.secrets:
            try:
                stored = _master().decrypt(
                    revision.secrets[field.name], context=_context(capability, field.name)
                )
            except DecryptionError:
                unreadable.add(field.name)
        values[field.name] = stored
    return Resolved(values, frozenset(deployed), frozenset(unreadable))


def in_use(code: str) -> bool:
    """Si está activada y tiene todo lo que necesita. Lo pregunta cada vista que depende de ella."""
    return current(code) is not None


def current(code: str) -> tuple[CapabilityRevision, Values] | None:
    """Los datos con los que funciona, o ``None`` si no se puede usar."""
    capability = CATALOG.get(code)
    row = _row(capability) if capability else None
    if capability is None or row is None or row.active is None:
        return None
    resolved = resolve(capability, row.active)
    return None if _problems(capability, resolved) else (row.active, resolved.values)


def _problems(capability: Capability, resolved: Resolved) -> list[str]:
    found = [
        f"Falta {field.label}."
        for field in capability.fields
        if field.required and not resolved.values[field.name]
    ]
    if resolved.unreadable:
        labels = ", ".join(capability.field(name).label for name in sorted(resolved.unreadable))
        found.append(f"No se puede leer lo guardado en {labels}: escríbelo otra vez.")
    elif not found:
        rule = capability.rule(resolved.values)
        found = [f"{capability.field(name).label}: {text}." for name, text in rule.items()]
    found.extend(
        f"Necesita «{CATALOG[code].name}» activa."
        for code in capability.requires
        if not in_use(code)
    )
    return [*found, *capability.missing()]


# Cambiar


@transaction.atomic
def add(capability: Capability, actor: Actor) -> None:
    """La elige alguien: deja de estar solo disponible."""
    if _row(capability, lock=True) is not None:
        return
    empty = CapabilityRevision.objects.create(code=capability.code, created_by=actor.id)
    _, created = CapabilityState.objects.get_or_create(
        code=capability.code, defaults={"latest": empty}
    )
    if created:
        _record("capability.added", capability, actor)
    else:
        empty.delete()


@transaction.atomic
def configure(capability: Capability, given: Mapping[str, str], actor: Actor) -> bool:
    """Guarda una revisión nueva, sin usarla todavía. Devuelve si había algo que cambiar.

    Un secreto vacío conserva el que hay, salvo que cambie aquello para lo que se escribió.
    """
    row = _row(capability, lock=True)
    if row is None:
        raise CapabilityError("Añade antes la capacidad.")
    found = draft(capability, given, row.latest)
    before, after, changed = found.before, found.after, found.changed
    first = not (row.latest.values or row.latest.secrets)
    if not changed and not first:
        return False
    editable = _editable(capability, before)
    plain = {f.name: after[f.name] for f in editable if not f.secret}
    sealed = {
        f.name: _master().encrypt(after[f.name], context=_context(capability, f.name))
        for f in editable
        if f.secret and after[f.name]
    }
    # Lo que hoy fija el despliegue se conserva como estaba, por si deja de hacerlo.
    kept_values = {k: v for k, v in row.latest.values.items() if k in before.managed}
    kept_secrets = {k: v for k, v in row.latest.secrets.items() if k in before.managed}
    row.latest = CapabilityRevision.objects.create(
        code=capability.code,
        values=kept_values | plain,
        secrets=kept_secrets | sealed,
        created_by=actor.id,
    )
    row.save(update_fields=["latest", "changed_at"])
    _forget_old(row)
    _record(
        "capability.changed",
        capability,
        actor,
        fields=[field.name for field in changed],
        changes={
            f.name: {"from": before.values[f.name], "to": after[f.name]}
            for f in changed
            if not (f.secret or f.private)
        },
    )
    return True


def draft(
    capability: Capability, given: Mapping[str, str], revision: CapabilityRevision | None
) -> Draft:
    """Valida ``given`` sobre lo guardado en ``revision``, sin guardar nada."""
    before = resolve(capability, revision)
    editable = _editable(capability, before)
    after, errors = dict(before.values), dict[str, str]()
    for field in editable:
        value = given.get(field.name, "")
        if value and "\0" not in value:
            try:
                after[field.name] = field.clean(value)
            except ValueError as error:
                errors[field.name] = f"{field.label}: {error}."
        elif not field.secret:
            after[field.name] = ""
            if field.required:
                errors[field.name] = f"{field.label}: hace falta."
    if errors:
        raise InvalidValuesError(errors)
    moved = any(before.values[name] != after[name] for name in capability.bound)
    for field in editable:
        if field.secret and moved and not given.get(field.name):
            # No se conserva. Si depende de otros datos que haga falta, lo dice ``rule``.
            after[field.name] = ""
            if field.required and before.values[field.name]:
                errors[field.name] = f"{field.label}: escríbelo otra vez, era para otra conexión."
    if errors:
        raise InvalidValuesError(errors)
    if rule := capability.rule(after):
        texts = {name: f"{capability.field(name).label}: {text}." for name, text in rule.items()}
        for name in texts.keys() & {f.name for f in capability.fields if f.secret}:
            if moved and before.values[name]:
                texts[name] += " Escríbela otra vez: la guardada era para la conexión anterior."
        raise InvalidValuesError(texts)

    changed = tuple(
        field
        for field in editable
        if before.values[field.name] != after[field.name] or field.name in before.unreadable
    )
    return Draft(before, after, changed)


def _editable(capability: Capability, before: Resolved) -> list[Field]:
    return [field for field in capability.fields if field.name not in before.managed]


def check(capability: Capability, actor: Actor, recipient: str) -> str:
    """Prueba lo último guardado. Devuelve el fallo para mostrar, o nada si funciona.

    Habla con otro servidor, así que no puede ir dentro de una transacción.
    """
    row = _row(capability)
    if row is None:
        raise CapabilityError("Añade antes la capacidad.")
    if capability.check is None:
        raise CapabilityError("No necesita prueba.")
    resolved = resolve(capability, row.latest)
    if problems := _problems(capability, resolved):
        raise CapabilityError(" ".join(problems))
    if not limits.attempt(CHECK_LIMIT, str(actor.id)).allowed:
        raise TooManyChecksError
    reason = ""
    try:
        capability.check(resolved.values, recipient)
    except CheckError as error:
        reason = error.reason
    with transaction.atomic():
        _note(row.latest, capability, resolved.values, reason)
        outcome = Outcome.FAILURE if reason else Outcome.SUCCESS
        extra = {"reason": reason} if reason else {}
        _record("capability.checked", capability, actor, outcome, **extra)
    return capability.failures[reason] if reason else ""


def is_proven(capability: Capability, given: Mapping[str, str]) -> bool:
    """Si con ``given`` no cambia nada y lo guardado ya pasó su prueba."""
    row = _row(capability)
    if row is None:
        return False
    found = draft(capability, given, row.latest)
    return not found.changed and row.latest.tested == _fingerprint(capability, found.after)


def rehearse(capability: Capability, given: Mapping[str, str], actor: Actor, to: str) -> str:
    """Prueba lo que quedaría al guardar ``given``, sin guardarlo. Devuelve la huella de lo
    probado, que ``accept`` pide después.

    Como ``check``, habla con otro servidor: nunca dentro de una transacción.
    """
    if capability.check is None:
        raise CapabilityError("No necesita prueba.")
    row = _row(capability)
    found = draft(capability, given, row.latest if row else None)
    tried = Resolved(found.after, found.before.managed, frozenset())
    if problems := _problems(capability, tried):
        raise CapabilityError(" ".join(problems))
    if not limits.attempt(CHECK_LIMIT, str(actor.id)).allowed:
        raise TooManyChecksError
    try:
        capability.check(found.after, to)
    except CheckError as error:
        with transaction.atomic():
            _record("capability.checked", capability, actor, Outcome.FAILURE, reason=error.reason)
        raise CapabilityError(f"La prueba falla: {capability.failures[error.reason]}") from None
    return _fingerprint(capability, found.after)


@transaction.atomic
def accept(capability: Capability, proof: str, actor: Actor) -> None:
    """Da por probado lo último guardado, si es justo lo que se probó."""
    row = _row(capability, lock=True)
    values = resolve(capability, row.latest).values if row else {}
    if row is None or _fingerprint(capability, values) != proof:
        raise CapabilityError("La configuración ha cambiado mientras tanto. Vuelve a probarla.")
    _note(row.latest, capability, values, "")
    _record("capability.checked", capability, actor)


def start_trial(capability: Capability, request: HttpRequest, actor: Actor) -> str:
    """La dirección donde la persona hace la prueba de lo último guardado."""
    row = _row(capability)
    if row is None or capability.trial is None:
        raise CapabilityError("Añade antes la capacidad.")
    values = trial_values(capability, row.latest_id)
    if not limits.attempt(CHECK_LIMIT, str(actor.id)).allowed:
        raise TooManyChecksError
    try:
        return capability.trial(request, row.latest_id, values)
    except CheckError as error:
        finish_trial(capability, row.latest_id, error.reason, actor)
        raise CapabilityError(f"La prueba falla: {capability.failures[error.reason]}") from None


def trial_values(capability: Capability, revision: UUID) -> Values:
    """Los datos que se prueban, si siguen siendo los últimos y están completos."""
    row = _row(capability)
    if row is None or row.latest_id != revision:
        raise CapabilityError("La configuración ha cambiado mientras tanto. Vuelve a probarla.")
    resolved = resolve(capability, row.latest)
    if problems := _problems(capability, resolved):
        raise CapabilityError(" ".join(problems))
    return resolved.values


@transaction.atomic
def finish_trial(capability: Capability, revision: UUID, reason: str, actor: Actor) -> None:
    values = trial_values(capability, revision)
    _note(CapabilityRevision.objects.get(pk=revision), capability, values, reason)
    outcome = Outcome.FAILURE if reason else Outcome.SUCCESS
    extra = {"reason": reason} if reason else {}
    _record("capability.checked", capability, actor, outcome, **extra)


def report(capability: Capability, revision: CapabilityRevision, values: Values, why: str) -> None:
    """Lo que pasó al usarla. Solo escribe si cambia algo: no una vez por mensaje."""
    if why or CapabilityRevision.objects.filter(pk=revision.pk).exclude(failure="").exists():
        with transaction.atomic():
            _note(revision, capability, values, why)


def _note(
    revision: CapabilityRevision, capability: Capability, values: Values, reason: str
) -> None:
    now = timezone.now()
    fresh = CapabilityRevision.objects.select_for_update().filter(pk=revision.pk).first()
    if fresh is None:
        return
    fresh.checked_at, fresh.failure = now, reason
    if reason:
        fresh.failing_since = fresh.failing_since or now
        fresh.tested = ""
    else:
        fresh.failing_since, fresh.worked_at = None, now
        fresh.tested = _fingerprint(capability, values)
    fresh.save(update_fields=["checked_at", "failure", "failing_since", "tested", "worked_at"])


@transaction.atomic
def activate(capability: Capability, actor: Actor) -> None:
    """Empieza a usar lo último guardado, si la prueba pasó con esos mismos datos."""
    row = _row(capability, lock=True)
    current = status(capability)
    if row is None or not current.can_activate:
        raise CapabilityError(" ".join(current.reasons) or "No hay nada que activar.")
    row.active, row.switch = row.latest, Switch.ON
    row.save(update_fields=["active", "switch", "changed_at"])
    _record("capability.activated", capability, actor)


@transaction.atomic
def deactivate(capability: Capability, actor: Actor) -> None:
    """Deja de usarse. Sus datos se conservan."""
    row = _row(capability, lock=True)
    if row is None or row.switch != Switch.ON:
        raise CapabilityError("No está activa.")
    active = _switched_on()
    needed = [
        c.name for c in CATALOG.values() if capability.code in c.requires and c.code in active
    ]
    if needed:
        raise CapabilityError(f"La necesita: {', '.join(needed)}. Desactívala antes.")
    row.active, row.switch = None, Switch.OFF
    row.save(update_fields=["active", "switch", "changed_at"])
    if why := capability.before_off():
        raise CapabilityError(why)
    capability.on_off()
    _record("capability.deactivated", capability, actor)


def previous(capability: Capability) -> CapabilityRevision | None:
    """A qué revisión se volvería.

    Con un cambio sin activar y lo activo en buen estado, a lo activo: se descarta el cambio.
    Si no, a la última anterior que pasó una prueba.
    """
    row = _row(capability)
    if row is None:
        return None
    if row.active is not None and row.active_id != row.latest_id and not row.active.failure:
        return row.active
    reference = row.active or row.latest
    return (
        CapabilityRevision.objects.filter(
            code=capability.code, worked_at__isnull=False, pk__lt=reference.pk
        )
        .order_by("-pk")
        .first()
    )


@transaction.atomic
def restore(capability: Capability, actor: Actor) -> CapabilityRevision:
    """Vuelve a la última configuración que funcionó. Si está activa, se usa en el acto."""
    row = _row(capability, lock=True)
    target = previous(capability)
    if row is None or target is None:
        raise CapabilityError("No hay una configuración anterior que funcionara.")
    if problems := _problems(capability, resolve(capability, target)):
        raise CapabilityError(" ".join(problems))
    row.latest = target
    if row.switch == Switch.ON:
        row.active = target
    row.save(update_fields=["latest", "active", "changed_at"])
    _record("capability.restored", capability, actor, revision=str(target.pk))
    return target


# Interno


def _row(capability: Capability, *, lock: bool = False) -> CapabilityState | None:
    rows = CapabilityState.objects.filter(pk=capability.code)
    # Al bloquear no se unen las revisiones: PostgreSQL no bloquea una unión opcional.
    rows = rows.select_for_update() if lock else rows.select_related("latest", "active")
    return rows.first()


def _switched_on() -> set[str]:
    return set(CapabilityState.objects.filter(switch=Switch.ON).values_list("code", flat=True))


def _forget_old(row: CapabilityState) -> None:
    """Un secreto que ya no sirve no se guarda para siempre."""
    history = CapabilityRevision.objects.filter(code=row.code).order_by("-pk")
    recent = list(history.values_list("pk", flat=True)[:HISTORY])
    history.exclude(pk__in=[*recent, row.latest_id, row.active_id or row.latest_id]).delete()


def _fingerprint(capability: Capability, values: Values) -> str:
    # Con clave: sin ella, serviría para adivinar una contraseña débil.
    text = json.dumps([capability.code, sorted(values.items())])
    return salted_hmac("capabilities.tested", text, algorithm="sha256").hexdigest()


def _record(
    action: str,
    capability: Capability,
    actor: Actor,
    outcome: Outcome = Outcome.SUCCESS,
    **metadata: object,
) -> None:
    target = ("capability", capability.code)
    record(action, actor=actor, outcome=outcome, target=target, metadata=metadata)


def _master() -> Keyring:
    if settings.KRONIAM_KEYS is None:
        raise ConfigurationError([keys.MISSING])
    master: Keyring = settings.KRONIAM_KEYS.master
    return master


def _context(capability: Capability, name: str) -> str:
    return f"capabilities:{capability.code}:{name}"
