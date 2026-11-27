# -*- coding: utf-8 -*-
"""Analiz sekmesi: geçmişten slot karşılaştırması, drop şansı, gün / hafta tablosu ve grafik (hesaplar analiz.py'de)."""
import collections, datetime, time, traceback

import tkinter as tk
from tkinter import ttk

import analiz
import core
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, GOLD, GREEN, BLUE, PURPLE
from ortam import log_error


class AnalizSekmesi(object):
    """App'in Analiz sekmesi metotları."""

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
