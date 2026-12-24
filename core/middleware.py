import logging
import re
import time
import uuid
from collections.abc import Callable
from ipaddress import ip_address

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponsePermanentRedirect
from django.http.request import split_domain_port
from django.middleware import common
from django.shortcuts import render
from django.urls import Resolver404, resolve

from core.config import Network, is_trusted
from core.logs import request_id, trace_id

type GetResponse = Callable[[HttpRequest], HttpResponse]

logger = logging.getLogger("kroniam.request")

HEALTH_PATHS = frozenset({"/health/live", "/health/ready"})

# Versión 00 de W3C Trace Context: traza, tramo y marcas. Todo ceros no es válido.
_TRACEPARENT = re.compile(r"00-(?!0{32})([0-9a-f]{32})-(?!0{16})[0-9a-f]{16}-[0-9a-f]{2}")


class ProxyHeadersMiddleware:
    """Descarta las cabeceras de reenvío salvo las de un proxy declarado.

    Debe ser el primero: los demás leen ``REMOTE_ADDR`` y el esquema ya resueltos.
    ``X-Forwarded-Host`` se descarta siempre (ADR-12).
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        networks: tuple[Network, ...] = settings.KRONIAM.trusted_proxies
        meta = request.META
        forwarded_for = meta.get("HTTP_X_FORWARDED_FOR", "")
        proto = meta.get("HTTP_X_FORWARDED_PROTO", "").split(",")[-1].strip().lower()
        for name in [n for n in meta if n.startswith(("HTTP_X_FORWARDED_", "HTTP_FORWARDED"))]:
            del meta[name]

        if is_trusted(meta.get("REMOTE_ADDR", ""), networks):
            if proto in {"http", "https"}:
                meta["HTTP_X_FORWARDED_PROTO"] = proto
            meta["REMOTE_ADDR"] = self._client(meta["REMOTE_ADDR"], forwarded_for, networks)
        return self.get_response(request)

    @staticmethod
    def _client(peer: str, forwarded_for: str, networks: tuple[Network, ...]) -> str:
        """Primera dirección no fiable desde la derecha; lo anterior lo pudo escribir el cliente."""
        client = peer
        for item in reversed(forwarded_for.split(",")):
            try:
                client = str(ip_address(item.strip()))
            except ValueError:
                break
            if not is_trusted(client, networks):
                break
        return client


class RequestLogMiddleware:
    """Una línea por petición, sin ruta literal, consulta, cabeceras ni cuerpo.

    Si quien llama envía ``traceparent``, sus registros llevan además su ``trace_id``.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        identifier = uuid.uuid4().hex
        token = request_id.set(identifier)
        parent = _TRACEPARENT.fullmatch(request.META.get("HTTP_TRACEPARENT", ""))
        trace = trace_id.set(parent[1] if parent else None)
        start = time.perf_counter()
        try:
            response = self.get_response(request)
            match = request.resolver_match
            logger.info(
                "Petición atendida",
                extra={
                    "method": request.method,
                    "route": match.route if match else None,
                    "status_code": response.status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                    "client": request.META.get("REMOTE_ADDR"),
                },
            )
        finally:
            trace_id.reset(trace)
            request_id.reset(token)
        response["X-Request-ID"] = identifier
        return response


class HostMiddleware:
    """Rechaza con 400 los hosts desconocidos, aunque la vista no consulte el host.

    Las sondas de salud quedan fuera: los orquestadores llaman por IP y su
    respuesta no depende del host.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path not in HEALTH_PATHS:
            request.get_host()
        return self.get_response(request)


class InternalAddressMiddleware:
    """Por la dirección interna solo responde lo marcado con ``core.access.internal``.

    Acceso, permiso y consola siguen solo en la pública: la interna viaja sin cifrar por una
    red privada y ningún navegador debería usarla.
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        internal = settings.KRONIAM.internal_host
        if internal is None or request.path in HEALTH_PATHS:
            return self.get_response(request)
        domain, _ = split_domain_port(request.get_host())
        if domain != internal.strip("[]") and f"[{domain}]" != internal:
            return self.get_response(request)
        request.internal = True  # type: ignore[attr-defined]
        try:
            view = resolve(request.path_info).func
        except Resolver404:
            view = None
        if not getattr(view, "internal", False):
            context = {
                "title": "No disponible por esta dirección",
                "text": "Esta dirección es solo para otros servidores. Usa la pública.",
            }
            return render(request, "core/message.html", context, status=400)
        return self.get_response(request)


class CommonMiddleware(common.CommonMiddleware):
    """El de Django consulta el host en toda petición, y las sondas admiten cualquiera."""

    def process_request(self, request: HttpRequest) -> HttpResponsePermanentRedirect | None:
        return None if request.path in HEALTH_PATHS else super().process_request(request)


class SecurityHeadersMiddleware:
    """CSP sin código en línea ni otros dominios, y páginas que no se guardan en caché.

    Los estáticos conservan su propia caché. Lo demás lo pone ``SecurityMiddleware``.
    """

    POLICY = "; ".join(
        [
            "default-src 'none'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' data:",
            "font-src 'self'",
            "connect-src 'self'",
            "form-action 'self'",
            "base-uri 'none'",
            "frame-ancestors 'none'",
        ]
    )

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", self.POLICY)
        response.headers.setdefault("Cache-Control", "no-store")
        return response
