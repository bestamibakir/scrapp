"""Engine interface: every fetch backend (http, browser, ...) implements `Engine`."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from scraper.log import mask_secret

ErrorKind = Literal["timeout", "proxy_error", "network"]


@dataclass
class FetchRequest:
    url: str
    domain: str
    proxy: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    cookies: dict[str, str] = field(default_factory=dict)
    timeout: float = 30.0
    page_action: Callable[[Any], Awaitable[None]] | None = None
    wait_for: str | None = None
    solve_cloudflare: bool = False


@dataclass
class FetchResult:
    status: int
    url: str
    headers: dict[str, str]  # keys lower-case
    html: str
    elapsed: float
    engine: str
    response: Any  # Scrapling response, for selectors


class FetchError(Exception):
    def __init__(self, kind: ErrorKind, message: str = ""):
        super().__init__(message)
        self.kind: ErrorKind = kind


def classify_error(exc: BaseException, proxy: str | None) -> ErrorKind:
    """Never raises; maps any exception to an ErrorKind."""
    try:
        msg = str(exc).lower()
        if type(exc).__name__ in ("Timeout", "TimeoutError") or "timed out" in msg:
            return "timeout"
        if proxy and ("proxy" in msg or "err_tunnel" in msg):
            return "proxy_error"
    except Exception:
        pass
    return "network"


class Engine(ABC):
    name: str

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def fetch(self, req: FetchRequest) -> FetchResult:
        """Raise FetchError on network failure; HTTP statuses are returned, not raised."""

    @abstractmethod
    async def close(self) -> None: ...
