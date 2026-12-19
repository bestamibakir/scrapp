import asyncio

from scrapling.parser import Selector

from scraper.config import Action, FieldRule, FollowRule, PageRule, Pagination, ScrollAction
from scraper.paginate import action_seconds, build_page_action, follow_links, next_page_url


class FakeLocator:
    def __init__(self, page, css):
        self.page, self.css = page, css

    async def count(self):
        seq = self.page.counts.get(self.css, [0])
        i = self.page.idx.get(self.css, 0)
        self.page.idx[self.css] = i + 1
        return seq[min(i, len(seq) - 1)]

    @property
    def first(self):
        return self

    async def click(self):
        self.page.calls.append(("click", self.css))


class FakePage:
    """Mirrors the Playwright async API: locator() is sync, the rest are coroutines."""

    def __init__(self, counts=None):
        self.counts, self.idx, self.calls = counts or {}, {}, []

    def locator(self, css):
        return FakeLocator(self, css)

    async def evaluate(self, js):
        self.calls.append(("evaluate",))

    async def wait_for_timeout(self, ms):
        self.calls.append(("wait", ms))

    async def wait_for_selector(self, css):
        self.calls.append(("wait_for", css))


LIST = """<h1 class="cat">K</h1><a class="p" href="/p/1">1</a><a class="p" href="p/2#frag">2</a><a class="p" href="#top">x</a>
<a class="p" href="javascript:void(0)">x</a><a class="p" href="mailto:a@b">x</a><a class="p" href="//other.com/x">o</a><a class="p" href=" /p/3 ">3</a>
<a class="p" href="/p/1">dup</a><li class="next"><a href="?page=2">n</a></li>"""
N = Selector(content=LIST, url="https://e.com/c/")
PAGE = PageRule(follow=[FollowRule(css="a.p::attr(href)", page="detail", carry={"cat": FieldRule(css="h1.cat::text")})])


def test_follow_links_resolves_and_filters():
    links = follow_links(N, PAGE, "https://e.com/c/")
    assert [l.url for l in links] == ["https://e.com/p/1", "https://e.com/c/p/2", "https://other.com/x", "https://e.com/p/3"]
    assert all(l.page == "detail" and l.carry == {"cat": "K"} for l in links)

def test_next_link_and_max_pages():
    p = Pagination(type="next_link", css="li.next a::attr(href)", max_pages=3)
    assert next_page_url(N, p, "https://e.com/c/", 0, True) == "https://e.com/c/?page=2" and next_page_url(N, p, "https://e.com/c/", 2, True) is None

def test_next_link_skips_junk_hrefs():
    n = Selector(content='<a class="n" href="#">x</a><a class="n" href="/c/2">y</a>', url="https://e.com/c/")
    assert next_page_url(n, Pagination(type="next_link", css="a.n::attr(href)"), "https://e.com/c/", 0, True) == "https://e.com/c/2"

def test_query_param_next_and_stop_when_empty():
    p = Pagination(type="query_param", param="sayfa", start=1, step=1, max_pages=10)
    assert next_page_url(N, p, "https://e.com/l?q=a", 0, True) == "https://e.com/l?q=a&sayfa=2"
    assert next_page_url(N, p, "https://e.com/l?q=a&sayfa=2", 1, True) == "https://e.com/l?q=a&sayfa=3"
    assert next_page_url(N, p, "https://e.com/l", 1, False) is None

def test_infinite_scroll_has_no_next(): assert next_page_url(N, Pagination(type="infinite_scroll", item_selector=".q"), "u", 0, True) is None

def test_actions_run_in_order_and_missing_click_skipped():
    acts = [Action(scroll=ScrollAction(times=2, wait_ms=10)), Action(click=".more"), Action(click=".none"), Action(wait_for=".x"), Action(wait_ms=5)]
    pg = FakePage(counts={".more": [1], ".none": [0]}); asyncio.run(build_page_action(acts, None)(pg))
    assert pg.calls == [("evaluate",), ("wait", 10), ("evaluate",), ("wait", 10), ("click", ".more"), ("wait_for", ".x"), ("wait", 5)]

def test_infinite_scroll_stops_when_stable_or_capped():
    pg = FakePage(counts={".q": [10, 20, 20]}); asyncio.run(build_page_action([], Pagination(type="infinite_scroll", item_selector=".q", wait_ms=1))(pg))
    assert pg.calls.count(("evaluate",)) == 2
    pg = FakePage(counts={".q": list(range(100))}); asyncio.run(build_page_action([], Pagination(type="infinite_scroll", item_selector=".q", max_scrolls=3, wait_ms=1))(pg))
    assert pg.calls.count(("evaluate",)) == 3

def test_no_actions_returns_none(): assert build_page_action([], Pagination(type="next_link", css="a")) is None


def test_action_seconds_counts_scrolls_and_waits():
    pag = Pagination(type="infinite_scroll", item_selector=".q", max_scrolls=10, wait_ms=500)
    acts = [Action(scroll=ScrollAction(times=3, wait_ms=200)), Action(wait_ms=1500), Action(click="a"), Action(wait_for="b")]
    assert action_seconds(acts, pag) == 5 + 0.6 + 1.5
    assert action_seconds([], None) == 0 and action_seconds([], Pagination(type="query_param")) == 0
