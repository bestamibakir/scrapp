"""Browser engine on Scrapling's AsyncStealthySession: cookie jar, resource blocking, tab limit, recycling."""
from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any, Callable

from scrapling.fetchers import AsyncStealthySession, ProxyRotator

from scraper.config import BrowserConfig
from scraper.log import mask_secret

from .base import Engine, FetchError, FetchRequest, FetchResult, classify_error

SOLVE_TIMEOUT_MS = 90_000


class CookieJar:
    def __init__(self):
        self._exact: dict[tuple[str, str | None], list[dict]] = {}
        self._latest: dict[str, list[dict]] = {}

    def get(self, domain: str, proxy: str | None) -> list[dict] | None:
        return self._exact.get((domain, proxy)) or self._latest.get(domain)

    def put(self, domain: str, proxy: str | None, cookies: list[dict]) -> None:
        self._exact[(domain, proxy)] = cookies
        self._latest[domain] = cookies


class BrowserEngine(Engine):
    name = "browser"

    def __init__(self, cfg: BrowserConfig, timeout: float, proxy_pool: list[str],
                 session_factory: Callable[..., Any] = AsyncStealthySession):
        self.cfg, self.timeout, self.proxy_pool, self._factory = cfg, timeout, proxy_pool, session_factory
        self.jar = CookieJar()
        self._rotation = bool(proxy_pool)
        self._stack: contextlib.AsyncExitStack | None = None
        self._session = None
        self._sem = asyncio.Semaphore(cfg.max_tabs)
        self._lock = asyncio.Lock()
        self._started = 0

    async def _open(self) -> None:
        kwargs: dict[str, Any] = dict(
            headless=self.cfg.headless, max_pages=self.cfg.max_tabs, block_ads=self.cfg.block_ads,
            blocked_domains=set(self.cfg.blocked_domains), retries=1, timeout=int(self.timeout * 1000),
        )
        if self._rotation:
            kwargs["proxy_rotator"] = ProxyRotator(self.proxy_pool)
        self._stack = contextlib.AsyncExitStack()
        self._session = await self._stack.enter_async_context(self._factory(**kwargs))

    async def start(self) -> None:
        await self._open()

    async def _recycle(self) -> None:
        n = self.cfg.max_tabs
        for _ in range(n):  # drain: open pages finish first
            await self._sem.acquire()
        try:
            saved = [] if self._rotation else await self._session.context.cookies()
            await self._stack.aclose()
            await self._open()
            if saved:
                await self._session.context.add_cookies(saved)
            self._started = 0
        finally:
            for _ in range(n):
                self._sem.release()

    async def fetch(self, req: FetchRequest) -> FetchResult:
        t0 = time.monotonic()
        block = set(self.cfg.block_resources)

        async def handler(route):
            if route.request.resource_type in block:
                await route.abort()
            else:
                await route.fallback()

        async def page_setup(page):
            await page.route("**/*", handler)
            cookies = self.jar.get(req.domain, req.proxy) if self._rotation else None
            if cookies:
                await page.context.add_cookies(cookies)
            if req.cookies:
                await page.context.add_cookies([{"name": k, "value": v, "url": req.url} for k, v in req.cookies.items()])

        async def page_action(page):
            if req.page_action:
                await req.page_action(page)
            if self._rotation:
                self.jar.put(req.domain, req.proxy, await page.context.cookies())

        kwargs: dict[str, Any] = dict(
            page_setup=page_setup, page_action=page_action, wait_selector=req.wait_for,
            extra_headers=req.headers, solve_cloudflare=req.solve_cloudflare,
            timeout=SOLVE_TIMEOUT_MS if req.solve_cloudflare else int(req.timeout * 1000),
        )
        if self._rotation:
            kwargs["proxy"] = req.proxy
        try:
            async with self._lock:
                if self._started >= self.cfg.recycle_after:
                    await self._recycle()
                self._started += 1
            async with self._sem:
                r = await self._session.fetch(req.url, **kwargs)
        except Exception as e:
            raise FetchError(classify_error(e, req.proxy), mask_secret(str(e))) from e
        return FetchResult(
            status=int(r.status), url=str(r.url),
            headers={str(k).lower(): str(v) for k, v in dict(r.headers).items()},
            html=r.html_content, elapsed=time.monotonic() - t0, engine=self.name, response=r,
        )

    async def close(self) -> None:
        if self._stack:
            await self._stack.aclose()
            self._stack = self._session = None
