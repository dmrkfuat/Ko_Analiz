# -*- coding: utf-8 -*-
"""KO Takip görsel bileşenleri: koyu tema, kartlar, durum göstergeleri, anahtar düğmeleri,
sekme çubuğu, filtre çipleri, segmentli seçici ve basit grafikler (sadece tkinter)."""
import tkinter as tk
from tkinter import font as tkfont

# ------------------------------------------------------------------ tema
BG = "#0d1015"         # pencere
BAR = "#11151b"        # başlık / alt çubuk
PANEL = "#161b22"      # kart
PANEL2 = "#1d232c"     # kart içi / giriş alanı
LINE = "#262d38"       # çizgi / kenar
FG = "#e8eaed"
MUTED = "#8b95a5"
DIM = "#5f6b7a"
GREEN = "#1fbf75"
GREEN_D = "#169a5d"
AMBER = "#f2a516"
AMBER_D = "#c98808"
RED = "#e5484d"
RED_D = "#b8383c"
GOLD = "#fbbf24"
BLUE = "#5aa9ff"
CYAN = "#38bdf8"
PURPLE = "#a78bfa"
WARN = "#f2a516"

F = "Segoe UI"
FNUM = "Segoe UI"


def init_fonts(root):
    """Windows'ta rakamlar için Bahnschrift (oyun arayüzlerine yakın, dar ve okunaklı) kullan."""
    global F, FNUM
    fams = set(tkfont.families(root))
    F = "Segoe UI" if "Segoe UI" in fams else "DejaVu Sans"
    FNUM = "Bahnschrift" if "Bahnschrift" in fams else ("Segoe UI Semibold" if "Segoe UI Semibold" in fams else F)


def font(size=10, weight="normal", num=False):
    return (FNUM if num else F, size, weight)


def upper(s):
    """Türkçe büyük harf: i → İ, ı → I (str.upper() 'Tahmini'yi 'TAHMINI' yapar)."""
    return s.replace("i", "İ").replace("ı", "I").upper()


def mix(a, b, f):
    """İki rengin karışımı: f=0 → a, f=1 → b (ör. kartın soluk vurgu rengi)."""
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * f) for x, y in zip(ca, cb))


def lighten(hexcol, f=0.12):
    h = hexcol.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r, g, b = [min(255, int(c + (255 - c) * f)) for c in (r, g, b)]
    return "#%02x%02x%02x" % (r, g, b)


# ---------------------------------------------------------------- düğme
BTN_COLORS = {
    "green": (GREEN, "white"), "amber": (AMBER, "#1b1300"), "red": (RED, "white"),
    "blue": ("#2f6fed", "white"), "ghost": (PANEL2, FG), "dark": (PANEL, FG),
}


class Btn(tk.Button):
    """Düz, üzerine gelince açılan düğme."""

    def __init__(self, parent, text, command=None, kind="ghost", big=False, **kw):
        bg, fg = BTN_COLORS.get(kind, BTN_COLORS["ghost"])
        self._bg = bg
        super().__init__(parent, text=text, command=command, bg=bg, fg=fg, activebackground=lighten(bg, 0.15),
                         activeforeground=fg, disabledforeground=lighten(bg, 0.35) if kind != "ghost" else DIM,
                         font=font(12 if big else 10, "bold" if big or kind != "ghost" else "normal"),
                         relief="flat", bd=0, highlightthickness=1 if kind == "ghost" else 0,
                         highlightbackground=LINE, padx=18 if big else 12, pady=9 if big else 5,
                         cursor="hand2", **kw)
        self.bind("<Enter>", lambda e: self["state"] != "disabled" and self.config(bg=lighten(self._bg, 0.10)))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg))

    def set_kind(self, kind):
        bg, fg = BTN_COLORS.get(kind, BTN_COLORS["ghost"])
        self._bg = bg
        self.config(bg=bg, fg=fg, activebackground=lighten(bg, 0.15))


