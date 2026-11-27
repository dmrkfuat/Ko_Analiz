# -*- coding: utf-8 -*-
"""KO Takip - Knight Online ekran takip uygulaması.
Sadece ekrana bakar (OCR); oyuna dokunmaz, telefon araması yapmaz."""
import os, sys, json, time, threading, queue, datetime, traceback, re, collections, subprocess

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
CFG_PATH = os.path.join(APP_DIR, "ko_takip.json")
REPORT_DIR = os.path.join(APP_DIR, "Raporlar")
SHOT_DIR = os.path.join(REPORT_DIR, "Goruntuler")
ERR_LOG = os.path.join(APP_DIR, "hata_kaydi.txt")
ITEMS_PATH = os.path.join(APP_DIR, "esyalar.json")
HISTORY_PATH = os.path.join(APP_DIR, "gecmis.json")
STATUS_PATH = os.path.join(APP_DIR, "durum.json")
RESUME_PATH = os.path.join(APP_DIR, "devam.json")      # 4.8: güncellemede süren takip (yeni sürüm kaldığı yerden sürdürür)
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


import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, simpledialog

try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)   # ekran ölçeklendirmesinde gerçek piksel koordinatları
except Exception:
    pass

try:
    import numpy as np
    import cv2
    from PIL import Image, ImageTk
    import core
    import capture
    import tracker
    import detectors                     # 4.8: mesaj kutusu bölgesi düzeltmesi
    import itemdb
    import tray as traymod
    import ui
    import ko_telegram as tgmod
    import ko_fiyat_pr
    import ko_piyasa
    import analiz
    import mini                          # 4.8: mini bilgi ekranı
except Exception:                                    # pragma: no cover - kurulum eksikse
    _tb = traceback.format_exc()
    log_error("başlangıç", _tb)
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror("KO Takip", "Gerekli paketler yüklenemedi:\n\n%s\n\nKur_ve_Baslat.bat'ı tekrar çalıştır."
                         % _tb.strip().splitlines()[-1])
    sys.exit(1)

REGION_HELP = {
    "log": "Sistem/loot mesajları kutusu (sağ alttaki yazı kutusu)",
    "board": "Party War Board'daki oyuncu satırları (başlık hariç)",
    "alert": "Ekran ortası (Disconnect / ölüm kutusunun çıkacağı alan)",
    "hud": "Sol üstteki karakter adı satırı (Lv70 Ad)",
    "chat": "Sohbet kutusunun yazı alanı (soldaki isim listesi hariç) — Genie mesajları",
    "party_hp": "Sağdaki parti paneli: can barları + adlar (8 kişiye yetecek kadar uzun çiz)",
    "inventory": "Envanter penceresindeki ana slot ızgarası (7×4): envanteri açıp slotların dış kenarından çiz",
    "gold": "Envanterdeki altın miktarı (ör. 3.703.472): sadece rakamı kapsayan dar bir kutu çiz",
    "self_hp": "Sol üstteki KENDİ can ve mana barların (1690/2373 ve 1186/2804 yazan iki bar)",
    "weight": "Envanterdeki ağırlık yazısı (Weight 1106.1/1850.0)",
    "nearby": "Sol alttaki 'Location' listesi (etraftaki oyuncular): soldaki renkli noktalar + adlar, en alttaki satıra kadar",
    "pos": "Sol üstteki konum satırı (El Morad 406, 1685): slot algılama için",
}
REGION_STEPS = [(k, "%d/%d  %s" % (i + 1, len(REGION_HELP), REGION_HELP[k])) for i, k in enumerate(core.REGION_NAMES)]

BG, FG, PANEL, MUTED, DIM = ui.BG, ui.FG, ui.PANEL, ui.MUTED, ui.DIM
GOOD, BAD, WARN, GOLD, GREEN, AMBER = ui.GREEN, ui.RED, ui.AMBER, ui.GOLD, ui.GREEN, ui.AMBER
BLUE, PURPLE = ui.BLUE, ui.PURPLE
EVENT_COLORS = {"alarm": "#ff6b6b", "drop": "#8fa3b8", "warn": WARN, "info": FG, "valuable": GOLD}
MAX_EVENTS = 500
CAPTURE_MODES = [("auto", "Otomatik (önce oyun penceresi)"), ("window", "Sadece oyun penceresi"), ("screen", "Sadece ekran")]
KIND_LABELS = [("normal", "Normal"), ("valuable", "Değerli"), ("junk", "Değersiz (listede gösterme)")]


def grab_game(cfg, diag=False):
    """Tek kare: (kare, uyarı, kaynak, pencere_bulundu_mu[, teşhis]). Ana iş parçacığında kullanılır."""
    with capture.Capturer(cfg.get("capture"), cfg.get("game_process"), cfg.get("game_title")) as cap:
        if capture.to_client_space(cfg, cap):
            save_cfg_file(cfg)
        fr, warn = cap.grab(wait=2.0)
        res = ((None if fr is None else fr.copy()), warn, cap.source, cap.hwnd is not None)
        if diag:
            rep = cap.report()
            write_capture_diag(rep)
            return res + (rep,)
        return res


