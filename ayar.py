# -*- coding: utf-8 -*-
"""Sürüm, uygulama klasörü ve ayarlar: varsayılan ayarlar (DEFAULT_CONFIG), ayar dosyasını okuma / yazma
(sınırlarla), sessiz saatler, bölge kutuları, eşya sözlüğü ve güncelleme yardımcıları (bırakılan _yeni.exe,
değiştirme betiği)."""
import os, re, sys, json, datetime, collections


VERSION = "4.8.0"


FROZEN = getattr(sys, "frozen", False)


# Ayarlar, raporlar, geçmiş: exe'nin / betiğin yanında. Gömülü dosyalar (Tesseract): exe'nin içinde.
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))


RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)


HERE = APP_DIR


# ---------------------------------------------------------------- ayarlar
DEFAULT_CONFIG = {
    # bölgeler: [x0, y0, x1, y1] — oyun penceresinin içine göre (1920x1080 istemcide denenmiş varsayılanlar;
    # farklı çözünürlük / arayüz düzeninde 'Bölgeleri Ayarla' ile yeniden çiz)
    "regions": {
        "log":   [1577, 617, 1916, 1006],   # sistem/loot mesajları kutusu (sağ alt)
        "board": [319, 157, 596, 325],      # Party War Board
        "alert": [596, 360, 1312, 693],     # ekran ortası: DC / ölüm kutusu
        "hud":   [11, 7, 237, 30],          # sol üst: karakter adı
        "chat":  [199, 823, 834, 987],      # sohbet kutusu (Genie mesajları)
        "party_hp": [182, 146, 318, 632],   # parti paneli (can barları)
        "inventory": [1550, 416, 1900, 614], # envanter penceresindeki ana slot ızgarası (7x4)
        "gold": [1598, 375, 1731, 395],     # envanterdeki altın miktarı (ör. 3.703.472)
        # 4.2
        "self_hp": [24, 34, 222, 66],       # sol üst: kendi can ve mana barı (1690/2373, 1186/2804)
        "weight": [1556, 357, 1700, 377],   # envanterdeki 'Weight 1106.1/1850.0'
        # 4.4
        "nearby": [24, 700, 190, 985],      # sol alt: 'Location' listesi (etraftaki oyuncular, renkli noktalar dahil)
        "pos": [40, 74, 210, 92],           # sol üst: bölge ve koordinat ('El Morad 406, 1685') — slot algılama
    },
    "main_name": "",        # boşsa HUD'dan okunur
    "ref_party": 0,         # 0 = otomatik
    "alarm_sound": True,
    "topmost": False,
    "autosave_min": 5,
    "fps": 3,
    "only_blue": True,      # drop satırları mavi renktedir
    "capture": "auto",      # auto: önce oyun penceresinden, olmazsa ekrandan | window | screen
    "game_process": "KnightOnline.exe", "game_title": "",
    "regions_space": "client",   # bölgeler oyun penceresinin içine göre (eski sürüm: "screen")
    # uyarılar (aç/kapa)
    "alarm_dead": True, "alarm_dc": True, "alarm_party": True, "alarm_game": True,
    # 4.8 (birleştirme): oyun dondu / yanıt vermiyor (pencere açık kalır): freeze_sec sn yeni görüntü yoksa uyar
    "alarm_freeze": True, "freeze_sec": 45,
    "genie_enabled": True, "genie_minutes": 5, "genie_party": False,
    "hp_enabled": False,           # 4.8: parti can barları okunmaz (Parti sekmesi kaldırıldı)
    "tg_buttons": True,            # 4.8 (birleştirme): uyarı / değerli drop mesajlarının altında düğmeler
    # 4.8 (birleştirme): parti tablosu (Party War Board) kapalıyken kişi sayısı sağdaki parti panelinden sayılır
    "party_panel": True,
    "gold_enabled": True, "party_members": "",
    "own_chars": "",               # 4.8: diğer hesaplarım (virgülle): saatlik Telegram özetinde onların kazancı da yazılır
    # 4.8: ortak loot — değerli drop o an partideki kişilere eşit pay edilir (ortak_drop)
    "loot_ask": True,              # partideyken yeni slotta ana ekranda 'ortak loot mu?' diye sor
    "loot_slots": "",              # bu slotlarda sormadan ortak ('*' = hepsi)
    "loot_people": "",             # aynı kişinin hesapları + ile: 'Ali+Ali2, Veli+Veli2' (partidekiler otomatik)
    "loot_scope": "degerli",       # 'degerli' (Değerli işaretliler) | 'hepsi' (fiyatı olan her eşya)
    # 4.8: hesap setleri {ana karakter: {own_chars, loot_people, party_members}}: karakter değişince eskisinin
    # ayarı saklanır, yenisinin seti varsa yüklenir (ana hesaplar / Press hesapları gibi)
    "hesap_setleri": {},
    "item_ask": True,              # 4.8: listede olmayan eşya / fiyatsız değerli drop için ana ekranda ve Telegram'da sor
    "line_journal": True,          # 4.8: okunan satır günlüğü (Raporlar/satir_gunlugu.txt)
    "region_check": True,          # 4.8: Başlat'ta bölgeleri dene, okunamayanı otomatik bul ve düzelt
    "ui_scale": 1.0,               # 4.8: oyunun arayüz ölçeği (otomatik bölge bulucu ölçer; yakındakiler okuyucusu kullanır)
    "inv_enabled": True, "inv_free": 0, "inv_cols": 7, "inv_rows": 4, "inv_msg": False,
    # 4.8 (birleştirme): envanter doluş hızına göre şu kadar dk içinde dolacaksa önceden haber (0 = kapalı)
    "inv_warn_min": 10,
    "inv_keywords": "inventory is full|inventory full|not enough space|cannot carry|can't carry|bag is full",
    "valuable_enabled": True, "valuable_scope": "all",
    "shots_enabled": True, "shots_valuable": True,
    "tg_enabled": False, "tg_token": "", "tg_chat": "", "tg_alarm": True, "tg_valuable": True,
    "tg_photo": True, "tg_commands": True,
    # 4.2: karakter durumu
    "self_enabled": True, "self_mp_pct": 0,                          # mana eşiği (% , 0 = kapalı) · 4.7.4: can uyarısı yok
    "weight_enabled": True, "weight_pct": 95,                        # ağırlık bu yüzdeye gelince
    # potlar: 'potlar' klasöründeki simgeler (ör. '1920 MP.png') envanterde otomatik aranır, adetleri okunur
    # 4.8: pot eşiği / 'bitmeden uyar' kaldırıldı: potlar yalnız okunur, harcama ve kalan süre gösterilir
    "pots_enabled": True,
    "pots_every": "Wolf=2, Genie=120",      # 4.3: bir kullanımın süresi (dk): kalan süre = adet × süre (ölçmeye gerek yok)
    # 4.3: açılışta yeni sürüm var mı bak
    "update_check": True,
    # 4.4: yakına tanımadığın biri gelince uyar (KS'ye karşı) — 'Location' listesi okunur
    "stranger_enabled": True,
    "stranger_known": "",          # tanıdıklar, virgülle (parti üyeleri ve kendin zaten tanıdık)
    "stranger_learn_sec": 60,      # takip başlarken bu kadar saniye etrafta olanlar tanıdık sayılır (0 = kapalı)
    "stranger_repeat_min": 10,     # aynı kişi gidip bu kadar dakika sonra dönerse yeniden uyar
    "stranger_gap_min": 2,         # iki yabancı uyarısı arasında en az (dk); arada gelenler sonraki mesajda toplanır
    # ne zaman alarm: "ks" = kazancın (mob hızı) düştü VE yakında yabancı var; "all" = her yabancı gelince
    "stranger_mode": "ks",
    "ks_drop_pct": 60,             # son pencerede kesilen mob, normalin bu yüzdesinin altına inerse (60 = %40 düşüş)
    "ks_window_min": 15,           # son kaç dakikaya bakılır (normal hız: ondan önceki 30-60 dk)
    # 4.4: slot (spot) algılama — sol üstteki konumdan; aynı yerde 3 dk kalıp mob kesince o yer slot sayılır
    "spot_auto": True,
    # 4.7: tur — town'a gidip eşyaları satınca ekran yeni turdan devam eder (oturum toplamı arkada kalır)
    "tur_auto": True,              # envanter boşalınca (+ altın arttı / town'dasın / öldün) kendiliğinden yeni tur
    "tur_min_slots": 3,            # en az bu kadar dolu slot azalmalı
    "town_spots": "",              # öğrenilen town konumları 'Bölge:x,y; ...' (satışın yapıldığı yer)
    "slots": "",                   # bilinen slotlar: 'Ad=Bölge:x,y; Ad2=Bölge:x,y' (adı buradan değiştirebilirsin)
    "slot_radius": 150,            # bir slotun yarıçapı (oyun koordinatı)
    # 4.4: eşya fiyatları
    "items_sync": True,            # açılışta depodaki ortak esyalar.json'dan yeni eşya / fiyatları al
    "price_ask": True,             # takip bitince fiyatı olmayan eşyaları sor
    "price_skip": "",              # 'fiyatı 0 kalsın, sorma' denen eşyalar (virgülle)
    # 4.5: fiyat değişikliklerini depoya PR olarak gönder (takip bitince / kapanırken)
    "price_pr": False,
    # 4.6
    "pots_price": "",              # pot fiyatları (ör. '1920 MP=1500, 720 HP=900'): harcanan pot kazançtan düşülür
    "party_change_enabled": True,  # parti üyesi katılınca / ayrılınca bildir (Telegram'a da)
    "tg_daily": True,              # her gün belirlenen saatte bir önceki günün özeti
    "tg_weekly": True,             # pazartesi: geçen haftanın grafikli özeti
    "tg_daily_time": "00:00",
    "tg_daily_last": "", "tg_weekly_last": "",      # gönderilen son gün / hafta (tekrar gönderilmesin)
    "dry_enabled": True,           # değerli drop normalden çok uzun süredir gelmediyse bildir
    "dry_value": 100000,           # 'değerli' sayılan fiyat (değerli işaretliler her zaman sayılır)
    "dry_mult": 3,                 # normal aralığın kaç katı geçince
    # 4.6.4: fiyatı sabit olmayan eşyaların (Genie) coin fiyatı oyun pazarındaki ilanlardan
    # (4.8: Pazar Fiyat API; enucuzgb.com otomatik erişimi engelledi)
    "market_enabled": True,
    "market_server": "",           # oyun sunucusu (ör. CARNAC); boşsa pazara bakılmaz
    "market_api": "https://test.theai.com.tr",   # 4.8: pazar fiyat servisinin adresi
    "market_api_key": "",          # 4.8: o servisin API anahtarı (X-API-Key); boş = .env'deki PAZAR_API_KEY
    # Potlar'daki ad=pazardaki ad/paket adedi (4.6.5: pazardaki ilan paket; masrafta tane fiyatı kullanılır)
    "market_items": "Genie=Spirit of Genie/10, Genie Hammer=Genie Hammer/30",
    "market_mode": "medyan",       # 'medyan' ya da 'ortalama' (uç değerler atıldıktan sonra)
    "market_hours": 6,             # kaç saatte bir yenilensin
    "market_items_auto": True,     # 4.6.9: 'Değerli' işaretli eşyaların fiyatı da pazardan
    "market_item_mode": "satis",   # drop değeri: 'satis' (en düşük satış), 'alis' (en yüksek alış), 'orta'
    "price_pr_token": "",          # eski git.uxidee.com token'ı (4.8'den beri kullanılmıyor; GitHub'a gönderilmez)
    "gh_token": "",                # 4.8: GitHub token (dmrkfuat/Ko_Analiz: Contents + Pull requests; bu dosya git'e gönderilmez)
    # 4.2: takılma uyarısı (X dk coin/drop gelmezse)
    "stall_enabled": True, "stall_min": 10,
    "stuck_enabled": True, "stuck_min": 10,      # 4.8: parti üyesi takıldı (bir süredir drop almıyor)
    # 4.2: Telegram ekleri
    "tg_summary_min": 60,          # her X dakikada özet (0 = kapalı)
    "tg_quiet_start": "", "tg_quiet_end": "",   # sessiz saatler (SS:DD); bu arada sadece kritik uyarılar sesli
    "tg_repeat_min": 5,            # ölüm/DC/oyun kapalı sürerse X dakikada bir hatırlat (0 = kapalı)
    "tg_end_summary": True,        # takip bitince özet gönder
    # sistem
    "status_file": True, "save_lines": False, "tray_enabled": True, "autostart": False,
    "debug_record": True,   # oturumun ilk ~5 dk'sında mesaj kutusu karelerini Raporlar\teshis_log'a kaydet
    "sched_start": "", "sched_stop": "", "stop_after_h": 0,
    "report_min_min": 15,          # 4.8: bundan kısa (dk) takipte rapor / geçmiş kaydı / Telegram bitiş özeti oluşmaz
    "spot": "",
    "spots": "",            # kayıtlı spot adları, virgülle
    # 4.8: mini bilgi ekranı: oyunun solunda saydam yazılar. mini_xy: oyun alanına göre yer ('dx,dy'; boş = solda,
    # beceri çubuklarının altı), mini_size: kucuk / normal / buyuk. (mini_pos, mini_alpha: eski pencere; kullanılmıyor)
    "mini_open": False, "mini_pos": "", "mini_alpha": 1.0, "mini_xy": "", "mini_size": "normal",
    # mini_hide: kapatılan parçalar (virgülle; bkz. mini.PARTS — yeni parçalar açık gelir), mini_goal_hour: saatlik hedef
    # (0 = varsayılan 2M; her aktif saat sıfırlanır). mini_goal: eski toplam hedef, kullanılmıyor
    "mini_hide": "", "mini_goal": 0, "mini_goal_hour": 0,
    # mini_font: mini ekranın yazı tipi (bkz. mini.FONTS; bilinmeyen / yüklü olmayan: Segoe UI)
    "mini_font": "segoe",
    # mini ekran görünümü: satır aralığı (normal / siki), yazı kenarı (kalin / ince / yok), görünürlük yüzdesi (100..60)
    "mini_spacing": "normal", "mini_outline": "kalin", "mini_opacity": 100,
    # 4.8: Drop'lar tablosu: drop_open: açık/kapalı satırlar (görünüm başına {"d": varsayılan, "n": {ad: açık mı}}),
    # drop_sort: adet / birim (Birim değer), drop_sort_asc: azdan çoğa, drop_coin: Coin satırları görünsün
    "drop_open": {}, "drop_sort": "adet", "drop_sort_asc": False, "drop_coin": True,
    # 4.8 (birleştirme): kazancın TL karşılığı. gb_tl: 1 GB'nin TL fiyatı (elle girilir, ör. '380' ya da '380,50';
    # boş = TL gösterilmez; pazar servisi coin fiyatı verir, GB'nin TL fiyatını vermez). gb_coin: 1 GB kaç coin.
    "gb_tl": "", "gb_coin": 100000000,
    # oturum hedefi (coin): kazancın bu tutara ulaşınca bir kez haber verilir (olay + Telegram); 0 = hedef yok
    "goal": 0,
    # 4.8 (birleştirme): web arayüzü program açılırken kendiliğinden açılsın (yoksa başlıktaki 'Web' düğmesiyle)
    "web_auto": False,
}


