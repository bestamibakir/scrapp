# Genel Amaçlı Self-Hosted Scraping Çatısı — Tasarım

Tarih: 2026-12-19 · Kaynak gereksinim: `project.md` (bu belge onu tekrar etmez, kararları ve boşlukları netleştirir)

## 1. Amaç ve neden

Ekip, Apify gibi ücretli/kapalı Actor pazar yerlerine bağlı kalmadan, kendi makinesinde veya Docker'da çalışan
**tek bir genel amaçlı scraping aracı** istiyor. Yeni bir site için kod yazılmaz: bir YAML görev dosyası yazılır,
CLI ile çalıştırılır. Hedef siteler her türden: statik sayfalar, büyük kataloglar, React/SPA, sonsuz kaydırma,
Cloudflare arkasındaki siteler. Hepsi ilk sürümden birinci sınıf desteklenir.

Başarı: ekipten biri, yeni bir siteyi yalnız YAML yazarak `--dry-run` ile birkaç dakikada doğrulayıp tam taramaya
alabiliyor; tarama kesilse/çökse bile `--resume` ile tekrar eden veya kaybolan satır olmadan devam ediyor; çıktı CSV
Excel'de Türkçe karakterleriyle doğru açılıyor.

## 2. Hedefler, hedef olmayanlar, anti-hedefler

**Hedefler:** `project.md`'deki tüm maddeler, aşağıdaki kararlarla.

**Hedef olmayanlar (bu sürümde yok):**
- Scrapy ve Crawl4AI motorlarının çalışan sürümü: yalnız `Engine` arayüzüne uyan, açık hata veren iskelet + nasıl
  yazılacağını anlatan docstring. (`project.md` "diğerlerini genişletilebilir arayüz olarak bırak" diyor.)
- JSONL / veritabanı exporter: yalnız `Exporter` arayüzü.
- Gerçek CAPTCHA çözüm servisi entegrasyonu: yalnız `CaptchaSolver` arayüzü + varsayılan "çözemez" uygulaması.
- Çok makineli dağıtık kuyruk (Redis vb.): tek süreç, asyncio. Paralellik = eşzamanlı worker'lar.
- Form ile login akışları: yalnız YAML'dan cookie/header verilebilir.
- Arayüz/dashboard.

**Anti-hedefler (çalışsa bile başarısızlık sayılır):**
- Çökme/kesinti sonrası CSV'de bozuk satır, tekrar eden satır ya da kaybolan satır.
- Yeni bir site için kaynak kodu değiştirmek zorunda kalmak.
- Proxy kullanıcı adı/şifresinin log, CSV veya özet dosyasına düşmesi.
- Scrapling'in iç (private) alanlarına bağımlılık; sürüm yükseltmeyi kilitler.
- Varsayılan ayarlarla hedef siteyi boğmak (varsayılan hız limiti temkinli).

## 3. Kısıtlar

