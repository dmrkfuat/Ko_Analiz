# -*- coding: utf-8 -*-
"""Drop'lar sekmesi: kişi / eşya ağacı, Bu tur / Oturum görünümü, sıralama, açık / kapalı satırlar, tur düğmeleri,
sağ tık menüleri (üye ekle, birleştir, eşyayı listeye ekle) ve tanınmayan satırlar."""
import collections, datetime, os, time

import tkinter as tk
from tkinter import messagebox, ttk

import core
import itemdb
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, GOLD, GREEN, AMBER, BLUE, _ago_txt
from ortam import REPORT_DIR, save_cfg_file


class DroplarSekmesi(object):
    """App'in Drop'lar sekmesi metotları."""

    # --- Drop'lar
    def _build_drops(self):
        f = self._tab("Drop'lar")
        self.drop_filter, self.drop_view = "all", tk.StringVar(value="group")
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 0))
        for i in range(5):
            top.grid_columnconfigure(i, weight=1, uniform="big")
        self.big_drops = ui.BigStat(top, "Toplam drop", FG, bar=True)
        self.big_value = ui.BigStat(top, "Tahmini kazancın", GOLD)
        self.big_rate = ui.BigStat(top, "Tahmini hız", GREEN)
        self.big_coin = ui.BigStat(top, "Coin hızı", GOLD)          # 4.7: yalnız 'Picked up X Coins'
        self.big_coin.sub.config(justify="left")
        self.big_last = ui.BigStat(top, "Son drop", BLUE)
        self.big_last.value.config(font=ui.font(18, "bold", num=True))
        self.big_last.sub.config(justify="left")                 # 4.6.9: kişi başına bir satır
        self.big_rate.sub.config(justify="left")                 # 4.7: coin hızı ayrı satırda
        for i, w in enumerate((self.big_drops, self.big_value, self.big_rate, self.big_coin, self.big_last)):
            w.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))

        flt = tk.Frame(f, bg=BG)
        flt.pack(fill="x", padx=16, pady=12)
        self.chips = {}
        for key, text, col in (("all", "Tümü", GREEN), ("valuable", "Değerli", GOLD), ("normal", "Normal", ui.BLUE),
                               ("unknown", "Tanınmayan", AMBER)):
            c = ui.Chip(flt, text, col, lambda k=key: self._set_filter(k))
            c.pack(side="left", padx=(0, 8))
            self.chips[key] = c
        self.chips["all"].set(active=True)
        self.drop_search = ui.SearchBox(flt, "Eşya / kişi ara…", lambda t: self._refill(), width=11)
        self.drop_search.pack(side="left", padx=(8, 0), fill="y")
        seg = ui.Segmented(flt, self.drop_view, [("group", "Kişiye göre", "#2f6fed"), ("item", "Eşyaya göre", "#2f6fed"),
                                                 ("time", "Zaman akışı", "#2f6fed")])
        seg.configure(bg=BG)
        seg.pack(side="right")
        self.drop_scope = tk.StringVar(value="me")
        seg2 = ui.Segmented(flt, self.drop_scope, [("me", "Sadece ben", "#2f9e5a"), ("party", "Tüm parti", "#2f9e5a")])
        seg2.configure(bg=BG)
        seg2.pack(side="right", padx=(0, 6))
        # 4.7: Bu tur (town / satıştan beri, yalnız senin eşyaların) / Oturum (hepsi)
        self.drop_period = tk.StringVar(value="tur")
        seg3 = ui.Segmented(flt, self.drop_period, [("tur", "Bu tur", "#7c5cff"), ("oturum", "Oturum", "#7c5cff")])
        seg3.configure(bg=BG)
        seg3.pack(side="right", padx=(0, 6))
        for sg in (seg, seg2, seg3):            # 4.8: 'Eşyaya göre' eklenince satır varsayılan genişliğe sığsın
            for b, _c in sg.btns.values():
                b.config(padx=7)
        self.drop_period.trace_add("write", lambda *a: self._refill_all())
        self.drop_scope.trace_add("write", lambda *a: self._refill_all())
        self.drop_view.trace_add("write", lambda *a: self._switch_view())

        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        side = tk.Frame(body, bg=BG, width=340)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        cv = ui.Card(side, "Değerli eşyalar · canlı", subtitle="bu oturum · son drop'tan beri · geçmişe göre", accent=GOLD)
        cv.pack(fill="x", pady=(0, 12))
        self.lbl_valuable = tk.Label(cv.body, text="Takip başlayınca dolar.", bg=PANEL, fg=FG, font=ui.font(9),
                                     justify="left", anchor="w", wraplength=300)
        self.lbl_valuable.pack(fill="x")
        self._valuable_t = 0.0
        c1 = ui.Card(side, "Parti drop dağılımı", accent=GREEN)
        c1.pack(fill="x")
        self.dist_canvas = tk.Canvas(c1.body, bg=PANEL, highlightthickness=0, height=118)
        self.dist_canvas.pack(fill="both", expand=True)
        c2 = ui.Card(side, "Saatlik kazanç akışı", accent=GOLD)
        c2.pack(fill="both", expand=True, pady=(12, 0))
        self.chart_canvas = tk.Canvas(c2.body, bg=PANEL, highlightthickness=0, height=150)
        self.chart_canvas.pack(fill="both", expand=True)
        for cv in (self.dist_canvas, self.chart_canvas):
            cv.bind("<Configure>", lambda e: self._draw_charts(self.last_snap))

        main = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=ui.LINE)
        main.pack(side="left", fill="both", expand=True)
        # 4.8: tablo üstü: sıralama (Adet / Birim değer; seçili olana yeniden tık = yön değişir) ve Coin satırı
        self.drop_bar = tk.Frame(main, bg=PANEL)
        self.drop_bar.pack(fill="x")
        row = tk.Frame(self.drop_bar, bg=PANEL)
        row.pack(fill="x")
        tk.Label(row, text="SIRALA", bg=PANEL, fg=MUTED, font=ui.font(9, "bold")).pack(side="left", padx=(12, 8), pady=7)
        self.sort_btns = {}
        for k in ("adet", "birim"):
            b = tk.Label(row, bg=ui.PANEL2, fg=FG, font=ui.font(9, "bold"), padx=12, pady=3, cursor="hand2")
            b.pack(side="left", padx=(0, 6))
            b.bind("<Button-1>", lambda e, k=k: self._drop_sort_click(k))
            self.sort_btns[k] = b
        self.chip_dcoin = ui.Chip(row, "Coin satırı", GOLD, self._drop_coin_toggle)
        self.chip_dcoin.cnt.pack_forget()
        self.chip_dcoin.lbl.pack_configure(padx=(0, 10))
        self.chip_dcoin.pack(side="right", padx=(0, 10), pady=5)
        tk.Frame(self.drop_bar, bg=ui.LINE, height=1).pack(fill="x")
        self.tables = tk.Frame(main, bg=PANEL)
        self.tables.pack(fill="both", expand=True)
        self.tf_group, self.tree = self._tree(self.tables, ("#0", "adet", "birim", "deger", "oran"),
                                              ("Karakter / Drop", "Adet", "Birim değer", "Toplam", "Oran"), (280, 80, 100, 110, 140),
                                              stretch_col="#0")
        self.tf_time, self.ttree = self._tree(self.tables, ("saat", "kim", "esya", "birim"),
                                              ("Saat", "Karakter", "Eşya", "Değer"), (90, 150, 320, 110), stretch_col="esya")
        self.tf_group.pack(fill="both", expand=True)
        for t in (self.tree, self.ttree):
            t.tag_configure("char", font=ui.font(10, "bold"), foreground="white")
            t.tag_configure("unk", foreground=AMBER)
            t.tag_configure("val", foreground=GOLD)
            t.tag_configure("coin", foreground=GOLD)
            for tag, col in (("charstar", GOLD), ("charval", GOLD), ("charcoin", GOLD), ("charunk", AMBER)):
                t.tag_configure(tag, font=ui.font(10, "bold"), foreground=col)          # 4.8
            t.bind("<<TreeviewSelect>>", self._drop_selected)
            t.bind("<Double-Button-1>", lambda e, t=t: self._drop_dbl(e, t))
            t.bind("<Button-3>", self._drop_menu)
        self._tree_rows = {}
        # 4.8: 'Karakter / Drop' başlığına tek tık: açık karakter varsa hepsi kapanır, yoksa hepsi açılır.
        # Hepsi kapalıyken partiye yeni gelen karakter de kapalı eklenir. Açık/kapalı hali ayarda saklanır.
        self._tree_view = "group"                          # tabloda şu an ne var: group (kişiye göre) / item (eşyaya göre)
        self._tree_names, self._node_label, self._node_last = {}, {}, {}
        self._dstar, self._dflash, self._dflash_job, self._dflash_phase = set(), {}, None, False
        self._seen_drop_ts, self._retext_t = 0, 0.0
        self.tree.heading("#0", command=self._tree_toggle_all)
        for k in ("adet", "birim"):
            self.tree.heading(k, command=lambda k=k: self._drop_sort_click(k))
        for ev in ("<<TreeviewOpen>>", "<<TreeviewClose>>"):
            self.tree.bind(ev, lambda e: self.after_idle(self._tree_sync), add="+")
        self._tree_head()
        bar = tk.Frame(main, bg=ui.PANEL2)
        bar.pack(fill="x")
        self.lbl_drop_sel = tk.Label(bar, text="ⓘ  Bir eşya seç → listeye ekle / değersiz yap.  '?' = tanınmayan ad",
                                     bg=ui.PANEL2, fg=MUTED, font=ui.font(10))
        self.lbl_drop_sel.pack(side="left", padx=12, pady=8)
        self.btn_drop_add = ui.Btn(bar, "Listeye ekle…", lambda: self._drop_action("add"), kind="green")
        self.btn_drop_junk = ui.Btn(bar, "Değersiz yap", lambda: self._drop_action("junk"))
        self.btn_drop_add.pack(side="right", padx=(6, 10), pady=6)
        self.btn_drop_junk.pack(side="right", pady=6)
        ui.Btn(bar, "📜 Okunan satırlar", self._journal_window).pack(side="right", padx=(0, 12), pady=6)    # 4.8
        for b in (self.btn_drop_add, self.btn_drop_junk):
            b.config(state="disabled")

    def _dtree(self):
        return self.ttree if self.drop_view.get() == "time" else self.tree

    # --- 4.8: Karakter / Drop tablosu: hepsini aç / kapat, açık/kapalı hal ayarda, sıralama, Coin satırı,
    # kapalı satır özeti, kapalı karaktere değerli drop gelince yanıp sönme
    def _ostate(self, view=None):
        """Görünüm başına açık/kapalı hal: d = varsayılan (yeni gelenler de), n = {ad: açık mı}."""
        view = view or self._tree_view
        allst = self.cfg.get("drop_open")
        if not isinstance(allst, dict):
            allst = self.cfg["drop_open"] = {}
        st = allst.get(view)
        if not isinstance(st, dict) or not isinstance(st.get("n"), dict):
            st = allst[view] = {"d": True, "n": {}}
        st["d"] = bool(st.get("d", True))
        return st

    def _is_open(self, key, view=None):
        st = self._ostate(view)
        return bool(st["n"].get(key, st["d"]))

    def _ostate_save(self):
        for st in self.cfg["drop_open"].values():
            n = st.get("n") if isinstance(st, dict) else None
            while isinstance(n, dict) and len(n) > 60:                  # eski parti üyeleri birikmesin
                n.pop(next(iter(n)))
        save_cfg_file(self.cfg)

    def _tree_any_open(self):
        t = self.tree
        kids = t.get_children()
        return any(t.item(i, "open") for i in kids) if kids else self._ostate()["d"]

    def _drop_sort(self):
        k = self.cfg.get("drop_sort")
        return (k if k in ("adet", "birim") else "adet"), bool(self.cfg.get("drop_sort_asc"))

    def _tree_head(self):
        """Başlıktaki ok: ▼ = tıkla, hepsini kapat; ▶ = tıkla, hepsini aç. Sıralama düğmeleri / sütun okları."""
        t = self.tree
        t.heading("#0", text=("▼  " if self._tree_any_open() else "▶  ") +
                  ui.upper("Eşya / Karakter" if self._tree_view == "item" else "Karakter / Drop"))
        key, asc = self._drop_sort()
        arrow = " ▲" if asc else " ▼"
        for k, h in (("adet", "Adet"), ("birim", "Birim değer")):
            t.heading(k, text=ui.upper(h) + (arrow if k == key else ""))
            self.sort_btns[k].config(text=h + (arrow if k == key else ""), bg="#2f6fed" if k == key else ui.PANEL2,
                                     fg="white" if k == key else FG)
        self.chip_dcoin.set(active=bool(self.cfg.get("drop_coin", True)))

    def _tree_toggle_all(self):
        self._tree_set_all(not self._tree_any_open())

    def _tree_set_all(self, op, keep=None):
        """Hepsini aç / kapat; keep verilirse yalnız o açık kalır, diğerleri (sonradan gelenler de) kapalı."""
        st = self._ostate()
        st["d"], st["n"] = (op, {}) if keep is None else (False, {keep: True})
        for i in self.tree.get_children():
            self.tree.item(i, open=self._is_open(self._tree_names.get(i)))
        self._ostate_save()
        self._tree_sync(save=False)

    def _tree_sync(self, save=True):
        """Elle açılan / kapanan satırları hatırlar (ayarda); açılan karakterin ★'ı silinir; satır yazıları yenilenir."""
        t = self.tree
        st = self._ostate()
        changed = False
        for i in t.get_children():
            key = self._tree_names.get(i)
            if key is None:
                continue
            op = bool(t.item(i, "open"))
            if op != self._is_open(key):
                st["n"].pop(key, None)
                if op != st["d"]:
                    st["n"][key] = op
                changed = True
            if op and self._tree_view == "group":
                self._dstar.discard(key)
            self._node_look(i)
        if changed and save:
            self._ostate_save()
        self._tree_head()

    def _node_look(self, iid):
        """Üst satırın yazısı: kapalıyken '·  son: …, N dk önce'; ★ = kapalıyken değerli drop geldi (açılınca gider)."""
        t = self.tree
        key = self._tree_names.get(iid)
        text = self._node_label.get(iid, key or "")
        star = self._tree_view == "group" and key in self._dstar
        if star:
            text += "  ★"
        last = self._node_last.get(iid)
        if last and not t.item(iid, "open"):
            text += "   ·  son: %s · %s önce" % (last[1], _ago_txt(time.time() - last[0]))
        t.item(iid, text=text)
        if self._tree_view == "group":
            flashing = self._dflash.get(key, 0) > time.time()
            t.item(iid, tags=("charstar",) if star and (not flashing or self._dflash_phase) else ("char",))

    def _retext_nodes(self):
        self._retext_t = time.time()
        for i in self.tree.get_children():
            if i in self._node_last and not self.tree.item(i, "open"):
                self._node_look(i)

    def _watch_valuable(self, s):
        """Kapalı karaktere değerli eşya düşünce adı 10 sn altın renkte yanıp söner; açılana dek altın ve ★ kalır."""
        drops = s.get("drops") or []
        now = time.time()
        for ts, who, label in drops:
            if ts > self._seen_drop_ts and ts > now - 60 and self._kind(label, s) == "valuable" \
                    and not self._is_open(who, "group"):
                self._dstar.add(who)
                self._dflash[who] = now + 10
        if drops:
            self._seen_drop_ts = max(self._seen_drop_ts, max(d[0] for d in drops))
        if self._dflash and not self._dflash_job:
            self._dflash_job = self.after(500, self._dflash_tick)

    def _dflash_tick(self):
        self._dflash_job = None
        now = time.time()
        self._dflash = {k: v for k, v in self._dflash.items() if v > now}
        self._dflash_phase = not self._dflash_phase
        if self._tree_view == "group":
            for i in self.tree.get_children():
                if self._tree_names.get(i) in self._dstar:
                    self._node_look(i)
        if self._dflash:
            self._dflash_job = self.after(500, self._dflash_tick)

    def _drop_sort_click(self, key):
        cur, asc = self._drop_sort()
        self.cfg["drop_sort"], self.cfg["drop_sort_asc"] = key, (not asc if key == cur else False)
        save_cfg_file(self.cfg)
        self._refill()
        self._tree_head()

    def _drop_coin_toggle(self):
        self.cfg["drop_coin"] = not self.cfg.get("drop_coin", True)
        save_cfg_file(self.cfg)
        self._refill()
        self._tree_head()

    def _drop_dbl(self, e, t):
        """Çift tık: eşya satırında 'Listeye ekle'; başlıkta ve üst satırlarda (karakter / eşya grubu) yalnız aç-kapa."""
        if t.identify_region(e.x, e.y) == "heading":
            return
        iid = t.identify_row(e.y)
        if t is self.tree and iid and not t.parent(iid):
            return
        self._drop_action("add")

    def _switch_view(self):
        if self.drop_view.get() == "time":
            self.tf_group.pack_forget()
            self.drop_bar.pack_forget()
            self.tf_time.pack(fill="both", expand=True)
        else:
            self.tf_time.pack_forget()
            if not self.drop_bar.winfo_manager():
                self.drop_bar.pack(fill="x", before=self.tables)
            self.tf_group.pack(fill="both", expand=True)
        self._refill()
        if not self.last_snap:
            self._tree_view = "item" if self.drop_view.get() == "item" else "group"
            self._tree_head()

    def _set_filter(self, key):
        self.drop_filter = key
        for k, c in self.chips.items():
            c.set(active=(k == key))
        self._refill()

    def _refill(self):
        if self.last_snap:
            self._fill_tree(self.last_snap)

    def _refill_all(self):
        if self.last_snap:
            self._fill_tree(self.last_snap)
            self._summary(self.last_snap)
            self._draw_charts(self.last_snap)

    def _view(self, s):
        """4.7: Drop'lar sekmesinin 'Bu tur' görünümü: SENİN eşyaların, coinin ve pot masrafın turun başından beri;
        parti üyeleri değişmez (onlar sıfırlanmaz). Arka plandaki oturum verisi aynen kalır."""
        if not s or "tur_items" not in s or getattr(self, "drop_period", None) is None or self.drop_period.get() != "tur":
            return s
        v = dict(s)
        main = s["main"]
        items = collections.OrderedDict(s["items"])
        items[main] = collections.Counter(s.get("tur_items") or {})
        v["items"] = items
        tur_val = (s.get("tur_now") or {}).get("value", 0)
        val = dict(s.get("value") or {})
        full_me = val.get(main, 0)
        val[main] = tur_val
        v["value"], v["value_me"] = val, tur_val
        v["value_total"] = s.get("value_total", 0) - full_me + tur_val
        v["coins_party"] = s.get("coins_party", s["coins"]) - s["coins"] + s.get("tur_coins", 0)
        v["coins"] = s.get("tur_coins", 0)
        v["pot_cost"] = s.get("tur_pot", 0)
        t0 = s.get("tur_start") or 0
        v["drops"] = [d for d in (s.get("drops") or []) if d[1] != main or d[0] >= t0]
        v["active_sec"] = max(1, min(s.get("active_sec", 0), time.time() - t0))
        v["_tur"] = True
        return v

    def _new_tur(self):
        w = self.worker
        if w:
            w.tracker.new_tur("elle")
            self._show_tur_undo(True)
            self.last_version = -1

    def _undo_tur(self):
        w = self.worker
        if w and w.tracker.undo_tur():
            self.last_version = -1
        self._show_tur_undo(False)

    def _show_tur_undo(self, on):
        if on and not self._tur_undo_shown:
            self.btn_tur_undo.pack(side="left", padx=(8, 0), after=self.btn_tur)
        elif not on and self._tur_undo_shown:
            self.btn_tur_undo.pack_forget()
        self._tur_undo_shown = bool(on)

    def _mine(self):
        return getattr(self, "drop_scope", None) is None or self.drop_scope.get() == "me"

    # ------------------------------------------------- drop listesi kısayolları
    def _drop_selected(self, _e=None):
        sel = self._dtree().selection()
        label = self._tree_rows.get(sel[0]) if sel else None
        if not label:
            self.lbl_drop_sel.config(text="ⓘ  Bir eşya seç → listeye ekle / değersiz yap.  '?' = tanınmayan ad", fg=MUTED)
            for b in (self.btn_drop_add, self.btn_drop_junk):
                b.config(state="disabled")
            return
        known = label in self.itemdb.items
        self.lbl_drop_sel.config(text="Seçili:  %s%s" % (label, "" if known else "   (listede yok)"), fg=FG)
        self.btn_drop_add.config(state="normal", text="Düzenle…" if known else "Listeye ekle…")
        self.btn_drop_junk.config(state="normal")

    def _drop_menu(self, e):
        t = self._dtree()
        if t is self.tree and t.identify_region(e.x, e.y) == "heading":              # 4.8
            self._head_menu(e)
            return
        iid = t.identify_row(e.y)
        top = bool(iid) and t is self.tree and not t.parent(iid)
        if top and self._tree_view == "group":                                     # karakter satırı
            self._char_menu(e, self._tree_names.get(iid, t.item(iid, "text")))
            return
        if not iid or iid not in self._tree_rows:
            return
        t.selection_set(iid)
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        known = self._tree_rows[iid] in self.itemdb.items
        m.add_command(label="Düzenle…" if known else "Eşya listesine ekle…", command=lambda: self._drop_action("add"))
        m.add_command(label="Değerli yap", command=lambda: self._drop_action("valuable"))
        m.add_command(label="Değersiz yap (listede gösterme)", command=lambda: self._drop_action("junk"))
        if top:                                                                    # 4.8: Eşyaya göre: eşya satırı
            m.add_separator()
            m.add_command(label="Yalnız bunu açık bırak",
                          command=lambda k=self._tree_names.get(iid): self._tree_set_all(False, keep=k))
        who = self._row_who(t, iid)
        m.add_separator()
        if who:                                                                    # 4.8: drop düzeltme
            m.add_command(label="Yanlış okundu: aslında…",
                          command=lambda w=who, l=self._tree_rows[iid]: self._fix_drop_dialog(w, l))
            if self.itemdb.resolve(self._tree_rows[iid])[0] in self.itemdb.items:  # 4.8: + seviyesi
                m.add_command(label="+ seviyesi işaretle…",
                              command=lambda w=who, l=self._tree_rows[iid]: self._grade_dialog(w, l))
        m.add_command(label="Satıldı: satış fiyatı gir…",                         # 4.8: gerçek satış fiyatı
                      command=lambda l=self._tree_rows[iid]: self._sale_dialog(l))
        m.tk_popup(e.x_root, e.y_root)

    def _row_who(self, t, iid):
        """4.8: satırdaki dropun sahibi (Kişiye göre: üst satır, Eşyaya göre: alt satırın adı, Zamana göre: Karakter)."""
        try:
            if t is self.ttree:
                return t.item(iid, "values")[1]
            par = t.parent(iid)
            if not par:
                return None
            return self._tree_names.get(par) if self._tree_view == "group" else t.item(iid, "text")
        except (tk.TclError, IndexError):
            return None

    def _fix_drop_dialog(self, who, label):
        """4.8: 'Yanlış okundu: aslında…' — bu kişinin bu eşya olarak sayılmış dropu başka bir eşyaya taşınır (ör. listede
        olmayan Priest Impact, Priest Mace sayılmıştı). Takip sürerken yapılır; adet, ortak loot payı ve rapor düzelir."""
        if not self.worker:
            messagebox.showinfo("KO Takip", "Drop düzeltme takip sürerken yapılabilir.")
            return
        have = int(((self.last_snap or {}).get("items") or {}).get(who, {}).get(label, 1) or 1)
        win = tk.Toplevel(self)
        win.title("Drop düzelt")
        win.configure(bg=PANEL)
        win.geometry("+%d+%d" % (self.winfo_rootx() + 80, self.winfo_rooty() + 200))
        win.transient(self)
        win.resizable(False, False)
        tk.Frame(win, bg=AMBER, height=3).pack(fill="x")
        hf = tk.Frame(win, bg=PANEL)
        hf.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(hf, text="YANLIŞ OKUNAN DROP", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        tk.Label(hf, text="%s  ·  %s" % (who, label), bg=PANEL, fg=FG, font=ui.font(13, "bold")).pack(anchor="w")
        f = tk.Frame(win, bg=PANEL)
        f.pack(fill="x", padx=18, pady=4)
        var_to, var_n = tk.StringVar(), tk.StringVar(value="1")
        tk.Label(f, text="Aslında", bg=PANEL, fg=MUTED, font=ui.font(9)).grid(row=0, column=0, sticky="w", padx=(0, 8))
        cb = ttk.Combobox(f, textvariable=var_to, width=34, values=sorted(self.itemdb.items, key=str.lower))
        cb.grid(row=0, column=1, sticky="we", ipady=2)
        tk.Label(f, text="Adet", bg=PANEL, fg=MUTED, font=ui.font(9)).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        tk.Spinbox(f, from_=1, to=max(1, have), textvariable=var_n, width=5, bg=ui.PANEL2, fg=FG, bd=0,
                   buttonbackground=ui.PANEL2, insertbackground=FG).grid(row=1, column=1, sticky="w", pady=(8, 0))
        tk.Label(f, text="(en çok %d)  ·  listede olmayan adı da yazabilirsin; Eşyalar'da değerli / fiyatlı yap" % have,
                 bg=PANEL, fg=MUTED, font=ui.font(8)).grid(row=2, column=1, sticky="w", pady=(4, 0))
        bf = tk.Frame(win, bg=PANEL)
        bf.pack(fill="x", padx=18, pady=(14, 16))

        def ok():
            try:
                n = int(var_n.get())
            except ValueError:
                n = 1
            if self._fix_drop_apply(who, label, var_to.get(), n, parent=win):
                win.destroy()

        self._btn(bf, "Düzelt", ok, "#2f9e5a", "white", True).pack(side="left")
        self._btn(bf, "İptal", win.destroy).pack(side="left", padx=8)
        win.bind("<Return>", lambda e: ok())
        win.bind("<Escape>", lambda e: win.destroy())
        cb.focus_set()
        win.grab_set()
        self._fix_win = win                                   # test

    # ---- 4.8 (birleştirme): + seviyesi
    def _grade_drops(self, who, base, limit=40):
        """Kişinin bu eşyadaki (her seviyesiyle) dropları, en yenisi başta: [(zaman, etiket, seviye)]."""
        tr = self.worker.tracker if self.worker else None
        if tr is None:
            return []
        out, bg = [], self.itemdb.base_grade(base)
        with tr.lock:
            for t, w, label in reversed(tr.drop_log):
                if w != who:
                    continue
                b, lv = tr.itemdb.resolve(label)
                if b == base:
                    out.append((t, label, bg if lv is None else lv))
                    if len(out) >= limit:
                        break
        return out

    def _grade_set(self, who, label, level, ts=None):
        """Bir dropun + seviyesini işaretler. Dönüş: (yeni etiket, None) ya da (None, neden). Arayüz iş parçacığında."""
        tr = self.worker.tracker if self.worker else None
        if tr is None:
            return None, "+ seviyesi takip sürerken işaretlenir."
        try:
            new = tr.set_grade(who, label, level, ts)
        except ValueError as e:
            return None, str(e)
        self._grade_after(new)
        return new, None

    def _grade_after(self, new):
        """İşaretlemeden sonra: yeni seviye eşya listesine (fiyatsız) yazılır; eşya Değerli ise fiyatı pazardan sorulur."""
        base, lv = self.itemdb.resolve(new)
        if lv is not None and self.itemdb.want_level(base, lv):
            self._items_changed()
            if self.itemdb.valuable(base):
                self._market_force = True
                self._market_tick()
        elif self.worker:
            self._refresh(self.worker.tracker.snapshot(), force=True)

    def _grade_dialog(self, who, label):
        """'+ seviyesi işaretle…': oyunun mesajında eşyanın + seviyesi yazmaz; drop varsayılan seviyede sayılır. Buradan
        kişinin o eşyadaki droplarından biri seçilip gerçek seviyesi işaretlenir (kazanç o seviyenin fiyatıyla)."""
        if not self.worker:
            messagebox.showinfo("KO Takip", "+ seviyesi takip sürerken işaretlenir.")
            return
        base = self.itemdb.resolve(label)[0]
        if base not in self.itemdb.items:
            messagebox.showinfo("KO Takip", "Önce eşyayı listeye ekle: %s" % label)
            return
        win = tk.Toplevel(self)
        win.title("+ seviyesi")
        win.configure(bg=PANEL)
        win.geometry("+%d+%d" % (self.winfo_rootx() + 80, self.winfo_rooty() + 180))
        win.transient(self)
        win.resizable(False, False)
        tk.Frame(win, bg=ui.GOLD, height=3).pack(fill="x")
        hf = tk.Frame(win, bg=PANEL)
        hf.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(hf, text="+ SEVİYESİ", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        tk.Label(hf, text="%s  ·  %s" % (who, base), bg=PANEL, fg=FG, font=ui.font(13, "bold")).pack(anchor="w")
        bg = self.itemdb.base_grade(base)
        tk.Label(hf, text="Oyunun mesajında seviye yazmaz: drop +%d sayılır. Farklı düştüyse dropu seç, seviyesine bas." % bg,
                 bg=PANEL, fg=MUTED, font=ui.font(9)).pack(anchor="w", pady=(2, 0))
        lb = tk.Listbox(win, bg=ui.PANEL2, fg=FG, relief="flat", height=7, width=52, highlightthickness=0, bd=0,
                        font=("Consolas", 10), selectbackground="#1f3b63", activestyle="none", exportselection=False)
        lb.pack(fill="x", padx=18, pady=(6, 8))
        lf = tk.Frame(win, bg=PANEL)
        lf.pack(fill="x", padx=18)
        info = tk.Label(win, text="", bg=PANEL, fg=ui.CYAN, font=ui.font(9), anchor="w", justify="left")
        info.pack(fill="x", padx=18, pady=(8, 0))
        st = {"rows": []}

        def fill(keep=0):
            st["rows"] = self._grade_drops(who, base)
            lb.delete(0, "end")
            prices = self.worker.tracker.snapshot()["prices"] if self.worker else {}
            for t, l, lv in st["rows"]:
                p = prices.get(l)
                lb.insert("end", "%s   +%-2d  %s%s" % (datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S"), lv,
                                                       core.fmt_coin(p) if p else "fiyatı yok",
                                                       "   (varsayılan)" if lv == bg else ""))
            if st["rows"]:
                lb.selection_set(min(keep, len(st["rows"]) - 1))

        def pick(level):
            sel = lb.curselection()
            if not sel or not st["rows"]:
                return
            t, l, _lv = st["rows"][sel[0]]
            new, err = self._grade_set(who, l, level, t)
            if err:
                messagebox.showinfo("KO Takip", err, parent=win)
                return
            p = self.itemdb.level_price(new)
            info.config(text="İşaretlendi: %s%s" % (new if new != base else "%s (+%d)" % (base, bg), (
                " · tanesi %s" % core.fmt_coin(p)) if p else (
                " · bu seviyenin fiyatı girilmedi: pazardan soruluyor, gelene dek +%d fiyatı sayılır" % bg
                if new != base else "")))
            fill(sel[0])

        for i in range(0, 11):
            b = ui.Btn(lf, "+%d" % i, lambda i=i: pick(i), kind="amber" if i == bg else "ghost")
            b.grid(row=0, column=i, padx=(0, 4))
        bf = tk.Frame(win, bg=PANEL)
        bf.pack(fill="x", padx=18, pady=(12, 16))
        self._btn(bf, "Kapat", win.destroy).pack(side="left")
        tk.Label(bf, text="Seviye fiyatları: Eşyalar sekmesi → + seviye fiyatları", bg=PANEL, fg=MUTED,
                 font=ui.font(8)).pack(side="left", padx=12)
        win.bind("<Escape>", lambda e: win.destroy())
        fill()
        want = next((i for i, r in enumerate(st["rows"]) if r[1] == label), 0)      # tıklanan satırın son dropu
        if st["rows"]:
            lb.selection_clear(0, "end")
            lb.selection_set(want)
        win.grab_set()
        self._grade_win, self._grade_pick = win, pick                                # test

    # ---- 4.8: gerçek satış fiyatı
    def _sale_dialog(self, label):
        """Değerli eşyayı sattın: tanesinin gerçek satış fiyatı. Bu takipte kazanç, ortak loot payı, rapor ve Geçmiş
        (ayrıntıdaki bugünkü fiyat yerine) bu fiyatla."""
        if not self.worker:
            messagebox.showinfo("KO Takip", "Satış fiyatı takip sürerken girilir.")
            return
        cur = ((self.last_snap or {}).get("satis") or {}).get(label)
        win = tk.Toplevel(self)
        win.title("Satış fiyatı")
        win.configure(bg=PANEL)
        win.geometry("+%d+%d" % (self.winfo_rootx() + 80, self.winfo_rooty() + 200))
        win.transient(self)
        win.resizable(False, False)
        tk.Frame(win, bg=GOLD, height=3).pack(fill="x")
        hf = tk.Frame(win, bg=PANEL)
        hf.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(hf, text="SATIŞ FİYATI (TANESİ)", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        tk.Label(hf, text=label, bg=PANEL, fg=FG, font=ui.font(13, "bold")).pack(anchor="w")
        var = tk.StringVar(value=core.fmt_coin(cur) if cur else "")
        f = tk.Frame(win, bg=PANEL)
        f.pack(fill="x", padx=18, pady=4)
        e = self._entry(f, var, 14)
        e.pack(side="left", ipady=4)
        tk.Label(f, text="ör. 12m · bu takipte kazanç, ortak loot payı ve rapor bu fiyatla", bg=PANEL, fg=MUTED,
                 font=ui.font(8)).pack(side="left", padx=8)
        bf = tk.Frame(win, bg=PANEL)
        bf.pack(fill="x", padx=18, pady=(14, 16))

        def ok():
            try:
                p = itemdb.parse_price(var.get())
            except ValueError as ex:
                messagebox.showerror("KO Takip", str(ex), parent=win)
                return
            if not p:
                messagebox.showinfo("KO Takip", "Fiyatı yaz (ör. 12m).", parent=win)
                return
            self.worker.tracker.set_sale(label, p)
            self._refresh(self.worker.tracker.snapshot(), force=True)
            win.destroy()

        def rm():
            self.worker.tracker.set_sale(label, None)
            self._refresh(self.worker.tracker.snapshot(), force=True)
            win.destroy()

        self._btn(bf, "Kaydet", ok, "#2f9e5a", "white", True).pack(side="left")
        if cur:
            self._btn(bf, "Kaldır", rm).pack(side="left", padx=8)
        self._btn(bf, "İptal", win.destroy).pack(side="left", padx=8)
        win.bind("<Return>", lambda ev: ok())
        win.bind("<Escape>", lambda ev: win.destroy())
        e.focus_set()
        win.grab_set()
        self._sale_win = win                                  # test

    # ---- 4.8: okunan satır günlüğü
    def _journal_lines(self, q=""):
        w = self.worker
        if w:
            return w.tracker.journal_lines(q, 800)
        try:                                                  # takip yokken son takibin dosyası
            with open(os.path.join(REPORT_DIR, "satir_gunlugu.txt"), encoding="utf-8") as f:
                L = [x for x in f.read()[-300000:].splitlines() if x.strip()]
        except OSError:
            return []
        if q:
            L = [x for x in L if q.casefold() in x.casefold()]
        return L[-800:]

    def _journal_window(self):
        """Okunan drop / coin satırları ve neye bağlandıkları (en yeni altta, 2 sn'de bir yenilenir)."""
        if getattr(self, "_jwin", None) is not None and self._jwin.winfo_exists():
            self._jwin.deiconify()
            self._jwin.lift()
            return
        win = tk.Toplevel(self)
        win.title("Okunan satırlar")
        win.configure(bg=PANEL)
        win.geometry("1000x540+%d+%d" % (self.winfo_rootx() + 60, self.winfo_rooty() + 80))
        top = tk.Frame(win, bg=PANEL)
        top.pack(fill="x", padx=12, pady=8)
        tk.Label(top, text="Ara", bg=PANEL, fg=MUTED, font=ui.font(9)).pack(side="left")
        q = tk.StringVar()
        self._entry(top, q, 24).pack(side="left", padx=6, ipady=3)
        info = tk.Label(top, text="", bg=PANEL, fg=MUTED, font=ui.font(9))
        info.pack(side="left", padx=10)
        box = tk.Frame(win, bg=PANEL)
        box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        txt = tk.Text(box, bg=BG, fg=FG, font=("Consolas", 10), wrap="none", relief="flat", insertbackground=FG)
        sb = ttk.Scrollbar(box, command=txt.yview)
        txt.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.tag_configure("val", foreground=GOLD)
        txt.tag_configure("unk", foreground=AMBER)
        txt.tag_configure("coin", foreground=MUTED)
        st = {"sig": None}

        def tag(line):
            if "★" in line:
                return "val"
            if any(w in line for w in ("listede yok", "okunamadı", "sayılmadı", "tanınmadı")):
                return "unk"
            return "coin" if "→  coin" in line else ""

        def fill():
            if not win.winfo_exists():
                return
            L = self._journal_lines(q.get().strip())
            sig = (q.get(), len(L), L[-1] if L else "")
            if sig != st["sig"]:
                first = st["sig"] is None
                st["sig"] = sig
                end = txt.yview()[1] > 0.98
                txt.config(state="normal")
                txt.delete("1.0", "end")
                for line in L:
                    txt.insert("end", line + "\n", tag(line))
                txt.config(state="disabled")
                if end or first:
                    txt.see("end")
                info.config(text="%d satır · en yeni altta · sarı: değerli, turuncu: listede yok / okunamadı · dosya: "
                                 "Raporlar\\satir_gunlugu.txt" % len(L))
            win.after(2000, fill)

        q.trace_add("write", lambda *a: st.update(sig=("", -1, "")))
        fill()
        self._jwin = win

    def _fix_drop_apply(self, who, label, target, n=1, parent=None):
        target = (target or "").strip()
        if not target or target == label:
            messagebox.showinfo("KO Takip", "Doğru eşyanın adını seç ya da yaz.", parent=parent)
            return False
        tr = self.worker.tracker if self.worker else None
        moved = tr.fix_drop(who, label, target, n) if tr else 0
        if not moved:
            messagebox.showinfo("KO Takip", "Düzeltilemedi: %s'in '%s' dropu bulunamadı." % (who, label), parent=parent)
            return False
        self._refresh(tr.snapshot(), force=True)
        return True

    def _head_menu(self, e):
        """4.8: tablo başlığına sağ tık: hepsini kapat / aç, yalnız beni açık bırak."""
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        m.add_command(label="Hepsini kapat", command=lambda: self._tree_set_all(False))
        m.add_command(label="Hepsini aç", command=lambda: self._tree_set_all(True))
        main = (self.last_snap or {}).get("main")
        if self._tree_view == "group" and main in self._tree_names.values():
            m.add_command(label="Yalnız beni açık bırak (%s)" % main, command=lambda: self._tree_set_all(False, keep=main))
        m.tk_popup(e.x_root, e.y_root)

    def _char_menu(self, e, name):
        others = [n for n in self._tree_names.values() if n != name and n != core.UNREAD_NAME]
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        m.add_command(label="Yalnız bunu açık bırak", command=lambda: self._tree_set_all(False, keep=name))   # 4.8
        m.add_command(label="Hepsini kapat", command=lambda: self._tree_set_all(False))
        m.add_command(label="Hepsini aç", command=lambda: self._tree_set_all(True))
        m.add_separator()
        sub = tk.Menu(m, tearoff=0, bg=PANEL, fg=FG, activebackground="#2f6fed")
        for o in others:
            sub.add_command(label=o, command=lambda o=o: self._merge(name, o))
        m.add_cascade(label="Bu kişi aslında… (birleştir)", menu=sub, state="normal" if others else "disabled")
        m.add_command(label="Parti üyelerine ekle (Ayarlar)", command=lambda: self._add_member(name),
                      state="disabled" if name == core.UNREAD_NAME else "normal")
        m.tk_popup(e.x_root, e.y_root)

    def _merge(self, src, dst):
        if not self.worker:
            messagebox.showinfo("KO Takip", "Birleştirme takip sürerken yapılabilir.")
            return
        if self.worker.tracker.merge_names(src, dst):
            self._add_member(dst, quiet=True)
            self._refresh(self.worker.tracker.snapshot(), force=True)

    def _add_member(self, name, quiet=False):
        cur = [x.strip() for x in (self.cfg.get("party_members") or "").split(",") if x.strip()]
        if name not in cur:
            cur.append(name)
            self.cfg["party_members"] = ", ".join(cur)
            if "party_members" in self.sv:
                self.sv["party_members"].set(self.cfg["party_members"])
            save_cfg_file(self.cfg)
        if not quiet:
            self.lbl_set.config(text="Parti üyeleri: %s" % self.cfg["party_members"])
            self.add_event("'%s' parti üyelerine eklendi" % name, "info")

    def _drop_action(self, what):
        sel = self._dtree().selection()
        label = self._tree_rows.get(sel[0]) if sel else None
        if not label:
            return
        if what == "add":
            self._quick_item(label)
            return
        v = self.itemdb.items.get(label, {})
        self.itemdb.set(label, v.get("price", 0), what == "valuable", junk=what == "junk")
        self._items_changed()
        self.add_event("'%s' %s olarak işaretlendi" % (label, "değerli" if what == "valuable" else "değersiz"), "info")

    def _quick_item(self, label):
        """Drop listesinden tek adımda: yeni eşya olarak ekle ya da var olan eşyanın yanlış okunuşu olarak bağla."""
        known = label in self.itemdb.items
        v = self.itemdb.items.get(label, {})
        win = tk.Toplevel(self)
        win.title("Eşya")
        win.configure(bg=PANEL)
        win.geometry("+%d+%d" % (self.winfo_rootx() + 80, self.winfo_rooty() + 200))
        win.transient(self)
        win.resizable(False, False)
        BG_ = PANEL
        pad = {"padx": 18, "pady": 4}
        tk.Frame(win, bg=AMBER if not known else ui.BLUE, height=3).pack(fill="x")
        hf = tk.Frame(win, bg=PANEL)
        hf.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(hf, text="OKUNAN AD", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        tk.Label(hf, text=label, bg=PANEL, fg=FG if known else AMBER, font=ui.font(14, "bold")).pack(anchor="w")
        rkw = dict(bg=BG_, fg=FG, selectcolor=ui.PANEL2, activebackground=BG_, activeforeground=FG,
                   highlightthickness=0, bd=0, font=ui.font(10, "bold"))
        mode = tk.StringVar(value="new")
        var_name = tk.StringVar(value=label)
        var_price = tk.StringVar(value=str(v.get("price") or ""))
        var_kind = tk.StringVar(value="valuable" if v.get("valuable") else ("junk" if v.get("junk") else "normal"))
        var_link = tk.StringVar()
        f1 = tk.Frame(win, bg=BG_)
        f1.pack(fill="x", **pad)
        tk.Radiobutton(f1, text="Düzenle" if known else "Yeni eşya olarak ekle", value="new", variable=mode,
                       **rkw).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        tk.Label(f1, text="Ad", bg=BG_, fg=MUTED, font=ui.font(9)).grid(row=1, column=0, sticky="w", padx=(24, 8))
        self._entry(f1, var_name, 32).grid(row=1, column=1, columnspan=3, sticky="we", ipady=4)
        tk.Label(f1, text="Fiyat", bg=BG_, fg=MUTED, font=ui.font(9)).grid(row=2, column=0, sticky="w", padx=(24, 8), pady=(6, 0))
        self._entry(f1, var_price, 14).grid(row=2, column=1, sticky="w", pady=(6, 0), ipady=4)
        tk.Label(f1, text="ör. 50k, 1.5m", bg=BG_, fg=MUTED, font=ui.font(9)).grid(row=2, column=2, sticky="w", padx=8, pady=(6, 0))
        ui.Segmented(f1, var_kind, [("normal", "Normal", "#3a4250"), ("valuable", "★ Değerli", AMBER),
                                    ("junk", "Değersiz", "#4b5563")]).grid(row=3, column=1, columnspan=3, sticky="we", pady=(10, 0))
        if not known:
            tk.Frame(win, bg=ui.LINE, height=1).pack(fill="x", padx=18, pady=(12, 8))
            f2 = tk.Frame(win, bg=BG_)
            f2.pack(fill="x", **pad)
            tk.Radiobutton(f2, text="Listedeki bir eşyanın yanlış okunuşu", value="link", variable=mode, **rkw).pack(anchor="w")
            cb = ttk.Combobox(f2, textvariable=var_link, width=36, state="readonly",
                              values=sorted(self.itemdb.items, key=str.lower))
            cb.pack(anchor="w", padx=24, pady=(6, 0))
            cb.bind("<<ComboboxSelected>>", lambda e: mode.set("link"))
        bf = tk.Frame(win, bg=BG_)
        bf.pack(fill="x", padx=18, pady=(16, 16))

        def save():
            if mode.get() == "link":
                if not var_link.get():
                    messagebox.showinfo("KO Takip", "Listeden doğru eşyayı seç.", parent=win)
                    return
                self.itemdb.add_alias(var_link.get(), label)
                msg = "'%s' artık '%s' olarak sayılacak" % (label, var_link.get())
            else:
                try:
                    price = itemdb.parse_price(var_price.get())
                except ValueError as e:
                    messagebox.showerror("KO Takip", str(e), parent=win)
                    return
                name = var_name.get().strip()
                if not name:
                    return
                k = var_kind.get()
                name = self.itemdb.set(name, price, k == "valuable", old_name=label if known else None, junk=k == "junk")
                if known and name != label and self.worker:
                    self.worker.tracker.rename_item(label, name)   # 4.8: süren takipteki sayım da yeni ada geçer
                if name != label and not known:
                    self.itemdb.add_alias(name, label)      # okunan yazım da bu eşyaya bağlansın
                msg = "'%s' eşya listesine kaydedildi" % name
            self._items_changed()
            self.add_event(msg, "info")
            win.destroy()

        self._btn(bf, "Kaydet", save, "#2f9e5a", "white", True).pack(side="left")
        self._btn(bf, "İptal", win.destroy).pack(side="left", padx=8)
        win.bind("<Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()

    def _kind(self, label, s):
        if label in s.get("unknown", ()):
            return "unknown"
        return "valuable" if self.itemdb.valuable(label) else "normal"

    def _match(self, label, who, s):
        f = self.drop_filter
        if f != "all" and self._kind(label, s) != f:
            return False
        q = self.drop_search.get().casefold()
        return not q or q in label.casefold() or q in who.casefold()

    def _fill_tree(self, s):
        """Sadece veri değişince yeniden çizer; açık/kapalı satırları (ayarda saklanır), seçimi ve kaydırmayı korur.
        4.8: Kişiye göre (karakter → eşyaları) ya da Eşyaya göre (eşya → kimde kaç tane); Adet / Birim değer sırası."""
        self._tree_sync()                                              # 4.8: kaçan aç/kapa olayı da kaydedilsin
        self._watch_valuable(s)                                        # 4.8: kapalı karaktere değerli drop
        s = self._view(s)                                              # 4.7
        old_rows, self._tree_rows = self._tree_rows, {}
        t = self.tree
        y = t.yview()[0]
        sel = t.selection()
        sel_label = old_rows.get(sel[0]) if sel else None
        sel_par = self._tree_names.get(t.parent(sel[0])) if sel and self._tree_view == "group" else None
        t.delete(*t.get_children())
        self._tree_view = "item" if self.drop_view.get() == "item" else "group"
        self._tree_names, self._node_label, self._node_last = {}, {}, {}
        prices = s.get("prices", {})
        noearn = set(s.get("noearn") or ())            # 4.8: kazanca dahil değil
        rates = core.drop_rates(s)                  # 4.3: 'her ~N mobda 1' (parti geneli)
        totals = core.drop_totals(s)                # 4.8: 1-2 kez düşene oran yazılmaz ('partide N kez')
        q = self.drop_search.get()
        mine = self._mine()
        coin = bool(self.cfg.get("drop_coin", True)) and self.drop_filter == "all" and not q
        key, asc = self._drop_sort()

        def srt(xs, cnt, label):        # Adet / Birim değer; eşitlerde önceki sıra (adet çoktan aza, ad) korunur
            if key == "birim":
                return sorted(xs, key=lambda x: (prices.get(label(x), 0), cnt(x)), reverse=not asc)
            return sorted(xs, key=cnt, reverse=not asc)

        def ptext(label):
            p = prices.get(label, 0)
            return core.fmt_coin(p) if p else ("hariç" if label in noearn else "—")

        def rtext(label):
            return core.rate_cell(rates, totals, label)

        last = {}                                       # kapalı satır özeti: filtreye uyan son drop
        for ts, who, label in s.get("drops") or []:
            if (not mine or who == s["main"]) and self._match(label, who, s):
                last[who] = (ts, label)
                last[("i", label)] = (ts, who)

        def node(text, values, k, tags, lastv):
            n = t.insert("", "end", text=text, values=values, open=self._is_open(k), tags=tags)
            self._tree_names[n], self._node_label[n] = k, text
            if lastv:
                self._node_last[n] = lastv
            return n

        done = False
        if self._tree_view == "group":
            for name, total, value, rows in core.report_rows(s):
                if mine and name != s["main"]:
                    continue
                coins = [r for r in rows if r[0] == "Coin" and coin]
                rows = [r for r in rows if r[0] != "Coin" and self._match(r[0], name, s)]
                if not rows and (self.drop_filter != "all" or q):
                    continue
                nd = node(name, ("%d eşya" % total if total else "", "", core.fmt_coin(value) if value else "", ""),
                          name, ("char",), last.get(name))
                for label, val, unk, v in coins + srt(rows, lambda r: int(r[1]), lambda r: r[0]):
                    kind = "coin" if label == "Coin" else self._kind(label, s)
                    tags = {"unknown": ("unk",), "valuable": ("val",), "coin": ("coin",)}.get(kind, ())
                    text = label + ("  ?" if unk else ("  ★" if kind == "valuable" else ""))
                    iid = t.insert(nd, "end", text=text, values=(val, "" if label == "Coin" else ptext(label),
                                                                  core.fmt_coin(v) if v else "", rtext(label)), tags=tags)
                    if label != "Coin":
                        self._tree_rows[iid] = label
                        if not done and label == sel_label and sel_par in (None, name):
                            t.selection_set(iid)
                            done = True
                self._node_look(nd)
        else:                                           # 4.8: Eşyaya göre
            agg = collections.OrderedDict()
            for name, total, value, rows in core.report_rows(s):
                if mine and name != s["main"]:
                    continue
                for label, val, unk, v in rows:
                    if label == "Coin":
                        if not coin:
                            continue
                        n = v
                    elif self._match(label, name, s):
                        n = int(val)
                    else:
                        continue
                    a = agg.setdefault(label, {"n": 0, "v": 0, "unk": unk, "who": []})
                    a["n"] += n
                    a["v"] += v
                    a["who"].append((name, n, v))
            labels = sorted((l for l in agg if l != "Coin"), key=lambda l: (-agg[l]["n"], l.lower()))
            labels = (["Coin"] if "Coin" in agg else []) + srt(labels, lambda l: agg[l]["n"], lambda l: l)
            for label in labels:
                a = agg[label]
                if label == "Coin":
                    nd = node("Coin", (core.fmt_coin(a["n"]), "", core.fmt_coin(a["v"]) if a["v"] else "", ""), label,
                              ("charcoin",), None)
                else:
                    kind = self._kind(label, s)
                    nd = node(label + ("  ?" if a["unk"] else ("  ★" if kind == "valuable" else "")),
                              (str(a["n"]), ptext(label), core.fmt_coin(a["v"]) if a["v"] else "", rtext(label)), label,
                              {"unknown": ("charunk",), "valuable": ("charval",)}.get(kind, ("char",)), last.get(("i", label)))
                    self._tree_rows[nd] = label
                    if not done and label == sel_label:
                        t.selection_set(nd)
                        done = True
                for name, n, v in sorted(a["who"], key=lambda w: -w[1]):
                    iid = t.insert(nd, "end", text=name, values=(core.fmt_coin(n) if label == "Coin" else str(n), "",
                                                                  core.fmt_coin(v) if v else "", ""))
                    if label != "Coin":
                        self._tree_rows[iid] = label
                self._node_look(nd)
        t.yview_moveto(y)
        self._retext_t = time.time()
        self._tree_head()
        tt = self.ttree
        tt.delete(*tt.get_children())
        for n, (ts, who, label) in enumerate(reversed(s.get("drops") or [])):
            if (mine and who != s["main"]) or not self._match(label, who, s):
                continue
            kind = self._kind(label, s)
            p = prices.get(label, 0)
            iid = tt.insert("", "end", iid="t%d" % n, values=(
                datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S"), who,
                label + ("  ?" if kind == "unknown" else ("  ★" if kind == "valuable" else "")),
                core.fmt_coin(p) if p else ("hariç" if label in noearn else "—")),
                tags={"unknown": ("unk",), "valuable": ("val",)}.get(kind, ("odd",) if n % 2 else ()))
            self._tree_rows[iid] = label

    def _fill_unknown(self, s):
        cur = list(self.unk_list.get(0, "end"))
        new = sorted(s.get("unknown", []))
        if cur != new:
            self.unk_list.delete(0, "end")
            for u in new:
                self.unk_list.insert("end", "  " + u)
