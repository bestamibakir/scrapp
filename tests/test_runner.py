import asyncio
import csv
import json
import logging

import pytest

from scraper.config import ConfigError, load_settings
from scraper.engines import create_engine
from scraper.runner import RunOptions, Runner, SchemaChangedError, StateExistsError
from scraper.state import StateStore
from conftest import _HTML, _page, _product, local_job

EXPECTED = {"Ürün 1", "Ürün 2", "Ürün 3", "Ürün 4", "Gizli"}   # robots kapalıyken /private/x de taranır


def make_runner(job, tmp_path, engine_factory=None, settings=None, **opts):
    opts = RunOptions(state_dir=tmp_path / "state", log_dir=tmp_path / "logs", **opts)
    return Runner(job, settings or load_settings({}), opts, engine_factory=engine_factory)


def run(job, tmp_path, **opts):
    return asyncio.run(make_runner(job, tmp_path, **opts).run())


def csv_rows(tmp_path):
    rows = []
    for p in sorted((tmp_path / "output").glob("*.csv")):
        with open(p, encoding="utf-8-sig", newline="") as f:
            rows += list(csv.DictReader(f, delimiter=";"))
    return rows


def test_full_run_writes_expected_rows(local_site, tmp_path):
    local_site.routes["/p/5"] = local_site.routes["/p/4"]   # /p/5 da "Ürün 4" → dedup ile atlanır
    res = run(local_job(local_site, tmp_path), tmp_path)
    rows = csv_rows(tmp_path)
    assert {r["title"] for r in rows} == EXPECTED and len(rows) == 5
    assert rows[0].keys() == {"category", "title", "price", "tags", "_url", "_scraped_at"} and rows[0]["category"] == "Kitaplar"
    assert {r["price"] for r in rows} >= {"1234.51", "1234.52", "1234.53", "1234.54"} and rows[0]["tags"] == "a | b"
    assert res.summary["items"]["duplicate"] == 1
    assert res.summary["pages"] == {"ok": 8, "failed": 0, "skipped": {}}   # site dışı link kuyruğa girseydi failed olurdu
    assert list((tmp_path / "output").glob("local_*_summary.json"))

def test_fragment_variant_fetched_once(local_site, tmp_path):
    run(local_job(local_site, tmp_path), tmp_path); assert local_site.hits["/p/2"] == 1

def test_state_exists_requires_resume_or_fresh(local_site, tmp_path):
    run(local_job(local_site, tmp_path), tmp_path)
    with pytest.raises(StateExistsError): run(local_job(local_site, tmp_path), tmp_path)

def test_max_pages_then_resume_completes_without_duplicates(local_site, tmp_path):
    job = local_job(local_site, tmp_path)
    run(job, tmp_path, max_pages=2); assert len(csv_rows(tmp_path)) == 1
    run(job, tmp_path, resume=True); rows = csv_rows(tmp_path)
    assert {r["title"] for r in rows} >= EXPECTED and len(rows) == len({r["title"] for r in rows})
    assert sum(1 for p in (tmp_path / "output").glob("*.csv")) == 1

def test_crash_between_flush_and_commit_loses_and_duplicates_nothing(local_site, tmp_path, monkeypatch):
    job = local_job(local_site, tmp_path); real = StateStore.complete_many; n = {"c": 0}
    def crashing(self, items):
        n["c"] += 1
        if n["c"] == 3: raise RuntimeError("crash")
        return real(self, items)
    monkeypatch.setattr(StateStore, "complete_many", crashing)
    with pytest.raises(RuntimeError): run(job, tmp_path)
    monkeypatch.setattr(StateStore, "complete_many", real)
    run(job, tmp_path, resume=True); titles = [r["title"] for r in csv_rows(tmp_path)]
    assert set(titles) >= EXPECTED and len(titles) == len(set(titles))

def test_resume_after_torn_last_line(local_site, tmp_path):
    job = local_job(local_site, tmp_path); run(job, tmp_path, max_pages=3)
    csv_path = next((tmp_path / "output").glob("*.csv"))
    with open(csv_path, "ab") as f: f.write(b"Kesik;sat")
    run(job, tmp_path, resume=True); assert "Kesik" not in csv_path.read_text(encoding="utf-8-sig")

def test_fresh_keeps_old_csv(local_site, tmp_path):
    job = local_job(local_site, tmp_path); run(job, tmp_path); run(job, tmp_path, fresh=True)
    assert sorted(p.name for p in (tmp_path / "output").glob("*.csv")) == ["local.csv", "local_2.csv"]

