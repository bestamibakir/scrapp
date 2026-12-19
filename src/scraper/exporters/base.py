"""Exporter interface plus value formatting shared by all exporters."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from scraper.config import OutputConfig

_NUMBER = re.compile(r"[+-]?\d+([.,]\d+)*")


class Exporter(ABC):
    paths: list[Path]

    @abstractmethod
    def open(self, resume: bool) -> None: ...

    @abstractmethod
    def write(self, rows: list[dict[str, str]]) -> None: ...

    @abstractmethod
    def has_buffered(self) -> bool: ...

    @abstractmethod
    def flush_due(self) -> bool: ...

    @abstractmethod
    def flush(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...


def format_value(value: Any, cfg: OutputConfig) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict) or (isinstance(value, list) and cfg.list_mode == "json"):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        s = cfg.join_sep.join(format_value(v, cfg) for v in value)
    else:
        s = str(value)
    if cfg.escape_formulas and s and s[0] in "=+-@\t\r" and not _NUMBER.fullmatch(s):
        return "'" + s
    return s


def format_row(row: dict[str, Any], columns: list[str], cfg: OutputConfig) -> dict[str, str]:
    return {c: format_value(row.get(c), cfg) for c in columns}


def row_key(formatted: dict[str, str], dedup_key: list[str]) -> str:
    if not dedup_key:
        return formatted["_url"]
    if not any(formatted.get(k) for k in dedup_key):  # no key: the row itself; not its timestamp, so re-scrapes still dedup
        return "\x1f".join(v for c, v in formatted.items() if c != "_scraped_at")
    return "\x1f".join(formatted.get(k) or "" for k in dedup_key)
