import asyncio
import dataclasses
import json
import signal
from urllib.parse import urlsplit

from scrapling.parser import Selector

from scraper.config import load_settings
from scraper.engines.base import Engine, FetchError, FetchRequest, FetchResult
from scraper.engines.http import HttpEngine
from scraper.limiter import DomainLimiter
from scraper.runner import RunOptions, Runner, install_signal_handlers
from scraper.state import StateStore
from conftest import local_job
from test_runner import EXPECTED, csv_rows, make_runner, run


def result(status, html="<html><body>x</body></html>", headers=None):
    return FetchResult(status, "", headers or {}, html, 0.0, "fake", Selector(content=html, url="http://fake/"))


def ok_result(route):
    status, headers, body = route
    return result(status, body.decode("utf-8"), {k.lower(): v for k, v in headers.items()})


class FakeEngine(Engine):
    def __init__(self, name, responses: dict[str, list[FetchResult | Exception]] = {}, default: FetchResult | None = None):
        self.name, self.default, self.seen = name, default, []
        self.responses = {k: list(v) for k, v in responses.items()}

    async def start(self): pass

    async def close(self): pass

    async def fetch(self, req: FetchRequest) -> FetchResult:
        self.seen.append(req)
        queue = self.responses.get(urlsplit(req.url).path) or []
        r = queue.pop(0) if queue else self.default
        if isinstance(r, Exception):
            raise r
        assert r is not None, f"unexpected fetch: {req.url}"
        return dataclasses.replace(r, url=req.url, engine=self.name)


def test_403_then_ok_retries_and_succeeds(local_site, tmp_path):
    local_site.fail_counts["/p/3"] = 1; res = run(local_job(local_site, tmp_path), tmp_path)
    assert "Ürün 3" in {r["title"] for r in csv_rows(tmp_path)} and res.summary["retries"] == 1 and res.summary["blocked"] == 1

def test_404_fails_fast_without_retry(local_site, tmp_path):
    res = run(local_job(local_site, tmp_path), tmp_path)
    assert local_site.hits["/p/5"] == 1 and res.summary["pages"]["failed"] == 1
    assert "yok" not in {r["title"] for r in csv_rows(tmp_path)}   # a 404 page is never extracted

def test_forced_http_gives_up_after_max_attempts(local_site, tmp_path):
    local_site.fail_counts["/p/3"] = 99; res = run(local_job(local_site, tmp_path), tmp_path)
    assert local_site.hits["/p/3"] == 3 and res.summary["pages"]["failed"] == 2   # /p/3 + /p/5

def test_cloudflare_escalates_to_browser_with_solve_and_sticks(local_site, tmp_path):
    job = local_job(local_site, tmp_path, engine="auto", start_urls=[local_site.base + "/cf"])
    browser = FakeEngine("browser", responses={"/cf": [ok_result(local_site.routes["/"])]}, default=ok_result(local_site.routes["/p/1"]))
    res = run(job, tmp_path, engine_factory=lambda n: browser if n == "browser" else HttpEngine(5))
    assert browser.seen[0].solve_cloudflare is True and res.summary["cloudflare"] == 1 and res.summary["escalations"] == 1
    assert local_site.hits["/p/1"] == 0   # alan adı tarayıcıya yapıştı: çocuklar da tarayıcıdan

def test_429_retry_after_penalizes_domain(local_site, tmp_path, monkeypatch):
    seen = []; monkeypatch.setattr(DomainLimiter, "penalize", lambda self, d, retry_after=None: seen.append(retry_after))
    local_site.routes["/p/1"] = local_site.routes["/429"]; run(local_job(local_site, tmp_path), tmp_path)
    assert 7.0 in seen

def test_timeout_retry_penalizes_domain_once(local_site, tmp_path, monkeypatch):
    seen = []; monkeypatch.setattr(DomainLimiter, "penalize", lambda self, d, retry_after=None: seen.append(retry_after))
    job = local_job(local_site, tmp_path, start_urls=[local_site.base + "/p/1"], start_page="detail")
    http = FakeEngine("http", responses={"/p/1": [FetchError("timeout", "t"), ok_result(local_site.routes["/p/1"])]})
    run(job, tmp_path, engine_factory=lambda n: http); assert seen == [None]

def test_blocked_reports_proxy_and_switches(local_site, tmp_path):
    job = local_job(local_site, tmp_path, start_urls=[local_site.base + "/p/1"], start_page="detail", **{"proxy.pool": "datacenter"})
    http = FakeEngine("http", responses={"/p/1": [result(403), ok_result(local_site.routes["/p/1"])]})
    settings = load_settings({"PROXIES_DATACENTER": "http://u:p@p1:1,http://u:p@p2:1"})
    run(job, tmp_path, settings=settings, engine_factory=lambda n: http)
    assert [r.proxy for r in http.seen] == ["http://u:p@p1:1", "http://u:p@p2:1"]

def test_robots_disallowed_is_skipped(local_site, tmp_path):
    res = run(local_job(local_site, tmp_path, robots_txt=True), tmp_path)
    assert local_site.hits["/private/x"] == 0 and res.summary["pages"]["skipped"] == {"robots": 1}
    assert "Gizli" not in {r["title"] for r in csv_rows(tmp_path)}

