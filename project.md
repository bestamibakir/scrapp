Rol: Kıdemli Python Web Scraping ve Dağıtık Sistemler Mühendisi olarak davran.

Amaç: Apify gibi hazır üçüncü parti scraper/Actor pazar yerlerini kullanmadan, tamamen açık kaynak (self-hosted) araçlarla üretime hazır, genel amaçlı, yeniden kullanılabilir ve modüler bir web scraping çatısı (framework/template) tasarla ve kodla. Proje tek bir siteye özel olmayacak; farklı hedefler için kaynak kodu değiştirmeden yalnızca yeni bir görev konfigürasyon dosyası (YAML) ve CLI komutuyla çalıştırılabilecek.

### Genel Tasarım ve Yapılandırma Gereksinimleri
- **Site Bağımsız Görev (Job) Sistemi:** Başlangıç URL'leri, sayfalama mantığı (next-page linki, query param veya sonsuz kaydırma), link takip kuralları, eşzamanlılık, hız limiti ve veri çıkarım seçicileri (CSS, XPath veya Regex) tamamen harici YAML görev dosyasından okunmalı.
- **Esnek Veri Çıkarım Şeması:** Her görevde çekilecek sütun adları, isteğe bağlı varsayılan değerler, basit tip dönüşümleri ve metin temizleme (boşluk, yeni satır, HTML etiketi temizliği) tanımlanabilmeli.
- **Çalışma Modları:** Hızlı doğrulama için örnek/limitli çalıştırma (`--max-pages` veya `--dry-run`), tam tarama ve kesinti sonrası kaldığı yerden devam etme (`--resume`) desteği olmalı.
- **Çalışma Ortamı:** Hem yerel Python ortamında (Linux/macOS/Windows uyumlu) hem de Docker ile tek komutla çalıştırılabilir olmalı.

### CSV Çıktı Mimarisi (Birincil Format)
İleride JSONL veya veritabanı eklenebilmesi için soyut bir `Exporter` arayüzü bırak; ancak varsayılan ve tam özellikli çıktı modülünü **CSV** olarak kur:
- Kesinti veya çökme anında dosyanın bozulmasını önleyen güvenli satır satır yazma (`buffered append` + periyodik `flush`).
- `--resume` modunda mevcut dosyaya başlık satırını tekrar yazmama ve görev dosyasında tanımlanan benzersiz anahtar (`dedup_key` veya kaynak URL) üzerinden tekrarlayan satırları engelleme.
- Türkçe karakter ve Excel uyumluluğu için konfigürasyondan seçilebilen karakter kodlaması (`utf-8` veya `utf-8-sig`), ayraç (`,` veya `;`), güvenli tırnaklama/kaçış (virgül, çift tırnak ve çok satırlı alanlar için) ve liste/nesne tipindeki alanların düzleştirilmesi (`join` veya JSON string).
- İstenirse dosya adına tarih/görev adı ekleme veya belirli satır sayısından sonra yeni CSV dosyasına bölme (rotating output) desteği.

### Araç ve Motor Seçimi (Strateji/Adapter Deseni)
Görev dosyasında `engine` parametresiyle seçilebilecek açık kaynak motor katmanları tasarla; başlangıçta aşırı karmaşıklıktan kaçınmak için hangi çekirdek kombinasyonun varsayılan olduğunu açıkla ve diğerlerini genişletilebilir arayüz olarak bırak:
1. **Scrapling:** Statik, yarı dinamik ve temel bot korumalı sayfalarda hızlı, gizli (stealth) istekler için.
2. **Playwright:** React/Vue/Angular gibi yoğun JavaScript içeren siteler, dinamik etkileşimler (kaydırma, tıklama, ağ bekleme) ve çoklu context yönetimi için.
3. **Scrapy:** Çok yüksek hacimli arşiv, kategori ve katalog taramalarını asenkron ve düşük kaynak tüketimiyle yürütmek için.
4. **Crawl4AI (opsiyonel eklenti):** Bir görevde CSS/XPath seçici yerine LLM/RAG uyumlu temiz Markdown veya yapılandırılmış veri çıkarımı gerektiğinde devreye alınabilecek tak-çıkar adaptör olarak.

