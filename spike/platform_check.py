"""Spike (throwaway): check the Scrapling calls and OS behaviours the design relies on, on this platform.

Prints one ASCII JSON line per check and a summary. Exit 1 if a required check fails.
Cloudflare checks are informative only (CI datacenter IPs may get harder challenges).
"""
import asyncio, csv, json, os, platform, signal, sqlite3, sys, tempfile, time

RESULTS = []


def record(name, ok, required=True, **info):
    RESULTS.append({"check": name, "ok": bool(ok), "required": required, **info})
    print(json.dumps(RESULTS[-1], ensure_ascii=True), flush=True)


def check_console_unicode():
    # Our CLI will print Turkish text; does the default console encoding take it?
    try:
        sys.stdout.write("console unicode: \u015f\u0131\u011f\u00fc\u00e7\u00f6 \u201cquote\u201d\n")
        sys.stdout.flush()
        record("console_unicode", True, required=False, encoding=sys.stdout.encoding)
    except UnicodeEncodeError as e:
        record("console_unicode", False, required=False, encoding=sys.stdout.encoding, error=str(e)[:80])


def check_csv():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "t.csv")
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["ba\u015fl\u0131k", "a"])
        w.writerow(["\u00e7ok\nsat\u0131r", 'virg\u00fcl, "t\u0131rnak"'])
        f.flush(); os.fsync(f.fileno())
    with open(p, "a", encoding="utf-8-sig", newline="") as f:
        csv.writer(f, delimiter=";").writerow(["\u0131\u015f\u0131k", "\u015feker"])
    raw = open(p, "rb").read()
    rows = list(csv.reader(open(p, encoding="utf-8-sig", newline=""), delimiter=";"))
    ok = raw.count(b"\xef\xbb\xbf") == 1 and rows == [
        ["ba\u015fl\u0131k", "a"], ["\u00e7ok\nsat\u0131r", 'virg\u00fcl, "t\u0131rnak"'], ["\u0131\u015f\u0131k", "\u015feker"]]
    record("csv_utf8sig_append_multiline", ok, boms=raw.count(b"\xef\xbb\xbf"), crlf=raw.count(b"\r\n"))


def check_sqlite():
    d = tempfile.mkdtemp()
    con = sqlite3.connect(os.path.join(d, "s.sqlite"))
    mode = con.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    con.execute("create table t(k text primary key)"); con.execute("insert into t values('x')"); con.commit()
    record("sqlite_wal", mode == "wal", mode=mode, sqlite=sqlite3.sqlite_version)
    con.close()


def check_signals():
    loop = asyncio.new_event_loop()
    try:
        loop.add_signal_handler(signal.SIGINT, lambda: None)
        loop.remove_signal_handler(signal.SIGINT)
        via = "loop.add_signal_handler"
    except (NotImplementedError, RuntimeError):
        via = "signal.signal fallback"
    finally:
        loop.close()
    hit = []
    old = signal.signal(signal.SIGINT, lambda s, f: hit.append(s))
    signal.raise_signal(signal.SIGINT)
    signal.signal(signal.SIGINT, old)
    record("signal_handling", bool(hit), via=via, has_sigterm=hasattr(signal, "SIGTERM"))


async def check_scrapling():
    from scrapling.fetchers import FetcherSession, AsyncStealthySession

    async with FetcherSession(impersonate="chrome", stealthy_headers=True, retries=2, timeout=30) as h:
        t = time.perf_counter()
        r = await h.get("https://books.toscrape.com/")
        links = r.css("article.product_pod h3 a::attr(href)").getall()
        d = await h.get(r.urljoin(links[0]))
        title = d.css("div.product_main h1::text").get()
        price = d.css("p.price_color::text").re_first(r"([0-9.,]+)")
        record("http_static", r.status == 200 and len(links) == 20 and title == "A Light in the Attic" and price == "51.77",
               secs=round(time.perf_counter() - t, 2))
        cf = await h.get("https://www.scrapingcourse.com/cloudflare-challenge")
        record("http_cloudflare_detected", cf.status == 403 and cf.headers.get("cf-mitigated") == "challenge",
               required=False, status=cf.status)

    block = {"image", "media", "font"}
    blocked = []

    async def setup(page):
        async def handler(route):
            if route.request.resource_type in block:
                blocked.append(route.request.resource_type); await route.abort()
            else:
                await route.fallback()
        await page.route("**/*", handler)

    async def scroll(page):
        prev = -1
        for _ in range(20):
            n = await page.locator(".quote").count()
            if n == prev:
                break
            prev = n
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(1200)

    async with AsyncStealthySession(headless=True, max_pages=2, block_ads=True, retries=1, timeout=90000) as s:
        t = time.perf_counter()
        r = await s.fetch("https://quotes.toscrape.com/js/", wait_selector=".quote")
        record("browser_js", r.status == 200 and len(r.css(".quote")) == 10, secs=round(time.perf_counter() - t, 2))
        t = time.perf_counter()
        r = await s.fetch("https://quotes.toscrape.com/scroll", wait_selector=".quote", page_action=scroll, page_setup=setup)
        record("browser_infinite_scroll_route_block", r.status == 200 and len(r.css(".quote")) == 100,
               items=len(r.css(".quote")), secs=round(time.perf_counter() - t, 2))
        r = await s.fetch("https://books.toscrape.com/", page_setup=setup)
        record("browser_resource_block", r.status == 200 and "image" in blocked, blocked=sorted(set(blocked)))
        t = time.perf_counter()
        r = await s.fetch("https://www.scrapingcourse.com/cloudflare-challenge", solve_cloudflare=True)
        record("browser_cloudflare_solve", r.status == 200, required=False, status=r.status,
               secs=round(time.perf_counter() - t, 1))
        if r.status == 200:
            t = time.perf_counter()
            r2 = await s.fetch("https://www.scrapingcourse.com/cloudflare-challenge")
            record("browser_cloudflare_reuse", r2.status == 200, required=False, secs=round(time.perf_counter() - t, 1))

    # recycle: a second session after closing the first must work (memory mitigation in the design)
    async with AsyncStealthySession(headless=True, retries=1) as s:
        r = await s.fetch("https://books.toscrape.com/")
        record("browser_recycle_reopen", r.status == 200)


def main():
    print(json.dumps({"platform": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0]}))
    check_console_unicode()
    check_csv()
    check_sqlite()
    check_signals()
    try:
        asyncio.run(check_scrapling())
    except Exception as e:
        record("scrapling_unexpected_error", False, error=f"{type(e).__name__}: {str(e)[:200]}")
    failed = [r["check"] for r in RESULTS if r["required"] and not r["ok"]]
    print("SUMMARY", json.dumps({"failed_required": failed, "total": len(RESULTS)}))
    if os.environ.get("GITHUB_ACTIONS"):
        # job logs need admin rights to read via API; check-run annotations are public on a public repo
        compact = [{k: v for k, v in r.items() if k != "required"} for r in RESULTS]
        print("::notice title=platform-check " + platform.system() + "::" + json.dumps(compact, ensure_ascii=True), flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
