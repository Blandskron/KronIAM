"""Active AI provider router (Groq vs local Ollama) and controlled Ollama model management (STB-05)."""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from time import monotonic, time
from uuid import uuid4
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.db import connection, connections, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, Throttled
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .ai_integrations import _resolve_target_tenant
from .audit_logs import record_audit_log
from .login_protection import WINDOW_SECONDS, _consume
from .models import TenantIntegration

AI_ROUTER_PROVIDER = "ai_router"
OLLAMA_PROVIDER = "ollama"
DEFAULT_OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434").rstrip("/")
DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OLLAMA_PARAMS = {
    "max_tokens": 1024,
    "temperature": 0.2,
    "timeout_seconds": 120,
}

# Curated CPU-friendly allowlist — prevents arbitrary unverified downloads.
APPROVED_OLLAMA_MODELS = (
    {
        "id": "gemma2:2b",
        "label": "Gemma 2 2B (Ultraligero CPU)",
        "size_gb": 1.6,
        "min_ram_gb": 4,
        "description": "Rápido en CPU con baja memoria; ideal para equipos modestos.",
    },
    {
        "id": "qwen2.5:3b",
        "label": "Qwen 2.5 3B (Recomendado español CPU)",
        "size_gb": 1.9,
        "min_ram_gb": 6,
        "description": "Excelente equilibrio entre comprensión en español y velocidad en CPU.",
    },
    {
        "id": "llama3.2:3b",
        "label": "Llama 3.2 3B (Equilibrado CPU)",
        "size_gb": 2.0,
        "min_ram_gb": 6,
        "description": "Modelo generalista compacto y estable para consultas documentales.",
    },
    {
        "id": "phi3:mini",
        "label": "Phi-3 Mini 3.8B",
        "size_gb": 2.2,
        "min_ram_gb": 6,
        "description": "Buena precisión en razonamiento estructurado sobre documentos técnicos.",
    },
    {
        "id": "mistral:7b",
        "label": "Mistral 7B (Alta calidad, requiere más RAM)",
        "size_gb": 4.1,
        "min_ram_gb": 10,
        "description": "Mayor calidad de síntesis; recomendado en equipos con 12+ GB de RAM.",
    },
)
APPROVED_MODEL_IDS = frozenset(item["id"] for item in APPROVED_OLLAMA_MODELS)
ALLOWED_OLLAMA_HOSTS = frozenset({"ollama", "127.0.0.1", "localhost", "host.docker.internal"})

PULL_TIMEOUT = 1800


def validate_ollama_base_url(base_url: str) -> str:
    raw = (base_url or DEFAULT_OLLAMA_BASE_URL).strip().rstrip("/")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL de Ollama inválida.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("La URL de Ollama no puede incluir credenciales.")
    host = parsed.hostname.lower()
    configured_host = urlsplit(DEFAULT_OLLAMA_BASE_URL).hostname
    allowed = set(ALLOWED_OLLAMA_HOSTS)
    if configured_host:
        allowed.add(configured_host.lower())
    if host not in allowed:
        raise ValueError("Solo se permiten endpoints locales autorizados para Ollama (ollama / localhost / 127.0.0.1).")
    return raw


def _ollama_http_json(method: str, base_url: str, path: str, payload: dict | None = None, timeout: int = 10) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base_url}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except ValueError:
            parsed = {"error": raw[:200]}
        return exc.code, parsed


def _public_progress(state):
    result = {key: state[key] for key in PullProgressSerializer().fields}
    elapsed = time() - datetime.fromisoformat(state["updated_at"]).timestamp()
    if state["status"] == "downloading" and elapsed > PULL_TIMEOUT:
        result.update(status="error", detail="Descarga interrumpida. Vuelve a intentarlo.")
    return result


@transaction.atomic
def _save_progress(row_id, state):
    row = TenantIntegration.objects.select_for_update().filter(pk=row_id).first()
    if not row:
        return False
    downloads = row.config.get("downloads", {})
    current = downloads.get(state["model"], {})
    if current.get("job") != state["job"]:
        return False
    downloads[state["model"]] = {**state, "updated_at": datetime.now(timezone.utc).isoformat()}
    row.config["downloads"] = downloads
    row.save(update_fields=["config"])
    return True