def test_resume_rejects_changed_columns(local_site, tmp_path):
    run(local_job(local_site, tmp_path), tmp_path, max_pages=1)
    with pytest.raises(SchemaChangedError): run(local_job(local_site, tmp_path, **{"pages.detail.items.fields.yeni": {"css": "h1::text"}}), tmp_path, resume=True)

def test_dry_run_writes_nothing(local_site, tmp_path, capsys):
    run(local_job(local_site, tmp_path), tmp_path, dry_run=True)
    assert not (tmp_path / "state").exists() and not (tmp_path / "output").exists() and not (tmp_path / "logs").exists()
    assert "Ürün 1" in capsys.readouterr().out and sum(local_site.hits.values()) == 3

def test_depth_limit(local_site, tmp_path):
    run(local_job(local_site, tmp_path, max_depth=0), tmp_path)
    assert local_site.hits["/p/1"] == 0 and local_site.hits["/page/2"] == 1

def test_concurrent_workers_fetch_each_page_once(local_site, tmp_path):
    local_site.routes["/p/5"] = local_site.routes["/p/4"]
    res = run(local_job(local_site, tmp_path, concurrency=4), tmp_path)
    titles = [r["title"] for r in csv_rows(tmp_path)]
    assert set(titles) == EXPECTED and len(titles) == 5 and res.summary["pages"]["ok"] == 8
    assert all(n == 1 for n in local_site.hits.values())

def test_request_stop_finishes_in_flight_and_is_resumable(local_site, tmp_path):
    job, names = local_job(local_site, tmp_path), []
    def factory(name):
        names.append(name); eng = create_engine(name, job, []); real = eng.fetch
        async def fetch(req):
            if req.url.endswith("/p/1"): runner.request_stop()
            return await real(req)
        eng.fetch = fetch
        return eng
    runner = make_runner(job, tmp_path, engine_factory=factory)
    res = asyncio.run(runner.run())
    assert res.interrupted and names == ["http"] and [r["title"] for r in csv_rows(tmp_path)] == ["Ürün 1"]
    assert not run(job, tmp_path, resume=True).interrupted and {r["title"] for r in csv_rows(tmp_path)} >= EXPECTED


@pytest.mark.parametrize("conc", [1, 4])
def test_batched_flush_drains_everything(local_site, tmp_path, conc):
    local_site.routes["/p/5"] = local_site.routes["/p/4"]
    job = local_job(local_site, tmp_path, concurrency=conc, **{"output.flush_rows": 50, "output.flush_seconds": 1000})
    res = run(job, tmp_path); titles = [r["title"] for r in csv_rows(tmp_path)]
    assert set(titles) == EXPECTED and len(titles) == 5 and res.summary["pages"]["ok"] == 8
    s = StateStore(tmp_path / "state" / "local.sqlite"); counts = s.counts(); s.close()
    assert set(counts) == {"done"}

def test_batched_crash_mid_batch_then_resume(local_site, tmp_path, monkeypatch):
    job = local_job(local_site, tmp_path, concurrency=4, **{"output.flush_rows": 2, "output.flush_seconds": 1000})
    real = StateStore.complete_many; n = {"c": 0}
    def crashing(self, items):
        n["c"] += 1
        if n["c"] == 2: raise RuntimeError("crash")
        return real(self, items)
    monkeypatch.setattr(StateStore, "complete_many", crashing)
    with pytest.raises(RuntimeError): run(job, tmp_path)
    monkeypatch.setattr(StateStore, "complete_many", real)
    run(job, tmp_path, resume=True); titles = [r["title"] for r in csv_rows(tmp_path)]
    assert set(titles) >= EXPECTED and len(titles) == len(set(titles))

def test_refused_run_never_calls_proxy_provider(local_site, tmp_path, monkeypatch):
    run(local_job(local_site, tmp_path), tmp_path); calls = []
    monkeypatch.setattr("scraper.proxy._fetch_text", lambda url: calls.append(url) or "")
    settings = load_settings({"PROXIES_DATACENTER": "api:http://127.0.0.1:9/list"})
    with pytest.raises(StateExistsError): run(local_job(local_site, tmp_path, **{"proxy.pool": "datacenter"}), tmp_path, settings=settings)
    assert calls == []


