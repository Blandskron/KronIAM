"""Piezas que comparten los recursos: campos, cuerpos y consultas."""

from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework import serializers

from accounts.emails import normalize_email
from authorization.catalog import Permission
from installation.services import public_url

PERMISSIONS = [p.value for p in Permission]


class Email(serializers.EmailField):
    """Lo guarda siempre igual: sin espacios alrededor y en minúsculas."""

    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data)
        try:
            return normalize_email(value)
        except ValidationError as error:
            raise serializers.ValidationError(error.messages) from None


class Password(serializers.CharField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            trim_whitespace=False,
            max_length=1024,
            style={"input_type": "password"},
            **kwargs,
        )


class Strict(serializers.Serializer[Any]):
    """Lo que se envía. Un nombre mal escrito se rechaza: ignorarlo haría otra cosa sin avisar."""

    ignored: frozenset[str] = frozenset()

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        unknown = set(self.initial_data) - set(self.fields) - self.ignored
        if unknown:
            raise serializers.ValidationError({name: ["No existe."] for name in sorted(unknown)})
        return attrs


class Query(Strict):
    """Filtros de una lista. Los de paginación los lee el paginador."""

    ignored = frozenset({"cursor", "page_size"})


class ErrorSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(help_text="Código estable, para programas.")
    detail = serializers.CharField(help_text="Explicación, para personas. Puede cambiar.")
    fields = serializers.DictField(  # type: ignore[assignment]
        child=serializers.ListField(child=serializers.CharField()),
        required=False,
        help_text="Con `invalid`, los problemas de cada campo o parámetro.",
    )


class LinkSerializer(serializers.Serializer[Any]):
    """Un enlace de un solo uso. Solo sale en esta respuesta: se guarda su hash."""

    url = serializers.CharField(
        help_text="En la dirección pública. Entrégala por un medio de confianza."
    )
    token = serializers.CharField(
        help_text="El secreto que lleva, para un front que termina el paso por su cuenta."
    )
    expires_at = serializers.DateTimeField()


def link(view: str, token: str, expires_at: datetime) -> dict[str, Any]:
    url = f"{public_url() or ''}{reverse(view, args=[token])}"
    return {"url": url, "token": token, "expires_at": expires_at}
