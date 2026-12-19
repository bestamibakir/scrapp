import asyncio
import csv

import pytest

from scraper.config import load_settings
from scraper.engines import create_engine
from scraper.runner import RunOptions, Runner, SchemaChangedError, StateExistsError
from scraper.state import StateStore
from conftest import local_job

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