def _run_ollama_pull(row_id, base_url, state):
    # Session locks are released by PostgreSQL when a worker exits. No open
    # transaction or row lock is held during the HTTP stream.
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [state["job"]])
            if not cursor.fetchone()[0]:
                return
        try:
            row = TenantIntegration.objects.filter(pk=row_id, provider=OLLAMA_PROVIDER).first()
            if not row:
                return
            current = row.config.get("downloads", {}).get(state["model"], {})
            if current.get("job") != state["job"] or current.get("status") != "downloading":
                return
            if base_url is None:
                if current.get("resumed") or _public_progress(current)["status"] == "error":
                    state.update(status="error", detail="Descarga interrumpida. Vuelve a intentarlo.")
                    _save_progress(row_id, state)
                    return
                actor = User.objects.filter(pk=current["actor"], is_active=True).first()
                try:
                    base_url = validate_ollama_base_url(row.config.get("base_url") or DEFAULT_OLLAMA_BASE_URL)
                    if (not actor or base_url != current.get("destination")
                            or _resolve_target_tenant(actor).pk != row.tenant_id):
                        raise PermissionDenied()
                except (PermissionDenied, ValueError):
                    state.update(status="error", detail="Revisa el acceso y el servidor antes de reintentar.")
                    _save_progress(row_id, state)
                    return
                state.update(resumed=True, detail="Reanudando descarga…")
                if not _save_progress(row_id, state):
                    return
            _stream_pull(row_id, base_url, state)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [state["job"]])
    finally:
        connections.close_all()


def resume_interrupted_pulls():
    """One bounded startup pass per worker. Never start an unsolicited model."""
    try:
        rows = TenantIntegration.objects.filter(provider=OLLAMA_PROVIDER, config__has_key="downloads")
        for row in rows.only("integration_id", "config"):
            for model, state in row.config["downloads"].items():
                if (model in APPROVED_MODEL_IDS and state.get("model") == model
                        and state.get("status") == "downloading" and state.get("actor") and state.get("job")):
                    _run_ollama_pull(row.pk, None, state.copy())
    finally:
        connections.close_all()


