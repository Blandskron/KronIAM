"""Forma de cada recurso. Solo sale lo que se enumera aquí."""

from typing import Any, ClassVar

from rest_framework import serializers

from accounts.models import User
from audit.models import AuditEvent
from authorization.catalog import Permission
from authorization.models import Scope


class ErrorSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(help_text="Código estable, para programas.")
    detail = serializers.CharField(help_text="Explicación, para personas.")
    fields = serializers.DictField(  # type: ignore[assignment]
        child=serializers.ListField(child=serializers.CharField()),
        required=False,
        help_text="Problemas de cada parámetro.",
    )


class MeSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    display_name = serializers.CharField(help_text="Vacío si no se ha indicado.")
    permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=[p.value for p in Permission]),
        help_text="Permisos sobre toda la instancia.",
    )


class PersonSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields: ClassVar[tuple[str, ...]] = (
            *("id", "email", "display_name", "status", "created_at", "last_login"),
        )
        read_only_fields = fields


class MemberSerializer(serializers.Serializer[Any]):
    """Lo que una aplicación ve de un miembro: lo justo para su propio directorio."""

    sub = serializers.UUIDField(source="user.id", help_text="El mismo `sub` de sus tokens.")
    name = serializers.CharField(source="user.display_name")
    email = serializers.EmailField(source="user.email")
    status = serializers.ChoiceField(
        source="directory_status",
        choices=["active", "invited", "suspended"],
        help_text="De la membresía; `suspended` también si la cuenta está suspendida.",
    )


class RoleSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(source="role.code")
    name = serializers.CharField(source="role.name")
    scope = serializers.ChoiceField(choices=Scope.choices)
    organization_id = serializers.UUIDField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)


class PersonDetailSerializer(PersonSerializer):
    roles = RoleSerializer(many=True)

    class Meta(PersonSerializer.Meta):
        fields = (*PersonSerializer.Meta.fields, "roles")
        read_only_fields = fields


class AuditEventSerializer(serializers.ModelSerializer[AuditEvent]):
    metadata = serializers.DictField(help_text="Detalles, según el hecho.")

    class Meta:
        model = AuditEvent
        fields = (
            *("id", "created_at", "action", "outcome", "actor_type", "actor_id", "subject_id"),
            *("target_type", "target_id", "organization_id", "correlation_id", "metadata"),
        )
        read_only_fields = fields


class QuerySerializer(serializers.Serializer[Any]):
    """Filtros. Uno mal escrito se rechaza: ignorarlo devolvería de más sin avisar."""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        unknown = set(self.initial_data) - set(self.fields) - {"cursor", "page_size"}
        if unknown:
            raise serializers.ValidationError(
                {name: ["Este parámetro no existe."] for name in sorted(unknown)}
            )
        return attrs


class PeopleQuery(QuerySerializer):
    q = serializers.CharField(
        required=False, max_length=254, help_text="Parte del correo o del nombre."
    )


class AuditQuery(QuerySerializer):
    actor_id = serializers.UUIDField(required=False, help_text="Quién lo hizo.")
    subject_id = serializers.UUIDField(required=False, help_text="A quién afecta.")
    action = serializers.CharField(
        required=False, max_length=100, help_text="Acción exacta, como `role.granted`."
    )
    outcome = serializers.ChoiceField(required=False, choices=AuditEvent.Outcome.choices)
    since = serializers.DateTimeField(required=False, help_text="Desde este instante, incluido.")
    until = serializers.DateTimeField(required=False, help_text="Hasta este instante, incluido.")
