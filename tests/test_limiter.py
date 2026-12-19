import asyncio
import random
from datetime import datetime, timezone

from scraper.limiter import DomainLimiter, RobotsCache, parse_retry_after


def lim(**kw):
    t = [0.0]; slept = []
    async def sleep(s): slept.append(round(s, 3)); t[0] += s
    return DomainLimiter(kw.get("min_delay", 1.0), kw.get("jitter", 0), kw.get("conc", 2), clock=lambda: t[0], sleep=sleep, rng=random.Random(0)), t, slept
async def hit(l, d):
    async with l.slot(d): pass

def test_min_delay_same_domain_only():
    l, t, slept = lim(); asyncio.run(hit(l, "a")); asyncio.run(hit(l, "b")); asyncio.run(hit(l, "a"))
    assert slept == [1.0]

def test_penalize_caps_at_16_and_reward_halves():
    l, *_ = lim()
    for _ in range(6): l.penalize("a")
    assert l.factor("a") == 16; l.reward("a"); assert l.factor("a") == 8

def test_retry_after_pauses_domain():
    l, t, slept = lim(min_delay=0); l.penalize("a", retry_after=7); asyncio.run(hit(l, "a")); assert slept == [7.0]

def test_crawl_delay_raises_floor():
    l, t, slept = lim(min_delay=0.5); l.set_min_delay("a", 2); asyncio.run(hit(l, "a")); asyncio.run(hit(l, "a")); assert slept == [2.0]

def test_per_domain_concurrency():
    l, *_ = lim(min_delay=0, conc=2); active = []; peak = []
    async def job():
        async with l.slot("a"): active.append(1); peak.append(len(active)); await asyncio.sleep(0.01); active.pop()
    async def main(): await asyncio.gather(*(job() for _ in range(5)))
    asyncio.run(main()); assert max(peak) == 2

def test_parse_retry_after():
    assert parse_retry_after("7") == 7.0 and parse_retry_after("x") is None
    now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    assert parse_retry_after("Sat, 19 Dec 2026 12:00:30 GMT", now) == 30.0

def test_robots_rules_cached_once():
    calls = []
    async def fetch(u): calls.append(u); return 200, "User-agent: *\nDisallow: /private\nCrawl-delay: 2\n"
    rc = RobotsCache(fetch)
    assert asyncio.run(rc.allowed("https://e.com/private/x")) is False and asyncio.run(rc.allowed("https://e.com/ok")) is True
    assert calls == ["https://e.com/robots.txt"] and rc.crawl_delay("e.com") == 2

def test_robots_404_allows_all():
    async def fetch(u): return 404, ""
    assert asyncio.run(RobotsCache(fetch).allowed("https://e.com/private")) is True


def test_robots_network_error_is_retried_then_rules_apply():
    calls = []
    async def fetch(u):
        calls.append(u)
        if len(calls) == 1:
            raise RuntimeError("proxy down")
        return 200, "User-agent: *\nDisallow: /private\n"
    rc = RobotsCache(fetch, retry_delay=0)
    assert asyncio.run(rc.allowed("https://e.com/private/x")) is False and asyncio.run(rc.allowed("https://e.com/ok")) is True
    assert len(calls) == 2 and not rc.unreachable("https://e.com/ok")


def test_robots_unreachable_disallows_all_after_retries():
    # RFC 9309 2.3.1.4: server or network errors mean "assume complete disallow"; 429 counts as a server error
    for fail in (RuntimeError("down"), (503, ""), (429, "")):
        calls = []
        async def fetch(u):
            calls.append(u)
            if isinstance(fail, Exception):
                raise fail
            return fail
        rc = RobotsCache(fetch, retry_delay=0)
        assert asyncio.run(rc.allowed("https://e.com/ok")) is False and rc.unreachable("https://e.com/ok"), fail
        assert len(calls) == 3, fail
