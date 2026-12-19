import asyncio
import random

import pytest

from scrapling.parser import Selector

from scraper.config import DetectConfig, RetryConfig, SelectorRule
from scraper.detect import create_solver, detect, plan_retry
from scraper.engines.base import FetchResult


def res(status=200, html="<html>" + "x" * 600 + "<div class='product'></div></html>", headers=None):
    return FetchResult(status, "https://e.com/", headers or {}, html, 0.1, "http", Selector(content=html, url="https://e.com/"))


C = DetectConfig()


def test_cloudflare_challenge():
    v = detect(res(403, "<title>Just a moment...</title>" + "x" * 600, {"cf-mitigated": "challenge"}), C, None)
    assert (v.blocked, v.captcha, v.cloudflare) == (True, True, True)
def test_solved_200_with_cf_header_is_clean(): assert not detect(res(headers={"cf-mitigated": "challenge"}), C, None).blocked
def test_block_status(): assert detect(res(429), C, None).reason == "status:429"
P = SelectorRule(css="div.product")
GOOD = "<html>" + "x" * 600 + "<div class='product'></div>"
# real snippets seen on normal 200 pages: Cloudflare's injected jsd script, a reCAPTCHA newsletter form, DataDome's tag
@pytest.mark.parametrize("snippet", ["<script src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'></script>",
                                     "<form><div class='g-recaptcha' data-sitekey='k'></div></form>",
                                     "<script src='https://js.datadome.co/tags.js'></script>"])
def test_builtin_marker_on_good_page_is_ok(snippet): assert detect(res(html=GOOD + snippet + "</html>"), C, P).reason == "ok"
def test_captcha_marker_on_error_status(): v = detect(res(403, GOOD + "<div class='g-recaptcha'></div>"), C, P); assert v.captcha and not v.cloudflare
def test_captcha_marker_when_expect_missing(): v = detect(res(html="<div class='g-recaptcha'></div>" + "x" * 600), C, P); assert v.captcha and v.reason == "marker:g-recaptcha"
def test_captcha_marker_on_short_body(): assert detect(res(html="<div class='g-recaptcha'></div>"), C, None).captcha
def test_user_marker_checked_on_good_page(): assert detect(res(html=GOOD + "Erişim engellendi"), DetectConfig(markers=["Erişim engellendi"]), P).blocked
def test_server_error_status(): v = detect(res(500, GOOD), C, P); assert v.server_error and not v.blocked and not v.gone and v.reason == "http_500"
def test_503_stays_block_status(): v = detect(res(503, GOOD), C, P); assert v.blocked and not v.server_error and v.reason == "status:503"
def test_other_4xx_is_terminal(): v = detect(res(401, GOOD), C, P); assert v.gone and not v.blocked and v.reason == "http_401"
def test_user_marker_is_block_not_captcha():
    v = detect(res(html="Erişim engellendi" + "x" * 600), DetectConfig(markers=["Erişim engellendi"]), None); assert v.blocked and not v.captcha
def test_short_body(): assert detect(res(html="<html></html>"), C, None).reason == "short_body"
def test_expect_missing(): assert detect(res(), C, SelectorRule(css="div.nope")).reason == "expect_missing"
def test_expect_present_is_ok(): assert detect(res(), C, SelectorRule(css="div.product")).reason == "ok"
def test_404_is_gone_not_blocked(): v = detect(res(404), C, SelectorRule(css="div.product")); assert v.gone and not v.blocked and v.reason == "http_404"


R = RetryConfig(max_attempts=4, backoff_base=1, backoff_max=60)
def plan(n, f, eng="http", page="auto", px=False, mode="auto"): return plan_retry(n, f, eng, page, px, R, mode, random.Random(0))
def test_cloudflare_on_http_upgrades_with_solve(): p = plan(1, "cloudflare"); assert (p.use_engine, p.solve_cloudflare, p.give_up) == ("browser", True, False)
def test_blocked_with_proxies_changes_proxy_then_upgrades():
    assert (plan(1, "blocked", px=True).use_engine, plan(1, "blocked", px=True).change_proxy) == ("http", True)
    assert plan(2, "blocked", px=True).use_engine == "browser"
def test_blocked_without_proxies_upgrades_at_once(): assert plan(1, "blocked").use_engine == "browser"
def test_forced_http_never_upgrades(): assert plan(2, "cloudflare", page="http").use_engine == "http"
def test_cloudflare_cannot_upgrade_changes_proxy(): assert plan(1, "cloudflare", page="http").change_proxy and plan(1, "cloudflare", eng="browser").change_proxy
def test_timeout_changes_proxy_keeps_engine(): p = plan(1, "timeout", eng="browser"); assert p.change_proxy and p.use_engine == "browser"
def test_captcha_on_http_auto_upgrades_without_solver(): p = plan(1, "captcha"); assert (p.use_engine, p.call_solver) == ("browser", False)
def test_captcha_with_proxies_changes_proxy_first():
    p = plan(1, "captcha", px=True); assert (p.change_proxy, p.use_engine, p.call_solver) == (True, "http", False)
def test_captcha_without_upgrade_calls_solver(): assert plan(1, "captcha", eng="browser").call_solver and plan(1, "captcha", page="http").call_solver
def test_server_error_retries_like_timeout(): p = plan(1, "server_error"); assert (p.change_proxy, p.use_engine, p.call_solver) == (True, "http", False)
def test_gives_up_at_max(): assert plan(4, "blocked").give_up
def test_backoff_bounds(): assert all(0 <= plan(n, "timeout").delay <= min(60, 2 ** (n - 1)) for n in (1, 2, 3))
def test_solve_modes(): assert not plan(1, "cloudflare", mode="never").solve_cloudflare and plan(1, "timeout", eng="browser", mode="always").solve_cloudflare
def test_none_solver(): assert asyncio.run(create_solver("none").solve("u", "h", {})).solved is False
