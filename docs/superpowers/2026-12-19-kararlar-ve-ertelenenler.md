# Uygulama sırasında verilen kararlar ve ertelenen bulgular (2026-12-19)

Bu belge, plan (`plans/2026-12-19-scraping-framework.md`) uygulanırken spec'in ve planın açık bıraktığı yerlerde verilen kararları ve sonraya bırakılan küçük bulguları kaydeder. Her kararda, yanlış çıkarsa ne olacağı yazılıdır.

## Kararlar

1. Görev 1'in git kurulumu ve ilk doküman commit'i denetleyici tarafından yapıldı. Yanlışsa: etkisi yok.
2. Ajan sayısını az tutmak için 16 görev 12 uygulayıcı/gözden geçirici çiftine toplandı. Yanlışsa: dört gözden geçirmede diff daha büyük oldu.
3. Uygulayıcılar push edip CI'ı beklemedi; CI denetleyici tarafından kontrol edildi. Yanlışsa: kırmızı CI bir adım geç fark edilir.
4. **A:** Testlerde `load_dict` yardımcısı kullanılıyor. Yanlışsa: etkisi yok.
5. **B:** Sayfalamada `max` yazımı da kabul edilir, varsayılan her türde 50. Yanlışsa: query_param'ın varsayılanı 100 değil 50 olur (README'de yazıyor).
6. **C:** YAML'da bilinmeyen anahtar hata verir. Yanlışsa: gevşetmek tek satır.
7. **D:** CSV başlığı ilk satır grubuyla birlikte diske yazılır. Yanlışsa: etkisi yok.
8. **E:** Test görevinin adı "local". Yanlışsa: etkisi yok.
9. **F:** HTTP'de Cloudflare görülünce proxy değiştirmeden doğrudan tarayıcıya geçilir. Yanlışsa: tek bir dal.
10. Parola maskeleme, parolada `@` olsa da çalışır. Yanlışsa: `@` içeren bazı URL'ler fazladan maskelenir (zararsız).
11. **G:** Gateway'ler kara listeye alınmaz, artan sürelerle dinlendirilir. Yanlışsa: ölü bir gateway, istek başına deneme hakkı bitene kadar denenir.
12. **H:** "Proxy değiştir" işareti proxy yokken de konur. Yanlışsa: etkisiz bir işaret. CAPTCHA kısmı Z ile iptal edildi.
13. **I:** Sonraki sayfa için ilk geçerli link alınır; `#` ve `javascript:` atlanır. Yanlışsa: garip HTML'de bir sayfa fazla/eksik.
14. **J:** Tarayıcı yeniden başlatma sıraya konur, çerezler geri yüklenir. Yanlışsa: yeniden başlatma sırasında takılma (testler yakalar).
15. **K:** `network_idle` istek başına verilmez. Yanlışsa: sonradan bir alan eklemek.
16. **L:** Göreli çıktı klasörü çalışılan dizine göre çözülür. Yanlışsa: dosyalar beklenmeyen klasöre düşer.
17. **M:** Beklenmeyen hatada son grup kaydedilmez, `--resume` CSV'den kurtarır. Yanlışsa: yavaş kapanış veya açık kalan bir dosya.
18. **N:** Tarama döngüsü 14. görevin eklemelerine uygun kuruldu. Yanlışsa: daha büyük bir diff.
19. **O:** Durdurma sırası: yeni iş yok → en fazla 30 sn bekleme → iptal → yaz → kapat. Yanlışsa: iptal edilen sayfa resume'da yeniden çekilir (zararsız).
20. **P:** İkinci Ctrl+C programı anında kapatır. Yanlışsa: Windows'ta Ctrl+C yolu.
21. **Q:** 404/410 yeniden denenmez, proxy sağlam sayılır. Yanlışsa: sayaçlar bir kayar.
22. **R:** 13. görevin küçük bulguları 14. göreve katıldı. Yanlışsa: biraz daha büyük diff.
23. **S:** Ağ hatası proxy için "zaman aşımı" sayılır. Yanlışsa: ölü proxy kara listeye alınacağı yerde dinlendirilir.
24. **T:** Her yeniden denemede site yavaşlatılır, 429'da Retry-After uygulanır. Yanlışsa: bir süre daha yavaş tarama, sonra toparlanır.
25. **U:** output/, state/, logs/ komutun çalıştığı dizinde oluşur. Yanlışsa: dosyalar görev dosyasının yanına düşmez.
26. **V:** Docker yerelde çalıştırılmadı, CI kontrol ediyor. Yanlışsa: Docker sorunları yalnızca CI'da görünür.
27. **W:** Dockerfile'da /app sahipliği düzeltildi. Yanlışsa: etkisi yok.
28. **X:** Yerleşik CAPTCHA işaretleri yalnızca sayfa zaten şüpheliyse aranır. Yanlışsa: `expect` tanımlanmamış, 200 dönen tam boyutlu bir CAPTCHA duvarı normal sayfa gibi kazınır. Bu yüzden örnek görevlerin hepsinde her sayfa türüne `expect` eklendi; kendi görevlerinizde de ekleyin.
29. **Y:** 5xx zaman aşımı gibi yeniden denenir; diğer 4xx yeniden denenmeden başarısız olur. Yanlışsa: gerçek içeriği 5xx ile sunan site kazınmaz.
30. **Z:** CAPTCHA önce engel gibi ele alınır (proxy değişimi + tarayıcı), çözücü yalnızca başka seçenek kalmayınca; `--resume` başarısız sayfaları kalıcı sebepler dışında yeniden dener; boş proxy havuzu okunabilir hata verir. Yanlışsa: resume, başarısız kalması beklenen sayfaları yeniden dener.
31. **AA:** Tekrar anahtarı boşsa satırın tamamı anahtar olur; kara liste bellekte tutulur. Yanlışsa: uzun bir 5xx kesintisi sabit proxy'lerle taramayı durdurabilir (devam ettirilebilir).
32. **AB:** 5xx proxy için "zaman aşımı" sayılır; sabit proxy uzun süreli 5xx'te kara listeye girebilir (yaklaşık 15 dakikadan uzun kesintide). Yanlışsa: sabit havuz tükenebilir; düzeltmesi tek satır.
33. **AC:** robots.txt ağ hatası, 429 veya 5xx ile alınamazsa 3 kez, her seferinde başka proxy/oturumla denenir; yine alınamazsa site tamamen yasak sayılır (RFC 9309) ve sayfaları `robots_unreachable` ile başarısız olur, `--resume` yeniden dener. Yanlışsa: robots.txt'si geçici olarak çöken bir sitede o koşu boyunca hiçbir sayfa çekilmez.

