"""Traer personas, organizaciones, membresías y vínculos de otro sistema (T4-14).

Todo o nada, y repetible: lo ya importado se reconoce por su identificador en el origen. No
sobrescribe lo que se haya cambiado aquí. Quien ejecuta órdenes ya controla el servidor, así
que no se comprueban roles: se audita con ``actor=cli``. Nadie recibe un rol.
"""

import json
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from allauth.socialaccount.models import SocialAccount
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.emails import normalize_email
from accounts.models import User
from accounts.sessions import close_sessions
from accounts.signals import access_reset
from audit.services import CLI, record
from authorization.services import keeping_reachable_owner
from importing.models import ImportedRecord
from organizations.models import Membership, Organization
from social_access.providers import for_issuer

Kind = ImportedRecord.Kind
SOURCE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}", re.ASCII)
SLUG = SOURCE
MAX_LINE = 100_000
FIELDS = {
    "organization": ({"id", "slug", "name"}, set[str]()),
    "person": ({"id", "email"}, {"name", "status", "organizations", "identities"}),
}
STATUSES = {"invited": User.Status.INVITED, "suspended": User.Status.SUSPENDED}


class ImportingError(Exception):
    """No se puede importar. Nada se ha cambiado."""


class LastOwnerError(ImportingError):
    def __init__(self) -> None:
        super().__init__("Suspendería al último propietario que puede entrar.")


@dataclass
class Outcome:
    """Qué pasó, o pasaría, con un registro."""

    line: int
    kind: str
    id: str
    # ``created``, ``updated``, ``unchanged``, ``suspended`` o ``conflict``.
    result: str = "unchanged"
    kroniam_id: str = ""
    details: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Entry:
    line: int
    kind: str
    data: Mapping[str, Any]


class _Undo(Exception):
    """Deshace la transacción de un ensayo o de una importación con conflictos."""


def _lines(path: Path) -> list[str]:
    try:
        data = sys.stdin.buffer.read() if str(path) == "-" else path.read_bytes()
        return data.decode("utf-8-sig").split("\n")
    except (OSError, UnicodeDecodeError) as error:
        raise ImportingError(f"No se puede leer el archivo ({type(error).__name__}).") from None


def read(path: Path) -> tuple[list[Entry], list[Outcome]]:
    """Los registros válidos en su forma, y un conflicto por cada uno que no lo es."""
    entries, wrong = [], []
    seen: set[tuple[str, str]] = set()
    for number, line in enumerate(_lines(path), 1):
        if not line.strip():
            continue
        entry, problems = _entry(number, line)
        key = entry.kind, str(entry.data.get("id", ""))
        if not problems and key in seen:
            problems = ["El identificador está repetido en el archivo."]
        seen.add(key)
        if problems:
            wrong.append(Outcome(number, *key, result="conflict", details=problems))
        else:
            entries.append(entry)
    if not entries and not wrong:
        raise ImportingError("El archivo no tiene ningún registro.")
    return entries, wrong


def _entry(number: int, line: str) -> tuple[Entry, list[str]]:
    empty = Entry(number, "", {})
    if len(line) > MAX_LINE:
        return empty, ["La línea es demasiado larga."]
    try:
        data = json.loads(line)
    except ValueError:
        return empty, ["No es JSON válido."]
    if not isinstance(data, dict):
        return empty, ["Debe ser un objeto JSON."]
    kind = data.pop("type", None)
    if not isinstance(kind, str) or kind not in FIELDS:
        return empty, ["«type» debe ser «person» u «organization»."]
    entry = Entry(number, kind, data)
    required, optional = FIELDS[kind]
    problems = [f"Falta «{name}»." for name in sorted(required - data.keys())]
    # Contraseñas y secretos caen aquí: se nombra el campo, nunca su valor.
    problems += [
        f"No se admite «{name[:40]}»." for name in sorted(data.keys() - required - optional)
    ]
    texts = [*required, "name", "status"]
    problems += [
        f"«{name}» debe ser un texto de 1 a 255 caracteres."
        for name in texts
        if name in data and not _is_text(data[name])
    ]
    if kind == "person" and not problems:
        problems = _person_problems(data)
    if kind == "organization" and not problems and not SLUG.fullmatch(data["slug"]):
        problems = ["«slug» solo admite minúsculas, números y guiones, hasta 63."]
    if not problems and len(data.get("name", "")) > 150:
        problems = ["«name» no puede pasar de 150 caracteres."]
    return entry, problems