def test_resume_retries_failed_pages_but_not_terminal_ones(local_site, tmp_path):
    local_site.fail_counts["/page/2"] = 99; local_site.routes["/p/1"] = (401, _HTML, _page("<h1>giriş</h1>"))
    job = local_job(local_site, tmp_path)
    assert run(job, tmp_path).summary["pages"]["failed"] == 2 and local_site.hits["/p/4"] == 0   # /page/2 + /p/1
    local_site.fail_counts.clear()
    res = run(job, tmp_path, resume=True)
    assert local_site.hits["/page/2"] == 4 and local_site.hits["/p/4"] == 1 and local_site.hits["/p/1"] == 1
    assert "Ürün 4" in {r["title"] for r in csv_rows(tmp_path)} and res.summary["pages"]["failed"] == 1   # the 404 /p/5

@pytest.mark.parametrize("env", [{}, {"PROXIES_RESIDENTAIL": "http://p1:1"}, {"PROXIES_RESIDENTIAL": "api:http://127.0.0.1:9/list"}])
def test_empty_proxy_pool_is_a_config_error_and_leaves_no_state(local_site, tmp_path, monkeypatch, env):
    monkeypatch.setattr("scraper.proxy._fetch_text", lambda url: "")   # the provider answers with nothing
    job = local_job(local_site, tmp_path, **{"proxy.pool": "residential"})
    with pytest.raises(ConfigError, match="PROXIES_RESIDENTIAL"): run(job, tmp_path, settings=load_settings(env))
    assert not (tmp_path / "state").exists()
    run(local_job(local_site, tmp_path), tmp_path)   # the next run is not refused with StateExistsError

def test_csv_paths_are_relative_and_resume_follows_the_output_dir(local_site, tmp_path):
    run(local_job(local_site, tmp_path), tmp_path, max_pages=2)
    s = StateStore(tmp_path / "state" / "local.sqlite"); stored = json.loads(s.get_run("csv_paths")); s.close()
    assert stored == ["local.csv"]
    (tmp_path / "output").rename(tmp_path / "moved")   # e.g. state/ and output/ carried from Docker to a local run
    run(local_job(local_site, tmp_path, **{"output.dir": str(tmp_path / "moved")}), tmp_path, resume=True)
    assert [p.name for p in (tmp_path / "moved").glob("*.csv")] == ["local.csv"]
    with open(tmp_path / "moved" / "local.csv", encoding="utf-8-sig", newline="") as f:
        titles = [r["title"] for r in csv.DictReader(f, delimiter=";")]
    assert set(titles) >= EXPECTED and len(titles) == len(set(titles))

def test_resume_accepts_absolute_csv_paths_of_older_runs(local_site, tmp_path):
    job = local_job(local_site, tmp_path); run(job, tmp_path, max_pages=2)
    s = StateStore(tmp_path / "state" / "local.sqlite")
    s.set_run("csv_paths", json.dumps([str((tmp_path / "output" / "local.csv").resolve())])); s.close()
    run(job, tmp_path, resume=True); titles = [r["title"] for r in csv_rows(tmp_path)]
    assert set(titles) >= EXPECTED and len(titles) == len(set(titles)) and len(list((tmp_path / "output").glob("*.csv"))) == 1


def test_regex_alternation_without_group_match_does_not_crash(local_site, tmp_path):
    job = local_job(local_site, tmp_path, **{"pages.detail.items.fields.price": {"css": "p.price::text", "regex": r"([0-9.,]+) TL|Tükendi"}})
    local_site.routes["/p/2"] = (200, _HTML, _page('<div class="product"><h1>Ürün 2</h1><p class="price">Tükendi</p></div>'))
    run(job, tmp_path); rows = {r["title"]: r["price"] for r in csv_rows(tmp_path)}
    assert rows["Ürün 2"] == "" and rows["Ürün 1"] == "1.234,51"

def test_allowed_host_check_is_case_insensitive(local_site, tmp_path):
    r = make_runner(local_job(local_site, tmp_path, allowed_domains=["Example.COM"]), tmp_path)
    assert r._allowed("http://SHOP.example.com/x") and r._allowed("http://example.com/") and not r._allowed("http://other.com/")


def test_run_closes_log_files_on_both_loggers(local_site, tmp_path):
    run(local_job(local_site, tmp_path), tmp_path)
    assert not [h for n in ("scraper", "scrapling") for h in logging.getLogger(n).handlers if isinstance(h, logging.FileHandler)]
