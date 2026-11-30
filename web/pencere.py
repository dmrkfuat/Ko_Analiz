# -*- coding: utf-8 -*-
"""Web arayüzünün penceresi.

Arayüz bir web sayfasıdır; Windows'ta hazır gelen Microsoft Edge'in 'uygulama kipi' (--app) ile adres çubuğu olmayan
ayrı bir pencerede açılır (Edge yoksa Chrome, o da yoksa varsayılan tarayıcının sekmesinde). Ek kütüphane gerekmez.
Pencere kendi ayrı profil klasörünü kullanır (%LOCALAPPDATA%\\KO_Takip\\pencere): kullanıcının tarayıcı geçmişine,
oturumlarına ve eklentilerine dokunmaz. (Yaklaşım Engin'in ko_analiz'indeki shell.py'den; kod bizim yapıya göre
yeniden yazıldı.)"""
import os, subprocess, sys, webbrowser

BOYUT = (1380, 920)
BASLIK = "KO Takip"            # sayfanın adı (webui/index.html <title>): uygulama kipinde pencerenin başlığı budur


def tarayici_bul(env=None):
    """Uygulama kipini destekleyen tarayıcının yolu: önce Edge, sonra Chrome; yoksa None."""
    env = os.environ if env is None else env
    cands = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = env.get(var)
        if base:
            cands.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = env.get(var)
        if base:
            cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for c in cands:
        if os.path.exists(c):
            return c
    return None


def profil_klasoru(env=None):
    env = os.environ if env is None else env
    return os.path.join(env.get("LOCALAPPDATA") or os.path.expanduser("~"), "KO_Takip", "pencere")


def komut(tarayici, url, profil, boyut=BOYUT):
    """Tarayıcıyı uygulama kipinde açan komut satırı (liste)."""
    return [tarayici, "--app=" + url, "--user-data-dir=" + profil, "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--disable-extensions", "--disable-background-mode",
            "--window-size=%d,%d" % (int(boyut[0]), int(boyut[1]))]


def temiz_ortam(env=None):
    """Tek dosyalık exe'den (PyInstaller) başlatılan dış sürece exe'nin geçici klasörünü gösteren değişkenler
    taşınmaz."""
    env = os.environ if env is None else env
    return {k: v for k, v in env.items() if not k.upper().startswith(("_PYI_", "_MEIPASS", "PYINSTALLER_"))}


def _baslat(args):
    """Tarayıcıyı ayrı süreç olarak başlatır. Exe'den çalışırken sürecin DLL arama klasörü exe'nin geçici klasörünü
    gösterir ve bu, başlatılan sürece de geçer: tarayıcı başlatılırken sıfırlanır, sonra geri konur."""
    mei = getattr(sys, "_MEIPASS", None)
    win = sys.platform.startswith("win")
    k32 = None
    if win and mei:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetDllDirectoryW(None)
    try:
        subprocess.Popen(args, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env=temiz_ortam(),
                         creationflags=0x00000008 if win else 0)                     # DETACHED_PROCESS
    finally:
        if k32 is not None:
            k32.SetDllDirectoryW(mei)


def acik_pencere(pencereler):
    """Açık web arayüzü penceresi: Edge / Chrome'a ait, başlığı sayfanın adıyla başlayan pencere ('KO Takip',
    'KO Takip · 01:30:12', '⚠ KO Takip · …'). pencereler: capture.list_windows() çıktısı. Dönüş: hwnd ya da None."""
    for w in pencereler or ():
        if (w.get("proc") or "").lower() not in ("msedge.exe", "chrome.exe"):
            continue
        t = (w.get("title") or "").strip()
        if t.startswith("⚠ "):
            t = t[2:]
        if t == BASLIK or t.startswith(BASLIK + " ·") or t.startswith(BASLIK + " -"):
            return w.get("hwnd")
    return None


def one_getir(hwnd):
    """Pencereyi (simge durumundaysa geri açıp) öne getirir."""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = wintypes.HWND(hwnd)
        if u.IsIconic(h):
            u.ShowWindow(h, 9)                              # SW_RESTORE
        u.SetForegroundWindow(h)
        return True
    except Exception:
        return False


def tarayicida_ac(url):
    """Sayfayı varsayılan tarayıcıda (sekme olarak) açar. Açıldıysa True."""
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def ac(url, boyut=BOYUT):
    """Sayfayı açar. Dönüş: 'uygulama' (Edge / Chrome uygulama kipi) | 'tarayici' (varsayılan tarayıcı) | None."""
    t = tarayici_bul()
    if t:
        try:
            profil = profil_klasoru()
            os.makedirs(profil, exist_ok=True)
            _baslat(komut(t, url, profil, boyut))
            return "uygulama"
        except Exception:
            pass
    return "tarayici" if tarayicida_ac(url) else None
