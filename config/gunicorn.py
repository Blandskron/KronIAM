"""Ajustes de Gunicorn. Se cargan con ``-c python:config.gunicorn`` (orden ``serve``)."""

import os

from core.config import load
from core.logs import logging_config

_config = load(os.environ)

bind = f"0.0.0.0:{_config.port}"
worker_class = "gthread"
workers = 2
# Los hilos esperan a clientes lentos; los cálculos de contraseña tienen su propio tope.
threads = 8
# Al parar, termina lo que está en curso. Deja margen a los 30 s de los orquestadores.
graceful_timeout = 25
# La raíz puede ser de solo lectura, y /tmp puede estar en disco y retrasar el latido.
# macOS no la tiene.
worker_tmp_dir = "/dev/shm" if os.path.isdir("/dev/shm") else None  # noqa: S108
control_socket_disable = True

# Sin registro de accesos: las rutas de /recover/ son secretas. Ya lo hace RequestLogMiddleware.
accesslog = None
logconfig_dict = logging_config(_config.log_level)
# Sustituye los manejadores que Gunicorn ya ha puesto, que no escriben JSON.
logconfig_dict["loggers"]["gunicorn.error"] = {"handlers": [], "level": "INFO", "propagate": True}
# Con ``logconfig_dict`` Gunicorn registra los accesos aunque ``accesslog`` sea None.
logconfig_dict["loggers"]["gunicorn.access"] = {
    "handlers": [],
    "level": "CRITICAL",
    "propagate": False,
}


def post_worker_init(worker: object) -> None:
    """Cada proceso, ya con la aplicación cargada, se ocupa del mantenimiento diario."""
    from installation import maintenance

    maintenance.keep_running()


# Las cabeceras de proxy las resuelve ProxyHeadersMiddleware con KRONIAM_TRUSTED_PROXIES.
forwarded_allow_ips = ""
secure_scheme_headers: dict[str, str] = {}