REGION_NAMES = collections.OrderedDict([
    ("log", "mesaj kutusu"), ("board", "parti tablosu"), ("alert", "ekran ortası"), ("hud", "karakter adı"),
    ("chat", "sohbet kutusu"), ("party_hp", "parti paneli (can barları)"), ("inventory", "envanter ızgarası"), ("gold", "envanterdeki altın"),
    ("self_hp", "kendi can / mana"), ("weight", "ağırlık"), ("nearby", "yakındaki oyuncular"),
    ("pos", "konum (bölge ve koordinat)")])


# 4.8 (30.11.2026): depo GitHub'a taşındı — github.com/dmrkfuat/Ko_Analiz; 1.12.2026'da herkese açıldı. Sürüm denetimi,
# güncelleme indirme ve ortak eşya listesi tokensız çalışır (Ayarlar'da GitHub token'ı varsa onunla istenir); token
# yalnız fiyat PR'ı için gerekir (depoda yazma izni). (Eskiden git.uxidee.com.)
GH_OWNER, GH_REPO = "dmrkfuat", "Ko_Analiz"
GH_API = "https://api.github.com"
_GH_REPO_API = "%s/repos/%s/%s" % (GH_API, GH_OWNER, GH_REPO)

# 4.3: sürümler (yeni sürüm bildirimi)
RELEASES_URL = "https://github.com/%s/%s/releases" % (GH_OWNER, GH_REPO)
RELEASES_API = _GH_REPO_API + "/releases/latest"

