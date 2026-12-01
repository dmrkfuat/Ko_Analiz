# -*- coding: utf-8 -*-
"""Geçmiş sekmesi: kayıtlı takipler (gecmis.json) — filtre, oturum listesi (mob, pot, net / saat), seçilenlerin
toplamı, rapor açmadan oturum ayrıntısı, raporu açma, spot adını değiştirme, silme.
Hesaplar analiz.py'de (session_row, rows_total, session_detail, filter_sessions); spot karşılaştırması Analiz'de."""
import datetime, os, time

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import analiz
import core
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, GOLD, GREEN, BLUE, PURPLE, AMBER
from ortam import REPORT_DIR, open_path


class GecmisSekmesi(object):
    """App'in Geçmiş sekmesi metotları."""

    HIST_COLS = (("tarih", "Tarih", 110), ("spot", "Spot", 160), ("sure", "Süre", 80), ("mob", "Mob", 70),
                 ("coin", "Coin", 85), ("kazanc", "Kazanç", 90), ("pot", "Pot", 80), ("neth", "Net / saat", 95),
                 ("olay", "Olaylar", 140))

    def _build_history(self):
        f = self._tab("Geçmiş")
        hf = tk.Frame(f, bg=BG)                                        # filtreler
        hf.pack(fill="x", padx=16, pady=(12, 8))
        self.hist_period = tk.StringVar(value="all")
        seg = ui.Segmented(hf, self.hist_period, [(k, t, "#2f6fed") for k, t in analiz.PERIODS])
        seg.configure(bg=BG)
        seg.pack(side="left")
        tk.Label(hf, text="Spot", bg=BG, fg=MUTED, font=ui.font(10)).pack(side="left", padx=(14, 6))
        self.hist_spot = tk.StringVar(value=analiz.ALL_SPOTS)
        self.cmb_hist_spot = ttk.Combobox(hf, textvariable=self.hist_spot, width=20, state="readonly")
        self.cmb_hist_spot.pack(side="left")
        self.cmb_hist_spot.bind("<<ComboboxSelected>>", lambda e: self._fill_history())
        self.hist_search = ui.SearchBox(hf, "Eşya / mob ara…", lambda t: self._fill_history(), width=14)
        self.hist_search.pack(side="left", padx=(10, 0), fill="y")
        self.lbl_hist_n = tk.Label(hf, text="", bg=BG, fg=MUTED, font=ui.font(9))
        self.lbl_hist_n.pack(side="right")
        self.hist_period.trace_add("write", lambda *a: self._fill_history())

        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2, minsize=330)
        body.grid_rowconfigure(0, weight=1)
        c = ui.Card(body, "Oturumlar", subtitle="tıkla → ayrıntı · çift tıkla → rapor · ctrl / shift ile birden çok seç "
                                                "→ toplam", accent=GREEN)
        c.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tf, self.hist_tree = self._tree(c.body, [k for k, _h, _w in self.HIST_COLS], [h for _k, h, _w in self.HIST_COLS],
                                        [w for _k, _h, w in self.HIST_COLS], height=8, stretch_col="olay")
        self.hist_tree.configure(selectmode="extended")
        self.hist_tree.tag_configure("loss", foreground="#f87171")
        self.hist_tree.tag_configure("rare", foreground=GOLD)          # 4.8: değerli drop düşen oturum
        self.hist_tree.bind("<Double-Button-1>", lambda e: self._hist_open())
        self.hist_tree.bind("<<TreeviewSelect>>", lambda e: self._hist_selected())
        bf = tk.Frame(c.body, bg=PANEL)
        bf.pack(side="bottom", fill="x", pady=(8, 0))                 # tablo uzasa da düğmeler görünsün
        self.lbl_hist_sum = tk.Label(c.body, text="", bg=PANEL, fg=GOLD, font=ui.font(10, "bold"), anchor="w",
                                     justify="left")
        self.lbl_hist_sum.pack(side="bottom", fill="x", pady=(8, 0))
        tf.pack(fill="both", expand=True)
        ui.Btn(bf, "Raporu aç", self._hist_open, kind="green").pack(side="left")
        ui.Btn(bf, "Spot adını değiştir", self._hist_rename).pack(side="left", padx=6)
        ui.Btn(bf, "Sil", self._hist_delete).pack(side="left")

        d = ui.Card(body, "Oturum ayrıntısı", subtitle="seçili oturum · rapor açmadan", accent=BLUE)
        d.grid(row=0, column=1, sticky="nsew")
        self.hist_detail = tk.Text(d.body, bg=PANEL, fg=FG, font=ui.font(10), relief="flat", wrap="word",
                                   highlightthickness=0, borderwidth=0, cursor="arrow", height=10, spacing1=1,
                                   spacing3=1)
        sb = ttk.Scrollbar(d.body, orient="vertical", command=self.hist_detail.yview)
        self.hist_detail.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.hist_detail.pack(side="left", fill="both", expand=True)
        self._detail_tags(self.hist_detail)
        self._fill_history()

    # ------------------------------------------------------------ geçmiş
    def _hist_filtered(self):
        """Geçmiş sekmesindeki filtreler (dönem, spot, eşya / mob araması) — analiz.filter_sessions."""
        return analiz.filter_sessions(
            self.history.sessions, self.hist_period.get() if hasattr(self, "hist_period") else "all",
            self.hist_spot.get() if hasattr(self, "hist_spot") else analiz.ALL_SPOTS,
            self.hist_search.get() if hasattr(self, "hist_search") else "")

    def _fill_history(self):
        sel = set(self.hist_tree.selection())
        self.hist_tree.delete(*self.hist_tree.get_children())
        ses = self._hist_filtered()
        sp = sorted({analiz.spot_of(s) for s in self.history.sessions}, key=str.casefold)
        self.cmb_hist_spot.configure(values=[analiz.ALL_SPOTS] + sp)
        self.lbl_hist_n.config(text="%d / %d oturum" % (len(ses), len(self.history.sessions)))
        self._hist_rows = {}
        for i, s in enumerate(reversed(ses)):
            r = analiz.session_row(s)
            self._hist_rows[s["id"]] = r
            tags = (("odd",) if i % 2 else ()) + (("loss",) if r["net"] < 0 else
                                                  ("rare",) if (s.get("counts") or {}).get("degerli") else ())
            self.hist_tree.insert("", "end", iid=s["id"], tags=tags, values=(
                datetime.datetime.fromtimestamp(s["start"]).strftime("%d.%m %H:%M"), s.get("spot") or "—",
                core._hms(r["dur"]), core.fmt_int(r["kills"]) if r["kills"] else "—", core.fmt_coin(r["coins"]),
                core.fmt_coin(r["value"]), "−" + core.fmt_coin(r["pot"]) if r["pot"] else "—",
                core.fmt_coin(r["net_h"]), r["events"] or "—"))
        keep = [i for i in sel if self.hist_tree.exists(i)]
        if keep:
            self.hist_tree.selection_set(keep)
        self._hist_selected()
        self.cmb_spot.configure(values=self._spot_values())
        if hasattr(self, "an_k") and self.nb.current() == "Analiz":
            self._fill_analysis()

    def _hist_selected(self):
        """Seçim değişti: ayrıntı paneli (ilk seçili) ve toplam (seçililer; seçim yoksa listelenenler)."""
        sel = list(self.hist_tree.selection())
        rows = getattr(self, "_hist_rows", {})
        pick = [rows[i] for i in sel if i in rows] or list(rows.values())
        t = analiz.rows_total(pick)
        if t["n"]:
            rate = core.tl_rate(self.cfg)                         # 4.8: bugünkü GB fiyatıyla TL karşılığı
            self.lbl_hist_sum.config(text="%s %d oturum · %s · %s mob · kazanç %s%s · net %s (saatte %s)%s" % (
                "Seçili" if sel else "Listelenen", t["n"], core._hms(t["dur"]), core.fmt_int(t["kills"]),
                core.fmt_coin(t["value"]), " · pot −%s" % core.fmt_coin(t["pot"]) if t["pot"] else "",
                analiz.signed(t["net"]), analiz.signed(t["net_h"]),
                " · " + core.tl_text(rate, t["net"]) if rate else ""), fg=GREEN if t["net"] >= 0 else ui.RED)
        else:
            self.lbl_hist_sum.config(text="")
        foc = self.hist_tree.focus()
        s = self.history.get(foc if foc in sel else sel[0]) if sel else None       # son tıklanan
        tx = self.hist_detail
        tx.configure(state="normal")
        tx.delete("1.0", "end")
        if s:
            for kind, segs in analiz.session_detail(s, self._cur_price):
                for text, tag in segs:
                    tx.insert("end", text, (tag, "L_" + kind) if tag else ("L_" + kind,))
                tx.insert("end", "\n", ("L_" + kind,))
            if s.get("report"):
                tx.insert("end", "\nRapor: %s (çift tıkla)" % os.path.basename(s["report"]), "m")
        else:
            tx.insert("end", "Bir oturum seç: drop'lar, en değerli eşyalar, potlar ve olaylar burada görünür.", "m")
        tx.configure(state="disabled")

    @staticmethod
    def _detail_tags(tx):
        """Ayrıntı panelinin renkleri ve sütunları (analiz.session_detail etiketleri)."""
        tx.tag_configure("title", font=ui.font(14, "bold"), foreground=FG, spacing3=2)
        tx.tag_configure("sub", foreground=MUTED)
        for k, col in (("b", BLUE), ("g", GREEN), ("gold", GOLD), ("r", ui.RED), ("a", AMBER), ("p", PURPLE)):
            tx.tag_configure("sec_" + k, foreground=col, font=ui.font(9, "bold"), spacing1=6, spacing3=3)
        tx.tag_configure("k", foreground=MUTED)
        tx.tag_configure("v", foreground=FG, font=ui.font(10, "bold", num=True))
        tx.tag_configure("me", foreground=BLUE, font=ui.font(10, "bold"))
        tx.tag_configure("pos", foreground=GREEN, font=ui.font(10, "bold", num=True))
        tx.tag_configure("neg", foreground="#f87171", font=ui.font(10, "bold", num=True))
        tx.tag_configure("gold", foreground=GOLD, font=ui.font(10, "bold", num=True))
        tx.tag_configure("cyan", foreground=ui.CYAN)
        tx.tag_configure("amber", foreground=AMBER, font=ui.font(10, "bold"))
        tx.tag_configure("m", foreground=MUTED)
        tx.tag_configure("L_kv", tabs=(96,), lmargin1=4, lmargin2=4)
        tx.tag_configure("L_tbl", tabs=(250, "right", 340, "right"), lmargin1=4, lmargin2=4)
        tx.tag_configure("L_sub", lmargin1=20, lmargin2=20, font=ui.font(9), spacing3=4)
        tx.tag_configure("L_txt", lmargin1=4, lmargin2=4)
        for k in ("sec_b", "sec_g", "sec_gold", "sec_r", "sec_a", "sec_p", "title"):
            tx.tag_raise(k)

    def _cur_price(self, label, s):
        """4.8: ayrıntı panelinde BUGÜNKÜ birim fiyat: değerli eşyada pazarın son fiyatı, yoksa Eşyalar listesindeki
        fiyat; ikisi de yoksa oturumun kendi kaydı. Değersiz → None, kazanca dahil değil → 0."""
        if self.itemdb.junk(label):
            return None
        if self.itemdb.noearn(label):
            return 0
        if (s.get("satis") or {}).get(label):
            return s["satis"][label]                     # 4.8: gerçek satış fiyatı girilmiş
        m = self._cur_market()
        p = m.get(label.lower()) if m else None
        return p or self.itemdb.price(label) or analiz.item_then_price(label, s)

    def _cur_market(self):
        """Pazarın son değerli eşya fiyatları {küçük ad: fiyat}; birkaç saniyelik önbellek (her satırda okunmasın)."""
        now = time.time()
        c = getattr(self, "_cur_market_c", None)
        if c and now - c[0] < 5:
            return c[1]
        try:
            d = {k.lower(): v for k, v in (self._market_items_now() or {}).items()}
        except Exception:
            d = {}
        self._cur_market_c = (now, d)
        return d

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
            for i in self.hist_tree.selection():                       # birden çok seçiliyse hepsine
                self.history.rename(i, name)
            self._fill_history()

    def _hist_delete(self):
        sel = list(self.hist_tree.selection())
        if not sel:
            return
        what = "Bu oturum" if len(sel) == 1 else "Seçili %d oturum" % len(sel)
        if messagebox.askyesno("KO Takip", "%s geçmişten silinsin mi? (rapor dosyaları kalır)" % what):
            for i in sel:
                self.history.delete(i)
            self._fill_history()
