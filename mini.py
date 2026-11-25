# -*- coding: utf-8 -*-
"""4.8: Mini bilgi ekranı — oyunun solunda sabit duran, arka planı saydam yazılar (kutu / pencere yok).

İki parça:
  view(s, ctx)  : takipçinin anlık görüntüsünden ekranda yazacakları hesaplar (Tk'siz, test edilebilir)
  MiniOverlay   : çerçevesiz, hep üstte, saydam Toplevel; tıklamalar oyuna geçer
Mini ekran yeni bir veri kaynağı açmaz: ana pencerenin zaten aldığı anlık görüntüyü gösterir."""
import time
import tkinter as tk
import tkinter.font as tkfont

import core
import ui

ROWS = ("Coin", "Mob", "Parti", "Envanter", "Son drop")
MAXLEN = 40                      # satır metni bundan uzunsa kısaltılır (yazı oyun ekranına fazla taşmasın)


def _cut(text, n=MAXLEN):
    return text if len(text) <= n else text[:n - 1] + "…"


def _ago(sec):
    sec = int(max(0, sec))
    return "%d dk" % (sec // 60) if sec >= 60 else "%d sn" % sec


def view(s, ctx):
    """s: Tracker.snapshot() (takip yoksa None). ctx: running, paused, active_sec, alarm ({time,t,text,kind,acked}|None),
    alarm_on (sorun sürüyor mu), alert_ttl (sn; geçmiş uyarı bundan sonra gösterilmez), flash, inv_enabled,
    weight_enabled, valuable(label)->bool, overlap (bölge adı|None).
    Dönüş: {state, pill, clock, value, rate, rows: [(başlık, metin, renk)], alert, alert_kind, warn}.
    Renkler anahtar adıdır (good, warn, bad, muted, fg, gold, blue, green); MiniOverlay gerçek renge çevirir."""
    now = ctx.get("now") or time.time()
    out = {"state": "idle", "pill": "● HAZIR", "clock": core._hms(int(ctx.get("active_sec") or 0)),
           "value": "", "rate": "", "rows": [], "alert": "", "alert_kind": "", "warn": ""}
    a = ctx.get("alarm")
    ttl = ctx.get("alert_ttl")
    if a and ttl and now - a.get("t", now) > ttl and not (a.get("kind") != "valuable" and ctx.get("alarm_on")):
        a = None            # 4.8 yazı katmanı tıklanamaz: geçmiş uyarı / değerli drop bir süre sonra kendiliğinden kalkar
    if a and not a.get("acked"):
        if a.get("kind") == "valuable":
            out["alert"], out["alert_kind"] = "💎 %s %s" % (a["time"], a["text"]), "valuable"
        elif ctx.get("alarm_on"):
            out["alert"], out["alert_kind"] = "⚠ %s %s" % (a["time"], a["text"]), "alarm"
        else:
            out["alert"], out["alert_kind"] = "Son uyarı %s: %s (şu an normal)" % (a["time"], a["text"]), "old"
    if ctx.get("overlap"):
        out["warn"] = "⚠ '%s' bölgesini kapatıyor: Mini ekran düğmesine sağ tık → Yerini değiştir" % ctx["overlap"]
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



# ------------------------------------------------------------ 4.8: saydam yazı katmanı
KEY = "#010203"                  # saydam renk: bu renkteki pikseller görünmez, tıklama oyuna geçer (yazıda kullanılmaz)
SIZES = (("kucuk", "Küçük", 0.85), ("normal", "Normal", 1.0), ("buyuk", "Büyük", 1.2))
OUTLINE = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1), (-2, 0), (2, 0), (0, -2), (0, 2))
COLORS = {"good": "#2bd486", "green": "#2bd486", "warn": "#ffb733", "bad": "#ff6b6f", "muted": "#c3cad5",
          "fg": "#eef1f5", "gold": ui.GOLD, "blue": "#6db4ff"}
LABEL = "#c3cad5"
DOTS = {"idle": "#c3cad5", "run": "#2bd486", "pause": "#ffb733", "alarm": "#ff6b6f"}


def default_offset(w, h):
    """Varsayılan yer (oyun alanının sol üstüne göre): solda, beceri çubuklarının altı (1920x1080'de 14, 606)."""
    return 14, int(round(h * 0.561))


def parse_offset(pos, w, h):
    """'dx,dy' (oyun alanının sol üstüne göre) -> (dx, dy); boşsa / alanın dışına düşüyorsa varsayılan yer."""
    try:
        x, y = [int(float(v)) for v in str(pos).split(",")[:2]]
    except (TypeError, ValueError):
        return default_offset(w, h)
    if not (0 <= x <= w - 40 and 0 <= y <= h - 40):
        return default_offset(w, h)
    return x, y