# 4.8: otomatik güncelleme yalnız bu depodan (sürüm notundaki SHA256 ile); indirme GitHub'ın dosya sunucusuna yönlenir
UPDATE_HOSTS = (_GH_REPO_API + "/", "https://github.com/%s/%s/" % (GH_OWNER, GH_REPO))
UPDATE_CDN = UPDATE_HOSTS + ("https://objects.githubusercontent.com/", "https://release-assets.githubusercontent.com/")

# 4.4: ortak eşya listesi (main dalı): tokenla API'den, tokensız herkese açık ham dosya
ITEMS_API = _GH_REPO_API + "/contents/esyalar.json?ref=main"
ITEMS_RAW = "https://raw.githubusercontent.com/%s/%s/main/esyalar.json" % (GH_OWNER, GH_REPO)


def gh_request(url, token="", accept="application/vnd.github+json"):
    """GitHub isteği. Token yalnız ilk sunucuya gider (add_unredirected_header): indirmede dosya sunucusuna
    yönlenince gönderilmez (hem sızmaz hem de imzalı adres iki kimlik görünce reddetmez)."""
    import urllib.request
    rq = urllib.request.Request(url, headers={"User-Agent": "KO-Takip/%s" % VERSION, "Accept": accept,
                                              "X-GitHub-Api-Version": "2022-11-28"})
    if token:
        rq.add_unredirected_header("Authorization", "Bearer " + token)
    return rq


