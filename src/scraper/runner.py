"""Crawl runner: worker loop, crash-safe commit order, run modes, retries/escalation, robots and graceful stop."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import random
import signal
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from scraper.config import JobConfig, PageRule, Settings
from scraper.detect import Failure, create_solver, detect, plan_retry
from scraper.engines import create_engine
from scraper.engines.base import Engine, FetchError, FetchRequest, FetchResult
from scraper.exporters.base import Exporter, format_row, row_key
from scraper.exporters.console import ConsoleExporter
from scraper.exporters.csv_exporter import CsvExporter, recover_csv
from scraper.extract import extract_items
from scraper.limiter import DomainLimiter, RobotsCache, parse_retry_after
from scraper.log import mask_secret, setup_logging
from scraper.metrics import Metrics
from scraper.paginate import action_seconds, build_page_action, follow_links, next_page_url
from scraper.proxy import Outcome, build_proxy_manager, http_probe, parse_sources
from scraper.state import Completion, NewRequest, RequestRow, StateStore

log = logging.getLogger("scraper")

_DRY_RUN_PAGES = 3
_STOP_GRACE = 30.0   # seconds in-flight pages get after a stop request
_SOLVE_LIMIT = 180.0  # outer limit for a Cloudflare-solving browser fetch


def install_signal_handlers(loop: asyncio.AbstractEventLoop, on_stop: Callable[[], None]) -> Callable[[], None]:
    """SIGINT/SIGTERM call on_stop once on the loop; a second signal exits at once. Returns an undo function."""
    sigs = (signal.SIGINT, signal.SIGTERM)
    old = {s: signal.getsignal(s) for s in sigs}
    fired = False

    def first() -> None:
        nonlocal fired
        if fired:
            os._exit(130)
        fired = True

    def on_loop() -> None:
        first()
        on_stop()

    def on_signal(signum, frame) -> None:  # fallback: runs between bytecodes in the main thread, not on the loop
        first()
        loop.call_soon_threadsafe(on_stop)

    try:
        for s in sigs:
            loop.add_signal_handler(s, on_loop)
        native = True
    except (NotImplementedError, RuntimeError):  # Windows has no add_signal_handler
        native = False
        for s in sigs:
            signal.signal(s, on_signal)

    def undo() -> None:
        for s in sigs:
            if native:
                loop.remove_signal_handler(s)
            if old[s] is not None:
                signal.signal(s, old[s])
    return undo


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
        self._abandon = False  # set once the stop grace ran out: workers are being cancelled
        self._claimed = 0
        self._pending: list[Completion] = []
        self._written: set[str] = set()
        self.state: StateStore | None = None
        self.exporter: Exporter | None = None
        self.limiter = DomainLimiter(job.rate_limit.min_delay, job.rate_limit.jitter, job.per_domain_concurrency)
        self._robots = RobotsCache(self._fetch_robots) if job.robots_txt else None
        self._solver = create_solver(job.detect.captcha_solver)
        self._browser_domains: set[str] = set()
        self._rng = random.Random()

    def request_stop(self) -> None:
        """No new claims; in-flight pages get _STOP_GRACE seconds, then flush, commit and close. Only sets a flag."""
        self._stop = True

    async def run(self) -> RunResult:
        undo_signals = install_signal_handlers(asyncio.get_running_loop(), self.request_stop)
        try:
            self._open()
            for w in self.proxy.warnings():
                log.warning("%s", w)
            self.state.add([NewRequest(u, self.job.start_page, 0, {"pidx": 0, "carry": {}}) for u in self.job.start_urls])
            await self._crawl()
            self._commit_pending()
            self.state.reset_in_progress()  # after the commit only rows cancelled at stop are left: back to pending
            self.exporter.close()
            summary = self.metrics.summary(self.proxy.stats())
            if not self.opts.dry_run:
                date = datetime.now().strftime("%Y-%m-%d")
                self.metrics.write_json(Path(self._out_cfg.dir) / f"{self.job.name}_{date}_summary.json", summary)
            return RunResult(summary, self._stop, list(self.exporter.paths))
        finally:
            try:
                await self._close()
            finally:  # kept until after close: a second signal during a hung close still exits
                undo_signals()

    # --- setup / teardown ---

    def _open(self) -> None:
        job, opts = self.job, self.opts
        self.metrics = Metrics(job.name)
        if opts.dry_run:
            setup_logging(self.settings.log_level, self.settings.log_format, None)
            self.state, self.exporter = StateStore(":memory:"), ConsoleExporter(self._columns)
            self.proxy = build_proxy_manager(job.proxy, self.settings, self.base_dir)
            return
        state_path = opts.state_dir / f"{job.name}.sqlite"
        if opts.fresh:
            for suffix in ("", "-wal", "-shm"):
                Path(f"{state_path}{suffix}").unlink(missing_ok=True)
        resuming = state_path.exists()
        if resuming and not opts.resume:
            raise StateExistsError(state_path)
        if not resuming:  # before the SQLite file exists: a failed build leaves no state behind
            self.proxy = build_proxy_manager(job.proxy, self.settings, self.base_dir)
        opts.log_dir.mkdir(parents=True, exist_ok=True)
        log_file = opts.log_dir / f"{job.name}_{datetime.now().strftime('%Y-%m-%d')}.log"
        setup_logging(self.settings.log_level, self.settings.log_format, log_file)
        self.state = StateStore(state_path)
        paths: list[Path] = []
        out_dir = Path(self._out_cfg.dir)
        if resuming:
            if self.state.get_run("schema_hash") not in (None, job.schema_hash()):
                raise SchemaChangedError("Görevin sütunları/çıktı biçimi değişmiş; --resume yapılamaz (--fresh kullanın)")
            # relative to the current output dir; absolute paths of older runs stay absolute under `/`
            paths = [out_dir / p for p in json.loads(self.state.get_run("csv_paths") or "[]")]
            self.state.merge_seen(recover_csv(paths, self._columns, self._out_cfg))
            self.state.reset_in_progress()
            self.state.requeue_failed(job.detect.block_statuses)
            # built after the state checks: a refused run never calls a proxy provider
            self.proxy = build_proxy_manager(job.proxy, self.settings, self.base_dir)
        self.exporter = CsvExporter(self._out_cfg, self._columns, job.name, paths)
        self.exporter.open(resume=resuming)
        self.state.set_run("schema_hash", job.schema_hash())
        out = out_dir.resolve()  # relative paths keep state/ and output/ portable between Docker and a local run
        rel = [p.relative_to(out).as_posix() if p.is_relative_to(out) else str(p) for p in map(Path.resolve, self.exporter.paths)]
        self.state.set_run("csv_paths", json.dumps(rel, ensure_ascii=False))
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
            for logger in map(logging.getLogger, ("scraper", "scrapling")):
                for h in [h for h in logger.handlers if isinstance(h, logging.FileHandler)]:
                    logger.removeHandler(h)
                    with contextlib.suppress(Exception):
                        h.close()

    # --- crawl loop ---

    async def _crawl(self) -> None:
        workers = [asyncio.create_task(self._worker()) for _ in range(self.job.concurrency)]
        tasks = [*workers, asyncio.create_task(self._flush_timer(workers))]
        background = [asyncio.create_task(c) for c in self._background()]
        try:
            await asyncio.gather(*tasks)
        finally:  # every task, background ones included, has ended before any engine is closed
            for t in (*tasks, *background):
                t.cancel()
            await asyncio.gather(*tasks, *background, return_exceptions=True)

    async def _flush_timer(self, workers: list[asyncio.Task]) -> None:
        deadline = None
        while not all(w.done() for w in workers):
            await asyncio.wait(workers, timeout=1)
            if self._stop:
                deadline = deadline or time.monotonic() + _STOP_GRACE
                if time.monotonic() >= deadline and not self._abandon:
                    log.warning("Bekleme süresi doldu, süren sayfalar iptal ediliyor")
                    self._abandon = True
                    for w in workers:
                        w.cancel()
            if self.exporter.flush_due():
                self._commit_pending()

    def _background(self) -> list[Coroutine]:
        jobs, hc = [], self.job.proxy.health_check
        if self.proxy.has_proxies and hc.enabled:
            jobs.append(self._every(hc.interval, lambda: self.proxy.health_check(lambda p: http_probe(p, hc.url))))
        raw = self.settings.proxies.get(self.job.proxy.pool, "")
        if any(item.strip().startswith("api:") for item in raw.split(",")):
            async def refresh() -> None:
                entries = await asyncio.to_thread(parse_sources, raw, self.base_dir)  # urllib blocks: off the loop
                if not entries:  # an empty pool would silently switch the run to direct connections
                    raise ValueError("proxy kaynağı boş liste döndü, havuz değiştirilmedi")
                self.proxy.update(entries)
            jobs.append(self._every(self.settings.proxy_api_refresh, refresh))
        return jobs

    async def _every(self, interval: float, fn: Callable[[], Coroutine]) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await fn()
            except Exception as e:  # a failed refresh/check must not end the loop or the run
                log.warning("Proxy arka plan görevi başarısız: %s", mask_secret(str(e)))

    def _may_claim(self) -> bool:
        return not self._stop and (self._max_pages is None or self._claimed < self._max_pages)

    async def _worker(self) -> None:
        try:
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
        except asyncio.CancelledError:
            if not self._abandon:
                raise
            # stop grace ran out: the row stays in_progress and run() returns it to pending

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
        self._written.difference_update(k for c in self._pending for k in c.item_keys)  # now in seen_items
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

    async def _fetch_robots(self, url: str) -> tuple[int, str]:
        domain = urlsplit(url).hostname or ""
        engine, proxy = await self._engine("http"), await self.proxy.pick(domain)
        try:
            res = await engine.fetch(FetchRequest(url, domain, proxy=proxy, headers=self.job.headers,
                                                  timeout=self.job.timeout))
        except FetchError as e:  # same rule as pages, so the robots retry gets another proxy or session id
            self._report(proxy, "proxy_error" if e.kind == "proxy_error" else "timeout")
            raise
        body = res.response.body  # not res.html: html_content wraps plain text in <html><body>, hiding the rules
        return res.status, body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)

    def _report(self, proxy: str | None, outcome: Outcome) -> None:
        if proxy:
            self.proxy.report(proxy, outcome)

    def _fail(self, row: RequestRow, reason: str) -> None:
        self.state.finish(row.fp, "failed", reason)
        self.metrics.count("pages_failed")
        log.warning("Sayfa başarısız: %s (%s)", row.url, reason)

    async def _process(self, row: RequestRow) -> None:
        rule, domain = self.job.pages[row.page], urlsplit(row.url).hostname or ""
        if self._robots:
            if not await self._robots.allowed(row.url):
                if self._robots.unreachable(row.url):  # not a "no": fail it so --resume tries again
                    self._fail(row, "robots_unreachable")
                    return
                self.state.finish(row.fp, "skipped", "robots")
                self.metrics.skip("robots")
                return
            if delay := self._robots.crawl_delay(domain):
                self.limiter.set_min_delay(domain, delay)
        page_engine = self.job.effective_engine(row.page)
        sticky = page_engine == "auto" and domain in self._browser_domains
        name = row.engine or ("browser" if sticky else "http" if page_engine == "auto" else page_engine)
        engine = await self._engine(name)
        pag = rule.pagination
        proxy = await self.proxy.pick(domain)
        solve = bool(row.meta.get("solve_cf")) or (self.job.browser.solve_cloudflare == "always" and name == "browser")
        req = FetchRequest(
            row.url, domain, proxy=proxy, headers=self.job.headers, cookies=self.job.cookies,
            timeout=self.job.timeout, page_action=build_page_action(rule.actions, pag),
            wait_for=pag.item_selector if pag and pag.type == "infinite_scroll" else None, solve_cloudflare=solve,
        )
        limit = (_SOLVE_LIMIT if solve else self.job.timeout * 2) + action_seconds(rule.actions, pag)
        masked = mask_secret(proxy or "-")
        extra = {"job": self.job.name, "url": row.url, "engine": engine.name, "proxy": masked, "attempt": row.attempts + 1}
        t0 = time.monotonic()
        try:
            async with self.limiter.slot(domain):
                res = await asyncio.wait_for(engine.fetch(req), limit)
        except (FetchError, TimeoutError) as e:
            failure = e.kind if isinstance(e, FetchError) else "timeout"
            log.info("%s -> %s: %s (%s, %s)", row.url, failure, mask_secret(str(e)), engine.name, masked, extra=extra)
            # a network error counts like a timeout: it cools a static proxy and spares a gateway
            self._report(proxy, "proxy_error" if failure == "proxy_error" else "timeout")
            await self._retry(row, failure, failure, name, page_engine, "")
            return
        self.metrics.status(res.status)
        self.metrics.page_time(time.monotonic() - t0)
        log.info("%s -> %d (%s, %s)", row.url, res.status, engine.name, masked, extra=extra)
        verdict = detect(res, self.job.detect, rule.expect)
        if verdict.gone:
            self._report(proxy, "ok")  # the proxy worked; the page is gone
            self._fail(row, verdict.reason)
            return
        if verdict.server_error:  # the site failed, not the proxy: cool it like a timeout
            self._report(proxy, "timeout")
            await self._retry(row, "server_error", verdict.reason, name, page_engine, res.html)
            return
        if verdict.blocked:
            for flag in ("blocked", "captcha", "cloudflare"):
                if getattr(verdict, flag):
                    self.metrics.count(flag)
            self._report(proxy, "blocked")
            failure = "cloudflare" if verdict.cloudflare else "captcha" if verdict.captcha else "blocked"
            retry_after = parse_retry_after(res.headers.get("retry-after")) if res.status == 429 else None
            await self._retry(row, failure, verdict.reason, name, page_engine, res.html, retry_after)
            return
        self._report(proxy, "ok")
        self.limiter.reward(domain)
        if name == "browser" and page_engine == "auto":  # escalated (or already sticky): stay on the browser
            self._browser_domains.add(domain)
        self._handle_page(row, rule, res)

    async def _retry(self, row: RequestRow, failure: Failure, reason: str, engine: str, page_engine: str,
                     html: str, retry_after: float | None = None) -> None:
        plan = plan_retry(row.attempts + 1, failure, engine, page_engine, self.proxy.has_proxies, self.job.retry,
                          self.job.browser.solve_cloudflare, self._rng)
        if plan.call_solver and not (await self._solver.solve(row.url, html, {"engine": engine})).solved:
            self._fail(row, "captcha_unsolved")
        elif plan.give_up:
            self._fail(row, reason)
        else:
            self.limiter.penalize(urlsplit(row.url).hostname or "", retry_after)  # spec §9: every retry slows the domain
            self.metrics.count("retries")
            if plan.use_engine != engine:
                self.metrics.count("escalations")
            self.state.reschedule(row.fp, row.attempts + 1, time.time() + plan.delay, plan.use_engine,
                                  row.meta | {"solve_cf": plan.solve_cloudflare}, reason)
            log.info("Yeniden denenecek: %s (%s, deneme %d, %s)", row.url, reason, row.attempts + 1, plan.use_engine)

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
        if (nxt := next_page_url(node, rule.pagination, res.url, pidx, bool(rows or links))) and self._allowed(nxt):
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