def test_robots_fetch_does_not_count_toward_max_pages(local_site, tmp_path):
    run(local_job(local_site, tmp_path, robots_txt=True), tmp_path, max_pages=2)
    assert local_site.hits["/robots.txt"] == 1 and sum(local_site.hits.values()) == 3

def test_captcha_unsolved_fails_once(local_site, tmp_path):
    res = run(local_job(local_site, tmp_path, start_urls=[local_site.base + "/captcha"], start_page="detail"), tmp_path)
    assert local_site.hits["/captcha"] == 1 and res.summary["captcha"] == 1 and res.summary["pages"]["failed"] == 1

def test_timeout_retries_with_new_proxy(local_site, tmp_path):
    job = local_job(local_site, tmp_path, start_urls=[local_site.base + "/p/1"], start_page="detail", **{"proxy.pool": "datacenter"})
    http = FakeEngine("http", responses={"/p/1": [FetchError("timeout", "t"), ok_result(local_site.routes["/p/1"])]})
    run(job, tmp_path, settings=load_settings({"PROXIES_DATACENTER": "http://p1:1,http://p2:1"}), engine_factory=lambda n: http)
    assert len({r.proxy for r in http.seen}) == 2

def test_stop_then_resume(local_site, tmp_path):
    job = local_job(local_site, tmp_path); holder = {}
    class StopAfterFirst(HttpEngine):
        async def fetch(self, req):
            r = await super().fetch(req); holder["runner"].request_stop(); return r
    runner = Runner(job, load_settings({}), RunOptions(state_dir=tmp_path / "state", log_dir=tmp_path / "logs"), engine_factory=lambda n: StopAfterFirst(5))
    holder["runner"] = runner; res = asyncio.run(runner.run()); assert res.interrupted
    run(job, tmp_path, resume=True); assert {r["title"] for r in csv_rows(tmp_path)} >= EXPECTED

def test_stop_cancels_stragglers_after_grace_and_requeues_them(local_site, tmp_path, monkeypatch):
    monkeypatch.setattr("scraper.runner._STOP_GRACE", 0.1); job = local_job(local_site, tmp_path); holder = {}
    class HangOnP1(HttpEngine):
        async def fetch(self, req):
            if req.url.endswith("/p/1"):
                holder["runner"].request_stop(); await asyncio.Event().wait()
            return await super().fetch(req)
    runner = holder["runner"] = make_runner(job, tmp_path, engine_factory=lambda n: HangOnP1(5))
    assert asyncio.run(runner.run()).interrupted
    s = StateStore(tmp_path / "state" / "local.sqlite"); counts = s.counts(); s.close()
    assert "in_progress" not in counts and counts["pending"] >= 1
    run(job, tmp_path, resume=True); assert {r["title"] for r in csv_rows(tmp_path)} >= EXPECTED

def test_background_health_check_and_api_refresh(local_site, tmp_path, monkeypatch):
    probed, fetched = [], []
    async def probe(p, url, timeout=10):
        probed.append(p); return True
    monkeypatch.setattr("scraper.runner.http_probe", probe)
    monkeypatch.setattr("scraper.proxy._fetch_text", lambda url: fetched.append(url) or "http://u:p@p1:1\nhttp://u:p@p2:1")
    class Slow(FakeEngine):
        async def fetch(self, req):
            await asyncio.sleep(0.3); return await super().fetch(req)
    job = local_job(local_site, tmp_path, start_urls=[local_site.base + "/p/1"], start_page="detail",
                    **{"proxy.pool": "datacenter", "proxy.health_check.interval": 0.05})
    settings = load_settings({"PROXIES_DATACENTER": "api:http://127.0.0.1:9/list", "PROXY_API_REFRESH": "0.05"})
    res = run(job, tmp_path, settings=settings, engine_factory=lambda n: Slow("http", default=ok_result(local_site.routes["/p/1"])))
    assert len(fetched) >= 2 and "http://u:p@p1:1" in probed
    logs = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "logs").glob("*.log"))
    assert "u:p@" not in json.dumps(res.summary) + logs

def test_empty_api_refresh_keeps_the_pool(local_site, tmp_path, monkeypatch):
    answers = iter(["http://p1:1"])   # build gets one proxy, every refresh gets an empty list
    monkeypatch.setattr("scraper.proxy._fetch_text", lambda url: next(answers, ""))
    class Slow(FakeEngine):
        async def fetch(self, req):
            await asyncio.sleep(0.3); return await super().fetch(req)
    http = Slow("http", default=ok_result(local_site.routes["/p/1"]))
    job = local_job(local_site, tmp_path, start_urls=[local_site.base + "/p/1", local_site.base + "/p/2"], start_page="detail",
                    **{"proxy.pool": "datacenter"})
    settings = load_settings({"PROXIES_DATACENTER": "api:http://127.0.0.1:9/list", "PROXY_API_REFRESH": "0.05"})
    run(job, tmp_path, settings=settings, engine_factory=lambda n: http)
    assert [r.proxy for r in http.seen] == ["http://p1:1", "http://p1:1"]   # never fell back to a direct connection

def test_signal_handler_calls_on_stop():
    called = []
    async def main():
        undo = install_signal_handlers(asyncio.get_running_loop(), lambda: called.append(1))
        signal.raise_signal(signal.SIGINT); await asyncio.sleep(0.05); undo()
    asyncio.run(main()); assert called == [1]
