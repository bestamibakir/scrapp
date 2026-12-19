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
    gone: bool  # terminal HTTP error (404/410 and other non-block 4xx): fail at once, no retry
    reason: str
    server_error: bool = False  # 5xx not in block_statuses: retried like a timeout


def _verdict(reason: str, *, blocked=False, captcha=False, cloudflare=False, gone=False, server_error=False) -> Verdict:
    return Verdict(blocked, captcha, cloudflare, gone, reason, server_error)


def _matches(node: Any, rule: SelectorRule) -> bool:
    found = node.css(rule.css) if rule.css else node.xpath(rule.xpath)
    return len(found.getall()) > 0


def detect(result: FetchResult, cfg: DetectConfig, expect: SelectorRule | None) -> Verdict:
    html, status = result.html, result.status
    if status in (404, 410):
        return _verdict(f"http_{status}", gone=True)
    if status in (403, 503) and (
        result.headers.get("cf-mitigated", "").lower() == "challenge"
        or "challenge-platform" in html or "Just a moment" in html
    ):
        return _verdict("cloudflare", blocked=True, captcha=True, cloudflare=True)
    short = len(html.encode("utf-8")) < cfg.min_body_bytes
    missing = expect is not None and not _matches(result.response, expect)
    if status >= 400 or short or missing:  # built-in markers also sit on normal pages (CF jsd script, reCAPTCHA forms)
        for m in CAPTCHA_MARKERS:
            if m in html:
                return _verdict(f"marker:{m}", blocked=True, captcha=True)
    if status in cfg.block_statuses:
        return _verdict(f"status:{status}", blocked=True)
    for m in cfg.markers:
        if m in html:
            return _verdict(f"marker:{m}", blocked=True)
    if status >= 500:
        return _verdict(f"http_{status}", server_error=True)
    if status >= 400:
        return _verdict(f"http_{status}", gone=True)
    if short:
        return _verdict("short_body", blocked=True)
    if missing:
        return _verdict("expect_missing", blocked=True)
    return _verdict("ok")


Failure = Literal["blocked", "cloudflare", "captcha", "timeout", "proxy_error", "network", "server_error"]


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
    if failure in ("timeout", "network", "proxy_error", "server_error"):
        change_proxy = True
    elif failure == "cloudflare":
        if can_upgrade:
            use_engine = "browser"
        else:
            change_proxy = True
    elif failure == "captcha" and not can_upgrade:  # spec §9: the solver comes after proxy change and upgrade
        call_solver = True
    elif failure in ("blocked", "captcha"):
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
