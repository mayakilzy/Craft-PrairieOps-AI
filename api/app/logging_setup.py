"""Structured JSON logging with per-request correlation ids (specs/ARCHITECTURE.md §7)."""

import contextvars
import json
import logging
import time
import uuid
from typing import Any

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

_CORRELATION_ID: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")

_REQUEST_ID_HEADER = "X-Request-ID"

# Standard LogRecord attributes never copied into the JSON payload.
_RESERVED = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "asctime",
    }
)


def correlation_id() -> str:
    return _CORRELATION_ID.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", correlation_id()),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_") and key != "correlation_id":
                payload.setdefault(key, value)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging() -> logging.Logger:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    return logging.getLogger("prairieops")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Assigns a correlation id and logs one access line per request."""

    def __init__(self, app, log: logging.Logger) -> None:
        super().__init__(app)
        self.log = log

    async def dispatch(self, request: Request, call_next):
        cid = request.headers.get(_REQUEST_ID_HEADER) or uuid.uuid4().hex[:12]
        token = _CORRELATION_ID.set(cid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            self.log.exception(
                "request_failed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                    "correlation_id": cid,
                },
            )
            _CORRELATION_ID.reset(token)
            raise
        response.headers[_REQUEST_ID_HEADER] = cid
        self.log.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "correlation_id": cid,
            },
        )
        _CORRELATION_ID.reset(token)
        return response
