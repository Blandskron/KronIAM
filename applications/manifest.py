"""Registro de una aplicación desde un manifiesto, con ``kroniam register-application``.

El manifiesto declara la aplicación, sus permisos, sus roles y sus clientes, nunca un secreto.
Aplicarlo de nuevo no cambia nada y dice qué cambió. Nada se retira sin ``prune``, salvo los
permisos de un rol y los roles o permisos de un servicio o agente, que son los que dice.
Quien ejecuta órdenes ya controla el servidor, así que no se comprueban roles: se audita con
``actor=cli``.
"""

import os
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from django.contrib.auth.hashers import check_password
from django.db import transaction
from oauth2_provider.generators import generate_client_secret

from accounts.models import User
from applications.administration import leave
from applications.models import (
    Application,
    ApplicationAccess,
    ApplicationRole,
    Client,
    ClientPermission,
    ClientRole,
    DefinedPermission,
)
from applications.roles import remove
from applications.services import (
    check_machine,
    check_required_resource,
    client_type,
    forget_tokens,
    replace_secret,
    resource_taken,
)
from applications.uris import canonical
from audit.services import CLI, record
from organizations.models import Organization

# Lo que genera KronIAM tiene 128; uno propio no puede ser mucho más débil.
MINIMUM_SECRET = 32
_TOP = {"code", "name", "resource", "requires_resource", "first_party", "organization"}
_TOP |= {"permissions", "roles", "clients"}
_PERMISSION = {"code", "name"}
_ROLE = {"code", "name", "permissions"}
_CLIENT = {"name", "kind", "redirect_uris", "post_logout_redirect_uris", "secret_file"}
_CLIENT |= {"expires", "responsible", "roles", "kroniam_permissions"}
_MACHINES = {Client.Kind.SERVICE, Client.Kind.AGENT}


class ManifestError(Exception):
    """El manifiesto no se puede aplicar. El mensaje dice por qué y nada se ha cambiado."""


@dataclass(frozen=True)
class PermissionSpec:
    code: str
    name: str


@dataclass(frozen=True)
class RoleSpec:
    code: str
    name: str
    # ``None`` si no los nombra: entonces no se tocan los que tenga.
    permissions: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ClientSpec:
    name: str
    kind: str
    redirects: tuple[str, ...]
    logouts: tuple[str, ...]
    secret_file: Path | None
    # Solo de un servicio o un agente.
    expires_at: datetime | None = None
    responsible: str = ""
    roles: tuple[str, ...] = ()
    # ``None`` si no administra KronIAM. Vacía si sí, y todavía no puede nada.
    kroniam_permissions: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Manifest:
    code: str
    name: str
    resource: str
    requires_resource: bool
    first_party: bool
    organization: str | None
    permissions: tuple[PermissionSpec, ...]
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
    permissions = tuple(_permission(item) for item in _list(data, "permissions"))
    roles = tuple(_role(item) for item in _list(data, "roles"))
    clients = tuple(_client(item, path.parent) for item in _list(data, "clients"))
    for kind, names in (
        ("permiso", [p.code for p in permissions]),
        ("rol", [r.code for r in roles]),
        ("cliente", [c.name for c in clients]),
    ):
        if len(set(names)) != len(names):
            raise ManifestError(f"Hay un {kind} repetido.")
    return Manifest(
        code=_text(data, "code"),
        name=_text(data, "name"),
        resource=_text(data, "resource", required=False),
        requires_resource=_flag(data, "requires_resource"),
        first_party=_flag(data, "first_party"),
        organization=_text(data, "organization", required=False) or None,
        permissions=permissions,
        roles=roles,
        clients=clients,
    )


