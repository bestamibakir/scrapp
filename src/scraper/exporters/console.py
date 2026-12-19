"""Dry-run exporter: prints rows as a table instead of writing files."""
from __future__ import annotations

import sys
from typing import TextIO

from scraper.exporters.base import Exporter

_MAX = 40


def _cell(s: str) -> str:
    s = " ".join(s.split())
    return s if len(s) <= _MAX else s[: _MAX - 1] + "…"


class ConsoleExporter(Exporter):
    def __init__(self, columns: list[str], stream: TextIO | None = None) -> None:
        self.columns = columns
        self.stream = stream
        self.paths: list = []
        self._rows: list[dict[str, str]] = []
        self._header_done = False

    def open(self, resume: bool) -> None:
        pass

    def write(self, rows: list[dict[str, str]]) -> None:
        self._rows.extend(rows)

    def has_buffered(self) -> bool:
        return bool(self._rows)

    def flush_due(self) -> bool:
        return self.has_buffered()

    def flush(self) -> None:
        out = self.stream or sys.stdout
        lines = [] if self._header_done else [" | ".join(self.columns)]
        self._header_done = True
        lines += [" | ".join(_cell(r.get(c, "")) for c in self.columns) for r in self._rows]
        self._rows = []
        out.write("\n".join(lines) + "\n")
        out.flush()

    def close(self) -> None:
        pass