def _person_problems(data: Mapping[str, Any]) -> list[str]:
    problems = []
    try:
        normalize_email(data["email"])
    except ValidationError as error:
        problems += error.messages
    if data.get("status", "invited") not in STATUSES:
        problems.append("«status» debe ser «invited» o «suspended»: se activa con un enlace.")
    organizations = data.get("organizations", [])
    if not isinstance(organizations, list) or not all(_is_text(i) for i in organizations):
        problems.append("«organizations» debe ser una lista de identificadores.")
    identities = data.get("identities", [])
    if not isinstance(identities, list) or not all(
        isinstance(i, dict) and i.keys() == {"issuer", "sub"} and all(map(_is_text, i.values()))
        for i in identities
    ):
        problems.append("«identities» debe ser una lista de objetos con «issuer» y «sub».")
    elif not all(for_issuer(i["issuer"], i["sub"]) for i in identities):
        problems.append("Un «issuer» no es la dirección de un proveedor admitido.")
    return problems


def _is_text(value: object) -> bool:
    return isinstance(value, str) and len(value.strip()) > 0 and len(value) <= 255


def apply(path: Path, source: str, *, dry_run: bool, suspend_missing: bool) -> list[Outcome]:
    """Importa todo el archivo, o nada si hay algún conflicto."""
    if not SOURCE.fullmatch(source):
        raise ImportingError("El origen solo admite minúsculas, números y guiones, hasta 63.")
    entries, wrong = read(path)
    try:
        with transaction.atomic(durable=True), keeping_reachable_owner(LastOwnerError):
            # Ya en su turno: otra importación a la vez ha terminado y se ve lo que trajo.
            run = _Run(source)
            # Primero las organizaciones: el orden del archivo no importa.
            for entry in sorted(entries, key=lambda e: e.kind != "organization"):
                run.add(entry)
            if suspend_missing:
                run.suspend_missing({str(e.data["id"]) for e in entries if e.kind == "person"})
            outcomes = sorted([*run.outcomes, *wrong], key=lambda o: (o.line == 0, o.line))
            conflicts = any(o.result == "conflict" for o in outcomes)
            if dry_run or conflicts:
                raise _Undo
            counts = {
                name: sum(o.result == name for o in outcomes)
                for name in ("created", "updated", "suspended")
            }
            if any(counts.values()):
                record("import.applied", actor=CLI, metadata={"source": source, **counts})
    except _Undo:
        for outcome in outcomes:
            if outcome.result == "created":
                # Se ha deshecho: ese identificador no llegará a existir.
                outcome.kroniam_id = ""
    return outcomes