@transaction.atomic
def apply(
    manifest: Manifest,
    *,
    prune: bool = False,
    renew: frozenset[str] = frozenset(),
    keep: timedelta = timedelta(),
) -> Result:
    """Deja la instancia como dice el manifiesto. Si algo falla, no cambia nada en la base.

    ``keep`` es lo que sigue valiendo el secreto anterior de cada cliente al que se le cambie.
    """
    result = Result()
    organization = _organization(manifest.organization)
    application = _application(manifest, organization, result)
    # Antes que los roles, que los nombran; retirar, después de que dejen de nombrarlos.
    _permissions(application, manifest.permissions, result)
    _roles(application, manifest.roles, prune, result)
    _forget_permissions(application, manifest.permissions, prune, result)
    _clients(application, manifest.clients, prune, renew, keep, result)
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
        for name in ("name", "requires_resource", "first_party")
        if getattr(application, name) != getattr(manifest, name)
    ]
    # El mismo escrito de otra forma no es un cambio: sus APIs comparan el que ya reciben.
    if canonical(application.resource) != canonical(manifest.resource):
        changed.append("resource")
    if not new and not changed:
        return application
    application.name = manifest.name
    if "resource" in changed:
        application.resource = manifest.resource
    application.first_party = manifest.first_party
    application.requires_resource = manifest.requires_resource
    check_required_resource(application)
    application.full_clean(validate_unique=False, validate_constraints=False)
    if "resource" in changed:
        application.resource = canonical(application.resource)
    if resource_taken(application):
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


# Permisos


def _permissions(
    application: Application, wanted: tuple[PermissionSpec, ...], result: Result
) -> None:
    current = {p.code: p for p in DefinedPermission.objects.filter(application=application)}
    for spec in wanted:
        found = current.get(spec.code)
        if found is None:
            found = DefinedPermission(application=application, code=spec.code, name=spec.name)
            found.full_clean()
            found.save(force_insert=True)
            _record("defined_permission.created", application, permission=spec.code)
            result.changes.append(f"Permiso {spec.code} creado.")
        elif found.name != spec.name:
            found.name = spec.name
            found.full_clean()
            found.save(update_fields=["name"])
            _record("defined_permission.updated", application, permission=spec.code)
            result.changes.append(f"Permiso {spec.code}: nombre cambiado.")


def _forget_permissions(
    application: Application, wanted: tuple[PermissionSpec, ...], prune: bool, result: Result
) -> None:
    left = DefinedPermission.objects.filter(application=application).exclude(
        code__in=[spec.code for spec in wanted]
    )
    for permission in left.order_by("code"):
        code = permission.code
        if not prune:
            result.notices.append(f"Permiso {code}: no está en el manifiesto; se conserva.")
            continue
        permission.delete()
        _record("defined_permission.deleted", application, permission=code)
        result.changes.append(f"Permiso {code} retirado.")


def _role_permissions(role: ApplicationRole, spec: RoleSpec, result: Result) -> None:
    """Los que dice el manifiesto y ninguno más."""
    if spec.permissions is None:
        return
    wanted, before = set(spec.permissions), set(role.permissions.values_list("code", flat=True))
    if wanted == before:
        return
    found = DefinedPermission.objects.filter(application=role.application, code__in=wanted)
    if unknown := sorted(wanted - {p.code for p in found}):
        raise ManifestError(f"El rol {spec.code} da un permiso que no existe: {unknown[0]}.")
    role.permissions.set(found)
    changes: dict[str, str | bool] = {
        "added": " ".join(sorted(wanted - before)),
        "removed": " ".join(sorted(before - wanted)),
    }
    _record("application_role.permissions_changed", role.application, role=spec.code, extra=changes)
    result.changes.append(f"Rol {spec.code}: permisos cambiados.")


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
        _role_permissions(role, spec, result)
    for code, role in sorted(current.items()):
        if not prune:
            result.notices.append(f"Rol {code}: no está en el manifiesto; se conserva.")
            continue
        count = remove(role)
        _record("application_role.deleted", application, role=code)
        result.changes.append(f"Rol {code} retirado, con {count} asignaciones.")


# Clientes


