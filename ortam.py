# -*- coding: utf-8 -*-
"""Uygulama klasörü, veri dosyalarının yolları ve her yerden kullanılan küçük yardımcılar
(hata kaydı, ayar dosyasını kaydetme, dosya açma, Windows açılışında başlatma).

Yalnız standart kütüphaneyi yükler: ko_takip.py, paket eksikliğini bildirmeden önce log_error'ı buradan alır.
Diğer modüller adları 'ortam.X' diye çağrı anında okur; testler ko_takip.X = ... ile değiştirdiğinde
değişiklik buraya da yazılır (bkz. uyum.py)."""
import os, sys, datetime, traceback
from tkinter import messagebox

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
MAIN_SCRIPT = os.path.join(APP_DIR, "ko_takip.py")      # Windows açılışında çalıştırılan betik (exe değilken)
CFG_PATH = os.path.join(APP_DIR, "ko_takip.json")
REPORT_DIR = os.path.join(APP_DIR, "Raporlar")
SHOT_DIR = os.path.join(REPORT_DIR, "Goruntuler")
ERR_LOG = os.path.join(APP_DIR, "hata_kaydi.txt")
ITEMS_PATH = os.path.join(APP_DIR, "esyalar.json")
HISTORY_PATH = os.path.join(APP_DIR, "gecmis.json")
STATUS_PATH = os.path.join(APP_DIR, "durum.json")
# 4.8: süren takibin durumu (dakikada bir ve güncellemede yazılır): yeni süreç / çökme sonrası kaldığı yerden sürer
RESUME_PATH = os.path.join(APP_DIR, "devam.json")
MARKET_PATH = os.path.join(APP_DIR, "piyasa.json")      # 4.6.4: pazar fiyatları önbelleği
CAPTURE_DIAG_PATH = os.path.join(APP_DIR, "yakalama_teshis.txt")


def log_error(where, tb):
    """Hataları dosyaya yazar (konsol olmadığı için hatalar başka türlü görünmez)."""
    try:
        if os.path.exists(ERR_LOG) and os.path.getsize(ERR_LOG) > 512 * 1024:
            os.replace(ERR_LOG, ERR_LOG + ".eski")
        with open(ERR_LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n%s\n" % (datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S"), where, tb))
    except Exception:
        pass


def save_cfg_file(cfg):
    try:
        import core                       # ortam yalnız standart kütüphaneyle yüklenebilsin diye burada
        core.save_config(CFG_PATH, cfg)
    except Exception:
        log_error("ayar kaydı", traceback.format_exc())


def open_path(path):
    try:
        os.startfile(path)
    except Exception as e:
        messagebox.showerror("KO Takip", "Açılamadı: %s" % e)


def set_autostart(enabled):
    """Windows açılışında (tepside) başlatma: Başlangıç klasörüne küçük bir .cmd koyar/kaldırır."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return False
    path = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "KO_Takip.cmd")
    try:
        if not enabled:
            if os.path.exists(path):
                os.remove(path)
            return True
        if FROZEN:
            cmd = 'start "" "%s" --tepside' % sys.executable
        else:
            d = os.path.dirname(sys.executable)
            pyw = os.path.join(d, "pythonw.exe")
            cmd = 'start "" "%s" "%s" --tepside' % (pyw if os.path.exists(pyw) else sys.executable, MAIN_SCRIPT)
        with open(path, "w", encoding="mbcs" if os.name == "nt" else "utf-8") as f:
            f.write('@echo off\r\ncd /d "%s"\r\n%s\r\n' % (APP_DIR, cmd))
        return True
    except Exception:
        log_error("otomatik başlatma", traceback.format_exc())
        return False



# ------------------------------------------------------------------ 4.8: tek pencere
_TEK = []


def tek_pencere(wait=0):
    """4.8: aynı klasörden yalnız bir KO Takip açık olsun (Windows adlı kilidi; farklı klasördeki kopyalar ayrı).
    29.11'de tepside açık duran pencerenin yanına ikinci bir pencere açıldı: güncelleme ikincisinden yapıldı, ilki
    eski takibi 11 dk daha sürdürüp kapanırken geçmişe yazdı; ikinci pencere de ayrı takip açtı ve kendi geçmiş
    listesini yazınca o kayıt kaybolacaktı. True = bu süreç çalışabilir; wait sn boyunca (güncellemeden sonra eski
    sürümün kapanması) beklenir. Denetlenemezse True (eskisi gibi açılır)."""
    if os.name != "nt":
        return True
    try:
        import ctypes, hashlib, time
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        name = r"Local\KO_Takip_" + hashlib.sha1(os.path.normcase(APP_DIR).encode("utf-8")).hexdigest()[:12]
        end = time.time() + wait
        while True:
            h = k.CreateMutexW(None, False, name)
            err = ctypes.get_last_error()
            if h and err != 183:                     # 183 = ERROR_ALREADY_EXISTS
                _TEK.append(h)                       # süreç boyunca açık kalır
                return True
            if h:
                k.CloseHandle(h)
            if time.time() >= end:
                return False
            time.sleep(1)
    except Exception:
        log_error("tek pencere", traceback.format_exc())
        return True


def zaten_acik():
    """4.8: ikinci açılışta: açık KO Takip penceresi görünüyorsa öne getirilir, değilse (tepside) söylenir."""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def cb(h, _l):
            n = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, n, 256)
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if n.value.startswith("KO Takip v") and u.IsWindowVisible(h) and pid.value != os.getpid():
                found.append(h)
            return True
        u.EnumWindows(cb, 0)
        if found:
            u.ShowWindow(found[0], 9)                # SW_RESTORE
            u.SetForegroundWindow(found[0])
        if os.environ.get("KO_TAKIP_SESSIZ"):           # deneme: uyarı kutusu açılmasın
            return
        u.MessageBoxW(None, "KO Takip zaten açık%s.\n\nAynı anda iki KO Takip çalışırsa takip ve geçmiş karışır; "
                            "açık olanı kullan." % ("" if found else " (sistem tepsisindeki simgeden açabilirsin)"),
                      "KO Takip", 0x40 | 0x40000)
    except Exception:
        log_error("tek pencere", traceback.format_exc())