class _Run:
    def __init__(self, source: str) -> None:
        self.source = source
        self.outcomes: list[Outcome] = []
        self.known = {
            (row.kind, row.external_id): row.local_id
            for row in ImportedRecord.objects.filter(source=source)
        }

    def add(self, entry: Entry) -> None:
        outcome = Outcome(entry.line, entry.kind, str(entry.data["id"]))
        self.outcomes.append(outcome)
        if entry.kind == "organization":
            self._organization(entry.data, outcome)
        else:
            self._person(entry.data, outcome)

    def _organization(self, data: Mapping[str, Any], outcome: Outcome) -> None:
        known = self.known.get((Kind.ORGANIZATION, data["id"]))
        if known:
            outcome.kroniam_id = str(known)
            if not Organization.objects.filter(pk=known).exists():
                _conflict(outcome, "La organización importada ya no existe aquí.")
            return
        if Organization.objects.filter(slug=data["slug"]).exists():
            _conflict(outcome, "Ya existe una organización con ese «slug».")
            return
        created = Organization.objects.create(name=data["name"].strip(), slug=data["slug"])
        self._remember(Kind.ORGANIZATION, data["id"], created.pk, outcome)
        record(
            "organization.created",
            actor=CLI,
            organization_id=created.pk,
            metadata={"via": "import"},
        )

    def _person(self, data: Mapping[str, Any], outcome: Outcome) -> None:
        email = normalize_email(data["email"])
        known = self.known.get((Kind.PERSON, data["id"]))
        same_email = User.objects.filter(email=email).first()
        if known:
            outcome.kroniam_id = str(known)
            user = User.objects.get(pk=known)
            if user.status == User.Status.DELETED:
                outcome.details.append("Se dio de baja aquí: no se vuelve a crear.")
                return
            if user.email != email:
                outcome.details.append("El correo es otro que aquí: no se cambia.")
        elif same_email:
            # Aunque sea la misma persona: decidirlo por el correo sería vincular a ciegas.
            _conflict(outcome, "Ya existe una cuenta con ese correo.")
            return
        else:
            user = User.objects.create_user(
                email,
                display_name=data.get("name", "").strip(),
                status=STATUSES[data.get("status", "invited")],
            )
            self._remember(Kind.PERSON, data["id"], user.pk, outcome)
            record("user.created", actor=CLI, subject_id=user.pk, metadata={"via": "import"})
        self._memberships(user, data.get("organizations", []), outcome)
        self._identities(user, data.get("identities", []), outcome)

    def _memberships(self, user: User, wanted: Iterable[str], outcome: Outcome) -> None:
        targets = []
        for external in wanted:
            found = self.known.get((Kind.ORGANIZATION, external))
            if found is None:
                _conflict(outcome, f"La organización «{external}» no está en el archivo.")
            else:
                targets.append(found)
        if not wanted and outcome.result == "created":
            targets = [Organization.objects.get(is_default=True).pk]
        for organization in Organization.objects.filter(pk__in=targets):
            members = Membership.objects.in_organization(organization)
            # Una retirada aquí se respeta.
            if members.filter(user=user).exists():
                continue
            Membership.objects.create(
                user=user, organization=organization, status=Membership.Status.ACTIVE
            )
            _updated(outcome, f"Miembro de {organization.slug}.")
            record(
                "membership.added",
                actor=CLI,
                subject_id=user.pk,
                organization_id=organization.pk,
                metadata={"via": "import"},
            )

    def _identities(
        self, user: User, wanted: Iterable[Mapping[str, str]], outcome: Outcome
    ) -> None:
        for identity in wanted:
            found = for_issuer(identity["issuer"], identity["sub"])
            if found is None:
                continue
            provider, uid = found
            row = SocialAccount.objects.filter(provider=provider, uid=uid).first()
            if row and row.user_id == user.pk:
                continue
            if row:
                _conflict(outcome, f"Esa cuenta de «{provider}» ya es de otra persona.")
            elif SocialAccount.objects.filter(provider=provider, user=user).exists():
                _conflict(outcome, f"Ya tiene otra cuenta de «{provider}» vinculada.")
            else:
                SocialAccount.objects.create(
                    user=user, provider=provider, uid=uid, extra_data={"label": ""}
                )
                _updated(outcome, f"Cuenta de {provider} vinculada.")
                record(
                    "external.linked",
                    actor=CLI,
                    subject_id=user.pk,
                    target=("provider", provider),
                    metadata={"via": "import"},
                )

    def suspend_missing(self, present: set[str]) -> None:
        """Quien se importó de este origen y ya no está en el archivo."""
        for (kind, external), local in sorted(self.known.items()):
            if kind != Kind.PERSON or external in present:
                continue
            user = User.objects.filter(
                pk=local, status__in=(User.Status.INVITED, User.Status.ACTIVE)
            ).first()
            if user is None:
                continue
            user.status = User.Status.SUSPENDED
            user.save(update_fields=["status"])
            close_sessions(user)
            access_reset.send(User, user=user)
            record("user.suspended", actor=CLI, subject_id=user.pk, metadata={"via": "import"})
            self.outcomes.append(
                Outcome(0, kind, external, "suspended", str(local), ["No está en el archivo."])
            )

    def _remember(self, kind: Kind, external: str, local: UUID, outcome: Outcome) -> None:
        ImportedRecord.objects.create(
            source=self.source, kind=kind, external_id=external, local_id=local
        )
        self.known[(kind, external)] = local
        outcome.result, outcome.kroniam_id = "created", str(local)


def _conflict(outcome: Outcome, text: str) -> None:
    outcome.result = "conflict"
    outcome.details.append(text)


def _updated(outcome: Outcome, text: str) -> None:
    if outcome.result == "unchanged":
        outcome.result = "updated"
    outcome.details.append(text)
