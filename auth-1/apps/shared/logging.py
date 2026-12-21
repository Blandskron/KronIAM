import json
import logging

from apps.shared.logging_filters import sanitize_log_text


class RequestContextFilter(logging.Filter):
    """Attach request/correlation identifiers of the in-flight request to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        from apps.shared.middleware import current_request

        request = current_request()
        record.request_id = getattr(request, "request_id", "") if request is not None else ""
        record.correlation_id = getattr(request, "correlation_id", "") if request is not None else ""
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "service": "auth",
            "message": record.getMessage(),
            "time": self.formatTime(record, self.datefmt),
        }
        for field in ("request_id", "correlation_id"):
            value = getattr(record, field, "")
            if value:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = sanitize_log_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)