### Proxy ve IP Engeli Yönetimi
- Proxy listesini, dosyasını veya sağlayıcı API uç noktasını `.env` / konfigürasyondan okuyan (datacenter, ISP ve residential havuzlarını destekleyen) esnek bir proxy yöneticisi kur.
- Otomatik rotasyon (`round-robin`, `random`), oturum gerektiren görevler için `sticky session` desteği ve periyodik sağlık kontrolü (`health check`) ekle.
- `403`, `429`, `503` ve timeout hatalarında başarısız proxy'yi geçici olarak soğumaya (`cooldown`/kara liste) al ve `exponential backoff + jitter` ile yeniden dene.
- Gerçekçi header/User-Agent yönetimi, alan adı bazlı hız sınırlaması (`rate limiting / throttling`) ve görev bazında açılıp kapatılabilen `robots.txt` uyumu ekle.

### Tarayıcı Havuzu (Browser Pool) ve Kaynak Yönetimi
- Tarayıcı tabanlı modlarda (Playwright / Scrapling stealth) her istekte yeni tarayıcı açmak yerine yeniden kullanılabilir `browser/context` havuzu tasarla.
- Eşzamanlı worker/sekme limiti belirle; bellek sızıntısına karşı belirli görev sayısından sonra tarayıcı örneğini güvenle yenile ve `SIGINT`/`SIGTERM` sinyallerinde açık CSV dosyasını ve checkpoint durumunu güvenle kapat (`graceful shutdown`).
- Görev ayarından yönetilebilen resim, video, font ve üçüncü parti analiz/reklam isteklerini engelleme özelliğiyle RAM ve proxy bant genişliğini koru.

### Anti-Bot ve CAPTCHA Stratejisi
- Engellenme sayfaları, boş/anormal kısa HTML ve CAPTCHA sinyallerini algılayan bir ara katman (`detector/middleware`) oluştur.
- Tespit durumunda kademeli geçiş (`fallback`) akışı uygula: hız düşürme → proxy değiştirme → hafif HTTP istemcisinden gizli tarayıcı katmanına yükseltme.
- İleride harici çözüm servisi veya manuel onay (`human-in-the-loop`) bağlanabilmesi için soyut bir `CaptchaSolver` arayüzü bırak.

### Beklenen Çıktılar
1. Kısa mimari özet ve veri akışı (hangi katmanın hangi sorunu çözdüğü ve varsayılan motor seçiminin gerekçesi).
2. Temiz, modüler klasör yapısı.
3. Tip belirtimli (`type-hinted`), `Pydantic` ile konfigürasyon doğrulamalı ve hata yönetimli eksiksiz Python kodu.
4. Kesinti sonrası kaldığı yerden devam etme ve visited URL / deduplication takibi için yerel **SQLite** tabanlı checkpoint/state modülü.
5. Doğrudan test edilip çoğaltılabilecek örnek bir `jobs/example_job.yaml` şablonu (sayfalama, seçiciler, rate limit, proxy ve CSV ayarları dahil).
6. `.env.example`, yapılandırılmış loglama ve çalışma sonu özet metrikleri (başarılı/başarısız/atlanan kayıt, 403/429 ve CAPTCHA sayısı, proxy hata oranı, sayfa başı süre).
7. Kaynak limitleri tanımlanmış `Dockerfile`, `docker-compose.yml`, temel birim testleri (CSV yazma/resume/encoding, deduplication, proxy cooldown) ve adım adım çalıştırma/doğrulama talimatları.

Not: Önemli varsayımlarını en başta kısaca belirt ve soru sorarak süreci bölmeden doğrudan tam klasör yapısını ve çalışır kodu üret.