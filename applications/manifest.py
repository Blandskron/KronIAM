"""Registro de una aplicación desde un manifiesto, con ``kroniam register-application``.

El manifiesto declara la aplicación, sus roles y sus clientes, nunca un secreto. Aplicarlo de
nuevo no cambia nada y dice qué cambió. Nada se retira sin ``prune``. Quien ejecuta órdenes ya
controla el servidor, así que no se comprueban roles: se audita con ``actor=cli``.
"""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.contrib.auth.hashers import check_password
from django.db import transaction
from oauth2_provider.generators import generate_client_secret

from applications.models import (
    Application,
    ApplicationAccess,
    ApplicationRole,
    ApplicationRoleAssignment,
    Client,
)
from applications.services import client_type
from audit.services import CLI, record
from organizations.models import Organization

# Lo que genera KronIAM tiene 128; uno propio no puede ser mucho más débil.
MINIMUM_SECRET = 32
_TOP = {"code", "name", "resource", "first_party", "organization", "roles", "clients"}
_ROLE = {"code", "name"}
_CLIENT = {"name", "kind", "redirect_uris", "post_logout_redirect_uris", "secret_file"}


class ManifestError(Exception):
    """El manifiesto no se puede aplicar. El mensaje dice por qué y nada se ha cambiado."""


@dataclass(frozen=True)
class RoleSpec:
    code: str
    name: str


@dataclass(frozen=True)
class ClientSpec:
    name: str
    kind: str
    redirects: tuple[str, ...]
    logouts: tuple[str, ...]
    secret_file: Path | None


@dataclass(frozen=True)
class Manifest:
    code: str
    name: str
    resource: str
    first_party: bool
    organization: str | None
    roles: tuple[RoleSpec, ...]
    clients: tuple[ClientSpec, ...]


@dataclass
class Result:
    changes: list[str] = field(default_factory=list)
    # Lo que no se toca sin ``prune``: no es un cambio.
    notices: list[str] = field(default_factory=list)
    # Identificador público de cada cliente, para configurar la aplicación.
    client_ids: dict[str, str] = field(default_factory=dict)


