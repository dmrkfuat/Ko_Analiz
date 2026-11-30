# Geliştirme rehberi

Bu depoda birlikte çalışırken izlenecek yol. Kural basit: **herkes kendi dalında çalışır, değişiklikler Pull Request (Değişiklik İsteği) ile `main`'e girer.** `main`'e doğrudan push yapılmaz.

## 1. İlk kurulum (bir kez)

1. Depo sahibi seni GitHub'da depo **Settings → Collaborators** bölümünden ekler (depo özel). GitHub hesabın olmalı.
   (30.11.2026'ya kadar depo git.uxidee.com'daydı.)
2. [Git](https://git-scm.com/download/win) kur.
3. Depoyu indir:
   ```bash
   git clone https://github.com/dmrkfuat/Ko_Analiz.git
   ```
4. Klasördeki `Kur_ve_Baslat.bat` dosyasını çalıştır. Eksikse Python 3.12'yi, Tesseract OCR'ı ve gerekli paketleri kurar, ardından uygulamayı açar.
5. İlk açılışta `ko_takip.json` (ayarlar) kendiliğinden oluşur. Oyunda **Bölgeleri Ayarla → Test Et** ile kendi ekranına göre ayarla.

## 2. Her yeni iş için akış

```bash
# a) en güncel kodu al
git checkout main
git pull

# b) işe özel yeni dal aç (ad, yapılan işi anlatsın)
git checkout -b pot-esigi-ayri-ayri

# c) kodu değiştir, uygulamayı aç ve dene (bkz. "Denemeden önce")

# d) değişiklikleri kaydet
git status                 # neyin gideceğine bak
git add -A
git commit -m "Pot uyarısı: her pot için ayrı eşik"

# e) dalı sunucuya gönder
git push -u origin pot-esigi-ayri-ayri
```

f) Depo sayfasında çıkan **Compare & pull request** düğmesine bas (ya da `gh pr create`). Açıklamaya **ne değiştiğini** ve **nasıl denendiğini** yaz.
g) Başka biri bakar, sorun yoksa **Merge**'e basar. Birleştirdikten sonra dalı silebilirsiniz.

Bekleyen bir Değişiklik İsteğine yeni commit eklemek için aynı dalda devam et ve tekrar `git push` yap; istek kendiliğinden güncellenir.

### Çakışma (conflict) çıkarsa

İki kişi aynı satırları değiştirdiyse birleştirme durur:

```bash
git checkout pot-esigi-ayri-ayri
git pull origin main        # main'deki son hâli kendi dalına al
```

Git'in işaretlediği dosyaları aç. `<<<<<<<` ile `>>>>>>>` arasındaki iki hâlden doğru olanı bırak, işaretleri sil, sonra:

```bash
git add -A
git commit -m "main ile birleştirildi"
git push
```

## 3. Kurallar

- **Asla `git add -f` kullanma.** `.gitignore` şu dosyaları bilerek dışarıda tutar:
  - `ko_takip.json`: **Telegram bot token'ı** burada
  - `gecmis.json`, `durum.json`, `Raporlar/`: karakter ve parti adları, ekran görüntüleri
  - `*.exe`: 195 MB; sürümler bölümünde dağıtılır

  Token'ın yanlışlıkla yüklenirse @BotFather'da `/revoke` ile hemen yenile.
