from pathlib import Path

import pytest
import yaml

from scraper.config import ConfigError, JobConfig, load_job, load_settings


def load_dict(d):
    return JobConfig.model_validate(d)


def base_job():
    return {
        "name": "t",
        "start_urls": ["http://127.0.0.1/"],
        "start_page": "listing",
        "pages": {
            "listing": {"follow": [{"css": "a::attr(href)", "page": "detail"}]},
            "detail": {"items": {"fields": {"title": {"css": "h1::text"}}}},
        },
        "output": {"dedup_key": ["title"]},
    }


def set_path(d, path, value):
    keys = path.split(".")
    for k in keys[:-1]:
        d = d[int(k)] if k.isdigit() else d.setdefault(k, {})
    last = keys[-1]
    if last.isdigit():
        d[int(last)] = value
    else:
        d[last] = value


def test_example_job_loads():
    job = load_job(Path("jobs/example_job.yaml"))
    assert job.name == "books"
    assert job.columns() == ["category", "title", "price", "stock", "tags", "description", "_url", "_scraped_at"]
    assert job.effective_engine("listing") == "auto"
    assert job.domains() == ["books.toscrape.com"]


def test_playwright_alias_and_auto_browser_for_scroll():
    d = base_job(); d["engine"] = "playwright"
    assert load_dict(d).effective_engine("listing") == "browser"
    d = base_job(); set_path(d, "pages.listing.pagination", {"type": "infinite_scroll", "item_selector": ".q"})
    assert load_dict(d).effective_engine("listing") == "browser"


def test_columns_have_no_duplicates():
    d = base_job()
    c = {"category": {"css": "h1::text"}}
    set_path(d, "pages.listing.follow", [{"css": "a", "page": "detail", "carry": c}, {"css": "b", "page": "detail", "carry": c}])
    set_path(d, "pages.detail.items.fields.category", {"css": "h2::text"})
    assert load_dict(d).columns() == ["category", "title", "_url", "_scraped_at"]


def test_pagination_max_alias():
    d = base_job(); set_path(d, "pages.listing.pagination", {"type": "query_param", "max": 100})
    assert load_dict(d).pages["listing"].pagination.max_pages == 100


@pytest.mark.parametrize("patch, needle", [
    ({"start_page": "nope"}, "start_page"),
    ({"pages.listing.follow.0.page": "nope"}, "follow"),
    ({"pages.detail.items.selector": {"css": ".card"}, "output.dedup_key": []}, "dedup_key"),
    ({"output.dedup_key": ["nope"]}, "dedup_key"),
    ({"output.dedup_key": [], "output.include_meta": False}, "include_meta"),
    ({"engine": "http", "pages.listing.pagination": {"type": "infinite_scroll", "item_selector": ".q"}}, "infinite_scroll"),
    ({"engine": "scrapy"}, "'scrapy' motoru henüz uygulanmadı; arayüz: src/scraper/engines/base.py"),
    ({"pages.listing.engine": "crawl4ai"}, "'crawl4ai' motoru henüz uygulanmadı"),
    ({"detect.captcha_solver": "manual"}, "'manual' CAPTCHA çözücü henüz uygulanmadı; arayüz: src/scraper/detect.py"),
    ({"name": "Kötü Ad"}, "name"),
    ({"pages.detail.items.fields.title": {"css": "h1", "xpath": "//h1"}}, "css"),
    ({"max_dept": 3}, "max_dept"),
    ({"per_domain_concurrency": 0}, "per_domain_concurrency"),
    ({"browser.max_tabs": 0}, "browser.max_tabs"),
    ({"concurrency": 0}, "concurrency"),
    ({"timeout": 0}, "timeout"),
    ({"rate_limit.min_delay": -1}, "rate_limit.min_delay"),
    ({"pages.listing.pagination": {"type": "infinite_scroll", "item_selector": ".q", "max_scrolls": 0}}, "max_scrolls"),
])
def test_invalid_job_reports_readable_error(tmp_path, patch, needle):
    d = base_job()
    for k, v in patch.items(): set_path(d, k, v)
    p = tmp_path / "j.yaml"; p.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ConfigError) as e: load_job(p)
    assert needle in str(e.value)


def test_yaml_with_bom_and_turkish_loads(tmp_path):
    d = base_job(); set_path(d, "pages.detail.items.fields", {"başlık": {"css": "h1::text"}}); d["output"]["dedup_key"] = ["başlık"]
    p = tmp_path / "j.yaml"; p.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8-sig")
    assert "başlık" in load_job(p).columns()


def test_load_settings_reads_proxy_pools():
    s = load_settings({"PROXIES_DATACENTER": "http://a:1", "LOG_FORMAT": "json"})
    assert s.proxies == {"datacenter": "http://a:1"} and s.log_format == "json"


def test_job_file_not_utf8_is_config_error(tmp_path):
    p = tmp_path / "j.yaml"; p.write_bytes(yaml.safe_dump(base_job()).replace("title", "başlık").encode("cp1254"))
    with pytest.raises(ConfigError, match="UTF-8"): load_job(p)


def test_bad_regex_is_config_error(tmp_path):
    d = base_job(); set_path(d, "pages.detail.items.fields.title", {"css": "h1::text", "regex": "([0-9"})
    p = tmp_path / "j.yaml"; p.write_text(yaml.safe_dump(d), encoding="utf-8")
    with pytest.raises(ConfigError, match="pages.detail.items.fields.title.regex"): load_job(p)


def test_domains_are_lowercase():
    d = base_job(); d["start_urls"] = ["http://Shop.Example.COM/"]
    assert load_dict(d).domains() == ["shop.example.com"]
    d["allowed_domains"] = ["Example.COM"]; assert load_dict(d).domains() == ["example.com"]


def test_bad_settings_are_config_errors():
    with pytest.raises(ConfigError, match="PROXY_API_REFRESH|proxy_api_refresh"): load_settings({"PROXY_API_REFRESH": "0"})