def _clients(
    application: Application,
    wanted: tuple[ClientSpec, ...],
    prune: bool,
    renew: frozenset[str],
    keep: timedelta,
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
            _update_client(client, spec, spec.name in renew, keep, result)
        _client_roles(client, spec, result)
        _client_permissions(client, spec, result)
        result.client_ids[spec.name] = client.client_id
    for name, client in sorted(current.items()):
        if not client.enabled:
            continue
        if not prune:
            result.notices.append(f"Cliente {name}: no está en el manifiesto; sigue activo.")
            continue
        client.enabled = False
        client.save(update_fields=["enabled", "updated"])
        forget_tokens(client)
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
        expires_at=spec.expires_at,
        responsible=_responsible(spec),
        manages_kroniam=spec.kroniam_permissions is not None,
    )
    check_machine(client)
    client.full_clean()
    client.save(force_insert=True)
    _record("client.created", application, client=client)
    return client


def _update_client(
    client: Client, spec: ClientSpec, renew: bool, keep: timedelta, result: Result
) -> None:
    application = client.application
    if client.kind != spec.kind:
        raise ManifestError(f"El cliente {spec.name} es {client.kind}: no cambia de tipo.")
    if client.manages_kroniam != (spec.kroniam_permissions is not None):
        raise ManifestError(
            f"El cliente {spec.name} {'ya' if client.manages_kroniam else 'no'} administra "
            "KronIAM, y eso no cambia. Registra otro con otro nombre."
        )
    redirects, logouts = " ".join(spec.redirects), " ".join(spec.logouts)
    if (client.redirect_uris, client.post_logout_redirect_uris) != (redirects, logouts):
        client.redirect_uris, client.post_logout_redirect_uris = redirects, logouts
        client.full_clean()
        client.save(update_fields=["redirect_uris", "post_logout_redirect_uris", "updated"])
        _record("client.updated", application, client=client)
        result.changes.append(f"Cliente {spec.name}: retornos cambiados.")
    responsible = _responsible(spec)
    if (client.expires_at, client.responsible) != (spec.expires_at, responsible):
        client.expires_at, client.responsible = spec.expires_at, responsible
        check_machine(client)
        client.save(update_fields=["expires_at", "responsible", "updated"])
        _record("client.terms_changed", application, client=client)
        result.changes.append(f"Cliente {spec.name}: caducidad o responsable cambiados.")
    if not client.enabled:
        check_machine(client)
        client.enabled = True
        client.save(update_fields=["enabled", "updated"])
        _record("client.enabled", application, client=client)
        result.changes.append(f"Cliente {spec.name} activado.")
    secret = _secret(spec, existing=client, renew=renew)
    if secret is not None:
        until = replace_secret(client, secret, keep)
        _record("client.secret_renewed", application, client=client, extra=until)
        result.changes.append(f"Cliente {spec.name}: secreto cambiado.")


def _responsible(spec: ClientSpec) -> User | None:
    """Que sea un miembro activo lo comprueba ``check_machine``."""
    return User.objects.filter(email=spec.responsible.lower()).first() if spec.responsible else None


def _client_roles(client: Client, spec: ClientSpec, result: Result) -> None:
    if not client.has_roles:
        return
    application = client.application
    granted = ClientRole.objects.filter(client=client)
    current = set(granted.values_list("role__code", flat=True))
    for code in sorted(set(spec.roles) - current):
        role = ApplicationRole.objects.filter(application=application, code=code).first()
        if role is None:
            raise ManifestError(f"{spec.name} pide un rol que la aplicación no tiene: {code}.")
        ClientRole.objects.create(client=client, role=role)
        _record("client.role_granted", application, client=client, role=code)
        result.changes.append(f"Cliente {spec.name}: rol {code} dado.")
    for code in sorted(current - set(spec.roles)):
        granted.filter(role__code=code).delete()
        _record("client.role_revoked", application, client=client, role=code)
        result.changes.append(f"Cliente {spec.name}: rol {code} retirado.")


