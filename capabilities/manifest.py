"""Configuración de las capacidades desde un archivo, con ``kroniam config apply``.

El archivo dice qué se usa y con qué datos, nunca un secreto: nombra el archivo montado que lo
lleva. Repetirlo no cambia nada. Hace lo mismo que la consola, con sus mismos servicios, así
que lo que necesita una prueba no se activa sin pasarla. Lo que no está en el archivo se
conserva y se avisa. Quien ejecuta órdenes ya controla el servidor: se audita con
``actor=cli``.
"""

import tomllib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from audit.services import CLI
from capabilities import services
from capabilities.catalog import CATALOG
from capabilities.definitions import Capability
from capabilities.services import CapabilityError, InvalidValuesError, State

ENABLED = "enabled"
RECIPIENT = "test_recipient"
FILE = "_file"


class ManifestError(Exception):
    """El archivo no se puede aplicar. El mensaje dice por qué y nada se ha cambiado."""


@dataclass(frozen=True)
class Wanted:
    capability: Capability
    enabled: bool
    # Solo lo que dice el archivo, con los secretos ya leídos: no se imprime.
    values: Mapping[str, str] = field(repr=False)


@dataclass(frozen=True)
class Manifest:
    recipient: str
    # En el orden en que se pueden activar.
    wanted: tuple[Wanted, ...]


@dataclass
class Result:
    changes: list[str] = field(default_factory=list)
    # Lo que se conserva sin estar en el archivo.
    notices: list[str] = field(default_factory=list)
    # Lo que solo puede terminar una persona en la consola.
    pending: list[str] = field(default_factory=list)


# Leer


