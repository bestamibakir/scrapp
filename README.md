# scraper

YAML ile tanımlanan, kendi sunucunuzda çalışan web kazıma çerçevesi. Bir görev dosyası (`jobs/*.yaml`) yazarsınız; çerçeve sayfaları gezer, alanları çıkarır ve Excel'de doğrudan açılan bir CSV üretir. Kod yazmaya gerek yoktur.

Özellikler: HTTP ve tarayıcı (Chromium) motorları, sayfalama (sonraki link, `?page=N`, sonsuz kaydırma), proxy havuzu ve rotasyonu, Cloudflare/engel tespiti ve tarayıcıya yükseltme, kaldığı yerden devam (`--resume`), alan adı başına hız limiti, robots.txt, Türkçe mesajlar.

## Kurulum

Python 3.12 gerekir.

```bash
git clone <depo-adresi>
cd <depo-klasoru>
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
scrapling install                # Chromium ve sistem bağımlılıkları (tarayıcı motoru için)
```

Geliştirme ve testler için: `pip install -e ".[dev]"` ve `python -m pytest` (ağ gerektirmez).

## İlk görev

Önce `--dry-run` ile çıktının nasıl görüneceğine bakın (dosya yazmaz, tabloyu ekrana basar):

```bash
scraper run jobs/example_job.yaml --dry-run --max-pages 2
```

Sonra gerçek koşu:

```bash
scraper run jobs/example_job.yaml
```

CSV `output/` altına, durum veritabanı `state/` altına, günlükler `logs/` altına yazılır. Bu üç klasör ve proxy dosyası yolları, komutu çalıştırdığınız klasöre görelidir.

## Komut ve modlar

```
scraper run GÖREV.yaml [--resume | --fresh] [--max-pages N] [--dry-run] [--log-level DEBUG|INFO|WARNING|ERROR]
```

- Bu görev için daha önce kaydedilmiş durum varsa `--resume` veya `--fresh` vermeniz zorunludur.
- `--resume`: kaldığı yerden devam eder; CSV'ye mükerrer satır eklenmez. Görevdeki sütun kümesi değiştiyse `--resume` reddedilir. Başarısız sayfalar deneme hakları sıfırlanarak yeniden denenir (ör. site çöktüğü için düşen sayfalar ve arkalarındaki sayfalar); kalıcı sebepler yeniden denenmez: engel durumu olmayan 4xx (`http_404`, `http_401` …), robots.txt yasağı ve çözülemeyen CAPTCHA. robots.txt alınamadığı için düşen sayfalar (`robots_unreachable`) yeniden denenir.
- `--fresh`: sıfırdan başlar. Eski CSV silinmez; yeni dosya yazılır (`local.csv` varsa `local_2.csv`).
- `--max-pages N`: en fazla N sayfa getirir (deneme için).
- `--dry-run`: CSV yazmadan ilk satırları tablo olarak gösterir.

Çıkış kodları: `0` başarılı, `1` hata (ör. `Hata: Tüm proxy'ler kara listede`; `--resume` ile devam edilebilir), `2` kullanım/görev dosyası hatası, `3` devam/yeni başlama kararı gerekli veya durum çakışması, `130` kullanıcı durdurdu.