- Python 3.12 (mevcut `.venv`), Linux/macOS/Windows; Docker ile tek komut.
- `scrapling[fetchers]==0.5.4` sabitlenir (0.x, API'si sürümler arasında değişiyor). Yalnız açık API kullanılır:
  `FetcherSession`/`AsyncFetcher` (HTTP, curl_cffi + tarayıcı TLS taklidi), `AsyncStealthySession`
  (patchright tabanlı gizli Chromium), `Selector`/`Response` (`css`, `xpath`, `re`, `urljoin`, `status`, `body`, `headers`).
  Tarayıcı bağımlılıkları `scrapling install` ile kurulur.
- Zaten Scrapling ile gelen bağımlılıklar tercih edilir: `protego` (robots.txt), `w3lib` (URL kanonikleştirme).
  Ek: `pydantic>=2`, `pyyaml`, `python-dotenv`. Test: `pytest`. CLI için stdlib `argparse`.
- SQLite = stdlib `sqlite3`, WAL modu.

## 4. Yaklaşımlar

| | Yaklaşım | Kazanç | Bedel |
|---|---|---|---|
| A | Scrapling'in `Spider` çatısını çekirdek yapmak | Kuyruk, AutoThrottle, robots, engel tespiti, pause/resume hazır | Resume pickle dosyası, periyodik (vars. 5 dk): çökmede o aralık yeniden taranır; spec'teki SQLite checkpoint yarım kalır. Timeout/bağlantı hataları yeniden denenmiyor, SIGTERM yakalanmıyor, tarayıcı yenilenmiyor; bunlar için iç alanlara (`_engine`, `_session_kwargs`) dokunmak gerekir. |
| **B (seçilen)** | Scrapling'i **motor** olarak kullanmak, tarama döngüsünü SQLite üzerinde kendimiz yazmak | Scrapling'in en zor kısımları hazır (TLS taklidi, gizli Chrome, Cloudflare çözme, sayfa havuzu, reklam/kaynak engelleme, sayfa aksiyonları). Kill -9 sonrası bile tam resume, yalnız açık API, `engine` arayüzü temiz (Crawl4AI aynı arayüze takılır). | Kuyruk, alan adı hız limiti, retry ve robots kısmını dar bir sürümle kendimiz yazıyoruz. |
| C (elendi) | Scrapy'yi çekirdek yapmak (+scrapy-playwright) | Yüksek hacimde olgun | Gizlilik/Cloudflare zayıf; Twisted döngüsü tarayıcı tarafıyla uyuşmuyor; spec Scrapling'i öne koyuyor. |

B'yi seçtik: kullanıcı "amacımıza hangisi uygunsa" dedi; tasarımcı kararı. Belirleyici nedenler: çökme sonrası
güvenli resume (anti-hedef) ve iç API bağımlılığından kaçınmak.

**Playwright** ayrı adaptör olarak yazılmaz: Scrapling'in tarayıcısı Playwright çatalı (patchright); sayfa aksiyonları
Playwright `page` nesnesiyle çalışır. YAML'da `engine: playwright`, `browser` motorunun takma adıdır.

## 5. Mimari ve veri akışı

```
CLI ─► config (YAML + .env → Pydantic) ─► Runner
                                           │
   ┌──────────── StateStore (SQLite: frontier, visited, dedup, run) ◄──────────────┐
   ▼                                                                              │
 worker × N ─► DomainLimiter (hız + robots) ─► ProxyManager.pick ─► Engine.fetch  │
                                                                     │            │
                                         Detector (engel / captcha) ◄┘            │
                                   engel ─► Escalation (bekle→proxy→tarayıcı→captcha→fail)
                                   temiz ─► Extractor (öğeler) + Follow/Pagination (yeni istekler)
                                              │                          │
                                     dedup ─► CSV Exporter (flush+fsync) ┘─► commit ─┘
                                              │
                                           Metrics ─► özet (konsol + JSON)
```

Hangi katman neyi çözer: `config` site bağımsızlığı; `state` resume + dedup; `DomainLimiter` nezaket ve 429;
`ProxyManager` IP engeli; `Detector`+`Escalation` anti-bot; `engines` statik/JS farkı; `exporters` güvenli çıktı.

**Varsayılan motor `auto`:** her istek önce HTTP (curl_cffi, hızlı, ucuz) ile denenir; engellenirse tarayıcıya
yükseltilir. Bir alan adı bir kez tarayıcı gerektirdiyse o koşu boyunca o alan adına doğrudan tarayıcıyla gidilir
(çift istek israfını önler). Gerekçe: çoğu sayfa HTTP ile gelir ve tarayıcıdan 10–50 kat ucuzdur; zor siteler
yine kendiliğinden ele alınır. JS gerektiren sayfa türleri YAML'da `engine: browser` ile zorlanır.

## 6. Klasör yapısı

```
ws-ss/
  pyproject.toml            # paket + `scraper` konsol komutu
  .env.example
  Dockerfile
  docker-compose.yml
  README.md                 # kurulum, çalıştırma, doğrulama adımları
  .github/workflows/ci.yml  # testler: Windows + Linux + macOS, Docker imaj derlemesi
  jobs/
    example_job.yaml        # books.toscrape.com: katalog + sayfalama + detay
    example_scroll.yaml     # quotes.toscrape.com/scroll: tarayıcı + sonsuz kaydırma
    example_cloudflare.yaml # scrapingcourse.com/cloudflare-challenge: auto → tarayıcı + solve_cloudflare
  src/scraper/
    __init__.py
    __main__.py             # python -m scraper
    cli.py
    config.py               # Pydantic modelleri (görev + ortam)
    runner.py               # worker döngüsü, kapanış, özet
    state.py                # SQLite
    limiter.py              # alan adı hız limiti + robots.txt
    proxy.py                # ProxyManager
    detect.py               # Detector, Escalation, CaptchaSolver arayüzü
    extract.py              # alan çıkarımı, temizlik, tip dönüşümü
    paginate.py             # next_link / query_param / infinite_scroll, sayfa aksiyonları
    metrics.py
    log.py                  # text/JSON log biçimleyici, gizli bilgi maskeleme
    engines/
      base.py               # Engine ABC, FetchRequest, FetchResult
      http.py               # Scrapling HTTP
      browser.py            # Scrapling tarayıcı havuzu
      scrapy_engine.py      # iskelet
      crawl4ai_engine.py    # iskelet
    exporters/
      base.py               # Exporter ABC
      csv_exporter.py
  tests/
  output/  state/  logs/    # çalışma anında oluşur, git/docker context dışı
```

## 7. Görev dosyası (YAML) şeması

Kavram: **sayfa türleri** (`pages`). Başlangıç URL'leri `start_page` türündedir. Her tür; öğe çıkarabilir (`items`),
başka türlere link takip edebilir (`follow`), kendi içinde sayfalanabilir (`pagination`), motorunu ve tarayıcı
aksiyonlarını değiştirebilir.

```yaml
name: books                       # dosya adları ve state için; [a-z0-9_-]
engine: auto                      # auto | http | browser | playwright(=browser) | scrapy | crawl4ai
start_urls: ["https://books.toscrape.com/"]
start_page: listing
allowed_domains: [books.toscrape.com]   # boşsa start_urls'in alan adları
max_depth: 5
concurrency: 4                    # toplam eşzamanlı istek
per_domain_concurrency: 2
rate_limit: { min_delay: 1.0, jitter: 0.5 }   # saniye; alan adı başına istekler arası
robots_txt: true
retry: { max_attempts: 4, backoff_base: 1.0, backoff_max: 60 }   # üstel + tam jitter
timeout: 30
headers: {}                       # ek header; UA'yı Scrapling'in taklidi üretir, override isteğe bağlı
cookies: {}

proxy:
  pool: none                      # none | datacenter | isp | residential  (adresler .env'den)
  rotation: round_robin           # round_robin | random | sticky (alan adı başına sabit)
  cooldown: 60                    # saniye, her ardışık hatada ikiye katlanır
  max_failures: 5                 # ardışık hata → koşu boyunca kara liste (health check geri alabilir)
  health_check: { enabled: true, interval: 300, url: "https://www.gstatic.com/generate_204" }

browser:
  headless: true
  max_tabs: 4                     # Scrapling max_pages
  recycle_after: 150              # bu kadar sayfadan sonra tarayıcı yeniden başlatılır (ölçüme göre, bölüm 14)
  block_resources: [image, media, font]   # page.route ile tür bazlı; stylesheet engellenmez (bkz. bölüm 14)
  block_ads: true
  blocked_domains: [google-analytics.com, doubleclick.net]
  solve_cloudflare: auto          # auto: yalnız Cloudflare işareti görülünce açılır

detect:
  block_statuses: [403, 429, 503]
  min_body_bytes: 512
  markers: []                     # varsayılan imzalara eklenecek metinler
  captcha_solver: none            # none | manual(arayüz)

pages:
  listing:
    items: null                   # bu sayfa öğe üretmiyor
    follow:
      - css: "article.product_pod h3 a::attr(href)"
        page: detail
        carry:                    # bu sayfadan çocuk sayfanın satırına taşınacak alanlar
          category: { css: "div.page-header h1::text" }
    pagination:
      type: next_link             # next_link | query_param | infinite_scroll
      css: "li.next a::attr(href)"
      max_pages: 50
  detail:
    expect: { css: "div.product_main" }   # yoksa sayfa "engelli/bozuk" sayılır
    items:
      selector: null              # null: sayfa başına tek öğe; css/xpath: tekrar eden kart
      fields:
        title: { css: "div.product_main h1::text" }
        price: { css: "p.price_color::text", regex: "([0-9.,]+)", type: float, decimal: ".", default: null }
        stock: { xpath: "normalize-space(//p[contains(@class,'availability')])" }
        tags:  { css: "ul.breadcrumb li a::text", many: true }
        description: { css: "#product_description + p", clean: [strip_html, collapse_ws] }

output:
  dir: output
  filename: "{job}_{date}.csv"    # {job} {date} {time} yer tutucuları
  encoding: utf-8-sig             # utf-8 | utf-8-sig
  delimiter: ";"                  # "," | ";"
  quoting: minimal                # minimal | all
  list_mode: join                 # join | json
  join_sep: " | "
  include_meta: true              # _url, _scraped_at sütunları
  rotate_rows: 100000             # 0 = bölme yok; aşınca _part002 ...
  flush_rows: 50
  flush_seconds: 5
  escape_formulas: true           # = + - @ ile başlayan sayısal olmayan metne ' öneki (Excel formül enjeksiyonu)
  dedup_key: [title]              # alan adları; boşsa _url
```

Pagination türleri:
- `next_link`: seçicideki link aynı sayfa türüyle kuyruğa eklenir.
- `query_param`: `{param: page, start: 1, step: 1, max: 100, stop_when_empty: true}`; sayfada öğe/follow linki
  çıkmayınca durur.
- `infinite_scroll` (tarayıcı zorunlu): `{item_selector: ".quote", max_scrolls: 30, wait_ms: 1000}`; öğe sayısı
  artmayana veya `max_scrolls`'a kadar kaydırır, sonra tek bir yanıt olarak çıkarım yapılır.

`carry`: follow kuralında tanımlanan alanlar (aynı alan kuralı sözdizimi) ebeveyn sayfadan çıkarılır, çocuk isteğin
`meta`'sında SQLite'a yazılır (resume'da korunur) ve çocuk sayfanın her satırına sütun olarak eklenir; aynı adlı alan
varsa çocuk sayfanınki kazanır. Torunlara da aktarılır. CSV sütunları: tüm sayfa türlerindeki `fields` + `carry`
adlarının YAML'daki ilk görülme sırası.

Sayfa aksiyonları (tarayıcı, sayfa türü başına `actions:` listesi, sırayla): `scroll: {times, wait_ms}`,
`click: <css>` (yoksa atla), `wait_for: <css>`, `wait_ms: <int>`. Bunlar tek bir `page_action` fonksiyonuna derlenir.

Alan kuralları: tam olarak biri `css` | `xpath` | `regex` (yalnız `regex` ise ham HTML'e uygulanır; seçiciyle birlikte
ise seçilen metne, ilk grup alınır). `many: true` → liste. `clean` varsayılanı `[strip, collapse_ws]`; seçenekler
`strip`, `collapse_ws`, `strip_html`. `type`: `str|int|float|bool`; `float` için `decimal: "," | "."`
(diğer ayraç binlik sayılır ve silinir). Değer bulunamaz veya dönüşüm başarısızsa `default` (vars. boş) yazılır ve
uyarı sayacı artar. `required: true` alan boşsa öğe atlanır ve "atlanan" sayılır.

Doğrulama (Pydantic, çalıştırmadan önce, satır/alan adıyla anlaşılır hata): `items.selector` varsa `dedup_key`
zorunlu (aynı URL'de çok öğe olur); `infinite_scroll` + `engine: http` reddedilir; `follow.page` / `start_page`
tanımlı türleri göstermeli; `scrapy`/`crawl4ai` seçilirse "henüz uygulanmadı, arayüz: engines/base.py" hatası.

## 8. Ortam (.env)

```
PROXIES_DATACENTER=http://user:pass@1.2.3.4:8000,http://...     # liste (ayrı IP'ler)
PROXIES_ISP=file:./proxies/isp.txt                              # dosya (satır başına bir adres)
PROXIES_RESIDENTIAL=gateway:http://user-session-{session}:pass@gate.example.com:7000   # dönen gateway
# PROXIES_X=api:https://provider/list?key=...                   # GET → satır listesi veya JSON dizi
PROXY_API_REFRESH=600
LOG_LEVEL=INFO
LOG_FORMAT=text                                                 # text | json
```
Bir havuz değişkeni virgülle ayrılmış birden çok kaynak alabilir; `file:`, `api:`, `gateway:` önekleri karıştırılabilir.
Kullanıcının şu an proxy sağlayıcısı yok: varsayılan `pool: none`, `.env.example`'da yalnız örnekler (yorum satırı);
proxy kodu sahte adreslerle birim testlerinde doğrulanır.

İki proxy türü de desteklenir:
- **Statik** (önek yok, `file:`, `api:`): her adres ayrı bir IP. Soğuma/kara liste/health check adres başınadır.
- **Gateway** (`gateway:`): tek adres, IP'yi sağlayıcı arkada döndürür.
  - `{session}` yoksa: her istek zaten yeni IP alır. 403/429/503 gateway'i soğutmaz, "proxy değiştir" adımı =
    bekleyip yeniden denemek. Yalnız bağlantı hataları ve health check gateway'in kendisini soğutur. `sticky` seçilirse
    başlangıçta uyarı verilir (sağlayıcı oturumsuz sticky desteklemez).
  - `{session}` varsa: birim **oturum kimliğidir**. Sticky anahtarı (alan adı) başına rastgele bir kimlik üretilir
    ve adrese yerleştirilir; engelde o kimlik atılır, yenisi üretilir ("proxy değiştir"). Kimlik başına sayaç tutulur,
    `max_failures` gateway'in kendisine değil kimliğe uygulanır.

## 9. Bileşen davranışları

**StateStore (SQLite, `state/<job>.sqlite`, WAL):**
- `requests(fp PK, url, page, depth, engine, status[pending|in_progress|done|failed], attempts, next_try_at, meta, error, updated_at)`
- `seen_items(key PK)` — dedup önbelleği
- `run(key PK, value)` — görev alan şeması özeti, CSV dosya yolları, sayaçlar.
- `fp` = `w3lib` ile kanonik URL (fragment yok, query sıralı) + sayfa türü. Visited = `fp` var.
- Resume'da `in_progress` → `pending`.

**Çökmeye dayanıklı yazma sırası (anti-hedef için kritik):** bir sayfa işlendiğinde (1) yeni öğeler `seen_items`'a
karşı süzülür, (2) CSV'ye eklenir ve gerekiyorsa flush+fsync edilir, (3) tek transaction'da yeni dedup anahtarları
+ çocuk istekler + sayfanın `done` durumu commit edilir. Resume açılışında **CSV doğruluk kaynağıdır**: son CSV
dosyasının sonundaki yarım kayıt (çökmede kesilmiş) kesilip atılır, tüm parça dosyalarındaki dedup anahtarları
okunup `seen_items` ile birleştirilir. Böylece (2) ile (3) arasında çökülse sayfa yeniden çekilir ama satırları
tekrarlanmaz; hiçbir satır kaybolmaz. Not: flush'lanmamış tampon çökmede kaybolur ama o sayfalar da commit
edilmediği için yeniden taranır — bu yüzden bir sayfanın commit'i, o sayfanın satırları flush edilmeden yapılmaz.

**Çalışma modları:**
- varsayılan: state yoksa yeni koşu. State varsa **durur** ve `--resume` veya `--fresh` ister (yanlışlıkla üzerine
  yazmayı önler).
- `--resume`: kaldığı yerden; görev alanları (sütunlar) değiştiyse reddeder (CSV başlığı uyuşmaz).
- `--fresh`: state'i sıfırlar, **mevcut CSV'yi silmez**, yeni dosya adı üretir (çakışırsa `_2` eki).
- `--max-pages N`: N sayfa çekince temiz kapanır (resume edilebilir).
- `--dry-run`: state ve CSV'ye yazmaz; vars. 3 sayfa (`--max-pages` ile değişir), çıkarılan öğeleri tablo olarak
  konsola, hangi motor/proxy kullanıldığını ve engel tespitlerini loglar.

**DomainLimiter:** alan adı başına eşzamanlılık semaforu + istekler arası `min_delay ± jitter`. Yavaşlatma çarpanı
engelde ×2 (üst sınır 16), her başarılı istekte kademeli 1'e döner. 429 + `Retry-After` → alan adı o süre bekler.
robots.txt (`protego`) alan adı başına bir kez HTTP motoruyla çekilir, önbelleğe alınır; izin yoksa URL `skipped`
(sebep: robots); `Crawl-delay` varsa `min_delay` en az o olur. `robots_txt: false` ile kapanır.

> Değişiklik notu (2026-12-19, gateway denemesinden sonra): robots.txt ağ hatası, 429 veya 5xx ile alınamazsa 3 kez denenir; başarısız istek proxy'ye bildirilir, böylece sonraki deneme başka proxy/oturum kullanır. Yine alınamazsa RFC 9309 §2.3.1.4'e göre site tamamen yasak sayılır; sayfalar `skipped` değil `failed` (`robots_unreachable`) olur ve `--resume` yeniden dener. 4xx (429 hariç) hâlâ "her yere izin" demektir.

**ProxyManager:** kaynaklardan havuz yükler (liste/dosya/API/gateway; gateway kuralları bölüm 8). Seçim:
`round_robin`, `random`, `sticky` (alan adı başına aynı proxy, soğuyana kadar). Statik adreslerde hata (403/429/503, timeout, proxy bağlantı hatası) → `cooldown × 2^(ardışık-1)`
soğuma; `max_failures` ardışıkta kara liste. Başarı ardışık sayacı sıfırlar. Health check: aralıkla tüm proxy'lere
sınırlı eşzamanlılıkla istek; düşenler soğumaya, geçen kara listeliler geri. Hepsi soğumadaysa en erken açılacak
olanı bekler (log uyarısı). Proxy yoksa doğrudan bağlantı. Kullanım/hata sayısı proxy başına tutulur; log/özette
`user:pass` maskelenir.

**Engine arayüzü:** `async start()`, `async fetch(FetchRequest) -> FetchResult`, `async close()`.
`FetchRequest`: url, method, headers, cookies, proxy, timeout, actions/page_action, wait_for, solve_cloudflare.
`FetchResult`: status, url (son), headers, html (str), elapsed, engine adı, Scrapling `Response` (seçiciler için).
Scrapling'in kendi retry'ı kapatılır (`retries=1`); retry'ı Runner yönetir.
- `http`: tek `FetcherSession` (impersonate=chrome, stealthy_headers=True), istek başına `proxy`.
- `browser`: görev başına tek `AsyncStealthySession` (headless, block_ads, blocked_domains; Scrapling'in
  `disable_resources` bayrağı **kullanılmaz**, CSS'i de engelleyip sonsuz kaydırmayı bozuyor); istek başına
  `page_action`, `page_setup`, `wait_selector`, `network_idle`, `solve_cloudflare`. Kaynak engelleme `page_setup`
  içinde `page.route("**/*", ...)` ile `block_resources` listesindeki `resource_type`'lar için `abort`, diğerleri
  `fallback` (Scrapling'in `block_ads`'i ile birlikte çalıştığı doğrulandı). Scrapling 0.5.4'te
  iki kip var (kaynak: `engines/_browsers/_base.py` `_page_generator`, `_stealth.py` `_create_context`):
  - **Proxy yok** (`proxy.pool: none`): kalıcı context; çerezler (Cloudflare izni dahil) korunur, `max_pages=max_tabs`.
  - **Proxy var**: istek başına proxy ancak oturum bir `ProxyRotator` ile kurulursa çalışır (yoksa "Browser not
    initialized for proxy rotation mode" hatası). Bu kipte her istek yeni bir context açıp kapatır, çerezler
    istekler arası taşınmaz ve `max_pages` aşılınca Scrapling **beklemez, `RuntimeError` fırlatır** (proxy'siz kipte
    bekler). Çözüm (yalnız açık API): oturum ProxyManager havuzundan bir `ProxyRotator` ile kurulur ama her fetch'e
    ProxyManager'ın seçtiği proxy açıkça `proxy=` olarak verilir; `max_pages=max_tabs` ve aynı boyutta kendi
    semaforumuz her fetch'i sarar (doğrulandı); **çerez kavanozu** tutulur: `page_setup` içinde
    `page.context.add_cookies(...)`, `page_action` sonunda `page.context.cookies()` ile güncellenir (standart
    Playwright çağrıları).
  - Kavanoz anahtarı `(alan adı, proxy)`; o proxy için kayıt yoksa **aynı alan adının en son alınan kavanozu**
    denenir. Gerekçe (bölüm 14): alıştırma sitesinde bir IP'de alınan Cloudflare izni farklı IP'de de kabul edildi;
    bu `{session}`'sız gateway'i de Cloudflare'de kullanılabilir kılar. İzni IP'ye bağlayan sitelerde ödünç çerez
    reddedilir → normal engel akışı → o proxy için yeniden çözülür (tek ek istek maliyeti; proxy'ler birbirinin
    kaydını ezmez).
  - `solve_cloudflare` açık fetch'lerde Scrapling `timeout` 90 sn (işlem başına; toplam süreyi sınırlamıyor: Windows'ta
    90 sn timeout ile çözüm 122 sn sürüp başarılı oldu) + Runner'da `asyncio.wait_for` ile **toplam 180 sn** sınırı.
    Ölçülen çözüm süreleri: Mac 14–17 sn, Linux x86 ~24 sn, Docker x86 ~24 sn, Mac'te Docker arm64 ~62 sn, Windows 25 ve
    122 sn. Cloudflare'li sitelerde hız, çözümün değil izin çerezinin yeniden kullanımından gelir (0,2–1,9 sn).
  - `recycle_after` (vars. **150**) sayfadan sonra yeni fetch'ler bekletilir, açık sayfalar biter, oturum kapatılıp
    yeniden açılır; kalıcı context'te çerezler önce `context.cookies()` ile alınıp yeni oturuma `page_setup`
    üzerinden verilir. Gerekçe (bölüm 14): yenilemesiz tarayıcının kendi belleği (anon) sayfa başına ~1 MB büyüyor;
    150'de bir yenilemeyle sabit ~1 GB ve daha hızlı.

**Detector:** engel = durum `block_statuses`'ta, gövde `min_body_bytes`'tan kısa, `expect` seçicisi yok, ya da
imza eşleşmesi. CAPTCHA = imzalardan biri (vars.: `cf-chl`, `challenge-platform`, `cf-turnstile`, `Just a moment...`,
`g-recaptcha`, `h-captcha`, `px-captcha`, `datadome`, `Attention Required`). Cloudflare imzası ayrıca işaretlenir:
durum 403/503 **ve** (`cf-mitigated: challenge` header'ı veya `challenge-platform` / `Just a moment` metni). Header tek
başına yetmez: çözülmüş 200 yanıtta da `cf-mitigated: challenge` görüldü.

> **Değişiklik notu (2026-12-19, son inceleme):** Yerleşik CAPTCHA imzaları artık yalnızca yanıt zaten şüpheliyken
> aranır: durum ≥ 400, gövde `min_body_bytes`'tan kısa ya da `expect` tanımlı ve eşleşmiyor. Gerekçe: gerçek sitelerin
> normal 200 sayfalarında bu imzalar bulunuyor (Cloudflare'in eklediği `/cdn-cgi/challenge-platform/scripts/jsd/main.js`,
> bülten formundaki `g-recaptcha`, DataDome'un etiket betiği `datadome`); böyle her sayfa ilk denemede
> `captcha_unsolved` ile kalıcı olarak başarısız oluyordu ve hiçbir YAML ayarı bunu önleyemiyordu. Bu yüzden README her
> sayfa türüne `expect` yazmayı önerir. Değişmeyenler: kullanıcının `detect.markers` imzaları her sayfada aranır;
> Cloudflare kuralı (403/503 ve header ya da gövde imzası) aynıdır. Aynı turda: `block_statuses` dışındaki ≥ 500
> durumlar `server_error` olur, timeout gibi yeniden denenir (bekleme + proxy değişimi, motor yükseltmesi yok) ve
> denemeler bitince `failed` olur; engel ya da 404/410 olmayan diğer ≥ 400 durumlar çıkarım yapılmadan, yeniden
> denenmeden `http_<n>` sebebiyle `failed` olur. CAPTCHA tespiti, yükseltme mümkünken engel gibi işlenir (proxy
> değişimi, sonra tarayıcı); `CaptchaSolver` yalnızca yükseltme kalmadığında (zaten tarayıcıda ya da sayfa motoru
> `http`'ye zorlanmış) çağrılır. Bu, aşağıdaki Escalation sırasıyla uyumludur.

**Escalation (istek başına, `retry.max_attempts` içinde):** her yeniden denemede üstel bekleme + tam jitter ve alan
adı yavaşlatılır; ayrıca sırayla: 1) proxy değiştir (eskisi soğur) → 2) `auto` ise tarayıcıya yükselt (Cloudflare
işaretliyse `solve_cloudflare`) → 3) CAPTCHA ise `CaptchaSolver.solve(context)`; `none` çözücü "çözülemedi" döner →
`failed` (sebep kaydedilir). Timeout/bağlantı hatası: bekle + proxy değiştir, motor yükseltme yok.

**CaptchaSolver arayüzü:** `async solve(page_url, html, engine_ctx) -> SolveResult(solved: bool, cookies, notes)`.
`none` ve iskelet `manual` (human-in-the-loop için yer; bu sürümde "uygulanmadı").

**Kapanış:** SIGINT/SIGTERM → yeni istek alınmaz, açık istekler `grace` (vars. 30 sn) içinde bitirilir, CSV flush,
`in_progress` → `pending`, tarayıcı kapanır, özet basılır. İkinci Ctrl+C → hemen çıkış (yazma sırası sayesinde state
yine tutarlı). Windows'ta `loop.add_signal_handler` yok → `signal.signal` yedeği (CI'da Windows'ta doğrulandı).

**Metrikler ve log:** sayfa başarılı/başarısız/atlanan (sebepli), öğe yazılan/tekrar atlanan/zorunlu alan eksik,
durum kodu dağılımı (403/429 ayrı), engel ve CAPTCHA sayısı, motor yükseltme sayısı, proxy başına hata oranı
(maskeli), sayfa süresi ort/p50/p95, toplam süre. Konsolda tablo + `output/<job>_<date>_summary.json`. Log:
stdlib `logging`, `LOG_FORMAT=json` ile satır başına JSON; her kayıtta `job`, `url`, `engine`, `proxy`(maskeli),
`attempt`. **Windows konsolu:** CLI açılışta `sys.stdout`/`sys.stderr`'i `reconfigure(encoding="utf-8",
errors="replace")` yapar; log dosyası `encoding="utf-8"` ile açılır. Gerekçe: CI'da Windows konsolu `cp1252` çıktı ve
Türkçe karakter (`ş`, `ı`, `ğ`) basmak `UnicodeEncodeError` ile çöktü (bölüm 14).

**CSV Exporter (`Exporter` arayüzü: `open(resume)`, `write(rows)`, `flush()`, `close()`):**
- Sütun sırası YAML'daki alan sırası (+ `include_meta` ise `_url`, `_scraped_at`).
- Başlık yalnız yeni (boş) dosyada yazılır; `utf-8-sig` BOM yalnız dosyanın başında olur. Python boş olmayan
  dosyaya `utf-8-sig` ile eklerken BOM'u tekrar yazmaz (macOS'ta doğrulandı, Windows'ta CI ile); test bunu korur.
- `csv` modülü; `newline=""`, ayraç ve tırnaklama ayardan; çok satırlı alan, virgül, çift tırnak güvenli.
- Liste → `join` veya JSON string; dict → her zaman JSON string.
- Tampon: `flush_rows` veya `flush_seconds`'tan hangisi önce dolarsa flush + `os.fsync`.
- `rotate_rows` aşılınca yeni parça dosya; tüm parça yolları state `run` tablosunda.
- `escape_formulas`: sayı olarak ayrıştırılamayan ve `= + - @ \t \r` ile başlayan metne `'` öneki.

## 10. Docker

- `python:3.12-slim` tabanlı; `ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, root olarak `pip install .` +
  `scrapling install` (Chromium ve sistem bağımlılıkları) + `chmod -R a+rX /ms-playwright`, sonra root olmayan
  kullanıcıya geçiş (`useradd` + `USER`). Bu sırayla tarayıcının root olmayan kullanıcıyla açıldığı doğrulandı;
  aksi halde tarayıcı root'un ev dizinine kurulur ve uygulama kullanıcısı bulamaz. İmaj ~2,3 GB (Chromium dahil).
  Aynı tarif linux/arm64 (Mac) ve linux/amd64 (GitHub Actions) üzerinde doğrulandı.
- `docker-compose.yml`: `jobs/`, `output/`, `state/`, `logs/` volume; `env_file: .env`; `mem_limit: 2g`,
  `cpus: 2`, `shm_size: 1g` (Chromium /dev/shm), `stop_grace_period: 40s` (SIGTERM → temiz kapanış). 4 sekme +
  `recycle_after: 150` ile ölçülen tepe ~1,1 GB, 2 GB sınırı yeterli;
  `command: ["scraper", "run", "jobs/example_job.yaml"]`, görev `docker compose run scraper run jobs/x.yaml --resume`
  ile değiştirilebilir.

## 11. Testler

Ağ ve tarayıcı gerektirmeyen `pytest` testleri:
- CSV: Türkçe karakter + `utf-8-sig` BOM'un yalnız bir kez yazılması (resume ile ekleme), `;` ayraç, tırnak/virgül/
  çok satır, liste düzleştirme, rotasyon, yarım son kaydın resume'da kesilmesi, formül kaçışı.
- Dedup/state: resume'da CSV'den anahtar uzlaştırma; (2)-(3) arası çökme simülasyonunda tekrar/kayıp olmaması;
  `in_progress` → `pending`.
- Proxy: soğuma süresinin ikiye katlanması, kara liste, sticky, maskeleme (zaman enjekte edilir); gateway
  `{session}`'sız engelde soğumaması, `{session}`'lı engelde yeni kimlik üretmesi; kaynak öneklerinin ayrıştırılması.
- Çıkarım: sabit HTML üzerinde css/xpath/regex, temizlik, tip/ondalık, default, `many`, `required`.
- Config: doğrulama kuralları (bölüm 7) anlaşılır hata veriyor.
- Uçtan uca: stdlib `http.server` ile yerel 3 sayfalık katalog (liste + sayfalama + detay, biri 403 dönüyor) →
  `http` motoruyla koşu, kesme + `--resume`, CSV içeriği beklenenle aynı.
Tarayıcı yolu README'deki elle doğrulama adımlarıyla test edilir (`jobs/example_scroll.yaml` → 100 satır,
`jobs/example_cloudflare.yaml` → engel tespiti + tarayıcıya yükseltme + 1 satır). Bölüm 14'teki beklenen değerler
kabul ölçütüdür.

**CI (GitHub Actions, depo: github.com/bestamibakir/scrapp, public):** her push ve PR'da `pytest` (ağsız) üç işletim
sisteminde (`ubuntu-latest`, `windows-latest`, `macos-latest`, Python 3.12) + Docker imajının derlenmesi. Ağ ve
tarayıcı gerektiren duman testi (bölüm 14'teki kontrollerin üç örnek görevle yapılanı) ayrı bir iş olarak yalnız elle
tetiklenir (`workflow_dispatch`), çünkü dış sitelere bağlı ve yavaş. `actions/checkout@v5`, `actions/setup-python@v6`
(v4/v5 Node 20 uyarısı veriyor). Ana dal `main`; denemeler `spike/platform-check` dalında kaldı.

## 12. Kararların sahibi

Kullanıcının verdiği: tüm `project.md` gereksinimleri; hedef site türleri (hepsi); yaklaşımın seçimini tasarımcıya
bıraktı → B; statik IP listesi ve gateway proxy'lerin ikisi de desteklenecek; şu an proxy sağlayıcısı ve Cloudflare'li
test sitesi yok.

Tasarımcının kararları (değiştirilebilir): `auto` motor ve alan adı bazlı kalıcı yükseltme; Playwright'ın ayrı
adaptör olmaması; Scrapy/Crawl4AI/manual CAPTCHA/JSONL'ın iskelet kalması; state varken `--resume`/`--fresh`
zorunluluğu; `--fresh`'in CSV silmemesi; CSV'nin resume'da doğruluk kaynağı olması; formül kaçışının varsayılan açık
olması; kaynak engellemenin `page.route` ile tür bazlı yapılması (Scrapling'in bayrağı CSS'i engelleyip sonsuz
kaydırmayı bozuyor); Cloudflare örnek görevi; `{session}` sticky yer tutucusu;
health check varsayılan URL'si; argparse; sayfalar arası alan taşıma (`carry`) — genel amaçlı hedef ve "kod
değiştirmeden" anti-hedefi gerektiriyor; proxy'li tarayıcıda `(alan adı, proxy)` anahtarlı çerez kavanozu ve alan
adının son kavanozunu ödünç deneme; `recycle_after: 150` ve Cloudflare çözümünde toplam 180 sn sınırı (ölçümlere göre);
Windows konsolu için UTF-8 yeniden yapılandırma; CI kapsamı (ağsız testler her push'ta, ağlı duman testi elle).

## 13. Kurucuya bırakılanlar

Modüllerin iç yapısı, Scrapling çağrılarının tam parametreleri (0.5.4 açık API'si içinde), tarayıcı yenileme
mekanizmasının ayrıntısı, metrik tablo biçimi, testlerin dosya düzeni, README'nin dili ve ayrıntısı; ayrıca
sayfalama derinliğinin `max_depth` ile ilişkisi, `failed` sayfaların resume'da ele alınışı, dedup kenar durumları,
"daha fazla yükle" butonu (`actions: click` ile) ve sanal (virtualized) listelerde kaydırma sırasında birden çok
anlık görüntü alma.

## 14. Denemeyle doğrulananlar (2026-12-19, Scrapling 0.5.4, macOS + GitHub Actions, geçici ortam)

Atılacak deneme betikleriyle, gerçek sitelere karşı:

| Konu | Sonuç |
|---|---|
| HTTP (`FetcherSession`, impersonate=chrome) | books.toscrape.com 200, ~1 sn; `::text`, `::attr()`, `re_first`, `xpath(normalize-space)` çalışıyor; tek oturumda 4 eşzamanlı istek 0,34 sn; 404 istisna değil, `status` olarak dönüyor. |
| Tarayıcı, JS sayfası | quotes.toscrape.com/js `wait_selector` ile 10/10 öğe, ~1,4 sn. Kalıcı kipte `max_pages` aşılınca bekliyor (hata yok). |
| Sonsuz kaydırma | `page_action` ile `window.scrollTo` döngüsü: 100/100 öğe. **`disable_resources=True` ile 10'da kalıyor** (CSS engelleniyor) → kararımız `page.route` ile yalnız image/media/font; bu kurulumla `block_ads` açıkken 100/100. |
| Proxy (iki yerel proxy) | HTTP istek başına `proxy=` çalışıyor. Tarayıcı rotator kipinde açık `proxy=` çalışıyor; `page_setup`/`page_action` ile proxy başına çerez kavanozu: aynı proxy'de çerez geri geliyor, diğerinde boş. Rotator kipinde `max_pages` aşımı `RuntimeError`; `max_pages` boyutunda semaforla 8/8 başarılı. |
| Cloudflare (scrapingcourse.com/cloudflare-challenge, alıştırma sayfası) | HTTP: 403, başlık "Just a moment...", `cf-mitigated: challenge`, `challenge-platform`. Tarayıcı çözmesiz: 403. `solve_cloudflare=True`: 200, ~16–17 sn, `cf_clearance` çerezi. Aynı kalıcı context'te 2. ziyaret: 200, 0,3 sn. Rotator kipinde proxy P1 ile çözüp kavanozdan yeni context'e verince: 200, 1,3 sn; kavanozsuz P2: 403. |
| Farklı IP'li proxy'ler (iki geçici Tor container'ı, farklı çıkış IP'leri) | Cloudflare: HTTP 403; P1'de çözüm 200, ~27 sn; P1 kavanozu P1'de 200 (3,5 sn) **ve farklı IP'li P2'de de 200 (1,9 sn)**; kavanozsuz P2 403. Bu sitede izin IP'ye bağlı değil (site ayarına göre değişebilir) → kavanoz anahtarı kararı. |
| Docker (python:3.12-slim, linux/arm64, 2 GB / 2 CPU / 1 GB shm, root olmayan kullanıcı) | Kurulum ve tarayıcı çalışıyor; sonsuz kaydırma 100/100; tür bazlı engelleme çalışıyor. Cloudflare çözümü ~62 sn (CPU sınırı kaldırılınca da ~62 sn; Mac'te ~16 sn); aynı context'te 2. ziyaret 0,7 sn. İmaj 2,29 GB. |
| Uzun koşu belleği (books.toscrape.com, 600 gerçek sayfa, 4 sekme) | Mac: 0 hata, 6,2 sayfa/sn. Container (cgroup ölçümü): yenilemesiz toplam 1.042 → 1.671 MB, artan kısım tarayıcının kendi belleği (anon 861 → 1.446 MB), önbellek değil; kapatınca 257 MB. 150 sayfada bir yenilemeyle 950–1.060 MB'ta sabit ve 4,7 → 5,4 sayfa/sn. |

| GitHub Actions: Windows (`windows-latest`), Linux x86 (`ubuntu-latest`), Docker linux/amd64 (2 GB / 2 CPU / 1 GB shm, root olmayan); 3 çalışma, hepsi başarılı | Her üçünde: HTTP statik + Cloudflare tespiti (403 + `cf-mitigated`), JS sayfası 10/10, sonsuz kaydırma + tür bazlı engelleme 100/100 (~12 sn), Cloudflare çözümü 200, izin yeniden kullanımı 0,2–0,3 sn, tarayıcı kapat-aç çalışıyor, SQLite WAL, CSV `utf-8-sig` ekleme tek BOM + CRLF + çok satır doğru. Cloudflare çözümü: Linux ~24 sn, Docker amd64 ~24 sn, Windows 25 ve 122 sn. **Windows:** konsol `cp1252`, Türkçe karakter basmak `UnicodeEncodeError` (→ bölüm 9 kararı); `loop.add_signal_handler` yok, `signal.signal` yedeği çalışıyor. Deneme kodu: `spike/platform-check` dalı. |

Doğrulanmayanlar: ticari residential/ISP proxy'ler (farklı IP davranışı Tor ile denendi); Mac'te Docker arm64'teki
yavaş Cloudflare çözümünün nedeni (x86'da yok; görüntülü tarayıcı denemesi takıldı, yarım bırakıldı); ağır SPA
sitelerinde bellek profili (ölçüm basit bir katalog sitesinde); Windows'ta uzun koşu belleği.