def read(path: Path) -> Manifest:
    """Lee y valida la forma del archivo. Las rutas de los secretos parten de su carpeta."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ManifestError(f"No se puede leer el archivo ({type(error).__name__}).") from None
    except tomllib.TOMLDecodeError as error:
        raise ManifestError(f"El archivo no es TOML válido: {error}.") from None
    recipient = data.pop(RECIPIENT, "")
    if recipient:
        try:
            validate_email(recipient)
        except ValidationError:
            raise ManifestError(f"'{RECIPIENT}' debe ser una dirección de correo.") from None
    if unknown := sorted(data.keys() - CATALOG.keys()):
        raise ManifestError(
            f"No hay ninguna capacidad '{unknown[0]}'. Existen: {', '.join(sorted(CATALOG))}."
        )
    wanted = {code: _wanted(CATALOG[code], item, path.parent) for code, item in data.items()}
    return Manifest(recipient, tuple(wanted[code] for code in _in_order(wanted)))


def _wanted(capability: Capability, item: Any, folder: Path) -> Wanted:
    code = capability.code
    if not isinstance(item, dict):
        raise ManifestError(f"'{code}' debe ser una tabla: [{code}].")
    enabled = item.get(ENABLED, True)
    if not isinstance(enabled, bool):
        raise ManifestError(f"{code}: '{ENABLED}' debe ser true o false.")
    given = {name: value for name, value in item.items() if name != ENABLED}
    values = dict[str, str]()
    for spec in capability.fields:
        if not spec.secret:
            if spec.name in given:
                values[spec.name] = _text(code, spec.name, given.pop(spec.name))
            continue
        if spec.name in given:
            raise ManifestError(
                f"{code}: '{spec.name}' es un secreto y no va en este archivo. "
                f"Usa '{spec.name}{FILE}' con el archivo que lo lleva, y cambia el que has escrito."
            )
        if spec.name + FILE in given:
            values[spec.name] = _secret(code, spec.name + FILE, given.pop(spec.name + FILE), folder)
    if given:
        raise ManifestError(f"{code}: no tiene el dato '{sorted(given)[0]}'.")
    return Wanted(capability, enabled, values)


def _text(code: str, name: str, value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, str | int):
        raise ManifestError(f"{code}: '{name}' debe ser un texto.")
    return str(value)


def _secret(code: str, name: str, value: Any, folder: Path) -> str:
    if not isinstance(value, str) or not value:
        raise ManifestError(f"{code}: '{name}' debe ser la ruta de un archivo.")
    try:
        secret = (folder / value).read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, ValueError) as error:
        raise ManifestError(
            f"{code}: no se puede leer el archivo de '{name}' ({type(error).__name__})."
        ) from None
    if not secret:
        raise ManifestError(f"{code}: el archivo de '{name}' está vacío.")
    return secret


def _in_order(codes: Mapping[str, object]) -> Iterator[str]:
    """Cada una detrás de las que necesita."""
    done = set[str]()

    def visit(code: str) -> Iterator[str]:
        if code not in done:
            done.add(code)
            for needed in CATALOG[code].requires:
                yield from visit(needed)
            if code in codes:
                yield code

    for code in sorted(codes):
        yield from visit(code)


# Aplicar


def apply(manifest: Manifest) -> Result:
    """Deja las capacidades como dice el archivo. Si algo falla, sigue todo como estaba.

    Las pruebas van antes y fuera de la transacción, porque hablan con otros servidores. Un
    fallo queda en la auditoría y es lo único que se escribe.
    """
    _check_dependencies(manifest)
    result = Result()
    proofs = {
        item.capability.code: proof
        for item in manifest.wanted
        if (proof := _rehearse(item, manifest.recipient))
    }
    with transaction.atomic():
        for item in reversed(manifest.wanted):
            if not item.enabled:
                _turn_off(item, result)
        for item in manifest.wanted:
            _configure(item, proofs.get(item.capability.code, ""), result)
        for item in manifest.wanted:
            if item.enabled:
                _turn_on(item, result)
    declared = {item.capability.code for item in manifest.wanted}
    result.notices += [
        f"{status.capability.name}: no está en el archivo; se conserva."
        for status in services.statuses()
        if status.state is not State.AVAILABLE and status.capability.code not in declared
    ]
    return result


def _check_dependencies(manifest: Manifest) -> None:
    """Antes de probar nada: no se envía un mensaje para acabar fallando por esto."""
    enabled = {item.capability.code: item.enabled for item in manifest.wanted}
    for item in manifest.wanted:
        for code in item.capability.requires if item.enabled else ():
            if not enabled.get(code, services.in_use(code)):
                raise ManifestError(
                    f"{item.capability.name}: necesita «{CATALOG[code].name}» activa. "
                    f"Añade [{code}] al archivo."
                )


def _given(item: Wanted) -> tuple[Mapping[str, str], list[str]]:
    """Lo del archivo sobre lo guardado, y los nombres de lo guardado que el archivo calla."""
    before, revision = services.latest(item.capability)
    given, kept = dict(item.values), []
    for spec in item.capability.fields:
        if spec.name in before.managed:
            if spec.name in given:
                raise ManifestError(
                    f"{item.capability.name}: '{spec.name}' ya lo fija el despliegue. "
                    "Quítalo del archivo o de las variables."
                )
        elif spec.name not in given:
            # Un secreto vacío ya significa «conserva el que hay».
            given[spec.name] = "" if spec.secret else before.values[spec.name]
            if revision is not None and before.values[spec.name] != spec.default:
                kept.append(spec.name)
    return given, kept


def _rehearse(item: Wanted, recipient: str) -> str:
    """La huella de la prueba, o nada si no hace falta: ya la pasó con estos mismos datos."""
    capability = item.capability
    if not item.enabled or capability.check is None:
        return ""
    with _named(capability):
        given, _ = _given(item)
        if services.is_proven(capability, given):
            return ""
        if not recipient:
            raise ManifestError(
                f"{capability.name}: hay que probarla antes de activarla. Escribe en "
                f"'{RECIPIENT}' la dirección que recibirá el mensaje de prueba."
            )
        return services.rehearse(capability, given, CLI, recipient)


def _turn_off(item: Wanted, result: Result) -> None:
    with _named(item.capability):
        if services.status(item.capability).is_on:
            services.deactivate(item.capability, CLI)
            result.changes.append(f"{item.capability.name}: desactivada.")


def _configure(item: Wanted, proof: str, result: Result) -> None:
    capability = item.capability
    with _named(capability):
        given, kept = _given(item)
        if services.status(capability).state is State.AVAILABLE:
            services.add(capability, CLI)
            result.changes.append(f"{capability.name}: añadida.")
        editable = len(services.latest(capability)[0].managed) < len(capability.fields)
        if editable and services.configure(capability, given, CLI):
            result.changes.append(f"{capability.name}: datos guardados.")
        if proof:
            services.accept(capability, proof, CLI)
            result.changes.append(f"{capability.name}: probada.")
        result.notices += [
            f"{capability.name}: '{name}' no está en el archivo; se conserva." for name in kept
        ]


def _turn_on(item: Wanted, result: Result) -> None:
    capability = item.capability
    with _named(capability):
        status = services.status(capability)
        if status.is_on and not status.pending:
            if status.reasons:
                raise CapabilityError(" ".join(status.reasons))
            return
        if capability.trial is not None and status.can_check and not status.can_activate:
            # Esa prueba es entrar en el proveedor con una cuenta: no se puede hacer sin nadie.
            rest = " Mientras, sigue la configuración anterior." if status.is_on else ""
            result.pending.append(
                f"{capability.name}: falta que una persona la pruebe y la active en la "
                f"consola.{rest}"
            )
            return
        services.activate(capability, CLI)
        result.changes.append(f"{capability.name}: activada.")


@contextmanager
def _named(capability: Capability) -> Iterator[None]:
    """Dice de qué capacidad es el error."""
    try:
        yield
    except InvalidValuesError as error:
        raise ManifestError(f"{capability.name}: {' '.join(error.errors.values())}") from None
    except CapabilityError as error:
        raise ManifestError(f"{capability.name}: {error}") from None
