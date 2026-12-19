"""CSV exporter: safe flush (fsync), rotation into part files, crash recovery."""
from __future__ import annotations

import csv
import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import IO

from scraper.config import OutputConfig
from scraper.exporters.base import Exporter, row_key

_BOM = "\ufeff"
csv.field_size_limit(2**31 - 1)  # readers default to 131072 chars; the writer has no limit


def _part_path(first: Path, n: int) -> Path:
    return first.with_name(f"{first.stem}_part{n:03d}{first.suffix}")


def _with_parts(paths: list[Path]) -> list[Path]:
    """Add part files rotation created after the saved paths (names are deterministic)."""
    out = list(paths)
    while out and _part_path(out[0], len(out) + 1).exists():
        out.append(_part_path(out[0], len(out) + 1))
    return out


def resolve_new_path(cfg: OutputConfig, job: str, now: datetime) -> Path:
    name = cfg.filename.format(job=job, date=now.strftime("%Y-%m-%d"), time=now.strftime("%H%M%S"))
    path = Path(cfg.dir) / name
    n = 2
    while path.exists():
        path = path.with_name(f"{Path(name).stem}_{n}{Path(name).suffix}")
        n += 1
    return path


def _quoting(cfg: OutputConfig) -> int:
    return csv.QUOTE_ALL if cfg.quoting == "all" else csv.QUOTE_MINIMAL


def _read(path: Path, cfg: OutputConfig):
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f, delimiter=cfg.delimiter)


def recover_csv(paths: list[Path], columns: list[str], cfg: OutputConfig) -> set[str]:
    """Cut a torn tail off the last file; return dedup keys of all complete rows."""
    paths = _with_parts(paths)
    existing = [p for p in paths if p.exists()]
    if paths and paths[-1].exists():
        data = paths[-1].read_bytes()
        in_quote, end = False, 0
        for i, b in enumerate(data):
            if b == 0x22:
                in_quote = not in_quote
            elif b == 0x0A and not in_quote:
                end = i + 1
        if end != len(data):
            with open(paths[-1], "r+b") as f:
                f.truncate(end)
                f.flush()
                os.fsync(f.fileno())
    keys: set[str] = set()
    for p in existing:
        for r in _read(p, cfg):
            keys.add(row_key({k: v or "" for k, v in r.items()}, cfg.dedup_key))
    return keys


class CsvExporter(Exporter):
    def __init__(
        self,
        cfg: OutputConfig,
        columns: list[str],
        job: str,
        paths: list[Path] | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.cfg, self.columns, self.job = cfg, columns, job
        self.paths = list(paths or [])
        self._clock, self._now = clock, now
        self._buf: list[dict[str, str]] = []
        self._f: IO[str] | None = None
        self._w = None
        self._count = 0
        self._last_flush = clock()

    def _open_file(self, path: Path) -> None:
        # utf-8 + manual BOM: append mode must never emit a second BOM.
        self._f = open(path, "a", encoding="utf-8", newline="")
        self._w = csv.writer(self._f, delimiter=self.cfg.delimiter, quoting=_quoting(self.cfg))
        self._count = 0
        if path.stat().st_size == 0:
            if self.cfg.encoding == "utf-8-sig":
                self._f.write(_BOM)
            self._w.writerow(self.columns)
        else:
            self._count = sum(1 for _ in _read(path, self.cfg))

    def open(self, resume: bool) -> None:
        Path(self.cfg.dir).mkdir(parents=True, exist_ok=True)
        if resume and self.paths:
            self.paths = _with_parts(self.paths)
        else:
            self.paths = [resolve_new_path(self.cfg, self.job, self._now())]
        self._open_file(self.paths[-1])
        self._last_flush = self._clock()

    def _sync(self) -> None:
        assert self._f is not None
        self._f.flush()
        os.fsync(self._f.fileno())

    def _rotate(self) -> None:
        self._sync()
        assert self._f is not None
        self._f.close()
        path = _part_path(self.paths[0], len(self.paths) + 1)
        self.paths.append(path)
        self._open_file(path)

    def write(self, rows: list[dict[str, str]]) -> None:
        self._buf.extend(rows)

    def has_buffered(self) -> bool:
        return bool(self._buf)

    def flush_due(self) -> bool:
        return bool(self._buf) and (
            len(self._buf) >= self.cfg.flush_rows
            or self._clock() - self._last_flush >= self.cfg.flush_seconds
        )

    def flush(self) -> None:
        assert self._w is not None
        for r in self._buf:
            if self.cfg.rotate_rows and self._count >= self.cfg.rotate_rows:
                self._rotate()
            self._w.writerow([r.get(c, "") for c in self.columns])
            self._count += 1
        self._buf = []
        self._sync()
        self._last_flush = self._clock()

    def close(self) -> None:
        if self._f is not None:
            if self._buf:
                self.flush()
            self._f.close()
            self._f = None
