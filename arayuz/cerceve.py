# -*- coding: utf-8 -*-
"""Ana pencerenin çerçevesi: kurulum (__init__, _build), widget yardımcıları, olay kuyruğunu boşaltma
(_poll / _drain), saniyelik ve dakikalık zamanlayıcılar, spot seçimi ve kapanış."""
import datetime, queue, time, traceback

import bekci

import tkinter as tk
from tkinter import messagebox, ttk

from PIL import ImageTk

import core
import itemdb
import ko_piyasa
import ko_telegram as tgmod
import tracker
import tray as traymod
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, DIM, WARN, GREEN, AMBER, EVENT_COLORS, MAX_EVENTS
from ortam import CFG_PATH, ITEMS_PATH, HISTORY_PATH, MARKET_PATH, log_error, save_cfg_file


class Cerceve(object):
    """App'in ana pencere çerçevesi; diğer bölümler bunun kurduğu nesneleri (self.cfg, self.q, self.tg ...) kullanır."""

    POLL_MS = 400

    def __init__(self, start_hidden=False, resume=False, updated=False, web=False):
        super().__init__()
        self._web_init()                 # 4.8: web arayüzü (sunucu düğmeye basılınca açılır)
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
                                 cmd_fn=self._tg_command,
                                 state_fn=lambda: (bool(self.worker), bool(self.worker and self.worker.tracker.paused)))
        self._sum_base = None          # 4.2: Telegram özeti için son özetteki değerler
        self._min_t = time.time() - 50     # 4.6: dakikalık işler (açılıştan ~10 sn sonra ilk kez)
        self._dry_cache, self._dry_note = None, None
        self.market = ko_piyasa.Market(MARKET_PATH)          # 4.6.4
        self._learn_base_grades()                            # 4.8: düşen + seviyesi, pazarın son kaydından
        self._market_force = True                            # 4.7.3: açılışta güncel pazar verisi (6 sa beklemeden)
        self._market_apply_until = 0                         # bu ana kadar gelen veri süren takibe de uygulanır
        self.lbl_market = None
        self.mini = None                 # 4.8: mini bilgi ekranı (açıkken MiniOverlay: solda saydam yazılar)
        self._game_win = (None, 0.0)     # 4.8: takip yokken bulunan oyun penceresi (hwnd, aranma zamanı)
        self._remind = {}              # 4.2: süren kritik uyarı -> (ilk, son hatırlatma, kaçıncı)
        self._held_party = []          # 4.8: bekletilen parti değişimi bildirimleri [(zaman, metin)]
        self._resume_t, self._resume_fail, self._resume_force = time.time(), False, False     # 4.8: devam kaydı
        self._ui_beat = time.time()    # 4.8: arayüz döngüsünün son turu (kilitlenme bekçisi)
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
        self._boot_t = time.time()               # 4.8: bu programdan önce biten takip (geçmişten devam için)
        if updated:
            self.add_event("Güncellendi: KO Takip v%s" % core.VERSION, "info")
            self.set_banner("Güncellendi: KO Takip v%s%s" % (
                core.VERSION, " — takip birazdan kaldığı yerden devam ediyor" if resume else ""))
        if resume:
            self.after(5000, self._resume_after_update)
        else:
            self.after(1200, self._resume_boot)      # 4.8: yarım kalan takip (çökme / zorla kapanma) var mı
        self._bekci = bekci.Bekci(self._beats, self._stalled, self._unstalled)
        self._bekci.start()
        if web or self.cfg.get("web_auto"):
            self.after(1500, self.web_ac)                # 4.8: açılışta web arayüzü ('--web' ya da ayar)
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
            t.heading(c, text=ui.upper(h), anchor="w")
            t.column(c, width=w, minwidth=40, anchor="w", stretch=(c == stretch_col))
        sb = ttk.Scrollbar(f, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.tag_configure("odd", background="#1a2029")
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
        # 4.8 (birleştirme): web arayüzü (ikinci pencere). Başlıkta en son yerleştirilir: pencere daralıp güncelleme
        # bildirimi de görünürken yer kalmazsa önce bu düğme kırpılır, Spot kutusu ve Mini ekran yerinde kalır.
        self.btn_web = ui.Btn(head, "◳  Web", self.web_ac)
        self.btn_web.pack(side="right", padx=(8, 0))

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

    def set_banner(self, text, fg=FG, bg=PANEL):
        self.banner.config(text=text, fg=fg, bg=bg)

    def add_event(self, text, kind="info"):
        log = getattr(self, "_ev_log", None)
        if log is not None:
            log.append((time.time(), text, kind))        # 4.8: web arayüzünün 'Olaylar' sayfası aynı akışı okur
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
        if getattr(w.tracker, "cfg_dirty", False):                 # 4.8: karakter / yan hesaplar ayara yazıldı
            w.tracker.cfg_dirty = False
            save_cfg_file(self.cfg)
            for k in ("main_name", "own_chars", "loot_people", "party_members"):
                v = getattr(self, "sv", {}).get(k)
                if v is not None:
                    v.set(self.cfg.get(k, ""))
            if getattr(self, "_sets_sv", None) is not None:
                self._sets_sv.set(self._sets_text())                 # 4.8: hesap setleri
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
                w = self.worker
                if w:
                    # 4.8: takip kaybolmasın: son hâli kaydedilir, 'Başlat' kaldığı yerden sürdürür
                    self._save_resume(w.tracker, reason="hata", paused=bool(w.tracker.paused))
                self._finish_worker()
                self.set_banner(text + " — 'Başlat' ile yeniden dene (takip kaldığı yerden sürer).", "white", "#b8433b")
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

    # ------------------------------------------------- 4.8: kilitlenme bekçisi (bkz. bekci.py)
    def _beats(self):
        """Bekçinin izlediği döngüler: arayüz (her saniye) ve takip (her kare; takip yokken izlenmez)."""
        w = self.worker
        return {"arayüz": self._ui_beat, "takip": w.last_tick if (w is not None and w.is_alive()) else None}

    def _stalled(self, name, late, dump):
        """Bekçi iş parçacığından çağrılır: döküm hata kaydına yazılır, Telegram'a ve olay akışına haber verilir."""
        log_error("KİLİTLENME: %s döngüsü %d sn'dir ilerlemiyor — iş parçacıkları:" % (name, late), dump)
        if name == "takip":
            text = ("Takip döngüsü %d sn'dir ilerlemiyor: coin / drop okunmuyor olabilir. Kendiliğinden düzelmezse "
                    "programı kapatıp aç, takip kaldığı yerden sürer. Ayrıntı: hata_kaydi.txt" % late)
        else:
            text = ("Program penceresi %d sn'dir yanıt vermiyor. Düzelmezse programı kapatıp aç, takip kaldığı yerden "
                    "sürer. Ayrıntı: hata_kaydi.txt" % late)
        self.tg.notify("⚠️ " + text, "info", kind="kilit")
        self.q.put(("ui", lambda: self.add_event("⚠ " + text, "warn"), None))

    def _unstalled(self, name, took):
        self.q.put(("ui", lambda: self.add_event("%s döngüsü yeniden ilerliyor (%d sn takılı kaldı)" % (
            "Takip" if name == "takip" else "Arayüz", took), "info"), None))

    def destroy(self):
        b = getattr(self, "_bekci", None)
        if b is not None:
            b.stop()
        try:
            self.web_durdur()                            # 4.8: web sunucusu kapanır
        except Exception:
            pass
        super().destroy()

    def _tick1s(self):
        self._ui_beat = time.time()
        try:
            if self.worker:
                self._resume_tick()                          # 4.8: dakikalık devam kaydı (çökmeye karşı)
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
