"""Trabajo que no debe retrasar la respuesta, en hilos de este mismo proceso.

Sirve para enviar correo: así la respuesta tarda lo mismo haya o no a quien escribir. Si el
proceso muere, lo pendiente se pierde y la persona lo pide otra vez.
"""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from django.db import connections

logger = logging.getLogger("kroniam.background")

WORKERS = 2
# Con el servidor de correo caído, cada envío tarda segundos: la cola no crece sin fin.
PENDING = 200

_lock = threading.Lock()
_slots = threading.BoundedSemaphore(PENDING)
_pool: ThreadPoolExecutor | None = None


def run(task: Callable[[], object]) -> None:
    global _pool
    if not _slots.acquire(blocking=False):
        logger.error("Hay demasiado trabajo pendiente: se descarta.")
        return
    with _lock:
        # Al usarlo y no al importar: los hilos no pasan a los procesos de Gunicorn.
        _pool = _pool or ThreadPoolExecutor(WORKERS, thread_name_prefix="kroniam")
    _pool.submit(_guarded, task)


def _guarded(task: Callable[[], object]) -> None:
    try:
        task()
    except Exception as error:
        # Solo el tipo: el texto puede llevar un correo.
        logger.error("Falló un trabajo en segundo plano: %s", type(error).__name__)
    finally:
        connections.close_all()
        _slots.release()
