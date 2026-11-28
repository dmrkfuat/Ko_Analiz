# -*- coding: utf-8 -*-
"""Analiz sekmesi: geçmişten özet, grafikler, gün / hafta tablosu, slot karşılaştırması ve drop şansı.
Hesaplar analiz.py'de (filter_sessions, only_party, who_names, overview, period_rows, slot_table, drop_table)."""
import datetime, traceback

import tkinter as tk
from tkinter import ttk

import analiz
import core
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, GOLD, GREEN, BLUE, PURPLE
from ortam import log_error


class AnalizSekmesi(object):
    """App'in Analiz sekmesi metotları."""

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
        self.an_spot = tk.StringVar(value=analiz.ALL_SPOTS)
        self.an_period = tk.StringVar(value="30")
        tk.Label(top, text="Kişi", bg=BG, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(0, 6))
        self.cmb_an_who = ttk.Combobox(top, textvariable=self.an_who, width=18, state="readonly")
        self.cmb_an_who.pack(side="left")
        tk.Label(top, text="Spot", bg=BG, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(16, 6))
        self.cmb_an_spot = ttk.Combobox(top, textvariable=self.an_spot, width=24, state="readonly")
        self.cmb_an_spot.pack(side="left")
        for cb in (self.cmb_an_who, self.cmb_an_spot):
            cb.bind("<<ComboboxSelected>>", lambda e: self._fill_analysis())
        seg = ui.Segmented(top, self.an_period, [(k, t, "#2f6fed") for k, t in analiz.PERIODS])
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

        # grafikler: üstte iki, altta eşyalar (4.8: 'Spotlara göre' grafiği slot tablosuyla aynıydı, kalktı)
        g = tk.Frame(f, bg=BG)
        g.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        for i in range(2):
            g.grid_columnconfigure(i, weight=1, uniform="ag")
        self.an_cv = []
        for i, (title, sub, acc, pos) in enumerate((
                ("Oturum başına kazanç / saat", "her sütun bir oturum (son 20)", GOLD, (0, 0, 1)),
                ("Günün saatine göre kazanç", "ortalama, saat saat (4.1 ve sonrası oturumlar)", GREEN, (0, 1, 1)),
                ("En çok kazandıran eşyalar", "adet · güncel fiyatlarla değer", PURPLE, (1, 0, 2)))):
            c = ui.Card(g, title, subtitle=sub, accent=acc)
            r, col, span = pos
            c.grid(row=r, column=col, columnspan=span, sticky="nsew",
                   padx=(0, 0) if span == 2 else ((0, 6) if col == 0 else (6, 0)), pady=(0, 6) if r == 0 else (6, 0))
            cv = tk.Canvas(c.body, bg=PANEL, highlightthickness=0, height=230 if r == 0 else 260)
            cv.pack(fill="both", expand=True)
            cv.bind("<Configure>", lambda e: self._draw_analysis())
            self.an_cv.append(cv)

        # 4.8: gün / hafta tablosu
        c = ui.Card(f, "Gün / hafta", subtitle="seçilen dönem ve spot · net = kazanç − pot masrafı · yeniden eskiye",
                    accent=BLUE)
        c.pack(fill="x", padx=16, pady=(0, 12))
        self.an_bucket = tk.StringVar(value="day")
        bseg = ui.Segmented(c.body, self.an_bucket, [("day", "Günlük", "#2f6fed"), ("week", "Haftalık", "#2f6fed")])
        bseg.pack(anchor="w", pady=(0, 6))
        self.an_bucket.trace_add("write", lambda *a: self._fill_analysis())
        fr, self.an_days = self._tree(c.body, ("donem", "ses", "sure", "mob", "kaz", "pot", "net", "neth"),
                                      ("Dönem", "Oturum", "Süre", "Mob", "Kazanç", "Pot", "Net", "Net / saat"),
                                      (150, 70, 90, 80, 100, 90, 100, 100), height=7, stretch_col="donem")
        self.an_days.tag_configure("loss", foreground="#f87171")
        self.an_days.tag_configure("best", foreground=GREEN)              # 4.8: listedeki en iyi net / saat
        fr.pack(fill="x")

        c = ui.Card(f, "Slot karşılaştırması", subtitle="seçilen dönemdeki bütün slotlar, saatlik ortalama · net = kazanç − pot "
                                                         "masrafı · en iyi saat: en az 1 saatlik veri olan saatler", accent=GOLD)
        c.pack(fill="x", padx=16, pady=(0, 12))
        fr, self.an_slots = self._tree(c.body, ("slot", "ses", "sure", "mob", "coin", "drop", "kaz", "pot", "net", "ks", "best"),
                                       ("Slot", "Oturum", "Süre", "Mob/sa", "Coin/sa", "Drop/sa", "Kazanç/sa", "Pot/sa",
                                        "Net/sa", "KS/yabancı", "En iyi saat"),
                                       (170, 60, 90, 70, 90, 70, 100, 80, 100, 85, 110), height=7, stretch_col="slot")
        self.an_slots.tag_configure("loss", foreground="#f87171")
        self.an_slots.tag_configure("best", foreground=GREEN)             # 4.8: en kazandıran slot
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
        return analiz.only_party(sessions, self._an_party())

    def _an_sessions(self, spot=True):
        """Dönem (ve spot=True ise Spot) filtresine uyan oturumlar, yalnız parti üyeleriyle."""
        return self._an_only_party(analiz.filter_sessions(
            self.history.sessions, self.an_period.get(), self.an_spot.get() if spot else analiz.ALL_SPOTS))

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
        good = analiz.who_names(self.history.sessions, self._an_party(), self.cfg.get("main_name", ""))
        if self.an_who.get() not in ["Ben", "Tüm parti"] + good:
            self.an_who.set("Ben")
        self.cmb_an_who.configure(values=["Ben", "Tüm parti"] + good)
        self.cmb_an_spot.configure(values=[analiz.ALL_SPOTS] + sorted({analiz.spot_of(s) for s in self.history.sessions},
                                                                       key=str.casefold))
        who = self.an_who.get()
        ses = sorted(self._an_sessions(), key=lambda s: s.get("start", 0))
        o = analiz.overview(ses, who, self._an_price)
        days = {datetime.datetime.fromtimestamp(t).date() for t, _ in o["per_ses"]}
        fmt = "%H:%M" if len(days) <= 1 else "%d.%m"
        self._an = {"ses": [(datetime.datetime.fromtimestamp(t).strftime(fmt), v) for t, v in o["per_ses"]],
                    "items": o["items"], "hod": o["hod"]}
        hrs = o["sec"] / 3600.0
        self.an_k[0].set(str(o["n"]), "oturum", "toplam %s" % core._hms(o["sec"]))
        self.an_k[1].set(core.fmt_coin(o["coins"]), "", "sadece kendi karakterin" if who != "Tüm parti" else "senin coin'in")
        if o["pot"]:
            self.an_k[2].set(core.fmt_coin(o["value"]), "", "pot −%s → net %s" % (core.fmt_coin(o["pot"]),
                                                                                   core.fmt_coin(o["net"])))
        else:
            self.an_k[2].set(core.fmt_coin(o["value"]), "", "coin + eşya (güncel fiyatlar)")
        if hrs < 0.05:
            self.an_k[3].set("—", "/ saat", "%s · %s" % (who, self.an_spot.get()))
        elif o["pot"]:
            self.an_k[3].set("~%s" % core.fmt_coin(o["value"] / hrs), "/ saat", "net ~%s / saat" % core.fmt_coin(o["net"] / hrs))
        else:
            self.an_k[3].set("~%s" % core.fmt_coin(o["value"] / hrs), "/ saat", "%s · %s" % (who, self.an_spot.get()))
        self.lbl_an.config(text="Kaynak: Geçmiş sekmesindeki %d oturum (%d tanesinde saat saat veri var). "
                                "Çalışan takip, durdurulunca eklenir." % (o["n"], o["with_hours"]))
        self._draw_analysis()
        try:
            self._fill_an_tables(who, ses)
        except Exception:
            log_error("analiz tabloları", traceback.format_exc())

    def _fill_an_tables(self, who, ses):
        """Gün / hafta (filtreye uyan oturumlar), slot karşılaştırması (dönemdeki bütün slotlar), drop şansı."""
        t = self.an_days
        t.delete(*t.get_children())
        rows = analiz.period_rows(ses, who, self._an_price, self.an_bucket.get())
        top = max((r["net_h"] for r in rows), default=0)
        for i, r in enumerate(rows):
            tags = (("odd",) if i % 2 else ()) + (("loss",) if r["net"] < 0 else
                                                  ("best",) if len(rows) > 1 and top > 0 and r["net_h"] == top else ())
            t.insert("", "end", tags=tags, values=(
                r["label"], r["n"], core._hms(r["sec"]), core.fmt_int(r["kills"]) if r["kills"] else "—",
                core.fmt_coin(r["value"]), "−" + core.fmt_coin(r["pot"]) if r["pot"] else "—", core.fmt_coin(r["net"]),
                core.fmt_coin(r["net_h"])))
        t = self.an_slots
        t.delete(*t.get_children())
        for i, r in enumerate(analiz.slot_table(self._an_sessions(spot=False), who, self._an_price)):
            b = r["best_hour"]
            t.insert("", "end", tags=(("odd",) if i % 2 else ()) + (("loss",) if r["net_h"] < 0 else
                                                                   ("best",) if i == 0 and r["net_h"] > 0 else ()), values=(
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
        if not d or len(getattr(self, "an_cv", [])) < 3:
            return
        cv1, cv2_, cv3 = self.an_cv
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
