# -*- coding: utf-8 -*-
"""Geçmiş sekmesi: kayıtlı takipler (gecmis.json), raporu açma, spot adını değiştirme, silme."""
import datetime, os, time

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import core
import itemdb
import ui
from arayuz.ortak import BG, PANEL, MUTED, GOLD, GREEN
from ortam import REPORT_DIR, open_path


class GecmisSekmesi(object):
    """App'in Geçmiş sekmesi metotları."""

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
