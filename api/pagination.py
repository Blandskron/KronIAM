from typing import Any

from django.core.exceptions import ValidationError
from rest_framework.exceptions import NotFound
from rest_framework.pagination import CursorPagination
from rest_framework.request import Request
from rest_framework.views import APIView


class Cursor(CursorPagination):
    """Páginas por posición: no se saltan ni repiten filas aunque se añadan otras."""

    page_size = 50
    max_page_size = 200
    page_size_query_param = "page_size"
    page_size_query_description = "Resultados por página, 200 como máximo."

    def paginate_queryset(
        self, queryset: Any, request: Request, view: APIView | None = None
    ) -> list[Any] | None:
        try:
            page: list[Any] | None = super().paginate_queryset(queryset, request, view)
        except ValidationError:
            # Descifrable, pero con una posición que no es de esta lista.
            raise NotFound(self.invalid_cursor_message) from None
        # Los enlaces no llevan el host de la petición.
        self.base_url = request.get_full_path()
        return page

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        link = {
            "type": ["string", "null"],
            "format": "uri-reference",
            "description": "Ruta de la página, con los mismos filtros.",
        }
        return {
            "type": "object",
            "required": ["next", "previous", "results"],
            "properties": {"next": link, "previous": link, "results": schema},
        }


class Newest(Cursor):
    ordering = "-id"


class Oldest(Cursor):
    ordering = ("created_at", "id")
