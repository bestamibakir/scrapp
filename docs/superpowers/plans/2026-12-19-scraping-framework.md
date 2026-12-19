# Genel Amaçlı Scraping Çatısı — Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Yeni bir site için yalnız YAML yazılıp `scraper run jobs/x.yaml` ile çalıştırılan, çökmeye dayanıklı CSV çıktılı,
Scrapling motorlu, self-hosted bir scraping çatısı.

**Architecture:** Scrapling yalnız motor (HTTP: `FetcherSession`, tarayıcı: `AsyncStealthySession`); tarama döngüsü,
kuyruk ve resume bizim SQLite `StateStore`'umuzda. Runner worker'ları: limiter → proxy seçimi → motor → engel tespiti →
(yeniden deneme planı | çıkarım + takip + sayfalama) → dedup → CSV (flush+fsync) → state commit.

**Tech Stack:** Python 3.12, `scrapling[fetchers]==0.5.4`, Pydantic v2, PyYAML, python-dotenv, protego, w3lib, stdlib
`sqlite3`/`csv`/`argparse`/`asyncio`, pytest, Docker, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-19-scraping-framework-design.md` (bölüm numaraları aşağıda "§" ile anılır).
Her görevde spec'in ilgili bölümünü de oku; bu plan kararları ve testleri verir, spec gerekçeyi.

## Global Constraints

- `requires-python = ">=3.12"`; bağımlılıklar tam olarak: `scrapling[fetchers]==0.5.4`, `pydantic>=2.7,<3`, `pyyaml>=6`, `python-dotenv>=1`; dev: `pytest>=8`. Başka bağımlılık ekleme (`protego`, `w3lib`, `curl_cffi` Scrapling ile gelir). `pytest-asyncio` yok: async testler `asyncio.run(...)` kullanır.
- Scrapling'den yalnız açık API: `from scrapling.fetchers import FetcherSession, AsyncStealthySession, ProxyRotator`, `from scrapling.parser import Selector`, yanıt üzerinde `status`, `url`, `headers`, `body`, `html_content`, `css`, `xpath`, `urljoin`, oturumda `context`. Alt çizgili hiçbir alana dokunma.
- Scrapling'in `disable_resources` parametresini **hiç kullanma** (§14: CSS'i engelleyip sonsuz kaydırmayı bozuyor).
- Proxy kullanıcı adı/şifresi log, CSV, özet ve hata mesajına asla düşmez: her yerde `scraper.log.mask_secret`.
- Metin dosyaları açıkça `encoding=` ile açılır; CSV `newline=""`; yollar `pathlib`. Windows/macOS/Linux aynı davranır.
- Kullanıcıya görünen CLI mesajları, özet tablo ve README **Türkçe**; kod, tanımlayıcılar ve yorumlar İngilizce.
- Varsayılan nezaket: `rate_limit.min_delay: 1.0`, `jitter: 0.5`, `per_domain_concurrency: 2`, `concurrency: 4`.
- Sabitler: tarayıcıda Cloudflare çözümlü fetch için Scrapling `timeout=90_000` ms, Runner toplam sınırı 180 sn; `browser.recycle_after` varsayılan 150; `browser.block_resources` varsayılan `[image, media, font]`.
- Testler ağsız çalışır (yalnız `127.0.0.1`'de yerel sunucu). Tarayıcı isteyen testler `@pytest.mark.browser`, internet isteyenler `@pytest.mark.network`; varsayılan `pytest` ikisini de atlar.
- Komutlar proje kökünden: yerelde `.venv/bin/python -m pytest`, CI'da `python -m pytest`.
- Her görev sonunda commit + `git push` (CI her push'ta Windows/Linux/macOS testlerini koşar; push'tan sonra CI'nın yeşil olduğunu kontrol et). Commit mesajları şu satırla biter: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Garip linkler** (`#frag`, `javascript:`, `mailto:`, `tel:`, `//host/p`, boşluklu `href`): takip edilmemeli ya da doğru mutlak URL'ye çevrilmeli; fragment'lı varyant ayrı sayfa sayılmamalı → Görev 10 `test_follow_links_resolves_and_filters`, Görev 13 `test_fragment_variant_fetched_once`.
2. **`expect` tanımlı bir sayfanın 404/410 dönmesi**: yeniden denemeleri yakmadan hemen `failed (http_404)` olmalı → Görev 9 `test_404_is_gone_not_blocked`, Görev 14 `test_404_fails_fast_without_retry`.
3. **Windows Notepad ile BOM'lu ve Türkçe karakterli YAML**: sorunsuz yüklenmeli → Görev 1 `test_yaml_with_bom_and_turkish_loads`.
4. **Negatif sayılar ve hücre içinde ayraç/tırnak/yeni satır**: formül kaçışı `-5`, `-1.234,50` gibi sayıları bozmamalı, `;`/`"`/`\n` içeren değerler CSV'de bozulmadan geri okunmalı → Görev 4 `test_format_value_rules`, `test_values_with_delimiter_quotes_newlines_roundtrip`.
5. **Türkçe eski kodlamalı sayfalar** (`charset=windows-1254`): çıkarılan metin doğru Türkçe olmalı → Görev 8 `test_http_decodes_windows_1254`.

---

## Dosya Haritası

| Dosya | Sorumluluk | Görev |
|---|---|---|
| `pyproject.toml`, `.gitignore`, `src/scraper/__init__.py` | paket, `scraper` konsol komutu, pytest ayarları | 1 |
| `src/scraper/config.py` | Pydantic görev şeması, `load_job`, `Settings`, `load_settings` | 1 |
| `src/scraper/log.py` | maskeleme, text/JSON log, Windows konsolu | 2 |
| `src/scraper/extract.py` | alan çıkarımı, temizlik, tip dönüşümü, öğeler, carry | 3 |
| `src/scraper/exporters/{base,csv_exporter,console}.py` | biçimleme, dedup anahtarı, CSV yazma/rotasyon/kurtarma, dry-run tablosu | 4 |
| `src/scraper/state.py` | SQLite frontier, dedup, run anahtarları | 5 |
| `src/scraper/proxy.py` | proxy kaynakları, ProxyManager, health check | 6 |
| `src/scraper/limiter.py` | alan adı hız limiti, Retry-After, robots.txt | 7 |
| `src/scraper/engines/{base,http,__init__,scrapy_engine,crawl4ai_engine}.py`, `tests/conftest.py` | motor arayüzü, HTTP motoru, iskeletler, yerel test sitesi | 8 |
| `src/scraper/detect.py` | engel/CAPTCHA/Cloudflare tespiti, yeniden deneme planı, CaptchaSolver | 9 |
| `src/scraper/paginate.py` | takip linkleri, sonraki sayfa, sayfa aksiyonları | 10 |
| `src/scraper/engines/browser.py` | tarayıcı motoru, çerez kavanozu, kaynak engelleme, yenileme | 11 |
| `src/scraper/metrics.py` | sayaçlar, özet, tablo, JSON | 12 |
| `src/scraper/runner.py` | tarama döngüsü, commit sırası, modlar, dayanıklılık, sinyaller | 13, 14 |
| `src/scraper/cli.py`, `src/scraper/__main__.py` | argparse, çıkış kodları, mesajlar | 15 |
| `jobs/*.yaml`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `README.md`, `.github/workflows/ci.yml`, `tests/smoke/check_csv.py` | örnekler, dağıtım, belge, CI | 1, 16 |

---

### Task 1: Proje iskeleti, CI ve görev şeması

**Files:**
- Create: `.gitignore`, `pyproject.toml`, `src/scraper/__init__.py`, `src/scraper/config.py`, `jobs/example_job.yaml`, `.github/workflows/ci.yml`, `tests/test_config.py`
- Commit ayrıca: mevcut `project.md`, `docs/superpowers/specs/…-design.md`, `docs/superpowers/plans/…-framework.md`

