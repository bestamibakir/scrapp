"""Skeleton for the 'crawl4ai' engine (not implemented yet)."""
from __future__ import annotations

from .base import Engine, FetchRequest, FetchResult


class Crawl4aiEngine(Engine):
    """To implement: subclass base.Engine. `start()` opens resources; `fetch(req)` returns a
    FetchResult (lower-case headers, decoded html, a Scrapling-like `response` with
    css/xpath/urljoin) and raises FetchError(kind, mask_secret(msg)) on network errors, never
    on HTTP statuses; `close()` releases resources. Then wire it in engines/__init__.py.
    """

    name = "crawl4ai"

    async def start(self) -> None:
        raise NotImplementedError("'crawl4ai' motoru henüz uygulanmadı; arayüz: src/scraper/engines/base.py")

    async def fetch(self, req: FetchRequest) -> FetchResult:
        raise NotImplementedError

    async def close(self) -> None:
        pass
