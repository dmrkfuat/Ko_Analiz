# KO Takip

Knight Online için **ekran okuyan** drop / uyarı takipçisi (Windows).
Oyun penceresini Windows Graphics Capture ile okur, yazıları Tesseract OCR ile çözer.
**Oyuna dokunmaz:** belleğe erişmez, tuşa basmaz, paket göndermez; yalnızca ekrana bakar.

Sürüm: **4.8.0**

## Neler yapar?

**Kazanç takibi**
- Drop'lar: kim ne düşürdü, adet ve tahmini değer (Eşyalar sekmesindeki fiyatlarla).
- Coin ve envanterdeki altın: brüt coin + gerçek bakiye değişimi (Genie potu, tamir gibi harcamalar düşülmüş), başlangıç altını.
- Kesilen mob sayısı (tahmini; her `Picked up X Coins` satırı bir mob) ve mob adı.
- Drop oranları: "her ~7 mobda 1" (drop listesinde ve raporda).
- Saatlik hız, oturum geçmişi, spotlara göre karşılaştırma ve analiz grafikleri.
- **Tur:** town'a gidip eşyaları satınca (envanter boşaldı + altın arttı / town / ölüm) ekran yeni turdan devam eder; oturum toplamı arkada kalır. Elle: 'Yeni tur', Telegram `/tur`.
- **Net kazanç:** pot ve Genie (Spirit of Genie, Genie Hammer) fiyatlarını yazarsan harcananlar (okunan adedin azalmasından) kazançtan düşülür. Genie fiyatları oyun pazarındaki ilanlardan da alınabilir (Ayarlar > Pazar sunucusu; medyan, uç değerler atılır; paket fiyatı tane fiyatına çevrilir: Spirit of Genie 10'lu, Genie Hammer 30'lu).
- **Slot karşılaştırması:** slot başına mob / coin / drop / kazanç / pot / net kazanç (saatlik), KS uyarısı ve en iyi saat.
- **Drop şansı:** mob başına her eşya kaç mobda bir ve ne sıklıkla düşüyor.
- TXT / HTML / CSV rapor.
- **+ seviyesi:** oyun mesajında eşyanın + seviyesi yazmaz; drop varsayılan seviyede sayılır. Farklı düşen dropu işaretle (Drop'lar'da sağ tık, Telegram `/seviye Raptor 7`, web arayüzünde satıra tıkla): kazanç o seviyenin fiyatıyla (Eşyalar'daki seviye fiyatı ya da pazar).
- **TL karşılığı ve oturum hedefi:** 1 GB'nin TL fiyatını girersen kazancın TL karşılığı her yerde yazar (`/gb 380`); oturum hedefi koyarsan yüzdesi ve kalan süre görünür, ulaşınca bir kez haber verilir (`/hedef 20m`).

**Uyarılar** (ses + ekran + isteğe bağlı Telegram, olay anının ekran görüntüsüyle)
- Karakter öldü (ölüm yazısı ya da can 0), bağlantı koptu (DC), oyun penceresi kapandı, **oyun dondu** (pencere açık ama görüntü gelmiyor).
- Envanter dolmadan önce haber (doluş hızına göre 10 dk kala).
- Parti kişi sayısı azaldı (Party War Board kapalıyken sayı sağdaki parti panelinden).
- Manan düştü, ağırlık doldu, envanter doldu.
- Potlar (uyarı yok, yalnız gösterilir): `potlar/` klasöründeki simgeler envanterde **kendiliğinden bulunur**, adetleri, harcanan adet ve ne kadar yeteceği Potlar kartında yazar. Hazır simgeler: 1920 MP, 1920 MP DC (satın alınan, mor), 720 HP, 480 MP, Wolf, Genie, Genie Hammer (Wolf ve Genie için kalan süre = adet × kullanım süresi).
- **Bitiş tahmini:** potlar ne kadar yeter, envanter / ağırlık ne zaman dolar.
- Genie durdu, X dakikadır kazanç yok (takılma), değerli drop düştü.
- Değerli drop normalden çok uzun süredir gelmiyor (geçmişteki sıklığa göre).
- Parti üyesi ayrıldı / katıldı (adıyla).
- **KS uyarısı:** son 15 dk'da kesilen mob normalin %60'ının altına inerken sol alttaki `Location` listesinde tanımadığın biri varsa. Etraftaki farmcılar kazancını düşürmedikçe uyarı çalmaz. Tanıdıklar: kendin, parti üyelerin, ayardaki liste ve takip başlarken etrafta olanlar. İstersen "her yabancı gelince" moduna alınır.

**Telegram**
- Uyarılar ve değerli drop'lar ekran görüntüsüyle gelir; altlarında **Görüntü · Durum · Gördüm** düğmeleri.
- `/menu` düğmeli menü açar; yazı kutusunun yanındaki Menü (/) düğmesi komutları listeler. Telefondan `/baslat`, `/durdur`, `/guncelle`.
- Saatlik özet, takip bitince özet; ikisinde ve `/durum`'da masraf dökümü (Genie 2 × 421K = 842K …, toplam masraf, net kazanç).
- Gün sonu özeti ve pazartesi haftalık grafikli özet (program o saatte kapalıysa açılınca gelir).
- Sessiz saatler: bu aralıkta sadece kritik uyarılar (ölüm, DC, oyun kapanması) sesli gelir.
- Süren kritik uyarı için hatırlatma.
- Komutlar: `/durum` `/goruntu` (`/ss`, takip kapalıyken de) `/pot` `/yakin` `/tanidik Ad` `/ozet` `/gun` `/dun` `/hafta` `/fiyat` `/rapor` `/duraklat` `/devam` `/yardim`.

**Slot (spot) algılama**
- Sol üstteki konumdan kestiğin slot bulunur, Spot kutusu kendiliğinden dolar; slot değişince olay listesine yazılır.
- Slot değişen oturum geçmişe slot başına ayrı kayıt olarak düşer, rapor slot başına süre / mob / kazanç gösterir: analiz slot bazlı.

**Eşya fiyatları**
- Açılışta depodaki ortak `esyalar.json` indirilir: yeni eşyalar ve değişen fiyatlar gelir, senin değiştirdiklerin korunur.
- Takip bitince fiyatı olmayan eşyalar sorulur; girdiğin fiyatlar `esyalar.json`'a yazılır.
- İstersen fiyat değişikliklerin takip bitince / program kapanırken depoya **otomatik PR** olarak gider (Ayarlar → Sistem, `repository` yetkili token).

**Parti**
- Partide coin ortak: senin aldığın coin her üyenin kazancına da yazılır; her üye yalnız partiye katıldığı andan itibaren alır (sonradan gelen sıfırdan başlar, ayrılanın coini ayrıldığı anda durur). Parti toplamı = herkesin coini + eşyalar.

**Mini ekran**
- Üstteki **Mini ekran** düğmesi (ya da tepsi menüsü) oyunun üstünde duran küçük bir pencere açar: durum, süre, tahmini kazanç ve saatlik hız, coin, mob, parti, envanter / ağırlık, son drop.
- Başlıktan sürüklenir (yeri hatırlanır); başlat / duraklat, ana pencereyi aç, kapat düğmeleri var. Uyarıda başlık kırmızı yanıp söner; sağ tıkla saydamlık seçilir. Ana pencere tepsideyken de açık kalır.

**Web arayüzü**
- Üstteki **Web** düğmesi aynı takibi ayrı bir pencerede web sayfası olarak gösterir (Canlı, Drop'lar, Olaylar, Eşyalar, Geçmiş, Ayarlar): Başlat / Duraklat / Durdur, + seviyesi, satış fiyatı, eşya düzenleme, soruları cevaplama oradan da yapılır.
- Yalnız bu bilgisayardan açılır (127.0.0.1) ve her açılışta yeni bir anahtar üretir. Bölge çizme, Test Et ve ayarların tamamı masaüstü penceresinde kalır.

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
1. Oyunu aç (1920×1080 önerilir). **Bölgeleri Ayarla** ile kutuları sırayla çiz: mesaj kutusu, Party War Board, ekran ortası, karakter adı, sohbet, parti paneli, envanter ızgarası, altın, kendi can/mana, ağırlık, yakındaki oyuncular (`Location` listesi), konum satırı.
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
| `ko_takip.py` | Giriş noktası (programı başlatır) |
| `arayuz/` | Arayüz (tkinter): her sekme ve her iş (oturum, Telegram, güncelleme, mini ekran) ayrı dosyada |
| `okuma.py` | Okuma döngüsü (oyun görüntüsünü alıp bölgeleri işler) |
| `tracker.py`, `takip/` | Uyarı mantığı ve sayaçlar: satırlar, parti, slot, tur, pot, takibe devam, durum dosyası |
| `metinler.py` | Telegram ve özet metinleri |
| `detectors.py` | Kayan mesaj kutusu okuyucu, can barları, envanter, pot bulucu ve rakam okuyucu |
| `core.py` | Ayarlar (`ayar.py`), OCR (`ocr.py`), ad eşleştirme (`isimler.py`), satır çözme (`cozumle.py`), raporlar (`rapor.py`) |
| `capture.py` | Oyun penceresi yakalama (WGC / PrintWindow / ekran) |
| `ko_telegram.py` | Telegram Bot API (ek kütüphane yok) |
| `ko_fiyat_pr.py` | Fiyat değişikliklerini depoya PR olarak gönderme (Forgejo API) |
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
| `esyalar_sunucu.json` | Son eşitlemedeki ortak eşya listesi (birleştirme için; her bilgisayarda kendisi oluşur) |
| `*.exe` | Derleme çıktısı |

> ⚠️ `ko_takip.json` dosyasını yanlışlıkla bir yere yüklersen, @BotFather'da `/revoke` ile bot token'ını hemen yenile.

## Geliştirme

Birlikte geliştirme, dal ve Değişiklik İsteği akışı ile sürüm yayınlama adımları: **[GELISTIRME.md](GELISTIRME.md)**