STAGED_RE = re.compile(r"^KO_Takip_(\d+(?:\.\d+)+)_yeni\.exe$", re.I)


def staged_update(app_dir, min_size=20 * 1024 * 1024):
    """4.8: program klasörüne bırakılmış yeni sürüm: 'KO_Takip_4.8.1_yeni.exe' -> (yol, '4.8.1') ya da None.
    Yarım kalmış (küçük) dosya sayılmaz; birden çoksa en yüksek sürüm."""
    best = None
    try:
        names = os.listdir(app_dir)
    except OSError:
        return None
    for n in names:
        m = STAGED_RE.match(n)
        if not m:
            continue
        p = os.path.join(app_dir, n)
        try:
            if os.path.getsize(p) < min_size:
                continue
        except OSError:
            continue
        if best is None or version_tuple(m.group(1)) > version_tuple(best[1]):
            best = (p, m.group(1))
    return best


def update_script(app_dir, new_exe, cur_ver, new_ver, pids, resume, log_path):
    """4.8: program kapandıktan sonra exe'yi değiştirip yeniden açan PowerShell betiği (metin).
    Sürüm değişiyorsa eski exe 'KO_Takip_yedek_<eski>.exe' olur ve daha eski yedekler silinir (tek yedek);
    aynı sürümün yeni derlemesiyse yedek dokunulmaz. Değiştirme olmazsa eski exe yeniden açılır."""
    def q(s):
        return "'" + str(s).replace("'", "''") + "'"
    exe = os.path.join(app_dir, "KO_Takip.exe")
    same = version_tuple(new_ver) == version_tuple(cur_ver)
    bak = os.path.join(app_dir, "KO_Takip_yedek_%s.exe" % cur_ver) if not same else os.path.join(app_dir, "KO_Takip.exe.eski")
    args = "--guncellendi --devam" if resume else "--guncellendi"
    return "\r\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$dir = %s; $exe = %s; $new = %s; $bak = %s; $same = %s; $log = %s" % (
            q(app_dir), q(exe), q(new_exe), q(bak), "$true" if same else "$false", q(log_path)),
        "function L($m) { try { Add-Content -LiteralPath $log -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '  ' + $m) -Encoding UTF8 } catch {} }",
        "L 'güncelleme: %s -> %s'" % (cur_ver, new_ver),
        "$ids = @(%s)" % ", ".join(str(int(p)) for p in pids if p),
        "for ($i = 0; $i -lt 240; $i++) { if (-not (Get-Process -Id $ids -ErrorAction SilentlyContinue)) { break }; Start-Sleep -Milliseconds 500 }",
        "Start-Sleep -Seconds 1",
        "$ok = $false",
        "for ($i = 0; $i -lt 30 -and -not $ok; $i++) {",
        "  try {",
        "    if (Test-Path -LiteralPath $bak) { Remove-Item -LiteralPath $bak -Force }",
        "    Move-Item -LiteralPath $exe -Destination $bak -Force",
        "    try { Move-Item -LiteralPath $new -Destination $exe -Force; $ok = $true }",
        "    catch { Move-Item -LiteralPath $bak -Destination $exe -Force; throw }",
        "  } catch { L ('bekleniyor: ' + $_.Exception.Message); Start-Sleep -Seconds 1 }",
        "}",
        "if ($ok) {",
        "  if ($same) { Remove-Item -LiteralPath $bak -Force -ErrorAction SilentlyContinue }",
        "  else { Get-ChildItem -LiteralPath $dir -Filter 'KO_Takip_yedek_*.exe' | Where-Object { $_.FullName -ne $bak } |"
        " Remove-Item -Force -ErrorAction SilentlyContinue }",
        "  L 'exe değiştirildi'",
        "} else { L 'exe değiştirilemedi, eski sürüm açılıyor' }",
        "Start-Process -FilePath $exe -ArgumentList %s -WorkingDirectory $dir" % q(args),
        "L 'program açıldı'",
        "Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue",
    ]) + "\r\n"


