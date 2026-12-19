"""Block/CAPTCHA/Cloudflare detection, retry escalation planning and the CaptchaSolver hook."""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from scraper.config import DetectConfig, RetryConfig, SelectorRule
from scraper.engines.base import FetchResult

CAPTCHA_MARKERS = ["cf-chl", "challenge-platform", "cf-turnstile", "Just a moment...", "g-recaptcha",
                   "h-captcha", "px-captcha", "datadome", "Attention Required"]


@dataclass(frozen=True)
class Verdict:
    blocked: bool
    captcha: bool
    cloudflare: bool
    gone: bool
    reason: str


def _verdict(reason: str, *, blocked=False, captcha=False, cloudflare=False, gone=False) -> Verdict:
    return Verdict(blocked, captcha, cloudflare, gone, reason)


def _matches(node: Any, rule: SelectorRule) -> bool:
    found = node.css(rule.css) if rule.css else node.xpath(rule.xpath)
    return len(found.getall()) > 0


def detect(result: FetchResult, cfg: DetectConfig, expect: SelectorRule | None) -> Verdict:
    html = result.html
    if result.status in (404, 410):
        return _verdict(f"http_{result.status}", gone=True)
    if result.status in (403, 503) and (
        result.headers.get("cf-mitigated", "").lower() == "challenge"
        or "challenge-platform" in html or "Just a moment" in html
    ):
        return _verdict("cloudflare", blocked=True, captcha=True, cloudflare=True)
    for m in CAPTCHA_MARKERS:
        if m in html:
            return _verdict(f"marker:{m}", blocked=True, captcha=True)
    if result.status in cfg.block_statuses:
        return _verdict(f"status:{result.status}", blocked=True)
    for m in cfg.markers:
        if m in html:
            return _verdict(f"marker:{m}", blocked=True)
    if len(html.encode("utf-8")) < cfg.min_body_bytes:
        return _verdict("short_body", blocked=True)
    if expect is not None and not _matches(result.response, expect):
        return _verdict("expect_missing", blocked=True)
    return _verdict("ok")


Failure = Literal["blocked", "cloudflare", "captcha", "timeout", "proxy_error", "network"]


@dataclass(frozen=True)
class RetryPlan:
    give_up: bool
    delay: float
    change_proxy: bool
    use_engine: str
    solve_cloudflare: bool
    call_solver: bool


def plan_retry(attempts_made: int, failure: Failure, engine: Literal["http", "browser"],
               page_engine: Literal["auto", "http", "browser"], has_proxies: bool, retry: RetryConfig,
               solve_mode: Literal["auto", "always", "never"], rng: random.Random) -> RetryPlan:
    if attempts_made >= retry.max_attempts:
        return RetryPlan(True, 0.0, False, engine, False, False)
    delay = rng.uniform(0, min(retry.backoff_max, retry.backoff_base * 2 ** (attempts_made - 1)))
    can_upgrade = page_engine == "auto" and engine == "http"
    use_engine, change_proxy, call_solver = engine, False, False
    if failure in ("timeout", "network", "proxy_error"):
        change_proxy = True
    elif failure == "cloudflare":
        if can_upgrade:
            use_engine = "browser"
        else:
            change_proxy = True
    elif failure == "captcha":
        call_solver = True
    elif failure == "blocked":
        if has_proxies and attempts_made == 1:
            change_proxy = True
        else:
            change_proxy = has_proxies
            if can_upgrade:
                use_engine = "browser"
    solve = solve_mode == "always" and use_engine == "browser" or (
        solve_mode == "auto" and failure == "cloudflare" and use_engine == "browser")
    return RetryPlan(False, delay, change_proxy, use_engine, solve, call_solver)


@dataclass
class SolveResult:
    solved: bool
    cookies: list[dict] = field(default_factory=list)
    notes: str = ""


class CaptchaSolver(ABC):
    @abstractmethod
    async def solve(self, page_url: str, html: str, engine_ctx: dict[str, Any]) -> SolveResult: ...


class NoneSolver(CaptchaSolver):
    async def solve(self, page_url: str, html: str, engine_ctx: dict[str, Any]) -> SolveResult:
        return SolveResult(False, notes="çözücü yok")


def create_solver(name: str) -> CaptchaSolver:
    if name == "none":
        return NoneSolver()
    raise ValueError(f"unknown captcha solver: {name}")
