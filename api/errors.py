from typing import Any

from rest_framework.exceptions import APIException, ErrorDetail, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler


def handle(error: Exception, context: dict[str, Any]) -> Response | None:
    """Todos los errores con la misma forma: ``code`` para programas y ``detail`` para personas."""
    response = exception_handler(error, context)
    if response is None:
        return None
    if isinstance(error, ValidationError):
        response.data = {
            "code": "invalid",
            "detail": "Hay parámetros no válidos.",
            "fields": response.data,
        }
        return response
    detail = response.data["detail"]
    code = detail.code if isinstance(detail, ErrorDetail) else APIException.default_code
    response.data = {"code": code, "detail": detail}
    return response