def parse_dec(v, default=0.0):
    """'380' / '380,50' / '1.234,5' / '380.5' / 380.5 -> ondalık sayı; okunamazsa default."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v or "").strip().replace("₺", "").replace("TL", "").replace("tl", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return default


def gb_price(cfg):
    """1 GB'nin TL fiyatı (Ayarlar > Karakter durumu > '1 GB kaç TL'; elle girilir) ya da None."""
    p = parse_dec(cfg.get("gb_tl"), 0.0)
    return p if 0 < p < 1e7 else None


def tl_rate(cfg):
    """1 coin kaç TL (GB fiyatı / 1 GB'nin coin karşılığı); GB fiyatı girilmemişse None."""
    p = gb_price(cfg)
    try:
        per = int(cfg.get("gb_coin") or 0)
    except (TypeError, ValueError):
        per = 0
    return p / float(per) if p and per > 0 else None


def version_tuple(v):
    """'v4.3.1' -> (4, 3, 1)"""
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])


def parse_thresholds(text, cast=int):
    """'720 HP=20, 1920 MP=50' -> {'720 hp': 20, '1920 mp': 50} (adlar küçük harf; bozuk parçalar atlanır).
    cast=float ile ondalık da kabul edilir ('Wolf=1.5')."""
    out = {}
    for part in re.split(r"[,;\n]", text or ""):
        if "=" in part:
            k, v = part.rsplit("=", 1)
            k, v = k.strip(), v.strip().replace(",", ".")
            try:
                n = cast(v)
            except ValueError:
                continue
            if k and n >= 0:
                out[k.lower()] = n
    return out


