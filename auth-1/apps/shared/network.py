"""Client address resolution shared by throttling, lockout (axes) and audit records.

``X-Forwarded-For`` is attacker controlled unless a trusted reverse proxy appends
to it. Only the right-most ``TRUSTED_PROXY_COUNT`` hops are honoured; with the
default of ``0`` the TCP peer (``REMOTE_ADDR``) is always used, so rotating the
header cannot bypass rate limits or login lockouts.
"""

from ipaddress import ip_address

from django.conf import settings


def _valid_ip(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    try:
        ip_address(candidate)
    except ValueError:
        return None
    return candidate


def client_ip(request) -> str | None:
    remote_addr = _valid_ip(request.META.get("REMOTE_ADDR"))
    proxy_count = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if proxy_count <= 0:
        return remote_addr
    forwarded = [hop.strip() for hop in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if hop.strip()]
    if not forwarded:
        return remote_addr
    return _valid_ip(forwarded[-min(proxy_count, len(forwarded))]) or remote_addr
