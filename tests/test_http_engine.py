import asyncio

import pytest

from scraper.engines import create_engine
from scraper.engines.base import FetchError, FetchRequest
from scraper.engines.http import HttpEngine
from conftest import local_job


def fetch(url, **kw):
    async def go():
        e = HttpEngine(timeout=kw.pop("timeout", 5)); await e.start()
        try: return await e.fetch(FetchRequest(url=url, domain="127.0.0.1", **kw))
        finally: await e.close()
    return asyncio.run(go())

def test_http_fetch_local_page(local_site):
    r = fetch(local_site.base + "/p/1")
    assert (r.status, r.engine) == (200, "http") and "Ürün 1" in r.html and r.response.css("h1::text").get() == "Ürün 1"
    assert all(k == k.lower() for k in r.headers)
def test_http_status_not_exception(local_site): r = fetch(local_site.base + "/429"); assert r.status == 429 and r.headers["retry-after"] == "7"
def test_http_decodes_windows_1254(local_site): assert "Işık şeker" in fetch(local_site.base + "/latin").html
def test_http_timeout_kind(local_site):
    with pytest.raises(FetchError) as e: fetch(local_site.base + "/slow?s=2", timeout=0.5)
    assert e.value.kind == "timeout"
def test_connection_refused_is_network():
    with pytest.raises(FetchError) as e: fetch("http://127.0.0.1:9/")
    assert e.value.kind == "network"
def test_bad_proxy_is_proxy_error(local_site):
    with pytest.raises(FetchError) as e: fetch(local_site.base + "/p/1", proxy="http://127.0.0.1:9")
    assert e.value.kind == "proxy_error"
@pytest.mark.parametrize("name", ["scrapy", "crawl4ai"])
def test_stub_engines_explain(name, local_site, tmp_path):
    with pytest.raises(NotImplementedError, match="engines/base.py"): asyncio.run(create_engine(name, local_job(local_site, tmp_path), []).start())
