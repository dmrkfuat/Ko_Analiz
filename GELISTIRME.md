# Geliştirme rehberi

Bu depoda birlikte çalışırken izlenecek yol. Kural basit: **herkes kendi dalında çalışır, değişiklikler Pull Request (Değişiklik İsteği) ile `main`'e girer.** `main`'e doğrudan push yapılmaz.

## 1. İlk kurulum (bir kez)

1. Depo herkese açık: okumak ve indirmek için bir şey gerekmez. Dal gönderebilmek için depo sahibi seni GitHub'da depo
   **Settings → Collaborators** bölümünden ekler (GitHub hesabın olmalı). Eklenmediysen depoyu çatallayıp (fork)
   Değişiklik İsteği açabilirsin.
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
| `detectors.py` | Mesaj kutusu satır okuyucu (`LineReader`), parti paneli (`PartyHP`: mana barı + üstünde can barı yapısı; kişi sayısı, can, adlar), envanter, pot bulucu + rakam okuyucu |
| `core.py` | Aşağıdaki beş dosyanın bütün adlarını verir (`core.parse_line`, `core.build_report` ...) |
| `ayar.py` | Sürüm (`VERSION`), varsayılan ayarlar (`DEFAULT_CONFIG`), `load_config` (sınırlar), güncelleme yardımcıları |
| `ocr.py` | Tesseract, tek / toplu OCR, mesaj kutusu satırlarını ayırma |
| `isimler.py` | Ad karşılaştırma: `NameBook` (oyuncu adları; `nearest` / `twin`, `UNREAD` = 'Okunamayan ad'), `ItemBook` (eşya adları) |
| `cozumle.py` | Okunan metni çözme: satır (`parse_line`), parti tablosu, altın, kesirler, konum |
| `rapor.py` | Biçim (`fmt_coin`) ve rapor (txt / html / csv), olay adları (`EVENT_KINDS`) |
| `capture.py` | Oyun penceresinden görüntü alma (WGC / PrintWindow / ekran) |
| `ko_telegram.py` | Telegram gönderim kuyruğu, komut ve düğme (callback) dinleme, düğmeli menü (`menu_markup`), komut listesi (`COMMANDS`) |
| `itemdb.py` | Eşya listesi (`esyalar.json`) ve oturum geçmişi; + seviyesi: `split_grade` / `grade_label`, eşyada `lv` (seviye fiyatları) ve `bg` (düşen seviye), `ItemDB.resolve('Raptor (+7)')` → (asıl eşya, seviye) |
| `ko_piyasa.py` | Oyun pazarından eşya fiyatı (4.8: Pazar Fiyat API, `X-API-Key`; önceden enucuzgb.com): tekilleştirme, uç değer atma, medyan, önbellek; `fetch_grades`: bir eşyanın bütün + seviyeleri tek istekte; `wait=false` kuyruğu (`Pending`: tazelenen kayıt sonra yeniden sorulur) |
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
3. `main` dalını çek (`git checkout main && git pull`) ve `Exe_Olustur.bat` ile `KO_Takip.exe` dosyasını derle. Exe'yi boş bir klasörde bir kez açıp dene.
4. İlk kurulum paketini hazırla: `KO_Takip_<sürüm>.zip` = `KO_Takip.exe` + `esyalar.json` + `OKU_BENI.txt` + `.env`.
   `esyalar.json` depodaki ortak liste olmalı (`git show main:esyalar.json`), kendi klasöründeki kişisel listen değil.
   `.env` yalnız pazar servisi anahtarını taşır (`PAZAR_API_KEY`; depo sahibinin kararıyla pakette herkese açık
   dağıtılır, depoya commit edilmez). Pakete `ko_takip.json`, `gecmis.json`, `Raporlar/` **koyma** (token ve kişisel
   veri içerirler).
5. Depo sayfası → **Releases → Draft a new release** (ya da `gh release create`):
   - Etiket: `v4.3`, hedef: `main`
   - Başlık: `KO Takip 4.3`; notlara yenilikleri ve `SHA256: <KO_Takip.exe dosyasının sha256 değeri>` satırını yaz
     (program yalnız bu satır varsa kendini günceller)
   - İki dosya yükle: `KO_Takip.exe` (adı tam böyle olmalı; program güncellemeyi bu adla arar) ve
     `KO_Takip_<sürüm>.zip` (ilk kurulum için) → **Publish release**

Sürüm numarası: küçük düzeltme `4.3.1`, yeni özellik `4.4`, büyük değişiklik `5.0`.

## 7. İki programın birleştirilmesi (4.8)

Bu program ile Engin'in `ko_analiz` 4.17'si (github.com/enginozturk28/ko_analiz) tek projede birleşti. Taban bu depodur
(satır takibi, parti / ortak loot, slot, tur, test altyapısı); Engin'in programından daha iyi olan mantık alan alan
taşındı. Karar ölçümle verildi (30.11.2026): programın kaydettiği 595 olay görüntüsü, iki gerçek ekran kaydı (10 dk,
1800 kare), 9 saatlik satır günlüğü (8377 satır, 1511 drop) ve canlı pazar servisi. Engin'in kodu kopyalanmadı: aynı
yöntem bizim yapıya yeniden yazıldı ve ölçümle doğrulandı.