# ------------------------------------------------------------ anahtar
class Switch(tk.Canvas):
    """Aç/kapa anahtarı (BooleanVar'a bağlı)."""
    W, H = 44, 24

    def __init__(self, parent, var, command=None):
        super().__init__(parent, width=self.W, height=self.H, bg=parent.cget("bg"), highlightthickness=0, cursor="hand2")
        self.var, self.command = var, command
        self.bind("<Button-1>", self._toggle)
        var.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _toggle(self, _e=None):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _round(self, x0, y0, x1, y1, r, **kw):
        self.create_oval(x0, y0, x0 + 2 * r, y1, **kw)
        self.create_oval(x1 - 2 * r, y0, x1, y1, **kw)
        self.create_rectangle(x0 + r, y0, x1 - r, y1, **kw)

    def _draw(self):
        self.delete("all")
        on = bool(self.var.get())
        col = GREEN if on else "#3a4250"
        self._round(1, 1, self.W - 1, self.H - 1, (self.H - 2) // 2, fill=col, outline=col)
        x = self.W - self.H + 3 if on else 3
        self.create_oval(x, 3, x + self.H - 6, self.H - 3, fill="white", outline="white")


# ----------------------------------------------------------------- kart
class Card(tk.Frame):
    """Başlıklı kart. .body içine içerik konur."""

    def __init__(self, parent, title=None, subtitle=None, accent=None, right=None, pad=14):
        super().__init__(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        if title:
            head = tk.Frame(self, bg=PANEL)
            head.pack(fill="x", padx=pad, pady=(pad - 2, 0))
            if accent:
                tk.Frame(head, bg=accent, width=4, height=18).pack(side="left", padx=(0, 8))
            tk.Label(head, text=title, bg=PANEL, fg=FG, font=font(12, "bold")).pack(side="left")
            if right:
                self.right = tk.Label(head, text=right, bg=PANEL2, fg=GREEN, font=font(9, "bold"), padx=8, pady=2)
                self.right.pack(side="right")
            if subtitle:
                tk.Label(self, text=upper(subtitle), bg=PANEL, fg=MUTED, font=font(8, "bold")).pack(
                    anchor="w", padx=pad + (12 if accent else 0), pady=(0, 2))
        self.body = tk.Frame(self, bg=PANEL)
        self.body.pack(fill="both", expand=True, padx=pad, pady=(8 if title else pad, pad))


class StatCard(tk.Frame):
    """Üst şeritteki küçük durum göstergesi: başlık + renkli değer + durum noktası."""

    def __init__(self, parent, title, accent=None):
        super().__init__(parent, bg=PANEL)
        # 4.8: her kartın kendi rengi: değer yokken de şerit ve başlık bu renkte (soluk) görünür
        self.idle = mix(accent, PANEL, 0.55) if accent else LINE
        self.stripe = tk.Frame(self, bg=self.idle, width=3)
        self.stripe.pack(side="left", fill="y")
        inner = tk.Frame(self, bg=PANEL)
        inner.pack(side="left", fill="both", expand=True, padx=(9, 7), pady=5)
        top = tk.Frame(inner, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=upper(title), bg=PANEL, fg=mix(accent, MUTED, 0.35) if accent else MUTED,
                 font=font(8, "bold")).pack(side="left")
        self.dot = tk.Label(top, text="●", bg=PANEL, fg=DIM, font=font(8))
        self.dot.pack(side="right")
        self.value = tk.Label(inner, text="—", bg=PANEL, fg=FG, font=font(11, "bold", num=True), anchor="w",
                              justify="left")
        self.value.pack(fill="x")
        self.inner = inner
        self.sub = None
        # 4.8: uzun alt satır (parti oyuncuları, son droplar) kart genişliğinde alt satıra geçsin
        inner.bind("<Configure>", lambda e: self.sub is not None and self.sub.config(wraplength=max(120, e.width - 4)))

    def set(self, text, color=FG, sub=None):
        self.value.config(text=text, fg=color)
        self.dot.config(fg=color if color not in (FG, MUTED) else DIM)
        self.stripe.config(bg=color if color not in (FG, MUTED) else self.idle)
        if sub is not None:                     # 4.2: değerin altında küçük, soluk ikinci satır
            if self.sub is None:
                self.sub = tk.Label(self.inner, text="", bg=PANEL, fg=MUTED, font=font(9, num=True), anchor="w",
                                    justify="left", wraplength=max(120, self.inner.winfo_width() - 4))
                self.sub.pack(fill="x")
            self.sub.config(text=sub)


class ListCard(StatCard):
    """4.2: Alt alta satırlar: soluk ad + renkli büyük sayı (ör. potlar)."""

    def __init__(self, parent, title, accent=None):
        super().__init__(parent, title, accent)
        self.value.pack_forget()
        self.box = tk.Frame(self.inner, bg=PANEL)
        self.box.pack(fill="x")
        self.rows = []

    def set_rows(self, rows, color=FG, empty="—"):
        """rows: [(ad, değer_metni, renk)]; color: kartın şerit/nokta rengi."""
        self.dot.config(fg=color if color not in (FG, MUTED) else DIM)
        self.stripe.config(bg=color if color not in (FG, MUTED) else self.idle)
        rows = rows or [("", empty, MUTED)]
        while len(self.rows) < len(rows):
            r = tk.Frame(self.box, bg=PANEL)
            r.pack(fill="x")
            a = tk.Label(r, bg=PANEL, fg=MUTED, font=font(9), anchor="w")
            a.pack(side="left")
            b = tk.Label(r, bg=PANEL, font=font(11, "bold", num=True), anchor="e")
            b.pack(side="right")
            self.rows.append((r, a, b))
        for i, (r, a, b) in enumerate(self.rows):
            if i < len(rows):
                name, val, col = rows[i]
                a.config(text=name)
                b.config(text=val, fg=col)
                if not r.winfo_ismapped():
                    r.pack(fill="x")
            else:
                r.pack_forget()


class BigStat(tk.Frame):
    """Özet kartı: başlık, büyük rakam, alt satır, isteğe bağlı ilerleme çubuğu."""

    def __init__(self, parent, title, color=FG, bar=False, accent=None):
        super().__init__(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        # 4.8: küçültüldü (rakam 24 -> 17 pt, kenar boşlukları azaldı) · üstte kartın renginde ince şerit
        acc = accent or (color if color not in (FG, MUTED) else PURPLE)
        tk.Frame(self, bg=acc, height=3).pack(fill="x")
        self.title = tk.Label(self, text=upper(title), bg=PANEL, fg=mix(acc, MUTED, 0.35), font=font(8, "bold"))
        self.title.pack(anchor="w", padx=10, pady=(8, 0))
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=10)
        self.value = tk.Label(row, text="0", bg=PANEL, fg=color, font=font(17, "bold", num=True))
        self.value.pack(side="left")
        self.unit = tk.Label(row, text="", bg=PANEL, fg=MUTED, font=font(9))
        self.unit.pack(side="left", padx=(5, 0), pady=(6, 0))
        self.badge = tk.Label(row, text="", bg=PANEL, fg=GREEN, font=font(8, "bold"))
        self.badge.pack(side="right", pady=(5, 0))
        self.sub = tk.Label(self, text="", bg=PANEL, fg=MUTED, font=font(8), anchor="w")
        self.sub.pack(fill="x", padx=10, pady=(0, 7 if not bar else 3))
        self.bar = None
        if bar:
            self.bar = tk.Canvas(self, height=3, bg=PANEL2, highlightthickness=0)
            self.bar.pack(fill="x", padx=10, pady=(0, 8))

    def set(self, value, unit="", sub="", badge="", badge_bg=None, parts=None):
        self.value.config(text=value)
        self.unit.config(text=unit)
        self.sub.config(text=sub)
        self.badge.config(text=badge, bg=badge_bg or PANEL, padx=6 if badge_bg else 0)
        if self.bar is not None and parts is not None:
            self.bar.delete("all")
            w = max(10, self.bar.winfo_width())
            tot = float(sum(n for n, _ in parts)) or 1.0
            x = 0
            for n, col in parts:
                dx = w * n / tot
                self.bar.create_rectangle(x, 0, x + dx, 3, fill=col, outline="")
                x += dx


# ------------------------------------------------------------ sekmeler
class TabView(tk.Frame):
    """Altı çizili aktif sekmeli sekme çubuğu + sayfalar."""

    def __init__(self, parent, right_text=""):
        super().__init__(parent, bg=BG)
        self.bar = tk.Frame(self, bg=BAR)
        self.bar.pack(fill="x")
        self.right = tk.Label(self.bar, text=right_text, bg=BAR, fg=MUTED, font=font(9))
        self.right.pack(side="right", padx=14)
        self.pages, self.tabs, self.order = {}, {}, []
        self.cur = None
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True)

    def add(self, name, title):
        page = tk.Frame(self.body, bg=BG)
        holder = tk.Frame(self.bar, bg=BAR)
        holder.pack(side="left")
        lbl = tk.Label(holder, text=title, bg=BAR, fg=MUTED, font=font(11), padx=16, pady=9, cursor="hand2")
        lbl.pack()
        line = tk.Frame(holder, bg=BAR, height=3)
        line.pack(fill="x")
        lbl.bind("<Button-1>", lambda e, n=name: self.select(n))
        lbl.bind("<Enter>", lambda e, l=lbl, n=name: n != self.cur and l.config(fg=FG))
        lbl.bind("<Leave>", lambda e, l=lbl, n=name: n != self.cur and l.config(fg=MUTED))
        self.pages[name], self.tabs[name] = page, (lbl, line)
        self.order.append(name)
        if self.cur is None:
            self.select(name)
        return page

    def select(self, name):
        if isinstance(name, int):
            name = self.order[name]
        if self.cur:
            self.pages[self.cur].pack_forget()
            l, ln = self.tabs[self.cur]
            l.config(fg=MUTED, font=font(11))
            ln.config(bg=BAR)
        self.cur = name
        self.pages[name].pack(fill="both", expand=True)
        l, ln = self.tabs[name]
        l.config(fg="white", font=font(11, "bold"))
        ln.config(bg=GREEN)
        self.event_generate("<<TabChanged>>")

    def current(self):
        return self.cur


# ---------------------------------------------------------------- çipler
class Chip(tk.Frame):
    """Filtre çipi: renkli nokta + etiket + sayı rozeti. Seçiliyken vurgulanır."""

    def __init__(self, parent, text, color, command):
        super().__init__(parent, bg=PANEL2, highlightthickness=1, highlightbackground=LINE, cursor="hand2")
        self.color, self.command = color, command
        self.dot = tk.Label(self, text="●", bg=PANEL2, fg=color, font=font(9))
        self.dot.pack(side="left", padx=(10, 4), pady=6)
        self.lbl = tk.Label(self, text=text, bg=PANEL2, fg=FG, font=font(10, "bold"))
        self.lbl.pack(side="left")
        self.cnt = tk.Label(self, text="0", bg=BG, fg=MUTED, font=font(9, "bold", num=True), padx=7)
        self.cnt.pack(side="left", padx=(8, 10))
        for w in (self, self.dot, self.lbl, self.cnt):
            w.bind("<Button-1>", lambda e: self.command())
        self.active = False

    def set(self, count=None, active=None):
        if count is not None:
            self.cnt.config(text=str(count))
        if active is not None:
            self.active = active
            bg = lighten(PANEL2, 0.06) if active else PANEL2
            self.config(bg=bg, highlightbackground=self.color if active else LINE)
            for w in (self.dot, self.lbl):
                w.config(bg=bg)
            self.lbl.config(fg=self.color if active else FG)


class Segmented(tk.Frame):
    """Segmentli seçici (ör. Normal / Değerli / Değersiz)."""

    def __init__(self, parent, var, options):
        super().__init__(parent, bg=PANEL)
        self.var, self.btns = var, {}
        for i, (val, text, col) in enumerate(options):
            b = tk.Label(self, text=text, bg=PANEL2, fg=FG, font=font(10, "bold"), padx=14, pady=10, cursor="hand2")
            b.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0))
            self.grid_columnconfigure(i, weight=1, uniform="seg")
            b.bind("<Button-1>", lambda e, v=val: var.set(v))
            self.btns[val] = (b, col)
        var.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _draw(self):
        cur = self.var.get()
        for v, (b, col) in self.btns.items():
            if v == cur:
                b.config(bg=col, fg="#141414" if col in (AMBER, GOLD) else "white")
            else:
                b.config(bg=PANEL2, fg=FG)


