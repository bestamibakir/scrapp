import json

from scraper.metrics import Metrics, render_table


def test_summary_and_percentiles(tmp_path):
    m = Metrics("j"); [m.page_time(t) for t in (1, 2, 3, 4, 10)]; m.count("pages_ok", 5); m.status(200); m.status(403); m.skip("robots")
    s = m.summary([{"proxy": "http://***:***@h:1", "uses": 4, "errors": 1, "error_rate": 0.25}])
    assert s["page_time_s"] == {"avg": 4.0, "p50": 3, "p95": 10} and s["statuses"] == {"200": 1, "403": 1} and s["pages"]["skipped"] == {"robots": 1}
    m.write_json(tmp_path / "s.json", s); assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["job"] == "j"
    t = render_table(s); assert "Özet" in t and "Başarılı sayfa" in t and "%25" in t


def test_empty_run_and_keys():
    s = Metrics("j").summary([])
    assert s["page_time_s"] == {"avg": 0, "p50": 0, "p95": 0} and s["pages"] == {"ok": 0, "failed": 0, "skipped": {}}
    assert all(k in s for k in ("blocked", "captcha", "cloudflare", "escalations", "retries")) and s["items"]["duplicate"] == 0
    assert "Proxy hata oranı: -" in render_table(s)


def test_table_shows_statuses_retries_and_escalations():
    m = Metrics("j"); m.status(200); m.status(200); m.status(503); m.count("retries", 3); m.count("escalations")
    t = render_table(m.summary([]))
    assert "Durum kodları: 200: 2, 503: 1" in t and "Yeniden deneme / motor yükseltme: 3 / 1" in t
