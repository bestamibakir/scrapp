"""HTTP engine on Scrapling's FetcherSession (curl_cffi, browser impersonation)."""
from __future__ import annotations

import contextlib
import time

from scrapling.fetchers import FetcherSession

from scraper.log import mask_secret

from .base import Engine, FetchError, FetchRequest, FetchResult, classify_error


class HttpEngine(Engine):
    name = "http"

    def __init__(self, timeout: float):
        self.timeout = timeout
        self._stack: contextlib.AsyncExitStack | None = None
        self._session = None

    async def start(self) -> None:
        self._stack = contextlib.AsyncExitStack()
        self._session = await self._stack.enter_async_context(
            FetcherSession(impersonate="chrome", stealthy_headers=True, retries=1, timeout=self.timeout)
        )

    async def fetch(self, req: FetchRequest) -> FetchResult:
        t0 = time.monotonic()
        try:
            r = await self._session.get(
                req.url, proxy=req.proxy, headers=req.headers, cookies=req.cookies, timeout=min(req.timeout, self.timeout)
            )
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