**Interfaces:**
- Produces (`scraper.config`):
  - Modeller (§7'deki YAML anahtarları ve varsayılanlarıyla birebir): `SelectorRule(css: str|None, xpath: str|None)` (tam biri), `FieldRule(css, xpath, regex, many=False, clean=["strip","collapse_ws"], type: Literal["str","int","float","bool"]="str", decimal: Literal[",","."]=".", default: Any=None, required=False)`, `ItemsRule(selector: SelectorRule|None=None, fields: dict[str, FieldRule])`, `FollowRule(css, xpath, page: str, carry: dict[str, FieldRule]={})`, `Pagination(type: Literal["next_link","query_param","infinite_scroll"], css, xpath, max_pages=50, param="page", start=1, step=1, stop_when_empty=True, item_selector: str|None=None, max_scrolls=30, wait_ms=1000)`, `ScrollAction(times=1, wait_ms=1000)`, `Action(scroll: ScrollAction|None, click: str|None, wait_for: str|None, wait_ms: int|None)` (tam biri), `PageRule(engine: Literal["auto","http","browser","playwright"]|None=None, expect: SelectorRule|None=None, items: ItemsRule|None=None, follow: list[FollowRule]=[], pagination: Pagination|None=None, actions: list[Action]=[])`, `RateLimit`, `RetryConfig(max_attempts=4, backoff_base=1.0, backoff_max=60.0)`, `HealthCheck`, `ProxyConfig`, `BrowserConfig(... solve_cloudflare: Literal["auto","always","never"]="auto")`, `DetectConfig(... captcha_solver: Literal["none","manual"]="none")`, `OutputConfig`, `JobConfig`.
  - `JobConfig.columns() -> list[str]`: sayfalar YAML sırasıyla; her sayfada önce `items.fields` adları, sonra `follow[*].carry` adları; ilk görülme sırası, tekrarsız; `output.include_meta` ise sona `_url`, `_scraped_at`.
  - `JobConfig.effective_engine(page: str) -> Literal["auto","http","browser"]`: sayfa `engine` > görev `engine`; `playwright` → `browser`; `auto` iken sayfada `actions` veya `pagination.type == "infinite_scroll"` varsa `browser`.
  - `JobConfig.domains() -> list[str]`: `allowed_domains` boşsa `start_urls`'in host'ları.
  - `JobConfig.schema_hash() -> str`: `sha256(json.dumps({"columns", "dedup_key", "delimiter", "encoding"}, sort_keys=True))` hex.
  - `class ConfigError(Exception)`; `load_job(path: Path) -> JobConfig` (dosyayı `utf-8-sig` ile okur).
  - `Settings(proxies: dict[str, str], proxy_api_refresh: float=600, log_level: str="INFO", log_format: Literal["text","json"]="text")`; `load_settings(env: Mapping[str, str] | None = None) -> Settings` (`env` None ise `.env`'yi `load_dotenv(override=False)` ile yükleyip `os.environ` okur; `proxies` anahtarları `datacenter|isp|residential`, `PROXIES_<POOL>` değişkenlerinden).

- [ ] **Step 1: Git deposunu ve iskeleti kur**

```bash
cd /Volumes/KINGSTON/ws-ss
git init -b main
git remote add origin https://github.com/bestamibakir/scrapp.git
```
`.gitignore`: `.venv/ __pycache__/ *.egg-info/ .pytest_cache/ output/ state/ logs/ .env`.
`pyproject.toml`: setuptools, `src` düzeni, `[project.scripts] scraper = "scraper.cli:main"`, `[project.optional-dependencies] dev = ["pytest>=8"]`, ve:
```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-m 'not browser and not network'"
markers = ["browser: needs Chromium (scrapling install)", "network: needs internet"]
```
Kurulum: `.venv/bin/python -m pip install -e ".[dev]"` → hatasız biter.

- [ ] **Step 2: `tests/test_config.py` içine başarısız testleri yaz**

Testler için yerel bir `base_job()` sözlüğü (geçerli asgari görev) ve `set_path(d, "a.b.0.c", value)` yardımcısı test dosyasında tanımlanır.
```python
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

@pytest.mark.parametrize("patch, needle", [
    ({"start_page": "nope"}, "start_page"),
    ({"pages.listing.follow.0.page": "nope"}, "follow"),
    ({"pages.detail.items.selector": {"css": ".card"}, "output.dedup_key": []}, "dedup_key"),
    ({"output.dedup_key": ["nope"]}, "dedup_key"),
    ({"output.dedup_key": [], "output.include_meta": False}, "include_meta"),
    ({"engine": "http", "pages.listing.pagination": {"type": "infinite_scroll", "item_selector": ".q"}}, "infinite_scroll"),
    ({"engine": "scrapy"}, "henüz uygulanmadı"),
    ({"detect.captcha_solver": "manual"}, "henüz uygulanmadı"),
    ({"name": "Kötü Ad"}, "name"),
    ({"pages.detail.items.fields.title": {"css": "h1", "xpath": "//h1"}}, "css"),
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
```

- [ ] **Step 3: Testlerin başarısız olduğunu gör**

Run: `.venv/bin/python -m pytest tests/test_config.py -v`
Expected: FAIL (`ModuleNotFoundError: scraper.config` veya eksik `jobs/example_job.yaml`)

- [ ] **Step 4: `config.py` ve `jobs/example_job.yaml`'ı yaz**

- Doğrulama kuralları §7 "Doğrulama" paragrafı + şunlar: `name` deseni `^[a-z0-9_-]+$`; `FieldRule`'da `css` ve `xpath` birlikte olamaz, `css|xpath|regex`'ten en az biri; `dedup_key`'deki her ad `columns()` içinde olmalı; `dedup_key` boşsa `include_meta` true olmalı (anahtar `_url`); `engine` veya sayfa `engine`'i `scrapy|crawl4ai` ise ve `captcha_solver: manual` ise mesajlar Görev 15'teki metinlerle aynı. `effective_engine == "http"` olan sayfada `actions` veya `infinite_scroll` → hata. `Pagination`: `next_link` için `css|xpath`, `infinite_scroll` için `item_selector` zorunlu.
- `ConfigError` mesajı: ilk satır `Görev dosyası geçersiz: {path}`, sonra her hata için `  - {loc noktalı}: {msg}`.
- `jobs/example_job.yaml`: §7'deki örnek, şu farklarla: `output.dedup_key: []` (anahtar `_url`; kitap başlıkları tekrar edebilir), `output.filename: "{job}_{date}.csv"`.

- [ ] **Step 5: Testlerin geçtiğini gör**

Run: `.venv/bin/python -m pytest tests/test_config.py -v`
Expected: PASS (13 test)

- [ ] **Step 6: CI iş akışını yaz**

`.github/workflows/ci.yml`: `on: [push, pull_request, workflow_dispatch]`; iş `test`: matris `os: [ubuntu-latest, windows-latest, macos-latest]`, `actions/checkout@v5`, `actions/setup-python@v6` (3.12), `pip install -e ".[dev]"`, `python -m pytest`. (Docker ve smoke işleri Görev 16'da eklenir.)

- [ ] **Step 7: Commit ve push**

```bash
git add .gitignore pyproject.toml src tests jobs .github project.md docs
git commit -m "feat: project skeleton, job schema validation and CI"
git push -u origin main
```
Expected: GitHub Actions `test` işi üç işletim sisteminde yeşil.

---

### Task 2: Loglama, maskeleme ve Windows konsolu

**Files:**
- Create: `src/scraper/log.py`, `tests/test_log.py`

**Interfaces:**
- Produces: `mask_secret(text: str) -> str` (`scheme://user:pass@` → `scheme://***:***@`); `configure_console() -> None` (`sys.stdout`/`sys.stderr` `reconfigure(encoding="utf-8", errors="replace")`, `reconfigure` yoksa dokunmaz); `setup_logging(level: str, fmt: Literal["text","json"], log_file: Path | None) -> logging.Logger` (logger adı `"scraper"`, konsol + isteğe bağlı dosya `encoding="utf-8"`, tüm kayıtlara maskeleme filtresi; JSON satırı: `ts, level, msg` + varsa `extra`'dan `job, url, engine, proxy, attempt`).

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_mask_secret():
    assert mask_secret("http://user:pa:ss@1.2.3.4:8000") == "http://***:***@1.2.3.4:8000"
    assert mask_secret("socks5://u:p@h:1 ve http://x:y@z") == "socks5://***:***@h:1 ve http://***:***@z"
    assert mask_secret("http://1.2.3.4:8000/a?b=c") == "http://1.2.3.4:8000/a?b=c"

def test_json_log_masks_proxy(tmp_path):
    log = setup_logging("INFO", "json", tmp_path / "l.log")
    log.info("fetch http://u:p@h:1 failed", extra={"proxy": "http://u:p@h:1", "url": "https://e.com", "attempt": 2})
    for h in log.handlers: h.flush()
    line = json.loads((tmp_path / "l.log").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert line["proxy"] == "http://***:***@h:1" and "u:p" not in line["msg"] and line["attempt"] == 2

def test_configure_console_survives_cp1252(monkeypatch):
    raw = io.BytesIO(); monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    configure_console(); print("şığ"); sys.stdout.flush()
    assert raw.getvalue().decode("utf-8").replace("\r\n", "\n") == "şığ\n"
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_log.py -v` → FAIL (import hatası)
- [ ] **Step 3: `log.py`'yi yaz** — maskeleme regex'i: `([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@` → `\1***:***@`.
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_log.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git add src/scraper/log.py tests/test_log.py && git commit -m "feat: logging with secret masking and UTF-8 console" && git push`

---

### Task 3: Alan çıkarımı

**Files:**
- Create: `src/scraper/extract.py`, `tests/test_extract.py`

**Interfaces:**
- Consumes: `FieldRule`, `ItemsRule`, `SelectorRule` (Görev 1).
- Produces:
  - `@dataclass FieldValue(value: Any, ok: bool)` — `ok=False`: `default` kullanıldı.
  - `clean_text(value: str, ops: list[str]) -> str`; `cast_value(value: str, type_: str, decimal: str) -> Any` (başarısızsa `ValueError`).
  - `extract_field(node: Selector, rule: FieldRule) -> FieldValue`
  - `@dataclass ItemsResult(rows: list[dict[str, Any]], skipped_required: int, defaults_used: int)`
  - `extract_items(node: Selector, items: ItemsRule, carry: dict[str, Any], url: str, scraped_at: str) -> ItemsResult` — her satır: `carry` ∪ alanlar (aynı adda alan kazanır) + `_url`, `_scraped_at`.
  - `extract_carry(node: Selector, rules: dict[str, FieldRule]) -> dict[str, Any]`

Kurallar (spec §7 "Alan kuralları" + kararlar):
- `css`/`xpath` → `getall()` (öğe HTML'i veya `::text`/`::attr()`/XPath string); `regex` seçiciyle birlikteyse her seçilen metne, yalnızsa `node.html_content`'e uygulanır; stdlib `re.search`, grup varsa 1. grup, yoksa tüm eşleşme. `many=False` → ilk değer.
- `clean` sırayla uygulanır, `clean` boş değilse sonda her zaman `strip`. `strip_html`: etiketler boşlukla değiştirilir + `html.unescape`; `collapse_ws`: `\s+` → tek boşluk.
- `float`/`int`: boşluk ve NBSP silinir, binlik ayraç (`decimal`'ın tersi) silinir, `decimal` → `.`; `int` kesirli olamaz. `bool`: (küçük harf) `true,1,yes,y,evet,e,var` → True; `false,0,no,n,hayır,hayir,yok` → False; aksi `ValueError`.
- Değer yok/boş veya dönüşüm hatası → `FieldValue(rule.default, False)`; `many=True` ve hiç değer yok → `default` (None ise `[]`).
- `required=True` alan `ok=False` ise öğe atlanır (`skipped_required += 1`).

- [ ] **Step 1: Başarısız testleri yaz**

```python
HTML = """<html><body><h1> Ürün  1 </h1><p class="price">1.234,50 TL</p><p id="d">Satır<br>iki <b>kalın</b> &amp; ince</p>
<ul class="t"><li>a</li><li>b</li></ul><div class="card"><span class="n">A</span></div><div class="card"><span class="n">B</span><i>x</i></div></body></html>"""
N = Selector(content=HTML, url="https://e.com/x")
def v(**kw): return extract_field(N, FieldRule(**kw))

def test_css_text_default_clean(): assert v(css="h1::text") == FieldValue("Ürün 1", True)
def test_regex_on_selected_text_comma_decimal(): assert v(css="p.price::text", regex=r"([0-9.,]+)", type="float", decimal=",").value == 1234.5
def test_regex_only_on_raw_html(): assert v(regex=r'class="price">([^<]+)').value == "1.234,50 TL"
def test_strip_html(): assert v(css="#d", clean=["strip_html", "collapse_ws"]).value == "Satır iki kalın & ince"
def test_many(): assert v(css="ul.t li::text", many=True).value == ["a", "b"]
def test_xpath_string(): assert v(xpath="normalize-space(//h1)").value == "Ürün 1"
def test_missing_uses_default(): assert v(css=".nope::text", default="yok") == FieldValue("yok", False)
def test_bad_cast_uses_default(): assert v(css="h1::text", type="int", default=0) == FieldValue(0, False)
@pytest.mark.parametrize("raw,exp", [("Evet", True), ("yok", False), ("1", True)])
def test_bool_cast(raw, exp): assert cast_value(raw, "bool", ".") is exp

def test_items_selector_carry_and_meta():
    items = ItemsRule(selector=SelectorRule(css=".card"), fields={"n": FieldRule(css=".n::text"), "i": FieldRule(css="i::text", required=True)})
    r = extract_items(N, items, carry={"cat": "K", "n": "ezilir"}, url="https://e.com/x", scraped_at="T")
    assert r.rows == [{"cat": "K", "n": "B", "i": "x", "_url": "https://e.com/x", "_scraped_at": "T"}]
    assert r.skipped_required == 1
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_extract.py -v` → FAIL
- [ ] **Step 3: `extract.py`'yi yaz** (yukarıdaki kurallar)
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_extract.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: field extraction, cleaning and casting"` (+ `git push`)

---

### Task 4: Çıktı — biçimleme, CSV, konsol, kurtarma

**Files:**
- Create: `src/scraper/exporters/__init__.py`, `src/scraper/exporters/base.py`, `src/scraper/exporters/csv_exporter.py`, `src/scraper/exporters/console.py`, `tests/test_csv_exporter.py`

**Interfaces:**
- Consumes: `OutputConfig` (Görev 1).
- Produces:
  - `base.py`: `class Exporter(ABC)` — `paths: list[Path]`; `open(resume: bool) -> None`; `write(rows: list[dict[str, str]]) -> None` (biçimlenmiş satırlar); `has_buffered() -> bool`; `flush_due() -> bool`; `flush() -> None`; `close() -> None`. Fonksiyonlar: `format_value(value: Any, cfg: OutputConfig) -> str`, `format_row(row: dict[str, Any], columns: list[str], cfg: OutputConfig) -> dict[str, str]` (yalnız `columns`, eksik → `""`), `row_key(formatted: dict[str, str], dedup_key: list[str]) -> str` (`dedup_key` boşsa `formatted["_url"]`, değilse değerler `"\x1f"` ile birleşik). **Dedup anahtarı her zaman biçimlenmiş (CSV'deki) değerlerden hesaplanır** — kurtarmada CSV'den okunan değerlerle aynı çıksın diye.
  - `csv_exporter.py`: `resolve_new_path(cfg: OutputConfig, job: str, now: datetime) -> Path` (`{job}`, `{date}`=`YYYY-MM-DD`, `{time}`=`HHMMSS`; dosya varsa `_2`, `_3`… gövdeye eklenir); `class CsvExporter(Exporter)` — `__init__(cfg, columns: list[str], job: str, paths: list[Path] | None = None, clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] = datetime.now)`; `recover_csv(paths: list[Path], columns: list[str], cfg: OutputConfig) -> set[str]`.
  - `console.py`: `class ConsoleExporter(Exporter)` — `__init__(columns: list[str], stream: TextIO | None = None)`; `flush()` tabloyu basar (başlık + satırlar, hücre en çok 40 karakter, `…` ile kısaltılır); `paths == []`.

Kurallar:
- `format_value`: `None` → `""`; `list` → `join_sep` ile birleşik (öğeler `format_value`'dan) veya `list_mode: json` → `json.dumps(ensure_ascii=False)`; `dict` → her zaman JSON; `bool` → `"true"/"false"`; sayılar `str()`; `escape_formulas` açıkken `= + - @ \t \r` ile başlayan ve `re.fullmatch(r"[+-]?\d+([.,]\d+)*", s)` olmayan metne `'` öneki.
- CSV: `csv.writer(delimiter=cfg.delimiter, quoting=QUOTE_MINIMAL|QUOTE_ALL)`, satır sonu `\r\n` (csv varsayılanı), `newline=""`, `encoding=cfg.encoding`. Başlık yalnız boş dosyaya.
- Parça adları: ilk dosya `resolve_new_path` sonucu, sonrakiler gövdeye `_part002`, `_part003`… eklenir; her parça kendi başlığıyla.
- `flush_due()`: tampondaki satır sayısı `>= flush_rows` veya son flush'tan bu yana `>= flush_seconds` (ve tampon boş değil). `flush()`: satırları yaz, `f.flush()`, `os.fsync(f.fileno())`.
- `open(resume=True)`: `paths`'in sonuncusuna ekler (başlık yazmaz). `open(resume=False)`: yeni yol.
- `recover_csv`: son dosyada son tam kaydın sonrasını keser (yarım satır veya tırnak içinde biten çok satırlı alan); tüm parçaları okuyup `row_key` kümesini döndürür.

- [ ] **Step 1: Başarısız testleri yaz**

```python
COLS = ["title", "tags", "_url"]
def mk(tmp_path, **kw): return OutputConfig(**({"dir": str(tmp_path), "filename": "{job}.csv"} | kw))
def rows(*titles): return [format_row({"title": t, "tags": ["a", "b"], "_url": f"u/{t}"}, COLS, OutputConfig()) for t in titles]

def test_format_value_rules():
    c = OutputConfig()
    assert format_value(None, c) == "" and format_value(["a", "b"], c) == "a | b"
    assert format_value(["a", "b"], OutputConfig(list_mode="json")) == '["a", "b"]'
    assert format_value({"k": "ş"}, c) == '{"k": "ş"}' and format_value(True, c) == "true"
    assert format_value("=HYPERLINK(1)", c) == "'=HYPERLINK(1)" and format_value("+90 532 000", c) == "'+90 532 000"
    assert format_value("-5", c) == "-5" and format_value("-1.234,50", c) == "-1.234,50"

def test_new_file_header_bom_turkish(tmp_path):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(resume=False); e.write(rows("Işık")); e.flush(); e.close()
    raw = (tmp_path / "j.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbftitle;tags;_url\r\n") and raw.count(b"\xef\xbb\xbf") == 1
    assert "Işık;a | b;u/Işık" in raw.decode("utf-8-sig")

def test_values_with_delimiter_quotes_newlines_roundtrip(tmp_path):
    tricky = format_row({"title": 'a;b "c"\nd', "tags": [], "_url": "u"}, COLS, OutputConfig())
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write([tricky]); e.flush(); e.close()
    back = list(csv.DictReader((tmp_path / "j.csv").open(encoding="utf-8-sig", newline=""), delimiter=";"))
    assert back == [tricky]

def test_resume_appends_without_header_or_second_bom(tmp_path):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write(rows("A")); e.flush(); e.close()
    e2 = CsvExporter(mk(tmp_path), COLS, "j", paths=e.paths); e2.open(resume=True); e2.write(rows("B")); e2.flush(); e2.close()
    raw = (tmp_path / "j.csv").read_bytes(); assert raw.count(b"title;") == 1 and raw.count(b"\xef\xbb\xbf") == 1

def test_flush_due_by_rows_and_seconds(tmp_path, monkeypatch):
    calls = []; monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd))
    t = [0.0]; e = CsvExporter(mk(tmp_path, flush_rows=2, flush_seconds=5), COLS, "j", clock=lambda: t[0]); e.open(False)
    e.write(rows("A")); assert not e.flush_due()
    t[0] = 5.0; assert e.flush_due(); e.flush(); assert len(calls) == 1
    e.write(rows("B", "C")); assert e.flush_due()

def test_rotation_creates_part_files(tmp_path):
    e = CsvExporter(mk(tmp_path, rotate_rows=2), COLS, "j"); e.open(False); e.write(rows("A", "B", "C", "D", "E")); e.flush(); e.close()
    assert [p.name for p in e.paths] == ["j.csv", "j_part002.csv", "j_part003.csv"]
    assert all(p.read_text(encoding="utf-8-sig").startswith("title;") for p in e.paths)

@pytest.mark.parametrize("tail", [b"Yar;ar", b'"yar\r\nim'])
def test_recover_truncates_partial_tail(tmp_path, tail):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write(rows("A", "B")); e.flush(); e.close()
    with open(e.paths[0], "ab") as f: f.write(tail)
    assert recover_csv(e.paths, COLS, mk(tmp_path, dedup_key=["title"])) == {"A", "B"}
    assert e.paths[0].read_bytes().endswith(b"u/B\r\n")

def test_resolve_new_path_suffix_on_conflict(tmp_path):
    (tmp_path / "j_2026-12-19.csv").write_text("x", encoding="utf-8")
    assert resolve_new_path(mk(tmp_path, filename="{job}_{date}.csv"), "j", datetime(2026, 12, 19)).name == "j_2026-12-19_2.csv"

def test_row_key(): r = rows("A")[0]; assert row_key(r, []) == "u/A" and row_key(r, ["title", "tags"]) == "A\x1fa | b"

def test_console_exporter_prints_table():
    s = io.StringIO(); e = ConsoleExporter(COLS, s); e.open(False); e.write(rows("A" * 60)); e.flush()
    assert "title" in s.getvalue() and "A" * 39 + "…" in s.getvalue()
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_csv_exporter.py -v` → FAIL
- [ ] **Step 3: `exporters/` modüllerini yaz** (yukarıdaki kurallar)
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_csv_exporter.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: CSV exporter with safe flush, rotation and crash recovery"` (+ `git push`)

---

### Task 5: SQLite state

**Files:**
- Create: `src/scraper/state.py`, `tests/test_state.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) NewRequest(url: str, page: str, depth: int, meta: dict[str, Any] = {})`
  - `@dataclass RequestRow(fp: str, url: str, page: str, depth: int, engine: str | None, attempts: int, meta: dict[str, Any])`
  - `@dataclass Completion(fp: str, children: list[NewRequest], item_keys: list[str])`
  - `fingerprint(url: str, page: str) -> str` — `sha1(w3lib.url.canonicalize_url(url, keep_fragments=False) + "|" + page)` hex.
  - `class StateStore(path: Path | str)` (`":memory:"` geçerli) — `add(reqs) -> int` (INSERT OR IGNORE, eklenen sayısı); `claim_next(now: float) -> RequestRow | None` (`pending` ve `next_try_at <= now`, sıra `next_try_at, rowid`; `in_progress` yapar); `next_wakeup() -> float | None`; `complete_many(items: list[Completion]) -> None` (tek transaction: çocuklar + `seen_items` + `done`); `reschedule(fp, attempts: int, next_try_at: float, engine: str | None, meta: dict, error: str) -> None`; `finish(fp, status: Literal["failed","skipped"], reason: str) -> None`; `reset_in_progress() -> int`; `has_seen(key) -> bool`; `merge_seen(keys: Iterable[str]) -> None`; `is_idle() -> bool` (pending ve in_progress yok); `counts() -> dict[str, int]`; `get_run(key) -> str | None`; `set_run(key, value: str) -> None`; `close()`.
  - Tablolar §9'daki gibi, `status` ayrıca `skipped` alır; `seen_items(key TEXT PRIMARY KEY NOT NULL)` (NOT NULL şart: SQLite metin PK'de NULL'a izin verir); `counts()` yalnız sıfırdan büyük durumları döner. `journal_mode=WAL`, `synchronous=NORMAL` (süreç çökmesine dayanıklı; güç kesintisi kapsam dışı). Zaman damgaları duvar saati (`time.time()`), çünkü yeniden başlatmalar arası taşınır. Run anahtarları: `schema_hash`, `csv_paths` (JSON liste), `started_at`.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_fingerprint_canonicalizes():
    assert fingerprint("https://e.com/p?b=2&a=1#x", "detail") == fingerprint("https://e.com/p?a=1&b=2", "detail")
    assert fingerprint("https://e.com/p", "detail") != fingerprint("https://e.com/p", "listing")

def test_add_claim_order_and_duplicates(tmp_path):
    s = StateStore(tmp_path / "s.sqlite")
    assert s.add([NewRequest("https://e.com/1", "d", 0), NewRequest("https://e.com/2", "d", 0), NewRequest("https://e.com/1#f", "d", 0)]) == 2
    assert s.claim_next(time.time()).url == "https://e.com/1"
    assert s.claim_next(time.time()).url == "https://e.com/2" and s.claim_next(time.time()) is None and not s.is_idle()

def test_complete_many_is_atomic(tmp_path, monkeypatch):
    s = StateStore(tmp_path / "s.sqlite"); s.add([NewRequest("https://e.com/1", "d", 0)]); r = s.claim_next(time.time())
    bad = Completion(r.fp, [NewRequest("https://e.com/c", "d", 1)], ["k1", None])  # None anahtar → sqlite hatası
    with pytest.raises(Exception): s.complete_many([bad])
    assert not s.has_seen("k1") and s.counts().get("pending", 0) == 0 and s.counts()["in_progress"] == 1
    s.complete_many([Completion(r.fp, [NewRequest("https://e.com/c", "d", 1)], ["k1"])])
    assert s.has_seen("k1") and s.counts() == {"done": 1, "pending": 1}

def test_reschedule_and_next_wakeup(tmp_path):
    s = StateStore(tmp_path / "s.sqlite"); s.add([NewRequest("https://e.com/1", "d", 0)]); r = s.claim_next(100.0)
    s.reschedule(r.fp, 1, 150.0, "browser", {"solve_cf": True}, "status:403")
    assert s.claim_next(120.0) is None and s.next_wakeup() == 150.0
    r2 = s.claim_next(150.0); assert (r2.attempts, r2.engine, r2.meta) == (1, "browser", {"solve_cf": True})

def test_reset_in_progress_and_run_kv_survive_reopen(tmp_path):
    p = tmp_path / "s.sqlite"; s = StateStore(p); s.add([NewRequest("https://e.com/1", "d", 0)]); s.claim_next(time.time())
    s.set_run("schema_hash", "h"); s.close()
    s = StateStore(p); assert s.reset_in_progress() == 1 and s.get_run("schema_hash") == "h"
    assert s._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"  # test-only access
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_state.py -v` → FAIL
- [ ] **Step 3: `state.py`'yi yaz** (bağlantı alanı adı `_conn`; event loop içinden senkron çağrılır — yorum: `# shortcut: sync sqlite on the event loop; move to a thread if pages/s gets high`)
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_state.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: SQLite state store with atomic page completion"` (+ `git push`)

---

### Task 6: Proxy yöneticisi

**Files:**
- Create: `src/scraper/proxy.py`, `tests/test_proxy.py`

**Interfaces:**
- Consumes: `ProxyConfig`, `Settings` (Görev 1), `mask_secret` (Görev 2).
- Produces:
  - `@dataclass ProxyEntry(url: str, kind: Literal["static","gateway"], failures: int = 0, cooldown_until: float = 0.0, blacklisted: bool = False, uses: int = 0, errors: int = 0)`
  - `parse_sources(raw: str, base_dir: Path, fetch_text: Callable[[str], str] | None = None) -> list[ProxyEntry]` — virgülle ayrılmış öğeler; önek yok → statik; `file:<yol>` (base_dir'e göre, boş satır ve `#` yorum atlanır) → statik; `api:<url>` → `fetch_text(url)` satır listesi veya JSON dizi → statik; `gateway:<url>` → gateway. `fetch_text` None ise `urllib.request` ile 10 sn timeout.
  - `Outcome = Literal["ok", "blocked", "timeout", "proxy_error"]`
  - `class ProxyManager(entries, rotation, cooldown: float, max_failures: int, clock=time.monotonic, sleep=asyncio.sleep, rng: random.Random | None = None)` — `has_proxies: bool`; `async pick(domain: str) -> str | None`; `report(proxy: str, outcome: Outcome) -> None`; `update(entries) -> None` (aynı URL'nin sayaçlarını korur); `async health_check(probe: Callable[[str], Awaitable[bool]], concurrency: int = 8) -> None`; `browser_pool() -> list[str]` (`{session}` → `init`); `stats() -> list[dict]` (`{"proxy": maskeli, "uses", "errors", "error_rate"}`); `warnings() -> list[str]`.
  - `build_proxy_manager(cfg: ProxyConfig, settings: Settings, base_dir: Path) -> ProxyManager` (`pool: none` → boş yönetici).
  - `async http_probe(proxy: str, url: str, timeout: float = 10) -> bool` (`FetcherSession` ile GET, durum 200–399 → True, istisna → False).

Kurallar (§8, §9 ProxyManager):
- Statik: `round_robin` (son verilenden sonraki uygun giriş) / `random` uygunlar arasından; `sticky` alan adı başına sabit (yeni alan adına round-robin sırasındaki sonraki uygun giriş), o proxy soğuyana kadar. Başarısızlık (`blocked|timeout|proxy_error`): `failures += 1`, `cooldown_until = now + cooldown * 2**(failures-1)`, `failures >= max_failures` → kara liste. `ok` → `failures = 0`.
- Gateway `{session}`'sız: her zaman verilir; `blocked|timeout` onu soğutmaz; `proxy_error` statik gibi soğutur. `sticky` seçiliyse `warnings()` Türkçe uyarı döner.
- Gateway `{session}`'lı: `sticky` → alan adı başına bir kimlik (8 hex, `rng.getrandbits(32)`), başarısızlıkta kimlik atılır; `round_robin|random` → her `pick`'te yeni kimlik. `proxy_error` gateway'i soğutur.
- `report` verilen URL'yi (kimlik yerleştirilmiş hali) kendi kaydına eşler.
- Hepsi soğumada/kara listede → en erken açılacak olanı `sleep` ile bekler (kara listeliler beklenmez; hepsi kara listedeyse `RuntimeError("Tüm proxy'ler kara listede")`).
- `health_check`: başarısız → soğuma; başarılı → `failures=0`, kara liste kalkar.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def mgr(entries, **kw):   # str → statik giriş; ProxyEntry olduğu gibi
    t = [0.0]; es = [e if isinstance(e, ProxyEntry) else ProxyEntry(e, "static") for e in entries]
    m = ProxyManager(es, kw.pop("rotation", "round_robin"), kw.pop("cooldown", 60), kw.pop("max_failures", 3),
                     clock=lambda: t[0], rng=random.Random(0), **kw)
    return m, t
GW = lambda url: ProxyEntry(url, "gateway")
def pick(m, d="a.com"): return asyncio.run(m.pick(d))

def test_parse_sources_mixed(tmp_path):
    (tmp_path / "p.txt").write_text("http://2.2.2.2:80\n\n# yorum\nhttp://3.3.3.3:80\n", encoding="utf-8")
    es = parse_sources("http://u:p@1.1.1.1:80, file:p.txt, gateway:http://u-{session}:p@g:7", tmp_path)
    assert [(e.url, e.kind) for e in es] == [("http://u:p@1.1.1.1:80", "static"), ("http://2.2.2.2:80", "static"),
                                             ("http://3.3.3.3:80", "static"), ("http://u-{session}:p@g:7", "gateway")]
@pytest.mark.parametrize("body", ["http://a:1\nhttp://b:2\n", '["http://a:1", "http://b:2"]'])
def test_parse_api_source(tmp_path, body): assert [e.url for e in parse_sources("api:https://x", tmp_path, lambda u: body)] == ["http://a:1", "http://b:2"]

def test_round_robin_skips_cooled_and_cooldown_doubles_then_blacklists():
    m, t = mgr(["http://p1:1", "http://p2:1"])
    assert pick(m) == "http://p1:1"; m.report("http://p1:1", "blocked")
    assert pick(m) == "http://p2:1" and pick(m) == "http://p2:1"
    t[0] = 60; assert pick(m) == "http://p1:1"; m.report("http://p1:1", "timeout")   # 2. hata → 120 sn
    t[0] = 179; assert pick(m) == "http://p2:1"; t[0] = 180; m.report("http://p1:1", "proxy_error")  # 3. hata → kara liste
    t[0] = 10_000; assert {pick(m) for _ in range(4)} == {"http://p2:1"}

def test_success_resets_failures():
    m, t = mgr(["http://p1:1"]); m.report("http://p1:1", "blocked"); t[0] = 60; m.report("http://p1:1", "ok"); m.report("http://p1:1", "blocked")
    assert m._entries[0].cooldown_until == 120  # 60 + 60*2**0

def test_sticky_pins_per_domain():
    m, t = mgr(["http://p1:1", "http://p2:1"], rotation="sticky")
    a, b = pick(m, "a.com"), pick(m, "b.com"); assert a != b and pick(m, "a.com") == a
    m.report(a, "blocked"); assert pick(m, "a.com") != a

def test_gateway_without_session():
    m, t = mgr([GW("http://g:7")])
    m.report(pick(m), "blocked"); assert pick(m) == "http://g:7"
    m.report("http://g:7", "proxy_error"); assert m._entries[0].cooldown_until == 60
    assert mgr([GW("http://g:7")], rotation="sticky")[0].warnings()

def test_gateway_session_ids():
    m, _ = mgr([GW("http://u-{session}:p@g:7")], rotation="sticky")
    a = pick(m, "a.com"); assert "{session}" not in a and pick(m, "a.com") == a
    m.report(a, "blocked"); assert pick(m, "a.com") != a
    m2, _ = mgr([GW("http://u-{session}:p@g:7")]); assert pick(m2) != pick(m2)

def test_all_cooling_waits_until_earliest():
    slept = []
    async def sleep(s): slept.append(s); t[0] += s
    m, t = mgr(["http://p1:1"], sleep=sleep)
    m.report("http://p1:1", "blocked"); assert pick(m) == "http://p1:1" and slept == [60]

def test_no_proxies_returns_none(): assert pick(mgr([])[0]) is None

def test_health_check_and_stats_masked():
    m, _ = mgr(["http://u:p@p1:1", "http://p2:1"], max_failures=1); m.report("http://u:p@p1:1", "blocked")
    async def probe(u): return "p1" in u
    asyncio.run(m.health_check(probe))
    assert not m._entries[0].blacklisted and m._entries[1].cooldown_until > 0
    assert m.stats()[0]["proxy"] == "http://***:***@p1:1"
```
(`_entries` testlerde doğrudan okunur: `ProxyManager`'ın giriş listesi alanının adı budur.)

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_proxy.py -v` → FAIL
- [ ] **Step 3: `proxy.py`'yi yaz**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_proxy.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: proxy manager with static and gateway pools"` (+ `git push`)

---

### Task 7: Alan adı hız limiti, Retry-After ve robots.txt

**Files:**
- Create: `src/scraper/limiter.py`, `tests/test_limiter.py`

**Interfaces:**
- Produces:
  - `class DomainLimiter(min_delay: float, jitter: float, per_domain_concurrency: int, clock=time.monotonic, sleep=asyncio.sleep, rng: random.Random | None = None)` — `slot(domain) -> AsyncContextManager[None]` (semafor + bekleme; `sleep` yalnız bekleme > 0 ise çağrılır; bekleme = önceki isteğin başlangıcından itibaren `max(0, min_delay_eff * factor + uniform(-jitter, jitter))`, ayrıca varsa duraklatma bitişi); `penalize(domain, retry_after: float | None = None)` (`factor = min(factor*2, 16)`; `retry_after` → `now + retry_after`'a kadar duraklat); `reward(domain)` (`factor = max(1, factor/2)`); `set_min_delay(domain, seconds)` (alan adının `min_delay`'i en az bu); `factor(domain) -> float`.
  - `parse_retry_after(value: str | None, now: datetime | None = None) -> float | None` (saniye veya HTTP tarihi; geçersiz → None).
  - `class RobotsCache(fetch: Callable[[str], Awaitable[tuple[int, str]]], user_agent: str = "*")` — `async allowed(url) -> bool` (`scheme://host/robots.txt` alan adı başına bir kez; 200 → `protego.Protego.parse`; diğer durum veya istisna → hepsine izin + uyarı logu); `crawl_delay(domain) -> float | None`.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def lim(**kw):
    t = [0.0]; slept = []
    async def sleep(s): slept.append(round(s, 3)); t[0] += s
    return DomainLimiter(kw.get("min_delay", 1.0), kw.get("jitter", 0), kw.get("conc", 2), clock=lambda: t[0], sleep=sleep, rng=random.Random(0)), t, slept
async def hit(l, d):
    async with l.slot(d): pass

def test_min_delay_same_domain_only():
    l, t, slept = lim(); asyncio.run(hit(l, "a")); asyncio.run(hit(l, "b")); asyncio.run(hit(l, "a"))
    assert slept == [1.0]

def test_penalize_caps_at_16_and_reward_halves():
    l, *_ = lim()
    for _ in range(6): l.penalize("a")
    assert l.factor("a") == 16; l.reward("a"); assert l.factor("a") == 8

def test_retry_after_pauses_domain():
    l, t, slept = lim(min_delay=0); l.penalize("a", retry_after=7); asyncio.run(hit(l, "a")); assert slept == [7.0]

def test_crawl_delay_raises_floor():
    l, t, slept = lim(min_delay=0.5); l.set_min_delay("a", 2); asyncio.run(hit(l, "a")); asyncio.run(hit(l, "a")); assert slept == [2.0]

def test_per_domain_concurrency():
    l, *_ = lim(min_delay=0, conc=2); active = []; peak = []
    async def job():
        async with l.slot("a"): active.append(1); peak.append(len(active)); await asyncio.sleep(0.01); active.pop()
    async def main(): await asyncio.gather(*(job() for _ in range(5)))
    asyncio.run(main()); assert max(peak) == 2

def test_parse_retry_after():
    assert parse_retry_after("7") == 7.0 and parse_retry_after("x") is None
    now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    assert parse_retry_after("Sat, 19 Dec 2026 12:00:30 GMT", now) == 30.0

def test_robots_rules_cached_once():
    calls = []
    async def fetch(u): calls.append(u); return 200, "User-agent: *\nDisallow: /private\nCrawl-delay: 2\n"
    rc = RobotsCache(fetch)
    assert asyncio.run(rc.allowed("https://e.com/private/x")) is False and asyncio.run(rc.allowed("https://e.com/ok")) is True
    assert calls == ["https://e.com/robots.txt"] and rc.crawl_delay("e.com") == 2

def test_robots_404_allows_all():
    async def fetch(u): return 404, ""
    assert asyncio.run(RobotsCache(fetch).allowed("https://e.com/private")) is True
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_limiter.py -v` → FAIL
- [ ] **Step 3: `limiter.py`'yi yaz**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_limiter.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: per-domain rate limiter, Retry-After and robots cache"` (+ `git push`)

---

### Task 8: Motor arayüzü, HTTP motoru ve yerel test sitesi

**Files:**
- Create: `src/scraper/engines/__init__.py`, `src/scraper/engines/base.py`, `src/scraper/engines/http.py`, `src/scraper/engines/scrapy_engine.py`, `src/scraper/engines/crawl4ai_engine.py`, `tests/conftest.py`, `tests/test_http_engine.py`

**Interfaces:**
- Consumes: `JobConfig` (Görev 1).
- Produces:
  - `base.py`: `@dataclass FetchRequest(url: str, domain: str, proxy: str | None = None, headers: dict[str, str] = {}, cookies: dict[str, str] = {}, timeout: float = 30.0, page_action: Callable[[Any], Awaitable[None]] | None = None, wait_for: str | None = None, solve_cloudflare: bool = False)`; `@dataclass FetchResult(status: int, url: str, headers: dict[str, str], html: str, elapsed: float, engine: str, response: Any)` (`headers` anahtarları küçük harf; `response` Scrapling yanıtı, seçiciler için); `ErrorKind = Literal["timeout","proxy_error","network"]`; `class FetchError(Exception)` (`.kind: ErrorKind`); `classify_error(exc: BaseException, proxy: str | None) -> ErrorKind` (sınıf adı `Timeout`/`TimeoutError` veya mesajda `timed out` → `timeout`; proxy verilmiş ve mesajda `proxy` / `err_tunnel` → `proxy_error`; aksi `network`); `class Engine(ABC)`: `name: str`, `async start()`, `async fetch(req) -> FetchResult` (ağ hatasında `FetchError`, HTTP durumları istisna değil), `async close()`.
  - `http.py`: `class HttpEngine(Engine)`, `name = "http"`, `__init__(timeout: float)`; `start()` `contextlib.AsyncExitStack` ile `FetcherSession(impersonate="chrome", stealthy_headers=True, retries=1, timeout=timeout)` açar; `fetch` → `session.get(url, proxy=, headers=, cookies=, timeout=)`; `html = response.html_content`.
  - `__init__.py`: `create_engine(name: Literal["http","browser","scrapy","crawl4ai"], job: JobConfig, proxy_pool: list[str]) -> Engine` (`browser` Görev 11'de bağlanır; o zamana kadar `NotImplementedError`); iskeletler `start()`'ta `NotImplementedError("'scrapy' motoru henüz uygulanmadı; arayüz: src/scraper/engines/base.py")` (crawl4ai için aynısı), sınıf docstring'i arayüzün nasıl uygulanacağını anlatır.
  - `tests/conftest.py`: `local_site` fixture'ı → `LocalSite(base: str, hits: Counter[str], fail_counts: dict[str, int], routes: dict[str, tuple[int, dict[str, str], bytes]])`, stdlib `ThreadingHTTPServer` `127.0.0.1:0` üzerinde, thread'de. Varsayılan sayfalar (her HTML gövde ≥ 600 bayta dolgu paragrafıyla tamamlanır):
    - `/`: `<h1 class="cat">Kitaplar</h1>`, `<a class="p">` linkleri `/p/1`, `/p/2`, `/p/2#yorumlar`, `/p/3`, `/private/x`, `http://other.invalid/p/9`; `<li class="next"><a href="/page/2">`.
    - `/page/2`: `<a class="p">` `/p/4`, `/p/5`; next yok.
    - `/p/1`…`/p/4`: `<div class="product"><h1>Ürün {n}</h1><p class="price">1.234,5{n} TL</p><ul class="tags"><li>a</li><li>b</li></ul></div>`; `/p/5`: 404.
    - `/robots.txt`: `User-agent: *\nDisallow: /private\n`; `/private/x`: 200 ürün sayfası, başlık `Gizli` (fiyat `1.000,00 TL`).
    - `/slow?s=N`: N sn bekleyip 200; `/latin`: `Content-Type: text/html; charset=windows-1254`, gövde `"<h1>Işık şeker</h1>"` cp1254 kodlu.
    - `/cf`: 403, `cf-mitigated: challenge`, gövde `<title>Just a moment...</title>` + `challenge-platform`; `/captcha`: 200, `<div class="g-recaptcha">`; `/429`: 429, `Retry-After: 7`.
    - `fail_counts[path] = k` → o yol ilk k istekte 403 döner; `routes` tüm varsayılan sayfalarla önceden doludur (yol → `(durum, başlıklar, gövde)`), testler değiştirebilir/ekleyebilir; `hits` yol (+query) başına sayar.
    - Ayrıca `local_job(site, tmp_path, **patches) -> JobConfig` yardımcı fonksiyonu: `engine: http`, `start_urls: [site.base + "/"]`, `start_page: listing`, `rate_limit: {min_delay: 0, jitter: 0}`, `robots_txt: false`, `retry: {max_attempts: 3, backoff_base: 0, backoff_max: 0}`, `concurrency: 1`, `listing` (follow `a.p::attr(href)` → `detail`, carry `category: {css: "h1.cat::text"}`; pagination next_link `li.next a::attr(href)`), `detail` (`expect: {css: "div.product"}`; alanlar `title: h1::text`, `price: p.price::text` + regex `([0-9.,]+)` + float + `decimal: ","`, `tags: ul.tags li::text many`), `output: {dir: tmp_path/"output", filename: "{job}.csv", dedup_key: [title], flush_rows: 1}`; `patches` noktalı yollarla uygulanır.

- [ ] **Step 1: Başarısız testleri yaz**

```python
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
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_http_engine.py -v` → FAIL
- [ ] **Step 3: `engines/` ve `tests/conftest.py`'yi yaz** (`test_http_decodes_windows_1254` geçmezse: `Content-Type` charset'iyle `response.body`'yi çöz)
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_http_engine.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: engine interface, HTTP engine and local test site"` (+ `git push`)

---

### Task 9: Engel tespiti, yeniden deneme planı, CaptchaSolver

**Files:**
- Create: `src/scraper/detect.py`, `tests/test_detect.py`

**Interfaces:**
- Consumes: `FetchResult` (Görev 8), `DetectConfig`, `RetryConfig`, `SelectorRule` (Görev 1).
- Produces:
  - `CAPTCHA_MARKERS = ["cf-chl", "challenge-platform", "cf-turnstile", "Just a moment...", "g-recaptcha", "h-captcha", "px-captcha", "datadome", "Attention Required"]`
  - `@dataclass(frozen=True) Verdict(blocked: bool, captcha: bool, cloudflare: bool, gone: bool, reason: str)`
  - `detect(result: FetchResult, cfg: DetectConfig, expect: SelectorRule | None) -> Verdict` — sıra: durum 404/410 → `gone` (`reason="http_404"`/`"http_410"`, engel değil); Cloudflare = durum 403/503 **ve** (`cf-mitigated: challenge` veya gövdede `challenge-platform` ya da `Just a moment`) → blocked+captcha+cloudflare; `CAPTCHA_MARKERS`'tan biri → blocked+captcha (`reason="marker:<m>"`); durum `block_statuses`'ta → blocked (`"status:<n>"`); `cfg.markers`'tan biri → blocked, captcha değil (karar: kullanıcı imzaları "engel" sayılır, proxy değişimiyle denenir); gövde `< min_body_bytes` (UTF-8 bayt) → `"short_body"`; `expect` eşleşmiyor → `"expect_missing"`; aksi temiz (`reason="ok"`).
  - `Failure = Literal["blocked","cloudflare","captcha","timeout","proxy_error","network"]`
  - `@dataclass(frozen=True) RetryPlan(give_up: bool, delay: float, change_proxy: bool, use_engine: str, solve_cloudflare: bool, call_solver: bool)`
  - `plan_retry(attempts_made: int, failure: Failure, engine: Literal["http","browser"], page_engine: Literal["auto","http","browser"], has_proxies: bool, retry: RetryConfig, solve_mode: Literal["auto","always","never"], rng: random.Random) -> RetryPlan`
  - `@dataclass SolveResult(solved: bool, cookies: list[dict] = [], notes: str = "")`; `class CaptchaSolver(ABC)`: `async solve(page_url: str, html: str, engine_ctx: dict[str, Any]) -> SolveResult`; `class NoneSolver(CaptchaSolver)` (her zaman `solved=False`, `notes="çözücü yok"`); `create_solver(name: str) -> CaptchaSolver` (`"none"` → `NoneSolver`).

`plan_retry` kuralları (§9 Escalation + kararlar):
- `attempts_made >= retry.max_attempts` → `give_up=True` (diğer alanlar önemsiz).
- `delay = rng.uniform(0, min(backoff_max, backoff_base * 2**(attempts_made-1)))` (tam jitter).
- `timeout|network|proxy_error` → `change_proxy=True`, motor aynı.
- `cloudflare`: `engine == "http"` ve `page_engine == "auto"` → `use_engine="browser"` (proxy değişimi bir JS challenge'ı geçmez, hemen yükselt); zaten tarayıcıdaysa `change_proxy=True`.
- `captcha` (Cloudflare değil) → `call_solver=True`.
- `blocked`: proxy varsa ilk denemede (`attempts_made == 1`) yalnız `change_proxy=True`; sonrakinde ve `page_engine == "auto"` + `engine == "http"` ise ayrıca `use_engine="browser"`. Proxy yoksa `auto`+`http` ilk denemede yükseltir.
- `page_engine == "http"` hiçbir zaman yükseltmez.
- `solve_cloudflare`: `never` → False; `always` → `use_engine == "browser"` ise True; `auto` → `failure == "cloudflare"` ve `use_engine == "browser"` ise True.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def res(status=200, html="<html>" + "x" * 600 + "<div class='product'></div></html>", headers=None):
    return FetchResult(status, "https://e.com/", headers or {}, html, 0.1, "http", Selector(content=html, url="https://e.com/"))
C = DetectConfig()
def test_cloudflare_challenge():
    v = detect(res(403, "<title>Just a moment...</title>" + "x" * 600, {"cf-mitigated": "challenge"}), C, None)
    assert (v.blocked, v.captcha, v.cloudflare) == (True, True, True)
def test_solved_200_with_cf_header_is_clean(): assert not detect(res(headers={"cf-mitigated": "challenge"}), C, None).blocked
def test_block_status(): assert detect(res(429), C, None).reason == "status:429"
def test_captcha_marker(): v = detect(res(html="<div class='g-recaptcha'></div>" + "x" * 600), C, None); assert v.captcha and not v.cloudflare
def test_user_marker_is_block_not_captcha():
    v = detect(res(html="Erişim engellendi" + "x" * 600), DetectConfig(markers=["Erişim engellendi"]), None); assert v.blocked and not v.captcha
def test_short_body(): assert detect(res(html="<html></html>"), C, None).reason == "short_body"
def test_expect_missing(): assert detect(res(), C, SelectorRule(css="div.nope")).reason == "expect_missing"
def test_404_is_gone_not_blocked(): v = detect(res(404), C, SelectorRule(css="div.product")); assert v.gone and not v.blocked and v.reason == "http_404"

R = RetryConfig(max_attempts=4, backoff_base=1, backoff_max=60)
def plan(n, f, eng="http", page="auto", px=False, mode="auto"): return plan_retry(n, f, eng, page, px, R, mode, random.Random(0))
def test_cloudflare_on_http_upgrades_with_solve(): p = plan(1, "cloudflare"); assert (p.use_engine, p.solve_cloudflare, p.give_up) == ("browser", True, False)
def test_blocked_with_proxies_changes_proxy_then_upgrades():
    assert (plan(1, "blocked", px=True).use_engine, plan(1, "blocked", px=True).change_proxy) == ("http", True)
    assert plan(2, "blocked", px=True).use_engine == "browser"
def test_blocked_without_proxies_upgrades_at_once(): assert plan(1, "blocked").use_engine == "browser"
def test_forced_http_never_upgrades(): assert plan(2, "cloudflare", page="http").use_engine == "http"
def test_timeout_changes_proxy_keeps_engine(): p = plan(1, "timeout", eng="browser"); assert p.change_proxy and p.use_engine == "browser"
def test_captcha_calls_solver(): assert plan(1, "captcha").call_solver
def test_gives_up_at_max(): assert plan(4, "blocked").give_up
def test_backoff_bounds(): assert all(0 <= plan(n, "timeout").delay <= min(60, 2 ** (n - 1)) for n in (1, 2, 3))
def test_solve_modes(): assert not plan(1, "cloudflare", mode="never").solve_cloudflare and plan(1, "timeout", eng="browser", mode="always").solve_cloudflare
def test_none_solver(): assert asyncio.run(create_solver("none").solve("u", "h", {})).solved is False
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_detect.py -v` → FAIL
- [ ] **Step 3: `detect.py`'yi yaz**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_detect.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: block detection and retry/escalation planning"` (+ `git push`)

---

### Task 10: Takip linkleri, sayfalama ve sayfa aksiyonları

**Files:**
- Create: `src/scraper/paginate.py`, `tests/test_paginate.py`

**Interfaces:**
- Consumes: `PageRule`, `FollowRule`, `Pagination`, `Action` (Görev 1), `extract_carry` (Görev 3).
- Produces:
  - `@dataclass(frozen=True) Link(url: str, page: str, carry: dict[str, Any])`
  - `clean_href(href: str | None, base_url: str) -> str | None` — kırp; boş, `#…`, `javascript:`, `mailto:`, `tel:`, `data:` → None; `urljoin`; yalnız `http`/`https`; fragment atılır.
  - `follow_links(node: Selector, page: PageRule, base_url: str) -> list[Link]` — her kural için `carry` bir kez çıkarılır; aynı kuraldaki tekrar eden URL'ler bir kez. (Site dışı ve derinlik filtresi Runner'da.)
  - `next_page_url(node: Selector, pagination: Pagination | None, current_url: str, pidx: int, found_anything: bool) -> str | None` — `pidx` zincirdeki sıfır tabanlı sıra; `pidx + 1 >= max_pages` → None. `next_link`: seçicideki ilk href `clean_href`'ten. `query_param`: `stop_when_empty` ve `not found_anything` → None; aksi `w3lib.url.add_or_replace_parameter(current_url, param, str(start + step * (pidx + 1)))`. `infinite_scroll`: None.
  - `build_page_action(actions: list[Action], pagination: Pagination | None) -> Callable[[Any], Awaitable[None]] | None` — aksiyon yoksa ve kaydırma yoksa None.

Aksiyon anlamları (Playwright `page`): `scroll` → `times` kez `page.evaluate("window.scrollTo(0, document.body.scrollHeight)")` + `page.wait_for_timeout(wait_ms)`; `click` → `page.locator(css).count() > 0` ise `page.locator(css).first.click()`, değilse atla; `wait_for` → `page.wait_for_selector(css)`; `wait_ms` → `page.wait_for_timeout(n)`. Aksiyonlardan sonra, `infinite_scroll` ise (§14'te doğrulanan algoritma):
```python
prev = -1
for _ in range(p.max_scrolls):
    n = await page.locator(p.item_selector).count()
    if n == prev:
        break
    prev = n
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    await page.wait_for_timeout(p.wait_ms)
```

- [ ] **Step 1: Başarısız testleri yaz**

Test dosyasında `FakePage`: `calls` listesine `("evaluate",)`, `("wait", ms)`, `("click", css)`, `("wait_for", css)` kaydeder; `locator(css).count()` verilen `counts[css]` listesinden sırayla döner (liste bitince son değer).
```python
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
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_paginate.py -v` → FAIL
- [ ] **Step 3: `paginate.py`'yi yaz**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_paginate.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: link following, pagination and page actions"` (+ `git push`)

---

### Task 11: Tarayıcı motoru

**Files:**
- Create: `src/scraper/engines/browser.py`, `tests/test_browser_engine.py`
- Modify: `src/scraper/engines/__init__.py` (`create_engine("browser", job, pool)` → `BrowserEngine(job.browser, job.timeout, pool)`)

**Interfaces:**
- Consumes: `Engine`, `FetchRequest`, `FetchResult`, `classify_error`, `FetchError` (Görev 8), `BrowserConfig` (Görev 1).
- Produces:
  - `SOLVE_TIMEOUT_MS = 90_000`
  - `class CookieJar` — `get(domain: str, proxy: str | None) -> list[dict] | None` (önce `(domain, proxy)`, yoksa o alan adı için en son `put` edilen, yoksa None); `put(domain, proxy, cookies: list[dict]) -> None`.
  - `class BrowserEngine(Engine)`, `name = "browser"`, `__init__(cfg: BrowserConfig, timeout: float, proxy_pool: list[str], session_factory: Callable[..., Any] = AsyncStealthySession)`.

Davranış (§9 browser maddeleri):
- Oturum kwargs: `headless`, `max_pages=max_tabs`, `block_ads`, `blocked_domains=set(...)`, `retries=1`, `timeout=int(timeout*1000)`; `proxy_pool` doluysa `proxy_rotator=ProxyRotator(proxy_pool)`. `disable_resources` asla verilmez. Oturum `AsyncExitStack.enter_async_context(factory(**kwargs))` ile açılır.
- Her fetch `asyncio.Semaphore(max_tabs)` içinde. Fetch kwargs: `page_setup`, `page_action`, `wait_selector=req.wait_for`, `extra_headers=req.headers`, `solve_cloudflare=req.solve_cloudflare`, `timeout=SOLVE_TIMEOUT_MS if req.solve_cloudflare else int(req.timeout*1000)`; `proxy=req.proxy` yalnız rotator kipinde.
- `page_setup(page)`: `page.route("**/*", handler)` — `route.request.resource_type in block_resources` → `route.abort()`, aksi `route.fallback()`; rotator kipinde `jar.get(req.domain, req.proxy)` varsa `page.context.add_cookies(...)`; `req.cookies` varsa `url` ile eklenir.
- `page_action(page)`: önce `req.page_action` (varsa), sonra rotator kipinde `jar.put(req.domain, req.proxy, await page.context.cookies())`.
- Yanıt → `FetchResult(status, url, headers küçük harf, html=response.html_content, elapsed, "browser", response)`; istisna → `FetchError(classify_error(e, req.proxy), mask_secret(str(e)))`.
- Yenileme: başlatılan fetch sayısı `recycle_after`'a ulaşınca sonraki fetch'ten önce tüm semafor izinleri alınır (açık sayfalar biter), kalıcı kipte `await session.context.cookies()` saklanır, oturum kapatılıp yenisi açılır, kalıcı kipte `await new.context.add_cookies(saved)`.

- [ ] **Step 1: Başarısız testleri yaz**

Test dosyasında `FakeSession(**kwargs)`: `created` listesine kendini ekler; `__aenter__/__aexit__` (kapanışta `closed=True`); `context` (çerez saklayan sahte: `cookies()`, `add_cookies()`); `async fetch(url, **kw)`: `kw`'yi kaydeder, `closed` ise `AssertionError`, eşzamanlı sayıyı izler (`peak`), `kw["page_setup"]` ve `kw["page_action"]`'ı `FakePage` ile çağırır, `await asyncio.sleep(0.01)`, `status=200, url, headers={"X-A": "1"}, html_content="<html>ok</html>"` olan bir nesne döner; çağırdığı sayfaları `pages` listesinde tutar. Bu dosyadaki `FakePage`: `route(pattern, handler)` işleyiciyi saklar, `route_outcome(resource_type)` işleyiciyi sahte bir route ile çalıştırıp `"abort"`/`"fallback"` döner; `context.cookies()` `[{"name": "cf_clearance", "value": "x", "domain": "e.com", "path": "/"}]` döner, `context.add_cookies()` kaydeder.
```python
def engine(pool=(), **cfg): return BrowserEngine(BrowserConfig(**cfg), 30, list(pool), session_factory=FakeSession)
async def run(e, reqs):
    await e.start()
    try: return await asyncio.gather(*(e.fetch(r) for r in reqs))
    finally: await e.close()
def req(i=0, **kw): return FetchRequest(url=f"https://e.com/{i}", domain="e.com", **kw)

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

def test_page_setup_blocks_resource_types():
    FakeSession.created.clear(); asyncio.run(run(engine(), [req()]))
    page = FakeSession.created[0].pages[0]
    assert page.route_outcome("image") == "abort" and page.route_outcome("stylesheet") == "fallback"

def test_rotation_mode_saves_and_replays_cookies():
    FakeSession.created.clear(); e = engine(["http://p1:1"]); asyncio.run(run(e, [req(proxy="http://p1:1")]))
    assert e.jar.get("e.com", "http://p1:1") is not None   # FakePage.context.cookies() bir çerez döner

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
```
(`e.jar` BrowserEngine'in `CookieJar` alanının adıdır.)

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_browser_engine.py -v` → FAIL
- [ ] **Step 3: `browser.py`'yi yaz ve `create_engine`'e bağla**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_browser_engine.py -v` → PASS (7 test; `browser` işaretli atlanır)
- [ ] **Step 5: Gerçek tarayıcı testini yerelde koş** — Run: `.venv/bin/scrapling install && .venv/bin/python -m pytest tests/test_browser_engine.py -m browser -v` → PASS
- [ ] **Step 6: Commit ve push** — `git commit -m "feat: browser engine with cookie jar, resource blocking and recycling"` (+ `git push`)

---

### Task 12: Metrikler

**Files:**
- Create: `src/scraper/metrics.py`, `tests/test_metrics.py`

**Interfaces:**
- Produces: `class Metrics(job: str, clock=time.monotonic, now=datetime.now)` — `count(name: str, n: int = 1)`, `status(code: int)`, `skip(reason: str)`, `page_time(seconds: float)`, `summary(proxy_stats: list[dict]) -> dict`, `write_json(path: Path, summary: dict) -> None` (`ensure_ascii=False`, UTF-8); `render_table(summary: dict) -> str`.
  - Sayaç adları: `pages_ok, pages_failed, items_written, items_duplicate, items_missing_required, field_defaults, blocked, captcha, cloudflare, escalations, retries`.
  - `summary` anahtarları: `job, started_at (ISO), duration_s, pages: {ok, failed, skipped: {sebep: n}}, items: {written, duplicate, missing_required, field_defaults}, statuses: {"200": n, …}, blocked, captcha, cloudflare, escalations, retries, page_time_s: {avg, p50, p95}, proxies: proxy_stats`. Yüzdelik: sıralı listede en yakın sıra (`ceil(p/100*n)-1`), boşsa 0.
  - `render_table` Türkçe başlıklar: `Özet`, `Başarılı sayfa`, `Başarısız sayfa`, `Atlanan sayfa`, `Yazılan satır`, `Tekrar (atlandı)`, `Engel / CAPTCHA / Cloudflare`, `Sayfa süresi ort/p50/p95`, `Proxy hata oranı` (proxy başına `%25` biçiminde, tam sayı yüzde).

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_summary_and_percentiles(tmp_path):
    m = Metrics("j"); [m.page_time(t) for t in (1, 2, 3, 4, 10)]; m.count("pages_ok", 5); m.status(200); m.status(403); m.skip("robots")
    s = m.summary([{"proxy": "http://***:***@h:1", "uses": 4, "errors": 1, "error_rate": 0.25}])
    assert s["page_time_s"] == {"avg": 4.0, "p50": 3, "p95": 10} and s["statuses"] == {"200": 1, "403": 1} and s["pages"]["skipped"] == {"robots": 1}
    m.write_json(tmp_path / "s.json", s); assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["job"] == "j"
    t = render_table(s); assert "Özet" in t and "Başarılı sayfa" in t and "%25" in t
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_metrics.py -v` → FAIL
- [ ] **Step 3: `metrics.py`'yi yaz**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_metrics.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: run metrics and summary"` (+ `git push`)

---

### Task 13: Runner çekirdeği — döngü, commit sırası, modlar

**Files:**
- Create: `src/scraper/runner.py`, `tests/test_runner.py`

**Interfaces:**
- Consumes: Görev 1–12'nin tüm Produces blokları.
- Produces:
  - `@dataclass RunOptions(resume: bool = False, fresh: bool = False, dry_run: bool = False, max_pages: int | None = None, state_dir: Path = Path("state"), log_dir: Path = Path("logs"))`
  - `class StateExistsError(Exception)` (`.state_path`), `class SchemaChangedError(Exception)`
  - `@dataclass RunResult(summary: dict, interrupted: bool, csv_paths: list[Path])`
  - `class Runner(job: JobConfig, settings: Settings, opts: RunOptions, base_dir: Path = Path("."), engine_factory: Callable[[str], Engine] | None = None)` — `async run() -> RunResult`; `request_stop() -> None`. `engine_factory(name)` verilmezse `create_engine(name, job, proxy_manager.browser_pool())`; motorlar ilk kullanımda başlatılır (yalnız HTTP kullanan görev Chromium açmaz).

Akış (§9 "Çökmeye dayanıklı yazma sırası", "Çalışma modları"):
1. Hazırlık: `state_path = state_dir / f"{job.name}.sqlite"`. Var ve ne `resume` ne `fresh` → `StateExistsError`. `fresh` → `.sqlite`, `-wal`, `-shm` silinir (CSV silinmez). `resume` → `schema_hash` farklıysa `SchemaChangedError`; `csv_paths` ile `recover_csv` → `merge_seen`; `reset_in_progress`. `dry_run` → `StateStore(":memory:")` + `ConsoleExporter`, `max_pages` vars. 3, log dosyası yok, özet JSON yok. Normalde `CsvExporter`, log dosyası `log_dir / f"{job.name}_{YYYY-MM-DD}.log"`.
2. Tohum: `start_urls` → `NewRequest(url, start_page, 0, {"pidx": 0, "carry": {}})` (`add`, varsa yok sayılır).
3. `job.concurrency` worker: `claim_next(time.time())`; yoksa ve `is_idle()` ise bitir; yoksa `next_wakeup()`'a kadar veya yeni iş/bitiş sinyaline kadar bekle. `max_pages`: alınan fetch sayısı + uçuştakiler `>= max_pages` olunca yeni iş alınmaz.
4. Sayfa işleme (bu görevde mutlu yol; engel/yeniden deneme Görev 14): motor `effective_engine` (`auto` → `http`) → `FetchRequest(url, domain, headers=job.headers, cookies=job.cookies, timeout=job.timeout, page_action=build_page_action(...), wait_for=pagination.item_selector (infinite_scroll ise))` → `asyncio.wait_for(fetch, job.timeout * 2)` → `extract_items` (sayfada `items` varsa; `carry` = satırın `meta["carry"]`; `scraped_at` = UTC `YYYY-MM-DDTHH:MM:SSZ`) → `follow_links` (çocuk `depth+1 <= max_depth`, host `job.domains()`'ten birine eşit veya `"."+d` ile biten; carry = ebeveyn carry ∪ link carry) → `next_page_url(..., found_anything = satır veya follow linki var mı)` (aynı derinlik, `pidx+1`, ebeveyn carry).
5. Dedup: `format_row` → `row_key`; `state.has_seen` veya bu koşuda yazılan anahtarlar kümesi → `items_duplicate`; kalanlar `exporter.write`.
6. Commit sırası: sayfanın yeni satırı yoksa ve tamponda bekleyen yoksa `complete_many([Completion])` hemen; aksi Completion bekleyenler listesine eklenir; `exporter.flush_due()` olduğunda (yazmadan sonra ve 1 sn'lik zamanlayıcıyla) `flush()` **sonra** `complete_many(bekleyenler)`. Bitişte/durdurmada: `flush()` → bekleyenleri commit → `close()`.
7. Worker'daki beklenmeyen istisna `run()`'dan dışarı yayılır (yutulmaz). Bitiş: özet (`Metrics.summary(proxy_manager.stats())`), dry-run değilse `output/<job>_<YYYY-MM-DD>_summary.json`; `run` anahtarları (`schema_hash`, `csv_paths`, `started_at`) her açılışta güncellenir.

- [ ] **Step 1: Başarısız testleri yaz** (`local_site`, `local_job` Görev 8'den; `run(job, tmp_path, **opts)` yardımcısı `Runner(job, load_settings({}), RunOptions(state_dir=tmp_path/"state", log_dir=tmp_path/"logs", **opts)).run()`'ı `asyncio.run` ile çağırır; `csv_rows(tmp_path)` çıktı dizinindeki tüm CSV'leri `DictReader` ile okur)

```python
EXPECTED = {"Ürün 1", "Ürün 2", "Ürün 3", "Ürün 4", "Gizli"}   # robots kapalıyken /private/x de taranır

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
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_runner.py -v` → FAIL
- [ ] **Step 3: `runner.py` çekirdeğini yaz** (yukarıdaki akış)
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_runner.py -v` → PASS
- [ ] **Step 5: Tüm testler** — Run: `.venv/bin/python -m pytest` → PASS
- [ ] **Step 6: Commit ve push** — `git commit -m "feat: crawl runner with crash-safe commits and run modes"` (+ `git push`)

---

### Task 14: Runner dayanıklılığı — engel, yeniden deneme, yükseltme, proxy, robots, sinyaller

**Files:**
- Modify: `src/scraper/runner.py`
- Create: `tests/test_runner_resilience.py`

**Interfaces:**
- Consumes: `detect`, `plan_retry`, `create_solver` (Görev 9), `ProxyManager`, `build_proxy_manager`, `http_probe` (Görev 6), `DomainLimiter`, `RobotsCache`, `parse_retry_after` (Görev 7).
- Produces: `install_signal_handlers(loop: asyncio.AbstractEventLoop, on_stop: Callable[[], None]) -> Callable[[], None]` (önce `loop.add_signal_handler(SIGINT/SIGTERM)`, `NotImplementedError`/`RuntimeError` olursa `signal.signal`; ikinci sinyal → `os._exit(130)`; dönen fonksiyon eski işleyicileri geri yükler). Runner `run()` başında kurar, sonunda kaldırır. `request_stop()`: yeni iş alınmaz, uçuştakiler en çok 30 sn beklenir, sonra iptal; iptal edilenler `pending`'e döner; `RunResult.interrupted = True`.

Akışa eklenenler (her `RequestRow` için, Görev 13 sırasının içine):
1. `robots_txt` açıksa `RobotsCache.allowed` (fetch = HTTP motoruyla `(status, html)`); izin yoksa `finish(fp, "skipped", "robots")` + `metrics.skip("robots")`; `crawl_delay` → `limiter.set_min_delay`. robots.txt istekleri `max_pages`'e sayılmaz.
2. Motor: satırın `engine`'i (yeniden deneme planından) > alan adı `browser_domains`'te ise `browser` > `effective_engine` (`auto` → `http`).
3. `proxy = await proxy_manager.pick(domain)`; `async with limiter.slot(domain)`; `FetchRequest(..., proxy=proxy, solve_cloudflare=meta.get("solve_cf") or (solve_mode == "always" and engine == "browser"))`; dış sınır `180 sn` (çözümlü) / `job.timeout * 2`.
4. `FetchError` → `failure = e.kind`; `asyncio.TimeoutError` → `"timeout"`. Proxy'ye `report(proxy, "timeout"|"proxy_error"|…)`.
5. `detect(...)`: `gone` → `finish(fp, "failed", reason)` (yeniden deneme yok); engel → `failure = "cloudflare"|"captcha"|"blocked"`, `metrics` sayaçları, `proxy.report(proxy, "blocked")`, `limiter.penalize(domain, parse_retry_after(headers.get("retry-after")) if status == 429 else None)`.
6. Başarısızlıkta `plan = plan_retry(attempts+1, failure, engine, page_engine, proxy_manager.has_proxies, job.retry, job.browser.solve_cloudflare, rng)`; `call_solver` → `solver.solve(url, html, {"engine": engine})`; çözülmediyse `finish(fp, "failed", "captcha_unsolved")`; `give_up` → `finish(fp, "failed", reason)`; aksi `reschedule(fp, attempts+1, time.time() + plan.delay, plan.use_engine, meta | {"solve_cf": plan.solve_cloudflare}, reason)`, `retries` sayacı, yükseltmede `escalations`.
7. Başarıda: `proxy.report(proxy, "ok")`, `limiter.reward(domain)`; yükseltilmiş bir istek tarayıcıyla başarılıysa `browser_domains.add(domain)`.
8. Proxy havuzu doluysa arka plan görevleri: `health_check(lambda p: http_probe(p, cfg.health_check.url))` her `interval` sn, ilki başlangıçtan `interval` sn sonra (`enabled` ise); `api:` kaynağı varsa her `settings.proxy_api_refresh` sn `update(parse_sources(...))`. `proxy_manager.warnings()` başlangıçta loglanır.

- [ ] **Step 1: Başarısız testleri yaz**

Test dosyasında `FakeEngine(name, responses: dict[str, list[FetchResult | Exception]] = {}, default: FetchResult | None = None)`: istenen URL yoluna göre sıradaki yanıtı (liste bitince `default`) `url=req.url` ile döner, istisnaysa fırlatır; aldığı `FetchRequest`'leri `seen` listesine kaydeder. `engine_factory` ile Runner'a verilir.
```python
def test_403_then_ok_retries_and_succeeds(local_site, tmp_path):
    local_site.fail_counts["/p/3"] = 1; res = run(local_job(local_site, tmp_path), tmp_path)
    assert "Ürün 3" in {r["title"] for r in csv_rows(tmp_path)} and res.summary["retries"] == 1 and res.summary["blocked"] == 1

def test_404_fails_fast_without_retry(local_site, tmp_path):
    res = run(local_job(local_site, tmp_path), tmp_path)
    assert local_site.hits["/p/5"] == 1 and res.summary["pages"]["failed"] == 1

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

def test_signal_handler_calls_on_stop():
    called = []
    async def main():
        undo = install_signal_handlers(asyncio.get_running_loop(), lambda: called.append(1))
        signal.raise_signal(signal.SIGINT); await asyncio.sleep(0.05); undo()
    asyncio.run(main()); assert called == [1]
```
(`run(...)` yardımcısı `settings=` ve `engine_factory=` alacak şekilde genişletilir; `result(status)` / `ok_result(route)` FetchResult üreten küçük yardımcılardır, test dosyasında tanımlanır.)

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_runner_resilience.py -v` → FAIL
- [ ] **Step 3: `runner.py`'ye dayanıklılık akışını ekle**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_runner_resilience.py tests/test_runner.py -v` → PASS
- [ ] **Step 5: Commit ve push** — `git commit -m "feat: retries, escalation, proxy rotation, robots and graceful shutdown"` (+ `git push`; CI'da Windows'ta `test_signal_handler_calls_on_stop` yeşil olmalı)

---

### Task 15: CLI

**Files:**
- Create: `src/scraper/cli.py`, `src/scraper/__main__.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `load_job`, `load_settings`, `ConfigError` (Görev 1), `configure_console`, `setup_logging` (Görev 2), `Runner`, `RunOptions`, `StateExistsError`, `SchemaChangedError` (Görev 13–14), `render_table` (Görev 12).
- Produces: `main(argv: list[str] | None = None) -> int`; `__main__.py`: `raise SystemExit(main())`.

Komut: `scraper run JOB [--resume | --fresh] [--max-pages N] [--dry-run] [--log-level LEVEL]` (`--resume`/`--fresh` karşılıklı dışlayan grup). Açılışta `configure_console()`. Başarıda özet tablo stdout'a.
Çıkış kodları ve mesajlar (stderr, birebir):
- `0` başarı.
- `2` görev dosyası geçersiz → `ConfigError` metni (`Görev dosyası geçersiz: …`); argparse kullanım hataları da 2.
- `3` → `Bu görev için önceki bir çalışma kaydı var ({state_path}). Devam etmek için --resume, sıfırdan başlamak için --fresh kullanın.`
- `3` → `Görevin sütunları değişmiş; --resume kullanılamaz. --fresh ile yeni bir CSV'ye başlayın.`
- `130` durduruldu → `Durduruldu. Kaldığı yerden devam etmek için: scraper run {job_path} --resume`
- `1` beklenmeyen hata → `Hata: {mask_secret(str(e))}` (traceback yalnız `--log-level DEBUG`'da).
- Motor iskeleti / manual çözücü mesajları (Görev 1 doğrulaması bunları kullanır): `'{name}' motoru henüz uygulanmadı; arayüz: src/scraper/engines/base.py` ve `'manual' CAPTCHA çözücü henüz uygulanmadı; arayüz: src/scraper/detect.py`.

- [ ] **Step 1: Başarısız testleri yaz** (`write_job(local_site, tmp_path) -> Path` yardımcısı `local_job(...).model_dump(mode="json")`'ı `tmp_path/"job.yaml"`'a YAML olarak yazar; `monkeypatch.chdir(tmp_path)` ile `state/`, `logs/` tmp'de oluşur)

```python
def test_run_success(local_site, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path); assert main(["run", str(write_job(local_site, tmp_path))]) == 0
    assert "Özet" in capsys.readouterr().out and list((tmp_path / "output").glob("*.csv"))
def test_config_error_exit_2(tmp_path, capsys):
    p = tmp_path / "bad.yaml"; p.write_text("name: Kötü\n", encoding="utf-8")
    assert main(["run", str(p)]) == 2 and "Görev dosyası geçersiz" in capsys.readouterr().err
def test_state_exists_exit_3(local_site, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path); p = write_job(local_site, tmp_path); main(["run", str(p)])
    assert main(["run", str(p)]) == 3 and "--resume" in capsys.readouterr().err
def test_resume_and_fresh_are_exclusive(tmp_path):
    with pytest.raises(SystemExit) as e: main(["run", "x.yaml", "--resume", "--fresh"])
    assert e.value.code == 2
def test_python_m_scraper_help():
    assert subprocess.run([sys.executable, "-m", "scraper", "--help"], capture_output=True).returncode == 0
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_cli.py -v` → FAIL
- [ ] **Step 3: `cli.py` ve `__main__.py`'yi yaz**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest tests/test_cli.py -v` → PASS
- [ ] **Step 5: Elle dene** — Run: `.venv/bin/scraper run jobs/example_job.yaml --dry-run` → konsolda 3 sayfa, en az 1 satır tablo, `state/` oluşmaz
- [ ] **Step 6: Commit ve push** — `git commit -m "feat: scraper CLI with exit codes and Turkish messages"` (+ `git push`)

---

### Task 16: Örnek görevler, Docker, README ve CI genişletme

**Files:**
- Create: `jobs/example_scroll.yaml`, `jobs/example_cloudflare.yaml`, `tests/test_example_jobs.py`, `tests/smoke/check_csv.py`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `.env.example`, `README.md`
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- Consumes: CLI (Görev 15).
- Produces: `tests/smoke/check_csv.py GLOB MIN_ROWS [CONTAINS]` — eşleşen CSV'lerdeki toplam satır `>= MIN_ROWS` ve (verilmişse) bir hücre `CONTAINS` içeriyorsa 0, aksi 1 ile çıkar.

İçerik kararları:
- `example_scroll.yaml`: `name: quotes_scroll`, `engine: browser`, `start_urls: ["https://quotes.toscrape.com/scroll"]`, sayfa `quotes`: `pagination: {type: infinite_scroll, item_selector: ".quote", max_scrolls: 30, wait_ms: 1200}`, `items: {selector: {css: ".quote"}, fields: {text: {css: ".text::text"}, author: {css: ".author::text"}, tags: {css: ".tag::text", many: true}}}`, `output.dedup_key: [text, author]`. Beklenen: 100 satır.
- `example_cloudflare.yaml`: `name: cf_challenge`, `engine: auto`, `start_urls: ["https://www.scrapingcourse.com/cloudflare-challenge"]`, sayfa `challenge`: `items.fields.heading: {css: "h2::text"}`. Beklenen: HTTP 403 → tarayıcı + çözüm → 1 satır, `heading` içinde `bypassed`.
- `Dockerfile`: §10 tarifi (`python:3.12-slim`, `ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PYTHONUNBUFFERED=1`, root olarak `pip install --no-cache-dir .` + `scrapling install` + `chmod -R a+rX /ms-playwright`, `useradd -m -u 1000 app`, `USER app`, `WORKDIR /app`, `ENTRYPOINT ["scraper"]`, `CMD ["run", "jobs/example_job.yaml"]`). `.dockerignore`: `.venv output state logs .git .env __pycache__`.
- `docker-compose.yml`: servis `scraper`, `build: .`, `env_file: [{path: .env, required: false}]`, `mem_limit: 2g`, `cpus: 2`, `shm_size: 1g`, `stop_grace_period: 40s`, volume'lar `./jobs:/app/jobs:ro`, `./output:/app/output`, `./state:/app/state`, `./logs:/app/logs`.
- `.env.example`: §8 bloğu, tüm proxy satırları yorum satırı.
- `README.md` (Türkçe): kurulum (venv, `pip install -e .`, `scrapling install`), ilk görev (`--dry-run`), modlar (`--resume`, `--fresh`, `--max-pages`), YAML alan referansı (§7 özet), proxy `.env`, Docker (`docker compose run --rm scraper run jobs/x.yaml --resume`; Linux'ta mount edilen klasörlerin UID 1000'e yazılabilir olması), Windows notu, doğrulama adımları (üç örnek görev + beklenen sonuçlar §14'ten), bilinen sınırlar (Scrapy/Crawl4AI/manual çözücü iskelet; gerçek proxy'lerle Cloudflare doğrulanmadı).
- `ci.yml`'ye eklenenler: iş `docker` (ubuntu-latest, `docker build -t scraper .`, sonra `docker run --rm scraper --help`); iş `smoke` yalnız `if: github.event_name == 'workflow_dispatch'`: ubuntu-latest, kurulum + `scrapling install`, sırayla `scraper run jobs/example_job.yaml --fresh --max-pages 6` → `python tests/smoke/check_csv.py "output/books_*.csv" 5`; `scraper run jobs/example_scroll.yaml --fresh` → `… "output/quotes_scroll_*.csv" 100`; `scraper run jobs/example_cloudflare.yaml --fresh` → `… "output/cf_challenge_*.csv" 1 bypassed`.

- [ ] **Step 1: Başarısız testi yaz**

```python
@pytest.mark.parametrize("path", sorted(Path("jobs").glob("*.yaml")))
def test_example_jobs_validate(path): load_job(path)
def test_example_engines():
    assert load_job(Path("jobs/example_scroll.yaml")).effective_engine("quotes") == "browser"
    assert load_job(Path("jobs/example_cloudflare.yaml")).effective_engine("challenge") == "auto"
def test_check_csv_script(tmp_path):
    (tmp_path / "a.csv").write_text("\ufeffh\r\nbypassed!\r\n", encoding="utf-8")
    ok = subprocess.run([sys.executable, "tests/smoke/check_csv.py", str(tmp_path / "*.csv"), "1", "bypassed"]).returncode
    bad = subprocess.run([sys.executable, "tests/smoke/check_csv.py", str(tmp_path / "*.csv"), "2"]).returncode
    assert (ok, bad) == (0, 1)
```

- [ ] **Step 2: Başarısız olduğunu gör** — Run: `.venv/bin/python -m pytest tests/test_example_jobs.py -v` → FAIL
- [ ] **Step 3: Örnek görevleri, `check_csv.py`'yi, Docker dosyalarını, `.env.example`'ı ve README'yi yaz; `ci.yml`'yi genişlet**
- [ ] **Step 4: Geçtiğini gör** — Run: `.venv/bin/python -m pytest -v` → PASS (tüm paket)
- [ ] **Step 5: Gerçek sitelerle yerel duman testi** — Run: `.venv/bin/scraper run jobs/example_scroll.yaml --fresh && .venv/bin/python tests/smoke/check_csv.py "output/quotes_scroll_*.csv" 100` → `0`; aynısı `example_cloudflare.yaml` için `1 bypassed` ve `example_job.yaml --max-pages 6` için `5`.
- [ ] **Step 6: Commit ve push** — `git commit -m "feat: example jobs, Docker, README and CI docker/smoke jobs"` (+ `git push`)
- [ ] **Step 7: CI doğrulaması** — GitHub Actions'ta `test` (3 OS) ve `docker` yeşil; `smoke` işini elle tetikle (`workflow_dispatch`) → yeşil.
