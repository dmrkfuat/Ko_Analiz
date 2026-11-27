# -*- coding: utf-8 -*-
"""KO Takip - Knight Online ekran takip uygulaması.
Sadece ekrana bakar (OCR); oyuna dokunmaz, telefon araması yapmaz."""
import os, sys, json, time, threading, queue, datetime, traceback, re, collections, subprocess, types

import ortam
from ortam import (FROZEN, APP_DIR, CFG_PATH, REPORT_DIR, SHOT_DIR, ERR_LOG, ITEMS_PATH, HISTORY_PATH, STATUS_PATH,
                   RESUME_PATH, MARKET_PATH, CAPTURE_DIAG_PATH, log_error, save_cfg_file, open_path, set_autostart)

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, simpledialog

try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)   # ekran ölçeklendirmesinde gerçek piksel koordinatları
except Exception:
    pass

try:
    import cv2
    from PIL import Image, ImageTk
    import core
    import capture
    import tracker
    import itemdb
    import tray as traymod
    import ui
    import ko_telegram as tgmod
    import ko_fiyat_pr
    import ko_piyasa
    import analiz
    import metinler                      # Telegram / özet metinleri
    import okuma                         # okuma döngüsü (Worker), tek kare yakalama
    from okuma import Worker, grab_game, write_capture_diag
    import mini                          # 4.8: mini bilgi ekranı
    from arayuz.ortak import (REGION_HELP, REGION_STEPS, BG, FG, PANEL, MUTED, DIM, GOOD, BAD, WARN, GOLD, GREEN, AMBER,
                              BLUE, PURPLE, EVENT_COLORS, MAX_EVENTS, CAPTURE_MODES, KIND_LABELS, _ago_txt)
    from arayuz import (ortak as _ortak, oturum as _oturum, guncelleme as _guncelleme, telegram as _telegram,
                        pazar as _pazar, sekme_ana as _sekme_ana, sekme_droplar as _sekme_droplar,
                        sekme_esyalar as _sekme_esyalar, sekme_gecmis as _sekme_gecmis, sekme_analiz as _sekme_analiz,
                        sekme_ayarlar as _sekme_ayarlar)
    from arayuz.oturum import OturumBolumu
    from arayuz.guncelleme import GuncellemeBolumu
    from arayuz.telegram import TelegramBolumu
    from arayuz.pazar import PazarBolumu
    from arayuz.sekme_ana import AnaEkranSekmesi
    from arayuz.sekme_droplar import DroplarSekmesi
    from arayuz.sekme_esyalar import EsyalarSekmesi
    from arayuz.sekme_gecmis import GecmisSekmesi
    from arayuz.sekme_analiz import AnalizSekmesi
    from arayuz.sekme_ayarlar import AyarlarSekmesi
except Exception:                                    # pragma: no cover - kurulum eksikse
    _tb = traceback.format_exc()
    log_error("başlangıç", _tb)
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror("KO Takip", "Gerekli paketler yüklenemedi:\n\n%s\n\nKur_ve_Baslat.bat'ı tekrar çalıştır."
                         % _tb.strip().splitlines()[-1])
    sys.exit(1)

# ------------------------------------------------------------------ eski adlar
# Testler ve eski betikler yolları / yardımcıları ko_takip.X = ... ile değiştirir (ör. HISTORY_PATH, time, grab_game).
# Kod bölündükten sonra da aynı etkiyi görsün diye değişiklik, eskiden bu dosyada olan kodun taşındığı modüllere
# (yalnız onlara: core / tracker gibi kendi adları olan modüllere değil) de yazılır.
_ALT_MODULLER = [ortam, metinler, okuma, _ortak, _oturum, _guncelleme, _telegram, _pazar, _sekme_ana, _sekme_droplar,
                 _sekme_esyalar, _sekme_gecmis, _sekme_analiz, _sekme_ayarlar]


class _EskiAdlar(types.ModuleType):
    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        for m in _ALT_MODULLER:
            if name in vars(m):
                setattr(m, name, value)


sys.modules[__name__].__class__ = _EskiAdlar


# ===================================================================== arayüz
class App(AnaEkranSekmesi, DroplarSekmesi, EsyalarSekmesi, GecmisSekmesi, AnalizSekmesi, AyarlarSekmesi, OturumBolumu,
          TelegramBolumu, PazarBolumu, GuncellemeBolumu, tk.Tk):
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

    # ------------------------------------------------------------ kontrol
    def _warn(self, msg, quiet):
        if quiet:
            self.add_event(msg, "warn")
            self.set_banner("⚠ " + msg, "#1b1b1b", WARN)
        else:
            messagebox.showwarning("KO Takip", msg)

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