| Alan | Bizim | Engin'in | Karar |
|---|---|---|---|
| Mesaj kutusu satır okuma | satır hafızası, kayma algılama | toplu OCR, coin rakamı doğrulaması | Bizim + toplu OCR ve rakam doğrulaması (1. aşama) |
| Eşya adı eşleştirme | kelime benzerliği (%65): 160 eşyada 4 yanlış bağlama | kelime başına harf farkı: 0 yanlış, 28 kaçırma | Engin'in kuralı + `rn`/`m` ve sondaki çöp harf düzeltmesi (1. aşama) |
| Drop sahibi adı | 1511 dropta 0 kayıp, 0 şüpheli | okunamayan ad kovası, tam partide en yakın üye | Bizim + iki incelik (`_unknown_member`, `NameBook.nearest`) |
| Parti paneli: kişi sayısı | 462 görüntünün 250'si (%54) tabloyla aynı | 384'ü (%83; panel görünürken %96) | Engin'in yöntemi (`detectors.PartyHP`); 596 görüntüde onunkiyle birebir |
| Parti paneli: adlar | slotların %34'ü tabloyla aynı / benzer | %93 (ama yalnız %42'si birebir) | Engin'in yöntemi; üyelik için yine tablo |
| Parti üyelerinin adı | Party War Board (adlar temiz) | panel (oylamayla) | Tablo; sayı tablo kapalıyken panelden |
| Ölüm | ölüm yazısı: 32/32 | ölüm yazısı 32/32 + can barı 0: 28/32 | Yazı + ikinci sinyal (can SAYISI 0) |
| Kendi can | sayı okuma: kesin (564/595 okundu) | bar: 572/595 bulundu, %5'i yanlış yüzde | Bizim |
| Envanter | aynı okuyucu | aynı okuyucu | Aynı; dolmadan önce haber eklendi |
| Masraf (pot) | envanterdeki simge + adet | 'Using …' satırları | Bizim: kayıtlarda 'Using' satırları skill, pot görünmüyor |
| Yakalama oturumu | her açılışta yeni WGC | tek ortak oturum (çökme düzeltmesi) | Bizim: 25 aç / kapa turunda çökme yok (windows-capture 2.0.1) |
| Oyun dondu / çökme kaydı / pencere başlığı | yok | var | Engin'inki |
| Pazar: istek | bekleyen bağlantı (150 sn'ye kadar), eşya başına 2-4 istek | `wait=false` kuyruk, eşya başına 1 `contains` | Engin'in kuyruğu; satış + alış için 2 istek |
| Pazar: fiyat seçimi | en düşük satış (tuzak ilan atılır) / en yüksek alış / orta | en ucuz 5 satıcının ortancası | Bizim (kullanıcı seçer; alış teklifleri de var) |
| + seviyesi, TL karşılığı, oturum hedefi | yok | var | Engin'inki (2. aşama) |
| Telegram | 30+ komut, özetler, sel koruması | düğmeli menü, komut listesi, başlat / durdur / güncelle | Bizim + onun düğmeleri ve komutları |
| Web arayüzü | yok | var (tek arayüz) | Onun görünümü, ikinci pencere olarak (3. aşama) |
| Spot kıyası, envanter ön uyarısı | yok | var | Engin'inki |
| Ortak loot, slot, tur, KS, yan hesaplar, devam kaydı | var | yok | Bizim |
| Güncelleme | GitHub release + SHA256, yerinde güncelle | version.json + LFS, `yayinla.py` | Bizim (yayın tek kişide, elle) |

**Alınmayanlar ve nedeni**
- *'Using' satırından masraf sayımı:* iki gerçek kayıtta bu satırlar skill adları; pot yalnız 5 kez görünüyor. Envanter
  sayımı doğru sonuç veriyor.
- *Tek ortak WGC oturumu:* onun gördüğü çökme bizim kütüphane sürümünde tekrarlanmadı; bizimki oyun yeniden açılınca
  yeniden bağlanabiliyor.
- *'Mesaj kutusu izlenemiyor' uyarısı:* bizim okuyucu satır hafızasıyla vazgeçmiyor; kesik satır uyarısı zaten var.
- *Motor / web sunucu mimarisi (`engine.py`, `webserver.py`):* bizde karşılıkları var (`tracker` + `arayuz/` + `web/`).
- *Takip sırasında bölgeleri yeniden bulan izleyici (`autodetect.Follower`):* bizde takip başında denetim + mesaj
  kutusu kenar düzeltmesi var; sürekli izleme ayrı bir iş olarak duruyor.
- *Telefon araması (CallMeBot / ikinci Telegram hesabı):* üçüncü taraf servise kullanıcı adı ve uyarı metni gider,
  kurulum ister; karar kullanıcıda.
- *Panel adlarından üyelik:* adların sonuna çöp harf ekleniyor ('SamGGya'), bu da yan hesap kuralıyla (2+ harf uzun ad
  başka karakterdir) çakışıyor.

**Engin'in verisi:** `ko_takip.json` (`regions.self` → `self_hp`, `gb_manual` → `gb_tl`, `market_url` → `market_api`),
`esyalar.json` (`track` → `noearn`; `lv`, `bg` aynı) ve `gecmis.json` (`mobs` → `kills`, `cost_coin` → `pot_cost`)
yüklenirken çevrilir (`ayar.engin_ayari`, `ItemDB.load`, `itemdb._session_compat`).
