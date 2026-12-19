# Görev dosyası (YAML) yazma rehberi

Yeni bir siteyi kazımak için kod yazmazsınız; `jobs/` klasörüne bir YAML görev dosyası yazıp çalıştırırsınız. Bu rehber, sıfırdan bir görev dosyası yazmayı adım adım anlatır. Bütün anahtarların kısa listesi en sondaki [Tam başvuru](#tam-başvuru) bölümündedir.

## Kısa yol: 6 adım

1. **Sayfayı inceleyin.** Tarayıcıda sağ tık → **İncele**. Toplamak istediğiniz şeyin (ürün kartı, maç satırı, alıntı) her tekrarında ortak olan öğeyi bulun (bkz. [Seçici nasıl bulunur](#seçici-nasıl-bulunur)).
2. **İskeleti yazın.** Aşağıdaki [en kısa görev dosyası](#en-kısa-görev-dosyası) ile başlayın; adı, adresi ve seçicileri değiştirin.
3. **Dosyayı doğrulayın ve deneyin:** `scraper run jobs/benim_gorevim.yaml --dry-run`. Dosyada hata varsa hangi anahtarda olduğunu söyler (ör. `pages.liste.items.fields.fiyat`). Hata yoksa en fazla 3 sayfa çeker ve ilk satırları tablo olarak ekrana basar; dosya yazmaz.
4. **Düzeltin.** Boş sütun varsa seçici yanlıştır; hiç satır yoksa öğe seçicisi yanlıştır ya da sayfa JavaScript ile oluşuyordur (bkz. [JavaScript ile oluşan sayfalar](#javascript-ile-oluşan-sayfalar)).
5. **Her sayfa türüne `expect` ekleyin** (bkz. [expect](#expect-sayfanın-gerçekten-geldiğini-doğrulamak)).
6. **Gerçek koşu:** `scraper run jobs/benim_gorevim.yaml`. CSV `output/` klasörüne yazılır.

> Komutlar proje klasöründe çalıştırılır. Kurulumu `pip install -e .` ile yapmadıysanız `scraper` yerine `python -m scraper` yazın.

## En kısa görev dosyası

[quotes.toscrape.com](https://quotes.toscrape.com) sitesindeki bütün alıntıları sayfa sayfa toplar:

```yaml
name: alintilar
start_urls: ["https://quotes.toscrape.com/"]
start_page: liste
pages:
  liste:
    expect: {css: ".quote"}
    items:
      selector: {css: ".quote"}
      fields:
        metin: {css: ".text::text", required: true}
        yazar: {css: ".author::text"}
        etiketler: {css: ".tag::text", many: true}
    pagination:
      type: next_link
      css: "li.next a::attr(href)"
output:
  dedup_key: [metin, yazar]
```

Satır satır:

- `name`: Görevin adı. CSV, durum ve log dosyalarının adı buradan gelir. Yalnızca küçük harf, rakam, `_` ve `-` kullanılabilir (Türkçe karakter ve boşluk olmaz).
- `start_urls`: Taramanın başladığı adres(ler).
- `start_page`: Bu adreslerin hangi **sayfa türü** olduğu. `pages` altındaki adlardan biri olmalı.
- `pages.liste`: Bir sayfa türü. Adını siz verirsiniz (`liste`, `detay`, `fikstur` …).
- `items.selector`: Sayfadaki her bir kaydı (her alıntıyı) seçer. **Her eşleşme CSV'de bir satır olur.**
- `items.fields`: Her kaydın içinden alınacak sütunlar. Seçiciler, kaydın **içinde** aranır.
- `pagination`: Sonraki sayfaya nasıl gidileceği.
- `output.dedup_key`: Aynı kaydın iki kez yazılmaması için hangi sütunların bir kaydı benzersiz yaptığı. `items.selector` kullanıldığında zorunludur.

CSV'nin sütunları sırayla `metin;yazar;etiketler;_url;_scraped_at` olur. Son ikisi, satırın hangi sayfadan ve ne zaman alındığıdır.

## Temel kavramlar

```
start_urls ──► sayfa türü "liste" ──items──► CSV satırları
                   │   │
                   │   └─pagination──► sonraki "liste" sayfası (aynı tür)
                   │
                   └─follow──► sayfa türü "detay" ──items──► CSV satırları
```

- **Sayfa türü (`pages`)**: Aynı yapıdaki sayfalar için tek bir kural: liste sayfaları, ürün sayfaları, maç sayfaları gibi.
- **Öğe (`items`)**: Bir sayfadan çıkan satırlar. `selector` verirseniz her eşleşme bir satır olur. `selector` vermezseniz (ya da `null` yazarsanız) **sayfanın tamamı tek satır** olur; ürün detay sayfaları için uygundur.
- **Takip (`follow`)**: Sayfadaki linkleri bulup başka bir sayfa türüyle kuyruğa ekler (liste → detay).
- **Sayfalama (`pagination`)**: Aynı türden bir sonraki sayfaya geçer (sayfa 1 → sayfa 2).
- Bir sayfa türünde `items` yoksa o sayfadan satır çıkmaz. Örneğin yalnızca link toplayan liste sayfaları böyledir.

## Seçici nasıl bulunur

Tarayıcıda (Chrome, Edge, Firefox) sayfayı açın, toplamak istediğiniz şeye sağ tıklayıp **İncele**'yi seçin.

1. **Tekrar eden öğeyi bulun.** İşaretlenen satırdan yukarı doğru çıkıp, her kaydı saran öğeyi bulun (ör. `<div class="quote">`). Bu, `items.selector` olur: `.quote`.
2. **Konsolda deneyin.** Geliştirici araçlarının **Console** sekmesine şunu yazın:
   ```js
   document.querySelectorAll(".quote").length
   ```
   Sayfada gördüğünüz kayıt sayısını veriyorsa seçici doğrudur. XPath için `$x("//div[@class='quote']").length` kullanabilirsiniz.
3. **Alanları kaydın içinde arayın.** Örneğin yazar `<small class="author">` içindeyse alan seçicisi `.author::text` olur.
4. **Değişmeyen adları tercih edin.** `wcl-name_jjfMf` gibi sonu rastgele görünen sınıf adları site güncellenince değişebilir. Bunlar yerine `data-testid`, `id` ya da anlamlı sınıf adlarını kullanın (ör. `[data-testid='wcl-simple-text-01']`, `.event__match`).

> **Dikkat:** "İncele" penceresi, JavaScript çalıştıktan sonraki sayfayı gösterir. Basit HTTP isteği o hâli görmeyebilir. `--dry-run` boş geliyorsa [JavaScript ile oluşan sayfalar](#javascript-ile-oluşan-sayfalar) bölümüne bakın.

## Alan kuralları

Her alan şu anahtarları alabilir:

| Anahtar | Ne işe yarar | Varsayılan |
|---|---|---|
| `css` | CSS seçici. `::text` metni, `::attr(href)` bir özniteliği alır. | – |
| `xpath` | XPath seçici. `css` ile birlikte verilemez. | – |
| `regex` | Bulunan metinden bir parça çıkarır. Grup `(...)` varsa ilk grup alınır. Tek başına verilirse ham HTML'de arar. | – |
| `many` | `true` ise bütün eşleşmeleri alır (liste). | `false` (yalnız ilk eşleşme) |
| `clean` | Temizlik adımları: `strip` (baş/son boşluk), `collapse_ws` (çoklu boşluğu teke indir), `strip_html` (etiketleri sil). | `[strip, collapse_ws]` |
| `type` | `str`, `int`, `float`, `bool` | `str` |
| `decimal` | Ondalık ayırıcı: `"."` ya da `","` (Türkçe sayılar için `","`) | `"."` |
| `default` | Değer bulunamazsa ya da sayıya çevrilemezse yazılacak değer | boş |
| `required` | `true` ise değer bulunamayan kayıt **hiç yazılmaz** | `false` |

`css`, `xpath` ya da `regex`'ten en az biri gerekir.

Örnekler:

```yaml
fields:
  baslik:   {css: "h1::text", required: true}
  link:     {css: "a.urun::attr(href)"}
  resim:    {css: "img::attr(src)"}
  stok:     {xpath: "normalize-space(//p[contains(@class,'availability')])"}
  # "1.299,90 TL" -> 1299.9
  fiyat:    {css: ".fiyat::text", regex: "([0-9.,]+)", type: float, decimal: ",", default: null}
  # "Stokta 12 adet" -> 12
  adet:     {css: ".stok::text", regex: "(\\d+)", type: int}
  etiketler: {css: ".tag::text", many: true}
  # ::text vermeden öğenin tamamını alıp etiketleri temizlemek
  aciklama: {css: "#aciklama", clean: [strip_html, collapse_ws]}
  # "evet/hayır", "var/yok", "true/false", "1/0" -> true/false
  kargo_bedava: {css: ".kargo::text", type: bool}
```

İpuçları:

- **`::text` unutmak:** `css: "h1"` öğenin HTML'ini verir. Yalnızca metni istiyorsanız `h1::text` yazın ya da `clean: [strip_html, collapse_ws]` ekleyin.
- **İç içe metin:** `.kutu::text` yalnızca kutunun kendi metnini alır, içindeki alt öğelerinkini almaz. Alt öğeler dahil bütün metin için `.kutu ::text` (arada boşluk) ve `many: true` ya da `xpath: "normalize-space(.//div[@class='kutu'])"` kullanın.
- **Kaydın dışına çıkmak (XPath):** Alan seçicileri kaydın içinde aranır. Kaydın üstündeki bir başlığı almak için XPath ile kardeşe çıkabilirsiniz. Örneğin Flashscore'da maç satırının hangi haftaya ait olduğu:
  `{xpath: "./preceding-sibling::div[contains(@class,'event__round')][1]//text()"}`
- **YAML'da ters eğik çizgi:** Çift tırnak içinde regex yazarken `\d` yerine `\\d` yazın, ya da tek tırnak kullanın: `regex: '(\d+)'`.
- **Listeler CSV'de:** `many: true` alanlar varsayılan olarak `" | "` ile birleştirilir (`output.list_mode: json` ile JSON dizi olur).

## Birden çok sayfa türü: follow ve carry

Liste sayfasından ürün linklerini toplayıp her ürünün kendi sayfasından bilgi almak için:

```yaml
name: kitaplar
start_urls: ["https://books.toscrape.com/"]
start_page: liste
pages:
  liste:
    expect: {css: "article.product_pod"}
    follow:
      - css: "article.product_pod h3 a::attr(href)"
        page: detay
        carry:
          kategori: {css: "div.page-header h1::text"}
    pagination: {type: next_link, css: "li.next a::attr(href)", max_pages: 50}
  detay:
    expect: {css: "div.product_main"}
    items:
      fields:
        baslik: {css: "div.product_main h1::text", required: true}
        fiyat: {css: "p.price_color::text", regex: "([0-9.,]+)", type: float}
output:
  dedup_key: [baslik]
```

- `liste` sayfasında `items` yok: o sayfa yalnızca link toplar ve sonraki sayfaya geçer.
- `follow.css` link adreslerini (`href`) döndürmelidir. Göreli adresler (`catalogue/a.html`) otomatik olarak tam adrese çevrilir. `#` ve `javascript:` linkleri atlanır.
- `detay` sayfasında `items.selector` yok: her ürün sayfası tek satır olur.
- `carry`, linkin bulunduğu sayfadan (liste) bir değeri alıp çocuk sayfanın (detay) satırına sütun olarak ekler. Burada her kitabın kategorisi böyle gelir. `carry` değerleri zincir boyunca taşınır.
- Kaç seviye link takip edileceğini `max_depth` (varsayılan 5) sınırlar. Sayfalama derinliği artırmaz.
- Yalnızca `allowed_domains` içindeki adreslere gidilir. Varsayılan olarak `start_urls`'teki alan adlarıdır.

## Sayfalama

Üç tür vardır; hepsinde `max_pages` (varsayılan 50) ilk sayfa dahil en fazla kaç sayfa gezileceğidir.

**1. Sonraki linki (`next_link`):** Sayfada "Sonraki" linki varsa.

```yaml
pagination: {type: next_link, css: "li.next a::attr(href)", max_pages: 100}
```

**2. Adres parametresi (`query_param`):** Adres `?page=2`, `?page=3` diye ilerliyorsa.

```yaml
pagination: {type: query_param, param: page, start: 1, step: 1, max_pages: 100}
```

Hiç kayıt ve link bulunmayan ilk sayfada durur (`stop_when_empty: true`). Sitede `?p=` kullanılıyorsa `param: p` yazın. Sayfa numarası 0'dan başlıyorsa `start: 0` yazın.

**3. Sonsuz kaydırma (`infinite_scroll`):** Aşağı kaydırdıkça yeni kayıt yükleniyorsa. Tarayıcı gerektirir; motor kendiliğinden tarayıcıya geçer.

```yaml
pagination: {type: infinite_scroll, item_selector: ".quote", max_scrolls: 30, wait_ms: 1200}
```

Her kaydırmadan sonra `wait_ms` milisaniye bekler. Kayıt sayısı artmayı bırakınca ya da `max_scrolls`'a ulaşınca durur. Yükleme yavaşsa `wait_ms`'i artırın.

## JavaScript ile oluşan sayfalar

Pek çok modern site (React, Vue …) içeriği tarayıcıda JavaScript ile oluşturur. Belirtisi: "İncele"de kayıtları görürsünüz ama `--dry-run` boş gelir.

**Motor seçimi (`engine`)**, görev düzeyinde ya da sayfa türü düzeyinde verilebilir:

| Değer | Davranış |
|---|---|
| `auto` (varsayılan) | Önce hızlı HTTP isteği. Engel ya da Cloudflare görülürse o site için tarayıcıya geçer. |
| `http` | Yalnızca HTTP. En hızlısı, ama JavaScript çalıştırmaz. |
| `browser` (= `playwright`) | Gizli Chromium tarayıcı. JavaScript çalışır; daha yavaştır ve daha çok bellek kullanır. |

İçerik JavaScript ile geliyorsa `engine: browser` yazın.

**Sayfa eylemleri (`actions`)** tarayıcıda, sayfa açıldıktan sonra sırayla çalışır. Her eylem şu dördünden yalnızca biri olabilir:

```yaml
actions:
  - wait_for: ".event__match"          # bu öğe görünene kadar bekle
  - click: "button.daha-fazla"          # bu öğe varsa ilkine bir kez tıkla, yoksa bir şey yapma
  - wait_ms: 2500                       # 2,5 saniye bekle
  - scroll: {times: 3, wait_ms: 1000}   # 3 kez sayfa sonuna kaydır, her seferinde 1 sn bekle
```

`actions` veya `infinite_scroll` kullanan sayfalar her zaman tarayıcıyla açılır. Böyle bir sayfa türüne `engine: http` yazarsanız dosya hata verir.

**"Daha fazla göster" düğmesi:** `click` her seferinde bir kez tıkladığı ve düğme yoksa bir şey yapmadığı için, gerekenden fazla `click` + `wait_ms` çifti yazmanız yeterlidir. Örnek (Flashscore Premier League fikstürü):

```yaml
name: premier_lig_fikstur
engine: browser
start_urls: ["https://www.flashscore.com.tr/futbol/ingiltere/premier-league/fikstur/"]
start_page: fikstur
timeout: 60
pages:
  fikstur:
    expect: {css: ".event__match"}
    actions:
      - wait_for: ".event__match"
      - click: "button[data-testid='wcl-buttonLink']"
      - wait_ms: 2500
      - click: "button[data-testid='wcl-buttonLink']"
      - wait_ms: 2500
      - click: "button[data-testid='wcl-buttonLink']"
      - wait_ms: 2500
      - click: "button[data-testid='wcl-buttonLink']"
      - wait_ms: 2500
    items:
      selector: {css: ".event__match"}
      fields:
        hafta: {xpath: "./preceding-sibling::div[contains(@class,'event__round')][1]//text()"}
        tarih_saat: {css: ".event__stageTime [data-testid='wcl-simple-text-01']::text"}
        ev_sahibi: {css: ".event__homeParticipant [data-testid='wcl-simple-text-01']::text", required: true}
        deplasman: {css: ".event__awayParticipant [data-testid='wcl-simple-text-01']::text", required: true}
        mac_linki: {css: "a.eventRowLink::attr(href)"}
output:
  dedup_key: [mac_linki]
```

Tıklama gerektiren sitelerde, yavaş yüklenen sayfalar için görevin `timeout` değerini (saniye) artırın. Eylemlerdeki bekleme süreleri zaman aşımına ayrıca eklenir.

## expect: sayfanın gerçekten geldiğini doğrulamak

`expect`, **yalnızca gerçek sayfada bulunan** bir öğedir. Sayfa geldiğinde bu öğe yoksa araç sayfayı "engellendi" sayar ve proxy değiştirerek ya da tarayıcıya geçerek yeniden dener.

```yaml
pages:
  detay:
    expect: {css: "div.product_main"}
```

**Her sayfa türüne bir `expect` yazın.** Yazmazsanız, 200 kodu dönen tam boyutlu bir CAPTCHA ya da "erişim engellendi" sayfası normal sayfa gibi kazınabilir ve CSV'ye boş veya yanlış satırlar girer. İyi bir `expect`, aradığınız kayıtların kendisidir (`.quote`, `.event__match`) ya da sayfanın ana kutusudur.

Siteye özgü engel metinlerini `detect.markers` ile de tanımlayabilirsiniz. Bu metinler her sayfada aranır:

```yaml
detect:
  markers: ["Erişiminiz engellendi", "Robot olmadığınızı doğrulayın"]
```

## Çıktı ayarları

```yaml
output:
  dedup_key: [urun_kodu]      # bir kaydı benzersiz yapan sütun(lar)
  dir: output                 # CSV klasörü
  filename: "{job}_{date}.csv"
  delimiter: ";"              # Türkçe Excel için ";" (varsayılan); "," da olur
  encoding: utf-8-sig         # Excel Türkçe karakterleri doğru göstersin diye BOM'lu UTF-8
```

- **`dedup_key`:** Aynı kayıt birden çok sayfada görünürse (ör. "öne çıkanlar" bölümünde) yalnızca bir kez yazılır. Kalıcı bir kimlik seçin: ürün kodu, link, maç linki. Fiyat gibi değişen alanları anahtara koymayın.
- **Excel formül koruması** (`escape_formulas: true`) varsayılan olarak açıktır: `=`, `+`, `-`, `@` ile başlayan ve sayı olmayan hücrelerin başına `'` eklenir.
- **Sütunları değiştirmek:** Bir alan ekler, siler ya da adını değiştirirseniz (veya `dedup_key`, `delimiter`, `encoding` değişirse) `--resume` reddedilir; `--fresh` ile yeni bir CSV'ye başlayın. Bir alanın seçicisini değiştirmek buna dahil değildir, `--resume` ile devam edebilirsiniz.

## Hız ve kibarlık

Varsayılanlar çoğu site için uygundur:

```yaml
concurrency: 4                 # aynı anda en fazla 4 istek
per_domain_concurrency: 2      # bir alan adına aynı anda en fazla 2 istek
rate_limit: {min_delay: 1.0, jitter: 0.5}   # aynı alan adına istekler arası en az 1-1,5 sn
robots_txt: true               # robots.txt'nin yasakladığı sayfalara gitme
timeout: 30                    # istek başına zaman aşımı (sn)
retry: {max_attempts: 4, backoff_base: 1.0, backoff_max: 60}
```

- `robots_txt: true` bırakın. Yasaklı sayfalar `skipped` (robots) olarak geçilir.
- Site 429 (çok fazla istek) dönerse araç kendiliğinden yavaşlar. Sık 429 görüyorsanız `min_delay`'i artırın.
- `headers` ve `cookies` ile ek başlık veya çerez gönderebilirsiniz (ör. dil seçimi için `Accept-Language`).

## Proxy ve tarayıcı

Proxy adresleri görev dosyasına değil, `.env` dosyasına yazılır (bkz. README → Proxy). Görevde yalnızca havuz seçilir:

```yaml
proxy:
  pool: residential        # none | datacenter | isp | residential
  rotation: sticky         # round_robin | random | sticky
```

Gateway adresinde `{session}` varsa, `sticky` ile her alan adı için tek bir oturum (IP) kullanılır ve engelde yenisine geçilir. `round_robin` ile her istek yeni bir IP alır.

Tarayıcı ayarlarının varsayılanları çoğu durumda yeterlidir:

```yaml
browser:
  max_tabs: 4                 # aynı anda açık sekme
  recycle_after: 150          # bu kadar sayfada bir tarayıcıyı yeniden başlat (bellek için)
  block_resources: [image, media, font]   # hız için; CSS'i engellemeyin, sonsuz kaydırmayı bozar
  solve_cloudflare: auto      # Cloudflare doğrulaması görülürse çöz
```

Cloudflare arkasındaki siteler için ayrı bir ayar gerekmez: `engine: auto` Cloudflare'i görünce tarayıcıya geçer ve doğrulamayı çözer. Örnek: `jobs/example_cloudflare.yaml`.

## Çalıştırma ve hata ayıklama

```bash
scraper run jobs/benim_gorevim.yaml --dry-run            # dosyayı doğrula, 3 sayfa dene, ekrana bas
scraper run jobs/benim_gorevim.yaml --max-pages 20       # küçük bir deneme koşusu
scraper run jobs/benim_gorevim.yaml                      # gerçek koşu
scraper run jobs/benim_gorevim.yaml --resume             # yarıda kalan koşuya devam
scraper run jobs/benim_gorevim.yaml --fresh              # sıfırdan, yeni bir CSV'ye
scraper run jobs/benim_gorevim.yaml --log-level DEBUG    # ayrıntılı log
```

Koşu sonunda ekrana bir özet basılır: başarılı/başarısız sayfa, yazılan satır, engel sayısı. Aynı bilgiler `output/<ad>_<tarih>_summary.json` dosyasına, loglar `logs/` klasörüne yazılır.

**Sık karşılaşılan durumlar:**

| Gördüğünüz | Sebep ve çözüm |
|---|---|
| `- pages.liste.itmes: Extra inputs are not permitted` | Anahtar adı yanlış yazılmış (`itmes` → `items`). Araç bilinmeyen anahtarları kabul etmez. |
| `start_page: 'x' pages içinde tanımlı değil` | `start_page` veya `follow.page`, `pages` altındaki bir adla aynı olmalı. |
| `output.dedup_key: items.selector varken dedup_key zorunlu` | Kayıt seçicisi kullanıyorsanız `dedup_key` yazın. |
| `output.dedup_key: 'x' sütunlar arasında yok` | `dedup_key`'deki ad, `fields` (veya `carry`) içindeki bir sütun adı olmalı. |
| `şunlardan tam biri verilmeli: ...` | Bir eylemde (`actions`) veya `expect`/`selector`/`follow` seçicisinde birden fazla seçenek yazılmış ya da hiç yazılmamış. Ör. `{click: ..., wait_ms: ...}` tek satırda olmaz, iki ayrı eylem yazın. |
| `css ve xpath birlikte verilemez` | Bir alanda ikisinden yalnızca birini kullanın. |
| `actions/infinite_scroll için tarayıcı motoru gerekli` | O sayfa türünde `engine: http` var; kaldırın ya da `browser` yapın. |
| `dosya UTF-8 olmalı` | Dosyayı UTF-8 olarak kaydedin (Not Defteri: Farklı Kaydet → Kodlama: UTF-8). |
| `Önceki koşunun durumu var ... (--resume veya --fresh gerekli)` | Bu görev daha önce çalışmış: devam için `--resume`, yeniden başlamak için `--fresh`. |
| `Görevin sütunları değişmiş; --resume kullanılamaz` | Alanları değiştirdiniz: `--fresh` kullanın. |
| Hiç satır yok, sayfa başarılı | `items.selector` eşleşmiyor ya da içerik JavaScript ile geliyor (`engine: browser`). |
| Bir sütun hep boş | O alanın seçicisi yanlış ya da `::text` / `::attr()` eksik. Konsolda deneyin. |
| Satır sayısı beklenenden az | `required: true` olan bir alan bazı kayıtlarda bulunamıyor (`output/<ad>_<tarih>_summary.json` içindeki `missing_required` sayısına bakın) ya da `dedup_key` farklı kayıtları aynı sayıyor. |
| Sayfalar "engel" sayılıyor | `expect` seçicisi yanlış olabilir; ya da site gerçekten engelliyor (proxy veya `engine: auto`/`browser` deneyin). |

Çıkış kodları: `0` başarılı, `1` hata, `2` görev dosyası hatası, `3` `--resume`/`--fresh` kararı gerekli, `130` kullanıcı durdurdu (Ctrl+C; `--resume` ile devam edilir).

## Kontrol listesi

- [ ] `name` küçük harf, rakam, `_`, `-` (Türkçe karakter yok).
- [ ] Her sayfa türünde bir `expect` var.
- [ ] `items.selector` sayfada beklenen sayıda öğe buluyor (konsolda denendi).
- [ ] Olmazsa olmaz alanlar `required: true`.
- [ ] `dedup_key` kalıcı bir kimlik (link, kod), değişen bir değer (fiyat) değil.
- [ ] JavaScript ile gelen içerik için `engine: browser`; tıklama/kaydırma için `actions` ya da `infinite_scroll`.
- [ ] `--dry-run` ile ilk satırlar doğru görünüyor.
- [ ] `--max-pages 20` ile küçük bir deneme yapıldı, özette engel veya başarısız sayfa yok.

## Hazır örnekler

| Dosya | Ne gösterir |
|---|---|
| `jobs/example_job.yaml` | Statik katalog: liste → detay, `follow` + `carry`, sayfalama, sayı ve regex alanları. Bütün anahtarlar varsayılan değerleriyle yazılmış, başvuru olarak kullanılabilir. |
| `jobs/example_scroll.yaml` | Sonsuz kaydırma (tarayıcı) |
| `jobs/example_cloudflare.yaml` | Cloudflare arkasındaki sayfa (`engine: auto`) |

## Tam başvuru

Varsayılanı olan anahtarları yazmanız gerekmez.

**Görev düzeyi**

| Anahtar | Varsayılan | Açıklama |
|---|---|---|
| `name` | zorunlu | `[a-z0-9_-]+` |
| `start_urls` | zorunlu | En az bir adres |
| `start_page` | zorunlu | `pages` içindeki bir ad |
| `pages` | zorunlu | Sayfa türleri |
| `engine` | `auto` | `auto`, `http`, `browser`, `playwright` (= browser). `scrapy`, `crawl4ai` henüz yok. |
| `allowed_domains` | `start_urls`'in alan adları | Gidilebilecek alan adları |
| `max_depth` | `5` | `follow` ile en fazla kaç seviye inileceği |
| `concurrency` | `4` | Toplam eşzamanlı istek |
| `per_domain_concurrency` | `2` | Alan adı başına eşzamanlı istek |
| `rate_limit` | `{min_delay: 1.0, jitter: 0.5}` | Alan adı başına istekler arası bekleme (sn) |
| `robots_txt` | `true` | robots.txt'ye uy |
| `retry` | `{max_attempts: 4, backoff_base: 1.0, backoff_max: 60}` | Yeniden deneme |
| `timeout` | `30` | İstek zaman aşımı (sn) |
| `headers`, `cookies` | `{}` | Ek başlık ve çerezler |
| `proxy` | `pool: none` | `pool`, `rotation`, `cooldown` (60), `max_failures` (5), `health_check` |
| `browser` | yukarıdaki gibi | `headless`, `max_tabs`, `recycle_after`, `block_resources`, `block_ads`, `blocked_domains`, `solve_cloudflare` |
| `detect` | – | `block_statuses` ([403, 429, 503]), `min_body_bytes` (512), `markers` ([]) |
| `output` | – | Aşağıda |

**Sayfa türü (`pages.<ad>`)**

| Anahtar | Açıklama |
|---|---|
| `engine` | Bu sayfa türü için motor (görev düzeyini geçersiz kılar) |
| `expect` | `{css: ...}` ya da `{xpath: ...}` |
| `items` | `selector` (isteğe bağlı) ve `fields` |
| `follow` | Liste: `{css: ... ya da xpath: ..., page: <ad>, carry: {alan: kural}}` |
| `pagination` | `type: next_link` (`css`/`xpath`), `query_param` (`param`, `start`, `step`, `stop_when_empty`), `infinite_scroll` (`item_selector`, `max_scrolls` 30, `wait_ms` 1000); hepsinde `max_pages` (50) |
| `actions` | Liste; her biri `wait_for`, `click`, `wait_ms` ya da `scroll: {times, wait_ms}` |

**Çıktı (`output`)**

| Anahtar | Varsayılan | Açıklama |
|---|---|---|
| `dedup_key` | `[]` | `items.selector` varsa zorunlu |
| `dir` | `output` | CSV klasörü |
| `filename` | `{job}_{date}.csv` | Dosya adı kalıbı |
| `encoding` | `utf-8-sig` | `utf-8` ya da `utf-8-sig` (Excel için BOM'lu) |
| `delimiter` | `;` | `;` ya da `,` |
| `quoting` | `minimal` | `minimal` ya da `all` |
| `list_mode` | `join` | `many: true` alanlar: `join` (`join_sep` ile) ya da `json` |
| `join_sep` | `" \| "` | Liste birleştirme ayırıcısı |
| `include_meta` | `true` | `_url` ve `_scraped_at` sütunları |
| `rotate_rows` | `100000` | Bu kadar satırda bir yeni dosya (`0`: hiç) |
| `flush_rows`, `flush_seconds` | `50`, `5` | Diske kaç satırda / kaç saniyede bir yazılacağı |
| `escape_formulas` | `true` | Excel formül koruması |
