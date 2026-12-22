"""Peticiones a otros servidores sin que sirvan para llegar a la red privada (SSRF).

La dirección se comprueba al conectar y se usa esa misma: un nombre que cambie de IP entre la
comprobación y la conexión no la esquiva. Solo HTTPS, sin seguir redirecciones y con un tamaño
y un tiempo máximos.
"""

import socket
from collections.abc import Collection
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Any

import requests
from requests.adapters import BaseAdapter, HTTPAdapter
from urllib3 import HTTPSConnectionPool
from urllib3.connection import HTTPSConnection
from urllib3.exceptions import NewConnectionError

TIMEOUT = 5.0
MAX_BYTES = 1024 * 1024
# Prefijos de IPv6 que llevan dentro una IPv4, que podría ser privada: NAT64, 6to4 y Teredo.
_WRAPPERS = tuple(
    ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")
)


class PrivateAddressError(OSError):
    """El nombre apunta a una dirección que no es pública."""


def is_public(address: str) -> bool:
    ip = ip_address(address.partition("%")[0])
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in network for network in _WRAPPERS):
            return False
    return ip.is_global and not ip.is_multicast


def addresses(host: str, port: int, allowed: Collection[str] = ()) -> list[str]:
    """Las IP de ``host``, si todas son públicas o el despliegue admite ese nombre."""
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = [str(info[4][0]) for info in found]
    if host.lower() not in allowed and not all(is_public(ip) for ip in ips):
        raise PrivateAddressError("La dirección no es pública.")
    return ips


class _GuardedAdapter(HTTPAdapter):
    def __init__(self, allowed: Collection[str]) -> None:
        self.allowed = allowed
        super().__init__()

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, **kwargs)
        allowed = self.allowed

        class Connection(HTTPSConnection):
            def _new_conn(self) -> socket.socket:
                error: OSError | None = None
                try:
                    for ip in addresses(self.host, self.port or 443, allowed):
                        try:
                            return socket.create_connection((ip, self.port or 443), TIMEOUT)
                        except OSError as failure:
                            error = failure
                except OSError as failure:
                    error = failure
                raise NewConnectionError(self, "No se puede conectar.") from error

        class Pool(HTTPSConnectionPool):
            ConnectionCls = Connection

        # El certificado se comprueba igual, con el nombre y no con la IP.
        self.poolmanager.pool_classes_by_scheme = {"https": Pool}

    def send(self, request: Any, *args: Any, **kwargs: Any) -> requests.Response:
        # Un proxy del entorno conectaría por su cuenta, sin esta comprobación.
        kwargs |= {"stream": True, "timeout": TIMEOUT, "proxies": {}}
        response = super().send(request, **kwargs)
        content = response.raw.read(MAX_BYTES + 1, decode_content=True)
        response.close()
        if len(content) > MAX_BYTES:
            raise requests.ConnectionError("Respuesta demasiado grande.")
        response._content = content
        return response


class _RefusingAdapter(BaseAdapter):
    def send(self, *args: Any, **kwargs: Any) -> requests.Response:
        raise requests.ConnectionError("Solo se admite HTTPS.")

    def close(self) -> None:
        pass


def session(allowed: Collection[str] = (), known: Collection[str] = ()) -> requests.Session:
    """``allowed``: nombres privados que admite el despliegue. ``known``: servidores fijos del
    producto, a los que sí se llega por el proxy del entorno."""
    found = requests.Session()
    # Con el mínimo, cualquier redirección es un error.
    found.max_redirects = 0
    found.mount("http://", _RefusingAdapter())
    found.mount("https://", _GuardedAdapter(allowed))
    for host in known:
        found.mount(f"https://{host}/", HTTPAdapter())
    return found
