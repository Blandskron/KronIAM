"""La instancia: su estado y sus capacidades, como «Sistema» y «Capacidades» en la consola."""

from collections.abc import Callable, Mapping
from typing import Any

from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from accounts.services import TooManyLoginsError
from api.base import ApiView, listed
from api.errors import Conflict
from api.external import RETURN, LocalPath
from api.fields import Strict
from api.operations import operation
from api.rules import Effect, Recent, Risk
from audit.services import Actor
from authorization.catalog import Permission
from capabilities import services
from capabilities.definitions import Capability
from capabilities.services import CapabilityError, InvalidValuesError, State, TooManyChecksError
from core.config import Profile
from installation import system
from social_access import flow

TAG = "Capacidades"
CODES = {state: state.name.lower() for state in State}
STATES = {
    CODES[State.AVAILABLE]: "nadie la ha añadido",
    CODES[State.UNCONFIGURED]: "se eligió y falta todo",
    CODES[State.INCOMPLETE]: "falta lo que dice `reasons`",
    CODES[State.READY]: "lista para activar",
    CODES[State.ACTIVE]: "en uso",
    CODES[State.FAILING]: "activa, pero la última vez falló: mira `failure`",
    CODES[State.DISABLED]: "apagada; conserva sus datos",
}
TESTS = {
    "none": "no le hace falta",
    "message": "`testCapability` envía un correo a quien la pide",
    "browser": "`testCapability` da la dirección del proveedor, donde entra quien la pide",
}
RESULTS = {
    "passed": "funciona",
    "failed": "no funciona, y `detail` dice por qué",
    "browser": "lleva a la persona a `url`; el resultado se ve al volver, en `getCapability`",
}


def meanings(texts: Mapping[str, str]) -> str:
    return "\n".join(f"- `{code}`: {text}." for code, text in texts.items())


class NotReady(Conflict):
    default_code = "not_ready"
    default_detail = "Falta algo para poder hacerlo, y `detail` dice qué."


class TooManyTests(APIException):
    status_code = 429
    default_code = "too_many_attempts"
    default_detail = "Demasiadas pruebas seguidas. Espera unos minutos."


# Estado


class NoticeSerializer(serializers.Serializer[Any]):
    title = serializers.CharField()
    text = serializers.CharField()


class SystemSerializer(serializers.Serializer[Any]):
    version = serializers.CharField(help_text="La de KronIAM.")
    django = serializers.CharField(help_text="La de Django.")
    profile = serializers.ChoiceField(choices=[one.value for one in Profile])
    database = serializers.ChoiceField(choices=["sqlite", "postgresql"])
    database_version = serializers.CharField()
    public_url = serializers.CharField(allow_null=True, help_text="Es también el emisor.")
    public_url_managed = serializers.BooleanField(
        help_text="Si la fija el despliegue. Si no, se confirmó al instalar."
    )
    instance_id = serializers.UUIDField()
    initialized_at = serializers.DateTimeField()
    audit_retention_days = serializers.IntegerField()
    last_backup_at = serializers.DateTimeField(
        allow_null=True, help_text="Solo consta con SQLite. La de PostgreSQL la hace el operador."
    )
    last_maintenance_at = serializers.DateTimeField(
        allow_null=True, help_text="Lo hace solo el servidor, una vez al día."
    )
    notices = NoticeSerializer(many=True, help_text="Lo que conviene resolver, para la persona.")


class SystemView(ApiView):
    @operation(
        "getSystem",
        "Estado de la instancia",
        tag="Instancia",
        access=Permission.SYSTEM_READ,
        answer=SystemSerializer,
        description="Versión, base de datos, dirección pública, última copia y avisos.",
    )
    def get(self, request: Request) -> Response:
        found = vars(system.system()) | {"notices": system.notices()}
        return Response(SystemSerializer(found).data)


# Capacidades


class CapabilitySerializer(serializers.Serializer[Any]):
    code = serializers.SlugField()
    name = serializers.CharField()
    summary = serializers.CharField(help_text="Qué hace.")
    state = serializers.ChoiceField(choices=list(STATES), help_text=meanings(STATES))
    enabled = serializers.BooleanField(help_text="Si está activada, funcione o no.")
    reasons = serializers.ListField(
        child=serializers.CharField(), help_text="Qué falta para activarla, para la persona."
    )
    failure = serializers.CharField(help_text="Qué falla al usarla. Vacío si funciona.")
    failing_since = serializers.DateTimeField(allow_null=True)
    pending = serializers.BooleanField(help_text="Hay algo guardado que aún no se usa.")
    requires = serializers.ListField(
        child=serializers.SlugField(), help_text="Las que tienen que estar activas antes."
    )
    test = serializers.ChoiceField(choices=list(TESTS), help_text=meanings(TESTS))
    can_test = serializers.BooleanField()
    can_activate = serializers.BooleanField()