- **Commit mesajı Türkçe ve kısa olsun:** ne değişti ve neden. Örnekler: `Parti uyarısı: başlık satırı üye sayılmasın`, `Potlar kartı alt alta`.
- **Bir Değişiklik İsteği = bir iş.** Alakasız düzeltmeleri ayrı dallara koy; incelemesi kolaylaşır.
- **`esyalar.json` herkesin ortak eşya ve fiyat listesidir.** Fiyat ya da "değerli/değersiz" değişikliklerini bilinçli yap ve açıklamaya yaz. 4.4'ten itibaren `main` dalındaki liste, programı açan herkese otomatik gelir (kendi yerel düzenlemeleri korunur): birleştirmeden önce fiyatları kontrol et. 4.5'ten itibaren "Fiyat PR'ı" açık olanların değişiklikleri `fiyat-<kullanıcı>` dalından "Eşya fiyatları (kullanıcı)" başlıklı PR olarak gelir; açıklamada eski ve yeni fiyatlar yazar.
- **Yeni pot simgesi:** slotun ekran görüntüsünü (rakam dahil, yaklaşık 45×45 piksel) `potlar/` klasörüne `4 - Ad.png` adıyla ekle. Baştaki sayı kartta sırayı belirler.
- **`.bat` dosyalarının satır sonu CRLF kalmalı.** `.gitattributes` bunu kendisi ayarlar; elle değiştirme.

## 4. Denemeden önce

- `python ko_takip.py` (ya da `Kur_ve_Baslat.bat`) ile uygulama hatasız açılıyor mu?
- **Test Et** penceresinde değiştirdiğin bölge doğru okunuyor mu?
- Birkaç dakika takip et. Uygulama klasöründe `hata_kaydi.txt` oluştu mu? Oluştuysa içindekini Değişiklik İsteğine ekle.
- OCR / okuma değişikliğinde:
  - Raporda **Altın net** ile **Coin** birbirine yakın mı? Uzaksa drop ve coin kaçıyor demektir.
  - Ayarlar → Sistem → **Teşhis kaydı** açıksa, oturumun ilk ~5 dakikasındaki mesaj kutusu kareleri `Raporlar/teshis_log/` klasörüne kaydedilir. Sorunları incelemek için kullanışlıdır (depoya gitmez).

## 5. Dosyalar kısaca