Aynı görevi aynı anda iki kez çalıştırmayın (ör. iki terminalde ya da yerelde ve Docker'da aynı `state/` ile): kilit dosyası yoktur, iki koşu aynı durum veritabanına ve CSV'ye yazar.

Durdurma: Ctrl+C veya SIGTERM'de yeni sayfa alınmaz, uçuştaki sayfalar için en fazla 30 sn beklenir, durum kaydedilir ve `130` ile çıkılır. İkinci Ctrl+C anında çıkar. Sonra `--resume` ile devam edebilirsiniz.

## Görev dosyası (YAML) başvurusu

Adım adım anlatım, tarifler ve sık hatalar: [Görev dosyası yazma rehberi](docs/gorev-dosyasi-rehberi.md). Tam örnek: `jobs/example_job.yaml`. Özet:

| Bölüm | Anlamı |
|---|---|
| `name` | Dosya adları ve durum için ad (`[a-z0-9_-]`) |
| `engine` | `auto` (HTTP, engel görülürse tarayıcı) / `http` / `browser` (= `playwright`) / `scrapy`, `crawl4ai` (iskelet, henüz yok) |
| `start_urls`, `start_page`, `allowed_domains` | Başlangıç adresleri, ilk sayfa türü, gezilebilecek alan adları |
| `max_depth`, `concurrency`, `per_domain_concurrency`, `timeout` | Derinlik, eşzamanlılık, istek zaman aşımı |
| `rate_limit` | `min_delay`, `jitter` (saniye, alan adı başına) |
| `robots_txt`, `retry`, `headers`, `cookies` | robots.txt saygısı (ağ/sunucu hatasında 3 kez, her seferinde yeni proxy ile denenir; yine alınamazsa o sitenin sayfaları taranmaz, `robots_unreachable` ile başarısız sayılır), üstel geri çekilmeli yeniden deneme, ek başlık/çerez |
| `proxy` | `pool` (`none`/`datacenter`/`isp`/`residential`), `rotation` (`round_robin`/`random`/`sticky`), `cooldown`, `max_failures`, `health_check` |
| `browser` | `headless`, `max_tabs`, `recycle_after`, `block_resources`, `block_ads`, `blocked_domains`, `solve_cloudflare` |
| `detect` | `block_statuses`, `min_body_bytes`, `markers`, `captcha_solver` (`none`/`manual`). `block_statuses` dışındaki 5xx yanıtlar bekleyip proxy değiştirerek yeniden denenir; diğer 4xx yanıtlar (`404`, `401` …) yeniden denenmeden başarısız sayılır |
| `pages` | Sayfa türleri; her biri `items`, `follow`, `pagination`, `expect`, `actions` içerebilir |
| `output` | `dir`, `filename`, `encoding`, `delimiter`, `quoting`, `list_mode`, `join_sep`, `include_meta`, `rotate_rows`, `flush_rows`, `flush_seconds` (CSV'ye kaç satırda / kaç saniyede bir yazılacağı; hangisi önce dolarsa), `escape_formulas`, `dedup_key` |

Sayfa türleri:

- `items.selector`: boşsa sayfa başına tek öğe; `css`/`xpath` verilirse tekrar eden kart. Kart seçilirse `output.dedup_key` zorunludur.
- `items.fields`: `css` ile `xpath` birlikte verilemez; `regex` tek başına (ham HTML'de) ya da `css`/`xpath` ile birlikte (seçilen metinde) kullanılabilir; en az biri gerekir. Ek olarak `many`, `clean` (`strip`, `collapse_ws`, `strip_html`), `type` (`str|int|float|bool`), `decimal`, `default`, `required`.
- `follow`: `{css, page, carry}`; bulunan linkler `page` türüyle kuyruğa girer. `carry` ebeveyn sayfadan alınan alanları çocuk satırına taşır.
- `pagination`: `max_pages` (varsayılan 50) sayfadan sonra durur. Türler: `next_link` (`css`, `max_pages`), `query_param` (`param`, `start`, `step`, `max`, `stop_when_empty`) veya `infinite_scroll` (`item_selector`, `max_scrolls`, `wait_ms`; tarayıcı gerekir).
- `actions` (tarayıcı): sırayla `scroll`, `click`, `wait_for`, `wait_ms`.
- `expect`: her sayfa türüne bir `expect` seçicisi yazmanız önerilir (ör. ürün sayfasında `div.product`). Sayfa beklenen içeriği taşımıyorsa engel sayılır ve yeniden denenir. CAPTCHA imzaları (`g-recaptcha`, `challenge-platform`, `datadome` …) normal sayfalarda da bulunabildiği için yalnızca yanıt zaten şüpheliyken (durum ≥ 400, gövde `min_body_bytes`'tan kısa ya da `expect` eşleşmiyor) aranır; `expect` olmadan CAPTCHA sayfası çoğu zaman yakalanamaz.

Görev dosyası çalışmadan önce doğrulanır; hatalar satır/alan adıyla bildirilir.

## Proxy (.env)

Varsayılan `pool: none` (proxy yok). Proxy kullanmak için `.env.example` dosyasını `.env` olarak kopyalayıp ilgili satırların başındaki `#` işaretini kaldırın ve görevde `proxy.pool` değerini seçin.

- Liste: `PROXIES_DATACENTER=http://user:pass@1.2.3.4:8000,http://...`
- Dosya: `PROXIES_ISP=file:./proxies/isp.txt` (satır başına bir adres)
- Gateway: `PROXIES_RESIDENTIAL=gateway:http://user-session-{session}:pass@gate.example.com:7000` (`{session}` varsa: `rotation: sticky` ile alan adı başına sabit bir oturum kimliği üretilir, engelde yenisi seçilir; `round_robin` ve `random` ile her istek yeni bir kimlik, yani yeni bir IP alır)
- API: `PROXIES_DATACENTER=api:https://...` (satır listesi veya JSON dizi döner; değişken adı seçtiğiniz havuza göre `PROXIES_DATACENTER`, `PROXIES_ISP` veya `PROXIES_RESIDENTIAL`)

Bir değişken virgülle birden çok kaynak alabilir. Diğer ayarlar: `PROXY_API_REFRESH`, `LOG_LEVEL`, `LOG_FORMAT` (`text`/`json`). Günlüklerde proxy parolaları maskelenir. Görevde bir havuz seçilip ilgili değişken tanımsız, yanlış yazılmış veya kaynağı boş ise koşu hiç başlamaz, değişkenin adını veren bir hatayla çıkar (çıkış kodu 2). Tüm proxy'ler kara listeye girerse koşu `Hata: Tüm proxy'ler kara listede` ile durur (çıkış kodu 1) ve `--resume` ile sürdürülebilir.

## Docker

```bash
docker compose build
docker compose run --rm scraper run jobs/example_job.yaml            # varsayılan komut
docker compose run --rm scraper run jobs/example_job.yaml --resume   # başka görev / mod
```

- `jobs/` salt okunur, `output/`, `state/`, `logs/` bilgisayarınızdaki klasörlerle paylaşılır. Konteyner root olmayan kullanıcıyla (UID 1000) çalışır; Linux'ta bu üç klasörün UID 1000'e yazılabilir olması gerekir (ör. `mkdir -p output state logs && sudo chown 1000:1000 output state logs`).
- Sınırlar: 2 GB bellek, 2 CPU, 1 GB `/dev/shm` (Chromium için).
- Temiz kapanış için `stop_grace_period: 40s` ayarlıdır. Düz `docker stop` varsayılan 10 sn sonra öldürür; bu nedenle `docker stop -t 40 <konteyner>` kullanın.
- Proxy ayarları için `.env` dosyası okunur (yoksa sorun olmaz; bu `env_file: required: false` ayarı Docker Compose 2.24 veya üstünü gerektirir).

## Windows notu

Komutlar PowerShell'de aynıdır (`.venv\Scripts\activate`). Konsol kodlaması otomatik UTF-8'e ayarlanır, Türkçe karakterler bozulmaz. Ctrl+C ile durdurma desteklenir. Cloudflare çözümü Windows'ta daha yavaş olabilir (denemede 25-122 sn).

## Doğrulama adımları

Ağ ve tarayıcı gerektirmeyen testler: `python -m pytest`. Gerçek sitelerle elle doğrulama için üç örnek görev vardır (hepsi herkese açık alıştırma siteleri). Sonuç denetimi: `python tests/smoke/check_csv.py "<glob>" <en_az_satır> [içermesi_gereken_metin]` (koşul sağlanırsa 0, aksi 1).

| Görev | Komut | Beklenen sonuç |
|---|---|---|
| `jobs/example_job.yaml` (books.toscrape.com, HTTP) | `scraper run jobs/example_job.yaml --fresh --max-pages 6` | CSV'de en az 5 satır: `python tests/smoke/check_csv.py "output/books_*.csv" 5` |
| `jobs/example_scroll.yaml` (quotes.toscrape.com/scroll, tarayıcı, sonsuz kaydırma) | `scraper run jobs/example_scroll.yaml --fresh` | Tam 100 söz; en az 100 satır: `... "output/quotes_scroll_*.csv" 100` |
| `jobs/example_cloudflare.yaml` (scrapingcourse.com Cloudflare alıştırma sayfası) | `scraper run jobs/example_cloudflare.yaml --fresh` | HTTP 403 → engel tespiti → tarayıcıya yükseltme ve çözüm → 1 satır, `heading` içinde `bypassed`: `... "output/cf_challenge_*.csv" 1 bypassed` |

Referans ölçümler (Scrapling 0.5.4): sonsuz kaydırma 100/100 öğe (~12 sn); Cloudflare çözümü Linux ve Docker amd64'te ~24 sn, Mac'te ~16 sn, Docker arm64'te ~62 sn; aynı oturumda ikinci ziyaret 1 sn altı. 600 sayfalık uzun koşuda `recycle_after: 150` ile bellek ~1 GB'ta sabit kaldı. Aynı doğrulamalar GitHub Actions'taki elle tetiklenen `smoke` işinde de çalışır (`workflow_dispatch`); `docker` işi imajın derlendiğini ve `scraper --help` komutunun çalıştığını denetler.

## Bilinen sınırlar

- `scrapy` ve `crawl4ai` motorları ile `manual` CAPTCHA çözücü yalnızca iskelettir; seçilirse "henüz uygulanmadı" hatası verilir (arayüz: `src/scraper/engines/base.py`).
- Cloudflare aşımı yalnızca alıştırma sayfasında doğrulandı; gerçek (ticari residential/ISP) proxy'lerle denenmedi.
- Bellek profili basit bir katalog sitesinde ölçüldü; ağır tek sayfa uygulamalarında farklı olabilir. Windows'ta uzun koşu belleği ölçülmedi.
- Tarayıcı yolu ve ağlı doğrulama otomatik test kapsamında değildir; yukarıdaki elle doğrulama adımlarıyla denenir.
