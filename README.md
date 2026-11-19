# KO Takip

Knight Online için **ekran okuyan** drop / uyarı takipçisi (Windows).
Oyun penceresini Windows Graphics Capture ile okur, yazıları Tesseract OCR ile çözer.
**Oyuna dokunmaz:** belleğe erişmez, tuşa basmaz, paket göndermez; yalnızca ekrana bakar.

Sürüm: **4.3**

## Neler yapar?

**Kazanç takibi**
- Drop'lar: kim ne düşürdü, adet ve tahmini değer (Eşyalar sekmesindeki fiyatlarla).
- Coin ve envanterdeki altın: brüt coin + gerçek bakiye değişimi (Genie potu, tamir gibi harcamalar düşülmüş), başlangıç altını.
- Kesilen mob sayısı (tahmini; her `Picked up X Coins` satırı bir mob) ve mob adı.
- Drop oranları: "her ~7 mobda 1" (drop listesinde ve raporda).
- Saatlik hız, oturum geçmişi, spotlara göre karşılaştırma ve analiz grafikleri.
- TXT / HTML / CSV rapor.

**Uyarılar** (ses + ekran + isteğe bağlı Telegram, olay anının ekran görüntüsüyle)
- Karakter öldü, bağlantı koptu (DC), oyun penceresi kapandı.
- Parti kişi sayısı azaldı, parti üyesinin canı düştü.
- Kendi canın / manan düştü, ağırlık doldu, envanter doldu.
- Pot azaldı: `potlar/` klasöründeki simgeler envanterde **kendiliğinden bulunur**, adetleri okunur; pot başına eşik.
- **Bitiş tahmini:** potlar ne kadar yeter, envanter / ağırlık ne zaman dolar; pot bitmeden önce uyarı.
- Genie durdu, X dakikadır kazanç yok (takılma), değerli drop düştü.

**Telegram**
- Uyarılar ve değerli drop'lar ekran görüntüsüyle gelir.
- Saatlik özet, takip bitince özet.
- Sessiz saatler: bu aralıkta sadece kritik uyarılar (ölüm, DC, oyun kapanması, kendi canın) sesli gelir.
- Süren kritik uyarı için hatırlatma.
- Komutlar: `/durum` `/goruntu` `/ozet` `/rapor` `/duraklat` `/devam` `/yardim`.

**WhatsApp** (CallMeBot, ücretsiz, sadece metin)
- Uyarılar, değerli drop'lar ve isteğe bağlı özetler; sessiz saatlerde sadece kritik uyarılar.
- Kurulum: Ayarlar → WhatsApp (ayrıntı `OKU_BENI.txt`).

**Güncelleme:** açılışta yeni sürüm varsa üstte bildirim çıkar, tıklayınca indirme sayfası açılır.

## Kurulum

### Python ile çalıştırma
1. `Kur_ve_Baslat.bat` dosyasına çift tıkla.
   Eksikse Python 3.12 ve Tesseract OCR'ı (winget ile) kurar, `requirements.txt` paketlerini yükler, uygulamayı açar.

### Tek dosya exe oluşturma
1. Python ve Tesseract kurulu bir bilgisayarda `Exe_Olustur.bat` dosyasını bir kez çalıştır.
2. Aynı klasörde `KO_Takip.exe` oluşur. Tesseract ve pot simgeleri bu dosyanın içine gömülüdür, başka bilgisayara tek başına kopyalanabilir.

Exe yaklaşık 195 MB olduğu için depoya eklenmez (GitHub 100 MB üstünü kabul etmez). Paylaşmak için GitHub **Releases** bölümüne yükle.

## İlk ayar
1. Oyunu aç (1920×1080 önerilir). **Bölgeleri Ayarla** ile kutuları sırayla çiz: mesaj kutusu, Party War Board, ekran ortası, karakter adı, sohbet, parti paneli, envanter ızgarası, altın, kendi can/mana, ağırlık.
   Varsayılan kutular 1920×1080 istemci için hazırdır; doğru olanları **Enter** ile geç.
2. **Test Et** ile her bölgenin ne okuduğunu gör.
3. Spot adını yaz ve **Başlat**'a bas. Pot, ağırlık ve altın okumak için oyunda envanter açık kalmalı.

### Pot ekleme
Pot slotunun ekran görüntüsünü (rakam dahil, yaklaşık 45×45 piksel) `potlar/` klasörüne `4 - Ad.png` biçiminde koy. Baştaki sayı, karttaki sırayı belirler.

### Telegram
1. @BotFather'a `/newbot` yaz, aldığın token'ı **Ayarlar → Telegram**'a yapıştır.
2. **Bağlan**'a bas, sonra kendi botuna `/start` yaz.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `ko_takip.py` | Arayüz (tkinter) ve okuma döngüsü |
| `tracker.py` | Uyarı mantığı, sayaçlar, durum dosyası |
| `detectors.py` | Kayan mesaj kutusu okuyucu, can barları, envanter, pot bulucu ve rakam okuyucu |
| `core.py` | Ayarlar, OCR, satır çözme, raporlar |
| `capture.py` | Oyun penceresi yakalama (WGC / PrintWindow / ekran) |
| `ko_telegram.py` | Telegram Bot API (ek kütüphane yok) |
| `itemdb.py` | Eşya listesi ve oturum geçmişi |
| `ui.py`, `tray.py` | Arayüz bileşenleri, sistem tepsisi |
| `esyalar.json` | Eşya adları, fiyatlar, değerli / değersiz işaretleri |
| `potlar/` | Otomatik bulunan pot simgeleri |
| `OKU_BENI.txt` | Ayrıntılı kullanım kılavuzu ve sürüm notları |

Uygulamanın çalışırken ürettiği dosyalar depoya **eklenmez** (bkz. `.gitignore`):

| Dosya | Neden eklenmez |
|---|---|
| `ko_takip.json` | Ayarlar; **Telegram bot token'ı burada**. İlk açılışta otomatik oluşur. |
| `gecmis.json`, `durum.json`, `Raporlar/` | Oturumlar, raporlar, ekran görüntüleri (karakter/parti adları içerir) |
| `*.exe` | Derleme çıktısı |

> ⚠️ `ko_takip.json` dosyasını yanlışlıkla bir yere yüklersen, @BotFather'da `/revoke` ile bot token'ını hemen yenile.

## Geliştirme

Birlikte geliştirme, dal ve Değişiklik İsteği akışı ile sürüm yayınlama adımları: **[GELISTIRME.md](GELISTIRME.md)**