class SearchBox(tk.Frame):
    """Yer tutuculu arama kutusu. on_change(metin) her tuşta çağrılır."""

    def __init__(self, parent, placeholder, on_change, width=28):
        super().__init__(parent, bg=PANEL2, highlightthickness=1, highlightbackground=LINE)
        tk.Label(self, text="⌕", bg=PANEL2, fg=MUTED, font=font(12)).pack(side="left", padx=(10, 2))
        self.var = tk.StringVar()
        self.e = tk.Entry(self, textvariable=self.var, bg=PANEL2, fg=MUTED, insertbackground=FG, relief="flat",
                          width=width, font=font(10), highlightthickness=0, bd=0)
        self.e.pack(side="left", fill="x", expand=True, padx=(2, 10), pady=7)
        self.ph, self.on_change, self._ph_on = placeholder, on_change, True
        self.e.insert(0, placeholder)
        self.e.bind("<FocusIn>", self._fin)
        self.e.bind("<FocusOut>", self._fout)
        self.var.trace_add("write", lambda *a: not self._ph_on and on_change(self.var.get()))

    def _fin(self, _e):
        if self._ph_on:
            self._ph_on = False
            self.e.delete(0, "end")
            self.e.config(fg=FG)

    def _fout(self, _e):
        if not self.var.get():
            self._ph_on = True
            self.e.insert(0, self.ph)
            self.e.config(fg=MUTED)

    def get(self):
        return "" if self._ph_on else self.var.get().strip()


