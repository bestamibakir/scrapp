"""Engine factory."""
from __future__ import annotations

from typing import Literal

from scraper.config import JobConfig

from .base import Engine


def create_engine(
    name: Literal["http", "browser", "scrapy", "crawl4ai"], job: JobConfig, proxy_pool: list[str]
) -> Engine:
    if name == "http":
        from .http import HttpEngine
        return HttpEngine(timeout=job.timeout)
    if name == "scrapy":
        from .scrapy_engine import ScrapyEngine
        return ScrapyEngine()
    if name == "crawl4ai":
        from .crawl4ai_engine import Crawl4aiEngine
        return Crawl4aiEngine()
    from .browser import BrowserEngine
    return BrowserEngine(job.browser, job.timeout, proxy_pool)
