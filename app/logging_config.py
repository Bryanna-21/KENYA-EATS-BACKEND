"""
Structured logging.

Every request gets a correlation ID (X-Request-ID, generated if the
client didn't send one) that's attached to every log line emitted
while handling it, and echoed back in the response header so a client
report ("my order failed") can be traced to exact server-side logs.

Explicitly never logged: passwords, JWT secrets, API keys, M-Pesa
credentials, full callback payloads (only status/reference fields),
or raw Authorization headers.
"""
import logging
import sys
import time
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        return True


def configure_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        fmt="%(asctime)s level=%(levelname)s request_id=%(request_id)s logger=%(name)s msg=%(message)s"
    ))
    handler.addFilter(RequestIdFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.LOG_LEVEL)

    # Quiet noisy third-party loggers unless we're debugging.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


logger = logging.getLogger("kenya_eats")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        incoming_id = request.headers.get("X-Request-ID")
        req_id = incoming_id or str(uuid.uuid4())
        token = request_id_var.set(req_id)
        start = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "unhandled_exception method=%s path=%s", request.method, request.url.path
            )
            raise
        finally:
            request_id_var.reset(token)
        duration_ms = int((time.monotonic() - start) * 1000)
        response.headers["X-Request-ID"] = req_id
        logger.info(
            "request method=%s path=%s status=%s duration_ms=%s",
            request.method, request.url.path, response.status_code, duration_ms,
        )
        return response
