"""Logging with secret masking and a UTF-8 safe console."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

_CRED_RE = re.compile(r"([a-z][a-z0-9+.-]*://)?[^/\s:@]+:[^/\s]+@", re.IGNORECASE)  # scheme optional: user:pass@host:port
_EXTRA_KEYS = ("job", "url", "engine", "proxy", "attempt")


def mask_secret(text: str) -> str:
    return _CRED_RE.sub(r"\1***:***@", text)


def configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


class _MaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_secret(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = mask_secret(logging.Formatter().formatException(record.exc_info))
        for key in _EXTRA_KEYS:
            val = getattr(record, key, None)
            if isinstance(val, str):
                setattr(record, key, mask_secret(val))
        return True


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "msg": record.getMessage(),
        }
        for key in _EXTRA_KEYS:
            if hasattr(record, key):
                data[key] = getattr(record, key)
        if record.exc_info:
            data["exc"] = mask_secret(self.formatException(record.exc_info))
        return json.dumps(data, ensure_ascii=False, default=str)


def setup_logging(level: str, fmt: Literal["text", "json"], log_file: Path | None) -> logging.Logger:
    logger, lib = logging.getLogger("scraper"), logging.getLogger("scrapling")  # Scrapling's own logger gets our masked handlers
    for h in {*logger.handlers, *lib.handlers}:
        logger.removeHandler(h)
        lib.removeHandler(h)
        h.close()
    logger.setLevel(level.upper())
    lib.setLevel(logging.WARNING)
    logger.propagate = lib.propagate = False
    formatter: logging.Formatter = (
        _JsonFormatter() if fmt == "json" else logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    )
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    for h in handlers:
        h.setFormatter(formatter)
        h.addFilter(_MaskFilter())
        logger.addHandler(h)
        lib.addHandler(h)
    return logger
