import asyncio

import pytest
from scrapling.fetchers import ProxyRotator

from scraper.config import BrowserConfig, Pagination
from scraper.engines.base import FetchRequest
from scraper.engines.browser import BrowserEngine, CookieJar
from scraper.paginate import build_page_action


class FakeCtx:
    def __init__(self):
        self.added = []

    async def cookies(self):
        return [{"name": "cf_clearance", "value": "x", "domain": "e.com", "path": "/"}]

    async def add_cookies(self, c):
        self.added.append(c)


class FakeRoute:
    def __init__(self, rt):
        self.request = type("R", (), {"resource_type": rt})()
        self.outcome = None

    async def abort(self):
        self.outcome = "abort"

    async def fallback(self):
        self.outcome = "fallback"


class FakePage:
    def __init__(self):
        self.context = FakeCtx()
        self.handler = None

    async def route(self, pattern, handler):
        self.handler = handler

    def route_outcome(self, rt):
        r = FakeRoute(rt)
        asyncio.run(self.handler(r))
        return r.outcome


class FakeResp:
    def __init__(self, url):
        self.status, self.url = 200, url
        self.headers = {"X-A": "1"}
        self.html_content = "<html>ok</html>"


class FakeSession:
    created = []

    fail_next = False
    delay = 0.01

    def __init__(self, **kwargs):
        if FakeSession.fail_next:
            FakeSession.fail_next = False
            raise RuntimeError("launch failed")
        self.kwargs, self.closed = kwargs, False
        self.fetch_kwargs, self.pages = [], []
        self.context = self.ctx = FakeCtx()
        self.active = self.peak = 0
        FakeSession.created.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        self.closed = True
        self.context = None  # like Scrapling's close()

    async def fetch(self, url, **kw):
        assert not self.closed
        self.fetch_kwargs.append(kw)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            page = FakePage()
            self.pages.append(page)
            await kw["page_setup"](page)
            await kw["page_action"](page)
            await asyncio.sleep(self.delay)
            return FakeResp(url)
        finally:
            self.active -= 1


def engine(pool=(), **cfg):
    return BrowserEngine(BrowserConfig(**cfg), 30, list(pool), session_factory=FakeSession)


async def run(e, reqs):
    await e.start()
    try:
        return await asyncio.gather(*(e.fetch(r) for r in reqs))
    finally:
        await e.close()


def req(i=0, **kw):
    return FetchRequest(url=f"https://e.com/{i}", domain="e.com", **kw)


def test_cookie_jar_exact_then_domain_then_none():
    j = CookieJar(); j.put("e.com", "p1", [{"name": "a"}]); j.put("e.com", "p2", [{"name": "b"}])
    assert j.get("e.com", "p1") == [{"name": "a"}] and j.get("e.com", "p3") == [{"name": "b"}] and j.get("x.com", "p1") is None


def test_session_kwargs_and_proxy_only_in_rotation_mode():
    FakeSession.created.clear(); asyncio.run(run(engine(), [req(proxy=None)]))
    kw = FakeSession.created[0].kwargs; assert "disable_resources" not in kw and "proxy_rotator" not in kw and kw["max_pages"] == 4
    FakeSession.created.clear(); asyncio.run(run(engine(["http://p1:1"]), [req(proxy="http://p1:1")]))
    s = FakeSession.created[0]; assert isinstance(s.kwargs["proxy_rotator"], ProxyRotator) and s.fetch_kwargs[0]["proxy"] == "http://p1:1"


def test_concurrency_limited_to_max_tabs():
    FakeSession.created.clear(); asyncio.run(run(engine(max_tabs=3), [req(i) for i in range(8)])); assert FakeSession.created[0].peak == 3


def test_recycle_after_drains_and_restarts():
    FakeSession.created.clear(); asyncio.run(run(engine(recycle_after=3, max_tabs=2), [req(i) for i in range(7)]))
    assert len(FakeSession.created) == 3 and all(s.closed for s in FakeSession.created)


def test_recycle_restores_cookies_in_persistent_mode():
    FakeSession.created.clear(); asyncio.run(run(engine(recycle_after=2, max_tabs=1), [req(i) for i in range(3)]))
    assert FakeSession.created[1].ctx.added and FakeSession.created[1].ctx.added[0][0]["name"] == "cf_clearance"


def test_cancelled_recycle_drain_releases_permits():
    FakeSession.created.clear()
    async def go():
        e = engine(recycle_after=1, max_tabs=2); await e.start()
        try:
            FakeSession.created[0].delay = 0.5
            slow = asyncio.create_task(e.fetch(req(0)))
            await asyncio.sleep(0.05)
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(e.fetch(req(1)), 0.2)  # recycling fetch, stuck draining
            await slow
            assert e._sem._value == 2
            return await asyncio.wait_for(e.fetch(req(2)), 5)
        finally:
            await e.close()
    assert asyncio.run(go()).status == 200


def test_failed_reopen_recovers_on_next_fetch():
    from scraper.engines.base import FetchError
    FakeSession.created.clear()
    async def go():
        e = engine(recycle_after=1, max_tabs=1); await e.start()
        try:
            await e.fetch(req(0))
            FakeSession.fail_next = True
            with pytest.raises(FetchError):
                await e.fetch(req(1))
            return await asyncio.wait_for(e.fetch(req(2)), 5)
        finally:
            await e.close()
    assert asyncio.run(go()).status == 200


def test_page_setup_blocks_resource_types():
    FakeSession.created.clear(); asyncio.run(run(engine(), [req()]))
    page = FakeSession.created[0].pages[0]
    assert page.route_outcome("image") == "abort" and page.route_outcome("stylesheet") == "fallback"


def test_rotation_mode_saves_and_replays_cookies():
    FakeSession.created.clear(); e = engine(["http://p1:1"]); asyncio.run(run(e, [req(proxy="http://p1:1")]))
    assert e.jar.get("e.com", "http://p1:1") is not None   # FakePage.context.cookies() returns a cookie


def test_solve_uses_long_timeout():
    FakeSession.created.clear(); asyncio.run(run(engine(), [req(solve_cloudflare=True)]))
    kw = FakeSession.created[0].fetch_kwargs[0]; assert kw["solve_cloudflare"] is True and kw["timeout"] == 90_000


SCROLL_PAGE = b"""<html><body style="margin:0"><div id="l"></div><script>
let n = 0; const l = document.getElementById('l');
function more(){ for (let i = 0; i < 10 && n < 30; i++, n++) { const d = document.createElement('div'); d.className = 'q'; d.style.height = '200px'; d.textContent = 'q' + n; l.appendChild(d); } }
more(); window.addEventListener('scroll', () => { if (innerHeight + scrollY >= document.body.scrollHeight - 5) more(); });
</script></body></html>"""


@pytest.mark.browser
def test_real_browser_local_scroll(local_site):
    local_site.routes["/scroll"] = (200, {"Content-Type": "text/html; charset=utf-8"}, SCROLL_PAGE)
    act = build_page_action([], Pagination(type="infinite_scroll", item_selector=".q", wait_ms=300))
    async def go():
        e = BrowserEngine(BrowserConfig(), 30, []); await e.start()
        try: return await e.fetch(FetchRequest(url=local_site.base + "/scroll", domain="127.0.0.1", page_action=act, wait_for=".q"))
        finally: await e.close()
    assert len(asyncio.run(go()).response.css(".q")) == 30