def read(path: Path) -> Manifest:
    """Lee y valida la forma del manifiesto. Las rutas se resuelven desde su carpeta."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ManifestError(f"No se puede leer el manifiesto ({type(error).__name__}).") from None
    except tomllib.TOMLDecodeError as error:
        raise ManifestError(f"El manifiesto no es TOML válido: {error}.") from None
    _only(data, _TOP, "el manifiesto")
    roles = tuple(_role(item) for item in _list(data, "roles"))
    clients = tuple(_client(item, path.parent) for item in _list(data, "clients"))
    for kind, names in (("rol", [r.code for r in roles]), ("cliente", [c.name for c in clients])):
        if len(set(names)) != len(names):
            raise ManifestError(f"Hay un {kind} repetido.")
    return Manifest(
        code=_text(data, "code"),
        name=_text(data, "name"),
        resource=_text(data, "resource", required=False),
        first_party=_flag(data, "first_party"),
        organization=_text(data, "organization", required=False) or None,
        roles=roles,
        clients=clients,
    )


@transaction.atomic
def apply(
    manifest: Manifest, *, prune: bool = False, renew: frozenset[str] = frozenset()
) -> Result:
    """Deja la instancia como dice el manifiesto. Si algo falla, no cambia nada en la base."""
    result = Result()
    organization = _organization(manifest.organization)
    application = _application(manifest, organization, result)
    _roles(application, manifest.roles, prune, result)
    _clients(application, manifest.clients, prune, renew, result)
    return result


# Aplicación


def _organization(slug: str | None) -> Organization:
    found = Organization.objects.filter(**({"slug": slug} if slug else {"is_default": True}))
    organization = found.first()
    if organization is None:
        raise ManifestError(f"No existe la organización '{slug}'.")
    return organization


def _application(manifest: Manifest, organization: Organization, result: Result) -> Application:
    everywhere = Application.objects.across_organizations()
    application = everywhere.select_for_update().filter(code=manifest.code).first()
    new = application is None
    if application is None:
        application = Application(organization=organization, code=manifest.code)
    elif application.organization_id != organization.pk:
        raise ManifestError("La aplicación ya existe en otra organización.")
    changed = [
        name
        for name in ("name", "resource", "first_party")
        if getattr(application, name) != getattr(manifest, name)
    ]
    if not new and not changed:
        return application
    application.name, application.resource = manifest.name, manifest.resource
    application.first_party = manifest.first_party
    application.full_clean(validate_unique=False, validate_constraints=False)
    if manifest.resource and everywhere.filter(resource=manifest.resource).exclude(
        pk=application.pk
    ):
        raise ManifestError("Otra aplicación ya usa ese identificador de recurso.")
    application.save()
    if new:
        _record("application.created", application)
        ApplicationAccess.objects.create(application=application, organization=organization)
        _record("application.given", application)
        result.changes.append(f"Aplicación {application.code} registrada.")
    else:
        _record("application.updated", application)
        result.changes.append(f"Aplicación {application.code}: {', '.join(changed)} cambiado.")
    return application


# Roles


def _roles(
    application: Application, wanted: tuple[RoleSpec, ...], prune: bool, result: Result
) -> None:
    current = {role.code: role for role in ApplicationRole.objects.filter(application=application)}
    for spec in wanted:
        role = current.pop(spec.code, None)
        if role is None:
            role = ApplicationRole(application=application, code=spec.code, name=spec.name)
            role.full_clean()
            role.save(force_insert=True)
            _record("application_role.created", application, role=spec.code)
            result.changes.append(f"Rol {spec.code} creado.")
        elif role.name != spec.name:
            role.name = spec.name
            role.full_clean()
            role.save(update_fields=["name"])
            _record("application_role.updated", application, role=spec.code)
            result.changes.append(f"Rol {spec.code}: nombre cambiado.")
    for code, role in sorted(current.items()):
        if not prune:
            result.notices.append(f"Rol {code}: no está en el manifiesto; se conserva.")
            continue
        assignments = ApplicationRoleAssignment.objects.across_organizations().filter(role=role)
        count = assignments.delete()[0]
        role.delete()
        _record("application_role.deleted", application, role=code)
        result.changes.append(f"Rol {code} retirado, con {count} asignaciones.")


# Clientes


def _clients(
    application: Application,
    wanted: tuple[ClientSpec, ...],
    prune: bool,
    renew: frozenset[str],
    result: Result,
) -> None:
    unknown = renew - {spec.name for spec in wanted}
    if unknown:
        raise ManifestError(f"--renew-secret nombra un cliente que no está: {sorted(unknown)[0]}.")
    current: dict[str, Client] = {}
    for client in Client.objects.filter(application=application).order_by("created"):
        current.setdefault(client.name, client)
    for spec in wanted:
        found = current.pop(spec.name, None)
        if found is None:
            client = _new_client(application, spec)
            result.changes.append(f"Cliente {spec.name} creado.")
        else:
            client = found
            _update_client(client, spec, spec.name in renew, result)
        result.client_ids[spec.name] = client.client_id
    for name, client in sorted(current.items()):
        if not client.enabled:
            continue
        if not prune:
            result.notices.append(f"Cliente {name}: no está en el manifiesto; sigue activo.")
            continue
        client.enabled = False
        client.save(update_fields=["enabled", "updated"])
        _record("client.disabled", application, client=client)
        result.changes.append(f"Cliente {name} desactivado.")


def _new_client(application: Application, spec: ClientSpec) -> Client:
    secret = _secret(spec, existing=None, renew=False) or generate_client_secret()
    client = Client(
        application=application,
        name=spec.name,
        kind=spec.kind,
        client_type=client_type(spec.kind),
        client_secret=secret,
        authorization_grant_type=Client.GRANT_AUTHORIZATION_CODE,
        algorithm=Client.RS256_ALGORITHM,
        redirect_uris=" ".join(spec.redirects),
        post_logout_redirect_uris=" ".join(spec.logouts),
    )
    client.full_clean()
    client.save(force_insert=True)
    _record("client.created", application, client=client)
    return client


def _update_client(client: Client, spec: ClientSpec, renew: bool, result: Result) -> None:
    application = client.application
    if client.kind != spec.kind:
        raise ManifestError(f"El cliente {spec.name} es {client.kind}: no cambia de tipo.")
    redirects, logouts = " ".join(spec.redirects), " ".join(spec.logouts)
    if (client.redirect_uris, client.post_logout_redirect_uris) != (redirects, logouts):
        client.redirect_uris, client.post_logout_redirect_uris = redirects, logouts
        client.full_clean()
        client.save(update_fields=["redirect_uris", "post_logout_redirect_uris", "updated"])
        _record("client.updated", application, client=client)
        result.changes.append(f"Cliente {spec.name}: retornos cambiados.")
    if not client.enabled:
        client.enabled = True
        client.save(update_fields=["enabled", "updated"])
        _record("client.enabled", application, client=client)
        result.changes.append(f"Cliente {spec.name} activado.")
    secret = _secret(spec, existing=client, renew=renew)
    if secret is not None:
        client.client_secret = secret
        client.save(update_fields=["client_secret", "updated"])
        _record("client.secret_renewed", application, client=client)
        result.changes.append(f"Cliente {spec.name}: secreto cambiado.")


def _secret(spec: ClientSpec, existing: Client | None, renew: bool) -> str | None:
    """El secreto que hay que guardar, o ``None`` si no cambia.

    Si el archivo existe, se lee. Si no, se genera uno y se escribe una sola vez, legible solo
    por quien ejecuta la orden. A un cliente que ya existe solo se le crea otro si se pide.
    """
    if spec.kind == Client.Kind.FRONTEND or spec.secret_file is None:
        return None
    path = spec.secret_file
    if path.exists() and not renew:
        value = path.read_text(encoding="utf-8").strip()
        if len(value) < MINIMUM_SECRET or not value.isprintable() or " " in value:
            raise ManifestError(
                f"El secreto de {spec.name} debe tener al menos {MINIMUM_SECRET} caracteres "
                "sin espacios."
            )
        if existing is not None and check_password(value, existing.client_secret):
            return None
        return value
    if existing is not None and not renew:
        raise ManifestError(
            f"Falta el archivo del secreto de {spec.name}. Si se ha perdido, "
            f"--renew-secret {spec.name} crea otro y el anterior deja de valer."
        )
    value = str(generate_client_secret())
    if renew and path.exists():
        path.unlink()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8") as file:
        file.write(value + "\n")
    return value


# Forma


def _only(data: Any, allowed: set[str], where: str) -> None:
    if not isinstance(data, dict):
        raise ManifestError(f"{where.capitalize()} debe ser una tabla.")
    extra = set(data) - allowed
    if extra:
        name = sorted(extra)[0]
        hint = " Los secretos van en un archivo: secret_file." if "secret" in name else ""
        raise ManifestError(f"Clave desconocida en {where}: {name}.{hint}")


def _list(data: dict[str, Any], name: str) -> list[Any]:
    value = data.get(name, [])
    if not isinstance(value, list):
        raise ManifestError(f"'{name}' debe ser una lista.")
    return value


def _text(data: dict[str, Any], name: str, *, required: bool = True) -> str:
    value = data.get(name, "")
    if not isinstance(value, str) or (required and not value):
        raise ManifestError(f"Falta '{name}', que debe ser un texto.")
    return value


def _flag(data: dict[str, Any], name: str) -> bool:
    value = data.get(name, False)
    if not isinstance(value, bool):
        raise ManifestError(f"'{name}' debe ser true o false.")
    return value


def _strings(data: dict[str, Any], name: str) -> tuple[str, ...]:
    value = _list(data, name)
    if not all(isinstance(item, str) for item in value):
        raise ManifestError(f"'{name}' debe ser una lista de textos.")
    return tuple(value)


def _role(item: Any) -> RoleSpec:
    _only(item, _ROLE, "un rol")
    return RoleSpec(code=_text(item, "code"), name=_text(item, "name"))


def _client(item: Any, base: Path) -> ClientSpec:
    _only(item, _CLIENT, "un cliente")
    name, kind = _text(item, "name"), _text(item, "kind")
    if kind not in Client.Kind.values:
        raise ManifestError(f"El tipo de {name} debe ser web, frontend o api.")
    file = _text(item, "secret_file", required=False)
    if kind == Client.Kind.FRONTEND and file:
        raise ManifestError(f"{name} es un frontend: no tiene secreto.")
    if kind != Client.Kind.FRONTEND and not file:
        raise ManifestError(f"{name} necesita secret_file: dónde leer o escribir su secreto.")
    return ClientSpec(
        name=name,
        kind=kind,
        redirects=_strings(item, "redirect_uris"),
        logouts=_strings(item, "post_logout_redirect_uris"),
        secret_file=(base / file) if file else None,
    )


def _record(
    action: str, application: Application, *, client: Client | None = None, role: str = ""
) -> None:
    metadata = {"client_id": client.client_id} if client else {"role": role} if role else None
    record(
        action,
        actor=CLI,
        target=("application", application.pk),
        organization_id=application.organization_id,
        metadata=metadata,
    )
