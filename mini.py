# -*- coding: utf-8 -*-
"""4.8: Mini bilgi ekranı — oyunun üstünde duran, sürüklenebilen küçük pencere.

İki parça:
  view(s, ctx)  : takipçinin anlık görüntüsünden ekranda yazacakları hesaplar (Tk'siz, test edilebilir)
  MiniPanel     : çerçevesiz, hep üstte Toplevel; yalnız metni/rengi değişen etiketleri günceller
Mini ekran yeni bir veri kaynağı açmaz: ana pencerenin zaten aldığı anlık görüntüyü gösterir."""
import time
import tkinter as tk

import core
import ui

ROWS = ("Coin", "Mob", "Parti", "Envanter", "Son drop")
MAXLEN = 30                      # satır metni bundan uzunsa kısaltılır (pencere genişliği sabit kalsın)
ALPHAS = (1.0, 0.85, 0.7)


def _cut(text, n=MAXLEN):
    return text if len(text) <= n else text[:n - 1] + "…"


def _ago(sec):
    sec = int(max(0, sec))
    return "%d dk" % (sec // 60) if sec >= 60 else "%d sn" % sec


def view(s, ctx):
    """s: Tracker.snapshot() (takip yoksa None). ctx: running, paused, active_sec, alarm ({time,text,kind,acked}|None),
    alarm_on (sorun sürüyor mu), flash, inv_enabled, weight_enabled, valuable(label)->bool, overlap (bölge adı|None).
    Dönüş: {state, pill, clock, value, rate, rows: [(başlık, metin, renk)], alert, alert_kind, warn}.
    Renkler anahtar adıdır (good, warn, bad, muted, fg, gold, blue, green); MiniPanel gerçek renge çevirir."""
    now = ctx.get("now") or time.time()
    out = {"state": "idle", "pill": "● HAZIR", "clock": core._hms(int(ctx.get("active_sec") or 0)),
           "value": "", "rate": "", "rows": [], "alert": "", "alert_kind": "", "warn": ""}
    a = ctx.get("alarm")
    if a and not a.get("acked"):
        if a.get("kind") == "valuable":
            out["alert"], out["alert_kind"] = "💎 %s %s" % (a["time"], a["text"]), "valuable"
        elif ctx.get("alarm_on"):
            out["alert"], out["alert_kind"] = "⚠ %s %s" % (a["time"], a["text"]), "alarm"
        else:
            out["alert"], out["alert_kind"] = "Son uyarı %s: %s (şu an normal)" % (a["time"], a["text"]), "old"
    if ctx.get("overlap"):
        out["warn"] = "⚠ '%s' bölgesini kapatıyor, kenara çek" % ctx["overlap"]
    if not ctx.get("running") or s is None:
        return out
    sec = ctx.get("active_sec")
    sec = int(s.get("active_sec") or 0) if sec is None else int(sec)       # saat: canlı süre (1 sn'de bir)
    out["clock"] = core._hms(sec)
    act = max(1, int(s.get("active_sec") or sec))                         # hızlar: anlık görüntüdeki süre
    st = s.get("state") or {}
    if s.get("paused") or ctx.get("paused"):
        out["state"], out["pill"] = "pause", "❚❚ DURAKLATILDI"
    elif s.get("active"):
        out["state"], out["pill"] = "alarm", "● UYARI"
    else:
        out["state"], out["pill"] = "run", "● ÇALIŞIYOR"
    val = int(s.get("value_me") or 0)
    out["value"] = core.fmt_int(val)
    out["rate"] = "~%s / sa" % core.fmt_coin(val * 3600.0 / act) if act >= 120 and val else "—"
    rows = []
    coins = int(s.get("coins") or 0)
    rows.append(("Coin", core.fmt_int(coins) + (" · ~%s/sa" % core.fmt_coin(coins * 3600.0 / act)
                                                  if act >= 120 and coins else ""), "gold" if coins else "muted"))
    k = int(s.get("kills") or 0)
    if k:
        t = "%d" % k + (" · ~%d/sa" % round(k * 3600.0 / act) if act >= 300 else "") + (" · %s" % s["mob"] if s.get("mob") else "")
        rows.append(("Mob", t, "fg"))
    else:
        rows.append(("Mob", "—", "muted"))
    if st.get("game"):
        rows.append(("Parti", "OYUN KAPALI", "bad"))
    elif s.get("solo") and s.get("party_now") is not None:
        rows.append(("Parti", "Solo", "muted"))
    elif s.get("party_now") is None:
        rows.append(("Parti", "okunuyor…", "muted"))
    else:
        ref = "/%d" % s["ref"] if s.get("ref") else ""
        rows.append(("Parti", "%d%s üye" % (s["party_now"], ref), "warn" if st.get("party_low") else "good"))
    inv, parts, col = s.get("inv") or {}, [], "fg"
    if ctx.get("inv_enabled") and inv.get("visible") and inv.get("total"):
        parts.append("%d/%d" % (inv["used"], inv["total"]))
        if st.get("inv"):
            col = "bad"
    wt = s.get("weight")
    if ctx.get("weight_enabled") and wt and wt[1]:
        parts.append("ağırlık %%%d" % (100.0 * wt[0] / wt[1]))
        if st.get("weight"):
            col = "bad"
    rows.append(("Envanter", " · ".join(parts) if parts else "—", col if parts else "muted"))
    dr = s.get("drops") or []
    if dr:
        t, who, label = dr[-1]
        valuable = ctx.get("valuable")
        rows.append(("Son drop", "%s → %s · %s" % (who, label, _ago(now - t)),
                     "gold" if valuable and valuable(label) else "blue"))
    else:
        rows.append(("Son drop", "henüz yok", "muted"))
    out["rows"] = [(n, _cut(t), c) for n, t, c in rows]
    return out


COLORS = {"good": ui.GREEN, "warn": ui.WARN, "bad": ui.RED, "muted": ui.MUTED, "fg": ui.FG, "gold": ui.GOLD,
          "blue": ui.BLUE, "green": ui.GREEN}
PILLS = {"idle": (ui.AMBER, "#2a2112"), "run": (ui.GREEN, "#10281d"), "pause": (ui.AMBER, "#2a2112"),
         "alarm": ("white", ui.RED_D)}


class MiniPanel(tk.Toplevel):
    """Çerçevesiz, hep üstte küçük pencere. Geri çağrılar: on_start, on_pause, on_show, on_close, on_ack,
    on_move(x, y), on_alpha(a). Başlıktan sürüklenir; sağ tık menüsü saydamlık ve kapatma içerir."""
    W = 290

    def __init__(self, master, pos=None, alpha=1.0, **cb):
        super().__init__(master)
        self.cb = cb
        self._cache = {}
        self._drag = None
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=ui.LINE)
        try:
            self.attributes("-topmost", True)
            self.attributes("-alpha", float(alpha))
        except tk.TclError:
            pass
        self.alpha = float(alpha)
        inner = tk.Frame(self, bg=ui.PANEL)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        self.inner = inner
        # başlık: durum + süre + düğmeler
        h = tk.Frame(inner, bg=ui.BAR, cursor="fleur")
        h.pack(fill="x")
        self.head = h
        self.pill = tk.Label(h, text="● HAZIR", font=ui.font(8, "bold"), padx=6, pady=1)
        self.pill.pack(side="left", padx=(6, 6), pady=5)
        self.clock = tk.Label(h, text="00:00:00", bg=ui.BAR, fg=ui.FG, font=ui.font(10, "bold", num=True))
        self.clock.pack(side="left")
        self.btn_close = self._icon(h, "✕", lambda: self._call("on_close"))
        self.btn_show = self._icon(h, "□", lambda: self._call("on_show"))
        self.btn_play = self._icon(h, "▶", self._play)
        for w in (h, self.pill, self.clock):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
            w.bind("<Double-Button-1>", lambda e: self._call("on_show"))
        # uyarı satırı (yalnız uyarı varken görünür)
        self.alert = tk.Label(inner, text="", font=ui.font(9), anchor="w", justify="left", wraplength=self.W - 20,
                              padx=8, pady=4, cursor="hand2")
        self.alert.bind("<Button-1>", lambda e: self._call("on_ack"))
        self.warn = tk.Label(inner, text="", bg="#2a2112", fg=ui.WARN, font=ui.font(9), anchor="w", justify="left",
                             wraplength=self.W - 20, padx=8, pady=3)
        # gövde: takip sürerken
        self.body = tk.Frame(inner, bg=ui.PANEL)
        top = tk.Frame(self.body, bg=ui.PANEL)
        top.pack(fill="x", padx=10, pady=(7, 1))
        self.value = tk.Label(top, text="", bg=ui.PANEL, fg=ui.GOLD, font=ui.font(16, "bold", num=True))
        self.value.pack(side="left")
        self.rate = tk.Label(top, text="", bg=ui.PANEL, fg=ui.GREEN, font=ui.font(10, "bold", num=True))
        self.rate.pack(side="right")
        self.rows = {}
        for name in ROWS:
            r = tk.Frame(self.body, bg=ui.PANEL)
            r.pack(fill="x", padx=10, pady=0)
            tk.Label(r, text=name, bg=ui.PANEL, fg=ui.MUTED, font=ui.font(9)).pack(side="left")
            v = tk.Label(r, text="", bg=ui.PANEL, fg=ui.FG, font=ui.font(9))
            v.pack(side="right")
            self.rows[name] = v
        tk.Frame(self.body, bg=ui.PANEL, height=6).pack(fill="x")
        # takip yokken
        self.idle = tk.Frame(inner, bg=ui.PANEL)
        tk.Label(self.idle, text="Takip çalışmıyor", bg=ui.PANEL, fg=ui.MUTED, font=ui.font(9)).pack(pady=(12, 6))
        ui.Btn(self.idle, "▶  Başlat", lambda: self._call("on_start"), kind="green").pack(pady=(0, 12))
        self._mode = None
        self._set_mode("idle")
        # sağ tık menüsü
        self.menu = tk.Menu(self, tearoff=0, bg=ui.PANEL2, fg=ui.FG, activebackground="#1f3b63", activeforeground="white")
        for a in ALPHAS:
            self.menu.add_command(label="Saydamlık %%%d" % round(a * 100), command=lambda a=a: self.set_alpha(a))
        self.menu.add_separator()
        self.menu.add_command(label="Ana pencereyi aç", command=lambda: self._call("on_show"))
        self.menu.add_command(label="Mini ekranı kapat", command=lambda: self._call("on_close"))
        for w in (self, inner, h, self.pill, self.clock, self.body, self.idle, self.value, self.rate, self.alert):
            w.bind("<Button-3>", self._popup)
        self.update_idletasks()
        self.place_at(pos)
        self.deiconify()

    # --- yardımcılar
    def _icon(self, parent, text, cmd):
        b = tk.Label(parent, text=text, bg=ui.BAR, fg=ui.MUTED, font=ui.font(10), padx=5, cursor="hand2")
        b.pack(side="right", padx=(0, 2))
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.config(fg=ui.FG))
        b.bind("<Leave>", lambda e: b.config(fg=ui.MUTED if b.cget("bg") == ui.BAR else "white"))
        return b

    def _call(self, name, *a):
        fn = self.cb.get(name)
        if fn:
            fn(*a)

    def _play(self):
        self._call("on_start" if self._mode == "idle" else "on_pause")

    def _popup(self, e):
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def set_alpha(self, a):
        self.alpha = float(a)
        try:
            self.attributes("-alpha", self.alpha)
        except tk.TclError:
            pass
        self._call("on_alpha", self.alpha)

    def place_at(self, pos):
        """Kayıtlı yere koyar; ekran dışına düşüyorsa (monitör değişti) sağ üst köşeye."""
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = max(self.W, self.winfo_reqwidth())
        x = y = None
        if pos:
            try:
                x, y = [int(float(v)) for v in str(pos).split(",")[:2]]
            except (TypeError, ValueError):
                x = y = None
        if x is None or not (-w + 40 <= x <= sw - 40 and 0 <= y <= sh - 40):
            x, y = sw - w - 24, 80
        self.geometry("%dx%d+%d+%d" % (self.W, self.winfo_reqheight(), x, y))

    def rect(self):
        return (self.winfo_rootx(), self.winfo_rooty(),
                self.winfo_rootx() + self.winfo_width(), self.winfo_rooty() + self.winfo_height())

    def _drag_start(self, e):
        self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag_move(self, e):
        if self._drag:
            self.geometry("+%d+%d" % (e.x_root - self._drag[0], e.y_root - self._drag[1]))

    def _drag_end(self, e):
        if self._drag:
            self._drag = None
            self._call("on_move", self.winfo_x(), self.winfo_y())

    def _set(self, key, widget, **kw):
        """Yalnız değişen özellikleri uygular (400 ms'de bir çağrılır)."""
        if self._cache.get(key) != kw:
            self._cache[key] = kw
            widget.config(**kw)

    def _set_mode(self, mode):
        mode = "idle" if mode == "idle" else "run"
        if mode == self._mode:
            return
        self._mode = mode
        (self.idle if mode == "run" else self.body).pack_forget()
        (self.body if mode == "run" else self.idle).pack(fill="x")

    def _fit(self):
        self.update_idletasks()                  # satır eklenip çıkınca yükseklik aynı turda doğru ölçülsün
        h = self.winfo_reqheight()
        if h != self.winfo_height():
            self.geometry("%dx%d" % (self.W, h))

    # --- çizim
    def render(self, v, flash=False):
        state = v["state"]
        fg, bg = PILLS.get(state, PILLS["idle"])
        alarm = v.get("alert_kind") == "alarm"
        hb = (ui.RED_D if flash else "#7a2a25") if alarm else ui.BAR
        self._set("pill", self.pill, text=v["pill"], fg=fg, bg=bg)
        self._set("head", self.head, bg=hb)
        self._set("clock", self.clock, text=v["clock"], bg=hb, fg="white" if alarm else (ui.FG if state != "idle" else ui.MUTED))
        for b in (self.btn_close, self.btn_show, self.btn_play):
            self._set(str(b), b, bg=hb, fg="white" if alarm else ui.MUTED)
        self._set("play", self.btn_play, text="▶" if state in ("idle", "pause") else "❚❚")
        kind = v.get("alert_kind")
        if v.get("alert"):
            colors = {"valuable": ("#1b1b1b", ui.GOLD), "alarm": ("white", "#7a2a25"), "old": ("#1b1b1b", ui.WARN)}
            afg, abg = colors.get(kind, ("white", "#7a2a25"))
            self._set("alert", self.alert, text=v["alert"] + "  · kapatmak için tıkla", fg=afg, bg=abg)
            if not self.alert.winfo_ismapped():
                self.alert.pack(fill="x", after=self.head)
        elif self.alert.winfo_ismapped():
            self.alert.pack_forget()
        if v.get("warn"):
            self._set("warn", self.warn, text=v["warn"])
            if not self.warn.winfo_ismapped():
                self.warn.pack(fill="x", after=self.alert if self.alert.winfo_ismapped() else self.head)
        elif self.warn.winfo_ismapped():
            self.warn.pack_forget()
        self._set_mode(state)
        if state != "idle":
            self._set("value", self.value, text=v["value"])
            self._set("rate", self.rate, text=v["rate"], fg=ui.GREEN if v["rate"] != "—" else ui.MUTED)
            for name, text, col in v["rows"]:
                if name in self.rows:
                    self._set("r:" + name, self.rows[name], text=text, fg=COLORS.get(col, ui.FG))
        self._fit()
