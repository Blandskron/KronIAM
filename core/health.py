"""Sondas de salud. Son públicas, así que no explican el motivo de un fallo."""

import logging

from django.conf import settings
from django.db import Error, connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from core.access import public

logger = logging.getLogger(__name__)


@public
@require_safe
@never_cache
def live(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


@public
@require_safe
@never_cache
def ready(request: HttpRequest) -> JsonResponse:
    if problem := _problem():
        logger.warning("Servicio no disponible", extra={"reason": problem})
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


def _problem() -> str | None:
    if settings.KRONIAM_KEYS is None:
        return "claves no cargadas"
    try:
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            return "migraciones pendientes"
    except Error as error:
        return f"base de datos inaccesible ({type(error).__name__})"
    return None
