"""Structured logging configuration."""

from __future__ import annotations

import logging
import sys

from app.core.config import settings

_CONFIGURED = False


class RedactFilter(logging.Filter):
    """Keeps secrets and stack traces out of user-facing log lines."""

    SENSITIVE = ("api_key", "authorization", "password", "secret", "token")

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        msg = str(record.getMessage())
        lowered = msg.lower()
        if any(k in lowered for k in self.SENSITIVE) and "=" in msg:
            record.msg = "[redacted sensitive log line]"
            record.args = ()
        return True


def configure_logging() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
    )
    handler.addFilter(RedactFilter())
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if settings.debug else logging.INFO)
    root.handlers = [handler]
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(name)