# --------------------------------------------------------------- grafikler
def draw_area_chart(cv, values, labels, color=GOLD, fmt=str, cur_label="bu saat", empty_text=None):
    """Saatlik kazanç: her saat bir sütun, son (devam eden) saat parlak."""
    cv.delete("all")
    W, H = max(200, cv.winfo_width()), max(90, cv.winfo_height())
    # 4.8: son 12 saat ÖNCE kesilir, sonra boş mu diye bakılır. Eskiden tümüne bakılıyordu: 12 saatten uzun (ya da
    # saatler sonra raporlanan) takipte son 12 saatin hepsi 0 ise sıfıra bölünüyor, takibin sonu (rapor / geçmiş)
    # yazılamıyordu.
    values, labels = list(values or [])[-12:], list(labels or [])[-12:]
    if not values or max(values) <= 0:
        cv.create_text(W // 2, H // 2, text=empty_text or "Veri biriktikçe saatlik kazanç\nburada sütun olarak görünecek", fill=MUTED,
                       font=font(10), justify="center", width=W - 20)
        return
    n = len(values)
    pad_l, pad_r, top, bot = 8, 8, 26, 22
    vmax = max(values) * 1.1
    for g in range(1, 4):
        y = top + (H - top - bot) * g / 4.0
        cv.create_line(pad_l, y, W - pad_r, y, fill=LINE, dash=(2, 4))
    slot = (W - pad_l - pad_r) / float(max(n, 4))
    bw = max(10, min(46, slot * 0.62))
    x0 = W - pad_r - slot * n          # sağa yaslı
    for i, v in enumerate(values):
        cx = x0 + slot * (i + 0.5)
        y = top + (H - top - bot) * (1 - v / vmax)
        last = i == n - 1
        cv.create_rectangle(cx - bw / 2, y, cx + bw / 2, H - bot, fill=color if last else "#6b5520", outline="")
        cv.create_rectangle(cx - bw / 2, y, cx + bw / 2, y + 3, fill=lighten(color, 0.4) if last else color, outline="")
        if n <= 8 or last or i % 2 == 0:
            cv.create_text(cx, H - bot + 11, text=labels[i], fill=FG if last else MUTED, font=font(8))
    if cur_label:
        cv.create_text(W - pad_r, 4, anchor="ne", text="%s: %s" % (cur_label, fmt(values[-1])), fill=color, font=font(9, "bold", num=True))
    if n > 1:
        cv.create_text(pad_l, 4, anchor="nw", text="en iyi: " + fmt(max(values)), fill=MUTED, font=font(9, num=True))


def draw_bars(cv, rows, colors=(GREEN, AMBER, BLUE, PURPLE, CYAN, RED, GOLD, "#f472b6"), empty_text="Henüz drop yok"):
    """Yatay çubuklar: [(ad, sağ_metin, oran 0-1)]"""
    cv.delete("all")
    W = max(200, cv.winfo_width())
    if not rows:
        cv.create_text(W // 2, 40, text=empty_text, fill=MUTED, font=font(10), width=W - 20, justify="center")
        return
    y = 6
    for i, (name, right, frac) in enumerate(rows):
        col = colors[i % len(colors)]
        cv.create_text(2, y + 8, anchor="w", text=name, fill=FG, font=font(10))
        cv.create_text(W - 2, y + 8, anchor="e", text=right, fill=FG, font=font(10, "bold", num=True))
        cv.create_rectangle(2, y + 20, W - 2, y + 24, fill=PANEL2, outline="")
        cv.create_rectangle(2, y + 20, 2 + (W - 4) * max(0.0, min(1.0, frac)), y + 24, fill=col, outline="")
        y += 36