POT_DIRS = [os.path.join(APP_DIR, "potlar"), os.path.join(RES_DIR, "potlar")]   # önce exe'nin yanındaki (kullanıcı ekleyebilir)


# Kritik uyarılar: Telegram'ın sessiz saatlerinde de sesli gelir
CRITICAL_KINDS = ("dead", "dc", "oyun", "donma", "kendi_can")


ITEM_VOCAB = [
    "Weapon Fragment", "Potion of Sagacity", "Potion of Soul", "Rainworm",
    "Golden Pendant", "Urkthron's Essence", "Kekuri Ring", "Blessed Upgrade Scroll",
    "Upgrade Scroll", "Monster Stone", "Sword of Beast",
]


# Eski teşhis betiği uyumluluğu için duruyor; artık kullanılmıyor (bkz. ocr_text).
WHITELIST = None


SET_KEYS = ("own_chars", "loot_people", "party_members")


def hesap_seti(cfg, old, new):
    """4.8: hesap setleri. Ana karakter old'dan new'e geçince old'un 'Diğer hesaplarım', 'Aynı kişinin hesapları' ve
    'Parti üyeleri' ayarı onun setine saklanır; new'in seti varsa bu üç ayar ondan yüklenir (True döner). Böylece
    ana hesaplarla yan hesaplar arasında gidip gelince gruplar birikmez, her setin kendi grupları kalır."""
    sets = cfg.get("hesap_setleri")
    if not isinstance(sets, dict):
        sets = cfg["hesap_setleri"] = {}
    if old and old != new:
        sets[old] = {k: str(cfg.get(k, "") or "") for k in SET_KEYS}
    s = sets.get(new)
    if not s or old == new:
        return False
    for k in SET_KEYS:
        cfg[k] = s.get(k, "")
    return True


def _valid_box(v):
    return (isinstance(v, (list, tuple)) and len(v) == 4
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
            and v[2] > v[0] and v[3] > v[1])


