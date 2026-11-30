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

ROWS = ("Coin", "Altın", "Mob", "Parti", "Genie", "Envanter", "Pot", "Son drop")
MAXLEN = 44                      # satır metni bundan uzunsa kısaltılır (yazı oyun ekranına fazla taşmasın)
# 4.8: açılıp kapatılabilen parçalar (anahtar, menüdeki ad). Ayarda yalnız kapatılanlar tutulur ('mini_hide'),
# böylece sonradan eklenen parçalar açık gelir.
PARTS = (("hedef", "Saatlik hedef (saatin yanında)"), ("oturum", "Oturum hedefi (girildiyse)"),
         ("tl", "TL karşılığı (GB fiyatı girildiyse)"), ("net", "Net kazanç (pot düşülmüş)"), ("son30", "Son 30 dk hızı"),
         ("coin", "Coin"), ("altin", "Altın (envanterdeki gerçek değişim)"), ("mob", "Mob"), ("parti", "Parti"),
         ("genie", "Genie"), ("envanter", "Envanter (+ dolma süresi)"),
         ("pot", "Pot (bitiş süresi)"), ("drop", "Son drop"), ("drop3", "Son 3 drop (kapalıysa yalnız sonuncusu)"),
         ("vurgu", "Değerli dropta büyük yazı"))
GOAL_HOUR = 2000000              # saatlik hedef: kullanıcı başka bir şey girmediyse her aktif saat 2M
FLASH_SEC = 10                   # değerli drop büyük yazısı kaç sn kalır (sonra alttaki uyarı satırına iner)
POT_SOON = 3600                  # ikinci pot satırı: o pot da bu kadar sn içinde bitecekse


def parse_hide(text):
    return set(p.strip() for p in str(text or "").split(",") if p.strip())


def _cut(text, n=MAXLEN):
    return text if len(text) <= n else text[:n - 1] + "…"


