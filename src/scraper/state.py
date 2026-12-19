"""SQLite frontier, item dedup cache and run key/value store."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

from w3lib.url import canonicalize_url


@dataclass(frozen=True)
class NewRequest:
    url: str
    page: str
    depth: int
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class RequestRow:
    fp: str
    url: str
    page: str
    depth: int
    engine: str | None
    attempts: int
    meta: dict[str, Any]


@dataclass
class Completion:
    fp: str
    children: list[NewRequest]
    item_keys: list[str]


def fingerprint(url: str, page: str) -> str:
    canon = canonicalize_url(url, keep_fragments=False)
    return hashlib.sha1(f"{canon}|{page}".encode("utf-8")).hexdigest()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests(
  fp TEXT PRIMARY KEY NOT NULL, url TEXT NOT NULL, page TEXT NOT NULL, depth INTEGER NOT NULL,
  engine TEXT, status TEXT NOT NULL DEFAULT 'pending'
    CHECK(status IN ('pending','in_progress','done','failed','skipped')),
  attempts INTEGER NOT NULL DEFAULT 0, next_try_at REAL NOT NULL DEFAULT 0,
  meta TEXT NOT NULL DEFAULT '{}', error TEXT, updated_at REAL);
CREATE INDEX IF NOT EXISTS idx_requests_claim ON requests(status, next_try_at);
CREATE TABLE IF NOT EXISTS seen_items(key TEXT PRIMARY KEY NOT NULL);
CREATE TABLE IF NOT EXISTS run(key TEXT PRIMARY KEY NOT NULL, value TEXT);
"""
_INSERT = "INSERT OR IGNORE INTO requests(fp,url,page,depth,meta,updated_at) VALUES(?,?,?,?,?,?)"


def _row(r: NewRequest) -> tuple:
    return (fingerprint(r.url, r.page), r.url, r.page, r.depth, json.dumps(r.meta, ensure_ascii=False), time.time())


class StateStore:
    # shortcut: sync sqlite on the event loop; move to a thread if pages/s gets high
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), isolation_level=None)  # explicit transactions
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    def _add(self, reqs: Iterable[NewRequest]) -> int:
        n = 0
        for r in reqs:
            n += self._conn.execute(_INSERT, _row(r)).rowcount
        return n

    def add(self, reqs: Iterable[NewRequest]) -> int:
        self._conn.execute("BEGIN")
        try:
            n = self._add(reqs)
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")
        return n

    def claim_next(self, now: float) -> RequestRow | None:
        row = self._conn.execute(
            "SELECT fp,url,page,depth,engine,attempts,meta FROM requests "
            "WHERE status='pending' AND next_try_at<=? ORDER BY next_try_at, rowid LIMIT 1", (now,)).fetchone()
        if row is None:
            return None
        self._conn.execute("UPDATE requests SET status='in_progress', updated_at=? WHERE fp=?", (now, row[0]))
        return RequestRow(*row[:6], json.loads(row[6]))

    def next_wakeup(self) -> float | None:
        return self._conn.execute("SELECT MIN(next_try_at) FROM requests WHERE status='pending'").fetchone()[0]

    def complete_many(self, items: list[Completion]) -> None:
        """Children + seen keys + done status in one transaction: all or nothing."""
        self._conn.execute("BEGIN")
        try:
            for c in items:
                self._add(c.children)
                self._conn.executemany("INSERT INTO seen_items(key) VALUES(?) ON CONFLICT DO NOTHING", [(k,) for k in c.item_keys])
                self._conn.execute("UPDATE requests SET status='done', updated_at=? WHERE fp=?", (time.time(), c.fp))
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    def reschedule(self, fp: str, attempts: int, next_try_at: float, engine: str | None, meta: dict, error: str) -> None:
        self._conn.execute(
            "UPDATE requests SET status='pending', attempts=?, next_try_at=?, engine=?, meta=?, error=?, "
            "updated_at=? WHERE fp=?",
            (attempts, next_try_at, engine, json.dumps(meta, ensure_ascii=False), error, time.time(), fp))

    def finish(self, fp: str, status: Literal["failed", "skipped"], reason: str) -> None:
        self._conn.execute("UPDATE requests SET status=?, error=?, updated_at=? WHERE fp=?", (status, reason, time.time(), fp))

    def requeue_failed(self, block_statuses: Iterable[int]) -> int:
        """Resume: failed rows get a fresh attempt budget unless the reason is terminal (non-block 4xx, robots, CAPTCHA)."""
        blocks = {f"http_{n}" for n in block_statuses}
        fps = [(fp,) for fp, err in self._conn.execute("SELECT fp, error FROM requests WHERE status='failed'")
               if not (err in ("robots", "captcha_unsolved") or (re.fullmatch(r"http_4\d\d", err or "") and err not in blocks))]
        self._conn.executemany("UPDATE requests SET status='pending', attempts=0, next_try_at=0 WHERE fp=?", fps)
        return len(fps)

    def reset_in_progress(self) -> int:
        return self._conn.execute("UPDATE requests SET status='pending' WHERE status='in_progress'").rowcount

    def has_seen(self, key: str) -> bool:
        return self._conn.execute("SELECT 1 FROM seen_items WHERE key=?", (key,)).fetchone() is not None

    def merge_seen(self, keys: Iterable[str]) -> None:
        self._conn.execute("BEGIN")
        try:
            self._conn.executemany("INSERT INTO seen_items(key) VALUES(?) ON CONFLICT DO NOTHING", [(k,) for k in keys])
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    def is_idle(self) -> bool:
        return self._conn.execute("SELECT 1 FROM requests WHERE status IN ('pending','in_progress') LIMIT 1").fetchone() is None

    def counts(self) -> dict[str, int]:
        return dict(self._conn.execute("SELECT status, COUNT(*) FROM requests GROUP BY status"))

    def get_run(self, key: str) -> str | None:
        r = self._conn.execute("SELECT value FROM run WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_run(self, key: str, value: str) -> None:
        self._conn.execute("INSERT OR REPLACE INTO run(key,value) VALUES(?,?)", (key, value))

    def close(self) -> None:
        self._conn.close()
