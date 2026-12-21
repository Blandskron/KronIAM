"""Fast JWT revocation markers in shared Redis (PRV-007).

Writes compact denylist / revocation-epoch keys read by operational,
agent and this service so logout, session revocation, role changes, or
tenant suspension invalidate active access tokens immediately (<5s).

Markers are also written under the pre-rename prefix so verifiers that have not
been redeployed yet keep honouring them (see ``apps.shared.legacy``).
"""

import logging
import time

from django.conf import settings

from apps.shared.legacy import LEGACY_REVOCATION_KEY_PREFIX

try:
    import redis
except ImportError:  # pragma: no cover
    redis = None

logger = logging.getLogger(__name__)
KEY_PREFIX = "kronflow:jwt_revoked:"
KEY_PREFIXES = (KEY_PREFIX, LEGACY_REVOCATION_KEY_PREFIX)
DEFAULT_TTL_SECONDS = 86400
_CLIENTS: dict[str, object] = {}


def _get_redis_client():
    redis_url = getattr(settings, "REDIS_URL", "") or ""
    if not redis_url or redis is None:
        return None
    client = _CLIENTS.get(redis_url)
    if client is not None:
        return client
    try:
        client = redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
    except Exception:
        logger.warning("jwt_revocation_redis outcome=init_failed")
        return None
    _CLIENTS[redis_url] = client
    return client


def _safe_set(suffix: str, value: str, *, ttl_seconds: int = DEFAULT_TTL_SECONDS, client=None) -> bool:
    conn = client if client is not None else _get_redis_client()
    if conn is None:
        return False
    try:
        for prefix in KEY_PREFIXES:
            conn.set(f"{prefix}{suffix}", value, ex=max(60, int(ttl_seconds)))
        return True
    except Exception:
        logger.warning("jwt_revocation_redis outcome=write_failed kind=%s", suffix.split(":", 1)[0])
        return False


def revoke_jti(jti: str | None, *, ttl_seconds: int = 3600, client=None) -> bool:
    if not jti:
        return False
    return _safe_set(f"jti:{jti}", "1", ttl_seconds=ttl_seconds, client=client)


def revoke_session(session_id: int | str | None, *, ttl_seconds: int = DEFAULT_TTL_SECONDS, client=None) -> bool:
    if session_id is None or str(session_id) == "":
        return False
    return _safe_set(f"session:{session_id}", "1", ttl_seconds=ttl_seconds, client=client)


def revoke_user_tokens(
    user_id: int | str | None,
    *,
    at_ts: float | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    client=None,
) -> bool:
    if user_id is None or str(user_id) == "":
        return False
    ts = str(int(at_ts if at_ts is not None else time.time()))
    return _safe_set(f"user:{user_id}", ts, ttl_seconds=ttl_seconds, client=client)


def revoke_tenant_tokens(
    tenant_id: int | str | None,
    *,
    at_ts: float | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    client=None,
) -> bool:
    if tenant_id is None or str(tenant_id) == "":
        return False
    ts = str(int(at_ts if at_ts is not None else time.time()))
    return _safe_set(f"tenant:{tenant_id}", ts, ttl_seconds=ttl_seconds, client=client)


def is_token_revoked(claims: dict, *, client=None) -> bool:
    """Mirror of the verifier check in operational / agent.

    ``jti`` and ``session`` markers are exact denylist entries; ``user`` and
    ``tenant`` markers are epochs that revoke tokens issued at or before them.
    Redis being unavailable fails open: the database session check in
    ``apps.shared.authentication`` remains authoritative for this service.
    """
    conn = client if client is not None else _get_redis_client()
    if conn is None:
        return False
    try:
        iat = float(claims.get("iat") or 0)
    except (TypeError, ValueError):
        iat = 0.0
    suffixes = []
    if claims.get("jti"):
        suffixes.append(("exact", f"jti:{claims['jti']}"))
    if claims.get("session_id"):
        suffixes.append(("exact", f"session:{claims['session_id']}"))
    if claims.get("user_id"):
        suffixes.append(("epoch", f"user:{claims['user_id']}"))
    if claims.get("tenant_id"):
        suffixes.append(("epoch", f"tenant:{claims['tenant_id']}"))
    if not suffixes:
        return False
    try:
        values = conn.mget([f"{KEY_PREFIX}{suffix}" for _, suffix in suffixes])
    except Exception:
        logger.warning("jwt_revocation_check outcome=redis_unavailable")
        return False
    for (kind, _suffix), raw in zip(suffixes, values):
        if raw is None:
            continue
        if kind == "exact":
            return True
        try:
            if iat <= float(raw):
                return True
        except (TypeError, ValueError):
            return True
    return False
