import io
from collections.abc import Mapping
from typing import Any

from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import BaseParser, JSONParser

# Sobra para lo más largo que se envía, la respuesta de una passkey.
MAXIMUM = 64 * 1024


class TooLarge(APIException):
    status_code = 413
    default_detail = "El cuerpo ocupa demasiado."
    default_code = "too_large"


class SmallJsonParser(JSONParser):
    """Con un tope: DRF lee del flujo sin aplicar ``DATA_UPLOAD_MAX_MEMORY_SIZE``."""

    def parse(
        self,
        stream: Any,
        media_type: str | None = None,
        parser_context: Mapping[str, Any] | None = None,
    ) -> Any:
        content = stream.read(MAXIMUM + 1)
        if len(content) > MAXIMUM:
            raise TooLarge
        try:
            return super().parse(io.BytesIO(content), media_type, parser_context)
        except RecursionError:
            raise ParseError("El cuerpo tiene demasiados niveles.") from None


class NoBody(BaseParser):
    """Para lo que no lleva cuerpo: no se lee lo que llegue. Hay clientes que siempre mandan."""

    media_type = "*/*"

    def parse(
        self,
        stream: Any,
        media_type: str | None = None,
        parser_context: Mapping[str, Any] | None = None,
    ) -> Any:
        return {}
