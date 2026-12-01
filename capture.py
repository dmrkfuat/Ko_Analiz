# -*- coding: utf-8 -*-
"""Görüntü yakalama.

Oyun penceresinden okuma (önü kapalı olsa da çalışır; tek şart oyunun küçültülmemesi):
  1) Windows Graphics Capture (windows-capture paketi) — DirectX oyunlarında en güvenilir yöntem
  2) PrintWindow (PW_RENDERFULLCONTENT) — yedek
Ekrandan okuma: ikisi de çalışmazsa. Bu durumda oyun ÖNDE değilse hiçbir şey okunmaz
(alt-tab'da başka pencereyi okuyup yanlış alarm vermesin diye).

Kareler her zaman oyunun istemci alanı koordinatlarındadır (pencere bulunamazsa tüm birincil ekran)."""
import os, sys, time, threading

import numpy as np

try:
    import mss
except ImportError:  # pragma: no cover
    mss = None

IS_WIN = sys.platform.startswith("win")

try:
    import windows_capture as _wc          # Windows Graphics Capture
except Exception:
    _wc = None


def new_mss():
    cls = getattr(mss, "MSS", None)        # mss 10+: mss.mss() kullanımdan kalkıyor
    return cls() if callable(cls) else mss.mss()


# ------------------------------------------------------------ Windows API
if IS_WIN:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:
        dwmapi = None

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    def _sig(fn, args, res):
        fn.argtypes, fn.restype = args, res

    _sig(user32.EnumWindows, [WNDENUMPROC, wintypes.LPARAM], wintypes.BOOL)
    _sig(user32.IsWindow, [wintypes.HWND], wintypes.BOOL)
    _sig(user32.IsWindowVisible, [wintypes.HWND], wintypes.BOOL)
    _sig(user32.IsIconic, [wintypes.HWND], wintypes.BOOL)
    _sig(user32.GetWindowThreadProcessId, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD)
    _sig(user32.GetWindowTextLengthW, [wintypes.HWND], ctypes.c_int)
    _sig(user32.GetWindowTextW, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
    _sig(user32.InternalGetWindowText, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
    _sig(user32.IsHungAppWindow, [wintypes.HWND], wintypes.BOOL)
    _sig(user32.GetClassNameW, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
    _sig(user32.GetClientRect, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL)
    _sig(user32.GetWindowRect, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL)
    _sig(user32.ClientToScreen, [wintypes.HWND, ctypes.POINTER(wintypes.POINT)], wintypes.BOOL)
    _sig(user32.GetForegroundWindow, [], wintypes.HWND)
    _sig(user32.GetDC, [wintypes.HWND], wintypes.HDC)
    _sig(user32.ReleaseDC, [wintypes.HWND, wintypes.HDC], ctypes.c_int)
    _sig(user32.PrintWindow, [wintypes.HWND, wintypes.HDC, wintypes.UINT], wintypes.BOOL)
    _sig(gdi32.CreateCompatibleDC, [wintypes.HDC], wintypes.HDC)
    _sig(gdi32.CreateCompatibleBitmap, [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.HBITMAP)
    _sig(gdi32.SelectObject, [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ)
    _sig(gdi32.GetDIBits, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                           ctypes.POINTER(BITMAPINFO), wintypes.UINT], ctypes.c_int)
    _sig(gdi32.DeleteObject, [wintypes.HGDIOBJ], wintypes.BOOL)
    _sig(gdi32.DeleteDC, [wintypes.HDC], wintypes.BOOL)
    _sig(kernel32.OpenProcess, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE)
    _sig(kernel32.QueryFullProcessImageNameW, [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL)
    _sig(kernel32.CloseHandle, [wintypes.HANDLE], wintypes.BOOL)
    if dwmapi:
        _sig(dwmapi.DwmGetWindowAttribute, [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD],
             ctypes.c_long)

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PW_CLIENTONLY, PW_RENDERFULLCONTENT = 0x1, 0x2
    _pid_names = {}

    def _proc_name(pid):
        if pid in _pid_names:
            return _pid_names[pid]
        name = ""
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h:
            try:
                buf = ctypes.create_unicode_buffer(1024)
                n = wintypes.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                    name = os.path.basename(buf.value).lower()
            finally:
                kernel32.CloseHandle(h)
        if len(_pid_names) > 500:
            _pid_names.clear()
        _pid_names[pid] = name
        return name

    def _title(hwnd):
        """Pencere başlığı — pencereye MESAJ GÖNDERMEDEN (InternalGetWindowText). 4.8 (birleştirme, Engin'in
        düzeltmesi): GetWindowText, pencere KENDİ sürecimize aitse (ana pencere, mini ekran, tepsi simgesinin gizli
        penceresi) o pencerenin iş parçacığına WM_GETTEXT gönderip yanıtını bekler; o iş parçacığı o sırada başka bir
        iş parçacığını bekliyorsa program kilitlenir. Pencere listesi okuma döngüsünden, Telegram iş parçacığından ve
        arayüzden çağrılıyor: başlık pencere yöneticisinin kendi kopyasından okunur, kimse beklenmez."""
        buf = ctypes.create_unicode_buffer(512)
        user32.InternalGetWindowText(hwnd, buf, 512)
        return buf.value

    def _class(hwnd):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def list_windows():
        """Görünür üst düzey pencereler: [{hwnd, title, cls, proc, w, h, iconic}]"""
        out = []

        def cb(hwnd, _lp):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                r = wintypes.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(r))
                out.append({"hwnd": int(hwnd), "title": _title(hwnd), "cls": _class(hwnd),
                            "proc": _proc_name(pid.value), "w": r.right - r.left, "h": r.bottom - r.top,
                            "iconic": bool(user32.IsIconic(hwnd))})
            except Exception:
                pass
            return True

        proc = WNDENUMPROC(cb)                    # çöp toplayıcı silmesin diye değişkende tutuluyor
        user32.EnumWindows(proc, 0)
        return out

    def is_window(hwnd):
        return bool(hwnd) and bool(user32.IsWindow(hwnd))

    def is_iconic(hwnd):
        return bool(user32.IsIconic(hwnd))

    def is_foreground(hwnd):
        fg = user32.GetForegroundWindow()
        return bool(fg) and int(fg) == int(hwnd)

    def is_hung(hwnd):
        """Pencere 'yanıt vermiyor' durumunda mı (Windows'un kendi ölçütü). 4.8 (birleştirme): 'oyun dondu' uyarısı."""
        try:
            return bool(hwnd) and bool(user32.IsHungAppWindow(hwnd))
        except Exception:
            return False

    def client_rect(hwnd):
        """(ekrandaki_x, ekrandaki_y, genişlik, yükseklik)"""
        r = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(r)):
            return None
        p = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(p))
        return p.x, p.y, r.right - r.left, r.bottom - r.top

    def frame_origin(hwnd):
        """Pencerenin görünen çerçevesinin sol üstü (WGC görüntüsü buradan başlar)."""
        r = wintypes.RECT()
        if dwmapi and dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return r.left, r.top
        if user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return r.left, r.top
        return None

    def printwindow(hwnd, w, h):
        """Pencerenin istemci alanını, önü kapalı olsa bile BGR olarak döndürür; olmazsa None."""
        if w <= 0 or h <= 0:
            return None
        sdc = user32.GetDC(None)
        if not sdc:
            return None
        mdc = gdi32.CreateCompatibleDC(sdc)
        bmp = gdi32.CreateCompatibleBitmap(sdc, w, h)
        try:
            if not mdc or not bmp:
                return None
            old = gdi32.SelectObject(mdc, bmp)
            ok = user32.PrintWindow(hwnd, mdc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
            gdi32.SelectObject(mdc, old)
            if not ok:
                return None
            bmi = BITMAPINFO()
            bh = bmi.bmiHeader
            bh.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bh.biWidth, bh.biHeight = w, -h        # negatif: satırlar yukarıdan aşağı
            bh.biPlanes, bh.biBitCount, bh.biCompression = 1, 32, 0
            arr = np.empty((h, w, 4), np.uint8)
            got = gdi32.GetDIBits(mdc, bmp, 0, h, arr.ctypes.data_as(ctypes.c_void_p), ctypes.byref(bmi), 0)
            if got != h:
                return None
            return arr[:, :, :3]
        finally:
            if bmp:
                gdi32.DeleteObject(bmp)
            if mdc:
                gdi32.DeleteDC(mdc)
            user32.ReleaseDC(None, sdc)
else:
    def list_windows():
        return []

    def is_window(hwnd):
        return False

    def is_iconic(hwnd):
        return False

    def is_foreground(hwnd):
        return True

    def is_hung(hwnd):
        return False

    def client_rect(hwnd):
        return None

    def frame_origin(hwnd):
        return None

    def printwindow(hwnd, w, h):
        return None


def game_candidates(process_name, title=""):
    """Oyun penceresi adayları, en olası önce: [(hwnd, başlık)].
    Öncelik: ayarlarda seçilen başlık > işlem adı (KnightOnline.exe) > başlıkta 'knight' geçmesi.
    Aynı işlemin birden çok penceresi varsa (ör. boş yardımcı pencereler) başlığında 'knight'
    geçen ve büyük olan önce gelir."""
    target = (process_name or "").lower()
    want = (title or "").strip().lower()
    out = []
    for w in list_windows():
        t = w["title"].lower()
        if want:
            ok = want in t
        elif w["proc"]:
            ok = w["proc"] == target
        else:
            ok = "knight" in t                  # işlem adı okunamıyor (korumalı işlem)
        if not ok:
            continue
        if not w["iconic"] and (w["w"] < 300 or w["h"] < 200):
            continue
        area = 0 if w["iconic"] else w["w"] * w["h"]
        out.append((("knight" in t) * 10 ** 9 + area, w["hwnd"], w["title"]))
    out.sort(key=lambda x: -x[0])
    return [(h, t) for _, h, t in out]


def find_game_window(process_name, title_hint="knight", title=""):
    c = game_candidates(process_name, title)
    return c[0] if c else (None, "")


def looks_blank(frame):
    """Siyah ya da tek renk kare (yakalamanın çalışmadığı durum)."""
    s = frame[::8, ::8]
    return s.size == 0 or float(s.std()) < 3.0


class WGCSource(object):
    """Windows Graphics Capture: pencereden sürekli kare alır, en sonuncusunu saklar."""
    MIN_GAP = 0.15

    def __init__(self, hwnd):
        if _wc is None:
            raise RuntimeError("windows-capture paketi yok")
        self.hwnd = int(hwnd)
        self.frame = None
        self.t = 0.0
        self.t_arr = 0.0              # 4.8: oyundan gelen son karenin zamanı (kopyalanmasa da): 'oyun dondu' ölçüsü
        self.arrivals = 0             # oyunun ürettiği kare sayısı (hız ölçümü)
        self.closed = False
        self.started = time.time()
        self._lock = threading.Lock()
        self._stop = False
        self.control = None
        last = None
        for kw in ({"draw_border": False, "minimum_update_interval": 150}, {"draw_border": False}, {}):
            try:
                cap = _wc.WindowsCapture(cursor_capture=False, window_hwnd=self.hwnd, **kw)
                src = self

                def on_frame_arrived(frame, control):
                    if src._stop:
                        control.stop()
                        return
                    now = time.time()
                    src.arrivals += 1
                    src.t_arr = now
                    if now - src.t < src.MIN_GAP:
                        return
                    buf = np.ascontiguousarray(frame.frame_buffer[:, :, :3])
                    with src._lock:
                        src.frame, src.t = buf, now

                def on_closed():
                    src.closed = True

                cap.event(on_frame_arrived)
                cap.event(on_closed)
                self.control = cap.start_free_threaded()
                self._cap = cap
                return
            except Exception as e:
                last = e
        raise RuntimeError("Windows Graphics Capture başlatılamadı: %r" % (last,))

    def latest(self, max_age=3.0):
        with self._lock:
            if self.frame is None or time.time() - self.t > max_age:
                return None
            return self.frame

    def stop(self):
        self._stop = True
        try:
            if self.control:
                self.control.stop()
        except Exception:
            pass


class Capturer(object):
    """Yakalayıcı. Aynı iş parçacığında oluşturulup kullanılmalı (mss iş parçacığına bağlıdır)."""
    FIND_EVERY = 3.0          # pencere yoksa kaç sn'de bir aransın
    RETRY = 45.0              # başarısız yöntem kaç sn sonra yeniden denensin

    def __init__(self, mode="auto", process="KnightOnline.exe", title=""):
        self.mode = mode if mode in ("auto", "window", "screen") else "auto"
        self.process = process or "KnightOnline.exe"
        self.title_want = title or ""
        self.hwnd, self.title = None, ""
        self.ever_found = False
        self.source = "-"
        self.size = None
        self._last_find = 0.0
        self._pw_fail = 0
        self._pw_off_until = 0.0
        self._wgc = None
        self._wgc_stale = False
        self._rate = None
        self.rates = {}               # oyunun kare hızı: {"onde": fps, "arkada": fps}
        self._wgc_off_until = 0.0
        self._sct = None
        self.diag = {"pencere": "-", "wgc": "denenmedi" if _wc else "paket yok", "printwindow": "denenmedi",
                     "ekran": "-", "son_uyari": ""}

    def close(self):
        self._stop_wgc()
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                pass
            self._sct = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _stop_wgc(self):
        if self._wgc is not None:
            self._wgc.stop()
            self._wgc = None

    def _screen(self):
        if self._sct is None:
            self._sct = new_mss()
        return self._sct

    def locate(self, force=False):
        if self.hwnd and is_window(self.hwnd):
            return self.hwnd
        if self.hwnd:
            self._stop_wgc()
        self.hwnd = None
        now = time.time()
        if not force and now - self._last_find < self.FIND_EVERY:
            return None
        self._last_find = now
        self.hwnd, self.title = find_game_window(self.process, title=self.title_want)
        if self.hwnd:
            self.ever_found = True
            self.diag["pencere"] = "%s (hwnd %s)" % (self.title or "(başlıksız)", self.hwnd)
        else:
            self.diag["pencere"] = "bulunamadı (%s)" % (self.title_want or self.process)
        return self.hwnd

    def window_lost(self):
        """Oyun penceresi bu oturumda görüldü ama artık yok (oyun kapanmış olabilir)."""
        return self.ever_found and self.hwnd is None

    def frame_age(self):
        """Oyunun ürettiği son yeni karenin yaşı (sn); pencereden (WGC) okunmuyorsa ya da henüz kare gelmediyse None."""
        if self._wgc is None or not self._wgc.t_arr:
            return None
        return time.time() - self._wgc.t_arr

    def client_rect(self):
        return client_rect(self.hwnd) if self.hwnd else None

    def _fail(self, warn):
        self.source = "-"
        self.diag["son_uyari"] = warn
        return None, warn

    def _from_wgc(self, hw, rc, wait):
        now = time.time()
        if _wc is None or now < self._wgc_off_until:
            return None
        if self._wgc is None or self._wgc.hwnd != int(hw) or self._wgc.closed:
            self._stop_wgc()
            try:
                self._wgc = WGCSource(hw)
            except Exception as e:
                self.diag["wgc"] = "başlatılamadı: %s" % str(e)[:90]
                self._wgc_off_until = now + self.RETRY
                return None
        end = time.time() + wait
        fr = self._wgc.latest()
        while fr is None and time.time() < end:
            time.sleep(0.05)
            fr = self._wgc.latest()
        self._measure_rate(hw)
        if fr is None:
            if self._wgc.frame is not None:
                # WGC çalışıyor ama oyun yeni kare çizmiyor (genelde başka pencerenin arkasında kalınca).
                # Kapatma: oyun yeniden çizmeye başlayınca hemen okumaya devam edilir.
                self.diag["wgc"] = "çalışıyor (oyun şu an yeni kare çizmiyor)"
                self._wgc_stale = True
                return None
            if time.time() - self._wgc.started > 5:
                self.diag["wgc"] = "kare gelmiyor"
                self._stop_wgc()
                self._wgc_off_until = time.time() + self.RETRY
            return None
        self._wgc_stale = False
        x, y, w, h = rc
        if fr.shape[1] != w or fr.shape[0] != h:          # pencere çerçevesi varsa istemci alanını kes
            fo = frame_origin(hw)
            ox, oy = (x - fo[0], y - fo[1]) if fo else (0, 0)
            ox, oy = max(0, ox), max(0, oy)
            fr = fr[oy:oy + h, ox:ox + w]
        if looks_blank(fr):
            self.diag["wgc"] = "siyah görüntü"
            return None
        self.diag["wgc"] = "çalışıyor"
        return fr

    def _measure_rate(self, hw):
        """Oyunun saniyede ürettiği kare: önde / arkada ayrı ayrı (durum dosyasına yazılır)."""
        now = time.time()
        st = self._rate
        if st is None or st[2] is not self._wgc:
            self._rate = (now, self._wgc.arrivals, self._wgc)
            return
        if now - st[0] >= 3.0:
            fps = (self._wgc.arrivals - st[1]) / (now - st[0])
            key = "onde" if is_foreground(hw) else "arkada"
            self.rates[key] = round(fps, 1)
            self._rate = (now, self._wgc.arrivals, self._wgc)

    def grab(self, wait=0.0):
        """(kare, uyarı). Kare None ise uyarı nedenini söyler; o turda hiçbir şey işlenmemeli."""
        hw = self.locate()
        if hw is None:
            if self.mode == "window" or self.window_lost():
                return self._fail("Oyun penceresi bulunamadı (%s)" % (self.title_want or self.process))
            sct = self._screen()                       # pencere hiç bulunamadı: tüm birincil ekran
            fr = np.array(sct.grab(sct.monitors[1]))[:, :, :3]
            self.source = "ekran"
            self.diag["ekran"] = "tüm ekran (oyun penceresi bulunamadı)"
            self.size = (fr.shape[1], fr.shape[0])
            return fr, None
        if is_iconic(hw):
            return self._fail("Oyun penceresi küçültülmüş (simge durumunda) — okunamıyor")
        rc = client_rect(hw)
        if not rc or rc[2] <= 0 or rc[3] <= 0:
            return self._fail("Oyun penceresinin boyutu okunamadı")
        x, y, w, h = rc
        self.size = (w, h)
        if self.mode != "screen":
            fr = self._from_wgc(hw, rc, wait)
            if fr is not None:
                self.source = "pencere"
                return fr, None
            if self._wgc_stale and self._wgc is not None and not is_foreground(hw):
                return self._fail("Oyun arkada ve yeni görüntü çizmiyor — oyun yeniden çizince okuma kendiliğinden sürer")
            now = time.time()
            if now >= self._pw_off_until:
                fr = printwindow(hw, w, h)
                if fr is not None and not looks_blank(fr):
                    self._pw_fail = 0
                    self.diag["printwindow"] = "çalışıyor"
                    self.source = "pencere"
                    return fr, None
                self.diag["printwindow"] = "başarısız" if fr is None else "siyah görüntü"
                self._pw_fail += 1
                if self._pw_fail >= 3:
                    self._pw_off_until = now + self.RETRY
                    self._pw_fail = 0
            if self.mode == "window":
                return self._fail("Oyun penceresinden okunamadı (WGC: %s, PrintWindow: %s)"
                                  % (self.diag["wgc"], self.diag["printwindow"]))
        if not is_foreground(hw):
            # ekrandan okuyorken oyun önde değilse başka pencereyi okuruz: hiç okuma, alarm da verme
            self.diag["ekran"] = "oyun önde değil, beklendi"
            return self._fail("Oyun önde değil ve pencereden okunamıyor — okuma bekletildi (oyunu öne al)")
        sct = self._screen()
        fr = np.array(sct.grab({"left": x, "top": y, "width": w, "height": h}))[:, :, :3]
        self.source = "ekran"
        self.diag["ekran"] = "kullanılıyor"
        return fr, None

    def report(self):
        """Test Et / teşhis dosyası için okunabilir özet."""
        lines = ["Seçilen pencere : %s" % self.diag["pencere"],
                 "WGC (önerilen)  : %s" % self.diag["wgc"],
                 "PrintWindow     : %s" % self.diag["printwindow"],
                 "Ekran           : %s" % self.diag["ekran"],
                 "Kullanılan      : %s" % {"pencere": "oyun penceresinden", "ekran": "ekrandan"}.get(self.source, "-")]
        if self.rates:
            lines.append("Oyunun kare hızı: %s" % ", ".join("%s %.1f/sn" % (k, v) for k, v in self.rates.items()))
        if self.diag["son_uyari"]:
            lines.append("Son uyarı       : %s" % self.diag["son_uyari"])
        try:
            ws = [w for w in list_windows() if w["w"] * w["h"] > 0 or w["iconic"]]
            ko = [w for w in ws if (w["proc"] == self.process.lower()) or "knight" in w["title"].lower()]
            lines.append("Oyun işleminin pencereleri:")
            for w in ko or []:
                lines.append("   - '%s' sınıf=%s işlem=%s %dx%d%s" % (w["title"], w["cls"], w["proc"] or "okunamadı",
                                                                   w["w"], w["h"], " (küçültülmüş)" if w["iconic"] else ""))
            if not ko:
                lines.append("   (yok — işlem adı okunamıyor olabilir; Ayarlar'dan pencereyi elle seç)")
        except Exception as e:
            lines.append("Pencere listesi alınamadı: %r" % (e,))
        return "\n".join(lines)


def to_client_space(cfg, cap):
    """Eski sürümün ekran koordinatlı bölgelerini oyun penceresine göre koordinata çevirir.
    Böylece oyun penceresi taşınsa da bölgeler doğru kalır. Çevrildiyse True."""
    if cfg.get("regions_space") == "client":
        return False
    if not cap.locate(force=True):
        return False
    rc = cap.client_rect()
    if not rc:
        return False
    ox, oy = rc[0], rc[1]
    cfg["regions"] = {k: [b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy] for k, b in cfg["regions"].items()}
    cfg["regions_space"] = "client"
    return True