## Ertelenen küçük bulgular (açık)

Hiçbiri veri kaybına yol açmaz.

- **Görev dosyası / CLI:** testler yalnızca depo kökünden çalışır; `--max-pages` 0 veya negatif kabul ediyor; çıkış kodu 1/130/3 yolları ve yardım çıktısı test edilmemiş; Crawl4AI testi zayıf; `ScrollAction.times` için alt sınır yok.
- **Alan çıkarımı:** `required` yüzünden atlanan satırın varsayılanları sayılıyor; ".5" ve "5." sayı kabul edilmiyor; many+regex, xpath+regex ve virgüllü binlik testleri eksik.
- **Loglama:** log klasörünü kendisi oluşturmuyor (runner oluşturuyor); bir test açık dosya bırakıyor; `@` içeren bazı URL'ler fazladan maskeleniyor; maskeleme kuralı `:` içeren çok uzun boşluksuz metinlerde yavaşlıyor (8000 karakterde 1,4 sn).
- **CSV:** yazarken disk dolarsa satırlar tekrar yazılabilir; devamda son dosya baştan okunuyor (100 MB ≈ 7 sn); kullanılmayan bir parametre; konsol çıktısında boş satır ve kapanışta tamponun atılması; kapandıktan sonra yazınca hata; aradaki parça dosyası silinirse sonrakiler görülmüyor; testlerde açık dosyalar ve test boşlukları.
- **Kayıt veritabanı:** COMMIT "veritabanı meşgul" hatası verirse işlem açık kalıyor; atomiklik tek kayıtla test edilmiş; özet JSON klasörü kendisi oluşturmuyor (runner oluşturuyor); aynı kalıp üç kez tekrarlanıyor.
- **Hız sınırı / robots:** 429 sonrası zaten bekleyen istekler erken çıkabiliyor; Retry-After için üst sınır yok (86400 sn bir gün bekletir); beklerken iptal sayacı kaydırıyor; robots önbelleği http/https'i karıştırıyor; robots isteği hız sınırına girmiyor; robots ile atlanan sayfalar `max_pages`'e sayılıyor; bir yorum fazla iddialı.
- **Proxy:** virgül içeren `api:` URL'leri bölünüyor; seçim O(n); bir sağlık kontrolü hatası tüm grubu iptal ediyor; "init" URL'i eşleşmiyor; tür değişse de kara liste taşınıyor; http:// hedeflerde 407 alan proxy değiştirilmiyor (https'de değiştiriliyor); test boşlukları.
- **Motorlar:** başlatılmadan çağrı, iki kez başlatma ve kapanış hataları; kullanılmayan import ve bir zaman aşımı sınıf adı kontrolü; bilinmeyen motor adı tarayıcıya gidiyor; tarayıcı açılışı başarısız olursa çerezler kayboluyor; test fixture'larının kendi testleri yok.
- **Engel tespiti / sayfalama:** birkaç dal ve `tel:`/`data:` linkleri doğrudan test edilmemiş.
- **Tarama döngüsü:** proxy sonuç raporlaması test edilmemiş; arka plan görevleri try dışında başlatılıyor; vazgeçilen 429 Retry-After'ı yok sayıyor; Cloudflare dışı bir hatadan sonra çözme işareti kayboluyor; 408 kalıcı hata sayılıyor; 180 sn sınırı ve sinyal yedek yolu test edilmemiş.
- **Tarayıcı trafiği:** tarayıcı her sayfada proxy üzerinden www.google.com'a da bağlantı açıyor (sebebi araştırılmadı); GB başına ücretli proxy'lerde ek trafik demek.

## Doğrulanmış olanlar

- 237 test (macOS, Windows, Linux) ve Docker imajı CI'da yeşil; gerçek tarayıcı testi yerelde geçiyor.
- Örnek görevler gerçek sitelerde: kitaplar, sonsuz kaydırma (100/100), Cloudflare alıştırma sayfası (geçildi).
- Proxy listesi ile tarayıcı: iki yerel proxy arasında dönüşüm, yanlış parolalı proxy'nin devreden çıkması, hiçbir çıktıda parola görünmemesi.
- Gateway (yerel sahte gateway ile): `rotation: sticky` alan adı başına tek oturum tutar ve hatada yenisine geçer; `round_robin` her istekte yeni oturum alır.
- Windows'ta 600 sayfalık tarayıcı taraması: varsayılan 150 sayfada bir yeniden başlatma ile bellek 640–790 MB arasında sabit; yeniden başlatmasız sayfa başına yaklaşık 0,55 MB artıyor.
- Denenmedi: ticari proxy'ler ve gerçek bir residential gateway (hesap yok).
