# -*- coding: utf-8 -*-
"""KO Takip - çekirdek: ekran okuma, algılama, drop sayacı, rapor.
Sadece ekran görüntüsüne bakar; oyuna müdahale etmez, oyun belleğine dokunmaz."""
import os, re, sys, json, time, difflib, datetime, html, collections, threading, hashlib

import numpy as np
import cv2

VERSION = "4.8.0"
FROZEN = getattr(sys, "frozen", False)
# Ayarlar, raporlar, geçmiş: exe'nin / betiğin yanında. Gömülü dosyalar (Tesseract): exe'nin içinde.
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
HERE = APP_DIR

try:
    import pytesseract
    _exe = "tesseract.exe" if os.name == "nt" else "tesseract"
    for _p in (os.path.join(RES_DIR, "tesseract", _exe),          # exe'ye gömülü Tesseract
               os.path.join(APP_DIR, "tesseract", _exe),
               r"C:\Program Files\Tesseract-OCR\tesseract.exe",
               r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
               os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe")):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            _td = os.path.join(os.path.dirname(_p), "tessdata")
            if os.path.isdir(_td) and os.path.dirname(_p).startswith((RES_DIR, APP_DIR)):
                os.environ["TESSDATA_PREFIX"] = _td        # gömülü Tesseract kendi dil dosyasını bulsun
            break
except ImportError:  # pragma: no cover
    pytesseract = None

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
    "genie_enabled": True, "genie_minutes": 5, "genie_party": False,
    "hp_enabled": False,           # 4.8: parti can barları okunmaz (Parti sekmesi kaldırıldı)
    "gold_enabled": True, "party_members": "",
    "own_chars": "",               # 4.8: diğer hesaplarım (virgülle): saatlik Telegram özetinde onların kazancı da yazılır
    "inv_enabled": True, "inv_free": 0, "inv_cols": 7, "inv_rows": 4, "inv_msg": False,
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
    # 4.6.4: fiyatı sabit olmayan eşyaların (Genie) coin fiyatı oyun pazarındaki ilanlardan (enucuzgb.com)
    "market_enabled": True,
    "market_server": "",           # oyun sunucusu (ör. CARNAC); boşsa pazara bakılmaz
    # Potlar'daki ad=pazardaki ad/paket adedi (4.6.5: pazardaki ilan paket; masrafta tane fiyatı kullanılır)
    "market_items": "Genie=Spirit of Genie/10, Genie Hammer=Genie Hammer/30",
    "market_mode": "medyan",       # 'medyan' ya da 'ortalama' (uç değerler atıldıktan sonra)
    "market_hours": 6,             # kaç saatte bir yenilensin
    "market_items_auto": True,     # 4.6.9: 'Değerli' işaretli eşyaların fiyatı da pazardan
    "market_item_mode": "satis",   # drop değeri: 'satis' (en düşük satış), 'alis' (en yüksek alış), 'orta'
    "price_pr_token": "",          # git.uxidee.com'dan 'repository' yetkili token (bu dosya git'e gönderilmez)
    # 4.2: takılma uyarısı (X dk coin/drop gelmezse)
    "stall_enabled": True, "stall_min": 10,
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
}

REGION_NAMES = collections.OrderedDict([
    ("log", "mesaj kutusu"), ("board", "parti tablosu"), ("alert", "ekran ortası"), ("hud", "karakter adı"),
    ("chat", "sohbet kutusu"), ("party_hp", "parti paneli (can barları)"), ("inventory", "envanter ızgarası"), ("gold", "envanterdeki altın"),
    ("self_hp", "kendi can / mana"), ("weight", "ağırlık"), ("nearby", "yakındaki oyuncular"),
    ("pos", "konum (bölge ve koordinat)")])
# 4.3: sürümler (yeni sürüm bildirimi)
RELEASES_URL = "https://git.uxidee.com/dmrkfuat/KO_Takip/releases"
RELEASES_API = "https://git.uxidee.com/api/v1/repos/dmrkfuat/KO_Takip/releases/latest"
UPDATE_HOST = "https://git.uxidee.com"     # 4.8: otomatik güncelleme yalnız buradan (sürüm notundaki SHA256 ile)
# 4.4: ortak eşya listesi (main dalı)
ITEMS_URL = "https://git.uxidee.com/dmrkfuat/KO_Takip/raw/branch/main/esyalar.json"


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