def _ago(sec):
    sec = int(max(0, sec))
    return "%d dk" % (sec // 60) if sec >= 60 else "%d sn" % sec


def genie_row(s, now):
    """Genie satırı: kendi Genie'n (açık / KAPALI X dk / bilinmiyor); partidekiler de izleniyorsa kapalı olanlar eklenir."""
    me = s.get("my_genie")
    main = s.get("main")
    off = []                                                               # (kim, dk, uyarı verildi mi)
    for who, g in (s.get("genie") or {}).items():
        if g.get("running") is False:
            off.append((who, int((now - (g.get("stopped") or now)) // 60), bool(g.get("alarmed"))))
    mine = [o for o in off if o[0] == main]
    others = [o for o in off if o[0] != main]
    if mine:
        t, col = "KAPALI · %d dk" % mine[0][1], "bad" if mine[0][2] else "warn"
    elif me and me.get("running"):
        t, col = "açık", "good"
    else:
        t, col = "bilinmiyor", "muted"
    if others:
        t += " · " + ", ".join("%s KAPALI %d dk" % (w, m) for w, m, _a in others)
        col = "bad" if any(a for _w, _m, a in others + mine) else "warn"
    return ("Genie", t, col)


def view(s, ctx):
    """s: Tracker.snapshot() (takip yoksa None). ctx: running, paused, active_sec, alarm ({time,t,text,kind,acked}|None),
    alarm_on (sorun sürüyor mu), alert_ttl (sn; geçmiş uyarı bundan sonra gösterilmez), flash, inv_enabled,
    weight_enabled, pots_enabled, gold_enabled, genie_enabled, valuable(label)->bool, overlap (bölge adı|None),
    hide (kapatılan parça anahtarları, bkz. PARTS), goal (saatlik hedef; 0 = GOAL_HOUR).
    Dönüş: {state, pill, clock, goal: (metin, renk)|None, value, rate, sub: [(metin, renk)], big, big_hi,
    rows: [(başlık, metin, renk)], alert, alert_kind, warn}. Başlığı boş satır bir üstteki satırın devamıdır.
    Renkler anahtar adıdır (good, warn, bad, muted, fg, gold, blue, green); MiniOverlay gerçek renge çevirir."""
    now = ctx.get("now") or time.time()
    hide = ctx.get("hide") or ()
    out = {"state": "idle", "pill": "● HAZIR", "clock": core._hms(int(ctx.get("active_sec") or 0)), "goal": None,
           "value": "", "rate": "", "sub": [], "big": "", "big_hi": False, "rows": [], "alert": "", "alert_kind": "",
           "warn": ""}
    a = ctx.get("alarm")
    ttl = ctx.get("alert_ttl")
    if a and ttl and now - a.get("t", now) > ttl and not (a.get("kind") != "valuable" and ctx.get("alarm_on")):
        a = None            # 4.8 yazı katmanı tıklanamaz: geçmiş uyarı / değerli drop bir süre sonra kendiliğinden kalkar
    if a and not a.get("acked"):
        if (a.get("kind") == "valuable" and "vurgu" not in hide and ctx.get("running") and s is not None
                and now - a.get("t", 0) <= FLASH_SEC):
            out["big"] = "💎 " + a["text"].replace("DEĞERLİ DROP: ", "").split(" · ")[0]   # ilk saniyeler: büyük, yanıp sönen
            out["big_hi"] = int(now) % 2 == 0
        elif a.get("kind") == "valuable":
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
    paused = out["state"] == "pause"
    val = int(s.get("value_me") or 0)
    hour = val * 3600.0 / act
    out["value"] = core.fmt_int(val)
    out["rate"] = "~%s / sa" % core.fmt_coin(hour) if act >= 120 and val else "—"
    goal = int(ctx.get("goal") or 0) or GOAL_HOUR
    if "hedef" not in hide:                     # 4.8: saatlik hedef; takibin her saati (saat göstergesine göre) sıfırdan
        k = sec // 3600
        vh = int(s.get("value_hour") or 0) if s.get("hour_k") == k else 0      # saat yeni döndüyse görüntü henüz eski
        pct = 100.0 * vh / goal
        left = " · %d dk kaldı" % -(-(3600 - sec % 3600) // 60)
        if vh >= goal:
            out["goal"] = ("Hedef %s · bu saat %%%d ✓%s" % (core.fmt_coin(goal), pct, left), "good")
        else:
            out["goal"] = ("Hedef %s · bu saat %%%d%s" % (core.fmt_coin(goal), pct, left), "gold")
    if "oturum" not in hide and s.get("goal"):                              # 4.8: oturum hedefi (toplam)
        out["sub"].append((core.goal_text(s), "good" if val >= int(s["goal"]) else "gold"))
    if "tl" not in hide and s.get("tl_rate"):                               # 4.8: kazancın TL karşılığı
        out["sub"].append((core.tl_text(s["tl_rate"], val) + (" · %s/sa" % core.tl_text(s["tl_rate"], hour, "~")
                                                               if act >= 120 and val else ""), "fg"))
    if "net" not in hide:                                                   # 4.8: pot masrafı düşülmüş kazanç
        pot = int(s.get("pot_cost") or 0)
        if pot:
            out["sub"].append(("net %s (pot −%s)" % (core.fmt_coin(val - pot), core.fmt_coin(pot)), "green"))
        elif any((s.get("pots_used") or {}).values()):
            out["sub"].append(("net: pot fiyatı girilmemiş", "muted"))
        else:
            out["sub"].append(("net: pot harcanmadı", "muted"))
    if "son30" not in hide and not paused:                                  # 4.8: spot yavaşladı mı
        if act < 1800:
            out["sub"].append(("son 30 dk: %d dk sonra" % -(-(1800 - act) // 60), "muted"))
        elif s.get("value_30") is not None:
            r30 = float(s["value_30"]) * 2
            ch = (r30 - hour) / hour if hour > 0 else 0.0
            arrow = (" ↓%%%d" % round(-ch * 100)) if ch <= -0.1 else (" ↑%%%d" % round(ch * 100)) if ch >= 0.1 else ""
            out["sub"].append(("son 30 dk ~%s/sa%s" % (core.fmt_coin(r30), arrow),
                               "warn" if ch <= -0.25 else "green" if ch >= 0.1 else "fg"))
    rows = []
    coins = int(s.get("coins") or 0)
    rows.append(("Coin", core.fmt_int(coins) + (" · ~%s/sa" % core.fmt_coin(coins * 3600.0 / act)
                                                  if act >= 120 and coins else ""), "gold" if coins else "muted"))
    if ctx.get("gold_enabled"):                                            # 4.8: envanterdeki altının gerçek değişimi
        gn = s.get("gold_net")
        if gn is None:
            rows.append(("Altın", "envanteri aç", "muted"))
        else:
            now_g = " · şimdi %s" % core.fmt_coin(s["gold_now"]) if s.get("gold_now") is not None else ""
            rows.append(("Altın", "%s%s%s" % ("+" if gn >= 0 else "−", core.fmt_coin(abs(gn)), now_g),
                         "green" if gn > 0 else "fg" if gn == 0 else "warn"))
    k = int(s.get("kills") or 0)
    if k:
        t = "%d" % k + (" · ~%d/sa" % round(k * 3600.0 / act) if act >= 300 else "") + (" · %s" % s["mob"] if s.get("mob") else "")
        rows.append(("Mob", t, "fg"))
    else:
        rows.append(("Mob", "—", "muted"))
    if st.get("game") or st.get("frozen"):
        rows.append(("Parti", "OYUN KAPALI" if st.get("game") else "OYUN DONDU", "bad"))
    elif s.get("solo") and s.get("party_now") is not None:
        rows.append(("Parti", "Solo", "muted"))
    elif s.get("party_now") is None:
        rows.append(("Parti", "okunuyor…", "muted"))
    else:
        ref = "/%d" % s["ref"] if s.get("ref") else ""
        rows.append(("Parti", "%d%s üye" % (s["party_now"], ref), "warn" if st.get("party_low") else "good"))
    if ctx.get("genie_enabled"):                                           # 4.8: Genie (kapanınca sarı, uyarıda kırmızı)
        rows.append(genie_row(s, now))
    inv, parts, col, etas = s.get("inv") or {}, [], "fg", []
    if ctx.get("inv_enabled") and inv.get("visible") and inv.get("total"):
        parts.append("%d/%d" % (inv["used"], inv["total"]))
        etas.append(s.get("inv_eta"))
        if st.get("inv"):
            col = "bad"
    wt = s.get("weight")
    if ctx.get("weight_enabled") and wt and wt[1]:
        parts.append("ağırlık %%%d" % (100.0 * wt[0] / wt[1]))
        etas.append(s.get("weight_eta"))
        if st.get("weight"):
            col = "bad"
    etas = [e[1] for e in etas if e and 0 < e[1] <= 12 * 3600]               # 4.8: hangisi önce dolacaksa
    if parts and etas and col != "bad":
        parts.append("~%s'da dolar" % core.fmt_eta(min(etas)))
        if min(etas) < 15 * 60:
            col = "warn"
    rows.append(("Envanter", " · ".join(parts) if parts else "—", col if parts else "muted"))
    if ctx.get("pots_enabled"):                                             # 4.8: en önce bitecek pot
        pe = s.get("pots_eta") or {}
        pots = [(n, int(c), (pe.get(n) or (0, None))[1]) for n, c in (s.get("pots") or {}).items() if c]
        pots.sort(key=lambda p: (p[2] is None, p[2] or 0))
        if not pots:
            rows.append(("Pot", "envanteri aç", "muted"))
        for i, (n, c, eta) in enumerate(pots[:2]):
            if i and (eta is None or eta > POT_SOON):
                break
            rows.append(("" if i else "Pot", "%s %d" % (n, c) + (" · ~%s" % core.fmt_eta(eta) if eta is not None else ""),
                         "fg" if eta is None or eta >= 30 * 60 else "warn" if eta >= 10 * 60 else "bad"))
    dr = s.get("drops") or []
    valuable = ctx.get("valuable")
    for i, (t, who, label) in enumerate(reversed(dr[-(3 if "drop3" not in hide else 1):])):
        rows.append(("" if i else "Son drop", "%s → %s · %s" % (who, label, _ago(now - t)),
                     "gold" if valuable and valuable(label) else "blue" if i == 0 else "muted"))
    if not dr:
        rows.append(("Son drop", "henüz yok", "muted"))
    keys = {"Coin": "coin", "Altın": "altin", "Mob": "mob", "Parti": "parti", "Genie": "genie", "Envanter": "envanter",
            "Pot": "pot", "Son drop": "drop"}
    shown, last = [], None
    for n, t, c in rows:
        last = keys.get(n, last) if n else last                            # başlıksız satır üstündekine bağlı
        if last not in hide:
            shown.append((n, _cut(t), c))
    out["rows"] = shown
    return out



# ------------------------------------------------------------ 4.8: saydam yazı katmanı
KEY = "#010203"                  # saydam renk: bu renkteki pikseller görünmez, tıklama oyuna geçer (yazıda kullanılmaz)
SIZES = (("kucuk", "Küçük", 0.85), ("normal", "Normal", 1.0), ("buyuk", "Büyük", 1.2))
# 4.8: yazı tipi seçenekleri (anahtar, menüdeki ad, Windows yazı tipi). Hepsi kalın çizilir; yüklü değilse Segoe UI.
FONTS = (("segoe", "Segoe UI (varsayılan)", "Segoe UI"), ("bahn", "Bahnschrift (dar, oyun gibi)", "Bahnschrift"),
         ("tahoma", "Tahoma", "Tahoma"), ("verdana", "Verdana (geniş, çok okunaklı)", "Verdana"),
         ("arial", "Arial", "Arial"), ("trebuchet", "Trebuchet MS", "Trebuchet MS"),
         ("calibri", "Calibri (küçük, ince)", "Calibri"), ("consolas", "Consolas (rakamlar hizalı)", "Consolas"))


def font_family(key, families=None):
    """Seçilen yazı tipinin adı; bilinmiyorsa ya da bilgisayarda yoksa ui.F (Segoe UI)."""
    fam = dict((k, f) for k, _n, f in FONTS).get(key)
    if not fam or (families is not None and fam not in families):
        return ui.F
    return fam


OUTLINE = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1), (-2, 0), (2, 0), (0, -2), (0, 2))
# 4.8: görünüm seçenekleri (anahtar, menüdeki ad, değer)
SPACINGS = (("normal", "Normal", 1.0), ("siki", "Sıkı (daha az yer kaplar)", 0.85))
OUTLINES = (("kalin", "Kalın (varsayılan)", OUTLINE), ("ince", "İnce", OUTLINE[:8]), ("yok", "Yok", ()))
OPACITIES = ((100, "Yok (tam görünür)", 1.0), (90, "%10", 0.9), (80, "%20", 0.8), (70, "%30", 0.7), (60, "%40", 0.6))


def _pick(table, key, default):
    """Seçenek tablosundan değer; bilinmeyen anahtar varsayılana döner. Dönüş: (anahtar, değer)."""
    d = dict((k, v) for k, _n, v in table)
    return (key, d[key]) if key in d else (default, d[default])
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

    def __init__(self, master, pos=None, size="normal", area_fn=None, font="segoe", spacing="normal", outline="kalin",
                 opacity=100, **cb):
        super().__init__(master)
        self.cb, self.area_fn = cb, area_fn
        self.pos = pos or ""
        self.size_name = size if size in [k for k, _n, _s in SIZES] else "normal"
        self.scale = dict((k, s) for k, _n, s in SIZES)[self.size_name]
        self._families = set(tkfont.families(self))
        self.font_name = font if font in [k for k, _n, _f in FONTS] else "segoe"
        self.family = font_family(self.font_name, self._families)
        self.spacing, self.vf = _pick(SPACINGS, spacing, "normal")
        self.outline_name, self.outline = _pick(OUTLINES, outline, "kalin")
        self.opacity, self.alpha = _pick(OPACITIES, opacity, 100)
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
            self.attributes("-alpha", self.alpha)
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
            f = self._fonts[px] = tkfont.Font(self, family=self.family, size=-px, weight="bold")
        return f

    def _runs(self, v, flash):
        """Çizilecek yazılar [(x, y, metin, yazı tipi, renk)] ve toplam yükseklik."""
        S = lambda n: int(round(n * self.scale))
        V = lambda n: int(round(n * self.scale * self.vf))                 # satır aralığı (Sıkı: daha az)
        x0, y, runs = 3, 3, []
        st = v.get("state", "idle")
        if st == "idle":
            runs.append((x0, y, "○ Takip çalışmıyor", self._font(14), COLORS["muted"]))
            y += V(21)
        else:
            fd, fc = self._font(13), self._font(14)
            runs.append((x0, y, "●", fd, DOTS.get(st, COLORS["fg"])))
            cx = x0 + fd.measure("●") + S(5)
            runs.append((cx, y, v.get("clock", ""), fc, COLORS["fg"]))
            cx += fc.measure(v.get("clock", "")) + S(12)
            if st == "pause":
                runs.append((cx - S(4), y, "duraklatıldı", fc, COLORS["warn"]))
                cx += fc.measure("duraklatıldı") + S(8)
            if v.get("goal"):                                              # 4.8: hedef, saatin yanında
                runs.append((cx, y, v["goal"][0], fc, COLORS.get(v["goal"][1], COLORS["fg"])))
            y += V(20)
            fv, fr = self._font(26), self._font(15)
            runs.append((x0, y, v.get("value") or "0", fv, ui.GOLD))
            runs.append((x0 + fv.measure(v.get("value") or "0") + S(10), y + S(9), v.get("rate", ""), fr,
                         COLORS["green"] if v.get("rate") not in ("", "—") else COLORS["muted"]))
            y += V(37)
            if v.get("sub"):                                               # 4.8: net · son 30 dk (küçük)
                fs, sx = self._font(13), x0
                for i, (t, c) in enumerate(v["sub"]):
                    if i:
                        runs.append((sx, y, "·", fs, LABEL))
                        sx += fs.measure("·") + S(6)
                    runs.append((sx, y, t, fs, COLORS.get(c, COLORS["fg"])))
                    sx += fs.measure(t) + S(6)
                y += V(20)
            fl = self._font(14)
            lw = max(fl.measure(n) for n in ROWS) + S(12)
            for i, (n, t, c) in enumerate(v.get("rows", [])):
                if i:
                    y += V(21) if n else V(19)                             # başlıksız: üstündekinin devamı, sıkı
                if n:
                    runs.append((x0, y, n, fl, LABEL))
                runs.append((x0 + lw, y, t, fl, COLORS.get(c, COLORS["fg"])))
            if v.get("rows"):
                y += V(21)
        if v.get("big"):                                                   # 4.8: değerli drop: büyük, yanıp söner
            runs.append((x0, y + S(3), _cut(v["big"], 34), self._font(21), "#ffffff" if v.get("big_hi") else ui.GOLD))
            y += V(32)
        if v.get("alert"):
            col = {"valuable": ui.GOLD, "old": COLORS["warn"]}.get(v.get("alert_kind"),
                                                                   "#ffffff" if flash else COLORS["bad"])
            runs.append((x0, y + S(3), _cut(v["alert"], 52), self._font(14), col))
            y += V(24)
        if v.get("warn"):
            runs.append((x0, y, v["warn"], self._font(13), COLORS["warn"]))
            y += V(20)
        if self.moving:
            runs.append((x0, y + S(3), "Sürükle · bitince çift tıkla", self._font(12), COLORS["fg"]))
            y += S(22)
        return runs, y

    def render(self, v, flash=False):
        """Yalnız içerik değiştiyse yeniden çizer (saniyede bir çağrılır); yeri oyun alanına göre günceller."""
        self._v, self._flash = v, flash
        runs, h = self._runs(v, flash)
        key = (tuple((x, y, t, str(f), c) for x, y, t, f, c in runs), self.moving, self.outline)
        if key != self._last:
            self._last = key
            self.cv.delete("all")
            w = 0
            for x, y, t, f, c in runs:
                for dx, dy in self.outline:                                # siyah kenar: açık zeminde de okunur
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
            self.attributes("-alpha", max(0.9, self.alpha) if on else self.alpha)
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

    def set_look(self, spacing=None, outline=None, opacity=None):
        """Görünüm: satır aralığı (SPACINGS), kenar (OUTLINES), saydamlık (OPACITIES); bilinmeyen değer yok sayılır."""
        if spacing in [k for k, _n, _v in SPACINGS]:
            self.spacing, self.vf = _pick(SPACINGS, spacing, "normal")
        if outline in [k for k, _n, _v in OUTLINES]:
            self.outline_name, self.outline = _pick(OUTLINES, outline, "kalin")
        if opacity in [k for k, _n, _v in OPACITIES]:
            self.opacity, self.alpha = _pick(OPACITIES, opacity, 100)
            if not self.moving:
                try:
                    self.attributes("-alpha", self.alpha)
                except tk.TclError:
                    pass
        self._last = None
        if self._v is not None:
            self.render(self._v, self._flash)

    def set_font(self, key):
        """Yazı tipini değiştirir (FONTS anahtarı; bilinmeyen anahtar yok sayılır)."""
        if key in [k for k, _n, _f in FONTS] and key != self.font_name:
            self.font_name = key
            self.family = font_family(key, self._families)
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