| Dosya | Ne iş yapar |
|---|---|
| `ko_takip.py` | Giriş noktası: paketleri yükler, `App`'i açar. Eski adları da verir (`ko_takip.App`, `ko_takip.HISTORY_PATH` ...) |
| `ortam.py` | Uygulama klasörü, veri dosyalarının yolları, `log_error`, `save_cfg_file` |
| `okuma.py` | Okuma döngüsü (`Worker`) ve tek kare yakalama (`grab_game`) |
| `bekci.py` | Kilitlenme bekçisi: arayüz / takip döngüsü 45 sn ilerlemezse iş parçacığı dökümünü `hata_kaydi.txt`'ye yazar, olay akışına ve Telegram'a haber verir (uykudan dönüş takılma sayılmaz) |
| `bolge_bul.py` | 'Bölgeleri Ayarla' otomatik: arayüz parçaları karede bulunur (can / mana barları, renkli tablo barları, parti can barları, yarı saydam mesaj kutusunun kenar çizgileri, Location noktaları, envanter ızgarası), bölgeler yerleştirilip okuyucularla doğrulanır; oyunun arayüz ölçeği ölçülür (`son_olcek`, ayarda `ui_scale`) ve bütün uzaklıklar onunla çarpılır |
| `arayuz/` | Ana pencere `App` (bkz. aşağıdaki tablo) |
| `web/` | Web arayüzü: `veri.py` anlık görüntüden tarayıcıya giden sözlükler (Tk'siz, saf), `sunucu.py` yerel sunucu (yalnız 127.0.0.1, açılışta üretilen anahtar, `Host` denetimi, CSP), `pencere.py` Edge / Chrome uygulama kipinde pencere |
| `webui/` | Web arayüzünün sayfası: `index.html`, `app.css`, `app.js` (kütüphanesiz; exe'ye `--add-data "webui;webui"` ile gömülür). Kaynaktan çalışırken dosyalar her istekte diskten okunur: sayfayı yenilemek yeter |
| `metinler.py` | Telegram ve özet metinleri: `/durum`, saatlik özet, bitiş özeti, gün / hafta özeti, "Diğer hesaplarım" blokları (Tk'siz, saf işlevler) |
| `tracker.py` | `Tracker`: bütün durum alanları (`reset`), duraklatma, olay kaydı, zamanlayıcılar, Test Et (`diagnose`) |
| `takip/` | `Tracker`'ın parçaları: `satirlar` (coin, drop, mob), `parti`, `slot` (konum, yakındakiler, KS), `tur` (envanter, satış), `pot` (pot, kendi can, ağırlık), `devam` (`devam.json`, geçmişten devam), `durum` (`snapshot`, `durum.json`) |
| `detectors.py` | Mesaj kutusu satır okuyucu (`LineReader`), parti can barları, envanter, pot bulucu + rakam okuyucu |
| `core.py` | Aşağıdaki beş dosyanın bütün adlarını verir (`core.parse_line`, `core.build_report` ...) |
| `ayar.py` | Sürüm (`VERSION`), varsayılan ayarlar (`DEFAULT_CONFIG`), `load_config` (sınırlar), güncelleme yardımcıları |
| `ocr.py` | Tesseract, tek / toplu OCR, mesaj kutusu satırlarını ayırma |
| `isimler.py` | Ad karşılaştırma: `NameBook` (oyuncu adları), `ItemBook` (eşya adları) |
| `cozumle.py` | Okunan metni çözme: satır (`parse_line`), parti tablosu, altın, kesirler, konum |
| `rapor.py` | Biçim (`fmt_coin`) ve rapor (txt / html / csv), olay adları (`EVENT_KINDS`) |
| `capture.py` | Oyun penceresinden görüntü alma (WGC / PrintWindow / ekran) |
| `ko_telegram.py` | Telegram gönderim kuyruğu ve komut dinleme |
| `itemdb.py` | Eşya listesi (`esyalar.json`) ve oturum geçmişi; + seviyesi: `split_grade` / `grade_label`, eşyada `lv` (seviye fiyatları) ve `bg` (düşen seviye), `ItemDB.resolve('Raptor (+7)')` → (asıl eşya, seviye) |
| `ko_piyasa.py` | Oyun pazarından eşya fiyatı (4.8: Pazar Fiyat API, `X-API-Key`; önceden enucuzgb.com): tekilleştirme, uç değer atma, medyan, önbellek; `fetch_grades`: bir eşyanın bütün + seviyeleri tek istekte |
| `ortak_drop.py` | Ortak loot: ortak kasılan slotlarda değerli dropun partideki kişilere pay edilmesi, kişi başı net ve en az aktarımla hesaplaşma (takip/durum.py snapshot'ta çağırır) |
| `analiz.py` | Geçmişten slot karşılaştırması, drop şansı, gün / hafta özeti ve haftalık grafik (arayüzden bağımsız) |
| `ko_fiyat_pr.py` | Fiyat değişikliklerini depoya PR olarak gönderme |
| `ui.py`, `tray.py` | Görsel bileşenler, sistem tepsisi |
| `mini.py` | Mini bilgi ekranı: `view()` anlık görüntüden yazılacakları hesaplar (Tk'siz), `MiniOverlay` çerçevesiz hep üstte pencere |
| `uyum.py` | Bölünen dosyaların eski adları: `ko_takip.X = ...`, `tracker.X = ...`, `core.X = ...` değişikliği X'in taşındığı dosyaya da yazılır |

`arayuz/` klasörü: `App` aşağıdaki bölümlerin birleşimidir (karışım sınıfları; hepsi aynı `self`'i paylaşır, metot adları bölünmeden önceki gibi).

| Dosya | Ne iş yapar |
|---|---|
| `cerceve.py` | `__init__`, `_build`, widget yardımcıları, olay kuyruğu (`_poll` / `_drain`), saniyelik / dakikalık zamanlayıcı, kapanış |
| `sekme_ana.py` | Ana ekran kartları ve `_refresh` |
| `sekme_droplar.py` | Drop'lar sekmesi, tur düğmeleri, sağ tık menüleri |
| `sekme_esyalar.py`, `sekme_gecmis.py`, `sekme_analiz.py` | Eşyalar, Geçmiş, Analiz sekmeleri |
| `sekme_ayarlar.py` | Ayarlar, Test Et, Bölgeleri Ayarla |
| `oturum.py` | Başlat / durdur / duraklat, rapor ve geçmiş kaydı, takibe devam, fiyat PR'ı |
| `telegram.py` | Telegram komutları, saatlik / gün / hafta özeti gönderimi, hatırlatmalar |
| `pazar.py` | Pazar fiyatları, ortak eşya listesi eşitleme |
| `guncelleme.py` | Güncelleme denetle / indir / uygula |
| `mini_tepsi.py` | Mini ekran, sistem tepsisi, uyarı sesi |
| `web.py` | Web arayüzünün bağlantısı: sunucuyu açar / kapatır, sunucudan gelen komutları (`_wk_<ad>`) arayüz iş parçacığında çalıştırır (`web_komut` → kuyruk → `_web_pump`). Web'e yeni komut: buraya `_wk_<ad>(self, b)` ekle; pencere açan (modal) yol kullanma, reddi `ValueError` ile bildir |
| `ortak.py` | Ortak renkler, bölge açıklamaları |

**Yeni bir ayar eklerken:**
1. `ayar.py` → `DEFAULT_CONFIG` içine varsayılan değeri ekle. Sayıysa `load_config` içine sınır (clamp) ekle.
2. `arayuz/sekme_ayarlar.py` → `_build_settings` içine arayüz satırını ekle. Sayıysa `_settings_save` içindeki sayı listesine de ekle.

**Yeni bir uyarı türü eklerken:**
1. `tracker.py` → `reset()` içindeki `state` sözlüğüne anahtarını ekle; `takip/durum.py` → `active_alarms()` listesine de ekle.
2. Mümkünse `_low_alarm` yardımcısını kullan; ardışık okuma onayı hazır gelir.
3. Raporda düzgün adla görünmesi için `rapor.py` → `EVENT_KINDS`, ekran görüntüsü dosya adı için `tracker.py` → `SHOT_SLUG`.

**Yeni bir bölüm (dosya) eklerken:**
- Arayüz: `arayuz/` içine `class XBolumu(object)` taşıyan bir dosya aç. `arayuz/__init__.py`'de dosyayı `App`'in tabanlarına ve `MODULLER` listesine ekle.
- Takipçi: `takip/` içine aynı biçimde bir dosya aç. `tracker.py`'de `Tracker`'ın tabanlarına ve `uyum.eski_adlari_yansit` listesine ekle. Yeni durum alanları yine `reset()`'e yazılır.
- Aynı adlı metot iki bölümde olmamalı; olursa hangisinin geçerli olduğu taban sırasına bağlı kalır.

## 6. Yeni sürüm yayınlama

Sürümü tek bir kişi yayınlasın.

1. `main` güncel ve denenmiş olsun.
2. Ayrı bir dalda:
   - `ayar.py` → `VERSION = "4.3"` (yeni sürüm numarası)
   - `OKU_BENI.txt` başına "4.3 YENİLİKLER" bölümünü yaz

   Bunu Değişiklik İsteğiyle `main`'e birleştir.
3. `main`'i çek (`git checkout main && git pull`) ve `Exe_Olustur.bat` ile `KO_Takip.exe`'yi derle.
4. Depo sayfası → **Releases → Draft a new release** (ya da `gh release create`):
   - Etiket: `v4.3`, hedef: `main`
   - Başlık: `KO Takip 4.3`; notlara yenilikleri ve `SHA256: <exe'nin sha256'sı>` satırını yaz (program yalnız
     bu satır varsa kendini günceller)
   - `KO_Takip.exe`'yi dosya alanına sürükle → **Publish release**

Sürüm numarası: küçük düzeltme `4.3.1`, yeni özellik `4.4`, büyük değişiklik `5.0`.