class ChoiceSerializer(serializers.Serializer[Any]):
    value = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]


class SettingSerializer(serializers.Serializer[Any]):
    name = serializers.SlugField(help_text="Su clave en `values`.")
    label = serializers.CharField()  # type: ignore[assignment]
    help = serializers.CharField()
    choices = ChoiceSerializer(many=True, help_text="Los valores posibles, si son fijos.")
    required = serializers.BooleanField()  # type: ignore[assignment]
    secret = serializers.BooleanField(help_text="Se guarda cifrado y no se vuelve a enseñar.")
    managed = serializers.BooleanField(help_text="Lo fija el despliegue: aquí no se cambia.")
    is_set = serializers.BooleanField(help_text="Si tiene un valor que se puede leer.")
    value = serializers.CharField(allow_null=True, help_text="`null` si es un secreto.")


class GivenSerializer(serializers.Serializer[Any]):
    name = serializers.CharField()
    value = serializers.CharField()


class CapabilityDetailSerializer(CapabilitySerializer):
    settings = SettingSerializer(many=True)
    given = GivenSerializer(
        many=True, help_text="Lo que hay que copiar en el otro servicio, como la vuelta."
    )
    tested_at = serializers.DateTimeField(allow_null=True)
    can_restore = serializers.BooleanField(
        help_text="Si hay una configuración anterior que funcionó."
    )


class CapabilityBody(Strict):
    values = serializers.DictField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=4096),
        help_text=(
            "Todos los datos, por su nombre en `settings`. Uno que falte queda vacío. Un secreto "
            "que no se envíe se conserva, salvo que cambie la conexión para la que se escribió."
        ),
    )


class CapabilityTestBody(Strict):
    return_to = LocalPath(
        required=False,
        help_text="Con `browser`, la ruta de tu front a la que vuelve la persona. Si no, `/`.",
    )


class CapabilityTestSerializer(serializers.Serializer[Any]):
    result = serializers.ChoiceField(choices=list(RESULTS), help_text=meanings(RESULTS))
    detail = serializers.CharField()
    url = serializers.CharField(allow_null=True)


def _shown(status: services.Status) -> dict[str, Any]:
    capability = status.capability
    test = "message" if capability.check else "browser" if capability.trial else "none"
    return vars(status) | {
        "code": capability.code,
        "name": capability.name,
        "summary": capability.summary,
        "state": CODES[status.state],
        "enabled": status.is_on,
        "requires": capability.requires,
        "test": test,
        "can_test": status.can_check,
    }


class CapabilityBase(ApiView):
    @property
    def capability(self) -> Capability:
        found = services.find(self.kwargs["code"])
        if found is None:
            raise NotFound
        return found

    @property
    def author(self) -> Actor:
        return Actor.user(self.actor.pk)

    def attempt[T](self, change: Callable[[], T]) -> T:
        try:
            return change()
        except InvalidValuesError as error:
            raise ValidationError({name: [text] for name, text in error.errors.items()}) from None
        except TooManyChecksError:
            raise TooManyTests from None
        except CapabilityError as error:
            raise NotReady(str(error)) from None

    def shown(self) -> Response:
        capability = self.capability
        current, revision = services.latest(capability)
        settings = [
            {
                "name": field.name,
                "label": field.label,
                "help": field.help,
                "choices": [{"value": value, "label": label} for value, label in field.choices],
                "required": field.required,
                "secret": field.secret,
                "managed": field.name in current.managed,
                "is_set": bool(current.values[field.name]),
                "value": None if field.secret else current.values[field.name],
            }
            for field in capability.fields
        ]
        found = _shown(services.status(capability)) | {
            "settings": settings,
            "given": [{"name": name, "value": value} for name, value in capability.given()],
            "tested_at": revision.checked_at if revision else None,
            "can_restore": services.previous(capability) is not None,
        }
        return Response(CapabilityDetailSerializer(found).data)


class CapabilitiesView(ApiView):
    @operation(
        "listCapabilities",
        "Capacidades y su estado",
        tag=TAG,
        access=Permission.SYSTEM_READ,
        answer=CapabilitySerializer(many=True),
        description="Todas las de esta versión, también las que nadie ha añadido.",
    )
    def get(self, request: Request) -> Response:
        return listed([_shown(status) for status in services.statuses()], CapabilitySerializer)