def write_capture_diag(text):
    """Yakalama teşhisi: hangi pencere bulundu, hangi yöntem çalıştı (Claude da okuyabilir)."""
    try:
        with open(CAPTURE_DIAG_PATH, "w", encoding="utf-8") as f:
            f.write("KO Takip v%s · %s\n%s\n" % (core.VERSION, datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S"), text))
    except Exception:
        pass


def _proc_exe(pid):
    """4.8: bir sürecin exe yolu (Windows); bulunamazsa None."""
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return buf.value
        finally:
            k.CloseHandle(h)
    except Exception:
        pass
    return None


def _ago_txt(sec):
    """4.8: Drop'lar kapalı satır özeti: '40 sn' / '3 dk' / '1 sa 5 dk'."""
    sec = int(max(0, sec))
    if sec < 60:
        return "%d sn" % sec
    if sec < 3600:
        return "%d dk" % (sec // 60)
    return "%d sa %d dk" % (sec // 3600, sec % 3600 // 60)


def save_cfg_file(cfg):
    try:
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
            cmd = 'start "" "%s" "%s" --tepside' % (pyw if os.path.exists(pyw) else sys.executable,
                                                    os.path.abspath(__file__))
        with open(path, "w", encoding="mbcs" if os.name == "nt" else "utf-8") as f:
            f.write('@echo off\r\ncd /d "%s"\r\n%s\r\n' % (APP_DIR, cmd))
        return True
    except Exception:
        log_error("otomatik başlatma", traceback.format_exc())
        return False


# ======================================================================= işçi
class Worker(threading.Thread):
    """Oyun görüntüsünü alıp bölgeleri işleyen arka plan iş parçacığı.
    Tek bir karede hata olursa takip durmaz; hata kaydedilir ve devam edilir."""
    LOST_ALARM_SEC = 10

    def __init__(self, cfg, q, db):
        super().__init__(daemon=True)
        self.cfg, self.q = cfg, q
        self.stop_ev = threading.Event()
        self.tracker = tracker.Tracker(cfg, lambda k, t, l="info", i=None: q.put((k, t, l, i)), db)
        self.errors = 0
        self._consec = 0
        self.last_tick = time.time()
        self.cap = None
        self.last_frame = None
        self._side_frame = None
        self._side = None
        self._cut_n, self._cut_t, self._cut_warned = 0, 0.0, 0.0      # 4.8: mesaj kutusu bölgesi kesiyor mu

    # 4.6.8: yavaş (OCR'lı) işler ayrı iş parçacığında: log kutusu her karede okunsun. Eskiden hepsi aynı döngüdeydi;
    # altın / uyarı / parti tablosu / can / ağırlık aynı tura denk gelince log 2-5 sn okunmuyor, savaşta kutu akıp
    # gidiyor ve coin / drop satırları kaçıyordu. (ad, kaç saniyede bir, açan ayar)
    SIDE_JOBS = (("board", 1.3, None), ("gold", 2.0, "gold_enabled"), ("alert", 2.0, None),
                 ("self_hp", 2.0, "self_enabled"), ("nearby", 2.0, "stranger_enabled"), ("weight", 4.0, "weight_enabled"),
                 ("pos", 5.0, "spot_auto"), ("pots", 6.7, "pots_enabled"), ("hud", 10.0, None))

    LOG_CUT_FRAMES = 6          # 4.8: art arda bu kadar karede satırlar sol kenara değerse bölge kesiyor sayılır

    def _log_cut_check(self, frame):
        """4.8: oyunda mesaj kutusu genişleyince / kayınca okuma bölgesi satırların başını keser: 'Picked up X Coins'
        tanınmaz (coin / mob durur), kesik adlar ('rcher', 'herif') partiye yeni üye diye eklenir. 23.11 gecesi böyle
        oldu. Yazının gerçek sol kenarı bulunabiliyorsa bölge kendiliğinden düzeltilir; bulunamazsa uyarılır."""
        tr = self.tracker
        if tr.log_reader.stats.get("left_cut", 0) < 0.5:
            self._cut_n = 0
            return
        self._cut_n += 1
        now = time.time()
        if self._cut_n < self.LOG_CUT_FRAMES or now - self._cut_t < 30:
            return
        self._cut_t = now
        box = list(self.cfg["regions"].get("log") or [])
        nx = detectors.find_text_left(frame, box) if len(box) == 4 else None
        if nx is not None:
            old = box[0]
            box[0] = nx
            self.cfg["regions"]["log"] = box
            tr.log_reader.reset()
            tr.regions_dirty = True
            self._cut_n = 0
            tr.log("okuma", "Mesaj kutusu genişlemiş / kaymış: okuma bölgesi kendiliğinden düzeltildi (sol kenar %d → %d)"
                   % (old, nx), "notice")
        elif now - self._cut_warned > 1800:
            self._cut_warned = now
            tr.log("okuma", "MESAJ KUTUSU BÖLGESİ SATIRLARIN BAŞINI KESİYOR — coin ve oyuncu adları eksik okunuyor. "
                            "'Bölgeleri Ayarla'dan mesaj kutusunu yeniden çiz.", "alarm")

    def _crop(self, frame, k):
        H, W = frame.shape[:2]
        box = core.clamp_box(self.cfg["regions"].get(k), W, H, min_h=6)
        if box is None:
            if k not in ("gold", "weight", "self_hp", "nearby", "pos"):
                self.tracker.dbg["warn"] = "'%s' bölgesi oyun görüntüsünün dışında" % core.REGION_NAMES.get(k, k)
            return None
        x0, y0, x1, y1 = box
        return np.ascontiguousarray(frame[y0:y1, x0:x1])

    def _side_loop(self):
        """Yavaş işler: en son kareyle, her biri kendi aralığında (en çok gecikmiş olan önce), sırayla."""
        tr = self.tracker
        fns = {"board": tr.process_board, "gold": tr.process_gold, "alert": tr.process_alert, "self_hp": tr.process_self,
               "nearby": tr.process_nearby, "weight": tr.process_weight, "pos": tr.process_pos, "pots": tr.process_pots,
               "hud": tr.read_main_name}
        last = {}
        while not self.stop_ev.is_set():
            fr = self._side_frame
            if fr is None or tr.paused:
                self.stop_ev.wait(0.2)
                continue
            now = time.time()
            due = [j for j in self.SIDE_JOBS if (j[2] is None or self.cfg.get(j[2])) and now - last.get(j[0], 0) >= j[1]]
            if not due:
                self.stop_ev.wait(0.05)
                continue
            name = max(due, key=lambda j: (now - last.get(j[0], 0)) / j[1])[0]
            last[name] = now
            img = fr if name == "pots" else self._crop(fr, name)
            if img is None:
                continue
            try:
                fns[name](img)
            except Exception:
                self._err(name, traceback.format_exc())

    def run(self):
        try:
            cap = capture.Capturer(self.cfg.get("capture"), self.cfg.get("game_process"), self.cfg.get("game_title"))
        except Exception:
            self.q.put(("fatal", "Görüntü yakalama başlatılamadı: " + traceback.format_exc().strip().splitlines()[-1], "alarm"))
            return
        self.cap = cap
        period = 1.0 / max(1, int(self.cfg.get("fps", 3)))
        tick = 0
        tr = self.tracker
        lost_since = None
        diag_written = False
        self._side = threading.Thread(target=self._side_loop, daemon=True)
        self._side.start()
        with cap:
            while not self.stop_ev.is_set():
                if tr.paused:                                   # duraklatıldı: hiçbir şey okunmaz
                    tr.dbg.update(stage="duraklatıldı")
                    self.last_tick = time.time()
                    if tick % 10 == 0 and self.cfg.get("status_file", True):
                        try:
                            tracker.write_status(STATUS_PATH, tr.status_dict(True))
                        except Exception:
                            pass
                    tick += 1
                    self.stop_ev.wait(0.5)
                    continue
                t0 = time.time()
                had_err = False
                frame = None
                try:
                    frame, warn = cap.grab()
                    tr.dbg["source"] = cap.source
                    tr.dbg["capture"] = "WGC: %s · PrintWindow: %s" % (cap.diag["wgc"], cap.diag["printwindow"])
                    tr.dbg["fps_game"] = dict(cap.rates)
                    if not diag_written and (tick >= 10 or frame is not None and tick >= 3):
                        diag_written = True
                        write_capture_diag(cap.report())
                    if cap.window_lost():
                        lost_since = lost_since or time.time()
                        if time.time() - lost_since >= self.LOST_ALARM_SEC:
                            tr.set_game_lost(True)
                    else:
                        lost_since = None
                        tr.set_game_lost(False)
                    if frame is None:
                        tr.dbg["warn"] = warn or "Görüntü alınamadı"
                    else:
                        tr.dbg["warn"] = ""
                        self.last_frame = frame
                        self._side_frame = frame                     # 4.6.8: yavaş işler bu kareyi kendi sırasıyla okur
                        jobs = [("log", tr.process_log)]
                        if tick % 2 == 0 and (self.cfg.get("genie_enabled") or self.cfg.get("save_lines")):
                            jobs.append(("chat", tr.process_chat))
                        if tick % 6 == 3 and self.cfg.get("inv_enabled"):
                            jobs.append(("inventory", tr.process_inventory))     # hızlı (renk sayımı)
                        for name, fn in jobs:
                            if self.stop_ev.is_set():
                                break
                            img = self._crop(frame, name)
                            if img is None:
                                continue
                            tr.dbg["stage"] = name
                            try:
                                fn(img)
                            except Exception:
                                had_err = True
                                self._err(name, traceback.format_exc())
                    if frame is not None:
                        try:
                            self._log_cut_check(frame)
                        except Exception:
                            self._err("mesaj kutusu bölgesi", traceback.format_exc())
                    tr.check_timers()
                    for idx in tr.take_shot_requests():          # olay anının ekran görüntüsü
                        if frame is not None:
                            tr.save_shot(idx, frame)
                    if tick % 15 == 0 and self.cfg.get("status_file", True):
                        tracker.write_status(STATUS_PATH, tr.status_dict(True))
                except Exception:
                    had_err = True
                    self._err("görüntü yakalama", traceback.format_exc())
                    self.stop_ev.wait(1.0)
                self._consec = self._consec + 1 if had_err else 0
                if self._consec >= 200:
                    self.q.put(("fatal", "Takip art arda hata verdiği için durdu (ayrıntı: hata_kaydi.txt)", "alarm"))
                    return
                tick += 1
                dt = time.time() - t0
                tr.dbg.update(stage="bekle", ticks=tick, ms=int(dt * 1000), errors=self.errors)
                self.last_tick = time.time()
                wait = period - dt if frame is not None else 1.0
                if wait > 0:
                    self.stop_ev.wait(wait)
        if self._side is not None:
            self._side.join(timeout=5)

    def _err(self, where, tb):
        self.errors += 1
        log_error(where, tb)
        if self.errors in (1, 5, 20) or self.errors % 100 == 0:
            self.q.put(("error", "%s: %s (toplam %d hata)" % (where, tb.strip().splitlines()[-1], self.errors), "warn"))

    def stop(self):
        self.stop_ev.set()


# ===================================================================== arayüz
class App(tk.Tk):
    POLL_MS = 400

    def __init__(self, start_hidden=False, resume=False, updated=False):
        super().__init__()
        ui.init_fonts(self)
        self.title("KO Takip v%s" % core.VERSION)
        self.geometry("1320x880")
        self.minsize(1080, 720)
        self.configure(bg=BG)
        try:
            self._icon = ImageTk.PhotoImage(traymod.make_icon_image(64))
            self.iconphoto(True, self._icon)
        except Exception:
            pass
        self.cfg = core.load_config(CFG_PATH)
        self.itemdb = tracker.default_itemdb(ITEMS_PATH)
        self.history = itemdb.History(HISTORY_PATH)
        self.q = queue.Queue()
        self.worker = None
        self.started_at = None
        self.last_snap = None
        self.muted = not self.cfg.get("alarm_sound", True)
        self.alarm = None              # {"time", "text", "kind", "acked"}
        self.last_beep = 0.0
        self._flash = False
        self.last_version = -1
        self.last_autosave = 0.0
        self._running_text = None
        self._item_sel = None
        self._sched = {}
        self.tray = None
        self._tg_err = ""
        self.tg = tgmod.Telegram(self.cfg, status_fn=self._tg_status, shot_fn=self._tg_shot,
                                 log_fn=lambda t: self.q.put(("ui", lambda: self._tg_error(t), None)),
                                 cmd_fn=self._tg_command)
        self._sum_base = None          # 4.2: Telegram özeti için son özetteki değerler
        self._min_t = time.time() - 50     # 4.6: dakikalık işler (açılıştan ~10 sn sonra ilk kez)
        self._dry_cache, self._dry_note = None, None
        self.market = ko_piyasa.Market(MARKET_PATH)          # 4.6.4
        self._market_force = True                            # 4.7.3: açılışta güncel pazar verisi (6 sa beklemeden)
        self._market_apply_until = 0                         # bu ana kadar gelen veri süren takibe de uygulanır
        self.lbl_market = None
        self.mini = None                 # 4.8: mini bilgi ekranı (açıkken MiniOverlay: solda saydam yazılar)
        self._game_win = (None, 0.0)     # 4.8: takip yokken bulunan oyun penceresi (hwnd, aranma zamanı)
        self._remind = {}              # 4.2: süren kritik uyarı -> (ilk, son hatırlatma, kaçıncı)
        self._held_party = []          # 4.8: bekletilen parti değişimi bildirimleri [(zaman, metin)]
        self._build()
        self.attributes("-topmost", bool(self.cfg.get("topmost")))
        self._setup_tray()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.report_callback_exception = self._tk_error
        self.bind("<Unmap>", self._on_unmap)
        self.after(self.POLL_MS, self._poll)
        self.after(1000, self._tick1s)
        self.after(3000, self._check_update)
        self.after(4000, self._sync_items)
        self._upd_release = None                 # 4.8: depodaki yeni sürüm (etiket, indirme adresi, boyut)
        self._upd_busy = False
        self.after(2000, self._check_staged)
        if self.cfg.get("mini_open"):
            self.after(600, lambda: self.toggle_mini(True, save=False))     # 4.8: son kapanışta açıktıysa
        # 4.8: güncellemede takip sürüyorduysa (--devam) ilk Başlat'ta önceki sürümün bitirdiği takip sürdürülür
        self._after_update = bool(updated and resume)
        if updated:
            self.add_event("Güncellendi: KO Takip v%s" % core.VERSION, "info")
            self.set_banner("Güncellendi: KO Takip v%s%s" % (
                core.VERSION, " — takip birazdan kaldığı yerden devam ediyor" if resume else ""))
        if resume:
            self.after(5000, self._resume_after_update)
        if start_hidden:
            self.after(500, self.hide_to_tray if self.tray else self.iconify)

    # --------------------------------------------------------- yardımcılar
    def _btn(self, parent, text, cmd, bg=None, fg=None, bold=False):
        kind = {"#2f9e5a": "green", "#b8433b": "red", "#2f6fed": "blue", "#c08a1e": "amber"}.get(bg, "ghost")
        return ui.Btn(parent, text, cmd, kind=kind, big=bold)

    def _label(self, parent, text, fg=FG, bg=None, **kw):
        kw.setdefault("font", ui.font(10))
        return tk.Label(parent, text=text, bg=bg or parent.cget("bg"), fg=fg, **kw)

    def _check(self, parent, text, var):
        """Eski onay kutusu yerine: anahtar + metin."""
        f = tk.Frame(parent, bg=parent.cget("bg"))
        ui.Switch(f, var).pack(side="left")
        tk.Label(f, text=text, bg=parent.cget("bg"), fg=FG, font=ui.font(10)).pack(side="left", padx=8)
        return f

    def _entry(self, parent, var, width=16):
        return tk.Entry(parent, textvariable=var, width=width, bg=ui.PANEL2, fg=FG, insertbackground=FG, font=ui.font(10),
                        relief="flat", highlightthickness=1, highlightbackground=ui.LINE, highlightcolor=ui.GREEN)

    def _spin(self, parent, var, lo, hi, width=5):
        return tk.Spinbox(parent, from_=lo, to=hi, width=width, textvariable=var, bg=ui.PANEL2, fg=FG, font=ui.font(10, num=True),
                          buttonbackground=ui.LINE, relief="flat", insertbackground=FG, highlightthickness=1,
                          highlightbackground=ui.LINE, justify="center")

    def _tree(self, parent, cols, heads, widths, height=8, stretch_col=None):
        f = tk.Frame(parent, bg=PANEL)
        tree_col = cols[0] == "#0"
        t = ttk.Treeview(f, columns=cols[1:] if tree_col else cols, show="tree headings" if tree_col else "headings",
                         height=height)
        for c, h, w in zip(cols, heads, widths):
            t.heading(c, text=h.upper(), anchor="w")
            t.column(c, width=w, minwidth=40, anchor="w", stretch=(c == stretch_col))
        sb = ttk.Scrollbar(f, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.tag_configure("odd", background="#181d25")
        return f, t

    # ------------------------------------------------------------- arayüz
    def _build(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=30,
                     borderwidth=0, font=ui.font(10), bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Treeview.Heading", background=ui.BAR, foreground=MUTED, font=ui.font(9, "bold"),
                     borderwidth=0, relief="flat", padding=(6, 8))
        st.map("Treeview.Heading", background=[("active", ui.PANEL2)])
        st.map("Treeview", background=[("selected", "#1f3b63")], foreground=[("selected", "white")])
        for sty in ("TScrollbar", "Vertical.TScrollbar"):
            st.configure(sty, background=ui.PANEL2, troughcolor=PANEL, arrowcolor=MUTED, borderwidth=0, gripcount=0,
                         bordercolor=PANEL, lightcolor=ui.PANEL2, darkcolor=ui.PANEL2, arrowsize=12)
            st.map(sty, background=[("active", ui.LINE)])
        st.configure("TCombobox", fieldbackground=ui.PANEL2, background=ui.PANEL2, foreground=FG, arrowcolor=FG,
                     borderwidth=0, padding=5, bordercolor=ui.LINE, lightcolor=ui.PANEL2, darkcolor=ui.PANEL2,
                     insertcolor=FG, selectbackground=ui.PANEL2, selectforeground=FG)
        st.map("TCombobox", fieldbackground=[("readonly", ui.PANEL2)], foreground=[("readonly", FG)])
        self.option_add("*TCombobox*Listbox.background", ui.PANEL2)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", "#1f3b63")

        # --- başlık
        head = tk.Frame(self, bg=ui.BAR)
        head.pack(fill="x")
        try:
            self._logo = ImageTk.PhotoImage(traymod.make_icon_image(30))
            tk.Label(head, image=self._logo, bg=ui.BAR).pack(side="left", padx=(16, 8), pady=10)
        except Exception:
            pass
        tk.Label(head, text="KO Takip", bg=ui.BAR, fg=GREEN, font=ui.font(15, "bold")).pack(side="left")
        tk.Label(head, text="v%s" % core.VERSION, bg=ui.BAR, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(6, 12), pady=(4, 0))
        self.pill = tk.Label(head, text="● HAZIR", bg="#2a2112", fg=AMBER, font=ui.font(9, "bold"), padx=10, pady=3)
        self.pill.pack(side="left")
        self.lbl_update = tk.Label(head, text="", bg=ui.BAR, fg=ui.GOLD, font=ui.font(10, "bold"), cursor="hand2")
        self.lbl_update.pack(side="left", padx=12)
        self.lbl_update.bind("<Button-1>", lambda e: self._update_click())
        self.var_top = tk.BooleanVar(value=bool(self.cfg.get("topmost")))
        tf = tk.Frame(head, bg=ui.BAR)
        tf.pack(side="right", padx=16)
        tk.Label(tf, text="Üstte tut", bg=ui.BAR, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(0, 8))
        ui.Switch(tf, self.var_top).pack(side="left")
        self.var_top.trace_add("write", lambda *a: self.toggle_topmost())
        self.btn_mini = ui.Btn(head, "▭  Mini ekran", self.toggle_mini)          # 4.8
        self.btn_mini.pack(side="right", padx=(8, 0))
        self.btn_mini.bind("<Button-3>", self._mini_menu)                       # yer / yazı boyutu
        sf = tk.Frame(head, bg=ui.BAR)
        sf.pack(side="right", padx=8)
        tk.Label(sf, text="Spot", bg=ui.BAR, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(0, 8))
        if self.cfg.get("spot_auto", True):
            # 4.8: otomatik slotta Spot kutusu önceki oturumun son slotuyla ('Wraith') açılmasın: boş başlar,
            # takip başlayıp slot algılanınca dolar
            self.cfg["spot"] = ""
        self.var_spot = tk.StringVar(value=self.cfg.get("spot", ""))
        self.cmb_spot = ttk.Combobox(sf, textvariable=self.var_spot, width=26, values=self._spot_values())
        self.cmb_spot.pack(side="left")
        self._spot_ph = False
        self.cmb_spot.bind("<FocusIn>", lambda e: self._spot_placeholder(False))
        self.cmb_spot.bind("<FocusOut>", lambda e: (self._spot_commit(), self._spot_placeholder(True)))
        self.cmb_spot.bind("<Return>", lambda e: self.focus_set())
        self.cmb_spot.bind("<<ComboboxSelected>>", lambda e: (self._spot_commit(), self.focus_set()))
        self._spot_placeholder(True)

        # --- kontrol çubuğu
        ctl = tk.Frame(self, bg=BG)
        ctl.pack(fill="x", padx=16, pady=(14, 6))
        self.btn_start = ui.Btn(ctl, "▶  BAŞLAT", self.start, kind="green", big=True)
        self.btn_pause = ui.Btn(ctl, "❚❚  Duraklat", self.toggle_pause, kind="amber", big=True)
        self.btn_stop = ui.Btn(ctl, "■  Durdur ve Rapor", lambda: self.stop(ask=True), kind="red", big=True)
        self.btn_tur = ui.Btn(ctl, "↺  Yeni tur", self._new_tur, kind="blue", big=True)       # 4.7
        self.btn_tur_undo = ui.Btn(ctl, "↶  Turu geri al", self._undo_tur, kind="ghost", big=True)
        self.btn_start.pack(side="left", padx=(0, 8))
        self.btn_pause.pack(side="left", padx=(0, 8))
        self.btn_stop.pack(side="left", padx=(0, 8))
        self.btn_tur.pack(side="left")
        self.btn_stop.config(state="disabled")
        self.btn_pause.config(state="disabled")
        self.btn_tur.config(state="disabled")
        self._tur_undo_shown = False
        tk.Frame(ctl, bg=ui.LINE, width=1).pack(side="left", fill="y", padx=18)
        tf = tk.Frame(ctl, bg=BG)
        tf.pack(side="left")
        tk.Label(tf, text="OTURUM SÜRESİ", bg=BG, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.lbl_clock = tk.Label(tf, text="00:00:00", bg=BG, fg=FG, font=ui.font(24, "bold", num=True))
        self.lbl_clock.pack(anchor="w")
        self.btn_mute = ui.Btn(ctl, "", self.toggle_mute)
        self.btn_test = ui.Btn(ctl, "▣  Test Et", self.run_test)
        self.btn_cal = ui.Btn(ctl, "⛶  Bölgeleri Ayarla", self.calibrate)
        for b in (self.btn_mute, self.btn_test, self.btn_cal):
            b.pack(side="right", padx=(8, 0))
        self._mute_label()

        self.banner = tk.Label(self, text="Hazır.  Bölgeleri Ayarla  →  Test Et  →  Başlat", bg=PANEL, fg=FG,
                               font=ui.font(10), pady=8, wraplength=1200, justify="center", cursor="hand2")
        self.banner.pack(fill="x", padx=16, pady=(4, 8))
        self.banner.bind("<Button-1>", lambda e: self.ack_alarm())
        self.bind("<Configure>", lambda e: e.widget is self and self.banner.config(wraplength=max(400, e.width - 60)))

        # --- alt durum çubuğu
        foot = tk.Frame(self, bg=ui.BAR)
        foot.pack(side="bottom", fill="x")
        self.foot_dot = tk.Label(foot, text="●", bg=ui.BAR, fg=DIM, font=ui.font(9))
        self.foot_dot.pack(side="left", padx=(16, 6), pady=6)
        self.lbl_dbg = tk.Label(foot, text="Hazır: Bölgeleri Ayarla → Test Et → Başlat", bg=ui.BAR, fg=MUTED,
                                font=ui.font(9), anchor="w", justify="left")
        self.lbl_dbg.pack(side="left", fill="x", expand=True)
        tk.Label(foot, text="KO Takip v%s" % core.VERSION, bg=ui.BAR, fg=GREEN, font=ui.font(9, "bold")).pack(side="right", padx=16)

        # --- sekmeler
        self._wheel = {}
        self.nb = ui.TabView(self, right_text="Sadece ekrana bakar · oyuna dokunmaz")
        self.nb.pack(fill="both", expand=True, pady=(4, 0))
        self._build_home()                 # 4.8: kartlar + canlı olaylar; diğer sekmeler tam ekran açılır
        self._build_drops()
        self._build_items()
        self._build_history()
        self._build_analysis()
        self._build_settings()

    # --- spot seçimi
    SPOT_PH = "Spot adı yaz veya seç…"

    def _spot_values(self):
        if self.cfg.get("spot_auto", True):          # 4.4: otomatikte yalnızca algılanan slotlar
            return [x[0] for x in core.parse_slots(self.cfg.get("slots", ""))]
        out = []
        for s in [x.strip() for x in str(self.cfg.get("spots", "")).split(",")] + self.history.spots():
            if s and s.casefold() not in [o.casefold() for o in out]:
                out.append(s)
        return out

    def _spot_name(self):
        return "" if self._spot_ph else self.var_spot.get().strip()

    def _spot_placeholder(self, on):
        if on and not self.var_spot.get().strip():
            self._spot_ph = True
            self.var_spot.set(self.SPOT_PH)
            self.cmb_spot.configure(foreground=MUTED)
        elif not on and self._spot_ph:
            self._spot_ph = False
            self.var_spot.set("")
            self.cmb_spot.configure(foreground=FG)
        elif not self._spot_ph:
            self.cmb_spot.configure(foreground=FG)

    def _spot_commit(self):
        """Yazılan spotu listeye ekler ve geçerli oturuma uygular (takip sürerken değişirse oturum bu adla kaydolur)."""
        name = self._spot_name()
        for s in self._spot_values():               # büyük/küçük harf farkı: listedeki yazımı kullan
            if name and s != name and s.casefold() == name.casefold():
                name = s
                self.var_spot.set(s)
                break
        if name == self.cfg.get("spot", "") and (not name or name in self._spot_values()):
            return
        self.cfg["spot"] = name
        if name and name.casefold() not in [s.casefold() for s in self._spot_values()]:
            spots = [s.strip() for s in str(self.cfg.get("spots", "")).split(",") if s.strip()]
            self.cfg["spots"] = ", ".join(spots + [name])
            if "spots" in getattr(self, "sv", {}):
                self.sv["spots"].set(self.cfg["spots"])
        save_cfg_file(self.cfg)
        self.cmb_spot.configure(values=self._spot_values())
        if name and self.worker:
            self.add_event("Spot: %s" % name, "info")

    def _tab(self, title):
        return self.nb.add(title, title)

    def _set(self, card, text, color):
        card.set(text, color)

    # --- Drop'lar
    def _build_drops(self):
        f = self._tab("Drop'lar")
        self.drop_filter, self.drop_view = "all", tk.StringVar(value="group")
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 0))
        for i in range(5):
            top.grid_columnconfigure(i, weight=1, uniform="big")
        self.big_drops = ui.BigStat(top, "Toplam drop", FG, bar=True)
        self.big_value = ui.BigStat(top, "Tahmini kazancın", GOLD)
        self.big_rate = ui.BigStat(top, "Tahmini hız", GREEN)
        self.big_coin = ui.BigStat(top, "Coin hızı", GOLD)          # 4.7: yalnız 'Picked up X Coins'
        self.big_coin.sub.config(justify="left")
        self.big_last = ui.BigStat(top, "Son drop", BLUE)
        self.big_last.value.config(font=ui.font(18, "bold", num=True))
        self.big_last.sub.config(justify="left")                 # 4.6.9: kişi başına bir satır
        self.big_rate.sub.config(justify="left")                 # 4.7: coin hızı ayrı satırda
        for i, w in enumerate((self.big_drops, self.big_value, self.big_rate, self.big_coin, self.big_last)):
            w.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))

        flt = tk.Frame(f, bg=BG)
        flt.pack(fill="x", padx=16, pady=12)
        self.chips = {}
        for key, text, col in (("all", "Tümü", GREEN), ("valuable", "Değerli", GOLD), ("normal", "Normal", ui.BLUE),
                               ("unknown", "Tanınmayan", AMBER)):
            c = ui.Chip(flt, text, col, lambda k=key: self._set_filter(k))
            c.pack(side="left", padx=(0, 8))
            self.chips[key] = c
        self.chips["all"].set(active=True)
        self.drop_search = ui.SearchBox(flt, "Eşya / kişi ara…", lambda t: self._refill(), width=11)
        self.drop_search.pack(side="left", padx=(8, 0), fill="y")
        seg = ui.Segmented(flt, self.drop_view, [("group", "Kişiye göre", "#2f6fed"), ("item", "Eşyaya göre", "#2f6fed"),
                                                 ("time", "Zaman akışı", "#2f6fed")])
        seg.configure(bg=BG)
        seg.pack(side="right")
        self.drop_scope = tk.StringVar(value="me")
        seg2 = ui.Segmented(flt, self.drop_scope, [("me", "Sadece ben", "#2f9e5a"), ("party", "Tüm parti", "#2f9e5a")])
        seg2.configure(bg=BG)
        seg2.pack(side="right", padx=(0, 6))
        # 4.7: Bu tur (town / satıştan beri, yalnız senin eşyaların) / Oturum (hepsi)
        self.drop_period = tk.StringVar(value="tur")
        seg3 = ui.Segmented(flt, self.drop_period, [("tur", "Bu tur", "#7c5cff"), ("oturum", "Oturum", "#7c5cff")])
        seg3.configure(bg=BG)
        seg3.pack(side="right", padx=(0, 6))
        for sg in (seg, seg2, seg3):            # 4.8: 'Eşyaya göre' eklenince satır varsayılan genişliğe sığsın
            for b, _c in sg.btns.values():
                b.config(padx=7)
        self.drop_period.trace_add("write", lambda *a: self._refill_all())
        self.drop_scope.trace_add("write", lambda *a: self._refill_all())
        self.drop_view.trace_add("write", lambda *a: self._switch_view())

        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        side = tk.Frame(body, bg=BG, width=340)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        cv = ui.Card(side, "Değerli eşyalar · canlı", subtitle="bu oturum · son drop'tan beri · geçmişe göre", accent=GOLD)
        cv.pack(fill="x", pady=(0, 12))
        self.lbl_valuable = tk.Label(cv.body, text="Takip başlayınca dolar.", bg=PANEL, fg=FG, font=ui.font(9),
                                     justify="left", anchor="w", wraplength=300)
        self.lbl_valuable.pack(fill="x")
        self._valuable_t = 0.0
        c1 = ui.Card(side, "Parti drop dağılımı", accent=GREEN)
        c1.pack(fill="x")
        self.dist_canvas = tk.Canvas(c1.body, bg=PANEL, highlightthickness=0, height=118)
        self.dist_canvas.pack(fill="both", expand=True)
        c2 = ui.Card(side, "Saatlik kazanç akışı", accent=GOLD)
        c2.pack(fill="both", expand=True, pady=(12, 0))
        self.chart_canvas = tk.Canvas(c2.body, bg=PANEL, highlightthickness=0, height=150)
        self.chart_canvas.pack(fill="both", expand=True)
        for cv in (self.dist_canvas, self.chart_canvas):
            cv.bind("<Configure>", lambda e: self._draw_charts(self.last_snap))

        main = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=ui.LINE)
        main.pack(side="left", fill="both", expand=True)
        # 4.8: tablo üstü: sıralama (Adet / Birim değer; seçili olana yeniden tık = yön değişir) ve Coin satırı
        self.drop_bar = tk.Frame(main, bg=PANEL)
        self.drop_bar.pack(fill="x")
        row = tk.Frame(self.drop_bar, bg=PANEL)
        row.pack(fill="x")
        tk.Label(row, text="SIRALA", bg=PANEL, fg=MUTED, font=ui.font(9, "bold")).pack(side="left", padx=(12, 8), pady=7)
        self.sort_btns = {}
        for k in ("adet", "birim"):
            b = tk.Label(row, bg=ui.PANEL2, fg=FG, font=ui.font(9, "bold"), padx=12, pady=3, cursor="hand2")
            b.pack(side="left", padx=(0, 6))
            b.bind("<Button-1>", lambda e, k=k: self._drop_sort_click(k))
            self.sort_btns[k] = b
        self.chip_dcoin = ui.Chip(row, "Coin satırı", GOLD, self._drop_coin_toggle)
        self.chip_dcoin.cnt.pack_forget()
        self.chip_dcoin.lbl.pack_configure(padx=(0, 10))
        self.chip_dcoin.pack(side="right", padx=(0, 10), pady=5)
        tk.Frame(self.drop_bar, bg=ui.LINE, height=1).pack(fill="x")
        self.tables = tk.Frame(main, bg=PANEL)
        self.tables.pack(fill="both", expand=True)
        self.tf_group, self.tree = self._tree(self.tables, ("#0", "adet", "birim", "deger", "oran"),
                                              ("Karakter / Drop", "Adet", "Birim değer", "Toplam", "Oran"), (280, 80, 100, 110, 140),
                                              stretch_col="#0")
        self.tf_time, self.ttree = self._tree(self.tables, ("saat", "kim", "esya", "birim"),
                                              ("Saat", "Karakter", "Eşya", "Değer"), (90, 150, 320, 110), stretch_col="esya")
        self.tf_group.pack(fill="both", expand=True)
        for t in (self.tree, self.ttree):
            t.tag_configure("char", font=ui.font(10, "bold"), foreground="white")
            t.tag_configure("unk", foreground=AMBER)
            t.tag_configure("val", foreground=GOLD)
            t.tag_configure("coin", foreground=GOLD)
            for tag, col in (("charstar", GOLD), ("charval", GOLD), ("charcoin", GOLD), ("charunk", AMBER)):
                t.tag_configure(tag, font=ui.font(10, "bold"), foreground=col)          # 4.8
            t.bind("<<TreeviewSelect>>", self._drop_selected)
            t.bind("<Double-Button-1>", lambda e, t=t: self._drop_dbl(e, t))
            t.bind("<Button-3>", self._drop_menu)
        self._tree_rows = {}
        # 4.8: 'Karakter / Drop' başlığına tek tık: açık karakter varsa hepsi kapanır, yoksa hepsi açılır.
        # Hepsi kapalıyken partiye yeni gelen karakter de kapalı eklenir. Açık/kapalı hali ayarda saklanır.
        self._tree_view = "group"                          # tabloda şu an ne var: group (kişiye göre) / item (eşyaya göre)
        self._tree_names, self._node_label, self._node_last = {}, {}, {}
        self._dstar, self._dflash, self._dflash_job, self._dflash_phase = set(), {}, None, False
        self._seen_drop_ts, self._retext_t = 0, 0.0
        self.tree.heading("#0", command=self._tree_toggle_all)
        for k in ("adet", "birim"):
            self.tree.heading(k, command=lambda k=k: self._drop_sort_click(k))
        for ev in ("<<TreeviewOpen>>", "<<TreeviewClose>>"):
            self.tree.bind(ev, lambda e: self.after_idle(self._tree_sync), add="+")
        self._tree_head()
        bar = tk.Frame(main, bg=ui.PANEL2)
        bar.pack(fill="x")
        self.lbl_drop_sel = tk.Label(bar, text="ⓘ  Bir eşya seç → listeye ekle / değersiz yap.  '?' = tanınmayan ad",
                                     bg=ui.PANEL2, fg=MUTED, font=ui.font(10))
        self.lbl_drop_sel.pack(side="left", padx=12, pady=8)
        self.btn_drop_add = ui.Btn(bar, "Listeye ekle…", lambda: self._drop_action("add"), kind="green")
        self.btn_drop_junk = ui.Btn(bar, "Değersiz yap", lambda: self._drop_action("junk"))
        self.btn_drop_add.pack(side="right", padx=(6, 10), pady=6)
        self.btn_drop_junk.pack(side="right", pady=6)
        for b in (self.btn_drop_add, self.btn_drop_junk):
            b.config(state="disabled")

    def _dtree(self):
        return self.ttree if self.drop_view.get() == "time" else self.tree

    # --- 4.8: Karakter / Drop tablosu: hepsini aç / kapat, açık/kapalı hal ayarda, sıralama, Coin satırı,
    # kapalı satır özeti, kapalı karaktere değerli drop gelince yanıp sönme
    def _ostate(self, view=None):
        """Görünüm başına açık/kapalı hal: d = varsayılan (yeni gelenler de), n = {ad: açık mı}."""
        view = view or self._tree_view
        allst = self.cfg.get("drop_open")
        if not isinstance(allst, dict):
            allst = self.cfg["drop_open"] = {}
        st = allst.get(view)
        if not isinstance(st, dict) or not isinstance(st.get("n"), dict):
            st = allst[view] = {"d": True, "n": {}}
        st["d"] = bool(st.get("d", True))
        return st

    def _is_open(self, key, view=None):
        st = self._ostate(view)
        return bool(st["n"].get(key, st["d"]))

    def _ostate_save(self):
        for st in self.cfg["drop_open"].values():
            n = st.get("n") if isinstance(st, dict) else None
            while isinstance(n, dict) and len(n) > 60:                  # eski parti üyeleri birikmesin
                n.pop(next(iter(n)))
        save_cfg_file(self.cfg)

    def _tree_any_open(self):
        t = self.tree
        kids = t.get_children()
        return any(t.item(i, "open") for i in kids) if kids else self._ostate()["d"]

    def _drop_sort(self):
        k = self.cfg.get("drop_sort")
        return (k if k in ("adet", "birim") else "adet"), bool(self.cfg.get("drop_sort_asc"))

    def _tree_head(self):
        """Başlıktaki ok: ▼ = tıkla, hepsini kapat; ▶ = tıkla, hepsini aç. Sıralama düğmeleri / sütun okları."""
        t = self.tree
        t.heading("#0", text=("▼  " if self._tree_any_open() else "▶  ") +
                  ("Eşya / Karakter" if self._tree_view == "item" else "Karakter / Drop").upper())
        key, asc = self._drop_sort()
        arrow = " ▲" if asc else " ▼"
        for k, h in (("adet", "Adet"), ("birim", "Birim değer")):
            t.heading(k, text=h.upper() + (arrow if k == key else ""))
            self.sort_btns[k].config(text=h + (arrow if k == key else ""), bg="#2f6fed" if k == key else ui.PANEL2,
                                     fg="white" if k == key else FG)
        self.chip_dcoin.set(active=bool(self.cfg.get("drop_coin", True)))

    def _tree_toggle_all(self):
        self._tree_set_all(not self._tree_any_open())

    def _tree_set_all(self, op, keep=None):
        """Hepsini aç / kapat; keep verilirse yalnız o açık kalır, diğerleri (sonradan gelenler de) kapalı."""
        st = self._ostate()
        st["d"], st["n"] = (op, {}) if keep is None else (False, {keep: True})
        for i in self.tree.get_children():
            self.tree.item(i, open=self._is_open(self._tree_names.get(i)))
        self._ostate_save()
        self._tree_sync(save=False)

    def _tree_sync(self, save=True):
        """Elle açılan / kapanan satırları hatırlar (ayarda); açılan karakterin ★'ı silinir; satır yazıları yenilenir."""
        t = self.tree
        st = self._ostate()
        changed = False
        for i in t.get_children():
            key = self._tree_names.get(i)
            if key is None:
                continue
            op = bool(t.item(i, "open"))
            if op != self._is_open(key):
                st["n"].pop(key, None)
                if op != st["d"]:
                    st["n"][key] = op
                changed = True
            if op and self._tree_view == "group":
                self._dstar.discard(key)
            self._node_look(i)
        if changed and save:
            self._ostate_save()
        self._tree_head()

    def _node_look(self, iid):
        """Üst satırın yazısı: kapalıyken '·  son: …, N dk önce'; ★ = kapalıyken değerli drop geldi (açılınca gider)."""
        t = self.tree
        key = self._tree_names.get(iid)
        text = self._node_label.get(iid, key or "")
        star = self._tree_view == "group" and key in self._dstar
        if star:
            text += "  ★"
        last = self._node_last.get(iid)
        if last and not t.item(iid, "open"):
            text += "   ·  son: %s · %s önce" % (last[1], _ago_txt(time.time() - last[0]))
        t.item(iid, text=text)
        if self._tree_view == "group":
            flashing = self._dflash.get(key, 0) > time.time()
            t.item(iid, tags=("charstar",) if star and (not flashing or self._dflash_phase) else ("char",))

    def _retext_nodes(self):
        self._retext_t = time.time()
        for i in self.tree.get_children():
            if i in self._node_last and not self.tree.item(i, "open"):
                self._node_look(i)

    def _watch_valuable(self, s):
        """Kapalı karaktere değerli eşya düşünce adı 10 sn altın renkte yanıp söner; açılana dek altın ve ★ kalır."""
        drops = s.get("drops") or []
        now = time.time()
        for ts, who, label in drops:
            if ts > self._seen_drop_ts and ts > now - 60 and self._kind(label, s) == "valuable" \
                    and not self._is_open(who, "group"):
                self._dstar.add(who)
                self._dflash[who] = now + 10
        if drops:
            self._seen_drop_ts = max(self._seen_drop_ts, max(d[0] for d in drops))
        if self._dflash and not self._dflash_job:
            self._dflash_job = self.after(500, self._dflash_tick)

    def _dflash_tick(self):
        self._dflash_job = None
        now = time.time()
        self._dflash = {k: v for k, v in self._dflash.items() if v > now}
        self._dflash_phase = not self._dflash_phase
        if self._tree_view == "group":
            for i in self.tree.get_children():
                if self._tree_names.get(i) in self._dstar:
                    self._node_look(i)
        if self._dflash:
            self._dflash_job = self.after(500, self._dflash_tick)

    def _drop_sort_click(self, key):
        cur, asc = self._drop_sort()
        self.cfg["drop_sort"], self.cfg["drop_sort_asc"] = key, (not asc if key == cur else False)
        save_cfg_file(self.cfg)
        self._refill()
        self._tree_head()

    def _drop_coin_toggle(self):
        self.cfg["drop_coin"] = not self.cfg.get("drop_coin", True)
        save_cfg_file(self.cfg)
        self._refill()
        self._tree_head()

    def _drop_dbl(self, e, t):
        """Çift tık: eşya satırında 'Listeye ekle'; başlıkta ve üst satırlarda (karakter / eşya grubu) yalnız aç-kapa."""
        if t.identify_region(e.x, e.y) == "heading":
            return
        iid = t.identify_row(e.y)
        if t is self.tree and iid and not t.parent(iid):
            return
        self._drop_action("add")

    def _switch_view(self):
        if self.drop_view.get() == "time":
            self.tf_group.pack_forget()
            self.drop_bar.pack_forget()
            self.tf_time.pack(fill="both", expand=True)
        else:
            self.tf_time.pack_forget()
            if not self.drop_bar.winfo_manager():
                self.drop_bar.pack(fill="x", before=self.tables)
            self.tf_group.pack(fill="both", expand=True)
        self._refill()
        if not self.last_snap:
            self._tree_view = "item" if self.drop_view.get() == "item" else "group"
            self._tree_head()

    def _set_filter(self, key):
        self.drop_filter = key
        for k, c in self.chips.items():
            c.set(active=(k == key))
        self._refill()

    def _refill(self):
        if self.last_snap:
            self._fill_tree(self.last_snap)

    def _refill_all(self):
        if self.last_snap:
            self._fill_tree(self.last_snap)
            self._summary(self.last_snap)
            self._draw_charts(self.last_snap)

    def _view(self, s):
        """4.7: Drop'lar sekmesinin 'Bu tur' görünümü: SENİN eşyaların, coinin ve pot masrafın turun başından beri;
        parti üyeleri değişmez (onlar sıfırlanmaz). Arka plandaki oturum verisi aynen kalır."""
        if not s or "tur_items" not in s or getattr(self, "drop_period", None) is None or self.drop_period.get() != "tur":
            return s
        v = dict(s)
        main = s["main"]
        items = collections.OrderedDict(s["items"])
        items[main] = collections.Counter(s.get("tur_items") or {})
        v["items"] = items
        tur_val = (s.get("tur_now") or {}).get("value", 0)
        val = dict(s.get("value") or {})
        full_me = val.get(main, 0)
        val[main] = tur_val
        v["value"], v["value_me"] = val, tur_val
        v["value_total"] = s.get("value_total", 0) - full_me + tur_val
        v["coins_party"] = s.get("coins_party", s["coins"]) - s["coins"] + s.get("tur_coins", 0)
        v["coins"] = s.get("tur_coins", 0)
        v["pot_cost"] = s.get("tur_pot", 0)
        t0 = s.get("tur_start") or 0
        v["drops"] = [d for d in (s.get("drops") or []) if d[1] != main or d[0] >= t0]
        v["active_sec"] = max(1, min(s.get("active_sec", 0), time.time() - t0))
        v["_tur"] = True
        return v

    def _new_tur(self):
        w = self.worker
        if w:
            w.tracker.new_tur("elle")
            self._show_tur_undo(True)
            self.last_version = -1

    def _undo_tur(self):
        w = self.worker
        if w and w.tracker.undo_tur():
            self.last_version = -1
        self._show_tur_undo(False)

    def _show_tur_undo(self, on):
        if on and not self._tur_undo_shown:
            self.btn_tur_undo.pack(side="left", padx=(8, 0), after=self.btn_tur)
        elif not on and self._tur_undo_shown:
            self.btn_tur_undo.pack_forget()
        self._tur_undo_shown = bool(on)

    def _mine(self):
        return getattr(self, "drop_scope", None) is None or self.drop_scope.get() == "me"

    # --- 4.8: Ana ekran — durum kartları (2/3) + canlı olay akışı (1/3)
    # (öznitelik, başlık, satır, sütun, kaç satır) · kartlar küçük ve sabit yükseklikte, üstten dizilir
    HOME_CARDS = [("chip_dc", "Bağlantı", 0, 0, 1), ("chip_dead", "Karakter", 0, 1, 1),
                  ("chip_party", "Parti", 1, 0, 1), ("chip_genie", "Genie", 1, 1, 1),
                  ("chip_value", "Tahmini kazanç", 2, 0, 1), ("chip_rate", "Tahmini / saat", 2, 1, 1),
                  ("chip_coin", "Coin · altın net", 3, 0, 1), ("chip_kill", "Kesilen mob", 3, 1, 1),
                  ("chip_inv", "Envanter", 4, 0, 1), ("chip_weight", "Ağırlık", 4, 1, 1),
                  ("chip_self", "Canın · mana", 5, 0, 1), ("chip_pot", "Potlar", 5, 1, 2),
                  ("chip_last", "Son drop", 6, 0, 1)]

    def _build_home(self):
        f = self._tab("Ana ekran")
        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(10, 12))
        body.grid_columnconfigure(0, weight=2, uniform="home")
        body.grid_columnconfigure(1, weight=1, uniform="home")
        body.grid_rowconfigure(0, weight=1)
        grid = tk.Frame(body, bg=BG)
        grid.grid(row=0, column=0, sticky="new", padx=(0, 10))
        for c in range(2):
            grid.grid_columnconfigure(c, weight=1, uniform="hc")
        for attr, title, r, col, rs in self.HOME_CARDS:
            w = (ui.ListCard if attr == "chip_pot" else ui.StatCard)(grid, title)
            w.grid(row=r, column=col, rowspan=rs, sticky="nsew", padx=(0 if col == 0 else 6, 0), pady=(0 if r == 0 else 6, 0))
            setattr(self, attr, w)
        ev = ui.Card(body, "Canlı olaylar", subtitle="en yeni üstte · çift tık: ekran görüntüsü", accent=AMBER, pad=10)
        ev.grid(row=0, column=1, sticky="nsew")
        eb = tk.Frame(ev.body, bg=PANEL)
        eb.pack(side="bottom", fill="x", pady=(6, 0))
        ui.Btn(eb, "Görüntüler klasörü", lambda: (os.makedirs(SHOT_DIR, exist_ok=True), open_path(SHOT_DIR))).pack(side="right")
        ef = tk.Frame(ev.body, bg=PANEL)
        ef.pack(fill="both", expand=True)
        self.events_live = tk.Listbox(ef, bg=PANEL, fg=FG, relief="flat", font=("Consolas", 9), height=6,
                                      selectbackground="#1f3b63", activestyle="none", highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(ef, orient="vertical", command=self.events_live.yview)
        self.events_live.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.events_live.pack(side="left", fill="both", expand=True)
        self.events_live.bind("<Double-Button-1>", self._open_event_shot)
        self.events = self.events_live         # 4.8: Olaylar sekmesi kalktı; tek olay listesi burası

    # --- Eşyalar
    def _build_items(self):
        f = self._tab("Eşyalar")
        self.item_filter = "all"
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 10))
        self.ichips = {}
        for key, text, col in (("all", "Hepsi", GREEN), ("valuable", "Değerli", GOLD), ("normal", "Normal", ui.BLUE),
                               ("junk", "Değersiz", DIM)):
            c = ui.Chip(top, text, col, lambda k=key: self._set_item_filter(k))
            c.pack(side="left", padx=(0, 8))
            self.ichips[key] = c
        self.ichips["all"].set(active=True)
        self.item_search = ui.SearchBox(top, "Eşya ara (ör. Weapon, Potion)…", lambda t: self._fill_items(), width=26)
        self.item_search.pack(side="left", padx=(8, 0), fill="y")

        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        right = tk.Frame(body, bg=BG, width=380)
        right.pack(side="right", fill="y", padx=(12, 0))
        right.pack_propagate(False)
        leftcol = tk.Frame(body, bg=BG)
        leftcol.pack(side="left", fill="both", expand=True)
        # 4.8: 'Tanınmayan adlar' listenin altında (sağ sütunda düzenleme kartının altında kalıp görünmüyordu)
        uk = ui.Card(leftcol, "Tanınmayan adlar", subtitle="bu oturumda okunan, listede olmayan", accent=AMBER, pad=10)
        uk.pack(side="bottom", fill="x", pady=(10, 0))
        ub = tk.Frame(uk.body, bg=PANEL)
        ub.pack(side="right", fill="y", padx=(8, 0))
        ui.Btn(ub, "⊕  Yeni eşya", self._unk_as_new, kind="green").pack(fill="x")
        ui.Btn(ub, "⇄  Seçili eşyaya bağla", self._unk_link).pack(fill="x", pady=(6, 0))
        self.unk_list = tk.Listbox(uk.body, bg=ui.PANEL2, fg=AMBER, relief="flat", height=3, highlightthickness=0, bd=0,
                                   font=ui.font(10), selectbackground="#1f3b63", exportselection=False)
        self.unk_list.pack(side="left", fill="both", expand=True)
        left = ui.Card(leftcol, "Eşya listesi", subtitle="fiyatlar tahmini kazancı hesaplar · pazar fiyatı internetten",
                       accent=GREEN)
        left.pack(side="top", fill="both", expand=True)
        # 4.8: pazardan son çekilen veri + elle yenileme
        mb = tk.Frame(left.body, bg=PANEL)
        mb.pack(fill="x", pady=(0, 6))
        self.lbl_items_market = tk.Label(mb, text="", bg=PANEL, fg=MUTED, font=ui.font(9), anchor="w", justify="left")
        self.lbl_items_market.pack(side="left", fill="x", expand=True)
        ui.Btn(mb, "↻  Pazardan şimdi çek", self._items_market_fetch).pack(side="right")
        # 4.8: seçili eşyalar kazanca dahil / değil (çoklu seçim: Ctrl / Shift)
        eb = tk.Frame(left.body, bg=ui.PANEL2)
        eb.pack(side="bottom", fill="x", pady=(6, 0))
        self.lbl_items_sel = tk.Label(eb, text="Eşya seç (Ctrl/Shift ile birden çok) → kazanca dahil et / etme",
                                      bg=ui.PANEL2, fg=MUTED, font=ui.font(9))
        self.lbl_items_sel.pack(side="left", padx=10, pady=6)
        ui.Btn(eb, "✗  Kazanca dahil etme", lambda: self._items_set_earn(False)).pack(side="right", padx=(6, 8), pady=5)
        ui.Btn(eb, "✓  Kazanca dahil et", lambda: self._items_set_earn(True), kind="green").pack(side="right", pady=5)
        tf, self.items_tree = self._tree(left.body, ("ad", "tur", "kazanc", "fiyat", "pazar"),
                                         ("Eşya adı", "Tür", "Kazanç", "Listedeki fiyat", "Pazar (satış · alış)"),
                                         (240, 110, 80, 120, 220), height=10, stretch_col="ad")
        tf.pack(fill="both", expand=True)
        self.items_tree.configure(selectmode="extended")
        self.items_tree.tag_configure("valuable", foreground=GOLD)
        self.items_tree.tag_configure("junk", foreground=DIM)
        self.items_tree.tag_configure("noearn", foreground=MUTED)
        self.items_tree.bind("<<TreeviewSelect>>", self._item_selected)

        ed = ui.Card(right, "Eşya düzenle / yeni ekle", accent=ui.BLUE)
        ed.pack(fill="x")
        b = ed.body
        tk.Label(b, text="EŞYA ADI", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_iname = tk.StringVar()
        self._entry(b, self.var_iname, 34).pack(fill="x", ipady=6, pady=(2, 10))
        tk.Label(b, text="BİRİM FİYAT", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_iprice = tk.StringVar()
        self._entry(b, self.var_iprice, 34).pack(fill="x", ipady=6, pady=(2, 2))
        tk.Label(b, text="ⓘ  50000 · 50k · 1.5m · 1m 350k", bg=PANEL, fg=MUTED, font=ui.font(9)).pack(anchor="w", pady=(0, 2))
        self.lbl_imarket = tk.Label(b, text="", bg=PANEL, fg=ui.CYAN, font=ui.font(9), anchor="w", justify="left",
                                    wraplength=340)
        self.lbl_imarket.pack(anchor="w", fill="x", pady=(0, 8))
        tk.Label(b, text="TÜR", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_ikind = tk.StringVar(value="normal")
        ui.Segmented(b, self.var_ikind, [("normal", "Normal", "#3a4250"), ("valuable", "★ Değerli", AMBER),
                                         ("junk", "Değersiz", "#4b5563")]).pack(fill="x", pady=(4, 4))
        tk.Label(b, text="★ Değerli: ayrı ses + ekran görüntüsü · Değersiz: listede ve raporda görünmez",
                 bg=PANEL, fg=MUTED, font=ui.font(9), wraplength=340, justify="left").pack(anchor="w", pady=(0, 8))
        tk.Label(b, text="KAZANCA", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_iearn = tk.StringVar(value="dahil")
        ui.Segmented(b, self.var_iearn, [("dahil", "✓ Dahil", ui.GREEN_D), ("haric", "✗ Dahil değil", "#4b5563")]).pack(
            fill="x", pady=(4, 4))
        tk.Label(b, text="Dahil değil: drop listesinde görünür ama tahmini kazanca, hıza ve rapora değer katmaz",
                 bg=PANEL, fg=MUTED, font=ui.font(9), wraplength=340, justify="left").pack(anchor="w", pady=(0, 10))
        bf = tk.Frame(b, bg=PANEL)
        bf.pack(fill="x")
        ui.Btn(bf, "💾  Kaydet", self._item_save, kind="green", big=True).pack(side="left", fill="x", expand=True)
        ui.Btn(bf, "Sil", self._item_delete).pack(side="left", padx=6)
        ui.Btn(bf, "+ Yeni", self._item_clear).pack(side="left")

        self._fill_items()

    def _set_item_filter(self, key):
        self.item_filter = key
        for k, c in self.ichips.items():
            c.set(active=(k == key))
        self._fill_items()

    # --- Geçmiş
    def _build_history(self):
        f = self._tab("Geçmiş")
        grid = tk.Frame(f, bg=BG)
        grid.pack(fill="both", expand=True, padx=16, pady=(12, 12))
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_rowconfigure(0, weight=1, uniform="gec")          # 4.8: yarı yarıya
        grid.grid_rowconfigure(1, weight=1, uniform="gec")
        c2 = ui.Card(grid, "Spot karşılaştırması", subtitle="hangi spot daha kazançlı (ortalamalar · adı olmayan spotlar "
                                                           "sayılmaz · aşağıdaki filtrelere uyar)", accent=GOLD)
        c2.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
        c = ui.Card(grid, "Oturumlar", subtitle="çift tıkla → raporu aç", accent=GREEN)
        c.grid(row=1, column=0, sticky="nsew")
        # 4.8: filtreler
        hf = tk.Frame(c.body, bg=PANEL)
        hf.pack(fill="x", pady=(0, 6))
        self.hist_period = tk.StringVar(value="all")
        seg = ui.Segmented(hf, self.hist_period, [("1", "Bugün", "#2f6fed"), ("7", "Son 7 gün", "#2f6fed"),
                                                  ("30", "Son 30 gün", "#2f6fed"), ("all", "Tümü", "#2f6fed")])
        seg.pack(side="left")
        tk.Label(hf, text="Spot", bg=PANEL, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(14, 6))
        self.hist_spot = tk.StringVar(value="Tüm spotlar")
        self.cmb_hist_spot = ttk.Combobox(hf, textvariable=self.hist_spot, width=20, state="readonly")
        self.cmb_hist_spot.pack(side="left")
        self.cmb_hist_spot.bind("<<ComboboxSelected>>", lambda e: self._fill_history())
        self.hist_search = ui.SearchBox(hf, "Eşya / mob ara…", lambda t: self._fill_history(), width=14)
        self.hist_search.pack(side="left", padx=(10, 0), fill="y")
        self.lbl_hist_n = tk.Label(hf, text="", bg=PANEL, fg=MUTED, font=ui.font(9))
        self.lbl_hist_n.pack(side="right")
        self.hist_period.trace_add("write", lambda *a: self._fill_history())
        tf, self.hist_tree = self._tree(
            c.body, ("tarih", "spot", "sure", "coin", "kazanc", "saatlik", "olay"),
            ("Tarih", "Spot", "Süre", "Coin", "Kazanç", "Kazanç / saat", "Olaylar"), (120, 200, 90, 100, 110, 120, 200),
            height=8, stretch_col="olay")
        tf.pack(fill="both", expand=True)
        self.hist_tree.configure(height=4)
        self.hist_tree.bind("<Double-Button-1>", lambda e: self._hist_open())
        bf = tk.Frame(c.body, bg=PANEL)
        bf.pack(side="bottom", fill="x", pady=(8, 0), before=tf)       # 4.8: tablo uzasa da düğmeler görünsün
        ui.Btn(bf, "Raporu aç", self._hist_open, kind="green").pack(side="left")
        ui.Btn(bf, "Spot adını değiştir", self._hist_rename).pack(side="left", padx=6)
        ui.Btn(bf, "Sil", self._hist_delete).pack(side="left")
        tf2, self.spot_tree = self._tree(
            c2.body, ("spot", "n", "sure", "saatlik", "coin", "olum"),
            ("Spot", "Oturum", "Toplam süre", "Kazanç / saat", "Coin / saat", "Ölüm"), (220, 80, 120, 130, 130, 80),
            height=4, stretch_col="spot")
        tf2.pack(fill="both", expand=True)
        self._fill_history()

    # --- Analiz
    def _scroll_page(self, title):
        outer = self._tab(title)
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg=BG)
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        self._wheel[title] = cv
        return inner

    def _build_analysis(self):
        f = self._scroll_page("Analiz")
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 8))
        self.an_who = tk.StringVar(value="Ben")
        self.an_spot = tk.StringVar(value="Tüm spotlar")
        self.an_period = tk.StringVar(value="30")
        tk.Label(top, text="Kişi", bg=BG, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(0, 6))
        self.cmb_an_who = ttk.Combobox(top, textvariable=self.an_who, width=18, state="readonly")
        self.cmb_an_who.pack(side="left")
        tk.Label(top, text="Spot", bg=BG, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(16, 6))
        self.cmb_an_spot = ttk.Combobox(top, textvariable=self.an_spot, width=24, state="readonly")
        self.cmb_an_spot.pack(side="left")
        for cb in (self.cmb_an_who, self.cmb_an_spot):
            cb.bind("<<ComboboxSelected>>", lambda e: self._fill_analysis())
        seg = ui.Segmented(top, self.an_period, [("7", "Son 7 gün", "#2f6fed"), ("30", "Son 30 gün", "#2f6fed"),
                                                 ("all", "Tümü", "#2f6fed")])
        seg.configure(bg=BG)
        seg.pack(side="right")
        self.an_period.trace_add("write", lambda *a: self._fill_analysis())
        self.lbl_an = tk.Label(f, text="", bg=BG, fg=MUTED, font=ui.font(9), anchor="w")
        self.lbl_an.pack(fill="x", padx=16)

        kp = tk.Frame(f, bg=BG)
        kp.pack(fill="x", padx=16, pady=(6, 10))
        for i in range(4):
            kp.grid_columnconfigure(i, weight=1, uniform="an")
        self.an_k = [ui.BigStat(kp, "Oturum", FG), ui.BigStat(kp, "Coin", GOLD), ui.BigStat(kp, "Tahmini kazanç", GREEN),
                     ui.BigStat(kp, "Ortalama / saat", BLUE)]
        for i, w in enumerate(self.an_k):
            w.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))

        g = tk.Frame(f, bg=BG)
        g.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        for i in range(2):
            g.grid_columnconfigure(i, weight=1, uniform="ag")
        self.an_cv = []
        for i, (title, sub, acc) in enumerate((
                ("Oturum başına kazanç / saat", "her sütun bir oturum (son 20)", GOLD),
                ("Günün saatine göre kazanç", "ortalama, saat saat (4.1 ve sonrası oturumlar)", GREEN),
                ("En çok kazandıran eşyalar", "adet · güncel fiyatlarla değer", PURPLE),
                ("Spotlara göre kazanç / saat", "hangi spot daha verimli", ui.BLUE))):
            c = ui.Card(g, title, subtitle=sub, accent=acc)
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 6, 6 if i % 2 == 0 else 0),
                   pady=(0 if i < 2 else 6, 6 if i < 2 else 0))
            cv = tk.Canvas(c.body, bg=PANEL, highlightthickness=0, height=230 if i < 2 else 290)
            cv.pack(fill="both", expand=True)
            cv.bind("<Configure>", lambda e: self._draw_analysis())
            self.an_cv.append(cv)
        # 4.6: slot karşılaştırması ve drop şansı
        c = ui.Card(f, "Slot karşılaştırması", subtitle="seçilen dönemdeki bütün slotlar, saatlik ortalama · net = kazanç − pot "
                                                         "masrafı · en iyi saat: en az 1 saatlik veri olan saatler", accent=GOLD)
        c.pack(fill="x", padx=16, pady=(0, 12))
        fr, self.an_slots = self._tree(c.body, ("slot", "ses", "sure", "mob", "coin", "drop", "kaz", "pot", "net", "ks", "best"),
                                       ("Slot", "Oturum", "Süre", "Mob/sa", "Coin/sa", "Drop/sa", "Kazanç/sa", "Pot/sa",
                                        "Net/sa", "KS/yabancı", "En iyi saat"),
                                       (170, 60, 90, 70, 90, 70, 100, 80, 100, 85, 110), height=7, stretch_col="slot")
        fr.pack(fill="x")
        c = ui.Card(f, "Drop şansı", subtitle="mob başına: her eşya kaç mobda bir ve ne sıklıkla düşüyor (senin kestiğin "
                                              "moblar; partide eşyalar üyelere dağılır) · pahalıdan ucuza", accent=PURPLE)
        c.pack(fill="x", padx=16, pady=(0, 16))
        fr, self.an_drops = self._tree(c.body, ("#0", "adet", "her", "sure", "fiyat"),
                                       ("Mob / eşya", "Adet", "Kaç mobda 1", "Ortalama aralık", "Fiyat"),
                                       (260, 70, 110, 130, 100), height=12, stretch_col="#0")
        fr.pack(fill="x")
        self._an = None
        self.nb.bind("<<TabChanged>>", lambda e: self.nb.current() == "Analiz" and self._fill_analysis(), add="+")

    def _an_party(self):
        """4.8: Analiz yalnız 'Parti üyeleri' ayarındaki kişileri (ve seni) sayar."""
        return [n.strip() for n in str(self.cfg.get("party_members", "")).split(",") if n.strip()]

    def _an_only_party(self, sessions):
        """4.8: oturum kopyaları: eşyalar ve saatlik eşyalar yalnız parti üyeleri + oturumun ana karakteri.
        Bozuk okunan adlar ('yvemos', 'RES') analizde görünmez. Ayar boşsa dokunulmaz."""
        party = {n.casefold() for n in self._an_party()}
        if not party:
            return list(sessions)
        out = []
        for s in sessions:
            ok = party | {str(s.get("main", "")).casefold()}
            s2 = dict(s)
            s2["items"] = {k: v for k, v in (s.get("items") or {}).items() if k.casefold() in ok}
            s2["hours"] = [dict(h, items={k: v for k, v in (h.get("items") or {}).items() if k.casefold() in ok})
                           for h in (s.get("hours") or [])]
            out.append(s2)
        return out

    def _an_sessions(self):
        per = self.an_period.get()
        lim = 0 if per == "all" else time.time() - int(per) * 86400
        spot = self.an_spot.get()
        return self._an_only_party([s for s in self.history.sessions if s.get("start", 0) >= lim and
                                    (spot == "Tüm spotlar" or (s.get("spot") or "(adsız)") == spot)])

    def _an_items(self, s, who):
        """Seçilen kişi için oturumdaki eşyalar ve coin'in sayılıp sayılmayacağı."""
        items = s.get("items") or {}
        if who == "Ben":
            return [items.get(s.get("main"), {})], True
        if who == "Tüm parti":
            return list(items.values()), True
        return [v for k, v in items.items() if k.casefold() == who.casefold()], who.casefold() == str(s.get("main", "")).casefold()

    def _an_price(self, label, s):
        if self.itemdb.junk(label):
            return None
        if self.itemdb.noearn(label):                            # 4.8: kazanca dahil değil
            return 0
        m = (s.get("item_market") or {}).get(label)             # 4.6.9: o oturumdaki pazar fiyatı
        if m:
            return m
        p = self.itemdb.price(label)
        return p if p else (s.get("prices") or {}).get(label, 0)

    def _fill_analysis(self):
        if not hasattr(self, "an_k"):
            return
        names = collections.Counter()
        spots = set()
        for s in self.history.sessions:
            for k, d in (s.get("items") or {}).items():
                names[k] += sum(d.values())
            spots.add(s.get("spot") or "(adsız)")
        mains = {str(s.get("main", "")).casefold() for s in self.history.sessions} | {
            str(self.cfg.get("main_name", "")).casefold()}
        party = self._an_party()
        if party:                                         # 4.8: yalnız ayardaki parti üyeleri
            good = [n for n in party if n.casefold() not in mains]
        else:
            good = [n for n, c in names.items() if c >= 3 and not any(ch.isdigit() for ch in n)]
        if self.an_who.get() not in ["Ben", "Tüm parti"] + good:
            self.an_who.set("Ben")
        self.cmb_an_who.configure(values=["Ben", "Tüm parti"] + sorted(good, key=str.casefold))
        self.cmb_an_spot.configure(values=["Tüm spotlar"] + sorted(spots, key=str.casefold))
        who = self.an_who.get()
        ses = sorted(self._an_sessions(), key=lambda s: s.get("start", 0))
        tot_sec = tot_coin = tot_val = 0
        per_ses, items, spot_agg = [], {}, {}
        hod = [[0.0, 0.0] for _ in range(24)]        # günün saati -> [değer, kapsanan saat]
        with_hours = 0
        for s in ses:
            groups, coin_ok = self._an_items(s, who)
            coin = s.get("coins", 0) if coin_ok else 0
            val = coin
            for d in groups:
                for label, n in d.items():
                    p = self._an_price(label, s)
                    if p is None:
                        continue
                    val += n * p
                    it = items.setdefault(label, [0, 0])
                    it[0] += n
                    it[1] += n * p
            dur = max(60, s.get("duration", 0))
            tot_sec += dur
            tot_coin += coin
            tot_val += val
            per_ses.append((s.get("start", 0), val * 3600.0 / dur))
            a = spot_agg.setdefault(s.get("spot") or "(adsız)", [0.0, 0])
            a[0] += val
            a[1] += dur
            hours = s.get("hours") or []
            if hours:
                with_hours += 1
                span = max(1.0, s.get("end", s["start"]) - s["start"])
                for i, h in enumerate(hours):
                    cover = max(0.05, min(1.0, (span - i * 3600) / 3600.0))
                    hv = h.get("coin", 0) if coin_ok else 0
                    for k, d in (h.get("items") or {}).items():
                        if who == "Tüm parti" or (who == "Ben" and k == s.get("main")) or k.casefold() == who.casefold():
                            for label, n in d.items():
                                p = self._an_price(label, s)
                                if p:
                                    hv += n * p
                    hh = datetime.datetime.fromtimestamp(s["start"] + i * 3600).hour
                    hod[hh][0] += hv
                    hod[hh][1] += cover
        per_ses = per_ses[-20:]
        days = {datetime.datetime.fromtimestamp(t).date() for t, _ in per_ses}
        fmt = "%H:%M" if len(days) <= 1 else "%d.%m"
        per_ses = [(datetime.datetime.fromtimestamp(t).strftime(fmt), v) for t, v in per_ses]
        self._an = {"ses": per_ses, "items": items, "spots": spot_agg, "hod": hod}
        hrs = tot_sec / 3600.0
        self.an_k[0].set(str(len(ses)), "oturum", "toplam %s" % core._hms(tot_sec))
        self.an_k[1].set(core.fmt_coin(tot_coin), "", "sadece kendi karakterin" if who != "Tüm parti" else "senin coin'in")
        self.an_k[2].set(core.fmt_coin(tot_val), "", "coin + eşya (güncel fiyatlar)")
        self.an_k[3].set("~%s" % core.fmt_coin(tot_val / hrs) if hrs >= 0.05 else "—", "/ saat", "%s · %s" % (
            who, self.an_spot.get()))
        self.lbl_an.config(text="Kaynak: Geçmiş sekmesindeki %d oturum (%d tanesinde saat saat veri var). "
                                "Çalışan takip, durdurulunca eklenir." % (len(ses), with_hours))
        tot_pot = sum(analiz.session_value(s, who, self._an_price)[3] for s in ses)
        if tot_pot:
            self.an_k[2].set(core.fmt_coin(tot_val), "", "pot −%s → net %s" % (core.fmt_coin(tot_pot),
                                                                                  core.fmt_coin(tot_val - tot_pot)))
            if hrs >= 0.05:
                self.an_k[3].set("~%s" % core.fmt_coin(tot_val / hrs), "/ saat", "net ~%s / saat" % core.fmt_coin(
                    (tot_val - tot_pot) / hrs))
        self._draw_analysis()
        try:
            self._fill_an_tables(who, ses)
        except Exception:
            log_error("analiz tabloları", traceback.format_exc())

    def _fill_an_tables(self, who, ses):
        """4.6: Slot karşılaştırması (dönemdeki bütün slotlar) ve drop şansı (Spot filtresine uyan oturumlar)."""
        per = self.an_period.get()
        lim = 0 if per == "all" else time.time() - int(per) * 86400
        allp = self._an_only_party([s for s in self.history.sessions if s.get("start", 0) >= lim])
        t = self.an_slots
        t.delete(*t.get_children())
        for i, r in enumerate(analiz.slot_table(allp, who, self._an_price)):
            b = r["best_hour"]
            t.insert("", "end", tags=("odd",) if i % 2 else (), values=(
                r["slot"], r["sessions"], core._hms(r["sec"]), "%d" % round(r["kills_h"]), core.fmt_coin(r["coin_h"]),
                "%.1f" % r["drops_h"], core.fmt_coin(r["value_h"]), ("−" + core.fmt_coin(r["pot_h"])) if r["pot_h"] else "—",
                core.fmt_coin(r["net_h"]), ("%d (%.1f/sa)" % (r["ks"], r["ks_h"])) if r["ks"] else "—",
                "%02d:00 (~%s)" % (b[0], core.fmt_coin(b[1])) if b else "—"))
        t = self.an_drops
        t.delete(*t.get_children())
        tab = analiz.drop_table(ses, who, self._an_price)
        for mob, m in sorted(tab.items(), key=lambda x: -x[1]["kills"]):
            node = t.insert("", "end", text="%s — %s mob · %s" % (mob, core.fmt_int(m["kills"]), core._hms(m["sec"])),
                            values=("", "", "", ""), open=len(tab) <= 2)
            for label, n, p in m["items"][:25]:
                every = m["sec"] / float(n)
                t.insert(node, "end", text=label, values=(
                    n, "%s mobda 1" % core.fmt_int(round(m["kills"] / float(n))) if n else "—",
                    "%s'de bir" % core.fmt_eta(every), core.fmt_coin(p) if p else "—"))

    def _draw_analysis(self):
        d = self._an
        if not d or len(getattr(self, "an_cv", [])) < 4:
            return
        cv1, cv2_, cv3, cv4 = self.an_cv
        vals = [v for _, v in d["ses"]]
        ui.draw_area_chart(cv1, vals, [l for l, _ in d["ses"]], GOLD, core.fmt_coin, cur_label="son oturum",
                           empty_text="Bu filtrede kayıtlı oturum yok")
        h = d["hod"]
        hv = [h[i][0] / h[i][1] if h[i][1] else 0 for i in range(24)]
        if any(hv):
            first = min(i for i in range(24) if h[i][1])
            last = max(i for i in range(24) if h[i][1])
            ui.draw_area_chart(cv2_, hv[first:last + 1], ["%02d" % i for i in range(first, last + 1)], GREEN, core.fmt_coin,
                               cur_label=None)
        else:
            ui.draw_area_chart(cv2_, [], [], empty_text="Saat saat veri, 4.1 ile kaydedilen\noturumlardan itibaren burada görünür")
        top = sorted(d["items"].items(), key=lambda x: (-x[1][1], -x[1][0]))[:8]
        mx = max([v for _, (n, v) in top] + [1])
        ui.draw_bars(cv3, [(lab, "%d adet · %s" % (n, core.fmt_coin(v)) if v else "%d adet" % n, v / float(mx))
                           for lab, (n, v) in top], empty_text="Bu filtrede eşya yok")
        sp = sorted(((k, v / (sec / 3600.0)) for k, (v, sec) in d["spots"].items() if sec > 0), key=lambda x: -x[1])[:8]
        mx = max([v for _, v in sp] + [1])
        ui.draw_bars(cv4, [(k, "~%s / sa" % core.fmt_coin(v), v / mx) for k, v in sp], empty_text="Bu filtrede oturum yok")

    # --- Ayarlar
    def _build_settings(self):
        outer = self._tab("Ayarlar")
        bottom = tk.Frame(outer, bg=ui.BAR)
        bottom.pack(side="bottom", fill="x")
        ui.Btn(bottom, "💾  Ayarları kaydet", self._settings_save, kind="green", big=True).pack(side="right", padx=16, pady=8)
        self.lbl_set = tk.Label(bottom, text="Uyarı ayarları takip sürerken hemen geçerli olur; karakter, parti sayısı, "
                                             "görüntü kaynağı ve hız bir sonraki Başlat'ta.", bg=ui.BAR, fg=MUTED, font=ui.font(9))
        self.lbl_set.pack(side="left", padx=16)
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg=BG)
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        self._wheel["Ayarlar"] = cv
        cv.bind_all("<MouseWheel>", lambda e: self._wheel[self.nb.current()].yview_scroll(int(-e.delta / 120), "units")
                    if self.nb.current() in self._wheel else None)
        inner.grid_columnconfigure(0, weight=1, uniform="col")
        inner.grid_columnconfigure(1, weight=1, uniform="col")
        cols = [tk.Frame(inner, bg=BG), tk.Frame(inner, bg=BG)]
        cols[0].grid(row=0, column=0, sticky="nsew", padx=(16, 6), pady=14)
        cols[1].grid(row=0, column=1, sticky="nsew", padx=(6, 16), pady=14)
        self.sv = {}
        c = self.cfg

        def sec(col, title, subtitle, accent):
            card = ui.Card(cols[col], title, subtitle=subtitle, accent=accent)
            card.pack(fill="x", pady=(0, 12))
            return card.body

        def boolv(k):
            self.sv[k] = tk.BooleanVar(value=bool(c.get(k)))
            return self.sv[k]

        def strv(k):
            self.sv[k] = tk.StringVar(value=str(c.get(k, "")))
            return self.sv[k]

        def row(parent, label, widget_fn, note=None):
            fr = tk.Frame(parent, bg=ui.PANEL2)
            fr.pack(fill="x", pady=3)
            lf = tk.Frame(fr, bg=ui.PANEL2)
            lf.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            tk.Label(lf, text=label, bg=ui.PANEL2, fg=FG, font=ui.font(10, "bold"), anchor="w").pack(fill="x")
            if note:
                tk.Label(lf, text=note, bg=ui.PANEL2, fg=MUTED, font=ui.font(9), anchor="w", justify="left",
                         wraplength=360).pack(fill="x")
            widget_fn(fr).pack(side="right", padx=12)

        def switch(parent, k, label, note=None):
            row(parent, label, lambda p: ui.Switch(p, boolv(k)), note)

        s = sec(0, "Karakter ve parti", "tanımlama ve isim eşleştirme", GREEN)
        row(s, "Karakter adı", lambda p: self._entry(p, strv("main_name"), 18), "boş = sol üstten okunur")
        row(s, "Normal parti sayısı", lambda p: self._spin(p, strv("ref_party"), 0, 8), "0 = otomatik")
        row(s, "Parti üyeleri", lambda p: self._entry(p, strv("party_members"), 26),
            "virgülle ayır; bozuk okunan adlar bunlara bağlanır · drop sahibi yalnız bunlardan, Party War Board'dan "
            "ve senden seçilir")
        row(s, "Diğer hesaplarım", lambda p: self._entry(p, strv("own_chars"), 26),
            "partideki kendi diğer karakterlerin, virgülle (ör. NaughtyHunter) · saatlik Telegram özetinde onların "
            "coin / drop / tahmini kazancı da yazılır ve hesaplarının toplamı verilir (altın ve pot yalnız bu "
            "bilgisayardaki karakterden okunur)")
        row(s, "Spot listesi", lambda p: self._entry(p, strv("spots"), 26),
            "üstteki Spot kutusunun seçenekleri; virgülle ayır, silmek için buradan çıkar")
        switch(s, "spot_auto", "Slotu otomatik algıla",
               "sol üstteki konumdan: aynı yerde 3 dk kalıp mob kesince o yer slot olur, Spot kutusu kendiliğinden "
               "dolar (takip başlarken boşalır); slot değişince geçmişe slot başına ayrı kayıt düşer "
               "('Bölgeleri Ayarla' 12. adım) · açıkken Spot listesi yerine algılanan slotlar kullanılır")
        row(s, "Slotlar", lambda p: self._entry(p, strv("slots"), 26),
            "Ad=Bölge:x,y; … · yeni slot mob adıyla eklenir, adını buradan değiştir (ör. Uruk Tron 2li=El Morad:430,1690)")
        row(s, "Slot yarıçapı", lambda p: self._spin(p, strv("slot_radius"), 30, 1000, 6),
            "bu uzaklığa kadar aynı slot sayılır (oyun koordinatı)")
        switch(s, "tur_auto", "Eşyaları satınca otomatik yeni tur",
               "envanterde dolu slot azalınca ve aynı anda altın artınca / town'dayken / öldükten sonra: Drop'lar "
               "sekmesi 'Bu tur'dan devam eder (oturum toplamı arkada kalır, parti üyeleri sıfırlanmaz) · "
               "1 dk 'Turu geri al' · elle: 'Yeni tur' düğmesi, Telegram /tur · envanter açık olmalı")
        row(s, "Tur için en az slot", lambda p: self._spin(p, strv("tur_min_slots"), 1, 28, 4),
            "envanterde en az bu kadar dolu slot azalırsa satış sayılır")
        row(s, "Town konumları", lambda p: self._entry(p, strv("town_spots"), 26),
            "satış yapılan yerden kendiliğinden öğrenilir (Bölge:x,y; …) · boşaltabilirsin")

        s = sec(0, "Genie", "durunca uyar", AMBER)
        switch(s, "genie_enabled", "Genie durunca uyar", "'X has stopped using Genie' sonrası süre dolarsa")
        row(s, "Bekleme süresi", lambda p: self._spin(p, strv("genie_minutes"), 1, 120), "dakika içinde yeniden başlamazsa")
        switch(s, "genie_party", "Parti üyelerinin Genie'sini de izle")

        s = sec(0, "Envanter ve altın", "envanter penceresi açık kalmalı", ui.BLUE)
        switch(s, "inv_enabled", "Envanter dolunca uyar", "dolu slotlar piksel ölçülerek sayılır")
        row(s, "Kaç boş slot kalınca", lambda p: self._spin(p, strv("inv_free"), 0, 20), "0 = tamamen dolunca")
        row(s, "Izgara sütun / satır", lambda p: self._grid_pair(p), "Knight Online: 7 × 4")
        switch(s, "gold_enabled", "Envanterdeki altını oku", "net bakiye değişimi (harcamalar dahil)")
        switch(s, "inv_msg", "Oyundaki 'envanter dolu' mesajına da bak")
        row(s, "Mesaj metni", lambda p: self._entry(p, strv("inv_keywords"), 26), "| ile ayır")

        s = sec(0, "Karakter durumu", "kendi canın, manan, ağırlık ve pot", ui.RED)
        switch(s, "self_enabled", "Kendi can / manamı oku", "sol üstteki barlar ('Bölgeleri Ayarla' 9. adım)")
        row(s, "Mana eşiği (%)", lambda p: self._spin(p, strv("self_mp_pct"), 0, 99), "0 = kapalı")
        switch(s, "weight_enabled", "Ağırlık dolunca uyar", "envanter açık olmalı (10. adım)")
        row(s, "Ağırlık eşiği (%)", lambda p: self._spin(p, strv("weight_pct"), 50, 100), "bu yüzdeye gelince")
        switch(s, "pots_enabled", "Potları oku (otomatik)",
               "'potlar' klasöründeki simgeler envanterde kendiliğinden bulunur; bölge çizmek gerekmez. Envanter açık olmalı.")
        row(s, "Kullanım süresi (dk)", lambda p: self._entry(p, strv("pots_every"), 24),
            "bir basışın süresi, ör. Wolf=2, Genie=120 → kalan süre = adet × süre")
        row(s, "Pot fiyatları", lambda p: self._entry(p, strv("pots_price"), 24),
            "harcanan pot / Genie kazancından düşülür (net kazanç), ör. 1920 MP DC=1500, 720 HP=900, Genie=..., "
            "Genie Hammer=..., Wolf=... · slottan düşen bedava pota fiyat yazma · boş = düşülmez · alım harcama sayılmaz")
        switch(s, "market_enabled", "Genie fiyatlarını pazardan al",
               "oyun pazarındaki satış ilanlarından (enucuzgb.com, coin): aynı satıcının aynı fiyatlı ilanları teke "
               "indirilir, uç değerler atılır · takip başındaki fiyat o oturum için sabitlenir · "
               "Pot fiyatları'na elle yazdığın fiyat önceliklidir")
        row(s, "Pazar sunucusu", lambda p: self._entry(p, strv("market_server"), 12), "ör. CARNAC · boş = pazara bakılmaz")
        row(s, "Pazar eşyaları", lambda p: self._entry(p, strv("market_items"), 26),
            "Potlar'daki ad=pazardaki ad/paket adedi, ör. Genie=Spirit of Genie/10, Genie Hammer=Genie Hammer/30 · "
            "pazardaki ilan paket fiyatıdır; tane tane harcandığı için masrafta paket fiyatı adede bölünür")
        self.sv["market_mode"] = tk.StringVar(value=c.get("market_mode", "medyan"))
        row(s, "Pazar fiyatı", lambda p: ui.Segmented(p, self.sv["market_mode"],
                                                      [("medyan", "Medyan", "#2f6fed"), ("ortalama", "Ortalama", "#2f6fed")]),
            "medyan tuzak / aşırı ilanlardan etkilenmez")

        def market_lbl(p):
            self.lbl_market = tk.Label(p, text=self._market_label(), bg=ui.PANEL2, fg=FG, font=ui.font(9),
                                       justify="right", anchor="e")
            return self.lbl_market
        switch(s, "market_items_auto", "Değerli eşyaların fiyatı da pazardan",
               "'Değerli' işaretli eşyalar için pazardaki en düşük satış ve en yüksek alış ilanı alınır; pazarda yoksa "
               "listedeki fiyat kalır · takip başındaki fiyat o oturum için sabitlenir")
        self.sv["market_item_mode"] = tk.StringVar(value=c.get("market_item_mode", "satis"))
        row(s, "Drop değeri", lambda p: ui.Segmented(p, self.sv["market_item_mode"],
                                                     [("satis", "Satış", "#2f6fed"), ("alis", "Alış", "#2f6fed"),
                                                      ("orta", "Orta", "#2f6fed")]),
            "Satış: en düşük satış ilanı (varsayılan) · Alış: en yüksek alış teklifi (çok düşük teklifler olabilir) · "
            "Orta: ikisinin ortalaması · pazarda düz adıyla yoksa '(+1)' ilanları kullanılır (silah droplarının çoğu +1)")
        row(s, "Son pazar fiyatları", market_lbl, "kaydedince ~1 dk içinde yenilenir · Telegram: /fiyat")

        s = sec(1, "Uyarılar", "acil durum bildirimleri", ui.RED)
        switch(s, "alarm_dead", "Karakter ölünce", "kırmızı şerit + ses + görev çubuğu")
        switch(s, "alarm_dc", "Bağlantı kopunca (DC)")
        switch(s, "alarm_party", "Parti kişi sayısı azalınca")
        switch(s, "party_change_enabled", "Parti üyesi katılınca / ayrılınca",
               "ad ad bildirir (coin paylaşımı değişir); Telegram'a da gider, alarm çalmaz")
        switch(s, "alarm_game", "Oyun penceresi kapanınca / çökünce")
        switch(s, "valuable_enabled", "Değerli drop düşünce", "Eşyalar'da ★ Değerli işaretli olanlar")
        self.sv["valuable_scope"] = tk.StringVar(value=c.get("valuable_scope", "all"))
        row(s, "Değerli drop kimin için", lambda p: ui.Segmented(p, self.sv["valuable_scope"],
                                                                 [("all", "Partide herkes", "#2f6fed"), ("me", "Sadece ben", "#2f6fed")]))
        switch(s, "stall_enabled", "Kazanç durunca uyar (takılma)", "belirtilen süre hiç coin / drop gelmezse")
        row(s, "Takılma süresi (dk)", lambda p: self._spin(p, strv("stall_min"), 2, 120), "karakter takıldı, mob bitti, Genie durdu…")
        switch(s, "dry_enabled", "Değerli drop uzun süredir gelmeyince",
               "geçmişe göre bu mobda değerli drop normalde ne sıklıkla düşüyorsa, o sürenin X katı geçince bildirir "
               "(en az 30 dk; o mobda en az 5 değerli drop kaydı gerekir)")
        row(s, "Değerli sayılan fiyat", lambda p: self._entry(p, strv("dry_value"), 12),
            "bu fiyat ve üstü (★ Değerli işaretliler her zaman) · 0 = sadece işaretliler")
        row(s, "Kaç katı", lambda p: self._spin(p, strv("dry_mult"), 2, 10), "normal aralığın kaç katı geçince")

        s = sec(1, "Yabancı oyuncu (KS)", "kazancın düşerken yakında tanımadığın biri varsa", AMBER)
        switch(s, "stranger_enabled", "KS uyarısı",
               "sol alttaki 'Location' listesi okunur ('Bölgeleri Ayarla' 11. adım) · uyarı ekran görüntüsüyle "
               "Telegram'a da gider")
        self.sv["stranger_mode"] = tk.StringVar(value=c.get("stranger_mode", "ks"))
        row(s, "Ne zaman uyarsın", lambda p: ui.Segmented(p, self.sv["stranger_mode"],
                                                          [("ks", "Kazancım düşünce", "#2f6fed"),
                                                           ("all", "Her yabancı gelince", "#2f6fed")]),
            "Kazancım düşünce: son X dk'da kesilen mob normalin altına inerken yakında yabancı varsa (etraftaki "
            "farmcılar uyarı çaldırmaz; gelen yabancılar olay listesine yazılır)")
        row(s, "Kazanç düşüşü (%)", lambda p: self._spin(p, strv("ks_drop_pct"), 30, 95),
            "son X dk'daki mob sayısı normalin bu yüzdesinin altına inerse · 60 = %40 düşüş")
        row(s, "Bakılan süre (dk)", lambda p: self._spin(p, strv("ks_window_min"), 5, 60),
            "son kaç dakikaya bakılır · normal hız ondan önceki 30-60 dk'dan ölçülür (takibin ilk ~45 dk'sında çalışmaz)")
        row(s, "Tanıdıklar", lambda p: self._entry(p, strv("stranger_known"), 26),
            "virgülle; kendin ve parti üyelerin zaten tanıdık · Telegram'dan /tanidik Ad ile de eklenir")
        row(s, "Başlangıçta öğren (sn)", lambda p: self._spin(p, strv("stranger_learn_sec"), 0, 600),
            "takip başlarken bu süre içinde etrafta olanlar tanıdık sayılır · 0 = kapalı")
        row(s, "Yeniden uyar (dk)", lambda p: self._spin(p, strv("stranger_repeat_min"), 1, 240),
            "aynı kişi gidip bu kadar dakika sonra dönerse yeniden uyar")
        row(s, "Uyarı arası en az (dk)", lambda p: self._spin(p, strv("stranger_gap_min"), 0, 60),
            "kalabalık spotta mesaj yağmasın: arada gelenler sonraki mesajda toplanır · 0 = hemen")

        s = sec(1, "Ekran görüntüsü", "olay anının kaydı", PURPLE)
        switch(s, "shots_enabled", "Uyarı anında kaydet")
        switch(s, "shots_valuable", "Değerli dropta kaydet")

        s = sec(1, "Zamanlayıcı", "otomatik başlat / durdur", ui.CYAN)
        row(s, "Otomatik başlat", lambda p: self._entry(p, strv("sched_start"), 7), "SS:DD (ör. 01:30), boş = kapalı")
        row(s, "Otomatik durdur", lambda p: self._entry(p, strv("sched_stop"), 7), "SS:DD, boş = kapalı")
        row(s, "Şu kadar saat sonra durdur", lambda p: self._spin(p, strv("stop_after_h"), 0, 48), "0 = kapalı")
        row(s, "En kısa rapor (dk)", lambda p: self._spin(p, strv("report_min_min"), 0, 240),
            "bundan kısa takipte rapor, geçmiş kaydı ve Telegram bitiş özeti oluşmaz · slot parçası bundan kısaysa "
            "yanındaki slota katılır · 0 = hep oluştur")

        s = sec(1, "Telegram", "uyarılar telefona mesaj + ekran görüntüsü olarak gelsin", ui.BLUE)
        switch(s, "tg_enabled", "Telegram bildirimi", "@BotFather → /newbot → token'ı aşağıya yapıştır → Bağlan")
        row(s, "Bot token", lambda p: self._entry(p, strv("tg_token"), 26))
        row(s, "Sohbet no", lambda p: self._entry(p, strv("tg_chat"), 14), "Bağlan düğmesi kendisi doldurur")
        switch(s, "tg_alarm", "Uyarıları gönder", "ölüm, DC, parti, envanter, Genie, can")
        switch(s, "tg_valuable", "Değerli drop'ları gönder")
        switch(s, "tg_photo", "Ekran görüntüsüyle gönder")
        switch(s, "tg_commands", "Komutlara yanıt ver", "/durum /goruntu /pot /yakin /ozet /gun /hafta /rapor /duraklat /devam")
        row(s, "Özet aralığı (dk)", lambda p: self._spin(p, strv("tg_summary_min"), 0, 720), "her X dk kazanç özeti · 0 = kapalı")
        row(s, "Hatırlatma (dk)", lambda p: self._spin(p, strv("tg_repeat_min"), 0, 120),
            "ölüm / DC / oyun kapalı / takılma sürerse X dk'da bir yeniden · 0 = kapalı")

        def quiet(p):
            fr = tk.Frame(p, bg=ui.PANEL2)
            self._entry(fr, strv("tg_quiet_start"), 6).pack(side="left")
            tk.Label(fr, text="–", bg=ui.PANEL2, fg=MUTED).pack(side="left", padx=4)
            self._entry(fr, strv("tg_quiet_end"), 6).pack(side="left")
            return fr
        row(s, "Sessiz saatler", quiet, "SS:DD–SS:DD (ör. 00:30–08:00): bu arada sadece ölüm, DC, oyun kapanması ve "
                                        "kendi canın sesli gelir; diğerleri sessiz · boş = kapalı")
        switch(s, "tg_end_summary", "Takip bitince özet gönder")
        switch(s, "tg_daily", "Gün sonu özeti", "her gün aşağıdaki saatte bir önceki günün özeti (süre, kazanç, pot, "
                                               "en iyi slot); program o saatte kapalıysa açılınca gelir")
        switch(s, "tg_weekly", "Haftalık özet (grafikli)", "pazartesi: geçen haftanın gün gün kazanç grafiği ve özeti")
        row(s, "Özet saati", lambda p: self._entry(p, strv("tg_daily_time"), 7), "SS:DD · 00:00 = gece yarısı")


        s = sec(1, "Sistem", "okuma ve uygulama", MUTED)
        switch(s, "tray_enabled", "Küçültünce sistem tepsisine gizle")
        switch(s, "autostart", "Windows açılınca başlat (tepside)")
        switch(s, "update_check", "Açılışta yeni sürüm var mı bak", "depodaki son sürümle karşılaştırır")
        switch(s, "items_sync", "Eşya fiyatlarını ortak listeden al",
               "açılışta depodaki esyalar.json'dan yeni eşyalar ve değişen fiyatlar gelir; kendi değiştirdiklerin korunur")
        switch(s, "price_ask", "Takip bitince fiyatsız eşyaları sor", "'Durdur ve Rapor'a basınca açılır")
        switch(s, "price_pr", "Fiyat değişikliklerimi PR olarak gönder",
               "takip bitince ve program kapanırken: değiştirdiğin / eklediğin eşyalar depoya Değişiklik İsteği olarak "
               "gider (açık PR'ın varsa o güncellenir); birleştirmeyi depo sahibi yapar")

        def token_entry(p):
            e = self._entry(p, strv("price_pr_token"), 26)
            e.configure(show="•")
            return e
        row(s, "Fiyat PR token", token_entry,
            "git.uxidee.com → Ayarlar → Uygulamalar → yalnızca 'repository' yetkili token; ko_takip.json'da saklanır")
        switch(s, "status_file", "Canlı durum dosyası (durum.json)", "Claude gece takibinde bunu okuyabilir")
        switch(s, "save_lines", "Okunan tüm satırları dosyaya yaz", "teşhis için")
        switch(s, "debug_record", "Teşhis kaydı (mesaj kutusu kareleri)",
               "her oturumun ilk ~5 dk'sı Raporlar\\teshis_log'a; 130 MB'a kadar yer kaplayabilir")
        self.sv["capture"] = tk.StringVar(value=dict(CAPTURE_MODES).get(c.get("capture"), CAPTURE_MODES[0][1]))
        row(s, "Görüntü kaynağı", lambda p: ttk.Combobox(p, textvariable=self.sv["capture"], state="readonly", width=28,
                                                          values=[x[1] for x in CAPTURE_MODES]))
        row(s, "Okuma hızı (kare/sn)", lambda p: self._spin(p, strv("fps"), 1, 6), "yüksek = daha çok işlemci")

        def win_picker(p):
            fr = tk.Frame(p, bg=ui.PANEL2)
            self.cmb_win = ttk.Combobox(fr, textvariable=strv("game_title"), width=22)
            self.cmb_win.pack(side="left")
            ui.Btn(fr, "Listele", self._list_windows).pack(side="left", padx=(6, 0))
            return fr
        row(s, "Oyun penceresi", win_picker, "boş = otomatik (KnightOnline.exe)")

    def _grid_pair(self, p):
        fr = tk.Frame(p, bg=ui.PANEL2)
        self.sv["inv_cols"] = tk.StringVar(value=str(self.cfg.get("inv_cols", 7)))
        self.sv["inv_rows"] = tk.StringVar(value=str(self.cfg.get("inv_rows", 4)))
        self._spin(fr, self.sv["inv_cols"], 1, 12, 3).pack(side="left")
        tk.Label(fr, text="×", bg=ui.PANEL2, fg=MUTED).pack(side="left", padx=4)
        self._spin(fr, self.sv["inv_rows"], 1, 10, 3).pack(side="left")
        return fr

    # ------------------------------------------------------------ ayarlar
    def _settings_save(self):
        c, sv = dict(self.cfg), self.sv
        try:
            for k in ("ref_party", "genie_minutes", "stop_after_h", "report_min_min", "fps",
                      "inv_free", "inv_cols", "inv_rows", "self_mp_pct", "weight_pct",
                      "stall_min", "tg_summary_min", "tg_repeat_min", "stranger_learn_sec",
                      "stranger_repeat_min", "stranger_gap_min", "ks_drop_pct", "ks_window_min", "slot_radius",
                      "dry_value", "dry_mult", "tur_min_slots"):
                c[k] = int(str(sv[k].get()).strip().replace(".", "").replace(" ", "") or 0)
            for k in ("sched_start", "sched_stop", "tg_quiet_start", "tg_quiet_end", "tg_daily_time"):
                v = sv[k].get().strip()
                if v and not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", v):
                    raise ValueError("Saat SS:DD biçiminde olmalı (ör. 01:30): %s" % v)
                c[k] = v.zfill(5) if v else ""
        except ValueError as e:
            messagebox.showerror("KO Takip", str(e) if "Saat" in str(e) else "Sayı alanlarına sadece rakam yaz.")
            return
        for k, v in sv.items():
            if isinstance(v, tk.BooleanVar):
                c[k] = bool(v.get())
        for k in ("main_name", "inv_keywords", "game_title", "party_members", "own_chars", "spots", "tg_token", "tg_chat",
                  "pots_every", "stranger_known", "slots", "price_pr_token", "pots_price",
                  "market_server", "market_items", "town_spots"):
            c[k] = sv[k].get().strip()
        c["valuable_scope"] = sv["valuable_scope"].get()
        c["stranger_mode"] = sv["stranger_mode"].get()
        c["market_mode"] = sv["market_mode"].get()
        c["market_item_mode"] = sv["market_item_mode"].get()
        c["market_server"] = c["market_server"].upper()
        c["capture"] = {t: m for m, t in CAPTURE_MODES}.get(sv["capture"].get(), "auto")
        old_auto = self.cfg.get("autostart")
        self.cfg.update(c)                       # aynı sözlük: çalışan takip yeni değerleri hemen görür
        save_cfg_file(self.cfg)
        self.cfg.update(core.load_config(CFG_PATH))     # 4.2: sınır dışı değerler (ör. eşik 0) düzeltilsin
        if bool(old_auto) != bool(self.cfg["autostart"]):
            if not set_autostart(self.cfg["autostart"]):
                messagebox.showwarning("KO Takip", "Windows açılışında başlatma ayarlanamadı (ayrıntı: hata_kaydi.txt).")
        self._setup_tray()
        self.cmb_spot.configure(values=self._spot_values())
        self.lbl_set.config(text="Kaydedildi %s" % datetime.datetime.now().strftime("%H:%M:%S"))
        self.last_version = -1

    # ------------------------------------------------------------ eşyalar
    def _fill_items(self):
        self.items_tree.delete(*self.items_tree.get_children())
        q = self.item_search.get().casefold() if hasattr(self, "item_search") else ""
        f = getattr(self, "item_filter", "all")
        cnt = {"all": 0, "valuable": 0, "normal": 0, "junk": 0}
        info = self.market.info() if getattr(self, "market", None) is not None else {}
        esya = info.get("_esya") or {}
        for n in sorted(self.itemdb.items, key=str.lower):
            v = self.itemdb.items[n]
            kind = "valuable" if v["valuable"] else ("junk" if v.get("junk") else "normal")
            cnt[kind] += 1
            cnt["all"] += 1
            if (f != "all" and kind != f) or (q and q not in n.casefold()):
                continue
            label = {"valuable": "★ DEĞERLİ", "junk": "DEĞERSİZ", "normal": "NORMAL"}[kind]
            earn = "—" if kind == "junk" else ("✗ hariç" if v.get("noearn") else "✓ dahil")
            self.items_tree.insert("", "end", iid=n, values=(n, label, earn,
                                                             core.fmt_coin(v["price"]) if v["price"] else "—",
                                                             self._market_cell(esya.get(n.lower()))),
                                   tags=(kind,) + (("noearn",) if v.get("noearn") and kind != "junk" else ()))
        for k, c in getattr(self, "ichips", {}).items():
            c.set(count=cnt[k])
        if getattr(self, "lbl_items_market", None) is not None:
            self.lbl_items_market.config(text=self._items_market_text(info))

    @staticmethod
    def _market_cell(m):
        """4.8: Eşyalar listesindeki pazar sütunu: 'S 10.4M · A 9.6M (+1)'."""
        if not m:
            return "—"
        if m.get("elle"):
            return "%s (elle · Telegram)" % core.fmt_coin(m["sell"])           # 4.8: /fiyat ile yazıldı
        if not m.get("sell") and not m.get("buy"):
            return "pazarda ilan yok"
        parts = []
        if m.get("sell"):
            parts.append("S %s" % core.fmt_coin(m["sell"]))
        if m.get("buy"):
            parts.append("A %s" % core.fmt_coin(m["buy"]))
        return " · ".join(parts) + (" (%s)" % m["var"] if m.get("var") else "")

    def _items_market_text(self, info):
        srv = (self.cfg.get("market_server") or "").strip()
        if not self.cfg.get("market_enabled") or not srv:
            return "Pazar fiyatı kapalı (Ayarlar → Karakter durumu → Pazar sunucusu)"
        if getattr(self, "market", None) is not None and self.market.busy:
            return "Pazar (%s): çekiliyor…" % srv
        t = info.get("_t")
        n = len(info.get("_esya") or {})
        if not t:
            return "Pazar (%s): henüz çekilmedi" % srv
        mode = {"satis": "satış", "alis": "alış", "orta": "orta"}.get(self.cfg.get("market_item_mode", "satis"), "satış")
        return ("Pazar (%s) · son çekim %s · %d değerli eşya · drop değeri: %s · S = en düşük satış, A = en yüksek alış"
                % (srv, datetime.datetime.fromtimestamp(t).strftime("%d.%m %H:%M"), n, mode))

    def _items_market_fetch(self):
        """4.8: 'Pazardan şimdi çek' — 6 saati beklemeden."""
        if not self.cfg.get("market_enabled") or not (self.cfg.get("market_server") or "").strip():
            messagebox.showinfo("KO Takip", "Pazar fiyatı kapalı ya da sunucu yazılmadı (Ayarlar → Karakter durumu).")
            return
        self._market_force = True
        self._market_tick()
        self.lbl_items_market.config(text=self._items_market_text({}))

    def _items_set_earn(self, on):
        """4.8: seçili eşyaları kazanca dahil et / etme (hemen kaydedilir, süren takibe de uygulanır)."""
        sel = [n for n in self.items_tree.selection() if n in self.itemdb.items]
        if not sel:
            messagebox.showinfo("KO Takip", "Önce listeden eşya seç (Ctrl / Shift ile birden çok).")
            return
        for n in sel:
            self.itemdb.set_noearn(n, not on)
        self._items_changed()
        keep = [n for n in sel if self.items_tree.exists(n)]
        if keep:
            self.items_tree.selection_set(keep)
            self.items_tree.see(keep[0])
        self.lbl_items_sel.config(text="%d eşya kazanca %s" % (len(sel), "dahil edildi" if on else "dahil değil"))

    def _item_selected(self, _e=None):
        sel = self.items_tree.selection()
        if not sel:
            return
        n = sel[0]
        v = self.itemdb.items.get(n)
        if not v:
            return
        self._item_sel = n
        self.var_iname.set(n)
        self.var_iprice.set(str(v["price"]) if v["price"] else "")
        self.var_ikind.set("valuable" if v["valuable"] else ("junk" if v.get("junk") else "normal"))
        self.var_iearn.set("haric" if v.get("noearn") else "dahil")
        m = ((self.market.info().get("_esya") or {}).get(n.lower())) if getattr(self, "market", None) else None
        if m:
            t = datetime.datetime.fromtimestamp(m["t"]).strftime("%d.%m %H:%M") if m.get("t") else ""
            self.lbl_imarket.config(text="Pazar: %s · %s" % (self._market_cell(m), t))
        else:
            self.lbl_imarket.config(text="Pazar: — (yalnız ★ Değerli eşyalar pazardan çekilir)" if not v["valuable"]
                                    else "Pazar: henüz çekilmedi")
        if len(sel) > 1:
            self.lbl_items_sel.config(text="%d eşya seçili" % len(sel))

    def _item_clear(self):
        self._item_sel = None
        self.items_tree.selection_remove(self.items_tree.selection())
        self.var_iname.set("")
        self.var_iprice.set("")
        self.var_ikind.set("normal")
        self.var_iearn.set("dahil")
        self.lbl_imarket.config(text="")

    def _items_changed(self):
        try:
            self.itemdb.save()
        except Exception:
            log_error("eşya kaydı", traceback.format_exc())
            messagebox.showerror("KO Takip", "Eşya listesi kaydedilemedi.")
        if self.worker:
            self.worker.tracker.update_itemdb(self.itemdb.copy())
        self._fill_items()
        self.last_version = -1
        if self.worker:
            self._refresh(self.worker.tracker.snapshot(), force=True)
        self._drop_selected()

    def _item_save(self):
        name = self.var_iname.get().strip()
        if not name:
            messagebox.showinfo("KO Takip", "Eşya adını yaz.")
            return
        try:
            price = itemdb.parse_price(self.var_iprice.get())
        except ValueError as e:
            messagebox.showerror("KO Takip", str(e))
            return
        old = self._item_sel if self._item_sel in self.itemdb.items else None
        kind = self.var_ikind.get()
        name = self.itemdb.set(name, price, kind == "valuable", old_name=old, junk=kind == "junk",
                               noearn=self.var_iearn.get() == "haric")
        self._items_changed()
        self._item_sel = name
        if self.items_tree.exists(name):
            self.items_tree.selection_set(name)
            self.items_tree.see(name)

    def _item_delete(self):
        n = self._item_sel
        if not n or n not in self.itemdb.items:
            return
        if messagebox.askyesno("KO Takip", "'%s' listeden silinsin mi?" % n):
            self.itemdb.delete(n)
            self._items_changed()
            self._item_clear()

    def _unk_selected(self):
        sel = self.unk_list.curselection()
        return self.unk_list.get(sel[0]).strip() if sel else None

    def _unk_as_new(self):
        u = self._unk_selected()
        if not u:
            messagebox.showinfo("KO Takip", "Önce alttaki listeden bir ad seç.")
            return
        self._item_clear()
        self.var_iname.set(u)
        messagebox.showinfo("KO Takip", "Adı düzeltip (gerekirse) fiyatını yaz ve 'Kaydet'e bas.")

    def _unk_link(self):
        u = self._unk_selected()
        target = self._item_sel
        if not u or not target:
            messagebox.showinfo("KO Takip", "Alttan tanınmayan adı, üstteki listeden de doğru eşyayı seç.")
            return
        self.itemdb.add_alias(target, u)
        self._items_changed()
        messagebox.showinfo("KO Takip", "'%s' artık '%s' olarak sayılacak." % (u, target))

    # ------------------------------------------------------------ geçmiş
    def _hist_filtered(self):
        """4.8: Geçmiş sekmesindeki filtreler (dönem, spot, eşya / mob araması)."""
        per = self.hist_period.get() if hasattr(self, "hist_period") else "all"
        if per == "all":
            lim = 0
        elif per == "1":
            lim = datetime.datetime.combine(datetime.date.today(), datetime.time()).timestamp()
        else:
            lim = time.time() - int(per) * 86400
        spot = self.hist_spot.get() if hasattr(self, "hist_spot") else "Tüm spotlar"
        q = self.hist_search.get().casefold() if hasattr(self, "hist_search") else ""
        out = []
        for s in self.history.sessions:
            if s.get("start", 0) < lim:
                continue
            if spot != "Tüm spotlar" and (s.get("spot") or "(adsız)") != spot:
                continue
            if q and q not in (s.get("mob") or "").casefold() and q not in (s.get("spot") or "").casefold() and not any(
                    q in lab.casefold() for d in (s.get("items") or {}).values() for lab in d):
                continue
            out.append(s)
        return out

    def _fill_history(self):
        self.hist_tree.delete(*self.hist_tree.get_children())
        ses = self._hist_filtered()
        if hasattr(self, "cmb_hist_spot"):
            sp = sorted({s.get("spot") or "(adsız)" for s in self.history.sessions}, key=str.casefold)
            self.cmb_hist_spot.configure(values=["Tüm spotlar"] + sp)
            self.lbl_hist_n.config(text="%d / %d oturum" % (len(ses), len(self.history.sessions)))
        for s in reversed(ses):
            dur = max(1, s.get("duration", 1))
            c = s.get("counts", {})
            ev = ", ".join("%d %s" % (c[k], v) for k, v in (("dead", "ölüm"), ("dc", "DC"), ("can", "can"), ("degerli", "değerli")) if c.get(k))
            self.hist_tree.insert("", "end", iid=s["id"], values=(
                datetime.datetime.fromtimestamp(s["start"]).strftime("%d.%m %H:%M"), s.get("spot") or "—",
                core._hms(dur), core.fmt_coin(s.get("coins", 0)), core.fmt_coin(s.get("value_main", s.get("value_total", 0))),
                core.fmt_coin(s.get("value_main", s.get("value_total", 0)) * 3600.0 / dur), ev or "—"))
        self.spot_tree.delete(*self.spot_tree.get_children())
        for spot, a in itemdb.spot_stats(ses).items():
            if spot == "(adsız)":
                continue                                  # 4.8: adı belli olmayan spot karşılaştırmada yok
            sec = max(1, a["sec"])
            self.spot_tree.insert("", "end", values=(spot, a["n"], core._hms(sec), core.fmt_coin(a["value"] * 3600.0 / sec),
                                                     core.fmt_coin(a["coins"] * 3600.0 / sec), a["dead"]))
        self.cmb_spot.configure(values=self._spot_values())
        if hasattr(self, "an_k") and self.nb.current() == "Analiz":
            self._fill_analysis()

    def _hist_sel(self):
        sel = self.hist_tree.selection()
        return self.history.get(sel[0]) if sel else None

    def _hist_open(self):
        s = self._hist_sel()
        if not s:
            return
        p = self._report_path(s.get("report"))
        if p:
            open_path(p)
        else:
            messagebox.showinfo("KO Takip", "Bu oturumun rapor dosyası bulunamadı (Raporlar klasöründe %s yok)."
                                % (os.path.basename(s.get("report") or "") or "rapor"))

    @staticmethod
    def _report_path(base):
        """4.8: geçmişteki rapor yolu. Program klasörü taşındıysa (ör. masaüstüne) kayıttaki tam yol eskir:
        aynı adlı rapor bu programın Raporlar klasöründe aranır. Önce .html, yoksa .txt."""
        if not base:
            return None
        name = os.path.basename(base.replace("\\", os.sep).replace("/", os.sep))
        for b in (base, os.path.join(REPORT_DIR, name)):
            for ext in (".html", ".txt"):
                if os.path.exists(b + ext):
                    return b + ext
        return None

    def _hist_rename(self):
        s = self._hist_sel()
        if not s:
            messagebox.showinfo("KO Takip", "Önce listeden bir oturum seç.")
            return
        name = simpledialog.askstring("KO Takip", "Spot adı:", initialvalue=s.get("spot", ""), parent=self)
        if name is not None:
            self.history.rename(s["id"], name)
            self._fill_history()

    def _hist_delete(self):
        s = self._hist_sel()
        if s and messagebox.askyesno("KO Takip", "Bu oturum geçmişten silinsin mi? (rapor dosyaları kalır)"):
            self.history.delete(s["id"])
            self._fill_history()

    # ------------------------------------------------------------ kontrol
    def _warn(self, msg, quiet):
        if quiet:
            self.add_event(msg, "warn")
            self.set_banner("⚠ " + msg, "#1b1b1b", WARN)
        else:
            messagebox.showwarning("KO Takip", msg)

    def _required_regions(self):
        req = ["log", "board", "alert", "hud"]
        if self.cfg.get("genie_enabled"):
            req.append("chat")
        if self.cfg.get("inv_enabled"):
            req.append("inventory")
        for opt, k in (("self_enabled", "self_hp"), ("weight_enabled", "weight")):
            if self.cfg.get(opt):
                req.append(k)
        return req

    def start(self, quiet=False):
        if self.worker:
            return True
        if not core.tesseract_version():
            self._warn("Tesseract OCR bulunamadı ya da çalışmıyor. Kur_ve_Baslat.bat'ı tekrar çalıştır.", quiet)
            return False
        if self.cfg.get("spot_auto", True):          # 4.4: Spot boş başlar, slot algılanınca kendiliğinden dolar
            self._spot_placeholder(False)
            self.var_spot.set("")
            self._spot_placeholder(True)
            self.cfg["spot"] = ""
        else:
            self._spot_commit()
            self.cfg["spot"] = self._spot_name()
        try:
            fr, warn, src, found = grab_game(self.cfg)
        except Exception:
            log_error("başlangıç yakalama", traceback.format_exc())
            fr, warn, src, found = None, "Görüntü alınamadı", "-", False
        if fr is None:
            self._warn("%s — oyunu aç (küçültülmüş olmasın) ve tekrar dene." % warn, quiet)
            return False
        H, W = fr.shape[:2]
        bad = [core.REGION_NAMES[k] for k in self._required_regions() if core.clamp_box(self.cfg["regions"].get(k), W, H) is None]
        if bad:
            self._warn("Şu bölgeler oyun görüntüsünün dışında ya da çok küçük: %s. 'Bölgeleri Ayarla' ile yeniden çiz "
                       "(ya da o özelliği Ayarlar'dan kapat)." % ", ".join(bad), quiet)
            return False
        save_cfg_file(self.cfg)
        self.tree.delete(*self.tree.get_children())
        self.ttree.delete(*self.ttree.get_children())
        self.events_live.delete(0, "end")
        self._coin_feed_t = 0
        self.alarm = None
        self.last_version = -1
        self.worker = Worker(self.cfg, self.q, self.itemdb.copy())
        self.worker.tracker.market_prices = self.market.prices(self.cfg) if self.cfg.get("market_enabled") else {}
        self.worker.tracker.market_item_prices = self._market_items_now()
        # 4.7.3: her Başlat'ta pazardan güncel veri (gelince bu takibe uygulanır; o ana kadar son bilinen fiyat)
        self._market_force = True
        self._market_apply_until = time.time() + 120
        self._market_tick()
        self.started_at = time.time()
        self.last_autosave = time.time()
        self._sum_base, self._remind = None, {}
        self._dry_note = None
        try:
            self._apply_resume(quiet)            # 4.8: güncellemeden önceki takip kaldığı yerden
        except Exception:
            log_error("takibe devam", traceback.format_exc())
        self.worker.start()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_pause.config(state="normal", text="❚❚  Duraklat")
        self.btn_tur.config(state="normal")
        self.btn_cal.config(state="disabled")
        self._running_text = None
        self._pill("● ÇALIŞIYOR", GREEN, "#10281d")
        self.set_banner("Takip çalışıyor…")
        self.add_event("Takip başladı%s (%s)" % (" · " + self.cfg["spot"] if self.cfg["spot"] else "",
                                                "oyun penceresi bulundu" if found else "oyun penceresi bulunamadı, ekrandan okunacak"), "info")
        return True

    def _finish_worker(self):
        w = self.worker
        if not w:
            return None
        w.stop()
        w.join(timeout=10)
        w.tracker.finish()
        self.worker = None
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.btn_pause.config(state="disabled", text="❚❚  Duraklat")
        self.btn_tur.config(state="disabled")
        self._show_tur_undo(False)
        self._pill("● HAZIR", AMBER, "#2a2112")
        self.btn_cal.config(state="normal")
        self.alarm = None
        if self.cfg.get("status_file", True):
            try:
                tracker.write_status(STATUS_PATH, w.tracker.status_dict(False))
            except Exception:
                log_error("durum dosyası", traceback.format_exc())
        return w.tracker

    def stop(self, show=True, ask=False):
        tr = self._finish_worker()
        if not tr:
            return
        self._end_session(tr, show, ask)

    # ------------------------------------------------- 4.8: takibe devam (güncelleme)
    def _save_resume(self, tr, reason="guncelleme"):
        """Süren takibi devam.json'a yazar (yeni süreç _apply_resume ile kaldığı yerden sürdürür). True = yazıldı."""
        try:
            data = {"surum": core.VERSION, "neden": reason, "tracker": tr.export_state(),
                    "app": {"sum_base": self._sum_base, "started_at": self.started_at}}
            tmp = RESUME_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, RESUME_PATH)
            return True
        except Exception:
            log_error("takibe devam kaydı", traceback.format_exc())
            return False

    def _load_resume(self):
        try:
            with open(RESUME_PATH, encoding="utf-8") as f:
                d = json.load(f)
            return d if (d.get("tracker") or {}).get("started") else None
        except (OSError, ValueError):
            return None

    def _drop_resume(self):
        try:
            os.remove(RESUME_PATH)
        except OSError:
            pass

    RESUME_ASK_SEC = 1800       # devam kaydı bundan eskiyse (ör. güncellemeden sonra oyun açılmadı) sorulur

    def _resume_state(self, quiet):
        """Sürdürülecek durum: (tracker durumu, app durumu, açıklama) ya da (None, None, None).
        1) devam.json (bu sürümün güncellemesi: birebir); 2) güncellemeden hemen sonra geçmişteki son takip
        (önceki sürüm güncellemede takibi bitirip geçmişe / rapora yazar: toplamlar birebir, zamanlar yaklaşık)."""
        d = self._load_resume()
        if d:
            st = d["tracker"]
            age = time.time() - float(st.get("saved") or 0)
            if age > self.RESUME_ASK_SEC and not quiet:
                act = int(st.get("active") or 0)
                q = ("Güncellemeden önce süren bir takip kaydedilmiş:\nbaşlangıç %s · süre %s · %s coin\n\n"
                     "Kaldığı yerden devam edilsin mi?\n(Hayır: o takip rapora ve geçmişe yazılır, yeni takip başlar.)" % (
                         datetime.datetime.fromtimestamp(st["started"]).strftime("%d.%m %H:%M"), core._hms(act),
                         core.fmt_coin(st.get("coins") or 0)))
                if not messagebox.askyesno("KO Takip — takibe devam", q):
                    self._finish_saved(st)
                    return None, None, None
            elif age > self.RESUME_ASK_SEC:
                return None, None, None             # kendiliğinden başlatmada eski kayıt sorulmadan sürdürülmez
            self._drop_resume()
            return st, d.get("app") or {}, "güncellemeden önceki takip"
        if self._after_update:
            self._after_update = False
            parts = tracker.session_parts(self.history.sessions, within=900)
            if parts:
                text = ""
                rep = parts[0].get("report") or ""
                try:
                    with open(rep + ".txt", encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    pass
                return tracker.state_from_history(parts, text), None, "önceki sürümün kaydettiği takip"
        return None, None, None

    def _apply_resume(self, quiet):
        st, app, what = self._resume_state(quiet)
        if not st:
            return
        tr = self.worker.tracker
        tr.import_state(st)
        s = tr.snapshot()
        if app and app.get("sum_base"):
            self._sum_base = app["sum_base"]                 # saatlik özet kaldığı saatten sürer
            self.started_at = app.get("started_at") or self.started_at
        else:
            self._summary_text(s, reset=True)                # sonraki saatlik özet yalnız bundan sonrasını yazar
        self.cfg["spot"] = s.get("slot") or self.cfg.get("spot", "")
        msg = "Takip kaldığı yerden sürüyor (%s): süre %s · coin %s · tahmini kazancın %s" % (
            what, core._hms(s.get("active_sec", 0)), core.fmt_coin(s["coins"]), core.fmt_coin(s["value_me"]))
        self.add_event(msg, "info")
        if self.tg.ready():
            self.tg.notify("♻️ " + msg, "info", kind="devam")

    def _finish_saved(self, st):
        """Sürdürülmeyen devam kaydını bitmiş takip olarak rapora / geçmişe yazar."""
        try:
            tr = tracker.Tracker(self.cfg, lambda *a, **k: None, self.itemdb.copy())
            tr.import_state(st, now=float(st.get("saved") or time.time()))
            tr.finish()
            tr.ended = float(st.get("saved") or tr.ended)
            self._end_session(tr, show=False)
        except Exception:
            log_error("devam kaydını bitirme", traceback.format_exc())
        self._drop_resume()

    def _end_session(self, tr, show=True, ask=False):
        """Takibin sonu: rapor, geçmiş kaydı, Telegram bitiş özeti (4.8: sürdürülen takipte önceki parçalar silinir)."""
        snap = tr.snapshot()
        # 4.4: fiyatı olmayan eşyaları sor (zamanlayıcı / kapatma gibi kendiliğinden durmalarda sorulmaz)
        if ask and show and self.cfg.get("price_ask", True):
            rows = self._unpriced(snap)
            if rows:
                try:
                    if self._ask_prices(rows):
                        self._items_changed()
                        tr.update_itemdb(self.itemdb.copy())
                        snap = tr.snapshot()
                except Exception:
                    log_error("fiyat sorma", traceback.format_exc())
        try:
            snap["hours"] = tr.hours_detail()
        except Exception:
            log_error("saatlik veri", traceback.format_exc())
        self.last_snap = snap
        self._refresh(snap, force=True)
        min_sec = int(self.cfg.get("report_min_min", 15) or 0) * 60
        dur = int(snap.get("active_sec") or 0)
        if min_sec and dur < min_sec:
            # 4.8: kısa takip (ör. yanlışlıkla Başlat): rapor, geçmiş kaydı ve Telegram bitiş özeti oluşmaz
            msg = "Takip %s sürdü (%d dk'dan kısa): rapor ve geçmiş kaydı oluşturulmadı." % (core._hms(dur), min_sec // 60)
            self.set_banner("Durduruldu. " + msg)
            self.add_event(msg, "info")
            if show:
                self._price_pr(blocking=False)
            return
        self.set_banner("Durduruldu. Rapor hazır.")
        res = self._save_report(tr)
        try:
            for sid in getattr(tr, "carried", None) or []:     # 4.8: güncellemeden önceki parça tek kayda katılır
                self.history.delete(sid)
            segs0 = snap.get("slots") or []
            segs = itemdb.merge_short_slots(segs0, min_sec)      # 4.8: kısa slot parçası komşusuna katılır
            if len(segs) >= 2 or (len(segs0) >= 2 and segs):     # 4.4: slot değiştiyse her slot ayrı kayıt
                for g in segs:
                    self.history.add(itemdb.session_from_slot(snap, g, tr.slot_hours(g), res[1] if res else ""))
            else:
                self.history.add(itemdb.session_from_snapshot(snap, self.cfg.get("spot", ""), res[1] if res else ""))
            self._fill_history()
        except Exception:
            log_error("geçmiş", traceback.format_exc())
        if self.tray:
            self.tray.notify("Takip durdu. Tahmini kazancın: %s" % core.fmt_coin(snap["value_me"]))
        if self.tg.ready() and self.cfg.get("tg_end_summary", True):            # 4.2: bitiş özeti
            try:
                self.tg.send_text("🏁 Takip bitti\n" + self._session_text(snap), silent=core.in_quiet_hours(self.cfg), kind="bitti")
            except Exception:
                log_error("telegram bitiş özeti", traceback.format_exc())
        if show:
            self._price_pr(blocking=False)             # 4.5: fiyat değişikliklerini PR olarak gönder
        if res and show:
            self._show_report(*res)

    # ------------------------------------------------- 4.5: fiyat PR'ı
    def _price_pr_payload(self):
        local = {"items": [dict(name=n, **v) for n, v in self.itemdb.items.items()]}
        try:
            with open(self.ITEMS_BASE, encoding="utf-8") as f:
                base = json.load(f)
        except (OSError, ValueError):
            base = {}
        ch = ko_fiyat_pr.local_changes(itemdb.parse_items_json(local), itemdb.parse_items_json(base))
        key = json.dumps(ch, sort_keys=True)
        return local, base, ch, key

    def _price_pr(self, blocking=False):
        """Yerel fiyat değişikliklerini depoya PR olarak gönderir. blocking: program kapanırken (en çok ~15 sn)."""
        if not (self.cfg.get("price_pr") and self.cfg.get("price_pr_token", "").strip()):
            return
        th = getattr(self, "_pr_thread", None)
        if th is not None and th.is_alive():
            # bir gönderim zaten sürüyor (ör. Durdur'dan hemen sonra kapatıldı): ikinciyi başlatma, bitmesini bekle
            if blocking:
                self.set_banner("Fiyat değişiklikleri gönderiliyor…")
                self.update_idletasks()
                th.join(timeout=20)
                self._drain()
            return
        local, base, ch, key = self._price_pr_payload()
        if not ch or key == getattr(self, "_pr_sent", None):
            return
        token = self.cfg["price_pr_token"].strip()
        # dal / PR başlığı: karakter adı (token kullanıcı adını okuyamayabilir)
        who = (self.cfg.get("main_name") or "").strip() or (self.last_snap or {}).get("main", "")
        who = "" if who in ("", "Karakter") else who

        def report(res=None, err=None):
            if err:
                self.add_event("Fiyat PR'ı gönderilemedi: %s" % err, "warn")
                return
            self._pr_sent = key
            if res["status"] in ("acildi", "guncellendi"):
                txt = "Fiyat PR'ı %s: #%s (%s)" % ("açıldı" if res["status"] == "acildi" else "güncellendi", res["pr"],
                                                   ", ".join(res["items"][:5]) + (" …" if len(res["items"]) > 5 else ""))
                self.add_event(txt, "info")
                if self.tg.ready():
                    self.tg.send_text("📝 %s\n%s" % (txt, res.get("url") or ""), silent=True, kind="fiyat_pr")

        def job(http=None):
            try:
                res = ko_fiyat_pr.send(token, local, base, who=who, **({"http": http} if http else {}))
                return res, None
            except ko_fiyat_pr.PRError as e:
                return None, str(e)
            except Exception as e:                       # ağ hatası vb.: takip/kapanış asla bozulmasın
                log_error("fiyat PR", traceback.format_exc())
                return None, str(e)[:150]

        if blocking:
            self.set_banner("Fiyat değişiklikleri gönderiliyor…")
            self.update_idletasks()
            res, err = job(lambda m, u, t, d=None: ko_fiyat_pr._http(m, u, t, d, timeout=6))
            report(res, err)
        else:
            def bg():
                res, err = job()
                if res is not None:
                    self._pr_sent = key                 # kapanış hemen gelirse aynı içerik tekrar gönderilmesin
                self.q.put(("ui", lambda: report(res, err), None))
            self._pr_thread = threading.Thread(target=bg, daemon=True)
            self._pr_thread.start()

    def toggle_pause(self):
        w = self.worker
        if not w:
            return
        if w.tracker.paused:
            w.tracker.resume()
            self.btn_pause.config(text="❚❚  Duraklat")
        else:
            w.tracker.pause()
            self.btn_pause.config(text="▶  Devam")
        self._running_text = None

    # ------------------------------------------------- drop listesi kısayolları
    def _drop_selected(self, _e=None):
        sel = self._dtree().selection()
        label = self._tree_rows.get(sel[0]) if sel else None
        if not label:
            self.lbl_drop_sel.config(text="ⓘ  Bir eşya seç → listeye ekle / değersiz yap.  '?' = tanınmayan ad", fg=MUTED)
            for b in (self.btn_drop_add, self.btn_drop_junk):
                b.config(state="disabled")
            return
        known = label in self.itemdb.items
        self.lbl_drop_sel.config(text="Seçili:  %s%s" % (label, "" if known else "   (listede yok)"), fg=FG)
        self.btn_drop_add.config(state="normal", text="Düzenle…" if known else "Listeye ekle…")
        self.btn_drop_junk.config(state="normal")

    def _drop_menu(self, e):
        t = self._dtree()
        if t is self.tree and t.identify_region(e.x, e.y) == "heading":              # 4.8
            self._head_menu(e)
            return
        iid = t.identify_row(e.y)
        top = bool(iid) and t is self.tree and not t.parent(iid)
        if top and self._tree_view == "group":                                     # karakter satırı
            self._char_menu(e, self._tree_names.get(iid, t.item(iid, "text")))
            return
        if not iid or iid not in self._tree_rows:
            return
        t.selection_set(iid)
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        known = self._tree_rows[iid] in self.itemdb.items
        m.add_command(label="Düzenle…" if known else "Eşya listesine ekle…", command=lambda: self._drop_action("add"))
        m.add_command(label="Değerli yap", command=lambda: self._drop_action("valuable"))
        m.add_command(label="Değersiz yap (listede gösterme)", command=lambda: self._drop_action("junk"))
        if top:                                                                    # 4.8: Eşyaya göre: eşya satırı
            m.add_separator()
            m.add_command(label="Yalnız bunu açık bırak",
                          command=lambda k=self._tree_names.get(iid): self._tree_set_all(False, keep=k))
        m.tk_popup(e.x_root, e.y_root)

    def _head_menu(self, e):
        """4.8: tablo başlığına sağ tık: hepsini kapat / aç, yalnız beni açık bırak."""
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        m.add_command(label="Hepsini kapat", command=lambda: self._tree_set_all(False))
        m.add_command(label="Hepsini aç", command=lambda: self._tree_set_all(True))
        main = (self.last_snap or {}).get("main")
        if self._tree_view == "group" and main in self._tree_names.values():
            m.add_command(label="Yalnız beni açık bırak (%s)" % main, command=lambda: self._tree_set_all(False, keep=main))
        m.tk_popup(e.x_root, e.y_root)

    def _char_menu(self, e, name):
        others = [n for n in self._tree_names.values() if n != name]
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        m.add_command(label="Yalnız bunu açık bırak", command=lambda: self._tree_set_all(False, keep=name))   # 4.8
        m.add_command(label="Hepsini kapat", command=lambda: self._tree_set_all(False))
        m.add_command(label="Hepsini aç", command=lambda: self._tree_set_all(True))
        m.add_separator()
        sub = tk.Menu(m, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        for o in others:
            sub.add_command(label=o, command=lambda o=o: self._merge(name, o))
        m.add_cascade(label="Bu kişi aslında… (birleştir)", menu=sub, state="normal" if others else "disabled")
        m.add_command(label="Parti üyelerine ekle (Ayarlar)", command=lambda: self._add_member(name))
        m.tk_popup(e.x_root, e.y_root)

    def _merge(self, src, dst):
        if not self.worker:
            messagebox.showinfo("KO Takip", "Birleştirme takip sürerken yapılabilir.")
            return
        if self.worker.tracker.merge_names(src, dst):
            self._add_member(dst, quiet=True)
            self._refresh(self.worker.tracker.snapshot(), force=True)

    def _add_member(self, name, quiet=False):
        cur = [x.strip() for x in (self.cfg.get("party_members") or "").split(",") if x.strip()]
        if name not in cur:
            cur.append(name)
            self.cfg["party_members"] = ", ".join(cur)
            if "party_members" in self.sv:
                self.sv["party_members"].set(self.cfg["party_members"])
            save_cfg_file(self.cfg)
        if not quiet:
            self.lbl_set.config(text="Parti üyeleri: %s" % self.cfg["party_members"])
            self.add_event("'%s' parti üyelerine eklendi" % name, "info")

    def _drop_action(self, what):
        sel = self._dtree().selection()
        label = self._tree_rows.get(sel[0]) if sel else None
        if not label:
            return
        if what == "add":
            self._quick_item(label)
            return
        v = self.itemdb.items.get(label, {})
        self.itemdb.set(label, v.get("price", 0), what == "valuable", junk=what == "junk")
        self._items_changed()
        self.add_event("'%s' %s olarak işaretlendi" % (label, "değerli" if what == "valuable" else "değersiz"), "info")

    def _quick_item(self, label):
        """Drop listesinden tek adımda: yeni eşya olarak ekle ya da var olan eşyanın yanlış okunuşu olarak bağla."""
        known = label in self.itemdb.items
        v = self.itemdb.items.get(label, {})
        win = tk.Toplevel(self)
        win.title("Eşya")
        win.configure(bg=PANEL)
        win.geometry("+%d+%d" % (self.winfo_rootx() + 80, self.winfo_rooty() + 200))
        win.transient(self)
        win.resizable(False, False)
        BG_ = PANEL
        pad = {"padx": 18, "pady": 4}
        tk.Frame(win, bg=AMBER if not known else ui.BLUE, height=3).pack(fill="x")
        hf = tk.Frame(win, bg=PANEL)
        hf.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(hf, text="OKUNAN AD", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        tk.Label(hf, text=label, bg=PANEL, fg=FG if known else AMBER, font=ui.font(14, "bold")).pack(anchor="w")
        rkw = dict(bg=BG_, fg=FG, selectcolor=ui.PANEL2, activebackground=BG_, activeforeground=FG,
                   highlightthickness=0, bd=0, font=ui.font(10, "bold"))
        mode = tk.StringVar(value="new")
        var_name = tk.StringVar(value=label)
        var_price = tk.StringVar(value=str(v.get("price") or ""))
        var_kind = tk.StringVar(value="valuable" if v.get("valuable") else ("junk" if v.get("junk") else "normal"))
        var_link = tk.StringVar()
        f1 = tk.Frame(win, bg=BG_)
        f1.pack(fill="x", **pad)
        tk.Radiobutton(f1, text="Düzenle" if known else "Yeni eşya olarak ekle", value="new", variable=mode,
                       **rkw).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        tk.Label(f1, text="Ad", bg=BG_, fg=MUTED, font=ui.font(9)).grid(row=1, column=0, sticky="w", padx=(24, 8))
        self._entry(f1, var_name, 32).grid(row=1, column=1, columnspan=3, sticky="we", ipady=4)
        tk.Label(f1, text="Fiyat", bg=BG_, fg=MUTED, font=ui.font(9)).grid(row=2, column=0, sticky="w", padx=(24, 8), pady=(6, 0))
        self._entry(f1, var_price, 14).grid(row=2, column=1, sticky="w", pady=(6, 0), ipady=4)
        tk.Label(f1, text="ör. 50k, 1.5m", bg=BG_, fg=MUTED, font=ui.font(9)).grid(row=2, column=2, sticky="w", padx=8, pady=(6, 0))
        ui.Segmented(f1, var_kind, [("normal", "Normal", "#3a4250"), ("valuable", "★ Değerli", AMBER),
                                    ("junk", "Değersiz", "#4b5563")]).grid(row=3, column=1, columnspan=3, sticky="we", pady=(10, 0))
        if not known:
            tk.Frame(win, bg=ui.LINE, height=1).pack(fill="x", padx=18, pady=(12, 8))
            f2 = tk.Frame(win, bg=BG_)
            f2.pack(fill="x", **pad)
            tk.Radiobutton(f2, text="Listedeki bir eşyanın yanlış okunuşu", value="link", variable=mode, **rkw).pack(anchor="w")
            cb = ttk.Combobox(f2, textvariable=var_link, width=36, state="readonly",
                              values=sorted(self.itemdb.items, key=str.lower))
            cb.pack(anchor="w", padx=24, pady=(6, 0))
            cb.bind("<<ComboboxSelected>>", lambda e: mode.set("link"))
        bf = tk.Frame(win, bg=BG_)
        bf.pack(fill="x", padx=18, pady=(16, 16))

        def save():
            if mode.get() == "link":
                if not var_link.get():
                    messagebox.showinfo("KO Takip", "Listeden doğru eşyayı seç.", parent=win)
                    return
                self.itemdb.add_alias(var_link.get(), label)
                msg = "'%s' artık '%s' olarak sayılacak" % (label, var_link.get())
            else:
                try:
                    price = itemdb.parse_price(var_price.get())
                except ValueError as e:
                    messagebox.showerror("KO Takip", str(e), parent=win)
                    return
                name = var_name.get().strip()
                if not name:
                    return
                k = var_kind.get()
                name = self.itemdb.set(name, price, k == "valuable", old_name=label if known else None, junk=k == "junk")
                if name != label and not known:
                    self.itemdb.add_alias(name, label)      # okunan yazım da bu eşyaya bağlansın
                msg = "'%s' eşya listesine kaydedildi" % name
            self._items_changed()
            self.add_event(msg, "info")
            win.destroy()

        self._btn(bf, "Kaydet", save, "#2f9e5a", "white", True).pack(side="left")
        self._btn(bf, "İptal", win.destroy).pack(side="left", padx=8)
        win.bind("<Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()

    def _list_windows(self):
        try:
            ws = [w for w in capture.list_windows() if w["title"].strip() and (w["w"] * w["h"] > 40000 or w["iconic"])]
        except Exception:
            ws = []
        if not ws:
            messagebox.showinfo("KO Takip", "Pencere listesi alınamadı (sadece Windows'ta çalışır).")
            return
        ws.sort(key=lambda w: (w["proc"] != (self.cfg.get("game_process") or "").lower(), "knight" not in w["title"].lower()))
        self.cmb_win.configure(values=[""] + [w["title"] for w in ws])
        self.cmb_win.event_generate("<Button-1>")
        self.lbl_set.config(text="Listeden oyunun penceresini seçip 'Ayarları kaydet'e bas.")

    def toggle_mute(self):
        self.muted = not self.muted
        self.cfg["alarm_sound"] = not self.muted
        save_cfg_file(self.cfg)
        self._mute_label()

    def _mute_label(self):
        self.btn_mute.config(text="🔕 Ses kapalı" if self.muted else "🔔 Ses açık")

    # ---------------------------------------------------- 4.8: mini bilgi ekranı
    def toggle_mini(self, on=None, save=True):
        """Mini ekranı açar/kapatır; açık olup olmadığı ayara yazılır (program açılınca aynı hâlde gelir).
        4.8: pencere değil, oyunun solunda saydam yazılar (tıklamalar oyuna geçer)."""
        if on is None:
            on = self.mini is None
        if on and self.mini is None:
            try:
                self.mini = mini.MiniOverlay(self, pos=self.cfg.get("mini_xy", ""), size=self.cfg.get("mini_size", "normal"),
                                             area_fn=self._game_area, on_move=self._mini_moved,
                                             font=self.cfg.get("mini_font", "segoe"),
                                             spacing=self.cfg.get("mini_spacing", "normal"),
                                             outline=self.cfg.get("mini_outline", "kalin"),
                                             opacity=self.cfg.get("mini_opacity", 100))
            except Exception:
                log_error("mini ekran", traceback.format_exc())
                self.mini = None
                return
            self._mini_render(self.last_snap if self.worker else None)
            if save:
                self.add_event("Mini ekran açıldı (oyunun solunda). Yerini ya da yazı boyutunu değiştirmek için "
                               "'Mini ekran' düğmesine sağ tıkla.", "info")
        elif not on and self.mini is not None:
            try:
                self.mini.destroy()
            except Exception:
                pass
            self.mini = None
        self.btn_mini.set_kind("blue" if self.mini else "ghost")
        if save and bool(self.cfg.get("mini_open")) != (self.mini is not None):
            self.cfg["mini_open"] = self.mini is not None
            save_cfg_file(self.cfg)

    def _mini_menu(self, e):
        """'Mini ekran' düğmesine sağ tık: aç/kapat, yerini değiştir, varsayılan yer, yazı boyutu."""
        m = tk.Menu(self, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
        on = self.mini is not None
        m.add_command(label="Mini ekranı kapat" if on else "Mini ekranı aç", command=lambda: self.toggle_mini(not on))
        if on and self.mini.moving:
            m.add_command(label="Yeri kilitle", command=lambda: self.mini and self.mini.set_moving(False))
        else:
            m.add_command(label="Yerini değiştir (sürükle)",
                          command=lambda: (self.toggle_mini(True), self.mini and self.mini.set_moving(True)))
        m.add_command(label="Varsayılan yere al (solda)", command=self._mini_reset_pos,
                      state="normal" if self.cfg.get("mini_xy") else "disabled")
        m.add_separator()
        cur = self.cfg.get("mini_size", "normal")
        for k, name, _s in mini.SIZES:
            m.add_command(label=("● " if k == cur else "   ") + "Yazı: " + name, command=lambda k=k: self._mini_size(k))
        fsub = tk.Menu(m, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
        curf = self.cfg.get("mini_font", "segoe")
        if curf not in [k for k, _n, _f in mini.FONTS]:
            curf = "segoe"
        fams = set(tkfont.families(self))
        for k, name, fam in mini.FONTS:
            if fam in fams:                                                # her ad kendi yazı tipiyle görünür
                fsub.add_command(label=("● " if k == curf else "   ") + name, font=(fam, 10, "bold"),
                                 command=lambda k=k: self._mini_font(k))
        m.add_cascade(label="Yazı tipi", menu=fsub)
        for title, key, table, default in (("Satır aralığı", "mini_spacing", mini.SPACINGS, "normal"),
                                           ("Yazı kenarı", "mini_outline", mini.OUTLINES, "kalin"),
                                           ("Saydamlık", "mini_opacity", mini.OPACITIES, 100)):
            lsub = tk.Menu(m, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
            cur = self.cfg.get(key, default)
            if cur not in [k for k, _n, _v in table]:
                cur = default
            for k, name, _v in table:
                lsub.add_command(label=("● " if k == cur else "   ") + name,
                                 command=lambda key=key, k=k: self._mini_look(key, k))
            m.add_cascade(label=title, menu=lsub)
        m.add_separator()
        sub = tk.Menu(m, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
        hide = mini.parse_hide(self.cfg.get("mini_hide"))
        for k, name in mini.PARTS:
            sub.add_command(label=("   " if k in hide else "✓ ") + name, command=lambda k=k: self._mini_part(k))
        m.add_cascade(label="Satırlar", menu=sub)
        goal = int(self.cfg.get("mini_goal_hour") or 0)
        m.add_command(label="Saatlik hedefi değiştir… (şu an %s%s)" % (core.fmt_coin(goal or mini.GOAL_HOUR),
                                                                    "" if goal else ", varsayılan"),
                      command=self._mini_goal_ask)
        if goal:
            m.add_command(label="Varsayılan saatlik hedefe dön (%s)" % core.fmt_coin(mini.GOAL_HOUR),
                          command=lambda: self._mini_goal_set(0))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def _mini_moved(self, dx, dy):
        self.cfg["mini_xy"] = "" if dx is None else "%d,%d" % (dx, dy)
        save_cfg_file(self.cfg)

    def _mini_reset_pos(self):
        if self.mini is not None:
            self.mini.reset_pos()
        else:
            self._mini_moved(None, None)

    def _mini_size(self, size):
        self.cfg["mini_size"] = size
        save_cfg_file(self.cfg)
        if self.mini is not None:
            self.mini.set_size(size)

    def _mini_look(self, key, value):
        """Görünüm menüleri: mini_spacing / mini_outline / mini_opacity."""
        self.cfg[key] = value
        save_cfg_file(self.cfg)
        if self.mini is not None:
            self.mini.set_look(**{{"mini_spacing": "spacing", "mini_outline": "outline", "mini_opacity": "opacity"}[key]: value})

    def _mini_font(self, key):
        self.cfg["mini_font"] = key
        save_cfg_file(self.cfg)
        if self.mini is not None:
            self.mini.set_font(key)

    def _mini_part(self, key):
        """Satırlar menüsü: bir parçayı açar/kapatır (ayarda kapatılanlar tutulur)."""
        hide = mini.parse_hide(self.cfg.get("mini_hide"))
        hide ^= {key}
        self.cfg["mini_hide"] = ",".join(k for k, _n in mini.PARTS if k in hide)
        save_cfg_file(self.cfg)
        self._mini_render(self.last_snap if self.worker else None)

    def _mini_goal_ask(self):
        goal = int(self.cfg.get("mini_goal_hour") or 0) or mini.GOAL_HOUR
        while True:
            t = simpledialog.askstring("KO Takip – Saatlik hedef",
                                       "Her saatte ulaşmak istediğin kazanç (ör. 2m, 1.5m, 800k).\n"
                                       "Mini ekranda saatin yanında bu saatin yüzdesi ve saatin bitmesine kalan süre "
                                       "görünür; her saat sıfırdan başlar.\nBoş bırakırsan varsayılan %s olur."
                                       % core.fmt_coin(mini.GOAL_HOUR),
                                       initialvalue=core.fmt_coin(goal), parent=self)
            if t is None:
                return
            try:
                self._mini_goal_set(int(itemdb.parse_price(t)))
                return
            except ValueError:
                messagebox.showwarning("KO Takip", "'%s' okunamadı. Örnek: 2m, 1.5m, 800k" % t, parent=self)

    def _mini_goal_set(self, goal):
        self.cfg["mini_goal_hour"] = max(0, int(goal))
        save_cfg_file(self.cfg)
        self._mini_render(self.last_snap if self.worker else None)

    def _game_area(self):
        """4.8: mini ekranın yerleştiği alan: oyun penceresinin iç alanı (x, y, genişlik, yükseklik).
        Oyun simge durumundaysa 'gizli'; bulunamazsa None (ekran). Takip yokken pencere 5 sn'de bir aranır."""
        w = self.worker
        hwnd = getattr(getattr(w, "cap", None), "hwnd", None) if w else None
        if not hwnd:
            hwnd, t = self._game_win
            if time.time() - t >= 5.0:
                try:
                    hwnd = capture.find_game_window(self.cfg.get("game_process"), title=self.cfg.get("game_title", ""))[0]
                except Exception:
                    hwnd = None
                self._game_win = (hwnd, time.time())
        if not hwnd:
            return None
        try:
            if not capture.is_window(hwnd):
                self._game_win = (None, 0.0)
                return None
            if capture.is_iconic(hwnd):
                return "gizli"
            return capture.client_rect(hwnd)
        except Exception:
            return None

    def _mini_render(self, s):
        m = self.mini
        if m is None:
            return
        try:
            w = self.worker
            src = (s or {}).get("dbg", {}).get("source") if s else None
            ctx = {"running": w is not None, "paused": bool(w and w.tracker.paused),
                   "active_sec": w.tracker.active_seconds() if w and self.started_at else 0,
                   "alarm": self.alarm, "alarm_on": self._alarm_condition(), "alert_ttl": 300,
                   "inv_enabled": self.cfg.get("inv_enabled"), "weight_enabled": self.cfg.get("weight_enabled"),
                   "pots_enabled": self.cfg.get("pots_enabled"), "valuable": self.itemdb.valuable,
                   "gold_enabled": self.cfg.get("gold_enabled"), "genie_enabled": self.cfg.get("genie_enabled"),
                   "hide": mini.parse_hide(self.cfg.get("mini_hide")), "goal": int(self.cfg.get("mini_goal_hour") or 0),
                   "overlap": self._overlap_region(m.rect()) if src == "ekran" and m.winfo_ismapped() else None}
            m.render(mini.view(s if w else None, ctx), flash=self._flash)
        except tk.TclError:
            self.mini = None                 # pencere dışarıdan kapandı
        except Exception:
            log_error("mini ekran", traceback.format_exc())

    def toggle_topmost(self):
        self.cfg["topmost"] = bool(self.var_top.get())
        self.attributes("-topmost", self.cfg["topmost"])
        save_cfg_file(self.cfg)

    def set_banner(self, text, fg=FG, bg=PANEL):
        self.banner.config(text=text, fg=fg, bg=bg)

    def add_event(self, text, kind="info"):
        line = "%s  %s" % (datetime.datetime.now().strftime("%H:%M:%S"), text)
        for lb in (getattr(self, "events_live", None),):
            if lb is None:
                continue
            lb.insert(0, line)
            lb.itemconfig(0, fg=EVENT_COLORS.get(kind, FG))
            if lb.size() > MAX_EVENTS:
                lb.delete(MAX_EVENTS, "end")

    # ------------------------------------------------------------ telegram
    def _shot_path_for(self, text):
        w = self.worker
        if not w:
            return None
        with w.tracker.lock:
            for e in reversed(w.tracker.events[-30:]):
                if e[2] == text and len(e) > 4 and e[4]:
                    return e[4]
        return None

    def _tg_error(self, text):
        if text != self._tg_err:
            self._tg_err = text
            self.add_event(text, "warn")
        if hasattr(self, "lbl_tg"):
            self.lbl_tg.config(text="⚠ " + text, fg=WARN)

    def _tg_shot(self):
        w = self.worker
        fr = getattr(w, "last_frame", None) if w else None
        if fr is None and not w:                      # 4.6: takip kapalıyken de oyun penceresini yakala
            try:
                fr = grab_game(self.cfg)[0]
            except Exception:
                log_error("telegram görüntü", traceback.format_exc())
        if fr is None:
            return None
        h, wd = fr.shape[:2]
        if wd > 1600:
            fr = cv2.resize(fr, (1600, int(h * 1600.0 / wd)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return buf.tobytes() if ok else None

    def _tg_status(self):
        """Telegram /durum yanıtı (arka plan iş parçacığından çağrılır: sadece veri okur)."""
        w = self.worker
        if not w:
            return "KO Takip açık, takip ÇALIŞMIYOR."
        s = w.tracker.snapshot()
        st = s["state"]
        L = ["KO Takip · %s%s" % (core._hms(s.get("active_sec", 0)), " · DURAKLATILDI" if s.get("paused") else "")]
        if self.cfg.get("spot"):
            L.append("Spot: %s%s" % (self.cfg["spot"], " (%s %d, %d)" % s["pos"] if s.get("pos") else ""))
        L.append("Bağlantı: %s" % ("OYUN KAPALI" if st.get("game") else ("KOPTU ❌" if st["dc"] else "bağlı ✅")))
        L.append("Karakter: %s%s" % (s["main"], " — ÖLDÜ ❌" if st["dead"] else " ✅"))
        if s.get("solo"):
            L.append("Parti: solo")
        elif s["party_now"] is not None:
            L.append("Parti: %d%s kişi%s" % (s["party_now"], "/%d" % s["ref"] if s["ref"] else "", " ⚠" if st["party_low"] else ""))
        inv = s.get("inv") or {}
        if inv.get("visible"):
            L.append("Envanter: %d / %d dolu%s" % (inv["used"], inv["total"], " ⚠" if st.get("inv") else ""))
        g = s.get("my_genie")
        if g and g.get("running") is not None:
            L.append("Genie: %s" % ("açık" if g["running"] else "KAPALI ⚠"))
        net = s.get("gold_net")
        L.append("Coin: %s%s" % (core.fmt_coin(s["coins"]), " · altın net %s%s" % ("+" if net >= 0 else "−", core.fmt_coin(abs(net)))
                                  if net is not None else ""))
        if s.get("gold_start") is not None:
            L.append("Altın: başlangıç %s → şimdi %s" % (core.fmt_int(s["gold_start"]), core.fmt_int(s["gold_now"])))
        act = max(1, s.get("active_sec", 0))
        L.append("Tahmini kazancın: %s%s" % (core.fmt_coin(s["value_me"]),
                                              " (saatte ~%s)" % core.fmt_coin(s["value_me"] * 3600.0 / act) if act >= 300 else ""))
        rows = self._own_block(s)                       # 4.8: partide bulunmuş diğer hesaplar (bu takipte)
        for n, c, d, v in rows:
            L.append("👤 %s: coin %s · drop %d · tahmini %s" % (n, core.fmt_coin(c), d, core.fmt_coin(v)))
        if rows:
            L.append("🧮 Hesapların toplamı: tahmini %s" % core.fmt_coin(s["value_me"] + sum(r[3] for r in rows)))
        tn = s.get("tur_now") or {}
        if s.get("turs"):                                          # 4.7
            L.append("Bu tur (%d): %d dk · %d drop · tahmini %s" % (s.get("tur_n", 1), (time.time() - tn.get("start", time.time())) // 60,
                                                                 tn.get("drops", 0), core.fmt_coin(tn.get("value", 0))))
        cl = core.cost_lines(s.get("pots_used"), s.get("pot_prices"), s["value_me"], act, s.get("pot_cost") or None)
        if cl:                                          # 4.6.6: masraf dökümü
            L += cl
        else:
            pl = core.pot_line(s, act)
            if pl:
                L.append(pl)
        L += self._extra_lines(s)
        if s.get("nearby"):
            L.append("Yakında: %d kişi%s" % (len(s["nearby"]), " · yabancı: " + ", ".join(s["strangers"])
                                             if s.get("strangers") else ""))
        if s["active"]:
            L.append("AKTİF UYARI: " + ", ".join(s["active"]))
        return "\n".join(L)

    # ------------------------------------------------- 4.2: Telegram ekleri
    @staticmethod
    def _extra_lines(s):
        """Mob, kendi can/mana, ağırlık, pot, son kazanç satırları (Telegram /durum ve özetler)."""
        L = []
        act = max(1, s.get("active_sec", 0))
        if s.get("kills"):
            L.append("Kesilen mob: %d%s%s%s" % (s["kills"], " (saatte ~%d)" % round(s["kills"] * 3600.0 / act) if act >= 300 else "",
                                               " · %s" % s["mob"] if s.get("mob") else "", core.kills_drop_note(s)))
        me = s.get("self") or {}
        if me.get("hp"):
            hp = me["hp"]
            t = "Canın: %%%d (%d/%d)" % (100.0 * hp[0] / hp[1], hp[0], hp[1])
            if me.get("mp"):
                t += " · mana %%%d" % (100.0 * me["mp"][0] / me["mp"][1])
            L.append(t)
        if s.get("weight"):
            we = s.get("weight_eta")
            L.append("Ağırlık: %%%d (%s/%s)%s" % (100.0 * s["weight"][0] / s["weight"][1], s["weight"][0], s["weight"][1],
                                                 " · ~%s içinde dolar" % core.fmt_eta(we[1]) if we and we[1] > 0 else ""))
        ie = s.get("inv_eta")
        if ie and ie[1] > 0:
            L.append("Envanter: ~%s içinde dolar" % core.fmt_eta(ie[1]))
        p = s.get("pots") or {}
        if any(v is not None for v in p.values()):
            L.append("Potlar:")
            pe = s.get("pots_eta") or {}
            pu = s.get("pots_used") or {}
            L += ["   %s: %s%s%s" % (k, v if v is not None else "?",
                                     " (~%s yeter)" % core.fmt_eta(pe[k][1]) if pe.get(k) else "",
                                     " · %d harcandı" % pu[k] if pu.get(k) else "") for k, v in p.items()]
        if s.get("last_gain"):
            ago = int(time.time() - s["last_gain"])
            L.append("Son kazanç: %s önce" % ("%d dk" % (ago // 60) if ago >= 60 else "%d sn" % ago))
        return L

    @staticmethod
    def _pots_text(s):
        """'1920 MP 323 · 720 HP 8 · 480 MP 155' (okunmamış pot '?')."""
        p = s.get("pots") or {}
        if not any(v is not None for v in p.values()):
            return ""
        return "  ·  ".join("%s %s" % (k, v if v is not None else "?") for k, v in p.items())

    @staticmethod
    def _drops_total(s, main_only=False):
        return sum(sum(c.values()) for who, c in s["items"].items() if not main_only or who == s["main"])

    def _session_text(self, s):
        """Oturumun tamamı: süre, altın net, coin, kazanç, mob, drop, uyarılar."""
        act = max(1, s.get("active_sec", 0))
        L = ["Süre: %s%s" % (core._hms(act), " · %s" % self.cfg["spot"] if self.cfg.get("spot") else "")]
        rows = self._own_block(s)                       # 4.8: partide bulunmuş diğer hesaplar
        if rows:
            L.append("👤 %s" % s["main"])
        net = s.get("gold_net")
        if net is not None:
            L.append("Altın: %s → %s" % (core.fmt_int(s["gold_start"]), core.fmt_int(s["gold_now"])))
            L.append("Altın net: %s%s (saatte ~%s)" % ("+" if net >= 0 else "−", core.fmt_coin(abs(net)),
                                                       core.fmt_coin(abs(net) * 3600.0 / act)))
        L.append("Coin: %s · tahmini kazancın %s" % (core.fmt_coin(s["coins"]), core.fmt_coin(s["value_me"])))
        cl = core.cost_lines(s.get("pots_used"), s.get("pot_prices"), s["value_me"], act, s.get("pot_cost") or None)
        if cl:                                          # 4.6.6: masraf dökümü
            L += cl
        else:
            pl = core.pot_line(s, act)
            if pl:
                L.append(pl)
        if s.get("kills"):
            L.append("Kesilen mob: %d%s%s" % (s["kills"], " · %s" % s["mob"] if s.get("mob") else "", core.kills_drop_note(s)))
        L.append("Drop: senin %d · parti %d" % (self._drops_total(s, True), self._drops_total(s)))
        if rows:
            L += self._own_lines(rows, s["value_me"], s.get("pot_cost") or 0)
        _ev, summary = core._event_summary(s)
        L.append("Uyarılar: %s" % summary)
        return "\n".join(L)

    def _own_chars(self, s):
        """4.8: 'Diğer hesaplarım' ayarındaki adlardan bu takipte görünenler (kendin hariç), ayardaki sırayla.
        Partide olup olmadığına çağıran bakar."""
        want = [x.strip() for x in str(self.cfg.get("own_chars", "") or "").split(",") if x.strip()]
        names = list((s.get("value") or {}).keys()) + [n for n in s["items"] if n not in (s.get("value") or {})]
        out = []
        for w in want:
            n = next((n for n in names if n.casefold() == w.casefold()), None)
            if n and n != s["main"] and n not in out:
                out.append(n)
        return out

    @staticmethod
    def _own_now(s, n):
        """4.8: diğer hesabın bu takipteki toplamı: coin payı, drop, tahmini kazanç (coin + eşya değeri)."""
        return {"coins": (s.get("coins_member") or {}).get(n, 0), "drops": sum(s["items"].get(n, {}).values()),
                "value": (s.get("value") or {}).get(n, 0)}

    @staticmethod
    def _own_lines(rows, my_value, my_cost):
        """4.8: rows: [(ad, coin, drop, kazanç)] -> '👤 Ad' blokları ve hesapların toplamı."""
        L, tot = [], my_value
        for n, c, d, v in rows:
            tot += v
            L.append("👤 %s" % n)
            L.append("Coin: +%s · drop: %d" % (core.fmt_coin(c), d))
            L.append("Tahmini kazanç: +%s" % core.fmt_coin(v))
        L.append("🧮 Hesapların toplamı: tahmini kazanç +%s%s" % (
            core.fmt_coin(tot), " · masraf sonrası %s" % core.fmt_coin(tot - my_cost) if my_cost else ""))
        return L

    def _own_block(self, s):
        """4.8: bu takipte partide bulunmuş (coin payı ya da drop'u olan) diğer hesaplar: [(ad, coin, drop, kazanç)]."""
        rows = []
        for n in self._own_chars(s):
            o = self._own_now(s, n)
            if o["coins"] or o["drops"]:
                rows.append((n, o["coins"], o["drops"], o["value"]))
        return rows

    def _summary_text(self, s, reset=True):
        """Son özetten bu yana olanlar (saatlik özet ve /ozet). 4.8: 'Diğer hesaplarım' varsa her biri ayrı blokta
        (coin payı, drop, tahmini kazanç) ve hesapların toplamı."""
        now = time.time()
        own = self._own_chars(s)
        cur = {"t": now, "coins": s["coins"], "gold": s.get("gold_net"), "kills": s.get("kills", 0),
               "drops": self._drops_total(s, True), "pdrops": self._drops_total(s), "alarms": sum(
                   1 for e in s["events"] if len(e) > 3 and e[3] == "alarm"),
               "value": s.get("value_me", 0), "cost": s.get("pot_cost", 0) or 0, "used": dict(s.get("pots_used") or {}),
               "own": {n: self._own_now(s, n) for n in own}}
        b = self._sum_base or {"t": self.started_at or now, "coins": 0, "gold": 0 if cur["gold"] is not None else None,
                               "kills": 0, "drops": 0, "pdrops": 0, "alarms": 0, "value": 0, "cost": 0, "used": {}}
        mins = max(1, int(round((now - b["t"]) / 60.0)))
        L = ["📊 Son %s özeti%s" % ("%d dk" % mins if mins < 120 else "%.1f saat" % (mins / 60.0),
                                    " · " + self.cfg["spot"] if self.cfg.get("spot") else "")]
        # 4.8: yalnız partide olan diğer hesaplar: şu an partide görünüyor ya da bu aralıkta coin / drop aldı
        party = set(s.get("party_names") or [])
        rows = []
        for n in own:
            c, o = cur["own"][n], (b.get("own") or {}).get(n) or {"coins": 0, "drops": 0, "value": 0}
            dc, dd, dvn = c["coins"] - o["coins"], c["drops"] - o["drops"], c["value"] - o["value"]
            if n in party or dc or dd:
                rows.append((n, dc, dd, dvn))
        if rows:
            L.append("👤 %s" % s["main"])
        if cur["gold"] is not None and b["gold"] is not None:
            d = cur["gold"] - b["gold"]
            L.append("Altın net: %s%s" % ("+" if d >= 0 else "−", core.fmt_coin(abs(d))))
        L.append("Coin: +%s · mob: %d" % (core.fmt_coin(cur["coins"] - b["coins"]), cur["kills"] - b["kills"]))
        L.append("Drop: senin %d · parti %d" % (cur["drops"] - b["drops"], cur["pdrops"] - b["pdrops"]))
        # 4.6.6: bu aralıktaki kazanç, masraf dökümü ve net
        dv = cur["value"] - b.get("value", 0)
        L.append("Tahmini kazanç: +%s" % core.fmt_coin(dv))
        du = {k: n - (b.get("used") or {}).get(k, 0) for k, n in cur["used"].items()}
        L += core.cost_lines(du, s.get("pot_prices"), dv, (now - b["t"]), (cur["cost"] - b.get("cost", 0)) or None)
        if rows:
            L += self._own_lines(rows, dv, cur["cost"] - b.get("cost", 0))
        na = cur["alarms"] - b["alarms"]
        L.append("Yeni uyarı: %s" % ("%d" % na if na else "yok"))
        if s["active"]:
            L.append("⚠ Şu an süren: %s" % ", ".join(s["active"]))
        L.append("Toplam süre: %s" % core._hms(s.get("active_sec", 0)))
        if reset:
            self._sum_base = cur
        return "\n".join(L)

    # ---------------------------------------------- 4.8: değerli eşyalar · canlı
    def _valuable_rates(self, mob):
        """Geçmişte (bu mobda) değerli eşyaların düşme oranı {ad: (mob, adet)} (oturum sayısı / mob değişince yenilenir)."""
        key = (len(self.history.sessions), mob)
        if getattr(self, "_vrate_cache", (None,))[0] != key:
            names = [n for n, v in self.itemdb.items.items() if v.get("valuable")]
            self._vrate_cache = (key, {n: analiz.item_rate(self.history.sessions, n, mob or None) for n in names})
        return self._vrate_cache[1]

    def _valuable_lines(self, s, limit=8):
        """Değerli işaretli eşyalar: bu oturum, son drop'tan beri kaç mob, geçmişe göre kaç mobda bir, değeri."""
        live = (s or {}).get("valuable_live") or {}
        if not live:
            return ["Değerli işaretli eşya yok (Eşyalar sekmesinde 'Değerli' işaretle)."]
        mob = s.get("mob") or ""
        rates = self._valuable_rates(mob)
        info = self.market.info() if self.market else {}
        esya = info.get("_esya") or {}
        now = time.time()
        rows = []
        for name, d in live.items():
            kills, n = rates.get(name, (0, 0))
            price = (s.get("item_market") or {}).get(name) or self.itemdb.price(name)
            m = esya.get(name.lower()) or {}
            src = ""
            if (s.get("item_market") or {}).get(name) and m.get("t"):
                src = " (%s · %s)" % ("elle" if m.get("elle") else "pazar",
                                      datetime.datetime.fromtimestamp(m["t"]).strftime("%d.%m %H:%M"))
            head = "💎 %s%s" % (name, " — %s%s" % (core.fmt_coin(price), src) if price else "")
            if d["n"]:
                who = ", ".join("%s%s" % (k, " ×%d" % v if v > 1 else "") for k, v in d["who"].items())
                ago = int((now - d["last_t"]) // 60)
                l2 = "   bu oturum %d (%s) · son: %s, %d dk önce · o zamandan beri %d mob" % (
                    d["n"], who, d["last_who"], ago, d["kills_since"])
            else:
                l2 = "   bu oturum yok · %d mobdur düşmedi" % d["kills_since"]
            if n:
                every = kills / float(n)
                l3 = "   geçmiş%s: %d kez / %d mob → her ~%d mobda 1 · şu an %%%d yolunda" % (
                    " (%s)" % mob if mob else "", n, kills, round(every), min(999, round(100.0 * d["kills_since"] / every)))
            elif kills:
                l3 = "   geçmiş%s: %d mobda hiç düşmedi" % (" (%s)" % mob if mob else "", kills)
            else:
                l3 = ""
            rows.append(((0 if d["n"] else 1 if n else 2), -(d["last_t"] or 0), (kills / float(n)) if n else 1e12,
                         [head, l2] + ([l3] if l3 else [])))
        rows.sort(key=lambda r: r[:3])
        out = []
        shown = [r for r in rows if r[0] < 2][:limit]
        for r in shown:
            out += r[3]
        rest = len(rows) - len(shown)
        if rest:
            out.append("+%d değerli eşya bu oturumda düşmedi, geçmişte de bu mobda görülmedi" % rest)
        b = self.market.blocked() if self.market else None
        if b:
            out.append("Not: pazar sitesi (enucuzgb) şu an otomatik erişimi engelliyor (%s); fiyatlar son başarılı "
                       "çekimden. Seyrek denenir: sonraki deneme ~%s." % (
                           b.get("why", "engel"), datetime.datetime.fromtimestamp(b["next"]).strftime("%d.%m %H:%M")))
        return out

    def _render_valuable(self, s, force=False):
        if not hasattr(self, "lbl_valuable") or (not force and time.time() - self._valuable_t < 2.0):
            return
        self._valuable_t = time.time()
        txt = "\n".join(self._valuable_lines(s))
        if self.lbl_valuable.cget("text") != txt:
            self.lbl_valuable.config(text=txt)

    def _pot_names(self):
        """4.8: bilinen pot adları: 'potlar' klasöründeki simgeler, Pazar eşyaları, elle yazılan pot fiyatları."""
        out = []

        def add(n):
            n = (n or "").strip()
            if n and not any(n.casefold() == o.casefold() for o in out):
                out.append(n)
        for d in core.POT_DIRS:
            try:
                files = sorted(os.listdir(d))
            except OSError:
                continue
            for f in files:
                name, ext = os.path.splitext(f)
                if ext.lower() in (".png", ".bmp", ".jpg"):
                    add(re.sub(r"^\d+\s*[-_.]\s*", "", name))           # '6 - Genie' -> 'Genie' (PotReader gibi)
        for k, _, _ in ko_piyasa.parse_items(self.cfg.get("market_items", "")):
            add(k)
        for part in re.split(r"[,;\n]", self.cfg.get("pots_price", "") or ""):
            if "=" in part:
                add(part.rsplit("=", 1)[0])
        return out

    def _tg_set_price(self, arg):
        """4.8: Telegram '/fiyat Raptor 12m': pazar sitesi engelliyken fiyatı elle yaz. Pot: Ayarlar'daki 'Pot
        fiyatları'na yazılır (elle yazılan pazardan önce gelir). Eşya: Eşyalar listesindeki fiyatı değişir; pazardan
        çekilen değerli eşyada pazar kaydının yerine de geçer (site yine açılınca yeni pazar fiyatı gelir).
        İkisi de süren takibe hemen uygulanır."""
        packs = {k.lower(): p for k, _, p in ko_piyasa.parse_items(self.cfg.get("market_items", ""))}
        items = [n for n in self.itemdb.items if not self.itemdb.junk(n)]
        r = ko_piyasa.parse_price_cmd(arg, self._pot_names(), items, packs)
        if isinstance(r, str):
            return r
        name, price, w = r["name"], r["price"], self.worker
        if r["kind"] == "pot":
            old = core.parse_thresholds(self.cfg.get("pots_price", "")).get(name.lower())
            mk = self.market.prices(self.cfg).get(name.lower()) if self.cfg.get("market_enabled") else None
            self.cfg["pots_price"] = ko_piyasa.set_entry(self.cfg.get("pots_price", ""), name, price)
            self.q.put(("ui", self._pots_price_saved, None))
            if price is None:
                if old is None:
                    return "%s için elle yazılmış fiyat yok." % name
                return "🗑 %s: elle yazılan fiyat (%s) kaldırıldı · %s" % (
                    name, core.fmt_coin(old), "pazar fiyatı geçerli: tanesi %s" % core.fmt_coin(mk) if mk
                    else "pazar fiyatı da yok: pot masrafına girmez")
            L = ["✅ %s: tanesi %s%s (elle)" % (name, core.fmt_coin(price), " · paket (%d) %s" % (
                r["pack"], core.fmt_coin(price * r["pack"])) if r["pack"] > 1 else "")]
            if old is not None:
                L.append("Önceki elle yazılan: %s" % core.fmt_coin(old))
            elif mk:
                L.append("Pazardan gelen: tanesi %s" % core.fmt_coin(mk))
            L.append("Pot masrafında hemen geçerli. Pazar fiyatına dönmek için: /fiyat %s sil" % name)
            return "\n".join(L)
        cur = (w.tracker.market_item_prices or {}).get(name) if w else None
        es = (self.market.info().get("_esya") or {}).get(name.lower()) or {}
        old = cur or self.itemdb.price(name)
        src = ("elle" if es.get("elle") else "pazar") if cur else "listede"

        def apply():
            self.itemdb.set(name, price, self.itemdb.valuable(name), junk=self.itemdb.junk(name))
            on_market = self.market.set_manual(name, price)
            if w and (cur or on_market) and self.cfg.get("market_enabled"):
                d = dict(w.tracker.market_item_prices or {})
                d[name] = price
                w.tracker.market_item_prices = d
            self._items_changed()
        self.q.put(("ui", apply, None))
        L = ["✅ %s: %s (elle)" % (name, core.fmt_coin(price))]
        if old:
            L.append("Önceki: %s (%s)" % (core.fmt_coin(old), src))
        if w:
            L.append("Süren takipte de geçerli.")
        if name.lower() in (self.market.info().get("_esya") or {}):
            L.append("Pazar sitesi yine cevap verirse yeni pazar fiyatı bunun yerine geçer.")
        return "\n".join(L)

    def _pots_price_saved(self):
        """Telegram'dan yazılan pot fiyatını ayar dosyasına ve açık ayar ekranına yazar."""
        save_cfg_file(self.cfg)
        v = getattr(self, "sv", {}).get("pots_price")
        if v is not None:
            v.set(self.cfg.get("pots_price", ""))
        self.last_version = -1

    def _tg_command(self, cmd, arg=""):
        """Telegram komutları (arka plan iş parçacığından): arayüzü değiştirenler ana iş parçacığına aktarılır."""
        w = self.worker
        if cmd in ("/degerli", "/değerli"):                               # 4.8
            if not w:
                return "Takip çalışmıyor."
            return "💎 Değerli eşyalar · canlı\n" + "\n".join(self._valuable_lines(w.tracker.snapshot()))
        if cmd in ("/tur", "/yenitur"):                                  # 4.7
            if not w:
                return "Takip çalışmıyor."
            if arg.strip().lower().startswith("geri"):
                return "Son yeni tur geri alındı." if w.tracker.undo_tur() else "Geri alınacak tur yok (5 dk geçti)."
            prev = w.tracker.new_tur("elle (Telegram)")
            self.q.put(("ui", lambda: self._show_tur_undo(True), None))
            return "🛒 Yeni tur başladı · önceki tur: %d drop, tahmini %s" % (prev["drops"], core.fmt_coin(prev["value"]))
        if cmd in ("/fiyat", "/fiyatlar"):                               # 4.6.4
            if arg.strip():
                return self._tg_set_price(arg)                           # 4.8: /fiyat Raptor 12m
            manual = core.parse_thresholds(self.cfg.get("pots_price", ""))
            L = ["💰 Pot / Genie fiyatları (coin)"]
            if manual:
                L.append("Elle yazılan: " + self.cfg.get("pots_price", "").strip())
            if self.cfg.get("market_enabled") and (self.cfg.get("market_server") or "").strip():
                L.append("Pazar (%s, %s):" % (self.cfg["market_server"], self.cfg.get("market_mode", "medyan")))
                L += ["• " + t for t in self.market.text(core.fmt_coin, self.cfg)]
                if w and w.tracker.market_prices:
                    nm = {k.lower(): k for k, _, _ in ko_piyasa.parse_items(self.cfg.get("market_items", ""))}
                    L.append("Bu oturumda kullanılan (tanesi): " + ", ".join(
                        "%s %s" % (nm.get(k, k), core.fmt_coin(v)) for k, v in w.tracker.market_prices.items()))
            else:
                L.append("Pazar fiyatı kapalı (Ayarlar > Karakter durumu > Pazar sunucusu).")
            L.append("\nElle yaz: /fiyat Raptor 12m · pot tanesi: /fiyat Genie 430k · paketi: /fiyat Genie paket 4.3m"
                     " · elle pot fiyatını kaldır: /fiyat Genie sil")
            return "\n".join(L)
        if cmd in ("/pot", "/potlar"):                                   # 4.4
            if not w:
                return "Takip çalışmıyor."
            s = w.tracker.snapshot()
            p = {k: v for k, v in (s.get("pots") or {}).items() if v is not None}
            if not p:
                return "Pot okunamadı (envanter açık mı? 'potlar' klasöründe simge var mı?)"
            p = {k: (v if v is not None else 0) for k, v in (s.get("pots") or {}).items()}     # 4.8: yoksa 0
            pe = s.get("pots_eta") or {}
            L = ["🧪 Potlar" + (" · %d sn önce okundu" % (time.time() - s["pots_t"]) if s.get("pots_t") else "")]
            pu = s.get("pots_used") or {}
            for k, v in p.items():
                L.append("%s %s: %d%s%s" % ("•", k, v,
                                            " (~%s yeter)" % core.fmt_eta(pe[k][1]) if pe.get(k) else "",
                                            " · %d harcandı" % pu[k] if pu.get(k) else ""))
            pl = core.pot_line(s, max(1, s.get("active_sec", 0)))
            if pl:
                L.append(pl)
            return "\n".join(L)
        if cmd in ("/yakin", "/yakın", "/yakindakiler"):                    # 4.4
            if not w:
                return "Takip çalışmıyor."
            s = w.tracker.snapshot()
            if not s.get("nearby"):
                return "Yakındakiler listesi okunamadı (sol alttaki 'Location' sekmesi açık mı?)"
            strange = s.get("strangers") or []
            L = ["👥 Yakında %d kişi (%d sn önce)" % (len(s["nearby"]), time.time() - (s.get("nearby_t") or time.time()))]
            L += ["%s %s" % ("❗" if n in strange else "•", n) for n in s["nearby"]]
            kr = s.get("ks_rate")
            if kr:
                L.append("\nSon %d dk: %d mob (normalde ~%d)%s" % (int(self.cfg.get("ks_window_min", 15)), kr[0],
                                                                  round(kr[1]), " ⚠ KS olabilir" if s["state"].get("ks") else ""))
            if strange:
                L.append("\nTanıdıksa: /tanidik %s" % strange[0])
            return "\n".join(L)
        if cmd in ("/tanidik", "/tanıdık"):                                 # 4.4
            if not arg.strip():
                known = core.split_names(self.cfg.get("stranger_known", ""))
                return ("Tanıdıklar: %s" % ", ".join(known) if known else "Tanıdık listen boş.") + \
                    "\nEklemek için: /tanidik Ad  ·  birden çok: /tanidik Ad1, Ad2  ·  yakındaki bütün yabancılar: /tanidik hepsi"
            if w:
                added = w.tracker.add_known(arg)
            else:
                added = [n for n in (core._clean_name(x) for x in core.split_names(arg)) if len(n) >= 3]
                cur = core.split_names(self.cfg.get("stranger_known", ""))
                cur += [n for n in added if not any(core.same_player(n, k) for k in cur)]
                self.cfg["stranger_known"] = ", ".join(cur)
            if not added:
                return "Eklenecek ad yok (şu an yakında yabancı yok ya da ad en az 3 harf olmalı)."
            self.q.put(("ui", self._known_saved, None))
            return "✅ Tanıdıklara eklendi: %s — artık uyarı gelmeyecek." % ", ".join(added)
        if cmd in ("/gun", "/gün", "/bugun", "/bugün", "/dun", "/dün"):            # 4.6
            day = datetime.date.today() - datetime.timedelta(days=1 if cmd in ("/dun", "/dün") else 0)
            return self._period_text("gun", day)[0]
        if cmd in ("/hafta", "/haftalik", "/haftalık"):                            # 4.6: son 7 gün, grafikli
            start = datetime.date.today() - datetime.timedelta(days=6)
            return self._period_text("hafta", start, photo=True)[0]
        if cmd in ("/ozet", "/özet", "/summary"):
            return self._summary_text(w.tracker.snapshot(), reset=False) if w else "Takip çalışmıyor."
        if cmd in ("/rapor", "/report"):
            if not w:
                return "Takip çalışmıyor."
            text = core.build_report(w.tracker)
            return text if len(text) <= 3900 else text[:3900] + "\n… (devamı uygulamadaki raporda)"
        if cmd in ("/duraklat", "/pause"):
            if not w:
                return "Takip çalışmıyor."
            if w.tracker.paused:
                return "Takip zaten duraklatılmış."
            self.q.put(("ui", self.toggle_pause, None))
            return "❚❚ Takip duraklatıldı. Devam için /devam"
        if cmd in ("/devam", "/resume"):
            if not w:
                return "Takip çalışmıyor."
            if not w.tracker.paused:
                return "Takip zaten çalışıyor."
            self.q.put(("ui", self.toggle_pause, None))
            return "▶ Takip devam ediyor."
        return None

    # ------------------------------------------------- 4.6: gün / hafta özeti, değerli drop gelmiyor
    def _all_sessions(self):
        """Geçmiş + şu an süren takip (henüz geçmişe yazılmadı)."""
        ses = list(self.history.sessions)
        w = self.worker
        if w:
            try:
                ses.append(itemdb.session_from_snapshot(w.tracker.snapshot(), self.cfg.get("spot", ""), ""))
            except Exception:
                log_error("süren oturum", traceback.format_exc())
        return ses

    def _period_text(self, kind, day, photo=False, silent=False):
        """kind='gun': o gün; 'hafta': day'den başlayan 7 gün. photo=True: grafiği de gönder."""
        if kind == "gun":
            t0, t1 = analiz.day_bounds(day)
            title = "📅 Günlük özet · %s %s" % (day.strftime("%d.%m.%Y"), analiz.DAYS[day.weekday()])
        else:
            t0, t1 = analiz.week_bounds(day)
            end = day + datetime.timedelta(days=6)
            title = "📈 Haftalık özet · %s – %s" % (day.strftime("%d.%m"), end.strftime("%d.%m.%Y"))
        ses = self._all_sessions()
        d = analiz.period_summary(ses, t0, t1, "Ben", self._an_price)
        # 4.8: 'Diğer hesaplarım' (o dönemde partide bulunmuşsa)
        own = [(n, analiz.own_period(ses, t0, t1, n, self._an_price))
               for n in [x.strip() for x in str(self.cfg.get("own_chars", "") or "").split(",") if x.strip()]]
        mains = [s.get("main") for s in ses if t0 <= s.get("start", 0) < t1 and s.get("main")]
        own = [(n, o) for n, o in own if not any(n.casefold() == str(m).casefold() for m in mains)]
        text = analiz.summary_text(d, title, own, mains[-1] if mains else self.cfg.get("main_name", ""))
        if photo and d["n"]:
            path = analiz.week_chart(os.path.join(REPORT_DIR, "haftalik_%s.png" % day.strftime("%Y%m%d")), d,
                                     title.replace("📈 ", ""))
            if path:
                self.tg.send_photo(path, title, silent=silent)
        return text, d["n"]

    def _report_tick(self):
        """Dakikada bir: gün sonu / haftalık özet zamanı geldiyse gönder (her biri bir kez)."""
        if not self.tg.ready() or not (self.cfg.get("tg_daily", True) or self.cfg.get("tg_weekly", True)):
            return
        due = analiz.due_reports(datetime.datetime.now(), self.cfg.get("tg_daily_last", ""),
                                 self.cfg.get("tg_weekly_last", ""), self.cfg.get("tg_daily_time", "00:00"))
        if not due:
            return
        silent = core.in_quiet_hours(self.cfg)
        for kind, day in due:
            self.cfg["tg_daily_last" if kind == "gun" else "tg_weekly_last"] = day.isoformat()
            if not self.cfg.get("tg_daily" if kind == "gun" else "tg_weekly", True):
                continue
            try:
                text, n = self._period_text(kind, day, photo=(kind == "hafta"), silent=silent)
                if n:                                    # o gün / hafta takip yoksa mesaj yok
                    self.tg.send_text(text, silent=silent, kind=kind)
            except Exception:
                log_error("gün/hafta özeti", traceback.format_exc())
        save_cfg_file(self.cfg)

    def _valuable_names(self):
        return sorted(n for n, v in self.itemdb.items.items() if v.get("valuable"))

    def _market_items_now(self):
        """4.6.9: değerli eşyaların pazardan drop değeri (ayar kapalıysa / sunucu yoksa boş: listedeki fiyat)."""
        if not (self.cfg.get("market_enabled") and self.cfg.get("market_items_auto", True)
                and (self.cfg.get("market_server") or "").strip()):
            return {}
        return self.market.item_prices(self.cfg, self._valuable_names())

    def _market_tick(self):
        """4.6.4: pazar fiyatlarını arka planda yenile (ayar değişince hemen, sonra birkaç saatte bir)."""
        items = self._valuable_names()
        if not (self.cfg.get("market_server") or "").strip() or not self.cfg.get("market_enabled"):
            return
        if not self._market_force and not self.market.due(self.cfg, items=items):
            return
        if self.market.refresh_async(dict(self.cfg), done=lambda snap: self.q.put(("ui", self._market_done, None)),
                                     items=items):
            self._market_force = False

    def _market_done(self):
        w = self.worker
        if w and time.time() <= self._market_apply_until:
            # 4.7.3: Başlat'ta istenen güncel veri geldi: bu takip onunla hesaplansın
            w.tracker.market_prices = self.market.prices(self.cfg) if self.cfg.get("market_enabled") else {}
            w.tracker.market_item_prices = self._market_items_now()
            self._market_apply_until = 0
            self.last_version = -1
        if w and self.cfg.get("market_enabled") and not w.tracker.market_prices:
            w.tracker.market_prices = self.market.prices(self.cfg)     # takip pazar fiyatı yokken başladıysa
            self.last_version = -1
        if w:
            # 4.7.5: takip sürerken değerli listesine yeni eşya eklendiyse onun pazar fiyatı da süren takibe girer;
            # takipte zaten olan eşyaların fiyatı değişmez (takip başında sabitlenir)
            cur = dict(w.tracker.market_item_prices or {})
            new = {k: v for k, v in self._market_items_now().items() if k not in cur}
            if new:
                cur.update(new)
                w.tracker.market_item_prices = cur
                self.last_version = -1
        if self.lbl_market is not None:
            try:
                self.lbl_market.config(text=self._market_label())
            except tk.TclError:
                pass
        try:
            self._fill_items()                                   # 4.8: Eşyalar'daki pazar sütunu
        except tk.TclError:
            pass

    def _market_label(self):
        if not (self.cfg.get("market_server") or "").strip():
            return "sunucu yazılmadı"
        return "\n".join(self.market.text(core.fmt_coin, self.cfg)) or "—"

    def _dry_tick(self):
        """Dakikada bir: bu mobda değerli drop normalden çok uzun süredir gelmediyse bildir."""
        w = self.worker
        if not (w and self.cfg.get("dry_enabled", True)) or w.tracker.paused:
            return
        s = w.tracker.snapshot()
        mob = s.get("mob")
        if not mob:
            return
        n = len(self.history.sessions)
        if not self._dry_cache or self._dry_cache[0] != n:
            self._dry_cache = (n, analiz.drop_table(self.history.sessions, "Ben", self._an_price))
        dv = int(self.cfg.get("dry_value", 100000) or 0)
        iv = analiz.rare_interval(self._dry_cache[1], mob, dv, self.itemdb.valuable)
        if not iv:
            return
        prices = s.get("prices") or {}
        rare = [t for t, who, label in s.get("drops") or [] if who == s["main"] and
                analiz.is_rare(label, prices.get(label, 0), dv, self.itemdb.valuable)]
        last = max(rare + [self.started_at or time.time()])
        limit = max(1800.0, iv * int(self.cfg.get("dry_mult", 3) or 3))
        if time.time() - last >= limit and self._dry_note != last:
            self._dry_note = last
            text = ("Değerli drop gelmiyor: %s'de son %s'dir değerli drop yok (geçmişe göre normalde ~%s'de bir)"
                    % (mob, core.fmt_eta(time.time() - last), core.fmt_eta(iv)))
            self.add_event(text, "info")
            self.tg.notify(text, "info", kind="degerli")

    PARTY_HOLD = 125                # 4.8: parti değişimi bildirimi bu kadar sn bekletilir (okuma hatası ayıklanır)

    def _flush_party_notices(self):
        now = time.time()
        while self._held_party and now - self._held_party[0][0] >= self.PARTY_HOLD:
            _t, text = self._held_party.pop(0)
            self.tg.notify(text, "info", kind="parti")

    REMIND = (("dead", "alarm_dead", "KARAKTER HÂLÂ ÖLÜ"), ("dc", "alarm_dc", "BAĞLANTI HÂLÂ KOPUK"),
              ("game", "alarm_game", "OYUN PENCERESİ HÂLÂ KAPALI"), ("stall", "stall_enabled", "HÂLÂ KAZANÇ YOK"))

    def _tg_tick(self):
        """Saniyede bir: saatlik özet ve süren kritik uyarıların hatırlatması."""
        w = self.worker
        if not (w and self.tg.ready()):
            return
        now = time.time()
        smin = int(self.cfg.get("tg_summary_min", 0) or 0)
        base_t = self._sum_base["t"] if self._sum_base else (self.started_at or now)
        if smin and not w.tracker.paused and now - base_t >= smin * 60:
            txt = self._summary_text(w.tracker.snapshot())
            self.tg.send_text(txt, silent=core.in_quiet_hours(self.cfg), kind="ozet")
        rmin = int(self.cfg.get("tg_repeat_min", 0) or 0)
        st = w.tracker.state
        for key, opt, text in self.REMIND:
            if not (st.get(key) and self.cfg.get(opt, True)) or w.tracker.paused:
                self._remind.pop(key, None)
                continue
            first, last, n = self._remind.setdefault(key, (now, now, 0))
            # 4.8: sorun sürdükçe 5 dk'da bir gidiyordu (gece boyunca 'HÂLÂ KAZANÇ YOK' / 'OYUN HÂLÂ KAPALI' seli):
            # aralık her hatırlatmada ikiye katlanır (5, 10, 20, 40 dk), en çok saatte bir
            if rmin and now - last >= min(60, rmin * (2 ** n)) * 60:
                self._remind[key] = (first, now, n + 1)
                kind = {"game": "oyun", "stall": "takilma"}.get(key, key)
                self.tg.notify("%s (%d dk'dır)" % (text, (now - first) // 60), "alarm", kind=kind)

    # ------------------------------------------------- 4.3: güncelleme bildirimi
    def _check_update(self):
        """Açılışta depodaki son sürüme bakar (arka planda; hata olursa sessiz)."""
        if not self.cfg.get("update_check", True):
            return

        def job():
            try:
                import json as _json
                import urllib.request as _ur
                rq = _ur.Request(core.RELEASES_API, headers={"User-Agent": "KO-Takip/%s" % core.VERSION})
                with _ur.urlopen(rq, timeout=10) as r:
                    rel = _json.loads(r.read().decode("utf-8")) or {}
                tag = rel.get("tag_name", "")
            except Exception:
                return
            if core.version_tuple(tag) > core.version_tuple(core.VERSION):
                asset = next((a for a in rel.get("assets") or [] if a.get("name") == "KO_Takip.exe"), None)
                url = (asset or {}).get("browser_download_url") or ""
                m = re.search(r"sha-?256\W{0,3}([0-9a-fA-F]{64})", rel.get("body") or "", re.I)
                trusted = url.startswith(core.UPDATE_HOST + "/") and m is not None

                def show():
                    if asset and FROZEN and trusted:      # 4.8: yalnız bizim depo + sürüm notundaki SHA256 ile
                        self._upd_release = (tag.lstrip("vV"), url, int(asset.get("size") or 0), m.group(1).lower())
                    self._update_label()
                    self.add_event("Yeni sürüm %s çıktı: %s" % (tag, core.RELEASES_URL), "info")
                self.q.put(("ui", show, None))
        threading.Thread(target=job, daemon=True).start()

    def _sync_spot(self):
        """4.4: takip slotu değiştirdiyse Spot kutusunu güncelle; yeni slot eklendiyse ayarları kaydet."""
        w = self.worker
        if not w:
            return
        if w.tracker.town_dirty:                                  # 4.7: öğrenilen town konumu
            w.tracker.town_dirty = False
            save_cfg_file(self.cfg)
            v = getattr(self, "sv", {}).get("town_spots")
            if v is not None:
                v.set(self.cfg.get("town_spots", ""))
        s_undo = bool(w.tracker._tur_undo and time.time() - w.tracker._tur_undo[2] <= 60)
        if s_undo != self._tur_undo_shown:
            self._show_tur_undo(s_undo)
        if getattr(w.tracker, "regions_dirty", False):             # 4.8: mesaj kutusu bölgesi düzeltildi
            w.tracker.regions_dirty = False
            save_cfg_file(self.cfg)
        if w.tracker.slots_dirty:
            w.tracker.slots_dirty = False
            save_cfg_file(self.cfg)
            self.cmb_spot.configure(values=self._spot_values())
            v = getattr(self, "sv", {}).get("slots")
            if v is not None:
                v.set(self.cfg.get("slots", ""))
        cur = self.cfg.get("spot", "")
        if cur and cur != self._spot_name() and self.focus_get() is not self.cmb_spot:
            self._spot_placeholder(False)
            self.var_spot.set(cur)

    def _known_saved(self):
        """Telegram'dan eklenen tanıdığı ayar dosyasına ve açık ayar ekranına yazar."""
        save_cfg_file(self.cfg)
        v = getattr(self, "sv", {}).get("stranger_known")
        if v is not None:
            v.set(self.cfg.get("stranger_known", ""))

    # ------------------------------------------------- 4.4: ortak eşya listesi
    ITEMS_BASE = os.path.join(APP_DIR, "esyalar_sunucu.json")   # son eşitlemedeki sunucu listesi (birleştirme tabanı)

    def _sync_items(self):
        """Açılışta depodaki esyalar.json'u indirir ve yerel listeye katar (arka planda; hata olursa sessiz)."""
        if not self.cfg.get("items_sync", True):
            return

        def job():
            try:
                import urllib.request as _ur
                rq = _ur.Request(core.ITEMS_URL, headers={"User-Agent": "KO-Takip/%s" % core.VERSION})
                with _ur.urlopen(rq, timeout=15) as r:
                    data = json.loads(r.read().decode("utf-8-sig"))
                remote = itemdb.parse_items_json(data)
            except Exception:
                return
            if remote:
                self.q.put(("ui", lambda: self._apply_items(data, remote), None))
        threading.Thread(target=job, daemon=True).start()

    def _apply_items(self, data, remote):
        base = None
        try:
            with open(self.ITEMS_BASE, encoding="utf-8") as f:
                base = itemdb.parse_items_json(json.load(f))
        except (OSError, ValueError):
            pass
        before = json.dumps(self.itemdb.items, sort_keys=True)
        added, updated = itemdb.merge_remote(self.itemdb, remote, base)
        if json.dumps(self.itemdb.items, sort_keys=True) != before:
            self._items_changed()
        try:
            with open(self.ITEMS_BASE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        if added or updated:
            parts = []
            if added:
                parts.append("%d yeni eşya (%s%s)" % (len(added), ", ".join(added[:5]), "…" if len(added) > 5 else ""))
            if updated:
                parts.append("%d eşya güncellendi (%s%s)" % (len(updated), ", ".join(updated[:5]),
                                                             "…" if len(updated) > 5 else ""))
            self.add_event("Ortak eşya listesinden: " + " · ".join(parts), "info")

    # ------------------------------------------------- 4.4: fiyatı olmayan eşyalar
    def _unpriced(self, s):
        """Oturumda düşen ama fiyatı olmayan eşyalar: [(ad, adet)] (çoktan aza). Değersizler ve 'sorma' denenler hariç."""
        skip = {x.lower() for x in core.split_names(self.cfg.get("price_skip", ""))}
        prices = s.get("prices") or {}
        noearn = set(s.get("noearn") or ())                    # 4.8: kazanca dahil olmayanın fiyatı sorulmaz
        cnt = collections.Counter()
        for _who, ctr in s["items"].items():
            for label, c in ctr.items():
                if label != "Coin" and not prices.get(label) and label.lower() not in skip and label not in noearn:
                    cnt[label] += c
        return cnt.most_common(30)

    def _ask_prices(self, rows):
        """Fiyat sorma penceresi (modal). Dönüş: değişiklik yapıldıysa True."""
        win = tk.Toplevel(self)
        win.title("Fiyatı olmayan eşyalar")
        win.configure(bg=BG)
        win.transient(self)
        tk.Label(win, text="Bu oturumda düşen ama fiyatı olmayan eşyalar", bg=BG, fg=FG,
                 font=ui.font(12, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(win, text="Fiyat: 50000, 50k, 1.5m gibi · boş = sonra sor · 0 = fiyatsız kalsın, bir daha sorma\n"
                           "Değersiz: sayılmaz, rapora ve drop listesine girmez",
                 bg=BG, fg=MUTED, font=ui.font(9), justify="left").pack(anchor="w", padx=14, pady=(0, 8))
        box = tk.Frame(win, bg=PANEL)
        box.pack(fill="both", expand=True, padx=14)
        ents = []
        for i, (name, c) in enumerate(rows):
            tk.Label(box, text=name, bg=PANEL, fg=FG, anchor="w", font=ui.font(10)).grid(row=i, column=0, sticky="w",
                                                                                         padx=(10, 6), pady=2)
            tk.Label(box, text="×%d" % c, bg=PANEL, fg=MUTED, font=ui.font(9)).grid(row=i, column=1, padx=6)
            pv, jv = tk.StringVar(), tk.BooleanVar(value=False)
            self._entry(box, pv, 12).grid(row=i, column=2, padx=6, pady=2)
            tk.Checkbutton(box, text="değersiz", variable=jv, bg=PANEL, fg=FG, selectcolor=PANEL,
                           activebackground=PANEL, activeforeground=FG).grid(row=i, column=3, padx=(6, 10))
            ents.append((name, pv, jv))
        res = {"changed": False}

        def save():
            skip = core.split_names(self.cfg.get("price_skip", ""))
            todo = []
            for name, pv, jv in ents:
                txt = pv.get().strip()
                try:
                    price = itemdb.parse_price(txt) if txt else None
                except ValueError as e:
                    messagebox.showerror("KO Takip", str(e), parent=win)
                    return
                todo.append((name, price, jv.get()))
            for name, price, junk in todo:
                prev = self.itemdb.items.get(name, {})
                if junk:
                    self.itemdb.set(name, prev.get("price", 0), False, prev.get("aliases"), junk=True)
                elif price:
                    self.itemdb.set(name, price, prev.get("valuable", False), prev.get("aliases"))
                elif price == 0:
                    if name not in self.itemdb.items:
                        self.itemdb.set(name, 0, False)
                    if name.lower() not in {x.lower() for x in skip}:
                        skip.append(name)
                else:
                    continue
                res["changed"] = True
            self.cfg["price_skip"] = ", ".join(skip)
            save_cfg_file(self.cfg)
            win.destroy()

        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", padx=14, pady=12)
        self._btn(row, "Kaydet ve rapora geç", save, bg="#2f9e5a", bold=True).pack(side="left")
        self._btn(row, "Atla", win.destroy).pack(side="left", padx=8)
        win.bind("<Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        win.focus_set()
        self.wait_window(win)
        return res["changed"]

    # ------------------------------------------- 4.8: güncelle ve yeniden başlat
    def _check_staged(self):
        """Program klasörüne bırakılmış 'KO_Takip_<sürüm>_yeni.exe' var mı (yalnız exe olarak çalışırken)."""
        self._upd_staged = core.staged_update(APP_DIR) if FROZEN else None
        self._update_label()
        if self._upd_staged and os.environ.get("KO_TAKIP_TEST_GUNCELLE") and not getattr(self, "_upd_test_done", False):
            self._upd_test_done = True                   # yalnız otomatik test için: onaysız uygula
            self.after(1500, lambda: self._apply_update(*self._upd_staged))

    def _update_label(self):
        st, rel = getattr(self, "_upd_staged", None), self._upd_release
        if self._upd_busy:
            return
        if st:
            txt = "⟳  Yeni sürüm hazır (%s) — Güncelle ve yeniden başlat" % st[1]
        elif rel:
            txt = "⬆  Yeni sürüm %s çıktı — İndir, güncelle ve yeniden başlat" % rel[0]
        else:
            txt = ""
        if self.lbl_update.cget("text") != txt:
            self.lbl_update.config(text=txt)

    def _update_click(self):
        st, rel = getattr(self, "_upd_staged", None), self._upd_release
        if self._upd_busy:
            return
        if st:
            self._apply_update(st[0], st[1])
        elif rel:
            self._download_update(*rel)
        else:
            self._open_releases()

    def _download_update(self, ver, url, size, sha256):
        if not url or not messagebox.askokcancel(
                "KO Takip", "KO Takip %s indirilsin mi? (~%d MB)\n\nİnince güncelleme için onay istenir." % (ver, size // 1048576 or 190)):
            return
        self._upd_busy = True
        part = os.path.join(APP_DIR, "KO_Takip_%s_yeni.exe.part" % ver)
        final = os.path.join(APP_DIR, "KO_Takip_%s_yeni.exe" % ver)

        def job():
            err = None
            try:
                import urllib.request as _ur, hashlib as _hl
                if not url.startswith(core.UPDATE_HOST + "/"):
                    raise IOError("beklenmeyen indirme adresi")
                rq = _ur.Request(url, headers={"User-Agent": "KO-Takip/%s" % core.VERSION})
                got, last = 0, 0.0
                h = _hl.sha256()
                with _ur.urlopen(rq, timeout=30) as r, open(part, "wb") as f:
                    if not r.geturl().startswith(core.UPDATE_HOST + "/"):
                        raise IOError("indirme başka bir adrese yönlendirildi")
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                        h.update(b)
                        got += len(b)
                        if time.time() - last > 0.5:
                            last = time.time()
                            pct = " %%%d" % (100 * got // size) if size else ""
                            self.q.put(("ui", lambda t="⬇  İndiriliyor%s (%d MB)" % (pct, got // 1048576):
                                        self.lbl_update.config(text=t), None))
                if size and got != size:
                    raise IOError("eksik indi (%d / %d bayt)" % (got, size))
                if h.hexdigest() != sha256:
                    raise IOError("SHA256 tutmadı (dosya bozuk ya da değiştirilmiş): kurulmadı")
                os.replace(part, final)
            except Exception as e:
                err = str(e)
                try:
                    os.remove(part)
                except OSError:
                    pass

            def done():
                self._upd_busy = False
                if err:
                    log_error("güncelleme indirme", err)
                    self.lbl_update.config(text="⬆  İndirme başarısız — tekrar denemek için tıkla")
                    self.add_event("Güncelleme indirilemedi: %s" % err, "warn")
                    return
                self._check_staged()
                self._apply_update(final, ver)              # indirilen (SHA256'sı doğrulanmış) dosya
            self.q.put(("ui", done, None))
        threading.Thread(target=job, daemon=True).start()

    def _apply_update(self, new_exe, new_ver):
        resume = bool(self.worker)
        msg = ("KO Takip %s → %s\n\n%s"
               "Program kapanıp yeni sürümle açılacak%s. Bir önceki sürüm yedek olarak klasörde kalır.\n\nDevam?" % (
                   core.VERSION, new_ver,
                   "Süren takip bitirilmez: kaydedilip yeni sürümde kaldığı yerden devam eder (drop'lar, coin, "
                   "süre, saatlik özet).\n" if resume else "",
                   " ve takip kendiliğinden devam edecek" if resume else ""))
        if not os.environ.get("KO_TAKIP_TEST_GUNCELLE") and not messagebox.askokcancel("KO Takip — güncelle", msg):
            return
        try:
            pids = [os.getpid()]
            try:
                pp = os.getppid()               # PyInstaller tek dosya: üst süreç exe'yi kilitler
                if pp and os.path.basename(_proc_exe(pp) or "").lower() == "ko_takip.exe":
                    pids.append(pp)
            except Exception:
                pass
            if self.worker:
                tr = self._finish_worker()
                # 4.8: takip bitirilmez (rapor / geçmiş / 'Takip bitti' yok): yeni sürüm kaldığı yerden sürdürür.
                # Kaydedilemezse eskisi gibi bitirilir (veri kaybolmasın).
                if tr and not self._save_resume(tr):
                    self._end_session(tr, show=False)
            import tempfile
            ps1 = os.path.join(tempfile.gettempdir(), "ko_takip_guncelle_%d.ps1" % os.getpid())
            text = core.update_script(APP_DIR, new_exe, core.VERSION, new_ver, pids, resume,
                                      os.path.join(APP_DIR, "Raporlar", "guncelleme_kaydi.txt"))
            with open(ps1, "w", encoding="utf-8-sig") as f:
                f.write(text)
            flags = 0x00000200 | 0x08000000     # NEW_PROCESS_GROUP | NO_WINDOW (DETACHED_PROCESS ile PowerShell açılmıyor)
            # PyInstaller tek dosya: yeniden açılan exe bu sürecin _PYI_* değişkenlerini devralırsa kapanmış eski
            # sürümün geçici klasörünü arar ve 'Error' penceresi verir -> temiz ortam
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS"))}
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                              "-File", ps1], creationflags=flags, close_fds=True, env=env)
        except Exception:
            log_error("güncelleme", traceback.format_exc())
            messagebox.showerror("KO Takip", "Güncelleme başlatılamadı (hata_kaydi.txt).")
            return
        self._quit_for_update()

    def _quit_for_update(self):
        try:
            self._price_pr(blocking=True)
        except Exception:
            log_error("fiyat PR (güncelleme)", traceback.format_exc())
        if self.tray:
            self.tray.stop()
        self.destroy()

    def _resume_after_update(self):
        """Güncellemeden sonra takibi kendiliğinden başlat (oyun penceresi henüz hazır değilse 30 sn'de bir, 10 dk)."""
        if self.worker:
            return
        if self.start(quiet=True):
            self.add_event("Güncellemeden sonra takip yeniden başladı", "info")
            return
        n = getattr(self, "_resume_try", 0) + 1
        self._resume_try = n
        if n < 20:
            self.after(30000, self._resume_after_update)

    def _open_releases(self):
        try:
            import webbrowser
            webbrowser.open(core.RELEASES_URL)
        except Exception:
            pass

    def _tg_connect(self):
        token = self.sv["tg_token"].get().strip()
        if not token:
            messagebox.showinfo("KO Takip", "Önce @BotFather'dan aldığın token'ı yapıştır.")
            return
        self.lbl_tg.config(text="Bağlanıyor… Telegram'da botuna /start yaz (60 sn bekleniyor)", fg=AMBER)

        def job():
            try:
                name = tgmod.bot_name(token)
                self.q.put(("ui", lambda: self.lbl_tg.config(
                    text="Bot bulundu: @%s — şimdi Telegram'da bu bota /start yaz…" % name, fg=AMBER), None))
                r = tgmod.find_chat(token, wait=60)
            except Exception as e:
                msg = str(e)
                self.q.put(("ui", lambda: self.lbl_tg.config(text="⚠ Bağlanamadı: %s" % msg, fg=WARN), None))
                return

            def done():
                if not r:
                    self.lbl_tg.config(text="⚠ 60 sn içinde /start mesajı gelmedi. Tekrar dene.", fg=WARN)
                    return
                chat, who = r
                self.sv["tg_chat"].set(chat)
                self.sv["tg_enabled"].set(True)
                self._settings_save()
                self.lbl_tg.config(text="✓ Bağlandı: %s (sohbet %s). Test mesajı gönderildi." % (who, chat), fg=GOOD)
                self.tg.send_text("✅ KO Takip bağlandı. Uyarılar buraya gelecek.\n\n" + tgmod.HELP, kind="baglandi")
            self.q.put(("ui", done, None))
        threading.Thread(target=job, daemon=True).start()

    def _tg_test(self):
        if not (self.sv["tg_token"].get().strip() and self.sv["tg_chat"].get().strip()):
            messagebox.showinfo("KO Takip", "Önce 'Bağlan' ile botu bağla.")
            return
        self._settings_save()
        self.tg.send_text("🔔 KO Takip test mesajı · %s" % datetime.datetime.now().strftime("%H:%M:%S"), kind="test")
        self.lbl_tg.config(text="Test mesajı gönderildi; Telegram'a bak.", fg=GOOD)

    def _open_event_shot(self, _e=None):
        """Seçili olayın ekran görüntüsünü açar. Listede görünen saat, olayın oluştuğu saatten 1-2 sn
        sonra olabilir; bu yüzden aynı metinli ve saati ±10 sn içindeki en yakın olay aranır."""
        lb = _e.widget if _e is not None and isinstance(getattr(_e, "widget", None), tk.Listbox) else self.events
        sel = lb.curselection()
        if not sel:
            return
        line = lb.get(sel[0])
        t, _, text = line.partition("  ")
        text = text.strip()

        def secs(hms):
            try:
                h, m, x = (int(v) for v in hms.split(":"))
                return h * 3600 + m * 60 + x
            except ValueError:
                return None

        def near(a, b):
            if a is None or b is None:
                return 99999
            d = abs(a - b)
            return min(d, 86400 - d)

        ts = secs(t)
        evs = self.worker.tracker.snapshot()["events"] if self.worker else (self.last_snap or {}).get("events", [])
        best = None
        for e in evs:
            if len(e) > 4 and e[4] and e[2].strip() == text and near(secs(e[0]), ts) <= 10:
                if best is None or near(secs(e[0]), ts) < near(secs(best[0]), ts):
                    best = e
        if best and os.path.exists(best[4]):
            open_path(best[4])
            return
        # yedek: Görüntüler klasöründe saati yakın bir dosya (ör. 20261118_175743_degerli.jpg)
        try:
            files = sorted(f for f in os.listdir(SHOT_DIR) if f.lower().endswith(".jpg"))
        except OSError:
            files = []
        today = datetime.datetime.now().strftime("%Y%m%d")
        cand = []
        for f in files:
            p = f.split("_")
            if len(p) >= 2 and p[0] == today and len(p[1]) == 6:
                d = near(secs("%s:%s:%s" % (p[1][:2], p[1][2:4], p[1][4:6])), ts)
                if d <= 10:
                    cand.append((d, f))
        if cand:
            open_path(os.path.join(SHOT_DIR, min(cand)[1]))
            return
        messagebox.showinfo("KO Takip", "Bu olayın ekran görüntüsü yok.\n\nGörüntüler klasörü: %s" % SHOT_DIR)

    # ------------------------------------------------------------ tepsi
    def _setup_tray(self):
        want = bool(self.cfg.get("tray_enabled", True))
        if want and not self.tray:
            ui = lambda fn: (lambda: self.q.put(("ui", fn, None)))
            t = traymod.Tray(ui(self.show_from_tray), ui(self.start), ui(self.stop), ui(self._close),
                             lambda: self.worker is not None, ui(self.toggle_pause),
                             lambda: bool(self.worker and self.worker.tracker.paused),
                             on_mini=ui(self.toggle_mini), is_mini=lambda: self.mini is not None)
            self.tray = t if t.ok else None
        elif not want and self.tray:
            self.tray.stop()
            self.tray = None

    def _on_unmap(self, e):
        if e.widget is self and self.tray and self.cfg.get("tray_enabled") and self.state() == "iconic":
            self.after(50, self.hide_to_tray)

    def hide_to_tray(self):
        if not self.tray:
            self.iconify()
            return
        self.withdraw()
        if not getattr(self, "_tray_hint", False):
            self._tray_hint = True
            self.tray.notify("KO Takip tepside çalışmaya devam ediyor. Açmak için simgeye çift tıkla.")

    def show_from_tray(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass

    # ---------------------------------------------------------- alarm
    def _raise_alarm(self, text, kind="alarm"):
        cur = self.alarm
        if kind == "valuable" and cur and not cur["acked"] and cur["kind"] == "alarm" and self._alarm_condition():
            self._beep(valuable=True)            # süren sorun uyarısını değerli drop ezmesin
        else:
            self.alarm = {"time": datetime.datetime.now().strftime("%H:%M"), "t": time.time(), "text": text, "kind": kind,
                          "acked": False}
            self.last_beep = 0.0 if kind == "alarm" else time.time()
            if kind == "valuable":
                self._beep(valuable=True)
            self._render_alarm()
        self._flash_taskbar()
        if self.tray and self.state() != "normal":
            self.tray.notify(text, "KO Takip – " + ("Değerli drop" if kind == "valuable" else "Uyarı"))

    def ack_alarm(self):
        if self.alarm:
            self.alarm["acked"] = True
            self._running_text = None
            self.set_banner("Takip çalışıyor…" if self.worker else "Hazır.")

    def _alarm_condition(self):
        w = self.worker
        return bool(w and not w.tracker.paused and w.tracker.active_alarms())

    def _render_alarm(self):
        a = self.alarm
        if not a or a["acked"]:
            return
        if a["kind"] == "valuable":
            self.set_banner("💎  %s  %s   — kapatmak için tıkla" % (a["time"], a["text"]), "#1b1b1b", GOLD)
        elif self._alarm_condition():
            self._flash = not self._flash
            self.set_banner("⚠  %s  %s   — kapatmak için tıkla" % (a["time"], a["text"]), "white",
                            "#b8433b" if self._flash else "#7a2a25")
            if not self.muted and time.time() - self.last_beep >= 30:      # sorun sürdükçe 30 sn'de bir
                self.last_beep = time.time()
                self._beep()
        else:
            self.set_banner("Son uyarı %s: %s (şu an normal) — kapatmak için tıkla" % (a["time"], a["text"]),
                            "#1b1b1b", WARN)

    def _running_banner(self, source, warn):
        if self.alarm and not self.alarm["acked"]:
            return
        if self.worker and self.worker.tracker.paused:
            text, fg, bg = "❚❚  Duraklatıldı — hiçbir şey okunmuyor, uyarı verilmiyor. 'Devam' ile sürdür.", "#1b1b1b", WARN
        elif warn:
            text, fg, bg = "⚠ " + warn, "#1b1b1b", WARN
        elif source == "pencere":
            text, fg, bg = "Takip çalışıyor · oyun penceresinden okunuyor (oyunu simge durumuna küçültme)", FG, PANEL
        elif source == "ekran":
            text, fg, bg = "Takip çalışıyor · ekrandan okunuyor (oyun görünür kalmalı, önüne pencere açma)", FG, PANEL
        else:
            text, fg, bg = "Takip çalışıyor…", FG, PANEL
        if text != self._running_text:
            self._running_text = text
            self.set_banner(text, fg, bg)

    def _beep(self, valuable=False):
        if self.muted:
            return
        notes = (880, 1175, 1568, 2093) if valuable else (1200, 900, 1200, 900)

        def run():
            try:
                import winsound
                for f in notes:
                    winsound.Beep(f, 140)
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()      # arayüzü dondurmasın

    def _flash_taskbar(self):
        try:
            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                            ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
            hwnd = int(self.wm_frame(), 16)
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        except Exception:
            pass

    # ---------------------------------------------------------- döngü
    def _poll(self):
        try:
            self._drain()
            if self.worker:
                self._refresh(self.worker.tracker.snapshot())
        except Exception:
            tb = traceback.format_exc()
            log_error("arayüz", tb)
            self.lbl_dbg.config(text="ARAYÜZ HATASI: %s" % tb.strip().splitlines()[-1])
        self.after(self.POLL_MS, self._poll)

    def _drain(self):
        while True:
            try:
                msg = self.q.get_nowait()
            except queue.Empty:
                return
            kind, text, level = msg[:3]
            ev_idx = msg[3] if len(msg) > 3 else None       # takipçi olayının numarası (fotoğraf için)
            if kind == "ui":
                text()
            elif kind == "drop":
                self.add_event(text, "drop")
            elif kind == "error":
                self.add_event("HATA: " + text, "warn")
            elif kind == "fatal":
                self.add_event(text, "alarm")
                self._finish_worker()
                self.set_banner(text + " — 'Başlat' ile yeniden dene.", "white", "#b8433b")
            elif kind == "test":
                self._show_test(text)
            elif level == "notice":                      # 4.6: alarm çalmaz ama Telegram'a gider (parti değişimi)
                self.add_event(text, "info")
                if kind == "parti":
                    # 4.8: 2 dk bekletilir: o arada okuma eski hâline dönerse (ad gidip geldi) hiç gönderilmez; parti
                    # azaldı uyarısı gelirse onun mesajına eklenir (tek olay için iki mesaj gitmesin)
                    self._held_party.append((time.time(), text))
                else:
                    self.tg.notify(text, "info", kind=kind)
            else:
                if kind == "parti" and text.startswith("Parti okuması eski hâline döndü"):
                    self._held_party = []                # 4.8: okuma hatasıydı: bekleyen 'ayrıldı / katıldı' gitmez
                self.add_event(text, level if level in ("alarm", "valuable") else "info")
                if level in ("alarm", "valuable"):
                    self._raise_alarm(text, level)
                    # 4.1.1: fotoğraf metinle değil olay numarasıyla bulunur. Aynı metinli uyarı tekrar gelince
                    # (ör. 'Parti 6 → 5 kişi') eskiden önceki olayın görüntüsü gönderiliyordu.
                    tr = self.worker.tracker if self.worker else None
                    if tr is not None and ev_idx is not None:
                        photo_fn = lambda tr=tr, i=ev_idx: tr.shot_path(i)
                    else:
                        photo_fn = lambda t=text: self._shot_path_for(t)
                    tg_text = text
                    if kind == "parti" and self._held_party:
                        tg_text = text + "\n" + "\n".join(t for _t, t in self._held_party)
                        self._held_party = []
                    self.tg.notify(tg_text, level, photo_fn=photo_fn, kind=kind)

    def _pill(self, text, fg, bg):
        if self.pill.cget("text") != text:
            self.pill.config(text=text, fg=fg, bg=bg)

    def _refresh(self, s, force=False):
        self.last_snap = s
        d = s["dbg"]
        self._sync_spot()
        overlap = self._overlap_region() if d.get("source") == "ekran" else None
        if self.worker:
            self._running_banner(d.get("source"), d.get("warn"))
        parts = []
        w = self.worker
        if w and w.is_alive() and time.time() - w.last_tick > 20:
            parts.append("⚠ Takip 20 sn'dir yeni kare işleyemedi (OCR takılmış olabilir)")
        if overlap:
            parts.append("⚠ Bu pencere '%s' bölgesini kapatıyor, kenara çek" % overlap)
        parts.append("kaynak %s · tur %d · %d ms · log %d satır (%d mavi) · okunan %d · hizalanamayan %d · parti %d · hata %d" % (
            d.get("source", "-"), d["ticks"], d["ms"], d["rows"], d["blue"], d["ocr"], d["align_fail"], d["board"], d["errors"]))
        if d["last"]:
            parts.append("son: %s" % d["last"])
        if core.LAST_ERR[0]:
            parts.append("OCR hatası: %s" % core.LAST_ERR[0])
        warn = parts[0].startswith("⚠")
        self.lbl_dbg.config(text="  ·  ".join(parts), fg=WARN if warn else MUTED)
        self.foot_dot.config(fg=(WARN if warn else GREEN) if self.worker else DIM)

        st = s["state"]
        if s.get("paused"):
            self._pill("❚❚ DURAKLATILDI", AMBER, "#2a2112")
        elif self.worker and s["active"]:
            self._pill("● UYARI", "white", ui.RED_D)
        elif self.worker:
            self._pill("● ÇALIŞIYOR", GREEN, "#10281d")
        if st.get("game"):
            self.chip_dc.set("OYUN KAPALI", BAD)
        else:
            self.chip_dc.set("KOPTU" if st["dc"] else "Bağlı", BAD if st["dc"] else GOOD)
        self.chip_dead.set(("ÖLDÜ" if st["dead"] else "Hayatta") if s["main"] == "Karakter" else
                           ("%s · ÖLDÜ" % s["main"] if st["dead"] else s["main"]), BAD if st["dead"] else GOOD)
        g = s.get("my_genie")
        if not self.cfg.get("genie_enabled"):
            self.chip_genie.set("izlenmiyor", MUTED)
        elif not g or g["running"] is None:
            self.chip_genie.set("bilinmiyor", MUTED)
        elif g["running"]:
            self.chip_genie.set("Açık", GOOD)
        else:
            mins = int((time.time() - (g["stopped"] or time.time())) // 60)
            self.chip_genie.set("KAPALI (%d dk)" % mins, BAD if g["alarmed"] else WARN)
        pn = s.get("party_names") or []
        who = " · ".join([s["main"]] + pn) if pn else ""          # 4.8: partideki oyuncular
        if s.get("solo") and s["party_now"] is not None:
            self.chip_party.set("Solo", MUTED, sub="")
        elif s["party_now"] is None:
            self.chip_party.set("okunuyor…", FG, sub=who)
        else:
            ref = "/%d" % s["ref"] if s["ref"] else ""
            self.chip_party.set("%d%s üye" % (s["party_now"], ref), WARN if st["party_low"] else GOOD, sub=who)
        net = s.get("gold_net")
        self.chip_coin.set(core.fmt_coin(s["coins"]) + (" · %s%s" % ("+" if net >= 0 else "−", core.fmt_coin(abs(net)))
                                                        if net is not None else ""), GOLD,
                           sub=("başlangıç %s" % core.fmt_int(s["gold_start"])) if s.get("gold_start") is not None
                           else ("başlangıç: envanteri aç" if self.worker else ""))
        act = max(1, s.get("active_sec", 0))
        rate = s["value_me"] * 3600.0 / act if act >= 120 else 0
        self.chip_rate.set("~%s / sa" % core.fmt_coin(rate) if rate else "—", GREEN if rate else MUTED)
        inv = s.get("inv") or {}
        if not self.cfg.get("inv_enabled"):
            self.chip_inv.set("izlenmiyor", MUTED)
        elif not inv.get("seen"):
            self.chip_inv.set("okunuyor…", FG)
        elif not inv.get("visible"):
            self.chip_inv.set("görünmüyor", WARN)
        else:
            free = inv["total"] - inv["used"]
            col = BAD if st.get("inv") else (WARN if free <= int(self.cfg.get("inv_free", 0)) + 2 else GOOD)
            ie = s.get("inv_eta")
            self.chip_inv.set("%d / %d dolu" % (inv["used"], inv["total"]), col,
                              sub="~%s içinde dolar" % core.fmt_eta(ie[1]) if ie and ie[1] > 0 else "")
        self._refresh_extra(s, st)
        self._coin_feed(s)
        if force or s["version"] != self.last_version:
            self.last_version = s["version"]
            self._fill_tree(s)
            self._fill_unknown(s)
            self._summary(s)
            self._draw_charts(s)
        elif time.time() - self._retext_t > 20:             # 4.8: kapalı satırlardaki 'son: …, N dk önce' güncel kalsın
            self._retext_nodes()
        self._mini_render(s)                                # 4.8
        self._render_valuable(s)                            # 4.8: değerli eşyalar · canlı
        if self.tray and self.worker and self.started_at:
            self.tray.set_title("KO Takip — %s · %s" % (core._hms(s.get("active_sec", 0)),
                                                         "duraklatıldı" if s.get("paused") else (", ".join(s["active"]) or "sorun yok")))

    def _coin_feed(self, s):
        """4.8: Ana ekrandaki canlı olaylara 'Picked up X Coins' satırları."""
        lb = getattr(self, "events_live", None)
        cr = s.get("coin_recent") or []
        last = getattr(self, "_coin_feed_t", 0)
        new = [(t, c) for t, c in cr if t > last]
        if lb is None or not new:
            return
        for t, c in new:
            lb.insert(0, "%s  Picked up %d Coins" % (datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S"), c))
            lb.itemconfig(0, fg="#d6b45c")
        self._coin_feed_t = new[-1][0]
        if lb.size() > MAX_EVENTS:
            lb.delete(MAX_EVENTS, "end")

    def _refresh_extra(self, s, st):
        """4.2: mob, kendi can/mana, ağırlık, pot kartları."""
        act = max(1, s.get("active_sec", 0))
        k = s.get("kills", 0)
        kd = s.get("kills_drop") or 0                   # 4.8: coin gelmeyen moblar eşyadan tahmin
        sub = "" if self.chip_kill.sub is not None else None
        if kd:
            sub = "coin gelmiyor · drop'lardan tahmin" if kd >= k else "drop'lardan tahmin: %d" % kd
        if k:
            self.chip_kill.set("%d%s%s" % (k, "  ·  ~%d/sa" % round(k * 3600.0 / act) if act >= 300 else "",
                                           "  ·  %s" % s["mob"] if s.get("mob") else ""), GREEN, sub=sub)
        else:
            self.chip_kill.set("—" if self.worker else "—", MUTED, sub=sub)
        me = s.get("self") or {}
        if not self.cfg.get("self_enabled"):
            self.chip_self.set("izlenmiyor", MUTED)
        elif me.get("hp"):
            hp = me["hp"]
            p = 100.0 * hp[0] / hp[1]
            t = "%%%d  (%d/%d)" % (p, hp[0], hp[1])
            if me.get("mp"):
                t += "  ·  mana %%%d" % (100.0 * me["mp"][0] / me["mp"][1])
            self.chip_self.set(t, BAD if st.get("self_hp") else (WARN if st.get("self_mp") else GOOD))
        else:
            self.chip_self.set("okunuyor…" if self.worker else "—", FG if self.worker else MUTED)
        wt = s.get("weight")
        if not self.cfg.get("weight_enabled"):
            self.chip_weight.set("izlenmiyor", MUTED)
        elif wt:
            p = 100.0 * wt[0] / wt[1]
            we = s.get("weight_eta")
            self.chip_weight.set("%%%d" % p, BAD if st.get("weight") else
                                 (WARN if p >= int(self.cfg.get("weight_pct", 95)) - 10 else GOOD),
                                 sub="~%s içinde dolar" % core.fmt_eta(we[1]) if we and we[1] > 0 else "")
        else:
            self.chip_weight.set("envanter kapalı" if self.worker else "—", MUTED)
        pots = s.get("pots") or {}
        if not self.cfg.get("pots_enabled"):
            self.chip_pot.set_rows([], MUTED, "izlenmiyor")
        elif any(v is not None for v in pots.values()):
            # 4.2: alt alta; her potun sayısı kendi renginde (HP kırmızı, MP'ler mavi tonları); eşiğin altındaysa ⚠ sarı
            rows, mp = [], 0
            for name, v in pots.items():
                if "HP" in name.upper():
                    col = "#ff6b6b"
                elif "genie" in name.lower():
                    col = GREEN
                elif "wolf" in name.lower():
                    col = "#ff9f68"
                else:
                    col = (BLUE, ui.CYAN, PURPLE)[mp % 3]
                    mp += 1
                pe = (s.get("pots_eta") or {}).get(name)
                label = name + ("  ·  ~%s" % core.fmt_eta(pe[1]) if pe else "")      # 4.3: bitişe kalan süre
                used = (s.get("pots_used") or {}).get(name)
                if used:
                    label += "  ·  %d harcandı" % used                                   # 4.6.1
                rows.append((label, "%d" % v if v is not None else "0", col))      # 4.8: envanterde yoksa 0
            self.chip_pot.set_rows(rows, GOOD)
        else:
            self.chip_pot.set_rows([], MUTED, "envanteri aç" if self.worker else "—")

    def _kind(self, label, s):
        if label in s.get("unknown", ()):
            return "unknown"
        return "valuable" if self.itemdb.valuable(label) else "normal"

    def _summary(self, s):
        s = self._view(s)                                              # 4.7
        self.big_drops.title.config(text=("Bu tur drop · tur %d" % s.get("tur_n", 1) if s.get("_tur")
                                          else "Toplam drop").upper())
        cnt = {"valuable": 0, "normal": 0, "unknown": 0}
        mine = self._mine()
        for who, ctr in s["items"].items():
            if mine and who != s["main"]:
                continue
            for label, c in ctr.items():
                cnt[self._kind(label, s)] += c
        total = sum(cnt.values())
        for k, c in self.chips.items():
            c.set(count=total if k == "all" else cnt[k])
        self.big_drops.set("%d" % total, "adet", "değerli %d · normal %d · tanınmayan %d" % (cnt["valuable"], cnt["normal"], cnt["unknown"]),
                           badge=("↑ +%d son 30 dk" % s.get("drops_30", 0)) if s.get("drops_30") else "",
                           badge_bg="#10281d", parts=[(cnt["valuable"], GOLD), (cnt["normal"], ui.BLUE), (cnt["unknown"], AMBER)])
        val = s["value_me"] if mine else s["value_total"]
        coin_val = s["coins"] if mine else s.get("coins_party", s["coins"])     # 4.5: partide coin ortak
        items_val = val - coin_val
        self.big_value.title.config(text=("Tahmini kazancın" if mine else "Partinin tahmini toplamı").upper())
        pot = s.get("pot_cost") or 0
        self.big_value.set(core.fmt_int(val), "coin",
                           "Coin %s  ·  eşya %s%s%s" % (core.fmt_coin(coin_val), core.fmt_coin(items_val),
                                                       "  ·  pot −%s" % core.fmt_coin(pot) if pot else "",
                                                       "  ·  parti: %s" % core.fmt_coin(s["value_total"]) if mine else ""))
        self.chip_value.set(core.fmt_int(val), GOLD if val else MUTED,
                            sub="coin %s · eşya %s%s" % (core.fmt_coin(coin_val), core.fmt_coin(items_val),
                                                         " · pot −%s" % core.fmt_coin(pot) if pot else "")
                            + (" · %s" % ("bu tur" if s.get("_tur") else "oturum")))
        act = max(1, s.get("active_sec", 0))
        net = s.get("gold_net")
        if act >= 120:
            sub = ("Altın net: %s%s" % ("+" if (net or 0) >= 0 else "−", core.fmt_coin(abs(net))) if net is not None
                   else "Altın okunmuyor (envanter açık olmalı)")
            if pot and mine:                            # 4.6: pot masrafı düşülmüş net hız
                sub = "net ~%s / sa (pot düşülmüş)  ·  %s" % (core.fmt_coin((s["value_me"] - pot) * 3600.0 / act), sub)
            self.big_rate.set("~%s" % core.fmt_coin(val * 3600.0 / act), "/ saat", sub)
            # 4.7: yalnız topladığın coin ('Picked up X Coins'): eşya ve parti payı hariç
            c30 = s.get("coins_30")
            self.big_coin.set("~%s" % core.fmt_coin(s["coins"] * 3600.0 / act), "/ saat",
                              "toplam %s coin%s" % (core.fmt_coin(s["coins"]),
                                                   ("\n" + "son 30 dk: ~%s / sa" % core.fmt_coin(c30 * 2)) if c30 is not None and act >= 1800 else ""))
        else:
            self.big_rate.set("—", "", "2 dakika sonra hesaplanır")
            self.big_coin.set("—", "", "toplam %s coin" % core.fmt_coin(s.get("coins", 0)))
        dr = list(s.get("drops") or [])          # 4.6.9: kart 'Kişi' seçiminden bağımsız: partideki herkes
        if dr:
            t, who, label = dr[-1]
            ago = int(time.time() - t)
            # 4.6.9: partideki herkesin en son aldığı drop (en yeni en üstte)
            last = collections.OrderedDict()
            for t2, w2, l2 in reversed(dr):
                if w2 not in last:
                    last[w2] = (t2, l2)
            names = [s["main"]] + list(s.get("party_members") or [])
            for n in names:
                last.setdefault(n, None)
            L = []
            for w2, v in last.items():
                if v is None:
                    L.append("%s → —" % w2)
                else:
                    a2 = int(time.time() - v[0])
                    L.append("%s → %s · %s" % (w2, v[1], "%d dk" % (a2 // 60) if a2 >= 60 else "%d sn" % a2))
            self.big_last.set("%d dk %02d sn" % (ago // 60, ago % 60) if ago >= 60 else "%d sn" % ago, "önce",
                              "\n".join(L[:8]))
            self.chip_last.set("%s → %s · %s önce" % (who, label, "%d dk %02d sn" % (ago // 60, ago % 60) if ago >= 60
                                                      else "%d sn" % ago), BLUE, sub="\n".join(L[:8]))
        else:
            self.big_last.set("—", "", "henüz drop yok")
            self.chip_last.set("—", MUTED, sub="henüz drop yok")

    def _match(self, label, who, s):
        f = self.drop_filter
        if f != "all" and self._kind(label, s) != f:
            return False
        q = self.drop_search.get().casefold()
        return not q or q in label.casefold() or q in who.casefold()

    def _fill_tree(self, s):
        """Sadece veri değişince yeniden çizer; açık/kapalı satırları (ayarda saklanır), seçimi ve kaydırmayı korur.
        4.8: Kişiye göre (karakter → eşyaları) ya da Eşyaya göre (eşya → kimde kaç tane); Adet / Birim değer sırası."""
        self._tree_sync()                                              # 4.8: kaçan aç/kapa olayı da kaydedilsin
        self._watch_valuable(s)                                        # 4.8: kapalı karaktere değerli drop
        s = self._view(s)                                              # 4.7
        old_rows, self._tree_rows = self._tree_rows, {}
        t = self.tree
        y = t.yview()[0]
        sel = t.selection()
        sel_label = old_rows.get(sel[0]) if sel else None
        sel_par = self._tree_names.get(t.parent(sel[0])) if sel and self._tree_view == "group" else None
        t.delete(*t.get_children())
        self._tree_view = "item" if self.drop_view.get() == "item" else "group"
        self._tree_names, self._node_label, self._node_last = {}, {}, {}
        prices = s.get("prices", {})
        noearn = set(s.get("noearn") or ())            # 4.8: kazanca dahil değil
        rates = core.drop_rates(s)                  # 4.3: 'her ~N mobda 1' (parti geneli)
        q = self.drop_search.get()
        mine = self._mine()
        coin = bool(self.cfg.get("drop_coin", True)) and self.drop_filter == "all" and not q
        key, asc = self._drop_sort()

        def srt(xs, cnt, label):        # Adet / Birim değer; eşitlerde önceki sıra (adet çoktan aza, ad) korunur
            if key == "birim":
                return sorted(xs, key=lambda x: (prices.get(label(x), 0), cnt(x)), reverse=not asc)
            return sorted(xs, key=cnt, reverse=not asc)

        def ptext(label):
            p = prices.get(label, 0)
            return core.fmt_coin(p) if p else ("hariç" if label in noearn else "—")

        def rtext(label):
            return core.rate_text(rates[label]) if label in rates else ""

        last = {}                                       # kapalı satır özeti: filtreye uyan son drop
        for ts, who, label in s.get("drops") or []:
            if (not mine or who == s["main"]) and self._match(label, who, s):
                last[who] = (ts, label)
                last[("i", label)] = (ts, who)

        def node(text, values, k, tags, lastv):
            n = t.insert("", "end", text=text, values=values, open=self._is_open(k), tags=tags)
            self._tree_names[n], self._node_label[n] = k, text
            if lastv:
                self._node_last[n] = lastv
            return n

        done = False
        if self._tree_view == "group":
            for name, total, value, rows in core.report_rows(s):
                if mine and name != s["main"]:
                    continue
                coins = [r for r in rows if r[0] == "Coin" and coin]
                rows = [r for r in rows if r[0] != "Coin" and self._match(r[0], name, s)]
                if not rows and (self.drop_filter != "all" or q):
                    continue
                nd = node(name, ("%d eşya" % total if total else "", "", core.fmt_coin(value) if value else "", ""),
                          name, ("char",), last.get(name))
                for label, val, unk, v in coins + srt(rows, lambda r: int(r[1]), lambda r: r[0]):
                    kind = "coin" if label == "Coin" else self._kind(label, s)
                    tags = {"unknown": ("unk",), "valuable": ("val",), "coin": ("coin",)}.get(kind, ())
                    text = label + ("  ?" if unk else ("  ★" if kind == "valuable" else ""))
                    iid = t.insert(nd, "end", text=text, values=(val, "" if label == "Coin" else ptext(label),
                                                                  core.fmt_coin(v) if v else "", rtext(label)), tags=tags)
                    if label != "Coin":
                        self._tree_rows[iid] = label
                        if not done and label == sel_label and sel_par in (None, name):
                            t.selection_set(iid)
                            done = True
                self._node_look(nd)
        else:                                           # 4.8: Eşyaya göre
            agg = collections.OrderedDict()
            for name, total, value, rows in core.report_rows(s):
                if mine and name != s["main"]:
                    continue
                for label, val, unk, v in rows:
                    if label == "Coin":
                        if not coin:
                            continue
                        n = v
                    elif self._match(label, name, s):
                        n = int(val)
                    else:
                        continue
                    a = agg.setdefault(label, {"n": 0, "v": 0, "unk": unk, "who": []})
                    a["n"] += n
                    a["v"] += v
                    a["who"].append((name, n, v))
            labels = sorted((l for l in agg if l != "Coin"), key=lambda l: (-agg[l]["n"], l.lower()))
            labels = (["Coin"] if "Coin" in agg else []) + srt(labels, lambda l: agg[l]["n"], lambda l: l)
            for label in labels:
                a = agg[label]
                if label == "Coin":
                    nd = node("Coin", (core.fmt_coin(a["n"]), "", core.fmt_coin(a["v"]) if a["v"] else "", ""), label,
                              ("charcoin",), None)
                else:
                    kind = self._kind(label, s)
                    nd = node(label + ("  ?" if a["unk"] else ("  ★" if kind == "valuable" else "")),
                              (str(a["n"]), ptext(label), core.fmt_coin(a["v"]) if a["v"] else "", rtext(label)), label,
                              {"unknown": ("charunk",), "valuable": ("charval",)}.get(kind, ("char",)), last.get(("i", label)))
                    self._tree_rows[nd] = label
                    if not done and label == sel_label:
                        t.selection_set(nd)
                        done = True
                for name, n, v in sorted(a["who"], key=lambda w: -w[1]):
                    iid = t.insert(nd, "end", text=name, values=(core.fmt_coin(n) if label == "Coin" else str(n), "",
                                                                  core.fmt_coin(v) if v else "", ""))
                    if label != "Coin":
                        self._tree_rows[iid] = label
                self._node_look(nd)
        t.yview_moveto(y)
        self._retext_t = time.time()
        self._tree_head()
        tt = self.ttree
        tt.delete(*tt.get_children())
        for n, (ts, who, label) in enumerate(reversed(s.get("drops") or [])):
            if (mine and who != s["main"]) or not self._match(label, who, s):
                continue
            kind = self._kind(label, s)
            p = prices.get(label, 0)
            iid = tt.insert("", "end", iid="t%d" % n, values=(
                datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S"), who,
                label + ("  ?" if kind == "unknown" else ("  ★" if kind == "valuable" else "")),
                core.fmt_coin(p) if p else ("hariç" if label in noearn else "—")),
                tags={"unknown": ("unk",), "valuable": ("val",)}.get(kind, ("odd",) if n % 2 else ()))
            self._tree_rows[iid] = label

    def _fill_unknown(self, s):
        cur = list(self.unk_list.get(0, "end"))
        new = sorted(s.get("unknown", []))
        if cur != new:
            self.unk_list.delete(0, "end")
            for u in new:
                self.unk_list.insert("end", "  " + u)

    def _draw_charts(self, s):
        s = self._view(s)                                              # 4.7
        if not s:
            ui.draw_bars(self.dist_canvas, [])
            ui.draw_area_chart(self.chart_canvas, [], [])
            return
        rows = []
        vals = s.get("value", {})
        tot = sum(sum(c.values()) for c in s["items"].values()) or 1
        for name, ctr in sorted(s["items"].items(), key=lambda x: -sum(x[1].values()))[:6]:
            n = sum(ctr.values())
            v = vals.get(name, 0)
            rows.append((name, "%d drop%s" % (n, " · %s" % core.fmt_coin(v) if v else ""), n / float(tot)))
        ui.draw_bars(self.dist_canvas, rows)
        h = s.get("hourly") or []
        ui.draw_area_chart(self.chart_canvas, h, ["%d. sa" % (i + 1) for i in range(len(h))], GOLD, core.fmt_coin)

    def _overlap_region(self, win=None):
        """Pencere (verilmezse ana pencere) ekrandan okunan bir bölgenin üstünde mi? 4.8: mini ekran için de."""
        try:
            if win is None:
                if self.state() != "normal":
                    return None
                win = (self.winfo_rootx(), self.winfo_rooty(),
                       self.winfo_rootx() + self.winfo_width(), self.winfo_rooty() + self.winfo_height())
            for k, box in self.cfg["regions"].items():
                if core._valid_box(box) and core.boxes_overlap(win, box):
                    return core.REGION_NAMES.get(k, k)
        except Exception:
            pass
        return None

    def _set(self, lbl, text, color):
        lbl.config(text=text, fg=color)

    def _tick1s(self):
        try:
            if self.worker and self.started_at:
                self.lbl_clock.config(text=core._hms(self.worker.tracker.active_seconds()))
                mins = max(1, int(self.cfg.get("autosave_min", 5)))
                if time.time() - self.last_autosave >= mins * 60:
                    self.last_autosave = time.time()
                    self._autosave()
            self._render_alarm()
            self._flush_party_notices()
            self._mini_render(self.last_snap if self.worker else None)     # 4.8: saat ve uyarı yanıp sönmesi
            self._scheduler()
            self._tg_tick()
            if time.time() - self._min_t >= 60:          # 4.6: dakikalık işler
                self._min_t = time.time()
                self._report_tick()
                self._dry_tick()
                self._market_tick()
                self._check_staged()                         # 4.8: yeni sürüm bırakıldı mı
        except Exception:
            log_error("saat", traceback.format_exc())
        self.after(1000, self._tick1s)

    def _scheduler(self):
        now = datetime.datetime.now()
        today = now.date().isoformat()
        minute = now.hour * 60 + now.minute

        def at(hhmm):
            h, m = hhmm.split(":")
            return int(h) * 60 + int(m)

        st, sp = self.cfg.get("sched_start"), self.cfg.get("sched_stop")
        if st and not self.worker and self._sched.get("start") != today:
            d = (minute - at(st)) % 1440
            if d < 10 and time.time() - self._sched.get("try", 0) >= 30:   # başlayamazsa 10 dk boyunca 30 sn'de bir dene
                self._sched["try"] = time.time()
                self.add_event("Zamanlayıcı: takip başlatılıyor", "info")
                if self.start(quiet=True):
                    self._sched["start"] = today
        if sp and self.worker and self._sched.get("stop") != today and minute == at(sp):
            self._sched["stop"] = today
            self.add_event("Zamanlayıcı: takip durduruluyor", "info")
            self.stop()
        h = int(self.cfg.get("stop_after_h", 0) or 0)
        if h and self.worker and self.started_at and time.time() - self.started_at >= h * 3600:
            self.add_event("Zamanlayıcı: %d saat doldu, takip durduruluyor" % h, "info")
            self.stop()

    # ---------------------------------------------------------- rapor
    def _autosave(self):
        try:
            os.makedirs(REPORT_DIR, exist_ok=True)
            with open(os.path.join(REPORT_DIR, "_otomatik_kayit.txt"), "w", encoding="utf-8") as f:
                f.write(core.build_report(self.worker.tracker))
        except Exception:
            log_error("otomatik kayıt", traceback.format_exc())

    def _save_report(self, tr):
        try:
            os.makedirs(REPORT_DIR, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            base = os.path.join(REPORT_DIR, "rapor_" + stamp)
            text = core.build_report(tr)
            with open(base + ".txt", "w", encoding="utf-8") as f:
                f.write(text)
            with open(base + ".html", "w", encoding="utf-8") as f:
                f.write(core.build_html(tr, base_dir=REPORT_DIR))
            with open(base + ".csv", "w", encoding="utf-8-sig") as f:
                f.write(core.build_csv(tr))
            return text, base
        except Exception:
            tb = traceback.format_exc()
            log_error("rapor", tb)
            messagebox.showerror("KO Takip", "Rapor kaydedilemedi:\n%s" % tb.strip().splitlines()[-1])
            return None

    def _show_report(self, text, base):
        win = tk.Toplevel(self)
        win.title("KO Takip Raporu")
        win.geometry("560x620")
        win.configure(bg=BG)
        box = tk.Text(win, bg=PANEL, fg=FG, font=("Consolas", 11), relief="flat", wrap="word")
        box.pack(fill="both", expand=True, padx=10, pady=10)
        box.insert("1.0", text)
        box.config(state="disabled")
        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", padx=10, pady=(0, 10))

        def copy():
            self.clipboard_clear()
            self.clipboard_append(text)

        self._btn(row, "Kopyala", copy).pack(side="left")
        self._btn(row, "Tarayıcıda aç", lambda: open_path(base + ".html")).pack(side="left", padx=6)
        self._btn(row, "Klasörü aç", lambda: open_path(REPORT_DIR)).pack(side="left")
        tk.Label(win, text="Kaydedildi: Raporlar\\%s.txt / .html / .csv  ·  Geçmiş sekmesine eklendi" % os.path.basename(base),
                 bg=BG, fg=MUTED).pack(anchor="w", padx=10, pady=(0, 8))

    # ------------------------------------------------------------ test
    def run_test(self):
        if not core.tesseract_version():
            messagebox.showerror("KO Takip", "Tesseract OCR bulunamadı. Kur_ve_Baslat.bat'ı tekrar çalıştır.")
            return
        self.btn_test.config(state="disabled")
        self.withdraw()                       # pencere oyunun üstündeyse ekran görüntüsüne girmesin
        self.after(400, self._test_grab)

    def _test_grab(self):
        try:
            frame, err, src, found, rep = grab_game(self.cfg, diag=True)
        except Exception as e:
            frame, err, src, found, rep = None, str(e), "-", False, ""
        self.deiconify()
        self._test_diag = rep
        if frame is None:
            self.btn_test.config(state="normal")
            messagebox.showerror("KO Takip", "Görüntü alınamadı: %s\n\n%s" % (err, rep))
            return
        self._test_src = "oyun penceresinden (önü kapalı olsa da çalışır)" if src == "pencere" else \
            ("ekrandan (oyun görünür olmalı)" if found else "ekrandan — oyun penceresi bulunamadı")
        self.set_banner("Test ediliyor… (birkaç saniye)")
        regions = dict(self.cfg["regions"])
        cfg = dict(self.cfg)

        def work():
            try:
                self.q.put(("test", tracker.diagnose(frame, regions, cfg), None))
            except Exception:
                log_error("test", traceback.format_exc())
                self.q.put(("error", "Test başarısız: " + traceback.format_exc().strip().splitlines()[-1], "warn"))
                self.q.put(("test", None, None))
        threading.Thread(target=work, daemon=True).start()

    def _show_test(self, res):
        self.btn_test.config(state="normal")
        self.set_banner("Takip çalışıyor…" if self.worker else "Test tamamlandı.")
        self._running_text = None
        if not res:
            return
        win = tk.Toplevel(self)
        win.title("KO Takip – Bölge testi")
        win.geometry("660x760")
        win.configure(bg=BG)
        txt = tk.Text(win, bg=PANEL, fg=FG, font=("Consolas", 10), relief="flat", wrap="word")
        sb = ttk.Scrollbar(win, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True, padx=10, pady=10)
        txt.tag_configure("h", font=("Segoe UI", 11, "bold"), foreground="#7fb2ff", spacing1=8)
        win._imgs = []
        txt.insert("end", "Görüntü kaynağı: %s\n" % getattr(self, "_test_src", "?"), "h")
        if getattr(self, "_test_diag", ""):
            txt.insert("end", self._test_diag + "\n")
        for k, r in res.items():
            txt.insert("end", "%s\n" % core.REGION_NAMES.get(k, k).capitalize(), "h")
            if r["crop"] is not None:
                img = Image.fromarray(r["crop"][:, :, ::-1])
                img.thumbnail((600, 240))
                ph = ImageTk.PhotoImage(img)
                win._imgs.append(ph)
                txt.image_create("end", image=ph)
                txt.insert("end", "\n")
            for line in r["lines"]:
                txt.insert("end", line + "\n")
        txt.config(state="disabled")

    # ------------------------------------------------------ kalibrasyon
    def calibrate(self):
        if self.worker:
            messagebox.showinfo("KO Takip", "Önce takibi durdur.")
            return
        self.withdraw()
        self.after(600, self._calibrate_go)

    def _calibrate_go(self):
        try:
            shot, warn, src, found = grab_game(self.cfg)
        except Exception as e:
            shot, warn, found = None, str(e), False
        if shot is None:
            self.deiconify()
            messagebox.showerror("KO Takip", "Görüntü alınamadı: %s" % warn)
            return
        space = "client" if found else "screen"
        H, W = shot.shape[:2]
        img = Image.fromarray(shot[:, :, ::-1])
        top = tk.Toplevel(self)
        top.configure(bg="black")
        top.attributes("-fullscreen", True)
        top.attributes("-topmost", True)
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        k = min(sw / float(W), sh / float(H))            # oyun görüntüsü oranı bozulmadan ekrana sığdırılır
        dw, dh = int(W * k), int(H * k)
        ox, oy = (sw - dw) // 2, (sh - dh) // 2
        tkimg = ImageTk.PhotoImage(img.resize((dw, dh)))
        cv = tk.Canvas(top, width=sw, height=sh, highlightthickness=0, cursor="crosshair", bg="black")
        cv.pack()
        cv.create_image(ox, oy, anchor="nw", image=tkimg)
        cv.image = tkimg

        def to_img(x, y):
            return int(round((x - ox) / k)), int(round((y - oy) / k))

        def to_cv(x, y):
            return ox + x * k, oy + y * k

        cv.create_rectangle(sw // 2 - 470, 10, sw // 2 + 470, 82, fill="#000000", outline="", stipple="gray50")
        title = cv.create_text(sw // 2, 32, fill="yellow", font=("Segoe UI", 16, "bold"), text="")
        cv.create_text(sw // 2, 64, fill="white", font=("Segoe UI", 11),
                       text="Fareyle dikdörtgen çiz  •  Enter / sağ tık: mevcut kutuyu koru  •  Esc: iptal (değişiklik kaydedilmez)")
        regions = {kk: list(v) for kk, v in self.cfg["regions"].items()}     # iptalde eski ayarlar bozulmasın
        state = {"i": 0, "rect": None, "x": 0, "y": 0, "cur": None}

        def draw_current():
            if state["cur"]:
                cv.delete(state["cur"])
            c = regions.get(REGION_STEPS[state["i"]][0])
            if core._valid_box(c):
                state["cur"] = cv.create_rectangle(*(to_cv(c[0], c[1]) + to_cv(c[2], c[3])),
                                                   outline="#66aaff", dash=(5, 3), width=2)

        def show_step():
            cv.itemconfig(title, text=REGION_STEPS[state["i"]][1])
            draw_current()

        def finish():
            self.cfg["regions"] = regions
            self.cfg["regions_space"] = space
            save_cfg_file(self.cfg)
            top.destroy()
            self.deiconify()
            if messagebox.askyesno("KO Takip", "Bölgeler kaydedildi.\n\nŞimdi 'Test Et' ile kontrol edeyim mi?"):
                self.run_test()

        def next_step():
            state["i"] += 1
            if state["i"] >= len(REGION_STEPS):
                finish()
            else:
                show_step()

        def down(e):
            state["x"], state["y"] = e.x, e.y
            state["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#00ff88", width=2)

        def move(e):
            if state["rect"]:
                cv.coords(state["rect"], state["x"], state["y"], e.x, e.y)

        def up(e):
            if not state["rect"]:
                return
            x0, x1 = sorted((state["x"], e.x))
            y0, y1 = sorted((state["y"], e.y))
            cv.delete(state["rect"])
            state["rect"] = None
            if x1 - x0 < 20 or y1 - y0 < 8:
                return
            ax, ay = to_img(x0, y0)
            bx, by = to_img(x1, y1)
            key = REGION_STEPS[state["i"]][0]
            regions[key] = [max(0, ax), max(0, ay), min(W, bx), min(H, by)]
            cv.create_rectangle(x0, y0, x1, y1, outline="#00ff88", width=2)
            cv.create_text(x0 + 4, y0 - 10, anchor="w", fill="#00ff88", font=("Segoe UI", 10, "bold"),
                           text=core.REGION_NAMES[key])
            next_step()

        def keep(_e=None):
            next_step()

        def esc(_e):
            top.destroy()
            self.deiconify()

        cv.bind("<ButtonPress-1>", down)
        cv.bind("<B1-Motion>", move)
        cv.bind("<ButtonRelease-1>", up)
        cv.bind("<Button-3>", keep)
        top.bind("<Return>", keep)
        top.bind("<Escape>", esc)
        top.focus_force()
        show_step()

    # ------------------------------------------------------------ kapanış
    def _close(self):
        if self.worker:
            if self.state() != "normal":
                self.show_from_tray()
            # 4.2: 'kaydetmeden kapat' seçeneği kaldırıldı (üç oturum bu yüzden kayboldu): rapor ve geçmiş her zaman kaydedilir
            if not messagebox.askokcancel("KO Takip", "Takip sürüyor.\n\nTamam: raporu ve geçmişi kaydedip kapat\n"
                                                      "İptal: vazgeç (takip devam etsin)"):
                return
            self.stop(show=False)
        try:
            self._price_pr(blocking=True)               # 4.5: bekleyen fiyat değişikliği varsa gönder
        except Exception:
            log_error("fiyat PR (kapanış)", traceback.format_exc())
        if self.tray:
            self.tray.stop()
        self.destroy()

    def _tk_error(self, exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        log_error("arayüz", text)
        self.add_event("HATA: %s" % text.strip().splitlines()[-1], "warn")


def main():
    try:
        App(start_hidden="--tepside" in sys.argv, resume="--devam" in sys.argv,
            updated="--guncellendi" in sys.argv).mainloop()
    except Exception:
        tb = traceback.format_exc()
        log_error("ana", tb)
        try:
            messagebox.showerror("KO Takip", "Beklenmeyen hata:\n%s\n\nAyrıntı: hata_kaydi.txt" % tb.strip().splitlines()[-1])
        except Exception:
            pass


if __name__ == "__main__":
    main()
