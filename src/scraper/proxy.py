"""Proxy pools (static addresses and rotating gateways) with cooldown, blacklist and health checks."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from scraper.config import ConfigError, ProxyConfig, Settings
from scraper.log import mask_secret

Outcome = Literal["ok", "blocked", "timeout", "proxy_error"]
_SESSION = "{session}"
log = logging.getLogger("scraper")


@dataclass
class ProxyEntry:
    url: str
    kind: Literal["static", "gateway"]
    failures: int = 0
    cooldown_until: float = 0.0
    blacklisted: bool = False
    uses: int = 0
    errors: int = 0

    @property
    def has_session(self) -> bool:
        return self.kind == "gateway" and _SESSION in self.url


def _fetch_text(url: str) -> str:
    with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310 - user-configured provider URL
        return resp.read().decode("utf-8")


def _lines(text: str) -> list[str]:
    return [s for s in (ln.strip() for ln in text.splitlines()) if s and not s.startswith("#")]


def parse_sources(raw: str, base_dir: Path, fetch_text: Callable[[str], str] | None = None) -> list[ProxyEntry]:
    out: list[ProxyEntry] = []
    for item in (p.strip() for p in raw.split(",")):
        if not item:
            continue
        if item.startswith("gateway:"):
            out.append(ProxyEntry(item[len("gateway:"):], "gateway"))
        elif item.startswith("file:"):
            text = (base_dir / item[len("file:"):]).read_text(encoding="utf-8")
            out += [ProxyEntry(u, "static") for u in _lines(text)]
        elif item.startswith("api:"):
            text = (fetch_text or _fetch_text)(item[len("api:"):])
            urls = json.loads(text) if text.lstrip().startswith("[") else _lines(text)
            out += [ProxyEntry(str(u), "static") for u in urls]
        else:
            out.append(ProxyEntry(item, "static"))
    return out


class ProxyManager:
    def __init__(self, entries: list[ProxyEntry], rotation: str, cooldown: float, max_failures: int,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 rng: random.Random | None = None) -> None:
        self._entries = list(entries)
        self._rotation = rotation
        self._cooldown = cooldown
        self._max_failures = max_failures
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._last = -1
        self._sticky: dict[str, str] = {}  # domain -> issued url

    @property
    def has_proxies(self) -> bool:
        return bool(self._entries)

    def _eligible(self, e: ProxyEntry) -> bool:
        return not e.blacklisted and e.cooldown_until <= self._clock()

    def _resolve(self, e: ProxyEntry) -> str:
        return e.url.replace(_SESSION, f"{self._rng.getrandbits(32):08x}") if e.has_session else e.url

    def _owner(self, url: str) -> ProxyEntry | None:
        for e in self._entries:
            if e.url == url:
                return e
            if e.has_session and re.fullmatch(re.escape(e.url).replace(re.escape(_SESSION), "[0-9a-f]{8}"), url):
                return e
        return None

    def _choose(self) -> ProxyEntry | None:
        n = len(self._entries)
        ok = [i for i in range(n) if self._eligible(self._entries[i])]
        if not ok:
            return None
        if self._rotation == "random":
            i = self._rng.choice(ok)
        else:  # round_robin and sticky's first assignment: next eligible after the last given
            i = next(j for j in ((self._last + k) % n for k in range(1, n + 1)) if j in ok)
        self._last = i
        return self._entries[i]

    async def pick(self, domain: str) -> str | None:
        if not self._entries:
            return None
        while True:
            if self._rotation == "sticky":
                url = self._sticky.get(domain)
                owner = self._owner(url) if url else None
                if owner and self._eligible(owner):
                    owner.uses += 1
                    return url
            e = self._choose()
            if e is not None:
                url = self._resolve(e)
                if self._rotation == "sticky":
                    self._sticky[domain] = url
                e.uses += 1
                return url
            live = [x for x in self._entries if not x.blacklisted]
            if not live:
                raise RuntimeError("Tüm proxy'ler kara listede")
            wait = max(0.0, min(x.cooldown_until for x in live) - self._clock())
            log.warning("Tüm proxy'ler soğumada, %.0f sn bekleniyor", wait)
            await self._sleep(wait)

    def _fail(self, e: ProxyEntry) -> None:
        e.failures += 1
        e.cooldown_until = self._clock() + self._cooldown * 2 ** (e.failures - 1)
        if e.kind == "static" and e.failures >= self._max_failures:  # gateways only cool down
            e.blacklisted = True

    def report(self, proxy: str, outcome: Outcome) -> None:
        e = self._owner(proxy)
        if e is None:
            return
        if outcome == "ok":
            e.failures = 0
            return
        e.errors += 1
        if e.has_session:  # unit is the session id: drop it, a fresh one is minted on the next pick
            self._sticky = {d: u for d, u in self._sticky.items() if u != proxy}
        if e.kind == "static" or outcome == "proxy_error":
            self._fail(e)

    def update(self, entries: list[ProxyEntry]) -> None:
        old = {e.url: e for e in self._entries}
        for e in entries:
            if (prev := old.get(e.url)) is not None:
                e.failures, e.cooldown_until, e.blacklisted = prev.failures, prev.cooldown_until, prev.blacklisted
                e.uses, e.errors = prev.uses, prev.errors
        self._entries = list(entries)
        self._last = -1
        self._sticky = {d: u for d, u in self._sticky.items() if self._owner(u) is not None}

    async def health_check(self, probe: Callable[[str], Awaitable[bool]], concurrency: int = 8) -> None:
        sem = asyncio.Semaphore(concurrency)

        async def one(e: ProxyEntry) -> None:
            async with sem:
                ok = await probe(self._resolve(e))
            if ok:
                e.failures, e.blacklisted = 0, False
            else:
                self._fail(e)

        await asyncio.gather(*(one(e) for e in list(self._entries)))

    def browser_pool(self) -> list[str]:
        return [e.url.replace(_SESSION, "init") for e in self._entries]

    def stats(self) -> list[dict]:
        return [{"proxy": mask_secret(e.url), "uses": e.uses, "errors": e.errors,
                 "error_rate": e.errors / e.uses if e.uses else 0.0} for e in self._entries]

    def warnings(self) -> list[str]:
        if self._rotation == "sticky" and any(e.kind == "gateway" and not e.has_session for e in self._entries):
            return ["Gateway adresinde {session} yok: 'sticky' döndürme desteklenmez, her istek yeni IP alır."]
        return []


def build_proxy_manager(cfg: ProxyConfig, settings: Settings, base_dir: Path) -> ProxyManager:
    entries = [] if cfg.pool == "none" else parse_sources(settings.proxies.get(cfg.pool, ""), base_dir)
    if cfg.pool != "none" and not entries:  # an empty pool would silently fall back to direct connections
        var = f"PROXIES_{cfg.pool.upper()}"
        raise ConfigError(f"proxy.pool: '{cfg.pool}' seçili ama proxy adresi yok: {var} tanımsız, yanlış yazılmış "
                          f"ya da kaynağı boş liste döndü (.env dosyasını kontrol edin)")
    return ProxyManager(entries, cfg.rotation, cfg.cooldown, cfg.max_failures)


async def http_probe(proxy: str, url: str, timeout: float = 10) -> bool:
    from scrapling.fetchers import FetcherSession

    try:
        async with FetcherSession(impersonate="chrome", stealthy_headers=True, retries=1, timeout=timeout) as s:
            r = await s.get(url, proxy=proxy)
        return 200 <= r.status < 400
    except Exception:
        return False