class CapabilityView(CapabilityBase):
    @operation(
        "getCapability",
        "Una capacidad, con sus datos",
        tag=TAG,
        access=Permission.SYSTEM_READ,
        answer=CapabilityDetailSerializer,
        description="Lo que enseña es lo último guardado, esté en uso o no.",
        found=True,
    )
    def get(self, request: Request, code: str) -> Response:
        return self.shown()

    @operation(
        "configureCapability",
        "Guardar los datos de una capacidad",
        tag=TAG,
        access=Permission.SYSTEM_MANAGE,
        body=CapabilityBody,
        answer=CapabilityDetailSerializer,
        description=(
            "Guardar no cambia lo que se usa: después se prueba y se activa. `fields` dice qué "
            "dato no vale."
        ),
        examples={
            "Correo": {
                "values": {
                    "host": "smtp.example.org",
                    "port": "587",
                    "security": "starttls",
                    "username": "kroniam",
                    "password": "la-de-tu-servidor",
                    "sender": "Mi tienda <hola@example.org>",
                }
            }
        },
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.MEDIUM,
        found=True,
        errors=(NotReady,),
    )
    def put(self, request: Request, code: str) -> Response:
        capability, given = self.capability, self.sent()["values"]
        fixed = services.latest(capability)[0].managed
        known = {field.name for field in capability.fields}
        wrong = {name: ["Lo fija el despliegue."] for name in given.keys() & fixed}
        wrong |= {name: ["No existe."] for name in given.keys() - known}
        if wrong:
            raise ValidationError(wrong)

        def change() -> None:
            services.add(capability, self.author)
            services.configure(capability, given, self.author)

        # Si algún dato no vale, tampoco queda añadida.
        with transaction.atomic():
            self.attempt(change)
        return self.shown()


class CapabilityTestView(CapabilityBase):
    @operation(
        "testCapability",
        "Probar lo último guardado",
        tag=TAG,
        access=Permission.SYSTEM_MANAGE,
        body=CapabilityTestBody,
        answer=CapabilityTestSerializer,
        description=f"Hace falta antes de activar la que tenga datos. {RETURN}",
        examples={"Correo": {}, "Un proveedor": {"return_to": "/ajustes"}},
        recent=Recent.PASSWORD,
        effect=Effect.EXTERNAL,
        risk=Risk.MEDIUM,
        idempotent=False,
        found=True,
        errors=(NotReady, TooManyTests, TooManyLoginsError),
    )
    def post(self, request: Request, code: str) -> Response:
        capability, front = self.capability, self.sent().get("return_to", "/")
        found: dict[str, str | None]
        if capability.trial is None:
            # Solo a quien la pide: así no sirve para escribir a otras personas.
            to = self.actor.email
            failure = self.attempt(lambda: services.check(capability, self.author, to))
            text = failure or f"Mira el mensaje en {to}."
            found = {"result": "failed" if failure else "passed", "detail": text, "url": None}
        else:
            url = self.attempt(lambda: services.start_trial(capability, self.http, self.author))
            flow.return_to(self.http, front)
            found = {"result": "browser", "detail": capability.trial_help, "url": url}
        return Response(CapabilityTestSerializer(found).data)


class CapabilityActivateView(CapabilityBase):
    @operation(
        "activateCapability",
        "Empezar a usar lo último guardado",
        tag=TAG,
        access=Permission.SYSTEM_MANAGE,
        answer=CapabilityDetailSerializer,
        description="Una sin datos, como `signup`, se activa directamente.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        found=True,
        errors=(NotReady,),
    )
    def post(self, request: Request, code: str) -> Response:
        capability = self.capability

        def change() -> None:
            if not capability.fields:
                services.add(capability, self.author)
            services.activate(capability, self.author)

        with transaction.atomic():
            self.attempt(change)
        return self.shown()


class CapabilityDeactivateView(CapabilityBase):
    @operation(
        "deactivateCapability",
        "Dejar de usar una capacidad",
        tag=TAG,
        access=Permission.SYSTEM_MANAGE,
        answer=CapabilityDetailSerializer,
        description=(
            "Al momento, para todos. Conserva sus datos. No se puede si otra la necesita o si "
            "ningún propietario pudiera entrar después."
        ),
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        found=True,
        errors=(NotReady,),
    )
    def post(self, request: Request, code: str) -> Response:
        self.attempt(lambda: services.deactivate(self.capability, self.author))
        return self.shown()


class CapabilityRestoreView(CapabilityBase):
    @operation(
        "restoreCapability",
        "Volver a la última configuración que funcionó",
        tag=TAG,
        access=Permission.SYSTEM_MANAGE,
        answer=CapabilityDetailSerializer,
        description="Si está activa, se usa en el acto.",
        recent=Recent.PASSWORD,
        effect=Effect.WRITE,
        risk=Risk.HIGH,
        idempotent=False,
        found=True,
        errors=(NotReady,),
    )
    def post(self, request: Request, code: str) -> Response:
        self.attempt(lambda: services.restore(self.capability, self.author))
        return self.shown()
