"""Llevar a una persona a Google u otro proveedor desde un front propio, y que vuelva a él."""

from typing import Any

from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound

from api.base import ApiView
from api.fields import Strict
from capabilities import services as capabilities
from core.http import local_path
from social_access import flow
from social_access.providers import PROVIDERS, ProviderError

RETURN = (
    "Al terminar, la persona vuelve a `return_to`. Si algo falló, con `error` en la dirección: "
    "`cancelled` si no lo completó, `not_linked`, `already_linked`, `too_many_attempts`, "
    "`expired`, o `rejected`, `unreachable`, `invalid`, `discovery`, `private` y `off` si el "
    "problema es de la configuración. El proveedor responde a `/login/with/<proveedor>/callback/`: "
    "el servidor de tu front tiene que pasar `/login/with/` a KronIAM."
)


class LocalPath(serializers.CharField):
    """Una ruta de este sitio. A otro no se lleva a nadie."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_length=2000, **kwargs)

    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data)
        if local_path(value, "") != value:
            raise serializers.ValidationError("Tiene que ser una ruta de tu front, como /cuenta.")
        return value


class ReturnBody(Strict):
    return_to = LocalPath(help_text="Ruta de tu front a la que vuelve.")


class DestinationSerializer(serializers.Serializer[Any]):
    url = serializers.CharField(
        help_text="Lleva allí a la persona: `location.assign(url)`. Vale diez minutos."
    )


class ProviderUnavailable(APIException):
    status_code = 503
    default_code = "provider_unavailable"
    default_detail = "No se puede ir ahora a ese proveedor."


def begin(view: ApiView, provider: str, purpose: str) -> dict[str, str]:
    current = capabilities.current(provider) if provider in PROVIDERS else None
    if current is None:
        raise NotFound
    front = view.sent()["return_to"]
    try:
        url = flow.start(view.http, provider, purpose, current[1])
    except ProviderError as error:
        raise ProviderUnavailable(flow.FAILURES[error.reason]) from None
    flow.return_to(view.http, front)
    return {"url": url}
