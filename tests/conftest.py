"""Shared fixtures: a quiet local HTTP site (127.0.0.1 only) and a job builder for it."""
from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scraper.config import JobConfig

Route = tuple[int, dict[str, str], bytes]
_PAD = "<p>" + "padding " * 20 + "</p>"
_HTML = {"Content-Type": "text/html; charset=utf-8"}


def _page(body: str) -> bytes:
    html = f"<html><head><title>t</title></head><body>{body}"
    while len(html.encode("utf-8")) < 600:
        html += _PAD
    return (html + "</body></html>").encode("utf-8")


def _product(title: str, price: str) -> str:
    return (f'<div class="product"><h1>{title}</h1><p class="price">{price} TL</p>'
            '<ul class="tags"><li>a</li><li>b</li></ul></div>')


def default_routes() -> dict[str, Route]:
    links = "".join(f'<a class="p" href="{h}">x</a>' for h in
                    ["/p/1", "/p/2", "/p/2#yorumlar", "/p/3", "/private/x", "http://other.invalid/p/9"])
    r: dict[str, Route] = {
        "/": (200, _HTML, _page(f'<h1 class="cat">Kitaplar</h1>{links}<ul><li class="next"><a href="/page/2">2</a></li></ul>')),
        "/page/2": (200, _HTML, _page('<a class="p" href="/p/4">x</a><a class="p" href="/p/5">x</a>')),
        "/p/5": (404, _HTML, _page("<h1>yok</h1>")),
        "/robots.txt": (200, {"Content-Type": "text/plain; charset=utf-8"}, b"User-agent: *\nDisallow: /private\n"),
        "/private/x": (200, _HTML, _page(_product("Gizli", "1.000,00"))),
        "/latin": (200, {"Content-Type": "text/html; charset=windows-1254"}, "<h1>Işık şeker</h1>".encode("cp1254")),
        "/cf": (403, {**_HTML, "cf-mitigated": "challenge"},
                _page('<title>Just a moment...</title><script src="/cdn-cgi/challenge-platform/h/b"></script>')),
        "/captcha": (200, _HTML, _page('<div class="g-recaptcha" data-sitekey="x"></div>')),
        "/429": (429, {**_HTML, "Retry-After": "7"}, _page("<h1>slow down</h1>")),
    }
    for n in range(1, 5):
        r[f"/p/{n}"] = (200, _HTML, _page(_product(f"Ürün {n}", f"1.234,5{n}")))
    return r


@dataclass
class LocalSite:
    base: str
    hits: Counter = field(default_factory=Counter)
    fail_counts: dict[str, int] = field(default_factory=dict)
    routes: dict[str, Route] = field(default_factory=default_routes)


_FORBIDDEN = (403, _HTML, b"<html><body>forbidden</body></html>" + b" " * 600)


@pytest.fixture
def local_site():
    site = LocalSite(base="")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("#")[0]
            bare = path.split("?")[0]
            site.hits[path] += 1
            if site.fail_counts.get(bare, 0) > 0:
                site.fail_counts[bare] -= 1
                status, headers, body = _FORBIDDEN
            elif bare == "/slow":
                time.sleep(float(path.split("s=")[1]))
                status, headers, body = 200, _HTML, _page("<h1>slow</h1>")
            else:
                status, headers, body = site.routes.get(bare, (404, _HTML, _page("<h1>404</h1>")))
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    site.base = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield site
    server.shutdown()
    server.server_close()


def _set(d, dotted: str, value) -> None:
    parts = dotted.split(".")
    for p in parts[:-1]:
        d = d[int(p)] if isinstance(d, list) else d.setdefault(p, {})
    if isinstance(d, list):
        d[int(parts[-1])] = value
    else:
        d[parts[-1]] = value


def local_job(site: LocalSite, tmp_path: Path, **patches) -> JobConfig:
    d = {
        "name": "local", "engine": "http", "start_urls": [site.base + "/"], "start_page": "listing",
        "rate_limit": {"min_delay": 0, "jitter": 0}, "robots_txt": False,
        "retry": {"max_attempts": 3, "backoff_base": 0, "backoff_max": 0}, "concurrency": 1,
        "pages": {
            "listing": {
                "follow": [{"css": "a.p::attr(href)", "page": "detail",
                            "carry": {"category": {"css": "h1.cat::text"}}}],
                "pagination": {"type": "next_link", "css": "li.next a::attr(href)"},
            },
            "detail": {
                "expect": {"css": "div.product"},
                "items": {"fields": {
                    "title": {"css": "h1::text"},
                    "price": {"css": "p.price::text", "regex": "([0-9.,]+)", "type": "float", "decimal": ","},
                    "tags": {"css": "ul.tags li::text", "many": True},
                }},
            },
        },
        "output": {"dir": str(tmp_path / "output"), "filename": "{job}.csv", "dedup_key": ["title"], "flush_rows": 1},
    }
    for k, v in patches.items():
        _set(d, k, v)
    return JobConfig.model_validate(d)