def _set_clickthrough(win, on):
    """Windows: pencere tıklamaları alttaki pencereye (oyuna) geçirsin mi; odak da çalmasın. Yalnız ekrandaki dış
    pencereye uygulanır (iç Tk penceresi katmanlı yapılırsa içerik görünmez olur); pencere henüz çıkmadıysa False."""
    try:
        import ctypes
        if not win.winfo_ismapped():
            return False
        hwnd = int(win.wm_frame(), 16)
        if not hwnd or hwnd == win.winfo_id():
            return False
        u = ctypes.windll.user32
        st = u.GetWindowLongW(hwnd, -20)                                  # GWL_EXSTYLE
        st |= 0x80 | 0x08000000                                           # TOOLWINDOW | NOACTIVATE
        st = (st | 0x20) if on else (st & ~0x20)                          # TRANSPARENT: tıklama geçer
        u.SetWindowLongW(hwnd, -20, st)                                   # (LAYERED: -transparentcolor ile Tk koyar)
        return True
    except Exception:
        return False


class MiniOverlay(tk.Toplevel):
    """4.8: mini ekran — kutusuz, arka planı saydam yazılar; oyun alanının solunda sabit durur ve tıklamalar oyuna
    geçer (üstünde düğme yok; açıp kapatma ana penceredeki 'Mini ekran' düğmesinden). 'Yerini değiştir' kipinde
    koyu zeminli ve sürüklenebilir olur; çift tık ya da sağ tık yeri kilitler.
    area_fn() -> (x, y, genişlik, yükseklik): oyun penceresinin iç alanı (None: ekran; 'gizli': oyun simge durumunda).
    Geri çağrılar: on_move(dx, dy) — yeni yer (oyun alanına göre; varsayılana dönünce None, None), on_moving(açık)."""

    def __init__(self, master, pos=None, size="normal", area_fn=None, **cb):
        super().__init__(master)
        self.cb, self.area_fn = cb, area_fn
        self.pos = pos or ""
        self.size_name = size if size in [k for k, _n, _s in SIZES] else "normal"
        self.scale = dict((k, s) for k, _n, s in SIZES)[self.size_name]
        self.moving = False
        self.clickthrough = False
        self._drag = None
        self._fonts = {}
        self._last = None
        self._geo = None
        self._dims = (10, 10)
        self._v = None
        self._flash = False
        self._area = None
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=KEY)
        try:
            self.attributes("-topmost", True)
            self.attributes("-transparentcolor", KEY)
        except tk.TclError:
            pass
        self.cv = tk.Canvas(self, bg=KEY, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<ButtonPress-1>", self._drag_start)
        self.cv.bind("<B1-Motion>", self._drag_move)
        self.cv.bind("<ButtonRelease-1>", self._drag_end)
        self.cv.bind("<Double-Button-1>", lambda e: self.set_moving(False))
        self.cv.bind("<Button-3>", lambda e: self.set_moving(False))
        self.render({"state": "idle", "clock": "", "value": "", "rate": "", "rows": [], "alert": "", "warn": ""})

    # --- yazı tipleri ve yerleşim
    def _font(self, px):
        px = max(8, int(round(px * self.scale)))
        f = self._fonts.get(px)
        if f is None:
            f = self._fonts[px] = tkfont.Font(self, family=ui.F, size=-px, weight="bold")
        return f

    def _runs(self, v, flash):
        """Çizilecek yazılar [(x, y, metin, yazı tipi, renk)] ve toplam yükseklik."""
        S = lambda n: int(round(n * self.scale))
        x0, y, runs = 3, 3, []
        st = v.get("state", "idle")
        if st == "idle":
            runs.append((x0, y, "○ Takip çalışmıyor", self._font(14), COLORS["muted"]))
            y += S(21)
        else:
            fd, fc = self._font(13), self._font(14)
            runs.append((x0, y, "●", fd, DOTS.get(st, COLORS["fg"])))
            cx = x0 + fd.measure("●") + S(5)
            runs.append((cx, y, v.get("clock", ""), fc, COLORS["fg"]))
            if st == "pause":
                runs.append((cx + fc.measure(v.get("clock", "")) + S(8), y, "duraklatıldı", fc, COLORS["warn"]))
            y += S(20)
            fv, fr = self._font(26), self._font(15)
            runs.append((x0, y, v.get("value") or "0", fv, ui.GOLD))
            runs.append((x0 + fv.measure(v.get("value") or "0") + S(10), y + S(9), v.get("rate", ""), fr,
                         COLORS["green"] if v.get("rate") not in ("", "—") else COLORS["muted"]))
            y += S(38)
            fl = self._font(14)
            lw = max(fl.measure(n) for n in ROWS) + S(12)
            for n, t, c in v.get("rows", []):
                runs.append((x0, y, n, fl, LABEL))
                runs.append((x0 + lw, y, t, fl, COLORS.get(c, COLORS["fg"])))
                y += S(21)
        if v.get("alert"):
            col = {"valuable": ui.GOLD, "old": COLORS["warn"]}.get(v.get("alert_kind"),
                                                                   "#ffffff" if flash else COLORS["bad"])
            runs.append((x0, y + S(3), _cut(v["alert"], 52), self._font(14), col))
            y += S(24)
        if v.get("warn"):
            runs.append((x0, y, v["warn"], self._font(13), COLORS["warn"]))
            y += S(20)
        if self.moving:
            runs.append((x0, y + S(3), "Sürükle · bitince çift tıkla", self._font(12), COLORS["fg"]))
            y += S(22)
        return runs, y

    def render(self, v, flash=False):
        """Yalnız içerik değiştiyse yeniden çizer (saniyede bir çağrılır); yeri oyun alanına göre günceller."""
        self._v, self._flash = v, flash
        runs, h = self._runs(v, flash)
        key = (tuple((x, y, t, str(f), c) for x, y, t, f, c in runs), self.moving)
        if key != self._last:
            self._last = key
            self.cv.delete("all")
            w = 0
            for x, y, t, f, c in runs:
                for dx, dy in OUTLINE:                                     # siyah kenar: açık zeminde de okunur
                    self.cv.create_text(x + dx, y + dy, text=t, font=f, fill="#000000", anchor="nw")
                self.cv.create_text(x, y, text=t, font=f, fill=c, anchor="nw")
                w = max(w, x + f.measure(t))
            self._dims = (w + 5, h + 4)
        self._reposition()

    def area(self):
        a = None
        if self.area_fn:
            try:
                a = self.area_fn()
            except Exception:
                a = None
        if a == "gizli":
            return a
        if not a or a[2] < 200 or a[3] < 150:
            a = (0, 0, self.winfo_screenwidth(), self.winfo_screenheight())
        return a

    def _reposition(self):
        if self._drag:
            return
        a = self.area()
        if a == "gizli" and not self.moving:                               # oyun simge durumunda: görünmesin
            if self.winfo_ismapped():
                self.withdraw()
                self._geo = None
            return
        if a == "gizli":
            a = (0, 0, self.winfo_screenwidth(), self.winfo_screenheight())
        self._area = a
        ax, ay, aw, ah = a
        dx, dy = parse_offset(self.pos, aw, ah)
        geo = "%dx%d+%d+%d" % (self._dims[0], self._dims[1], ax + dx, ay + dy)
        if geo != self._geo:
            self._geo = geo
            self.geometry(geo)
        if not self.winfo_ismapped():
            self.deiconify()
            self.after(20, self._apply_clickthrough)

    def _apply_clickthrough(self, tries=25):
        """Pencere ekrana çıkınca tıklama geçirmeyi uygular (çıkmadıysa kısa aralıkla yeniden dener)."""
        try:
            ok = _set_clickthrough(self, not self.moving)
            self.clickthrough = ok and not self.moving
            if not ok and tries > 0:
                self.after(40, lambda: self._apply_clickthrough(tries - 1))
        except tk.TclError:
            pass

    def rect(self):
        return (self.winfo_rootx(), self.winfo_rooty(),
                self.winfo_rootx() + self.winfo_width(), self.winfo_rooty() + self.winfo_height())

    # --- yer ve boyut
    def set_moving(self, on):
        """Yerini değiştir kipi: koyu zemin, sürüklenebilir, tıklamalar artık bu pencereye; kapatınca kilitlenir."""
        on = bool(on)
        if on == self.moving:
            return
        self.moving = on
        self.cv.config(bg=ui.PANEL if on else KEY, cursor="fleur" if on else "")
        try:
            self.attributes("-alpha", 0.9 if on else 1.0)
        except tk.TclError:
            pass
        self._apply_clickthrough()
        self._last = None
        if self._v is not None:
            self.render(self._v, self._flash)
        if on:
            self.lift()
        self._call("on_moving", on)

    def set_size(self, size):
        if size in [k for k, _n, _s in SIZES] and size != self.size_name:
            self.size_name = size
            self.scale = dict((k, s) for k, _n, s in SIZES)[size]
            self._fonts = {}
            self._last = None
            if self._v is not None:
                self.render(self._v, self._flash)

    def reset_pos(self):
        self.pos = ""
        self._geo = None
        if self._v is not None:
            self.render(self._v, self._flash)
        self._call("on_move", None, None)

    def _call(self, name, *a):
        fn = self.cb.get(name)
        if fn:
            fn(*a)

    def _drag_start(self, e):
        if self.moving:
            self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag_move(self, e):
        if self._drag:
            self.geometry("+%d+%d" % (e.x_root - self._drag[0], e.y_root - self._drag[1]))

    def _drag_end(self, e):
        if self._drag:
            self._drag = None
            ax, ay = (self._area or (0, 0, 0, 0))[:2]
            dx, dy = self.winfo_x() - ax, self.winfo_y() - ay
            self.pos = "%d,%d" % (dx, dy)
            self._geo = None
            self._call("on_move", dx, dy)
