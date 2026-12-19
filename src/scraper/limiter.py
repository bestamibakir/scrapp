"""Per-domain rate limiting, Retry-After parsing and a robots.txt cache."""

from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from protego import Protego

log = logging.getLogger("scraper")


@dataclass
class _Domain:
    min_delay: float
    factor: float = 1.0
    last_start: float | None = None
    pause_until: float = 0.0
    sem: asyncio.Semaphore | None = None  # created lazily: one limiter may span several event loops


class DomainLimiter:
    def __init__(self, min_delay: float, jitter: float, per_domain_concurrency: int,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 rng: random.Random | None = None) -> None:
        self._min_delay = min_delay
        self._jitter = jitter
        self._conc = per_domain_concurrency
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._domains: dict[str, _Domain] = {}

    def _d(self, domain: str) -> _Domain:
        return self._domains.setdefault(domain, _Domain(self._min_delay))

    @asynccontextmanager
    async def slot(self, domain: str) -> AsyncIterator[None]:
        d = self._d(domain)
        if d.sem is None:
            d.sem = asyncio.Semaphore(self._conc)
        async with d.sem:
            # No await between computing and recording the start, so concurrent tasks get distinct start times.
            now = self._clock()
            start = max(now, d.pause_until)
            if d.last_start is not None:
                gap = d.min_delay * d.factor + self._rng.uniform(-self._jitter, self._jitter)
                start = max(start, d.last_start + max(0.0, gap))
            d.last_start = start
            if start > now:
                await self._sleep(start - now)
            yield

    def penalize(self, domain: str, retry_after: float | None = None) -> None:
        d = self._d(domain)
        d.factor = min(d.factor * 2, 16)
        if retry_after is not None:
            d.pause_until = max(d.pause_until, self._clock() + retry_after)

    def reward(self, domain: str) -> None:
        d = self._d(domain)
        d.factor = max(1.0, d.factor / 2)

    def set_min_delay(self, domain: str, seconds: float) -> None:
        d = self._d(domain)
        d.min_delay = max(d.min_delay, seconds)

    def factor(self, domain: str) -> float:
        return self._d(domain).factor


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    if not value:
        return None
    try:
        secs = float(value.strip())
        return secs if math.isfinite(secs) and secs >= 0 else None
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - (now or datetime.now(timezone.utc))).total_seconds())


class RobotsCache:
    def __init__(self, fetch: Callable[[str], Awaitable[tuple[int, str]]], user_agent: str = "*",
                 attempts: int = 3, retry_delay: float = 1.0) -> None:
        self._fetch = fetch
        self._ua = user_agent
        self._attempts, self._retry_delay = attempts, retry_delay
        self._rules: dict[str, Protego | None] = {}  # origin -> rules (None = allow all)
        self._delays: dict[str, float | None] = {}   # host -> crawl delay
        self._locks: dict[str, asyncio.Lock] = {}
        self._unreachable: set[str] = set()

    async def _load(self, origin: str, host: str) -> None:
        for attempt in range(self._attempts):
            if attempt:
                await asyncio.sleep(self._retry_delay * attempt)
            try:
                status, text = await self._fetch(f"{origin}/robots.txt")
            except Exception as exc:  # the runner already reported the proxy; the next attempt picks again
                status, text, err = 0, "", f"{type(exc).__name__}"
            else:
                err = f"HTTP {status}"
            if status == 200:
                rules = Protego.parse(text)
                self._rules[origin] = rules
                self._delays[host] = rules.crawl_delay(self._ua)
                return
            if not (status == 0 or status == 429 or status >= 500):
                log.warning("robots.txt alınamadı (%s): %s, tüm yollara izin veriliyor", origin, err)
                self._rules[origin] = None
                return
        # RFC 9309 2.3.1.4: unreachable because of server or network errors -> assume complete disallow
        log.warning("robots.txt %d denemede alınamadı (%s): %s; bu sitenin sayfaları başarısız sayılıyor, "
                    "--resume yeniden dener", self._attempts, origin, err)
        self._rules[origin] = Protego.parse("User-agent: *\nDisallow: /\n")
        self._unreachable.add(origin)

    def unreachable(self, url: str) -> bool:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}" in self._unreachable

    async def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._rules:
            async with self._locks.setdefault(origin, asyncio.Lock()):
                if origin not in self._rules:
                    await self._load(origin, parts.hostname or parts.netloc)
        rules = self._rules[origin]
        return True if rules is None else bool(rules.can_fetch(url, self._ua))

    def crawl_delay(self, domain: str) -> float | None:
        return self._delays.get(domain)
