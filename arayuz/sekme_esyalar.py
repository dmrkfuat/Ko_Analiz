# -*- coding: utf-8 -*-
"""Eşyalar sekmesi: eşya listesi (fiyat, değerli / değersiz), pazar fiyatı sütunu, tanınmayan eşyaları listeye
ekleme."""
import datetime, traceback

import tkinter as tk
from tkinter import messagebox

import core
import itemdb
import ui
from arayuz.ortak import BG, PANEL, MUTED, DIM, GOLD, GREEN, AMBER
from ortam import log_error


class EsyalarSekmesi(object):
    """App'in Eşyalar sekmesi metotları."""

    # --- Eşyalar
    def _build_items(self):
        f = self._tab("Eşyalar")
        self.item_filter = "all"
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 10))
        self.ichips = {}
        for key, text, col in (("all", "Hepsi", GREEN), ("valuable", "Değerli", GOLD), ("normal", "Normal", ui.BLUE),
                               ("junk", "Değersiz", DIM)):
            c = ui.Chip(top, text, col, lambda k=key: self._set_item_filter(k))
            c.pack(side="left", padx=(0, 8))
            self.ichips[key] = c
        self.ichips["all"].set(active=True)
        self.item_search = ui.SearchBox(top, "Eşya ara (ör. Weapon, Potion)…", lambda t: self._fill_items(), width=26)
        self.item_search.pack(side="left", padx=(8, 0), fill="y")

        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        right = tk.Frame(body, bg=BG, width=380)
        right.pack(side="right", fill="y", padx=(12, 0))
        right.pack_propagate(False)
        leftcol = tk.Frame(body, bg=BG)
        leftcol.pack(side="left", fill="both", expand=True)
        # 4.8: 'Tanınmayan adlar' listenin altında (sağ sütunda düzenleme kartının altında kalıp görünmüyordu)
        uk = ui.Card(leftcol, "Tanınmayan adlar", subtitle="bu oturumda okunan, listede olmayan", accent=AMBER, pad=10)
        uk.pack(side="bottom", fill="x", pady=(10, 0))
        ub = tk.Frame(uk.body, bg=PANEL)
        ub.pack(side="right", fill="y", padx=(8, 0))
        ui.Btn(ub, "⊕  Yeni eşya", self._unk_as_new, kind="green").pack(fill="x")
        ui.Btn(ub, "⇄  Seçili eşyaya bağla", self._unk_link).pack(fill="x", pady=(6, 0))
        self.unk_list = tk.Listbox(uk.body, bg=ui.PANEL2, fg=AMBER, relief="flat", height=3, highlightthickness=0, bd=0,
                                   font=ui.font(10), selectbackground="#1f3b63", exportselection=False)
        self.unk_list.pack(side="left", fill="both", expand=True)
        left = ui.Card(leftcol, "Eşya listesi", subtitle="fiyatlar tahmini kazancı hesaplar · pazar fiyatı internetten",
                       accent=GREEN)
        left.pack(side="top", fill="both", expand=True)
        # 4.8: pazardan son çekilen veri + elle yenileme
        mb = tk.Frame(left.body, bg=PANEL)
        mb.pack(fill="x", pady=(0, 6))
        self.lbl_items_market = tk.Label(mb, text="", bg=PANEL, fg=MUTED, font=ui.font(9), anchor="w", justify="left")
        self.lbl_items_market.pack(side="left", fill="x", expand=True)
        ui.Btn(mb, "↻  Pazardan şimdi çek", self._items_market_fetch).pack(side="right")
        # 4.8: seçili eşyalar kazanca dahil / değil (çoklu seçim: Ctrl / Shift)
        eb = tk.Frame(left.body, bg=ui.PANEL2)
        eb.pack(side="bottom", fill="x", pady=(6, 0))
        self.lbl_items_sel = tk.Label(eb, text="Eşya seç (Ctrl/Shift ile birden çok) → kazanca dahil et / etme",
                                      bg=ui.PANEL2, fg=MUTED, font=ui.font(9))
        self.lbl_items_sel.pack(side="left", padx=10, pady=6)
        ui.Btn(eb, "✗  Kazanca dahil etme", lambda: self._items_set_earn(False)).pack(side="right", padx=(6, 8), pady=5)
        ui.Btn(eb, "✓  Kazanca dahil et", lambda: self._items_set_earn(True), kind="green").pack(side="right", pady=5)
        tf, self.items_tree = self._tree(left.body, ("ad", "tur", "kazanc", "fiyat", "pazar"),
                                         ("Eşya adı", "Tür", "Kazanç", "Listedeki fiyat", "Pazar (satış · alış)"),
                                         (240, 110, 80, 120, 220), height=10, stretch_col="ad")
        tf.pack(fill="both", expand=True)
        self.items_tree.configure(selectmode="extended")
        self.items_tree.tag_configure("valuable", foreground=GOLD)
        self.items_tree.tag_configure("junk", foreground=DIM)
        self.items_tree.tag_configure("noearn", foreground=MUTED)
        self.items_tree.bind("<<TreeviewSelect>>", self._item_selected)

        ed = ui.Card(right, "Eşya düzenle / yeni ekle", accent=ui.BLUE)
        ed.pack(fill="x")
        b = ed.body
        tk.Label(b, text="EŞYA ADI", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_iname = tk.StringVar()
        self._entry(b, self.var_iname, 34).pack(fill="x", ipady=6, pady=(2, 10))
        tk.Label(b, text="BİRİM FİYAT", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_iprice = tk.StringVar()
        self._entry(b, self.var_iprice, 34).pack(fill="x", ipady=6, pady=(2, 2))
        tk.Label(b, text="ⓘ  50000 · 50k · 1.5m · 1m 350k", bg=PANEL, fg=MUTED, font=ui.font(9)).pack(anchor="w", pady=(0, 2))
        self.lbl_imarket = tk.Label(b, text="", bg=PANEL, fg=ui.CYAN, font=ui.font(9), anchor="w", justify="left",
                                    wraplength=340)
        self.lbl_imarket.pack(anchor="w", fill="x", pady=(0, 8))
        # 4.8 (birleştirme): + seviyesi fiyatları ve eşyanın düştüğü (varsayılan) seviye
        lf = tk.Frame(b, bg=PANEL)
        lf.pack(fill="x", pady=(0, 8))
        tk.Label(lf, text="+ SEVİYE FİYATLARI  (ör. 5=27m, 7=120m)", bg=PANEL, fg=MUTED,
                 font=ui.font(8, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(lf, text="DÜŞEN SEVİYE", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).grid(row=0, column=1, sticky="w",
                                                                                          padx=(8, 0))
        self.var_ilv = tk.StringVar()
        self._entry(lf, self.var_ilv, 20).grid(row=1, column=0, sticky="we", ipady=5, pady=(2, 0))
        self.var_ibg = tk.StringVar(value="1")
        ui.Segmented(lf, self.var_ibg, [("1", "+1", "#3a4250"), ("0", "+0 (takı)", "#3a4250")]).grid(
            row=1, column=1, sticky="e", padx=(8, 0), pady=(2, 0))
        lf.grid_columnconfigure(0, weight=1)
        tk.Label(b, text="TÜR", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_ikind = tk.StringVar(value="normal")
        ui.Segmented(b, self.var_ikind, [("normal", "Normal", "#3a4250"), ("valuable", "★ Değerli", AMBER),
                                         ("junk", "Değersiz", "#4b5563")]).pack(fill="x", pady=(4, 4))
        tk.Label(b, text="★ Değerli: ayrı ses + ekran görüntüsü · Değersiz: listede ve raporda görünmez",
                 bg=PANEL, fg=MUTED, font=ui.font(9), wraplength=340, justify="left").pack(anchor="w", pady=(0, 8))
        tk.Label(b, text="KAZANCA", bg=PANEL, fg=MUTED, font=ui.font(8, "bold")).pack(anchor="w")
        self.var_iearn = tk.StringVar(value="dahil")
        ui.Segmented(b, self.var_iearn, [("dahil", "✓ Dahil", ui.GREEN_D), ("haric", "✗ Dahil değil", "#4b5563")]).pack(
            fill="x", pady=(4, 4))
        tk.Label(b, text="Dahil değil: drop listesinde görünür ama tahmini kazanca, hıza ve rapora değer katmaz",
                 bg=PANEL, fg=MUTED, font=ui.font(9), wraplength=340, justify="left").pack(anchor="w", pady=(0, 10))
        bf = tk.Frame(b, bg=PANEL)
        bf.pack(fill="x")
        ui.Btn(bf, "💾  Kaydet", self._item_save, kind="green", big=True).pack(side="left", fill="x", expand=True)
        ui.Btn(bf, "Sil", self._item_delete).pack(side="left", padx=6)
        ui.Btn(bf, "+ Yeni", self._item_clear).pack(side="left")

        self._fill_items()

    def _set_item_filter(self, key):
        self.item_filter = key
        for k, c in self.ichips.items():
            c.set(active=(k == key))
        self._fill_items()

    # ------------------------------------------------------------ eşyalar
    def _fill_items(self):
        self.items_tree.delete(*self.items_tree.get_children())
        q = self.item_search.get().casefold() if hasattr(self, "item_search") else ""
        f = getattr(self, "item_filter", "all")
        cnt = {"all": 0, "valuable": 0, "normal": 0, "junk": 0}
        info = self.market.info() if getattr(self, "market", None) is not None else {}
        esya = info.get("_esya") or {}
        for n in sorted(self.itemdb.items, key=str.lower):
            v = self.itemdb.items[n]
            kind = "valuable" if v["valuable"] else ("junk" if v.get("junk") else "normal")
            cnt[kind] += 1
            cnt["all"] += 1
            if (f != "all" and kind != f) or (q and q not in n.casefold()):
                continue
            label = {"valuable": "★ DEĞERLİ", "junk": "DEĞERSİZ", "normal": "NORMAL"}[kind]
            earn = "—" if kind == "junk" else ("✗ hariç" if v.get("noearn") else "✓ dahil")
            lv = self.itemdb.levels(n)                       # 4.8: + seviyesi fiyatları fiyat sütununda
            ptxt = core.fmt_coin(v["price"]) if v["price"] else "—"
            if lv:
                ptxt += "  ·  " + ", ".join("+%d %s" % (k, core.fmt_coin(p) if p else "?") for k, p in list(lv.items())[:3]) \
                    + ("…" if len(lv) > 3 else "")
            self.items_tree.insert("", "end", iid=n, values=(n, label, earn, ptxt,
                                                             self._market_cell(esya.get(n.lower()))),
                                   tags=(kind,) + (("noearn",) if v.get("noearn") and kind != "junk" else ()))
        for k, c in getattr(self, "ichips", {}).items():
            c.set(count=cnt[k])
        if getattr(self, "lbl_items_market", None) is not None:
            self.lbl_items_market.config(text=self._items_market_text(info))

    @staticmethod
    def _market_cell(m):
        """4.8: Eşyalar listesindeki pazar sütunu: 'S 10.4M · A 9.6M (+1)'."""
        if not m:
            return "—"
        if m.get("elle"):
            return "%s (elle · Telegram)" % core.fmt_coin(m["sell"])           # 4.8: /fiyat ile yazıldı
        if not m.get("sell") and not m.get("buy"):
            return "pazarda ilan yok"
        parts = []
        if m.get("sell"):
            parts.append("S %s" % core.fmt_coin(m["sell"]))
        if m.get("buy"):
            parts.append("A %s" % core.fmt_coin(m["buy"]))
        return " · ".join(parts) + (" (%s)" % m["var"] if m.get("var") else "")

    def _items_market_text(self, info):
        srv = (self.cfg.get("market_server") or "").strip()
        if not self.cfg.get("market_enabled") or not srv:
            return "Pazar fiyatı kapalı (Ayarlar → Karakter durumu → Pazar sunucusu)"
        if getattr(self, "market", None) is not None and self.market.busy:
            return "Pazar (%s): çekiliyor…" % srv
        t = info.get("_t")
        n = len(info.get("_esya") or {})
        if not t:
            return "Pazar (%s): henüz çekilmedi" % srv
        mode = {"satis": "satış", "alis": "alış", "orta": "orta"}.get(self.cfg.get("market_item_mode", "satis"), "satış")
        return ("Pazar (%s) · son çekim %s · %d değerli eşya · drop değeri: %s · S = en düşük satış, A = en yüksek alış"
                % (srv, datetime.datetime.fromtimestamp(t).strftime("%d.%m %H:%M"), n, mode))

    def _items_market_fetch(self):
        """4.8: 'Pazardan şimdi çek' — 6 saati beklemeden."""
        if not self.cfg.get("market_enabled") or not (self.cfg.get("market_server") or "").strip():
            messagebox.showinfo("KO Takip", "Pazar fiyatı kapalı ya da sunucu yazılmadı (Ayarlar → Karakter durumu).")
            return
        self._market_force = True
        self._market_tick()
        self.lbl_items_market.config(text=self._items_market_text({}))

    def _items_set_earn(self, on):
        """4.8: seçili eşyaları kazanca dahil et / etme (hemen kaydedilir, süren takibe de uygulanır)."""
        sel = [n for n in self.items_tree.selection() if n in self.itemdb.items]
        if not sel:
            messagebox.showinfo("KO Takip", "Önce listeden eşya seç (Ctrl / Shift ile birden çok).")
            return
        for n in sel:
            self.itemdb.set_noearn(n, not on)
        self._items_changed()
        keep = [n for n in sel if self.items_tree.exists(n)]
        if keep:
            self.items_tree.selection_set(keep)
            self.items_tree.see(keep[0])
        self.lbl_items_sel.config(text="%d eşya kazanca %s" % (len(sel), "dahil edildi" if on else "dahil değil"))

    def _item_selected(self, _e=None):
        sel = self.items_tree.selection()
        if not sel:
            return
        n = sel[0]
        v = self.itemdb.items.get(n)
        if not v:
            return
        self._item_sel = n
        self.var_iname.set(n)
        self.var_iprice.set(str(v["price"]) if v["price"] else "")
        self.var_ikind.set("valuable" if v["valuable"] else ("junk" if v.get("junk") else "normal"))
        self.var_iearn.set("haric" if v.get("noearn") else "dahil")
        lv = self.itemdb.levels(n)                                           # 4.8: + seviyesi
        self.var_ilv.set(itemdb.levels_text(lv))
        self.var_ibg.set(str(self.itemdb.base_grade(n)))
        es = (self.market.info().get("_esya") or {}) if getattr(self, "market", None) else {}
        m = es.get(n.lower())
        if m:
            t = datetime.datetime.fromtimestamp(m["t"]).strftime("%d.%m %H:%M") if m.get("t") else ""
            txt = "Pazar: %s · %s" % (self._market_cell(m), t)
        else:
            txt = "Pazar: — (yalnız ★ Değerli eşyalar pazardan çekilir)" if not v["valuable"] else "Pazar: henüz çekilmedi"
        for k in lv:                                                         # seviyelerin pazar fiyatı
            ml = es.get(("%s (+%d)" % (n, k)).lower())
            if ml:
                txt += "\n+%d: %s" % (k, self._market_cell(ml))
        self.lbl_imarket.config(text=txt)
        if len(sel) > 1:
            self.lbl_items_sel.config(text="%d eşya seçili" % len(sel))

    def _item_clear(self):
        self._item_sel = None
        self.items_tree.selection_remove(self.items_tree.selection())
        self.var_iname.set("")
        self.var_iprice.set("")
        self.var_ikind.set("normal")
        self.var_iearn.set("dahil")
        self.var_ilv.set("")
        self.var_ibg.set("1")
        self.lbl_imarket.config(text="")

    def _items_changed(self):
        try:
            self.itemdb.save()
        except Exception:
            log_error("eşya kaydı", traceback.format_exc())
            messagebox.showerror("KO Takip", "Eşya listesi kaydedilemedi.")
        if self.worker:
            self.worker.tracker.update_itemdb(self.itemdb.copy())
        self._fill_items()
        self.last_version = -1
        if self.worker:
            self._refresh(self.worker.tracker.snapshot(), force=True)
        self._drop_selected()

    def _item_save(self):
        name = self.var_iname.get().strip()
        if not name:
            messagebox.showinfo("KO Takip", "Eşya adını yaz.")
            return
        try:
            price = itemdb.parse_price(self.var_iprice.get())
        except ValueError as e:
            messagebox.showerror("KO Takip", str(e))
            return
        try:
            name = self._item_write(name, price, self.var_ikind.get(), old=self._item_sel,
                                    noearn=self.var_iearn.get() == "haric", levels_text=self.var_ilv.get(),
                                    bg=0 if self.var_ibg.get() == "0" else 1)
        except ValueError as e:
            messagebox.showerror("KO Takip", str(e))
            return
        self._item_sel = name
        if self.items_tree.exists(name):
            self.items_tree.selection_set(name)
            self.items_tree.see(name)

    def _item_write(self, name, price, kind, old=None, noearn=None, levels_text=None, bg=None):
        """Eşyayı listeye yazar (Eşyalar formu ve web arayüzü aynı yoldan). price: coin ya da '1.5m' gibi metin;
        levels_text: '5=27m, 7=120m' (None: seviye fiyatlarına dokunma); bg: düşen seviye 0 / 1 (None: dokunma).
        Okunamayan fiyat / boş ad ValueError. Dönüş: eşyanın (boşlukları toparlanmış) adı."""
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("Eşya adını yaz.")
        if isinstance(price, str):
            price = itemdb.parse_price(price)
        levels = itemdb.parse_levels(levels_text) if levels_text is not None else None
        old = old if old in self.itemdb.items else None
        if kind not in ("normal", "valuable", "junk"):
            kind = "normal"
        name = self.itemdb.set(name, price, kind == "valuable", old_name=old, junk=kind == "junk", noearn=noearn)
        if old and old != name and self.worker:
            self.worker.tracker.rename_item(old, name)       # 4.8: süren takipteki sayım da yeni ada geçer
        if bg in (0, 1, "0", "1"):
            self.itemdb.set_base_grade(name, int(bg))
        if levels is not None:
            had = set(self.itemdb.levels(name))
            self.itemdb.set_levels(name, levels)
            if kind == "valuable" and set(self.itemdb.levels(name)) - had:
                self._market_force = True                    # yeni seviyenin fiyatı pazardan sorulsun
        self._items_changed()
        return name

    def _item_delete(self):
        n = self._item_sel
        if not n or n not in self.itemdb.items:
            return
        if messagebox.askyesno("KO Takip", "'%s' listeden silinsin mi?" % n):
            self.itemdb.delete(n)
            self._items_changed()
            self._item_clear()

    def _unk_selected(self):
        sel = self.unk_list.curselection()
        return self.unk_list.get(sel[0]).strip() if sel else None

    def _unk_as_new(self):
        u = self._unk_selected()
        if not u:
            messagebox.showinfo("KO Takip", "Önce alttaki listeden bir ad seç.")
            return
        self._item_clear()
        self.var_iname.set(u)
        messagebox.showinfo("KO Takip", "Adı düzeltip (gerekirse) fiyatını yaz ve 'Kaydet'e bas.")

    def _unk_link(self):
        u = self._unk_selected()
        target = self._item_sel
        if not u or not target:
            messagebox.showinfo("KO Takip", "Alttan tanınmayan adı, üstteki listeden de doğru eşyayı seç.")
            return
        self.itemdb.add_alias(target, u)
        self._items_changed()
        messagebox.showinfo("KO Takip", "'%s' artık '%s' olarak sayılacak." % (u, target))