def fmt_eta(sec):
    """Saniye -> '25 dk', '3 sa 10 dk'."""
    sec = int(max(0, sec))
    h, m = divmod(sec // 60, 60)
    if h >= 48:
        return "%d gün" % (h // 24)
    return ("%d sa %02d dk" % (h, m)) if h else "%d dk" % max(1, m)


POT_DIRS = [os.path.join(APP_DIR, "potlar"), os.path.join(RES_DIR, "potlar")]   # önce exe'nin yanındaki (kullanıcı ekleyebilir)

# Kritik uyarılar: Telegram'ın sessiz saatlerinde de sesli gelir
CRITICAL_KINDS = ("dead", "dc", "oyun", "kendi_can")

ITEM_VOCAB = [
    "Weapon Fragment", "Potion of Sagacity", "Potion of Soul", "Rainworm",
    "Golden Pendant", "Urkthron's Essence", "Kekuri Ring", "Blessed Upgrade Scroll",
    "Upgrade Scroll", "Monster Stone", "Sword of Beast",
]

# Eski teşhis betiği uyumluluğu için duruyor; artık kullanılmıyor (bkz. ocr_text).
WHITELIST = None


def _valid_box(v):
    return (isinstance(v, (list, tuple)) and len(v) == 4
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
            and v[2] > v[0] and v[3] > v[1])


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
    cfg["genie_minutes"] = max(1, min(120, cfg["genie_minutes"]))
    cfg["inv_free"] = max(0, min(20, cfg["inv_free"]))
    cfg["inv_cols"] = max(1, min(12, cfg["inv_cols"]))
    cfg["inv_rows"] = max(1, min(10, cfg["inv_rows"]))
    cfg["stop_after_h"] = max(0, min(48, cfg["stop_after_h"]))
    cfg["report_min_min"] = max(0, min(240, cfg["report_min_min"]))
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


# ------------------------------------------------------- görüntü işleme
def prep_for_ocr(bgr, scale=3):
    """Renkli (mavi/kırmızı/sarı/beyaz) yazıları tek tip, açık zemin üzerinde koyu OCR girdisine çevirir."""
    mx = bgr.max(axis=2)
    big = cv2.resize(mx, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    bg = cv2.GaussianBlur(big, (0, 0), 25)
    d = cv2.subtract(big, bg)
    d = cv2.normalize(d, None, 0, 255, cv2.NORM_MINMAX)
    return 255 - d


LAST_ERR = [""]


def tesseract_version():
    if pytesseract is None:
        return None
    try:
        return str(pytesseract.get_tesseract_version())
    except Exception:
        return None


def ocr_text(img, psm=6, whitelist=None):
    """Tesseract ile okur.
    NOT: Karakter listesi (whitelist) bilerek kullanılmıyor. Windows'ta pytesseract tırnaklı
    parametreyi bölüyor; boşluksuz liste de Tesseract'ın kelime aralarındaki boşlukları silmesine
    yol açıyordu ('Pickedup518Coins'). Listesiz okuma aynı doğrulukta ve boşlukları koruyor."""
    if pytesseract is None or img is None or img.size == 0:
        return ""
    # 4.8 hız: her okuma ayrı bir tesseract işlemi başlatır (80-250 ms). Altın, ağırlık, konum, can gibi alanlar
    # çoğu zaman kare kare aynı kalır: piksel piksel aynı girdi için önceki sonuç kullanılır (sonuç değişmez).
    key = (psm, img.shape, hashlib.blake2b(np.ascontiguousarray(img).tobytes(), digest_size=16).digest())
    with _OCR_LOCK:
        hit = _OCR_CACHE.get(key)
        if hit is not None:
            _OCR_CACHE.move_to_end(key)
            OCR_STATS["onbellek"] += 1
            return hit
    try:
        txt = pytesseract.image_to_string(img, config="--psm %d" % psm, timeout=8)
    except Exception as e:
        LAST_ERR[0] = "%s %s" % (datetime.datetime.now().strftime("%H:%M"), repr(e)[:70])
        return ""
    with _OCR_LOCK:
        OCR_STATS["tesseract"] += 1
        _OCR_CACHE[key] = txt
        while len(_OCR_CACHE) > _OCR_CACHE_MAX:
            _OCR_CACHE.popitem(last=False)
    return txt


def _ocr_key(img, psm):
    return (psm, img.shape, hashlib.blake2b(np.ascontiguousarray(img).tobytes(), digest_size=16).digest())


def _tess_batch(imgs, psm):
    """4.8 hız: birden çok görüntüyü TEK tesseract işleminde okur (görüntü listesi dosyasıyla). Her görüntünün metni
    ayrı döner; tesseract sayfaları '\\f' ile ayırır. Biçim pytesseract.image_to_string ile aynı tutulur."""
    import subprocess, tempfile, shutil
    d = tempfile.mkdtemp(prefix="kotess_")
    try:
        paths = []
        for n, img in enumerate(imgs):
            p = os.path.join(d, "%d.png" % n)
            if not cv2.imwrite(p, img):
                return None
            paths.append(p)
        lst = os.path.join(d, "liste.txt")
        with open(lst, "w", encoding="utf-8") as f:
            f.write("\n".join(paths) + "\n")
        r = subprocess.run([pytesseract.pytesseract.tesseract_cmd, lst, "stdout", "--psm", str(psm)],
                           capture_output=True, timeout=12, creationflags=0x08000000 if os.name == "nt" else 0)
        if r.returncode != 0:
            return None
        parts = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").split("\f")
        if parts and not parts[-1].strip():
            parts = parts[:-1]
        return parts
    finally:
        shutil.rmtree(d, ignore_errors=True)


def ocr_many(imgs, psm=6):
    """4.8 hız: aynı psm'li birkaç görüntü (ör. altının 3x ve 4x ölçeği) tek tesseract işleminde okunur: her açılış
    ~75 ms sürüyor. Önbellekte olanlar hiç okunmaz. Bir şey ters giderse görüntüler tek tek okunur (sonuç aynı)."""
    out, todo = [None] * len(imgs), []
    for i, img in enumerate(imgs):
        if pytesseract is None or img is None or img.size == 0:
            out[i] = ""
            continue
        key = _ocr_key(img, psm)
        with _OCR_LOCK:
            hit = _OCR_CACHE.get(key)
            if hit is not None:
                _OCR_CACHE.move_to_end(key)
                OCR_STATS["onbellek"] += 1
                out[i] = hit
                continue
        todo.append((i, key, img))
    texts = None
    if len(todo) >= 2:
        try:
            texts = _tess_batch([img for _i, _k, img in todo], psm)
        except Exception as e:
            LAST_ERR[0] = "%s %s" % (datetime.datetime.now().strftime("%H:%M"), repr(e)[:70])
            texts = None
    if texts is not None and len(texts) == len(todo):
        with _OCR_LOCK:
            OCR_STATS["tesseract"] += 1
            OCR_STATS["toplu_goruntu"] += len(todo)
            for (i, key, _img), t in zip(todo, texts):
                out[i] = t
                _OCR_CACHE[key] = t
            while len(_OCR_CACHE) > _OCR_CACHE_MAX:
                _OCR_CACHE.popitem(last=False)
    else:
        for i, _key, img in todo:
            out[i] = ocr_text(img, psm)
    return out


_OCR_CACHE = collections.OrderedDict()      # 4.8: (psm, boyut, görüntü özeti) -> metin
_OCR_CACHE_MAX = 600
_OCR_LOCK = threading.Lock()
OCR_STATS = collections.Counter()           # 4.8: {'tesseract': n, 'onbellek': n} (teşhis / durum.json)


def text_mask(bgr):
    """Yazı piksellerini yerel kontrasta göre bulur."""
    mx = bgr.max(axis=2)
    bg = cv2.GaussianBlur(mx, (0, 0), 6)
    # 4.0.1: eşik 110 -> 70. KO'nun mavi (coin/drop) ve kırmızı satırları koyu zeminde ~100-130 parlaklıkta;
    # eski eşikte bu satırlar karede kare görünüp kayboluyor, satır sırası kayıyor ve eski satırlar yeniden sayılıyordu.
    return (mx.astype(np.int16) - bg.astype(np.int16) > 32) & (mx > 70)


def split_rows(rows, pitch):
    """Birbirine değen satırları bilinen satır aralığına göre böler.
    4.1.1: KO'da satırlar arası boşluk ~4 px; 'p', 'g', 'y' kuyrukları alttaki satıra değince iki satır tek
    blok görünüyordu. Ortanca yüksekliğe göre bölme, blokların çoğu birleşik olunca ortancanın kendisi
    iki satır boyuna çıktığı için çalışmıyordu ('Picked up X' + '<ad> got X' tek satır OCR'lanıp drop kayboluyordu)."""
    out = []
    for a, b in rows:
        n = max(1, int(round((b - a) / float(pitch))))
        for k in range(n):
            s = a + int(round(k * pitch))
            e = b if k == n - 1 else a + int(round((k + 1) * pitch))
            out.append((s, e))
    return out


def segment_rows(mask, min_h=6, gap=2, split=True):
    prof = mask.sum(axis=1)
    on = prof >= 2
    rows, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            rows.append([start, i])
            start = None
    if start is not None:
        rows.append([start, len(on)])
    merged = []
    for r in rows:
        if merged and r[0] - merged[-1][1] <= gap:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    merged = [(a, b) for a, b in merged if b - a >= min_h]
    if not merged or not split:
        return merged
    hs = sorted(b - a for a, b in merged)
    med = hs[len(hs) // 2]
    out = []
    for a, b in merged:           # birleşmiş (dokunan) satırları böl
        h = b - a
        n = max(1, int(round(h / float(med)))) if h > 1.6 * med else 1
        for k in range(n):
            out.append((a + int(round(k * h / float(n))), a + int(round((k + 1) * h / float(n)))))
    return out


def row_sig(mask_row):
    a = cv2.resize(mask_row.astype(np.uint8) * 255, (128, 12), interpolation=cv2.INTER_AREA)
    return a.astype(np.float32)


def sig_dist(a, b):
    d = np.sort(np.abs(a - b).reshape(12, 16, 8).mean(axis=(0, 2)))
    return float(d[:12].mean())        # en kötü 4 blok (kaydırma çubuğu, parlak leke) sayılmaz


def row_is_blue(bgr_row, mask_row):
    px = bgr_row[mask_row]
    if len(px) < 8:
        return False
    lum = px.astype(np.int32).sum(axis=1)
    top = px[lum >= np.percentile(lum, 60)].astype(np.float32)
    b, g, r = top.mean(axis=0)
    return b > r + 20 and b > g + 20


def align_new_rows(prev, cur, tol=22.0, min_ratio=0.85, pb=None, cb=None):
    """Log yukarı kayar. Önceki ve şimdiki satır imzalarından YENİ satırların
    başlangıç indeksini bulur. Renk (mavi/değil) de eşleşmeli; en iyi eşleşme seçilir.
    Hizalanamazsa None döner."""
    n, m = len(prev), len(cur)
    if n == 0:
        return None
    best, bests = None, 0.0
    for sft in range(0, n + 1):
        ov = n - sft
        if ov <= 0 or m < ov:
            continue
        if ov < min(4, n):
            break
        ok = 0
        for i in range(ov):
            if pb is not None and pb[sft + i] != cb[i]:
                continue
            if sig_dist(prev[sft + i], cur[i]) <= tol:
                ok += 1
        r = ok / float(ov)
        if r >= min_ratio and r > bests + 1e-9:
            best, bests = n - sft, r
    return best


# ---------------------------------------------------------- metin işleme
def _ds(x):
    return re.sub(r"[^a-z0-9]", "", (x or "").lower())


def _ratio(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


_NAME_FIX = str.maketrans({"5": "s", "4": "a", "0": "o", "1": "l", "2": "z", "8": "b", "6": "g",
                           "3": "e", "7": "t", "9": "g", "|": "l"})


def _nk(x):
    """İsim karşılaştırma anahtarı: küçük harf + OCR'ın karıştırdığı rakamlar harf (54mGG -> samgg)."""
    return re.sub(r"[^a-z]", "", (x or "").lower().translate(_NAME_FIX)).replace("rn", "m")


def _clean_name(s):
    return re.sub(r"[^A-Za-z0-9_]", "", s or "")


def same_player(a, b):
    """İki okunan oyuncu adı aynı kişi mi? (OCR: 54adali54 ~ S4adalis4, Degisikherif ~ Degisikhenf)"""
    ka, kb = _nk(a), _nk(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    n = min(len(ka), len(kb))
    if n < 5:                                   # kısa adlarda tek harf bile başka kişi demek
        return False
    # 5-7 harf: OCR'ın yuttuğu tek harfe izin var (Iglesyo ~ Iglesiyo) ama farklı harfe yok (Avci1 ≠ Avci2)
    return _ratio(ka, kb) >= (0.86 if n < 8 else 0.8)


POS_RE = re.compile(r"([A-Za-z][A-Za-z' ]{1,30}?)\s*(\d{1,4})\s*[,.]\s*(\d{1,4})")


def read_pos(frame):
    """Sol üstteki 'El Morad 406, 1685' -> ('El Morad', 406, 1685) | None"""
    m = POS_RE.search(ocr_text(prep_white(frame, 4), psm=7))
    if not m:
        return None
    zone = re.sub(r"\s+", " ", m.group(1)).strip()
    return zone, int(m.group(2)), int(m.group(3))


SLOT_RE = re.compile(r"^\s*(.+?)\s*=\s*([^:=]+?)\s*:\s*(\d+)\s*,\s*(\d+)\s*$")


def parse_slots(text):
    """'Uruk Tron 2li=El Morad:430,1690; Sabah=El Morad:97,1201' -> [(ad, bölge, x, y)]"""
    out = []
    for part in re.split(r"[;\n]", text or ""):
        m = SLOT_RE.match(part)
        if m:
            out.append((m.group(1), m.group(2), int(m.group(3)), int(m.group(4))))
    return out


def format_slots(slots):
    return "; ".join("%s=%s:%d,%d" % s for s in slots)


def same_zone(a, b):
    return _ds(a) == _ds(b) or _ratio(_ds(a), _ds(b)) >= 0.8


def split_names(text):
    return [x.strip() for x in re.split(r"[,;\n]", text or "") if x.strip()]


def fuzzy_find(text, key, thr=0.78):
    text, key = text.lower(), key.lower()
    L = len(key)
    if len(text) < L - 2:
        return False
    for i in range(0, max(1, len(text) - L + 3)):
        if difflib.SequenceMatcher(None, text[i:i + L], key).ratio() >= thr:
            return True
    return False


def fmt_coin(n):
    n = int(n)
    if n < 0:                                    # 4.6: net kazanç eksi olabilir (pot masrafı > kazanç)
        return "−" + fmt_coin(-n)
    m, r = divmod(n, 1000000)
    k = r // 1000
    if m:
        return "%dM %dK" % (m, k) if k else "%dM" % m
    if n >= 10000:
        return "%dK" % (n // 1000)
    return str(n)


def fmt_int(n):
    return format(int(n), ",").replace(",", ".")


class Clusters(object):
    """OCR varyantlarını kümeler. Anahtar = ilk görülen yazım; görünen ad = en sık yazım
    (ya da kullanıcının sabitlediği ad)."""

    def __init__(self, keyfn=None):
        self.spell = collections.OrderedDict()   # anahtar -> Counter(yazım)
        self.fixed = {}
        self.keyfn = keyfn or _ds

    def scores(self, s, keys=None):
        d = self.keyfn(s)
        out = []
        for k in (self.spell if keys is None else keys):
            cands = [v for v, _ in self.spell[k].most_common(4)]
            if k in self.fixed:
                cands.append(self.fixed[k])
            best = max(_ratio(d, self.keyfn(v)) for v in cands)
            out.append((best, k))
        out.sort(key=lambda x: -x[0])
        return out

    def add(self, s, key=None):
        if key is None:
            key = s
        self.spell.setdefault(key, collections.Counter())[s] += 1
        return key

    def display(self, key):
        if key in self.fixed:
            return self.fixed[key]
        c = self.spell.get(key)
        return c.most_common(1)[0][0] if c else key


def match_manual(raw, manual, min_ratio=0.5, margin=0.1):
    """4.7.1: OCR'lı adı ayarlardaki 'Parti üyeleri'nden en yakınına bağlar ('iSemGG' / 'mGG' / 'Sam6G' -> 'SamGG').
    Yeterince benzemiyorsa ya da iki aday birbirine çok yakınsa None (yeni kişi uydurulmaz)."""
    nm = _ds(_clean_name(raw or ""))
    if len(nm) < 2 or not manual:
        return None
    sc = sorted(((_ratio(nm, _ds(m)), m) for m in manual), reverse=True)
    b1 = sc[0][0]
    b2 = sc[1][0] if len(sc) > 1 else 0.0
    if b1 >= 0.85 or (b1 >= min_ratio and b1 - b2 >= margin):
        return sc[0][1]
    return None


class NameBook(object):
    """Oyuncu adları. Parti tablosundan ve ayarlardan gelen adlar güvenilirdir; drop satırındaki
    OCR'lı ad bunlara ancak yeterince benziyor ve ikinci en iyi adayla karışmıyorsa bağlanır.
    (Eski sürüm %55 benzerlikle bağlıyordu: SilentArcher/SilentBoss gibi adlar karışabiliyordu.)"""

    def __init__(self):
        self.party = Clusters(_nk)
        self.other = Clusters(_nk)
        self.manual = []
        self.trusted = set()            # 4.7.4: parti tablosundan / ayardan / ana karakterden gelen (güvenilir) kişiler

    def set_manual(self, names):
        """Ayarlardaki 'Parti üyeleri': kesin adlar. Okunan her isim önce bunlara bağlanır."""
        names = [n for n in (_clean_name(x) for x in names) if len(n) >= 3]
        for nm in names:
            sc = self.party.scores(nm)
            key = sc[0][1] if sc and sc[0][0] >= 0.85 else nm
            self.party.add(nm, key)
            self.party.fixed[key] = nm
            self.trusted.add(key)
        self.manual = names

    def merge(self, src, dst):
        """src kişisini dst kişisine katar (ör. '54mGG' aslında 'SamGG'). Anahtarlar ('p'|'o', k)."""
        sb = self.party if src[0] == "p" else self.other
        db = self.party if dst[0] == "p" else self.other
        if src == dst or src[1] not in sb.spell:
            return
        for sp, c in sb.spell.pop(src[1]).items():
            db.spell.setdefault(dst[1], collections.Counter())[sp] += c
        sb.fixed.pop(src[1], None)

    def find(self, display):
        for ns, b in (("p", self.party), ("o", self.other)):
            for k in b.spell:
                if b.display(k) == display:
                    return (ns, k)
        return None

    def add_party(self, rows):
        """rows: parti tablosundaki her satır için o satırın okunan yazımları (liste).
        Aynı satırın farklı okumaları aynı kişiye; farklı satırlar farklı kişilere gider."""
        used = set()
        keys = []
        for spells in rows:
            if isinstance(spells, str):
                spells = [spells]
            spells = [x for x in (_clean_name(v) for v in spells) if len(x) >= 3]
            if not spells:
                continue
            best = None
            if self.manual:
                # 4.8: 'Parti üyeleri' yazılıysa tablodaki OCR'lı ad en yakın üyeye bağlanır ('Samce' -> SamGG).
                # Eskiden yeni kişi sayılıp her okumada 'SamGG ayrıldı · Samce katıldı' bildirimi gidiyordu.
                for sp in spells:
                    m = match_manual(sp, self.manual)
                    if m:
                        sc = self.party.scores(_clean_name(m))
                        if sc and sc[0][0] >= 0.99 and sc[0][1] not in used:
                            best = (1.0, sc[0][1])
                            break
            for sp in spells:
                if best is not None and best[0] >= 1.0:
                    break
                for r, k in self.party.scores(sp):
                    if k not in used:
                        if r >= 0.85 and (best is None or r > best[0]):
                            best = (r, k)
                        break
            if best:
                key = best[1]
            else:
                key = collections.Counter(spells).most_common(1)[0][0]
                while key in used:          # aynı okumadaki iki ayrı satır tek kişiye karışmasın
                    key += "_"
            for sp in spells:
                self.party.add(sp, key)
            used.add(key)
            keys.append(key)
            self.trusted.add(key)
        return keys                                  # 4.5: satır satır kişi anahtarları

    def add_main(self, name, fixed=False):
        nm = _clean_name(name)
        if len(nm) < 3:
            return None
        sc = self.party.scores(nm)
        key = sc[0][1] if sc and sc[0][0] >= 0.85 else nm
        self.party.add(nm, key)
        if fixed:
            self.party.fixed[key] = nm
        self.trusted.add(key)
        return ("p", key)

    def score(self, raw):
        nm = _clean_name(raw)
        if len(nm) < 3 or not self.party.spell:
            return 0.0
        return self.party.scores(nm)[0][0]

    def _suffix_member(self, nm):
        """4.8: satır başı kesik okunan ad ('ntBoss', 'rcher', 'herif'): güvenilir TEK bir üyenin adının sonuysa o üye.
        Mesaj kutusu kayınca bu adlar partiye yeni üye diye ekleniyor, drop'lar ikinci bir 'kişi'ye yazılıyordu."""
        d = _nk(nm)
        if len(d) < 4:
            return None
        hits = set()
        for k in self.party.spell:
            if k not in self.trusted:
                continue
            vs = [v for v, _ in self.party.spell[k].most_common(4)] + ([self.party.fixed[k]] if k in self.party.fixed else [])
            if any(len(_nk(v)) > len(d) and _nk(v).endswith(d) for v in vs):
                hits.add(k)
        return hits.pop() if len(hits) == 1 else None

    def resolve(self, raw, party_only=False, create=True):
        """party_only: partideyken drop satırları sadece parti üyelerinden gelir; en yakın üye seçilir.
        4.7.4 create=False: güvenilir kişilerden (tablo / ayar / ana karakter) hiçbirine benzemiyorsa None döner;
        bozuk okunan bir satırdaki ad ('yvemos', 'egisimen') partiye yeni üye diye eklenmez."""
        nm = _clean_name(raw)
        if len(nm) < 3:
            return None
        if party_only and not create and self.trusted:
            sc = self.party.scores(nm, [k for k in self.party.spell if k in self.trusted])
            if not sc:
                return None
            b1 = sc[0][0]
            b2 = sc[1][0] if len(sc) > 1 else 0.0
            if len(nm) < 4 and b1 < 0.8:
                return None                          # 'RES', 'SEN': 3 harfli parça okuma, kimseye bağlanmaz
            if b1 >= 0.8 or (b1 >= 0.6 and b1 - b2 >= 0.15) or (b1 >= 0.75 and b1 - b2 >= 0.1):
                return ("p", sc[0][1])
            if any(ch.isdigit() for ch in nm) and b1 >= 0.4 and b1 - b2 >= 0.1:
                self.party.add(nm, sc[0][1])
                return ("p", sc[0][1])
            k = self._suffix_member(nm)
            if k is not None:
                return ("p", k)
            return None
        sc = self.party.scores(nm)
        if sc:
            b1 = sc[0][0]
            b2 = sc[1][0] if len(sc) > 1 else 0.0
            if b1 >= 0.8 or (b1 >= 0.6 and b1 - b2 >= 0.15):
                return ("p", sc[0][1])
            if b1 >= 0.75 and b1 - b2 >= 0.1:
                return ("p", sc[0][1])
            # 4.0.1: yalnızca rakam içeren (OCR'ın bozduğu: 54mGG, 2aMGsS) adlar en yakın üyeye bağlanır.
            # 'SilentBoss' gibi düzgün okunmuş ama listede olmayan bir ad ayrı kişidir; SilentArcher'a yazılmaz.
            if party_only and any(ch.isdigit() for ch in nm) and b1 >= 0.4 and b1 - b2 >= 0.1:
                self.party.add(nm, sc[0][1])
                return ("p", sc[0][1])
            if party_only:
                return ("p", self.party.add(nm))
        so = self.other.scores(nm)
        if so and so[0][0] >= 0.8:
            return ("o", self.other.add(nm, so[0][1]))
        return ("o", self.other.add(nm))

    def display(self, key):
        ns, k = key
        return (self.party if ns == "p" else self.other).display(k)


def _words(name):
    """'Blessed Upgrade Scroll' / 'BlessedUpgradeScroll' -> ['blessed', 'upgrade', 'scroll'] (sade harf / rakam)."""
    n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name or "")
    return [w for w in (re.sub(r"[^a-z0-9]", "", x.lower()) for x in re.split(r"[\s_]+", n)) if w]


class ItemBook(object):
    """Eşya adları: bilinen listeye (ad + takma adlar) benzerse oraya bağlanır;
    bilinmeyen adlar kendi aralarında kümelenir (OCR varyantları tek satırda toplanır)."""

    def __init__(self, vocab):
        self.unk = Clusters()
        self.set_vocab(vocab)

    def set_vocab(self, vocab):
        self.vds = []
        self.vwords = {}
        self.vqual = {}                 # 4.8: ad -> parantezli tür ('magic')
        for v in vocab:
            m, c = (v, v) if isinstance(v, str) else v
            d = _ds(m)
            if d:
                self.vds.append((d, c))
                self.vwords[d] = _words(m)
                self.vqual[d] = self._qual(m)

    @staticmethod
    def _qual(name):
        """4.8: adın sonundaki parantezli tür: 'Blessed Enchant Scroll(HP)' -> 'hp' (OCR ')'yi düşürebilir)."""
        m = re.search(r"\(\s*([A-Za-z0-9 +]{1,12}?)\s*\)?\s*$", name or "")
        return re.sub(r"[^a-z0-9]", "", m.group(1).lower()) if m else None

    def _words_ok(self, raw_words, vd, qa=None):
        """4.7.3: çok kelimeli adlarda kelime kelime de bak: OCR bir kelimenin birkaç harfini bozar ('Scrol',
        'B1essed') ama onu bambaşka bir kelimeye çevirmez. 'Blessed Reduce Scroll' %82 benzerlikle 'Blessed
        Upgrade Scroll' sayılıyordu (ve değerli drop uyarısı veriyordu)."""
        vw = self.vwords.get(vd) or []
        # 4.8: parantezli tür farkı belirleyicidir: 'Blessed Enchant Scroll(HP)' %85 benzerlikle '...(MAGIC)' sayılıp
        # değerli drop uyarısı veriyordu. İkisinde de tür varsa ve birbirine benzemiyorsa aynı eşya değildir.
        qb = self.vqual.get(vd)
        if qa and qb and qa != qb and _ratio(qa, qb) < 0.6:
            return False
        if len(raw_words) < 2 or len(raw_words) != len(vw):
            return True
        for a, b in zip(raw_words, vw):
            if min(len(a), len(b)) >= 4 and _ratio(a, b) < 0.5:
                return False
        return True

    def match_vocab(self, raw):
        d = _ds(raw)
        if len(d) < 3 or not self.vds:
            return None
        best = {}
        rw = _words(raw)
        qa = self._qual(raw)
        for vd, c in self.vds:
            r = _ratio(d, vd)
            if r >= 0.72 and not self._words_ok(rw, vd, qa):
                r = 0.0
            if r > best.get(c, 0):
                best[c] = r
        sc = sorted(best.items(), key=lambda x: -x[1])
        c1, b1 = sc[0]
        b2 = sc[1][1] if len(sc) > 1 else 0.0
        if b1 >= 0.82 or (b1 >= 0.72 and b1 - b2 >= 0.15):
            return c1
        return None

    def resolve(self, raw):
        raw = re.sub(r"\s+", " ", raw or "").strip(" .,:;'\"-*_|")
        if len(_ds(raw)) < 3:
            return None
        c = self.match_vocab(raw)
        if c:
            return ("v", c)
        if " " not in raw:
            raw = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw)
        su = self.unk.scores(raw)
        if su and su[0][0] >= 0.85:
            return ("u", self.unk.add(raw, su[0][1]))
        return ("u", self.unk.add(raw))

    def display(self, key):
        ns, k = key
        return k if ns == "v" else self.unk.display(k)


# OCR'ın sık karıştırdığı harf→rakam düzeltmeleri (sadece coin miktarında kullanılır)
_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "I": "1", "l": "1", "|": "1",
                            "i": "1", "Z": "2", "z": "2", "S": "5", "s": "5", "B": "8", "G": "6",
                            "g": "9", "q": "9"})
PICK_RE = re.compile(r"^[^A-Za-z]{0,3}[Pp][il1|][cs]\w{0,4}\s*u[pq]\s*(.*)$")
COINNUM_RE = re.compile(r"^([0-9ODQIl|iZzSsBGgq.,]{1,12})[^A-Za-z0-9]{0,3}([A-Za-z]{2,6})")
GOT_SPACED = re.compile(r"\s[gq][o0]t\s", re.I)
CUT_COIN_RE = re.compile(r"^[^A-Za-z0-9]{0,3}([A-Za-z]{0,5})\s*u[pq]\s+([0-9ODQIl|iZzSsBGgq.,]{1,12})"
                         r"[^A-Za-z0-9]{0,3}[CcGg][o0a][il1|]n")
GOT_ANY = re.compile(r"[gq][o0]t", re.I)


def parse_line(text, name_score=None):
    """Bir log satırını çözer:
      ('coin', miktar) | ('coin_bad',) | ('pickup', eşya) | ('item', isim, eşya) | None
    'Picked up <eşya>' kendi aldığın eşyadır; partide hemen ardından '<sen> got <eşya>' gelir."""
    raw = (text or "").strip()
    ds = re.sub(r"\s+", "", raw)
    if len(ds) < 6:
        return None
    low = ds.lower()
    if "damage" in low or "received" in low or "recovered" in low:
        return None

    pm = PICK_RE.match(raw) or PICK_RE.match(ds)
    if pm:
        rest = pm.group(1).strip()
        cm = COINNUM_RE.match(rest)
        w = cm.group(2).lower() if cm else ""
        ndig = sum(ch.isdigit() for ch in cm.group(1)) if cm else 0
        if cm and (_ratio(w, "coins") >= 0.6 or w[:2] in ("co", "ca", "c0", "go", "ga")
                   or (ndig >= 2 and w[:1] in ("c", "g"))):
            num = re.sub(r"[.,]", "", cm.group(1).translate(_DIGIT_FIX))
            if num.isdigit() and 1 <= int(num) <= 50000000:
                return ("coin", int(num))
            return ("coin_bad",)
        if re.search(r"c[o0a][il1]n", rest.lower()):
            return ("coin_bad",)
        item = rest.strip(" .,:;")
        return ("pickup", item) if len(_ds(item)) >= 3 else None

    # 4.8: mesaj kutusu genişleyince / kayınca okuma bölgesi satırın başını keser ('ed up 1118 Coins.'): coin yine
    # sayılır ve 'kesik' diye işaretlenir (takipçi bölgeyi düzeltir / uyarır). Eskiden bu satırlar hiç sayılmıyordu.
    cm = CUT_COIN_RE.match(raw)
    if cm:
        frag = cm.group(1).lower()
        if frag == "" or "picked".endswith(frag) or (len(frag) >= 2 and _ratio(frag, "picked"[-len(frag):]) >= 0.5):
            num = re.sub(r"[.,]", "", cm.group(2).translate(_DIGIT_FIX))
            if num.isdigit() and 1 <= int(num) <= 50000000:
                return ("coin", int(num), "kesik")
            return ("coin_bad",)

    # '<isim> got <eşya>'
    sm = GOT_SPACED.search(raw)
    if sm:
        name, item = raw[:sm.start()], raw[sm.end():]
        if len(_clean_name(name)) >= 3 and len(_ds(item)) >= 3:
            return ("item", _clean_name(name), item.strip(" .,:;"))
    # boşluksuz/bozuk metin: her 'got' adayını dene, ad kısmı parti adına en çok benzeyeni seç
    best = None
    for m in GOT_ANY.finditer(ds):
        name, item = _clean_name(ds[:m.start()]), ds[m.end():].strip(" .,:;")
        if len(name) < 3 or len(_ds(item)) < 3:
            continue
        sc = name_score(name) if name_score else 0.0
        if best is None or sc > best[0] + 1e-9:
            best = (sc, name, item)
        if not name_score:
            break
    if best:
        return ("item", best[1], best[2])
    return None


def alert_flags(txt):
    t = (txt or "").lower()
    dc = fuzzy_find(t, "disconnected from server") or fuzzy_find(t, "disconnected")
    dead = (fuzzy_find(t, "teleport back") or fuzzy_find(t, "re-spawn point")
            or fuzzy_find(t, "respawn point"))
    return dc, dead


BOARD_ROW_RE = re.compile(r"(?<!\d)([1-8])\s*[.,:]\s*([A-Za-z0-9_]{3,})")
# 4.1.1: üye satırı '87.0%' gibi bir yüzde içerir. Eskiden içinde '%' geçen her satır sayılıyordu; bölgedeki
# başlık satırı ('Party War Board' + simgeler) OCR'da '§ [=| {9 ...' gibi çöpe dönüp arada '%' çıkınca
# olmayan bir üye sayılıyordu (2 kişilik partide 'referans 3', ardından sahte 'Parti 3 → 2' uyarısı).
BOARD_PCT_RE = re.compile(r"\d\s*[.,]?\s*\d*\s*%")


def read_board(frame):
    """Party War Board'u üç farklı ayarla okur, sonuçları birleştirir.
    Dönüş: (kişi sayısı, {sıra: [o satırın okunan yazımları]})"""
    idx, pct = collections.OrderedDict(), 0
    for i, (psm, sc) in enumerate(((6, 3), (4, 4), (6, 4))):
        lines = ocr_text(prep_for_ocr(frame, sc), psm=psm).splitlines()
        p = sum(1 for l in lines if BOARD_PCT_RE.search(l) and "war b" not in l.lower())
        pct = max(pct, p)
        rows = set()
        for l in lines:
            m = BOARD_ROW_RE.search(l)
            if m:
                idx.setdefault(int(m.group(1)), []).append(m.group(2))
                rows.add(int(m.group(1)))
        # 4.2 hız: ilk okumada sıra numaraları 1..n eksiksiz ve yüzde satırı sayısıyla aynıysa diğer ikisine gerek yok
        if i == 0 and p >= 1 and rows == set(range(1, p + 1)):
            break
    return max(pct, len(idx)), idx


def board_name(spells):
    return collections.Counter(spells).most_common(1)[0][0] if spells else "?"


def parse_gold(txt):
    """Envanterdeki altın yazısı: '3.703.472' -> 3703472 (okunamazsa None)."""
    best = None
    for g in re.findall(r"[0-9OoDIlSB][0-9OoDIlSB.,' ]{2,16}", txt or ""):
        d = re.sub(r"[^0-9]", "", g.translate(_DIGIT_FIX))
        if len(d) >= 1 and (best is None or len(d) > len(best)):
            best = d
    if not best or len(best) > 10:
        return None
    v = int(best)
    return v if v <= 2100000000 else None


def read_gold(frame):
    """Altını üç ölçekte okur, en az ikisi aynıysa o değeri döndürür (tek okumaya güvenmez)."""
    # 4.8 hız: ilk iki ölçek tek tesseract işleminde; aynıysa üçüncüye gerek yok
    vals = [parse_gold(t) for t in ocr_many([prep_for_ocr(frame, 3), prep_for_ocr(frame, 4)], 7)]
    v = _agree(vals)
    if v is not None:
        return v
    vals.append(parse_gold(ocr_text(prep_for_ocr(frame, 5), psm=7)))
    return _agree(vals)


# ------------------------------------------------- 4.2: can/mana, ağırlık, pot
_FRAC_RE = re.compile(r"([0-9OoDQIlSBZ][0-9OoDQIlSBZ.,]{0,8})\s*[/|\\]\s*([0-9OoDQIlSBZ][0-9OoDQIlSBZ.,]{0,8})")


def _num(s):
    s = s.translate(_DIGIT_FIX)
    if re.match(r"^\d+[.,]\d$", s):              # ağırlık: 1106.1
        return float(s.replace(",", "."))
    d = re.sub(r"[^0-9]", "", s)
    return int(d) if d else None


def parse_fracs(txt):
    """'1690/2373  1186/2804' -> [(1690, 2373), (1186, 2804)] (sadece mantıklı olanlar)."""
    out = []
    for a, b in _FRAC_RE.findall(txt or ""):
        x, y = _num(a), _num(b)
        if x is not None and y and 0 <= x <= y <= 10000000:
            out.append((x, y))
    return out


def _agree(reads):
    """Okumalardan en az ikisi aynıysa o değer (tek OCR okumasına güvenilmez)."""
    reads = [r for r in reads if r]
    if not reads:
        return None
    v, n = collections.Counter(reads).most_common(1)[0]
    return v if n >= 2 else None


def prep_white(bgr, scale=4):
    """Renkli bar / simge üzerindeki BEYAZ yazı: en düşük kanal (beyazda yüksek, kırmızı/mavi barda düşük)
    + Otsu eşiği -> beyaz zemin üzerinde siyah yazı."""
    mn = bgr.min(axis=2)
    big = cv2.resize(mn, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    _, th = cv2.threshold(big, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.copyMakeBorder(255 - th, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)


def read_fracs(frame, psm=6):
    """Bölgedeki 'a/b' değerleri; iki ölçekte aynı okunmalı (olmazsa üçüncü ölçek hakem)."""
    # 4.8 hız: ilk iki ölçek tek tesseract işleminde; üçüncü yalnız anlaşamazlarsa
    reads = [tuple(parse_fracs(t)) for t in ocr_many([prep_white(frame, 3), prep_white(frame, 4)], psm)]
    v = _agree(reads)
    if v:
        return list(v)
    reads.append(tuple(parse_fracs(ocr_text(prep_white(frame, 5), psm=psm))))
    v = _agree(reads)
    return list(v) if v else None


def read_count(frame):
    """Slot üzerindeki adet rakamı (ör. 352)."""
    reads = []
    for sc in (4, 5, 6):
        m = re.findall(r"\d+", ocr_text(prep_white(frame, sc), psm=7).translate(str.maketrans("OoDQIl|", "0000111")))
        reads.append(int(max(m, key=len)) if m and len(max(m, key=len)) <= 5 else None)
        v = _agree(reads)
        if v is not None:
            return v
    return None


HUD_RE = re.compile(r"[Ll][vV]\s*\d+\s*([A-Za-z0-9_]{3,})")


def read_hud(frame):
    m = HUD_RE.search(ocr_text(prep_for_ocr(frame, 4), psm=7))
    return m.group(1) if m else None


# --------------------------------------------------------------- rapor
EVENT_KINDS = {"dead": "ölüm", "dc": "bağlantı kopması", "parti": "parti uyarısı", "oyun": "oyun kapanması",
               "genie": "Genie uyarısı", "envanter": "envanter dolu", "can": "düşük can", "degerli": "değerli drop",
               "takilma": "kazanç yok (takılma)", "kendi_can": "kendi canın düşük", "mana": "mana az",
               "agirlik": "ağırlık dolu", "pot": "pot azaldı", "yabanci": "yabancı oyuncu"}


def drop_rates(s, min_kills=20):
    """4.3: Parti genelinde her eşya için 'her ~N mobda 1' (N). Mob sayısı azsa boş."""
    k = s.get("kills") or 0
    if k < min_kills:
        return {}
    tot = collections.Counter()
    for ctr in s.get("items", {}).values():
        tot.update(ctr)
    return {label: k / float(c) for label, c in tot.items() if c}


def rate_text(n):
    return "her ~%d mobda 1" % round(n) if n >= 1.5 else ("her mobda ~%.1f" % (1.0 / n) if n > 0 else "")


def kills_drop_note(s):
    """4.8: ' · drop'lardan tahmin' (mobların hepsi / bir kısmı coin gelmediği için eşyadan sayıldıysa)."""
    kd, k = s.get("kills_drop") or 0, s.get("kills") or 0
    if not kd:
        return ""
    return " · drop'lardan tahmin" if kd >= k else " · drop'lardan tahmin: %s" % fmt_int(kd)


def kills_line(s, dur):
    """'Kesilen mob (tahmini): 412 · saatte ~290 · Uruk Tron' (veri yoksa None)."""
    k = s.get("kills") or 0
    if not k:
        return None
    t = "Kesilen mob (tahmini): %s" % fmt_int(k)
    if dur >= 300:
        t += " · saatte ~%d" % round(k * 3600.0 / dur)
    if s.get("mob"):
        t += " · %s" % s["mob"]
    return t + kills_drop_note(s)


def cost_lines(used, prices, value, dur, cost=None, title="💸 Masraf"):
    """4.6.6: Telegram için masraf dökümü (tane fiyatıyla):
    '• Genie 2 × 421K = 842K' ... 'Toplam masraf: −1M 237K' · 'Net kazanç: 12M (saatte ~3M)'.
    used: {pot adı: adet}, prices: {küçük harf ad: tane fiyatı}. Harcanan yoksa []."""
    used = [(k, n) for k, n in (used or {}).items() if n]
    if not used:
        return []
    prices = {k.lower(): v for k, v in (prices or {}).items()}
    L, tot = [title + ":"], 0
    for k, n in used:
        p = prices.get(k.lower(), 0)
        if p:
            tot += n * p
            L.append("• %s %d × %s = %s" % (k, n, fmt_coin(p), fmt_coin(n * p)))
        else:
            L.append("• %s %d (fiyatı yok, düşülmedi)" % (k, n))
    cost = tot if cost is None else cost
    if not cost:
        return L
    net = value - cost
    L.append("Toplam masraf: −%s" % fmt_coin(cost))
    L.append("Net kazanç: %s%s" % (fmt_coin(net), " (saatte ~%s)" % fmt_coin(net * 3600.0 / dur) if dur >= 300 else ""))
    return L


def pot_line(s, dur):
    """4.6: 'Pot masrafı: −120K (1920 MP ×60, 720 HP ×20) → net kazancın 2,1M (saatte ~700K)'.
    4.6.1: fiyat yazılmadıysa yalnızca adet: 'Harcanan pot: 1920 MP ×60, 720 HP ×20'."""
    cost = s.get("pot_cost") or 0
    used = ", ".join("%s ×%d" % (k, n) for k, n in (s.get("pots_used") or {}).items() if n)
    if not cost:
        return ("Harcanan pot: %s (fiyat yazılmadığı için kazançtan düşülmedi)" % used) if used else ""
    net = s.get("net_me", s.get("value_me", 0) - cost)
    t = "Pot masrafı: −%s%s → net kazancın %s" % (fmt_coin(cost), " (%s)" % used if used else "", fmt_coin(net))
    if dur >= 300:
        t += " (saatte ~%s)" % fmt_coin(net * 3600.0 / dur)
    return t


def tur_lines(s):
    """4.7: raporun 'Turlar' bölümü: her turda süre, senin drop'ların, tahmini değer, satıştaki altın artışı."""
    turs = list(s.get("turs") or [])
    if not turs:
        return []
    L = ["Turlar (town / satış arası):"]
    for i, t in enumerate(turs + [s.get("tur_now") or {}], 1):
        if not t:
            continue
        a = datetime.datetime.fromtimestamp(t["start"]).strftime("%H:%M")
        b = datetime.datetime.fromtimestamp(t["end"]).strftime("%H:%M") if t.get("end") else "sürüyor"
        L.append("  Tur %d  %s–%s  %d drop · tahmini %s%s%s" % (
            i, a, b, t.get("drops", 0), fmt_coin(t.get("value", 0)),
            " · satışta altın +%s" % fmt_coin(t["sold"]) if t.get("sold") else "",
            " (%s)" % t["reason"] if t.get("reason") and t.get("end") else ""))
    return L


def slot_lines(s):
    """Raporun 'Slotlar' bölümü (birden çok slot kesildiyse)."""
    segs = s.get("slots") or []
    if len(segs) < 2:
        return []
    out = ["Slotlar:"]
    for g in segs:
        h = max(1, g["sec"]) / 3600.0
        out.append("  %-18s %s–%s  %s · %d mob (saatte ~%d) · kazancın %s (saatte ~%s)" % (
            g["name"], datetime.datetime.fromtimestamp(g["start"]).strftime("%H:%M"),
            datetime.datetime.fromtimestamp(g["end"]).strftime("%H:%M"), _hms(g["sec"]), g["kills"], g["kills"] / h,
            fmt_coin(g["value_main"]), fmt_coin(g["value_main"] / h)) +
                   (" · pot −%s" % fmt_coin(g["pot_cost"]) if g.get("pot_cost") else ""))
    return out


def report_rows(s):
    """[(karakter, toplam_eşya, değer, [(etiket, adet_metni, bilinmeyen_mi, değer)])] — ana karakter en üstte."""
    names = list(s["items"].keys())
    if s["main"] not in names:
        names.insert(0, s["main"])
    prices = s.get("prices", {})
    out = []
    for n in sorted(names, key=lambda x: (x != s["main"], x.lower())):
        rows = []
        if n == s["main"] and s["coins"]:
            rows.append(("Coin", fmt_coin(s["coins"]), False, s["coins"]))
        elif n in (s.get("party_members") or []) and s.get("coins_shared"):
            # 4.5: partide coin ortak: senin aldığın kadarını o da alır · 4.8: partiye katıldığı andan itibaren
            c = (s.get("coins_member") or {}).get(n, s["coins_shared"])
            if c:
                rows.append(("Coin", fmt_coin(c), False, c))
        ctr = s["items"].get(n, collections.Counter())
        for item, c in sorted(ctr.items(), key=lambda x: (-x[1], x[0])):
            rows.append((item, str(c), item in s["unknown"], c * prices.get(item, 0)))
        out.append((n, sum(ctr.values()), s.get("value", {}).get(n, 0), rows))
    return out


def _duration(s):
    if "active_sec" in s:                       # duraklatılan süre hariç
        return max(0, int(s["active_sec"]))
    return max(0, int((s["ended"] or time.time()) - s["started"]))


def _hms(sec):
    return "%02d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)


def _event_summary(s):
    ev = [e for e in s["events"] if (len(e) > 3 and e[3] in ("alarm", "valuable")) or e[1] in ("parti", "oyun")]
    c = collections.Counter(e[1] for e in s["events"] if len(e) > 3 and e[3] in ("alarm", "valuable"))
    parts = ["%d %s" % (c[k], v) for k, v in EVENT_KINDS.items() if c[k]]
    return ev, (", ".join(parts) if parts else "uyarı yok")


def _notes(s):
    notes = ["Coin = yerden toplanan (brüt). 'Altın net' ise envanterdeki bakiyenin değişimi: Genie'nin pot alımı,"
             " tamir, ışınlanma gibi harcamalar düşülmüş hâlidir. Coin sadece kendi karakterin için görünür."]
    if s.get("kills"):
        notes.append("Kesilen mob tahminidir: her 'Picked up X Coins' satırı bir mob sayılır (okunamayan coin satırları"
                     " dahil); coin bırakmayan moblar ve kaçan satırlar sayılmaz.")
    if s.get("kills_drop"):
        notes.append("Coin gelmeyen moblarda (ör. seviyene göre çok düşük mob) mob sayısı senin aldığın eşyalardan"
                     " tahmin edildi: aynı anda gelen eşyalar tek mob sayılır, hiçbir şey düşürmeyen moblar sayılamaz."
                     " Bu yüzden drop oranları olduğundan sık görünür.")
    if s.get("value_total"):
        notes.append("Tahmini kazanç = coin + (eşya adedi × Eşyalar sekmesindeki fiyat).")
    if s["coin_bad"]:
        notes.append("%d coin satırının miktarı okunamadı; toplam coin biraz eksik olabilir." % s["coin_bad"])
    if s["gaps"]:
        notes.append("%d karede mesaj kutusu hizalanamadı; birkaç drop kaçmış olabilir." % s["gaps"])
    if s["unknown"]:
        notes.append("'?' işaretli eşya adları OCR tahminidir; Drop'lar sekmesinde seçip listeye ekleyebilirsin.")
    if s.get("junk_hidden"):
        notes.append("%d değersiz eşya listelenmedi (Eşyalar sekmesinde 'Değersiz' işaretli)." % s["junk_hidden"])
    return notes


def build_report(t):
    s = t.snapshot() if hasattr(t, "snapshot") else t
    dur = _duration(s)
    fmt = "%d.%m.%Y %H:%M:%S"
    lines = ["KO Takip Raporu (v%s)" % VERSION]
    if s.get("spot"):
        lines.append("Spot      : %s" % s["spot"])
    lines += ["Başlangıç : %s" % datetime.datetime.fromtimestamp(s["started"]).strftime(fmt),
              "Bitiş     : %s" % datetime.datetime.fromtimestamp(s["ended"] or time.time()).strftime(fmt),
              "Süre      : %s" % _hms(dur)]
    if s.get("gold_net") is not None:
        lines.append("Altın      : %s → %s  (net %s%s, harcamalar dahil)" % (
            fmt_int(s["gold_start"]), fmt_int(s["gold_now"]), "+" if s["gold_net"] >= 0 else "-", fmt_int(abs(s["gold_net"]))))
    if s.get("value_total"):
        me = s.get("value_me", s["value_total"])
        v = "Tahmini kazancın: %s" % fmt_coin(me)
        if dur >= 300:
            v += "  (saatte ~%s)" % fmt_coin(me * 3600.0 / dur)
        v += "   · parti toplamı: %s" % fmt_coin(s["value_total"])
        if s.get("party_size", 1) > 1:
            v += " (%d kişi, coin ortak)" % s["party_size"]
        lines.append(v)
    pl = pot_line(s, dur)
    if pl:
        lines.append(pl)
    kl = kills_line(s, dur)
    if kl:
        lines.append(kl)
    sl = slot_lines(s)
    if sl:
        lines.append("")
        lines += sl
    tl = tur_lines(s)
    if tl:
        lines.append("")
        lines += tl
    lines.append("")
    for n, total, value, rows in report_rows(s):
        head = n + ("   (%d eşya)" % total if total else "")
        if value and value != s["coins"]:
            head += "   ~%s" % fmt_coin(value)
        lines.append(head)
        if not rows:
            lines.append("   (drop yok)")
        for label, val, unk, v in rows:
            if label == "Coin" and n != s["main"]:
                lines.append("   %s Coin   (partide ortak: katıldığından beri senin aldığın kadar)" % val)
            elif label == "Coin":
                extra = "%d satır" % s["coin_lines"]
                if fmt_coin(s["coins"]) != str(s["coins"]):
                    extra = "%s · %s" % (fmt_int(s["coins"]), extra)
                if dur >= 300:
                    extra += " · saatte ~%s" % fmt_coin(s["coins"] * 3600.0 / dur)
                lines.append("   %s Coin   (%s)" % (val, extra))
            else:
                lines.append("   %s %s%s%s" % (val, label, " ?" if unk else "", "   ~%s" % fmt_coin(v) if v else ""))
        lines.append("")
    ev, summary = _event_summary(s)
    dr = drop_rates(s)
    if dr:
        lines.append("Drop oranları (parti geneli, %d mob):" % s["kills"])
        lines += ["   %-28s %s" % (label, rate_text(n)) for label, n in sorted(dr.items(), key=lambda x: x[1])]
        lines.append("")
    lines.append("Olaylar: " + summary)
    lines += ["   %s  %s%s" % (e[0], e[2], "  [görüntü]" if len(e) > 4 and e[4] else "") for e in ev] or ["   (olay yok)"]
    lines.append("")
    lines.append("Notlar:")
    lines += [" - " + x for x in _notes(s)]
    return "\n".join(lines)


def build_html(t, base_dir=None):
    s = t.snapshot() if hasattr(t, "snapshot") else t
    e = html.escape
    dur = _duration(s)
    fmt = "%d.%m.%Y %H:%M"
    parts = ["<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'><title>KO Takip Raporu</title><style>",
             "body{font-family:Segoe UI,Arial,sans-serif;background:#14171c;color:#e6e6e6;margin:0;padding:24px}",
             "h1{font-size:20px;margin:0 0 4px}.meta{color:#9aa4b2;margin-bottom:18px}.big{font-size:18px;color:#ffd166;margin-bottom:14px}",
             ".grid{display:flex;flex-wrap:wrap;gap:14px}.card{background:#1d2128;border-radius:8px;padding:12px 16px;min-width:260px}",
             ".card h2{font-size:15px;margin:0 0 8px;color:#7fb2ff}.card h2 small{color:#ffd166;font-weight:normal;margin-left:6px}",
             "table{border-collapse:collapse;width:100%}td{padding:3px 6px;border-bottom:1px solid #2a2f38}",
             "td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}td.v{color:#9aa4b2;text-align:right}",
             ".unk{color:#ffb020}.ev{margin-top:20px}.ev li{margin:4px 0}.note{color:#9aa4b2;font-size:13px}",
             ".shots{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px}.shots a{color:#9aa4b2;font-size:12px;text-decoration:none}",
             ".shots img{display:block;width:320px;border-radius:6px;border:1px solid #2a2f38}",
             "</style></head><body>"]
    title = "KO Takip Raporu" + (" · " + e(s["spot"]) if s.get("spot") else "")
    parts.append("<h1>%s</h1><div class='meta'>%s – %s · süre %s</div>" % (
        title, e(datetime.datetime.fromtimestamp(s["started"]).strftime(fmt)),
        e(datetime.datetime.fromtimestamp(s["ended"] or time.time()).strftime(fmt)), _hms(dur)))
    if s.get("value_total"):
        me = s.get("value_me", s["value_total"])
        parts.append("<div class='big'>Tahmini kazancın: %s%s <small>(parti toplamı %s)</small></div>" % (
            fmt_coin(me), " · saatte ~%s" % fmt_coin(me * 3600.0 / dur) if dur >= 300 else "", fmt_coin(s["value_total"])))
    pl = pot_line(s, dur)
    if pl:
        parts.append("<div class='meta'>%s</div>" % e(pl))
    kl = kills_line(s, dur)
    if kl:
        parts.append("<div class='meta'>%s</div>" % e(kl))
    sl = slot_lines(s)
    if sl:
        parts.append("<div class='meta'>%s</div>" % "<br>".join(e(x) for x in sl))
    parts.append("<div class='grid'>")
    for n, total, value, rows in report_rows(s):
        parts.append("<div class='card'><h2>%s%s</h2><table>" % (
            e(n), "<small>~%s</small>" % fmt_coin(value) if value else ""))
        if not rows:
            parts.append("<tr><td class='note'>drop yok</td></tr>")
        for label, val, unk, v in rows:
            title = " title='%s'" % fmt_int(s["coins"]) if label == "Coin" else ""
            parts.append("<tr><td class='n'%s>%s</td><td%s>%s%s</td><td class='v'>%s</td></tr>" % (
                title, e(val), " class='unk'" if unk else "", e(label), " ?" if unk else "",
                fmt_coin(v) if v and label != "Coin" else ""))
        parts.append("</table></div>")
    parts.append("</div>")
    ev, summary = _event_summary(s)
    items = []
    shots = []
    for x in ev:
        items.append("<li>%s &nbsp; %s</li>" % (e(x[0]), e(x[2])))
        if len(x) > 4 and x[4]:
            rel = os.path.relpath(x[4], base_dir).replace("\\", "/") if base_dir else x[4]
            shots.append("<a href='%s'><img src='%s'>%s %s</a>" % (e(rel), e(rel), e(x[0]), e(x[2])))
    dr = drop_rates(s)
    if dr:
        parts.append("<div class='ev'><b>Drop oranları</b> (parti geneli, %d mob)<table>%s</table></div>" % (
            s["kills"], "".join("<tr><td>%s</td><td class='v'>%s</td></tr>" % (e(l), e(rate_text(n)))
                                for l, n in sorted(dr.items(), key=lambda x: x[1]))))
    parts.append("<div class='ev'><b>Olaylar:</b> %s<ul>%s</ul></div>" % (e(summary), "".join(items) or "<li>olay yok</li>"))
    if shots:
        parts.append("<div class='shots'>%s</div>" % "".join(shots))
    parts.append("<div class='note'>%s</div></body></html>" % "<br>".join(e(x) for x in _notes(s)))
    return "".join(parts)


def build_csv(t):
    s = t.snapshot() if hasattr(t, "snapshot") else t
    prices = s.get("prices", {})
    rows = ["karakter;kalem;adet;birim_fiyat;deger"]
    rows.append("%s;Coin;%d;1;%d" % (s["main"], s["coins"], s["coins"]))
    for n, ctr in s["items"].items():
        for item, k in sorted(ctr.items(), key=lambda x: -x[1]):
            p = prices.get(item, 0)
            rows.append("%s;%s;%d;%d;%d" % (n.replace(";", ","), item.replace(";", ","), k, p, p * k))
    return "\n".join(rows)
