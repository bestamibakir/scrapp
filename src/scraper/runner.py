"""Crawl runner: worker loop, crash-safe commit order and run modes (resume, fresh, dry-run, max_pages)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from scraper.config import JobConfig, PageRule, Settings
from scraper.engines import create_engine
from scraper.engines.base import Engine, FetchError, FetchRequest, FetchResult
from scraper.exporters.base import Exporter, format_row, row_key
from scraper.exporters.console import ConsoleExporter
from scraper.exporters.csv_exporter import CsvExporter, recover_csv
from scraper.extract import extract_items
from scraper.log import setup_logging
from scraper.metrics import Metrics
from scraper.paginate import build_page_action, follow_links, next_page_url
from scraper.proxy import build_proxy_manager
from scraper.state import Completion, NewRequest, RequestRow, StateStore

log = logging.getLogger("scraper")

_DRY_RUN_PAGES = 3


@dataclass
class RunOptions:
    resume: bool = False
    fresh: bool = False
    dry_run: bool = False
    max_pages: int | None = None
    state_dir: Path = Path("state")
    log_dir: Path = Path("logs")


class StateExistsError(Exception):
    def __init__(self, state_path: Path):
        super().__init__(f"Önceki koşunun durumu var: {state_path} (--resume veya --fresh gerekli)")
        self.state_path = state_path


class SchemaChangedError(Exception):
    pass


@dataclass
class RunResult:
    summary: dict
    interrupted: bool
    csv_paths: list[Path]


class Runner:
    def __init__(self, job: JobConfig, settings: Settings, opts: RunOptions, base_dir: Path = Path("."),
                 engine_factory: Callable[[str], Engine] | None = None) -> None:
        self.job, self.settings, self.opts, self.base_dir = job, settings, opts, Path(base_dir)
        self._factory = engine_factory
        self._max_pages = opts.max_pages if opts.max_pages is not None else (_DRY_RUN_PAGES if opts.dry_run else None)
        self._out_cfg = job.output.model_copy(update={"dir": str(self.base_dir / job.output.dir)})
        self._columns = job.columns()
        self._engines: dict[str, Engine] = {}
        self._engine_lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._stop = False
        self._claimed = 0
        self._pending: list[Completion] = []
        self._written: set[str] = set()
        self.state: StateStore | None = None
        self.exporter: Exporter | None = None

    def request_stop(self) -> None:
        """No new claims; in-flight pages finish, then flush, commit and close. Only sets a flag."""
        self._stop = True

    async def run(self) -> RunResult:
        try:
            self._open()
            self.state.add([NewRequest(u, self.job.start_page, 0, {"pidx": 0, "carry": {}}) for u in self.job.start_urls])
            await self._crawl()
            self._commit_pending()
            self.exporter.close()
            summary = self.metrics.summary(self.proxy.stats())
            if not self.opts.dry_run:
                date = datetime.now().strftime("%Y-%m-%d")
                self.metrics.write_json(Path(self._out_cfg.dir) / f"{self.job.name}_{date}_summary.json", summary)
            return RunResult(summary, self._stop, list(self.exporter.paths))
        finally:
            await self._close()

    # --- setup / teardown ---

    def _open(self) -> None:
        job, opts = self.job, self.opts
        self.proxy = build_proxy_manager(job.proxy, self.settings, self.base_dir)
        self.metrics = Metrics(job.name)
        if opts.dry_run:
            setup_logging(self.settings.log_level, self.settings.log_format, None)
            self.state, self.exporter = StateStore(":memory:"), ConsoleExporter(self._columns)
            return
        state_path = opts.state_dir / f"{job.name}.sqlite"
        if opts.fresh:
            for suffix in ("", "-wal", "-shm"):
                Path(f"{state_path}{suffix}").unlink(missing_ok=True)
        resuming = state_path.exists()
        if resuming and not opts.resume:
            raise StateExistsError(state_path)
        opts.log_dir.mkdir(parents=True, exist_ok=True)
        log_file = opts.log_dir / f"{job.name}_{datetime.now().strftime('%Y-%m-%d')}.log"
        setup_logging(self.settings.log_level, self.settings.log_format, log_file)
        self.state = StateStore(state_path)
        paths: list[Path] = []
        if resuming:
            if self.state.get_run("schema_hash") not in (None, job.schema_hash()):
                raise SchemaChangedError("Görevin sütunları/çıktı biçimi değişmiş; --resume yapılamaz (--fresh kullanın)")
            paths = [Path(p) for p in json.loads(self.state.get_run("csv_paths") or "[]")]
            self.state.merge_seen(recover_csv(paths, self._columns, self._out_cfg))
            self.state.reset_in_progress()
        self.exporter = CsvExporter(self._out_cfg, self._columns, job.name, paths)
        self.exporter.open(resume=resuming)
        self.state.set_run("schema_hash", job.schema_hash())
        self.state.set_run("csv_paths", json.dumps([str(p) for p in self.exporter.paths], ensure_ascii=False))
        self.state.set_run("started_at", self.metrics.started_at)

    async def _close(self) -> None:
        """Best-effort: one failing close must neither skip the others nor mask the run's own error."""
        try:
            for eng in self._engines.values():
                try:
                    await eng.close()
                except Exception:
                    log.warning("Motor kapatılamadı: %s", eng.name, exc_info=True)
        finally:
            for res in (self.exporter, self.state):
                if res is not None:
                    with contextlib.suppress(Exception):
                        res.close()
            logger = logging.getLogger("scraper")
            for h in [h for h in logger.handlers if isinstance(h, logging.FileHandler)]:
                logger.removeHandler(h)
                h.close()

    # --- crawl loop ---

    async def _crawl(self) -> None:
        workers = [asyncio.create_task(self._worker()) for _ in range(self.job.concurrency)]
        tasks = [*workers, asyncio.create_task(self._flush_timer(workers))]
        try:
            await asyncio.gather(*tasks)
        finally:  # every task has ended before any engine is closed
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _flush_timer(self, workers: list[asyncio.Task]) -> None:
        while not all(w.done() for w in workers):
            await asyncio.wait(workers, timeout=1)
            if self.exporter.flush_due():
                self._commit_pending()

    def _may_claim(self) -> bool:
        return not self._stop and (self._max_pages is None or self._claimed < self._max_pages)

    async def _worker(self) -> None:
        while self._may_claim():
            row = self.state.claim_next(time.time())
            if row is None:
                if self._pending:  # rows awaiting commit are in_progress: committing may add children
                    self._commit_pending()
                elif self.state.is_idle():
                    return
                else:
                    await self._wait()
                continue
            self._claimed += 1
            try:
                await self._process(row)
            finally:
                self._wake.set()

    async def _wait(self) -> None:
        # no await between the caller's checks and clear(): a later set() cannot be lost
        self._wake.clear()
        wakeup = self.state.next_wakeup()
        delay = 1.0 if wakeup is None else min(1.0, max(0.0, wakeup - time.time()))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), delay)

    def _commit_pending(self) -> None:
        # sync on purpose: no await between flush and commit, so two tasks never interleave here
        if not self._pending:
            return
        self.exporter.flush()
        self.state.complete_many(self._pending)
        self._pending = []
        self._wake.set()

    # --- one page ---

    async def _engine(self, name: str) -> Engine:
        async with self._engine_lock:  # started on first use: an http-only job never opens a browser
            if name not in self._engines:
                eng = self._factory(name) if self._factory else create_engine(name, self.job, self.proxy.browser_pool())
                self._engines[name] = eng
                await eng.start()
            return self._engines[name]

    async def _process(self, row: RequestRow) -> None:
        rule = self.job.pages[row.page]
        name = self.job.effective_engine(row.page)
        engine = await self._engine("http" if name == "auto" else name)
        pag = rule.pagination
        req = FetchRequest(
            row.url, urlsplit(row.url).hostname or "", headers=self.job.headers, cookies=self.job.cookies,
            timeout=self.job.timeout, page_action=build_page_action(rule.actions, pag),
            wait_for=pag.item_selector if pag and pag.type == "infinite_scroll" else None,
        )
        t0 = time.monotonic()
        try:
            res = await asyncio.wait_for(engine.fetch(req), self.job.timeout * 2)
        except (FetchError, TimeoutError) as e:
            reason = e.kind if isinstance(e, FetchError) else "timeout"
            self.state.finish(row.fp, "failed", reason)
            self.metrics.count("pages_failed")
            log.warning("Sayfa alınamadı: %s (%s)", row.url, reason)
            return
        self.metrics.status(res.status)
        self.metrics.page_time(time.monotonic() - t0)
        log.info("%s -> %d (%s)", row.url, res.status, engine.name)
        self._handle_page(row, rule, res)

    def _allowed(self, url: str) -> bool:
        host = urlsplit(url).hostname or ""
        return any(host == d or host.endswith("." + d) for d in self.job.domains())

    def _handle_page(self, row: RequestRow, rule: PageRule, res: FetchResult) -> None:
        node, carry, pidx = res.response, row.meta.get("carry", {}), row.meta.get("pidx", 0)
        rows: list[dict] = []
        if rule.items:
            scraped_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            items = extract_items(node, rule.items, carry, res.url, scraped_at)
            rows = items.rows
            self.metrics.count("items_missing_required", items.skipped_required)
            self.metrics.count("field_defaults", items.defaults_used)
        links = follow_links(node, rule, res.url)
        children = [NewRequest(link.url, link.page, row.depth + 1, {"pidx": 0, "carry": {**carry, **link.carry}})
                    for link in links if row.depth + 1 <= self.job.max_depth and self._allowed(link.url)]
        if nxt := next_page_url(node, rule.pagination, res.url, pidx, bool(rows or links)):
            children.append(NewRequest(nxt, row.page, row.depth, {"pidx": pidx + 1, "carry": carry}))
        fresh, keys = self._dedup(rows)
        self.metrics.count("pages_ok")
        done = Completion(row.fp, children, keys)
        if not fresh and not self.exporter.has_buffered():
            self.state.complete_many([done])
            return
        self.exporter.write(fresh)
        self.metrics.count("items_written", len(fresh))
        self._pending.append(done)  # committed only after its rows are flushed
        if self.exporter.flush_due():
            self._commit_pending()

    def _dedup(self, rows: list[dict]) -> tuple[list[dict[str, str]], list[str]]:
        fresh, keys = [], []
        for raw in rows:
            formatted = format_row(raw, self._columns, self._out_cfg)
            key = row_key(formatted, self._out_cfg.dedup_key)
            if key in self._written or self.state.has_seen(key):
                self.metrics.count("items_duplicate")
                continue
            self._written.add(key)
            fresh.append(formatted)
            keys.append(key)
        return fresh, keys