def engin_ayari(user):
    """4.8 (birleştirme): Engin'in ko_analiz programının ayar dosyası (ko_takip.json) da okunur — dosyalar bu programın
    klasörüne taşınınca ayarlar kaybolmaz. Ortak adlı ayarlar (Telegram, parti üyeleri, bölgeler, spot...) zaten aynıdır;
    adı farklı olanlar burada çevrilir. Bizim ayarı olan dosyaya dokunulmaz (yalnız eksik olan doldurulur)."""
    ur = user.get("regions")
    if isinstance(ur, dict) and "self_hp" not in ur and _valid_box(ur.get("self")):
        b = [int(x) for x in ur["self"]]        # onda barların çerçevesiyle; bizde içindeki sayılar ('1690/2373')
        box = [b[0] + 10, b[1] + 3, b[2] - 30, b[3] - 6]
        if _valid_box(box):
            ur["self_hp"] = box
    if not str(user.get("gb_tl") or "").strip() and str(user.get("gb_manual") or "").strip():
        user["gb_tl"] = str(user["gb_manual"]).strip()              # GB'nin TL fiyatı
    if "market_api" not in user and str(user.get("market_url") or "").lower().startswith("https://") \
            and "enucuzgb" not in str(user.get("market_url")).lower():
        user["market_api"] = str(user["market_url"]).strip()        # pazar servisi adresi
    return user


