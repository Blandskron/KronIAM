"""Declara y documenta una operación. La parte de acceso está en ``api.rules``."""

from collections.abc import Callable, Mapping, Sequence
from functools import cache
from typing import Any

from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.serializers import ListSerializer

from accounts.attempts import TooManyLoginsError
from api.errors import CODES
from api.fields import ErrorSerializer, Query, Strict
from api.rules import Effect, Recent, Risk, Rule
from core.access import MACHINE, PUBLIC

# Códigos que no salen de un error del dominio.
NOT_AUTHENTICATED = "`not_authenticated`: no hay sesión, o ha caducado."
NO_TOKEN = "`not_authenticated`: falta el token."  # noqa: S105
INVALID_TOKEN = "`invalid_token`: el token no vale para KronIAM, o ha caducado; pide otro."  # noqa: S105
NOT_MACHINE = "`permission_denied`: es para un servicio o un agente, no para una persona."
APPROVAL = "`approval_required`: con un token no basta; lo tiene que confirmar una persona."
CSRF = "`csrf_failed`: falta `X-CSRFToken` o no es el actual; pide otro en `/api/v1/auth/`."
DENIED = "`permission_denied`: hace falta `{}` en {}."
IDLE = "`confirmation_required`: confirma la contraseña en `/api/v1/auth/confirm/` y repite."
SECOND_FACTOR = "`second_factor_required`: hace falta un segundo factor en esta sesión."
NO_PASSWORD = "`password_required`: la cuenta no tiene contraseña que confirmar; hay que fijarla."  # noqa: S105
LOGIN = "`login_required`: la cuenta no tiene contraseña; sal y entra otra vez."
INVALID = "`invalid`: el problema de cada campo está en `fields`."
UNREADABLE = "`parse_error`: el cuerpo no es JSON."
NOT_FOUND = "`not_found`: no existe, o no lo puedes ver."
NO_CURSOR = "`not_found`: el `cursor` no es de esta lista."

EMPTY = OpenApiResponse(description="Hecho. Sin cuerpo.")
DESCRIPTIONS = {200: "Correcto.", 201: "Creado."}


def operation[H: Callable[..., Any]](
    name: str,
    summary: str,
    *,
    tag: str,
    access: str,
    answer: Any = EMPTY,
    status: int = 200,
    description: str = "",
    body: type[Strict] | None = None,
    query: type[Query] | None = None,
    examples: Mapping[str, Mapping[str, Any]] | None = None,
    within: bool = False,
    applications: bool = False,
    recent: Recent = Recent.NOTHING,
    effect: Effect = Effect.READ,
    risk: Risk = Risk.LOW,
    idempotent: bool = True,
    found: bool = False,
    errors: Sequence[type[Exception]] = (),
) -> Callable[[H], H]:
    """``found``: puede no existir lo que nombra la ruta, o estar apagada su capacidad.

    ``examples`` son cuerpos de petición, por su título.
    """
    rule = Rule(access, within, applications, recent, effect, risk, idempotent)
    sent = [
        OpenApiExample(title, value=dict(value), request_only=True)
        for title, value in (examples or {}).items()
    ]
    if not isinstance(answer, OpenApiResponse):
        if isinstance(answer, ListSerializer) and query is None:
            rows: Any = type(answer.child)
            answer = _whole_list(rows)
        answer = OpenApiResponse(answer, description=DESCRIPTIONS[status])

    def decorate(handler: H) -> H:
        # Lo pide todo envío, también el que solo lee.
        csrf = handler.__name__ != "get"
        problems = _problems(
            rule, body, found or within, errors, csrf=csrf, paged=query is not None
        )
        handler.rule = rule  # type: ignore[attr-defined]
        handler.body = body  # type: ignore[attr-defined]
        return extend_schema(
            operation_id=name,
            summary=summary,
            description=description,
            tags=[tag],
            # Sin filtros propios solo quedan los de paginación, que pone el paginador.
            parameters=[query] if query and query._declared_fields else None,
            request=body,
            responses={(204 if answer is EMPTY else status): answer}
            | {
                code: OpenApiResponse(
                    ErrorSerializer, description="\n".join(f"- {text}" for text in texts)
                )
                for code, texts in sorted(problems.items())
            },
            examples=sent or None,
            auth=_security(rule, csrf=csrf),  # type: ignore[arg-type]
            extensions={"x-kroniam": rule.described()},
        )(handler)

    return decorate


@cache
def _whole_list(serializer: Any) -> Any:
    """La forma de ``api.base.listed``. Las que van por páginas ya la pone el paginador."""
    name = f"{serializer.__name__.removesuffix('Serializer')}List"
    return inline_serializer(name, {"results": serializer(many=True)})


def _security(rule: Rule, *, csrf: bool) -> list[dict[str, list[str]]]:
    """Lo que hace falta a la vez en cada uno; basta con uno."""
    if rule.access == MACHINE:
        return [{"machine": []}]
    needed: dict[str, list[str]] = {} if rule.access == PUBLIC else {"session": []}
    if csrf:
        needed["csrf"] = []
    found = [needed]
    if rule.applications:
        found.append({"application": []})
    if rule.machines:
        found.append({"machine": []})
    return found


def _problems(
    rule: Rule,
    body: type[Strict] | None,
    may_be_missing: bool,
    errors: Sequence[type[Exception]],
    *,
    csrf: bool,
    paged: bool,
) -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}

    def add(status: int, *texts: str) -> None:
        found.setdefault(status, []).extend(texts)

    if body or paged:
        add(400, INVALID)
    if body:
        add(400, UNREADABLE)
    if rule.by_token:
        add(401, INVALID_TOKEN)
    if rule.access == MACHINE:
        add(401, NO_TOKEN)
        add(403, NOT_MACHINE)
    elif rule.access != PUBLIC:
        add(401, NOT_AUTHENTICATED)
        add(403, SECOND_FACTOR)
        if rule.permission:
            where = "la organización" if rule.within else "toda la instancia"
            add(403, DENIED.format(rule.permission, where))
        if rule.permission or rule.recent:
            add(403, IDLE)
            add(403, LOGIN if rule.recent == Recent.LOGIN else NO_PASSWORD)
        if rule.grantable and not rule.machines:
            add(403, APPROVAL)
    if csrf:
        add(403, CSRF)
    if may_be_missing:
        add(404, NOT_FOUND)
    elif paged:
        add(404, NO_CURSOR)
    for error in errors:
        if error is ValidationError:
            # Sin cuerpo que revisar, y aun así puede no valer.
            add(400, INVALID)
            continue
        if issubclass(error, APIException):
            add(error.status_code, f"`{error.default_code}`: {error.default_detail}")
            continue
        status, code = CODES[error]
        if status == 403 and rule.access == PUBLIC:
            status = 401
        text = getattr(error, "message", "")
        if error is TooManyLoginsError:
            text += " `Retry-After` dice cuántos segundos."
        add(status, f"`{code}`: {text}")
    return found
