# Geliştirme rehberi

Bu depoda birlikte çalışırken izlenecek yol. Kural basit: **herkes kendi dalında çalışır, değişiklikler Pull Request (Değişiklik İsteği) ile `main`'e girer.** `main`'e doğrudan push yapılmaz.

## 1. İlk kurulum (bir kez)

1. Depo sahibi seni **Ayarlar → Katkıda bulunanlar** bölümünden **Yazma** yetkisiyle ekler. git.uxidee.com'da hesabın olmalı.
2. [Git](https://git-scm.com/download/win) kur.
3. Depoyu indir:
   ```bash
   git clone https://git.uxidee.com/dmrkfuat/KO_Takip.git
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

f) Depo sayfasında çıkan **Yeni Değişiklik İsteği** düğmesine bas. Açıklamaya **ne değiştiğini** ve **nasıl denendiğini** yaz.
g) Başka biri bakar, sorun yoksa **Birleştir**'e basar. Birleştirdikten sonra dalı silebilirsiniz.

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
| `ko_takip.py` | Arayüz, okuma döngüsü (`Worker`), Telegram komutları, zamanlayıcı |
| `tracker.py` | Tüm uyarı mantığı ve sayaçlar (`Tracker`), `durum.json`, Test Et (`diagnose`) |
| `detectors.py` | Mesaj kutusu satır okuyucu (`LineReader`), parti can barları, envanter, pot bulucu + rakam okuyucu |
| `core.py` | Varsayılan ayarlar (`DEFAULT_CONFIG`), OCR yardımcıları, satır çözme (`parse_line`), raporlar |
| `capture.py` | Oyun penceresinden görüntü alma (WGC / PrintWindow / ekran) |
| `ko_telegram.py` | Telegram gönderim kuyruğu ve komut dinleme |
| `itemdb.py` | Eşya listesi (`esyalar.json`) ve oturum geçmişi |
| `ko_piyasa.py` | Oyun pazarından eşya fiyatı (enucuzgb.com): tekilleştirme, uç değer atma, medyan, önbellek |
| `analiz.py` | Geçmişten slot karşılaştırması, drop şansı, gün / hafta özeti ve haftalık grafik (arayüzden bağımsız) |
| `ko_fiyat_pr.py` | Fiyat değişikliklerini depoya PR olarak gönderme |
| `ui.py`, `tray.py` | Görsel bileşenler, sistem tepsisi |
| `mini.py` | Mini bilgi ekranı: `view()` anlık görüntüden yazılacakları hesaplar (Tk'siz), `MiniPanel` çerçevesiz hep üstte pencere |

**Yeni bir ayar eklerken:**
1. `core.py` → `DEFAULT_CONFIG` içine varsayılan değeri ekle. Sayıysa `load_config` içine sınır (clamp) ekle.
2. `ko_takip.py` → `_build_settings` içine arayüz satırını ekle. Sayıysa `_settings_save` içindeki sayı listesine de ekle.

**Yeni bir uyarı türü eklerken:**
1. `tracker.py` → `reset()` içindeki `state` sözlüğüne anahtarını ekle; `active_alarms()` listesine de ekle.
2. Mümkünse `_low_alarm` yardımcısını kullan; ardışık okuma onayı hazır gelir.
3. Raporda düzgün adla görünmesi için `core.py` → `EVENT_KINDS`, ekran görüntüsü dosya adı için `tracker.py` → `SHOT_SLUG`.

## 6. Yeni sürüm yayınlama

Sürümü tek bir kişi yayınlasın.

1. `main` güncel ve denenmiş olsun.
2. Ayrı bir dalda:
   - `core.py` → `VERSION = "4.3"` (yeni sürüm numarası)
   - `OKU_BENI.txt` başına "4.3 YENİLİKLER" bölümünü yaz

   Bunu Değişiklik İsteğiyle `main`'e birleştir.
3. `main`'i çek (`git checkout main && git pull`) ve `Exe_Olustur.bat` ile `KO_Takip.exe`'yi derle.
4. Depo sayfası → **Sürümler → Yeni Sürüm**:
   - Etiket: `v4.3`, hedef: `main`
   - Başlık: `KO Takip 4.3`; notlara yenilikleri yaz
   - `KO_Takip.exe`'yi ekler alanına sürükle → **Yayınla**

Sürüm numarası: küçük düzeltme `4.3.1`, yeni özellik `4.4`, büyük değişiklik `5.0`.