def _stream_pull(row_id, base_url, state):
    request = urllib.request.Request(
        f"{base_url}/api/pull",
        data=json.dumps({"name": state["model"], "stream": True}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
        method="POST",
    )
    try:
        next_write = 0
        with urllib.request.urlopen(request, timeout=PULL_TIMEOUT) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict) or event.get("error"):
                    break
                if event.get("status") == "success":
                    state.update(status="completed", percent=100, detail="Modelo descargado y listo.")
                    _save_progress(row_id, state)
                    return
                if monotonic() < next_write:
                    continue
                total = max(0, int(event.get("total") or 0))
                done = max(0, int(event.get("completed") or 0))
                state.update(total_bytes=total, completed_bytes=done,
                             percent=min(99, done * 100 // total) if total else 0,
                             detail="Descargando modelo…")
                if not _save_progress(row_id, state):
                    return
                next_write = monotonic() + 2
        raise ValueError("Incomplete download")
    except (OSError, ValueError, TypeError, OverflowError):
        state.update(status="error", detail="No se completó la descarga. Vuelve a intentarlo.")
        _save_progress(row_id, state)


def _serialize_ollama_settings(integration: TenantIntegration | None) -> dict:
    config = dict((integration.config if integration else None) or {})
    params = {**DEFAULT_OLLAMA_PARAMS, **(config.get("params") or {})}
    return {
        "provider": OLLAMA_PROVIDER,
        "enabled": bool(integration and integration.status == "ENABLED"),
        "base_url": config.get("base_url") or DEFAULT_OLLAMA_BASE_URL,
        "model": config.get("model") or DEFAULT_OLLAMA_MODEL,
        "params": params,
        "last_check": config.get("last_check"),
        "updated_at": integration.updated_at.isoformat() if integration and integration.updated_at else None,
    }


class ActiveProviderResponseSerializer(serializers.Serializer):
    active_provider = serializers.CharField()
    available_providers = serializers.ListField(child=serializers.CharField())


class ActiveProviderPatchSerializer(serializers.Serializer):
    active_provider = serializers.ChoiceField(choices=["groq", "ollama"])


class OllamaParamsSerializer(serializers.Serializer):
    max_tokens = serializers.IntegerField(required=False, min_value=64, max_value=8192)
    temperature = serializers.FloatField(required=False, min_value=0, max_value=1.5)
    timeout_seconds = serializers.IntegerField(required=False, min_value=10, max_value=300)


class OllamaSettingsResponseSerializer(serializers.Serializer):
    provider = serializers.CharField()
    enabled = serializers.BooleanField()
    base_url = serializers.CharField()
    model = serializers.CharField()
    params = OllamaParamsSerializer()
    last_check = serializers.DictField(allow_null=True)
    updated_at = serializers.DateTimeField(allow_null=True)


class OllamaSettingsPatchSerializer(serializers.Serializer):
    base_url = serializers.CharField(required=False, max_length=256)
    model = serializers.CharField(required=False, max_length=128)
    params = OllamaParamsSerializer(required=False)

    def validate_base_url(self, value):
        try:
            return validate_ollama_base_url(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class OllamaPullRequestSerializer(serializers.Serializer):
    model = serializers.CharField(max_length=128)


class OllamaTestRequestSerializer(serializers.Serializer):
    model = serializers.CharField(required=False, allow_blank=True, max_length=128)


class ActiveAIProviderView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Integraciones IA"], responses={200: ActiveProviderResponseSerializer})
    def get(self, request):
        tenant = _resolve_target_tenant(request.user)
        row = TenantIntegration.objects.filter(tenant=tenant, provider=AI_ROUTER_PROVIDER).first()
        active = ((row.config or {}).get("active_provider") if row else None) or "groq"
        return Response({"active_provider": active, "available_providers": ["groq", "ollama"]}, status=status.HTTP_200_OK)

    @extend_schema(tags=["Integraciones IA"], request=ActiveProviderPatchSerializer,
                   responses={200: ActiveProviderResponseSerializer})
    @transaction.atomic
    def patch(self, request):
        tenant = _resolve_target_tenant(request.user)
        serializer = ActiveProviderPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        chosen = serializer.validated_data["active_provider"]

        row, _ = TenantIntegration.objects.select_for_update().get_or_create(
            tenant=tenant,
            provider=AI_ROUTER_PROVIDER,
            defaults={"status": "ENABLED", "config": {"active_provider": chosen}},
        )
        row.status = "ENABLED"
        row.config = {**(row.config or {}), "active_provider": chosen}
        row.updated_by_user_id = str(request.user.id)
        row.updated_at = datetime.now(timezone.utc)
        row.save()

        if chosen == OLLAMA_PROVIDER:
            ollama_row, _ = TenantIntegration.objects.select_for_update().get_or_create(
                tenant=tenant,
                provider=OLLAMA_PROVIDER,
                defaults={
                    "status": "ENABLED",
                    "config": {
                        "base_url": DEFAULT_OLLAMA_BASE_URL,
                        "model": DEFAULT_OLLAMA_MODEL,
                        "params": dict(DEFAULT_OLLAMA_PARAMS),
                    },
                },
            )
            if ollama_row.status != "ENABLED":
                ollama_row.status = "ENABLED"
                ollama_row.updated_by_user_id = str(request.user.id)
                ollama_row.updated_at = datetime.now(timezone.utc)
                ollama_row.save()

        record_audit_log(
            action="ai_provider_switch",
            resource_type="tenant_integration",
            resource_id=row.integration_id,
            actor_user_id=request.user.id,
            tenant_id=tenant.tenant_id,
            metadata={"active_provider": chosen},
        )
        return Response({"active_provider": chosen, "available_providers": ["groq", "ollama"]}, status=status.HTTP_200_OK)


class OllamaSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Integraciones IA"], responses={200: OllamaSettingsResponseSerializer})
    def get(self, request):
        tenant = _resolve_target_tenant(request.user)
        row = TenantIntegration.objects.filter(tenant=tenant, provider=OLLAMA_PROVIDER).first()
        return Response(_serialize_ollama_settings(row), status=status.HTTP_200_OK)

    @extend_schema(tags=["Integraciones IA"], request=OllamaSettingsPatchSerializer,
                   responses={200: OllamaSettingsResponseSerializer})
    @transaction.atomic
    def patch(self, request):
        tenant = _resolve_target_tenant(request.user)
        serializer = OllamaSettingsPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        row, _ = TenantIntegration.objects.select_for_update().get_or_create(
            tenant=tenant,
            provider=OLLAMA_PROVIDER,
            defaults={
                "status": "ENABLED",
                "config": {
                    "base_url": DEFAULT_OLLAMA_BASE_URL,
                    "model": DEFAULT_OLLAMA_MODEL,
                    "params": dict(DEFAULT_OLLAMA_PARAMS),
                },
            },
        )
        cfg = dict(row.config or {})
        for key in ("base_url", "model"):
            if key in data:
                cfg[key] = data[key]
        if "params" in data:
            cfg["params"] = {**DEFAULT_OLLAMA_PARAMS, **(cfg.get("params") or {}), **data["params"]}

        row.status = "ENABLED"
        row.config = cfg
        row.updated_by_user_id = str(request.user.id)
        row.updated_at = datetime.now(timezone.utc)
        row.save()

        record_audit_log(
            action="ai_ollama_settings_write",
            resource_type="tenant_integration",
            resource_id=row.integration_id,
            actor_user_id=request.user.id,
            tenant_id=tenant.tenant_id,
            metadata={"model": cfg.get("model"), "base_url": cfg.get("base_url")},
        )
        return Response(_serialize_ollama_settings(row), status=status.HTTP_200_OK)


class OllamaModelsResponseSerializer(serializers.Serializer):
    reachable = serializers.BooleanField()
    installed = serializers.ListField(child=serializers.DictField())
    catalog = serializers.ListField(child=serializers.DictField())
    reason = serializers.CharField(allow_null=True)


class OllamaModelsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Integraciones IA"], responses={200: OllamaModelsResponseSerializer})
    def get(self, request):
        tenant = _resolve_target_tenant(request.user)
        row = TenantIntegration.objects.filter(tenant=tenant, provider=OLLAMA_PROVIDER).first()
        base_url = validate_ollama_base_url(((row.config or {}).get("base_url") if row else None) or DEFAULT_OLLAMA_BASE_URL)
        try:
            code, body = _ollama_http_json("GET", base_url, "/api/tags", timeout=5)
            if code != 200:
                return Response(
                    {
                        "reachable": False,
                        "installed": [],
                        "catalog": list(APPROVED_OLLAMA_MODELS),
                        "reason": f"Ollama respondió HTTP {code}.",
                    },
                    status=status.HTTP_200_OK,
                )
            installed = [
                {
                    "name": item.get("name", ""),
                    "size_bytes": int(item.get("size") or 0),
                    "modified_at": item.get("modified_at"),
                }
                for item in (body.get("models") or [])
                if isinstance(item, dict) and item.get("name")
            ]
            return Response(
                {
                    "reachable": True,
                    "installed": installed,
                    "catalog": list(APPROVED_OLLAMA_MODELS),
                    "reason": None,
                },
                status=status.HTTP_200_OK,
            )
        except Exception:
            return Response(
                {
                    "reachable": False,
                    "installed": [],
                    "catalog": list(APPROVED_OLLAMA_MODELS),
                    "reason": (
                        "Ollama no está accesible en este momento. Levanta el perfil local con: "
                        "docker compose -f docker/docker-compose.yml -f docker/compose/ollama.yml --profile local-llm up -d"
                    ),
                },
                status=status.HTTP_200_OK,
            )


class PullProgressSerializer(serializers.Serializer):
    model = serializers.CharField()
    status = serializers.ChoiceField(choices=("downloading", "completed", "error"))
    percent = serializers.IntegerField()
    completed_bytes = serializers.IntegerField()
    total_bytes = serializers.IntegerField()
    detail = serializers.CharField()
    updated_at = serializers.DateTimeField()


class PullListSerializer(serializers.Serializer):
    downloads = PullProgressSerializer(many=True)


class OllamaPullView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Integraciones IA"], request=OllamaPullRequestSerializer,
                   responses={202: PullProgressSerializer})
    def post(self, request):
        tenant = _resolve_target_tenant(request.user)
        now = int(time())
        if not _consume("ai-ollama-pull", str(request.user.id), now // WINDOW_SECONDS, 5):
            raise Throttled(wait=WINDOW_SECONDS - now % WINDOW_SECONDS)
        serializer = OllamaPullRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        model_id = serializer.validated_data["model"]
        if model_id not in APPROVED_MODEL_IDS:
            return Response({"code": "MODEL_NOT_APPROVED", "detail": "Modelo no autorizado."}, status=400)

        with transaction.atomic():
            row, _ = TenantIntegration.objects.select_for_update().get_or_create(
                tenant=tenant, provider=OLLAMA_PROVIDER
            )
            base_url = validate_ollama_base_url(row.config.get("base_url") or DEFAULT_OLLAMA_BASE_URL)
            downloads = row.config.setdefault("downloads", {})
            current = downloads.get(model_id)
            if current and _public_progress(current)["status"] == "downloading":
                return Response(_public_progress(current), status=202)
            state = {
                "job": str(uuid4()), "model": model_id, "status": "downloading",
                "actor": request.user.pk, "destination": base_url,
                "percent": 0, "completed_bytes": 0, "total_bytes": 0,
                "detail": "Iniciando descarga desde Ollama...",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            downloads[model_id] = state
            row.save(update_fields=["config"])
            record_audit_log(
                action="ai_ollama_pull", resource_type="tenant_integration",
                actor_user_id=request.user.id, tenant_id=tenant.tenant_id,
                metadata={"model": model_id},
            )
            worker = threading.Thread(target=_run_ollama_pull, args=(row.pk, base_url, state.copy()), daemon=True)
            transaction.on_commit(worker.start)
        return Response(_public_progress(state), status=202)


class OllamaPullStatusView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Integraciones IA"], responses={200: PullListSerializer})
    def get(self, request):
        tenant = _resolve_target_tenant(request.user)
        row = TenantIntegration.objects.filter(tenant=tenant, provider=OLLAMA_PROVIDER).first()
        downloads = row.config.get("downloads", {}) if row else {}
        return Response({"downloads": [_public_progress(item) for item in downloads.values()]})


class OllamaTestResponseSerializer(serializers.Serializer):
    result = serializers.CharField()
    model = serializers.CharField()
    reason = serializers.CharField(allow_null=True)
    checked_at = serializers.DateTimeField()


class OllamaTestConnectionView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Integraciones IA"], request=OllamaTestRequestSerializer,
                   responses={200: OllamaTestResponseSerializer})
    def post(self, request):
        tenant = _resolve_target_tenant(request.user)
        serializer = OllamaTestRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        row, _ = TenantIntegration.objects.get_or_create(
            tenant=tenant,
            provider=OLLAMA_PROVIDER,
            defaults={
                "status": "ENABLED",
                "config": {
                    "base_url": DEFAULT_OLLAMA_BASE_URL,
                    "model": DEFAULT_OLLAMA_MODEL,
                    "params": dict(DEFAULT_OLLAMA_PARAMS),
                },
            },
        )
        cfg = dict(row.config or {})
        base_url = validate_ollama_base_url(cfg.get("base_url") or DEFAULT_OLLAMA_BASE_URL)
        model = (serializer.validated_data.get("model") or cfg.get("model") or DEFAULT_OLLAMA_MODEL).strip()
        checked_at = datetime.now(timezone.utc).isoformat()

        result_code = "ok"
        reason = None
        try:
            code, body = _ollama_http_json(
                "POST",
                base_url,
                "/v1/chat/completions",
                payload={
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 4,
                    "temperature": 0.0,
                },
                timeout=30,
            )
            if code != 200:
                result_code = "model" if code == 404 else "provider_error"
                reason = f"Ollama respondió HTTP {code}."
            elif not isinstance(body, dict) or not body.get("choices"):
                result_code = "provider_error"
                reason = "El modelo no devolvió una respuesta."
        except Exception:
            result_code = "network"
            reason = "No se pudo conectar con el servidor local de Ollama."

        with transaction.atomic():
            current = TenantIntegration.objects.select_for_update().filter(pk=row.pk).first()
            if current and current.updated_at == row.updated_at:
                current.config["last_check"] = {"at": checked_at, "result": result_code, "reason": reason}
                current.updated_at = datetime.now(timezone.utc)
                current.save(update_fields=["config", "updated_at"])

        record_audit_log(
            action="ai_ollama_test",
            resource_type="tenant_integration",
            resource_id=row.integration_id,
            actor_user_id=request.user.id,
            tenant_id=tenant.tenant_id,
            metadata={"model": model, "result": result_code},
        )
        return Response(
            {"result": result_code, "model": model, "reason": reason, "checked_at": checked_at},
            status=status.HTTP_200_OK,
        )