def _client_permissions(client: Client, spec: ClientSpec, result: Result) -> None:
    """Lo que puede en KronIAM, en la organización dueña. En las demás lo decide cada una."""
    if spec.kroniam_permissions is None:
        return
    application, known = client.application, ClientPermission.Code.values
    if unknown := sorted(set(spec.kroniam_permissions) - set(known)):
        raise ManifestError(
            f"A {spec.name} no se le puede dar {unknown[0]}. Solo {', '.join(known)}."
        )
    accesses = ApplicationAccess.objects.in_organization(application.organization)
    access = accesses.select_for_update().filter(application=application).first()
    if access is None:
        raise ManifestError("Su propia organización ya no usa la aplicación: dásela antes.")
    _, changes = leave(access, client, spec.kroniam_permissions, None)
    if changes:
        _record("client.permissions_changed", application, client=client, extra=changes)
        result.changes.append(f"Cliente {spec.name}: permisos en KronIAM cambiados.")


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


def _permission(item: Any) -> PermissionSpec:
    _only(item, _PERMISSION, "un permiso")
    return PermissionSpec(code=_text(item, "code"), name=_text(item, "name"))


def _role(item: Any) -> RoleSpec:
    _only(item, _ROLE, "un rol")
    return RoleSpec(
        code=_text(item, "code"),
        name=_text(item, "name"),
        permissions=_strings(item, "permissions") if "permissions" in item else None,
    )


def _client(item: Any, base: Path) -> ClientSpec:
    _only(item, _CLIENT, "un cliente")
    name, kind = _text(item, "name"), _text(item, "kind")
    if kind not in Client.Kind.values:
        raise ManifestError(f"El tipo de {name} debe ser web, frontend, api, service o agent.")
    file = _text(item, "secret_file", required=False)
    if kind == Client.Kind.FRONTEND and file:
        raise ManifestError(f"{name} es un frontend: no tiene secreto.")
    if kind != Client.Kind.FRONTEND and not file:
        raise ManifestError(f"{name} necesita secret_file: dónde leer o escribir su secreto.")
    if kind not in _MACHINES and {"expires", "roles", "kroniam_permissions"} & set(item):
        raise ManifestError(
            f"{name}: solo un servicio o un agente lleva expires, roles y kroniam_permissions."
        )
    if {"roles", "kroniam_permissions"} <= set(item):
        raise ManifestError(
            f"{name} administra KronIAM: no llama a la API de la aplicación y no lleva roles."
        )
    responsible = _text(item, "responsible", required=False)
    if (kind == Client.Kind.AGENT) != bool(responsible):
        raise ManifestError(f"{name}: un agente lleva responsible, y nadie más.")
    return ClientSpec(
        name=name,
        kind=kind,
        redirects=_strings(item, "redirect_uris"),
        logouts=_strings(item, "post_logout_redirect_uris"),
        secret_file=(base / file) if file else None,
        expires_at=_end_of(item, name),
        responsible=responsible,
        roles=_strings(item, "roles"),
        kroniam_permissions=_strings(item, "kroniam_permissions")
        if "kroniam_permissions" in item
        else None,
    )


def _end_of(item: dict[str, Any], name: str) -> datetime | None:
    """El final de ese día en UTC, como en la consola."""
    day = item.get("expires")
    if day is None:
        return None
    if not isinstance(day, date) or isinstance(day, datetime):
        raise ManifestError(f"{name}: 'expires' debe ser una fecha sin comillas, como 2027-06-30.")
    return datetime.combine(day + timedelta(days=1), time(), UTC)


def _record(
    action: str,
    application: Application,
    *,
    client: Client | None = None,
    role: str = "",
    permission: str = "",
    extra: dict[str, str | bool] | None = None,
) -> None:
    metadata: dict[str, str | bool] = {"client_id": client.client_id} if client else {}
    metadata |= extra or {}
    if role:
        metadata["role"] = role
    if permission:
        metadata["permission"] = permission
    record(
        action,
        actor=CLI,
        target=("application", application.pk),
        organization_id=application.organization_id,
        metadata=metadata,
    )