def load_config(path):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(path, "r", encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        return cfg
    if not isinstance(user, dict):
        return cfg
    if "regions" in user and "regions_space" not in user:
        user["regions_space"] = "screen"        # v2.0 ve öncesi: ekran koordinatı
    engin_ayari(user)
    for k, v in user.items():
        if k == "regions" and isinstance(v, dict):
            for rk, rv in v.items():
                if rk in cfg["regions"] and _valid_box(rv):
                    cfg["regions"][rk] = [int(x) for x in rv]
        elif k in cfg and k != "regions":
            d = cfg[k]
            if isinstance(d, bool):
                if isinstance(v, bool):
                    cfg[k] = v
            elif isinstance(d, int):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    cfg[k] = int(v)
            elif isinstance(v, type(d)):
                cfg[k] = v
    if cfg["capture"] not in ("auto", "window", "screen"):
        cfg["capture"] = "auto"
    if cfg["regions_space"] not in ("client", "screen"):
        cfg["regions_space"] = "screen"
    cfg["fps"] = max(1, min(6, cfg["fps"]))
    cfg["hesap_setleri"] = {str(k): {kk: str(v.get(kk, "") or "") for kk in SET_KEYS}
                            for k, v in (cfg.get("hesap_setleri") or {}).items() if k and isinstance(v, dict)}
    cfg["genie_minutes"] = max(1, min(120, cfg["genie_minutes"]))
    cfg["inv_free"] = max(0, min(20, cfg["inv_free"]))
    cfg["inv_warn_min"] = max(0, min(120, cfg["inv_warn_min"]))
    cfg["inv_cols"] = max(1, min(12, cfg["inv_cols"]))
    cfg["inv_rows"] = max(1, min(10, cfg["inv_rows"]))
    cfg["stop_after_h"] = max(0, min(48, cfg["stop_after_h"]))
    cfg["report_min_min"] = max(0, min(240, cfg["report_min_min"]))
    cfg["goal"] = max(0, min(10 ** 13, cfg["goal"]))                      # 4.8: oturum hedefi
    cfg["freeze_sec"] = max(15, min(600, cfg["freeze_sec"]))
    cfg["gb_coin"] = max(1, min(10 ** 12, cfg["gb_coin"]))
    if not gb_price(cfg):
        cfg["gb_tl"] = ""
    try:
        cfg["mini_alpha"] = max(0.3, min(1.0, float(cfg.get("mini_alpha", 1.0))))     # 4.8: mini ekran saydamlığı
    except (TypeError, ValueError):
        cfg["mini_alpha"] = 1.0
    try:
        cfg["mini_goal"] = max(0, int(float(cfg.get("mini_goal") or 0)))
    except (TypeError, ValueError):
        cfg["mini_goal"] = 0
    try:
        cfg["mini_goal_hour"] = max(0, int(float(cfg.get("mini_goal_hour") or 0)))
    except (TypeError, ValueError):
        cfg["mini_goal_hour"] = 0
    try:
        cfg["mini_opacity"] = int(float(cfg.get("mini_opacity") or 100))
    except (TypeError, ValueError):
        cfg["mini_opacity"] = 100
    if cfg["mini_opacity"] not in (100, 90, 80, 70, 60):
        cfg["mini_opacity"] = 100
    if cfg["drop_sort"] not in ("adet", "birim"):
        cfg["drop_sort"] = "adet"
    if cfg["valuable_scope"] not in ("all", "me"):
        cfg["valuable_scope"] = "all"
    if cfg.get("loot_scope") not in ("degerli", "hepsi"):             # 4.8: ortak loot
        cfg["loot_scope"] = "degerli"
    for k in ("sched_start", "sched_stop", "tg_quiet_start", "tg_quiet_end"):
        if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", cfg[k] or ""):
            cfg[k] = ""
    cfg["ref_party"] = max(0, min(8, cfg["ref_party"]))
    cfg["self_mp_pct"] = max(0, min(99, cfg["self_mp_pct"]))
    cfg["weight_pct"] = max(50, min(100, cfg["weight_pct"]))
    if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", cfg.get("tg_daily_time") or ""):     # 4.6
        cfg["tg_daily_time"] = "00:00"
    try:
        cfg["dry_value"] = max(0, int(cfg["dry_value"]))
        cfg["dry_mult"] = max(2, min(10, int(cfg["dry_mult"])))
    except (TypeError, ValueError):
        cfg["dry_value"], cfg["dry_mult"] = 100000, 3
    if (cfg.get("market_items") or "").replace(" ", "") == "Genie=SpiritofGenie,GenieHammer=GenieHammer":
        cfg["market_items"] = DEFAULT_CONFIG["market_items"]           # 4.6.5: paket adetleri eklendi
    cfg["tur_min_slots"] = max(1, min(28, cfg["tur_min_slots"]))          # 4.7
    if cfg.get("market_item_mode") not in ("alis", "satis", "orta"):   # 4.6.9
        cfg["market_item_mode"] = "satis"
    if cfg.get("market_mode") not in ("medyan", "ortalama"):           # 4.6.4
        cfg["market_mode"] = "medyan"
    cfg["market_hours"] = max(1, min(48, cfg["market_hours"]))
    cfg["stall_min"] = max(2, min(120, cfg["stall_min"]))
    cfg["stuck_min"] = max(3, min(120, cfg["stuck_min"]))
    cfg["tg_summary_min"] = max(0, min(720, cfg["tg_summary_min"]))
    cfg["tg_repeat_min"] = max(0, min(120, cfg["tg_repeat_min"]))
    cfg["stranger_learn_sec"] = max(0, min(600, cfg["stranger_learn_sec"]))
    cfg["stranger_repeat_min"] = max(1, min(240, cfg["stranger_repeat_min"]))
    cfg["stranger_gap_min"] = max(0, min(60, cfg["stranger_gap_min"]))
    if cfg["stranger_mode"] not in ("ks", "all"):
        cfg["stranger_mode"] = "ks"
    cfg["ks_drop_pct"] = max(30, min(95, cfg["ks_drop_pct"]))
    cfg["ks_window_min"] = max(5, min(60, cfg["ks_window_min"]))
    cfg["slot_radius"] = max(30, min(1000, cfg["slot_radius"]))
    return cfg


def in_quiet_hours(cfg, now=None):
    """Telegram sessiz saatleri (ör. 00:30–08:00; gece yarısını geçebilir)."""
    a, b = cfg.get("tg_quiet_start") or "", cfg.get("tg_quiet_end") or ""
    if not a or not b:
        return False
    now = now or datetime.datetime.now()
    m = now.hour * 60 + now.minute
    s = int(a[:a.index(":")]) * 60 + int(a[a.index(":") + 1:])
    e = int(b[:b.index(":")]) * 60 + int(b[b.index(":") + 1:])
    return (s <= m < e) if s <= e else (m >= s or m < e)


def save_config(path, cfg):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)          # yarım yazılmış ayar dosyası kalmasın


def load_items_txt(path=None):
    path = path or os.path.join(HERE, "items.txt")
    out = []
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    out.append(line)
    except OSError:
        pass
    return out


def clamp_box(box, W, H, min_w=20, min_h=8):
    """Bölgeyi ekran sınırına kırpar; geçersiz/çok küçükse None."""
    if not _valid_box(box):
        return None
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x1), min(H, y1)
    if x1 - x0 < min_w or y1 - y0 < min_h:
        return None
    return x0, y0, x1, y1


def boxes_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
