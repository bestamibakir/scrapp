import asyncio
import random

import pytest

from scraper.proxy import ProxyEntry, ProxyManager, parse_sources


def mgr(entries, **kw):   # str → static entry; ProxyEntry as is
    t = [0.0]; es = [e if isinstance(e, ProxyEntry) else ProxyEntry(e, "static") for e in entries]
    m = ProxyManager(es, kw.pop("rotation", "round_robin"), kw.pop("cooldown", 60), kw.pop("max_failures", 3),
                     clock=lambda: t[0], rng=random.Random(0), **kw)
    return m, t
GW = lambda url: ProxyEntry(url, "gateway")
def pick(m, d="a.com"): return asyncio.run(m.pick(d))

def test_parse_sources_mixed(tmp_path):
    (tmp_path / "p.txt").write_text("http://2.2.2.2:80\n\n# yorum\nhttp://3.3.3.3:80\n", encoding="utf-8")
    es = parse_sources("http://u:p@1.1.1.1:80, file:p.txt, gateway:http://u-{session}:p@g:7", tmp_path)
    assert [(e.url, e.kind) for e in es] == [("http://u:p@1.1.1.1:80", "static"), ("http://2.2.2.2:80", "static"),
                                             ("http://3.3.3.3:80", "static"), ("http://u-{session}:p@g:7", "gateway")]
@pytest.mark.parametrize("body", ["http://a:1\nhttp://b:2\n", '["http://a:1", "http://b:2"]'])
def test_parse_api_source(tmp_path, body): assert [e.url for e in parse_sources("api:https://x", tmp_path, lambda u: body)] == ["http://a:1", "http://b:2"]

def test_round_robin_skips_cooled_and_cooldown_doubles_then_blacklists():
    m, t = mgr(["http://p1:1", "http://p2:1"])
    assert pick(m) == "http://p1:1"; m.report("http://p1:1", "blocked")
    assert pick(m) == "http://p2:1" and pick(m) == "http://p2:1"
    t[0] = 60; assert pick(m) == "http://p1:1"; m.report("http://p1:1", "timeout")   # 2nd failure → 120 s
    t[0] = 179; assert pick(m) == "http://p2:1"; t[0] = 180; m.report("http://p1:1", "proxy_error")  # 3rd failure → blacklist
    t[0] = 10_000; assert {pick(m) for _ in range(4)} == {"http://p2:1"}

def test_success_resets_failures():
    m, t = mgr(["http://p1:1"]); m.report("http://p1:1", "blocked"); t[0] = 60; m.report("http://p1:1", "ok"); m.report("http://p1:1", "blocked")
    assert m._entries[0].cooldown_until == 120  # 60 + 60*2**0

def test_sticky_pins_per_domain():
    m, t = mgr(["http://p1:1", "http://p2:1"], rotation="sticky")
    a, b = pick(m, "a.com"), pick(m, "b.com"); assert a != b and pick(m, "a.com") == a
    m.report(a, "blocked"); assert pick(m, "a.com") != a

def test_gateway_without_session():
    m, t = mgr([GW("http://g:7")])
    m.report(pick(m), "blocked"); assert pick(m) == "http://g:7"
    m.report("http://g:7", "proxy_error"); assert m._entries[0].cooldown_until == 60
    assert mgr([GW("http://g:7")], rotation="sticky")[0].warnings()

def test_gateway_session_ids():
    m, _ = mgr([GW("http://u-{session}:p@g:7")], rotation="sticky")
    a = pick(m, "a.com"); assert "{session}" not in a and pick(m, "a.com") == a
    m.report(a, "blocked"); assert pick(m, "a.com") != a
    m2, _ = mgr([GW("http://u-{session}:p@g:7")]); assert pick(m2) != pick(m2)

def test_all_cooling_waits_until_earliest():
    slept = []
    async def sleep(s): slept.append(s); t[0] += s
    m, t = mgr(["http://p1:1"], sleep=sleep)
    m.report("http://p1:1", "blocked"); assert pick(m) == "http://p1:1" and slept == [60]

def test_no_proxies_returns_none(): assert pick(mgr([])[0]) is None

def test_health_check_and_stats_masked():
    m, _ = mgr(["http://u:p@p1:1", "http://p2:1"], max_failures=1); m.report("http://u:p@p1:1", "blocked")
    async def probe(u): return "p1" in u
    asyncio.run(m.health_check(probe))
    assert not m._entries[0].blacklisted and m._entries[1].cooldown_until > 0
    assert m.stats()[0]["proxy"] == "http://***:***@p1:1"

def test_all_blacklisted_raises():
    m, _ = mgr(["http://p1:1"], max_failures=1); m.report("http://p1:1", "blocked")
    with pytest.raises(RuntimeError): pick(m)

def test_update_keeps_counters_and_browser_pool():
    m, _ = mgr(["http://p1:1", GW("http://u-{session}:p@g:7")]); m.report("http://p1:1", "blocked")
    m.update([ProxyEntry("http://p1:1", "static")]); assert m._entries[0].failures == 1
    m.update([ProxyEntry("http://u-{session}:p@g:7", "gateway")]); assert m.browser_pool() == ["http://u-init:p@g:7"]

@pytest.mark.parametrize("url", ["http://g:7", "http://u-{session}:p@g:7"])
def test_gateway_never_blacklisted(url):
    m, t = mgr([GW(url)], max_failures=2, sleep=lambda s: _adv(t, s))
    for _ in range(2): m.report(pick(m), "proxy_error")
    e = m._entries[0]; assert not e.blacklisted and e.cooldown_until == 60 + 120
    assert pick(m) is not None and t[0] >= e.cooldown_until

async def _adv(t, s): t[0] += s

def test_all_cooling_logs_wait(caplog):
    async def sleep(s): t[0] += s
    m, t = mgr(["http://u:p@p1:1"], sleep=sleep); m.report("http://u:p@p1:1", "blocked")
    with caplog.at_level("WARNING", logger="scraper"): pick(m)
    assert "60" in caplog.text and "://" not in caplog.text


def test_stats_mask_schemeless_credentials(tmp_path):
    m = ProxyManager(parse_sources("user:pass@127.0.0.1:9", tmp_path), "round_robin", 60, 5)
    assert m.stats()[0]["proxy"] == "***:***@127.0.0.1:9"
