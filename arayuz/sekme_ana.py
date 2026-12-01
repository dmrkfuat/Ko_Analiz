# -*- coding: utf-8 -*-
"""Ana ekran: durum kartları (bağlantı, karakter, parti, coin ...), uyarı şeridi, canlı olaylar, coin akışı ve
grafikler."""
import collections, datetime, os, time

import tkinter as tk
from tkinter import messagebox, ttk

import core
import itemdb
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, DIM, GOOD, BAD, WARN, GOLD, GREEN, AMBER, BLUE, PURPLE, MAX_EVENTS, \
    EVENT_COLORS
from ortam import SHOT_DIR, open_path


class AnaEkranSekmesi(object):
    """App'in ana ekran metotları (_refresh her yenilemede kartları günceller)."""

    # --- 4.8: Ana ekran — durum kartları (2/3) + canlı olay akışı (1/3)
    # (öznitelik, başlık, satır, sütun, kaç satır) · kartlar küçük ve sabit yükseklikte, üstten dizilir
    # (öznitelik, başlık, satır, sütun, satır sayısı, kartın kendi rengi — 4.8)
    HOME_CARDS = [("chip_dc", "Bağlantı", 0, 0, 1, ui.CYAN), ("chip_dead", "Karakter", 0, 1, 1, ui.RED),
                  ("chip_party", "Parti", 1, 0, 1, ui.BLUE), ("chip_genie", "Genie", 1, 1, 1, ui.PURPLE),
                  ("chip_value", "Tahmini kazanç", 2, 0, 1, ui.GREEN), ("chip_rate", "Tahmini / saat", 2, 1, 1, ui.GREEN),
                  ("chip_coin", "Coin · altın net", 3, 0, 1, ui.GOLD), ("chip_kill", "Kesilen mob", 3, 1, 1, ui.AMBER),
                  ("chip_inv", "Envanter", 4, 0, 1, ui.CYAN), ("chip_weight", "Ağırlık", 4, 1, 1, ui.AMBER),
                  ("chip_self", "Canın · mana", 5, 0, 1, "#f472b6"), ("chip_pot", "Potlar", 5, 1, 2, ui.PURPLE),
                  ("chip_last", "Son drop", 6, 0, 1, ui.GOLD)]

    def _build_home(self):
        f = self._tab("Ana ekran")
        body = tk.Frame(f, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(10, 12))
        self._build_resume_card(f, body)                                # 4.8: yarım kalan takip (yalnız varken)
        body.grid_columnconfigure(0, weight=2, uniform="home")
        body.grid_columnconfigure(1, weight=1, uniform="home")
        body.grid_rowconfigure(0, weight=1)
        grid = tk.Frame(body, bg=BG)
        grid.grid(row=0, column=0, sticky="new", padx=(0, 10))
        for c in range(2):
            grid.grid_columnconfigure(c, weight=1, uniform="hc")
        for attr, title, r, col, rs, acc in self.HOME_CARDS:
            w = (ui.ListCard if attr == "chip_pot" else ui.StatCard)(grid, title, acc)
            w.grid(row=r, column=col, rowspan=rs, sticky="nsew", padx=(0 if col == 0 else 6, 0), pady=(0 if r == 0 else 6, 0))
            setattr(self, attr, w)
        self._build_loot(grid, len(self.HOME_CARDS))
        self._build_itemq(grid, len(self.HOME_CARDS) + 1)               # 4.8: yeni / fiyatsız eşya sorusu
        ev = ui.Card(body, "Canlı olaylar", subtitle="en yeni üstte · çift tık: ekran görüntüsü", accent=AMBER, pad=10)
        ev.grid(row=0, column=1, sticky="nsew")
        eb = tk.Frame(ev.body, bg=PANEL)
        eb.pack(side="bottom", fill="x", pady=(6, 0))
        ui.Btn(eb, "Görüntüler klasörü", lambda: (os.makedirs(SHOT_DIR, exist_ok=True), open_path(SHOT_DIR))).pack(side="right")
        ef = tk.Frame(ev.body, bg=PANEL)
        ef.pack(fill="both", expand=True)
        self.events_live = tk.Listbox(ef, bg=PANEL, fg=FG, relief="flat", font=("Consolas", 9), height=6,
                                      selectbackground="#1f3b63", activestyle="none", highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(ef, orient="vertical", command=self.events_live.yview)
        self.events_live.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.events_live.pack(side="left", fill="both", expand=True)
        self.events_live.bind("<Double-Button-1>", self._open_event_shot)
        self.events = self.events_live         # 4.8: Olaylar sekmesi kalktı; tek olay listesi burası

    def spot_bench(self, s):
        """4.8 (birleştirme): bu oturumun saatlik kazancı, aynı spotun geçmiş ortalamasına göre:
        {"avg": geçmiş ort. / saat, "n": oturum sayısı, "pct": fark yüzdesi | None (ilk 10 dk)} ya da None (spot adı
        yok / o spotta 10 dk'dan uzun geçmiş oturum yok). Arayüz saniyede bir sorar: ortalama, geçmiş değişince
        yeniden hesaplanır."""
        spot = (self.cfg.get("spot") or "").strip()
        hist = self.__dict__.get("history")            # (pencere kurulmadan çağrılırsa geçmiş yoktur)
        if not spot or not s or hist is None:
            return None
        key = (spot.casefold(), len(hist.sessions))
        if (self.__dict__.get("_bench_c") or (None, None))[0] != key:
            self._bench_c = (key, hist.spot_avg(spot))
        avg, n = self._bench_c[1]
        if not n or avg <= 0:
            return None
        sec = s.get("active_sec") or 0
        if sec < 600:
            return {"avg": int(avg), "n": n, "pct": None}
        return {"avg": int(avg), "n": n, "pct": int(round((s["value_me"] * 3600.0 / sec / avg - 1) * 100))}

    def _render_valuable(self, s, force=False):
        if not hasattr(self, "lbl_valuable") or (not force and time.time() - self._valuable_t < 2.0):
            return
        self._valuable_t = time.time()
        txt = "\n".join(self._valuable_lines(s))
        if self.lbl_valuable.cget("text") != txt:
            self.lbl_valuable.config(text=txt)

    def _open_event_shot(self, _e=None):
        """Seçili olayın ekran görüntüsünü açar. Listede görünen saat, olayın oluştuğu saatten 1-2 sn
        sonra olabilir; bu yüzden aynı metinli ve saati ±10 sn içindeki en yakın olay aranır."""
        lb = _e.widget if _e is not None and isinstance(getattr(_e, "widget", None), tk.Listbox) else self.events
        sel = lb.curselection()
        if not sel:
            return
        line = lb.get(sel[0])
        t, _, text = line.partition("  ")
        text = text.strip()

        def secs(hms):
            try:
                h, m, x = (int(v) for v in hms.split(":"))
                return h * 3600 + m * 60 + x
            except ValueError:
                return None

        def near(a, b):
            if a is None or b is None:
                return 99999
            d = abs(a - b)
            return min(d, 86400 - d)

        ts = secs(t)
        evs = self.worker.tracker.snapshot()["events"] if self.worker else (self.last_snap or {}).get("events", [])
        best = None
        for e in evs:
            if len(e) > 4 and e[4] and e[2].strip() == text and near(secs(e[0]), ts) <= 10:
                if best is None or near(secs(e[0]), ts) < near(secs(best[0]), ts):
                    best = e
        if best and os.path.exists(best[4]):
            open_path(best[4])
            return
        # yedek: Görüntüler klasöründe saati yakın bir dosya (ör. 20261118_175743_degerli.jpg)
        try:
            files = sorted(f for f in os.listdir(SHOT_DIR) if f.lower().endswith(".jpg"))
        except OSError:
            files = []
        today = datetime.datetime.now().strftime("%Y%m%d")
        cand = []
        for f in files:
            p = f.split("_")
            if len(p) >= 2 and p[0] == today and len(p[1]) == 6:
                d = near(secs("%s:%s:%s" % (p[1][:2], p[1][2:4], p[1][4:6])), ts)
                if d <= 10:
                    cand.append((d, f))
        if cand:
            open_path(os.path.join(SHOT_DIR, min(cand)[1]))
            return
        messagebox.showinfo("KO Takip", "Bu olayın ekran görüntüsü yok.\n\nGörüntüler klasörü: %s" % SHOT_DIR)

    def _refresh(self, s, force=False):
        self.last_snap = s
        d = s["dbg"]
        self._sync_spot()
        overlap = self._overlap_region() if d.get("source") == "ekran" else None
        if self.worker:
            self._running_banner(d.get("source"), d.get("warn"))
        parts = []
        w = self.worker
        if w and w.is_alive() and time.time() - w.last_tick > 20:
            parts.append("⚠ Takip 20 sn'dir yeni kare işleyemedi (OCR takılmış olabilir)")
        if overlap:
            parts.append("⚠ Bu pencere '%s' bölgesini kapatıyor, kenara çek" % overlap)
        parts.append("kaynak %s · tur %d · %d ms · log %d satır (%d mavi) · okunan %d · hizalanamayan %d · parti %d · hata %d" % (
            d.get("source", "-"), d["ticks"], d["ms"], d["rows"], d["blue"], d["ocr"], d["align_fail"], d["board"], d["errors"]))
        if d["last"]:
            parts.append("son: %s" % d["last"])
        if core.LAST_ERR[0]:
            parts.append("OCR hatası: %s" % core.LAST_ERR[0])
        warn = parts[0].startswith("⚠")
        self.lbl_dbg.config(text="  ·  ".join(parts), fg=WARN if warn else MUTED)
        self.foot_dot.config(fg=(WARN if warn else GREEN) if self.worker else DIM)

        st = s["state"]
        if s.get("paused"):
            self._pill("❚❚ DURAKLATILDI", AMBER, "#2a2112")
        elif self.worker and s["active"]:
            self._pill("● UYARI", "white", ui.RED_D)
        elif self.worker:
            self._pill("● ÇALIŞIYOR", GREEN, "#10281d")
        if st.get("game"):
            self.chip_dc.set("OYUN KAPALI", BAD)
        elif st.get("frozen"):                                   # 4.8 (birleştirme)
            self.chip_dc.set("OYUN DONDU", BAD)
        else:
            self.chip_dc.set("KOPTU" if st["dc"] else "Bağlı", BAD if st["dc"] else GOOD)
        self.chip_dead.set(("ÖLDÜ" if st["dead"] else "Hayatta") if s["main"] == "Karakter" else
                           ("%s · ÖLDÜ" % s["main"] if st["dead"] else s["main"]), BAD if st["dead"] else GOOD)
        g = s.get("my_genie")
        if not self.cfg.get("genie_enabled"):
            self.chip_genie.set("izlenmiyor", MUTED)
        elif not g or g["running"] is None:
            self.chip_genie.set("bilinmiyor", MUTED)
        elif g["running"]:
            self.chip_genie.set("Açık", GOOD)
        else:
            mins = int((time.time() - (g["stopped"] or time.time())) // 60)
            self.chip_genie.set("KAPALI (%d dk)" % mins, BAD if g["alarmed"] else WARN)
        pn = s.get("party_names") or []
        tk_ = s.get("takilan") or {}                               # 4.8: takılan üye
        who = " · ".join([s["main"]] + ["%s ⚠" % n if n in tk_ else n for n in pn]) if pn else ""          # 4.8: partideki oyuncular
        if tk_:
            who += "  —  ⚠ takılmış olabilir: " + ", ".join("%s (%d dk drop yok)" % (n, m) for n, m in tk_.items())
        if s.get("solo") and s["party_now"] is not None:
            self.chip_party.set("Solo", MUTED, sub="")
        elif s["party_now"] is None:
            self.chip_party.set("okunuyor…", FG, sub=who)
        else:
            ref = "/%d" % s["ref"] if s["ref"] else ""
            src = " (panelden)" if s.get("party_src") == "panel" else ""        # 4.8: tablo kapalı, panelden sayılıyor
            self.chip_party.set("%d%s üye%s" % (s["party_now"], ref, src), WARN if st["party_low"] or tk_ else GOOD,
                                sub=who)
        net = s.get("gold_net")
        self.chip_coin.set(core.fmt_coin(s["coins"]) + (" · %s%s" % ("+" if net >= 0 else "−", core.fmt_coin(abs(net)))
                                                        if net is not None else ""), GOLD,
                           sub=("başlangıç %s" % core.fmt_int(s["gold_start"])) if s.get("gold_start") is not None
                           else ("başlangıç: envanteri aç" if self.worker else ""))
        act = max(1, s.get("active_sec", 0))
        rate = s["value_me"] * 3600.0 / act if act >= 120 else 0
        # 4.8 (birleştirme): saatlik hızın TL karşılığı ve oturum hedefi (girildiyse) kartın alt satırında
        bn = self.spot_bench(s) if rate else None                  # 4.8 (birleştirme): spot ortalamasına göre
        rsub = " · ".join(x for x in (core.tl_text(s.get("tl_rate"), rate, "≈ ") + " / sa" if rate and s.get("tl_rate") else "",
                                      core.goal_text(s),
                                      "spot ort. %+d%%" % bn["pct"] if bn and bn["pct"] is not None else "") if x)
        self.chip_rate.set("~%s / sa" % core.fmt_coin(rate) if rate else "—", GREEN if rate else MUTED,
                           sub=rsub if (rsub or self.chip_rate.sub is not None) else None)
        inv = s.get("inv") or {}
        if not self.cfg.get("inv_enabled"):
            self.chip_inv.set("izlenmiyor", MUTED)
        elif not inv.get("seen"):
            self.chip_inv.set("okunuyor…", FG)
        elif not inv.get("visible"):
            self.chip_inv.set("görünmüyor", WARN)
        else:
            free = inv["total"] - inv["used"]
            col = BAD if st.get("inv") else (WARN if free <= int(self.cfg.get("inv_free", 0)) + 2 else GOOD)
            ie = s.get("inv_eta")
            self.chip_inv.set("%d / %d dolu" % (inv["used"], inv["total"]), col,
                              sub="~%s içinde dolar" % core.fmt_eta(ie[1]) if ie and ie[1] > 0 else "")
        self._refresh_extra(s, st)
        self._coin_feed(s)
        if force or s["version"] != self.last_version:
            self.last_version = s["version"]
            self._fill_tree(s)
            self._fill_unknown(s)
            self._summary(s)
            self._draw_charts(s)
        elif time.time() - self._retext_t > 20:             # 4.8: kapalı satırlardaki 'son: …, N dk önce' güncel kalsın
            self._retext_nodes()
        self._mini_render(s)                                # 4.8
        self._render_valuable(s)                            # 4.8: değerli eşyalar · canlı
        self._render_loot(s)                                # 4.8: ortak loot sorusu / durumu
        self._render_itemq(s)                               # 4.8: yeni / fiyatsız eşya sorusu
        if self.tray and self.worker and self.started_at:
            self.tray.set_title("KO Takip — %s · %s" % (core._hms(s.get("active_sec", 0)),
                                                         "duraklatıldı" if s.get("paused") else (", ".join(s["active"]) or "sorun yok")))

    # ------------------------------------------------- 4.8: ortak loot kartı (soru / aç-kapat)
    # ---- 4.8: yarım kalan takip kartı (program takip sürerken kapanmışsa açılışta; bkz. oturum._resume_boot)
    def _build_resume_card(self, parent, before):
        f = tk.Frame(parent, bg=PANEL)
        self.rs_frame, self._rs_before, self._rs_on = f, before, False
        tk.Frame(f, bg=AMBER, width=3).pack(side="left", fill="y")
        inner = tk.Frame(f, bg=PANEL)
        inner.pack(side="left", fill="both", expand=True, padx=(9, 7), pady=6)
        top = tk.Frame(inner, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=ui.upper("Yarım kalan takip"), bg=PANEL, fg=ui.mix(AMBER, MUTED, 0.35),
                 font=ui.font(8, "bold")).pack(side="left")
        bar = tk.Frame(top, bg=PANEL)
        bar.pack(side="right")
        self.btn_rs_go = ui.Btn(bar, "▶ Kaldığı yerden devam", self._resume_continue, kind="green")
        self.btn_rs_go.pack(side="left")
        self.btn_rs_end = ui.Btn(bar, "Raporla ve bitir", self._resume_finish)
        self.btn_rs_end.pack(side="left", padx=(6, 0))
        self.lbl_rs = tk.Label(inner, text="", bg=PANEL, fg=AMBER, font=ui.font(11, "bold"), anchor="w", justify="left")
        self.lbl_rs.pack(fill="x")
        self.lbl_rs_sub = tk.Label(inner, text="", bg=PANEL, fg=MUTED, font=ui.font(9), anchor="w", justify="left")
        self.lbl_rs_sub.pack(fill="x")
        inner.bind("<Configure>", lambda e: self.lbl_rs_sub.config(wraplength=max(160, e.width - 4)))

    def _resume_card_show(self, d):
        """d: devam kaydı (kart görünür) ya da None (kart gizlenir)."""
        f = getattr(self, "rs_frame", None)
        if f is None:
            return
        if not d:
            self._rs_data = None                         # 4.8: web arayüzündeki kart da kalkar
            if self._rs_on:
                f.pack_forget()
                self._rs_on = False
            return
        head, why = self._resume_brief(d)
        self._rs_data = {"baslik": head, "neden": why}
        self.lbl_rs.config(text=head)
        self.lbl_rs_sub.config(text="%s. Devam edersen kapalı kalınan süre duraklama sayılır; 'Raporla ve bitir' son "
                                    "kayda kadar olanı rapora ve geçmişe yazar." % why)
        if not self._rs_on:
            f.pack(fill="x", padx=16, pady=(10, 0), before=self._rs_before)
            self._rs_on = True

    def _build_loot(self, grid, row):
        """Kartların altında, iki sütun boyunca: partideyken 'ortak loot mu?' sorusu, açıkken kişiler ve payın."""
        lc = tk.Frame(grid, bg=PANEL)
        lc.grid(row=row, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        self.loot_stripe = tk.Frame(lc, bg=ui.mix(GOLD, PANEL, 0.55), width=3)
        self.loot_stripe.pack(side="left", fill="y")
        inner = tk.Frame(lc, bg=PANEL)
        inner.pack(side="left", fill="both", expand=True, padx=(9, 7), pady=5)
        top = tk.Frame(inner, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=ui.upper("Ortak loot"), bg=PANEL, fg=ui.mix(GOLD, MUTED, 0.35),
                 font=ui.font(8, "bold")).pack(side="left")
        bar = tk.Frame(top, bg=PANEL)
        bar.pack(side="right")
        self.btn_loot_yes = ui.Btn(bar, "Evet, ortak", lambda: self._loot_set(True, True), kind="green")
        self.btn_loot_no = ui.Btn(bar, "Hayır", lambda: self._loot_set(False, True))
        self.btn_loot_tog = ui.Btn(bar, "Kapat", self._loot_toggle)
        self.lbl_loot = tk.Label(inner, text="—", bg=PANEL, fg=MUTED, font=ui.font(11, "bold"), anchor="w",
                                 justify="left")
        self.lbl_loot.pack(fill="x")
        self.lbl_loot_sub = tk.Label(inner, text="", bg=PANEL, fg=MUTED, font=ui.font(9), anchor="w", justify="left")
        self.lbl_loot_sub.pack(fill="x")
        inner.bind("<Configure>", lambda e: self.lbl_loot_sub.config(wraplength=max(160, e.width - 4)))
        self._loot_view = None
        self._loot_asked = None

    # ---- 4.8: eşya sorusu: listede olmayan eşya düştü (değerli mi?) / değerli drop'un fiyatı yok (fiyat?)
    def _build_itemq(self, grid, row):
        f = tk.Frame(grid, bg=PANEL)
        f.grid(row=row, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        f.grid_remove()                                   # yalnız soru varken görünür
        self.iq_frame = f
        tk.Frame(f, bg=GOLD, width=3).pack(side="left", fill="y")
        inner = tk.Frame(f, bg=PANEL)
        inner.pack(side="left", fill="both", expand=True, padx=(9, 7), pady=5)
        top = tk.Frame(inner, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=ui.upper("Eşya sorusu"), bg=PANEL, fg=ui.mix(GOLD, MUTED, 0.35),
                 font=ui.font(8, "bold")).pack(side="left")
        bar = tk.Frame(top, bg=PANEL)
        bar.pack(side="right")
        self.iq_price = tk.StringVar()
        self.iq_entry = tk.Entry(bar, textvariable=self.iq_price, width=9, bg=ui.PANEL2, fg=FG, insertbackground=FG,
                                 relief="flat", font=ui.font(10))
        self.iq_entry.bind("<Return>", lambda e: self._iq_click("price" if self._iq_cur and self._iq_cur[0] == "price"
                                                                 else "valuable"))
        self.iq_btns = {"valuable": ui.Btn(bar, "★ Değerli", lambda: self._iq_click("valuable"), kind="green"),
                        "normal": ui.Btn(bar, "Normal", lambda: self._iq_click("normal")),
                        "junk": ui.Btn(bar, "Değersiz", lambda: self._iq_click("junk")),
                        "price": ui.Btn(bar, "Kaydet", lambda: self._iq_click("price"), kind="green"),
                        "later": ui.Btn(bar, "Sonra", lambda: self._iq_click("later"))}
        self.lbl_iq = tk.Label(inner, text="", bg=PANEL, fg=GOLD, font=ui.font(11, "bold"), anchor="w", justify="left")
        self.lbl_iq.pack(fill="x")
        self.lbl_iq_sub = tk.Label(inner, text="", bg=PANEL, fg=MUTED, font=ui.font(9), anchor="w", justify="left")
        self.lbl_iq_sub.pack(fill="x")
        inner.bind("<Configure>", lambda e: self.lbl_iq_sub.config(wraplength=max(160, e.width - 4)))
        self._iq_view, self._iq_cur = None, None

    def _render_itemq(self, s):
        qs = (s.get("esya_soru") or []) if self.worker else []
        if not qs:
            if self._iq_view is not None:
                self.iq_frame.grid_remove()
                self._iq_view, self._iq_cur = None, None
            return
        q = qs[0]
        if self._iq_cur != (q["kind"], q["name"]):
            self._iq_cur = (q["kind"], q["name"])
            self.iq_price.set("")
        more = "   (+%d soru daha)" % (len(qs) - 1) if len(qs) > 1 else ""
        who = (" · " + q["who"]) if q.get("who") else ""
        if q["kind"] == "new":
            text = "🆕 %s — listede yok%s%s" % (q["name"], who, more)
            sub = ("Değerli mi? Fiyatını biliyorsan kutuya yaz (ör. 5m; boş da olur) · Telegram: /degerli %s 5m · "
                   "/normal · /degersiz" % q["name"])
            keys = ("valuable", "normal", "junk", "later")
        else:
            text = "💎 %s — fiyatı yok%s%s" % (q["name"], who, more)
            sub = "Fiyatı yaz (ör. 5m): ortak loot payı ve kazanç bununla hesaplanır · Telegram: /fiyat %s 5m" % q["name"]
            keys = ("price", "later")
        self.lbl_iq.config(text=text)
        self.lbl_iq_sub.config(text=sub)
        if self._iq_view != keys:
            self._iq_view = keys
            for b in self.iq_btns.values():
                b.pack_forget()
            self.iq_entry.pack_forget()
            self.iq_entry.pack(side="left", padx=(0, 2))
            for k in keys:
                self.iq_btns[k].pack(side="left", padx=(6, 0))
            self.iq_frame.grid()

    def _iq_click(self, kind):
        if not self._iq_cur:
            return
        name, price, t = self._iq_cur[1], None, self.iq_price.get().strip()
        if t and kind not in ("later", "junk"):
            try:
                price = itemdb.parse_price(t)
            except ValueError as e:
                messagebox.showerror("KO Takip", str(e))
                return
        if kind == "price" and not price:
            messagebox.showinfo("KO Takip", "Fiyatı yaz (ör. 5m).")
            return
        self._item_answer(name, kind, price)

    def _item_answer(self, name, kind, price=None):
        """Eşya sorusunun cevabı (ana ekran / Telegram): 'valuable' | 'normal' | 'junk' | 'price' | 'later'.
        Eşya listeye yazılır (takipteki tanınmayan sayımı ve drop kaydı da bu ada geçer), soru kalkar."""
        msg = None
        if kind != "later":
            v = self.itemdb.items.get(name) or {}
            p = price if price is not None else v.get("price", 0)
            if kind == "price":
                self.itemdb.set(name, p, v.get("valuable", True) if v else True, junk=False)
            else:
                self.itemdb.set(name, 0 if kind == "junk" else p, kind == "valuable", junk=kind == "junk")
            self._items_changed()
            msg = "'%s' %s%s" % (name, {"valuable": "değerli olarak listeye eklendi", "normal": "listeye eklendi",
                                        "junk": "değersiz olarak işaretlendi", "price": "fiyatı yazıldı"}[kind],
                                 (" · tanesi %s" % core.fmt_coin(p)) if p and kind != "junk" else "")
            self.add_event(msg, "info")
        w = self.worker
        if w:
            w.tracker.answer_item_q(name)
        self.last_version = -1
        return msg

    def _loot_set(self, on, whole):
        w = self.worker
        if w:
            w.tracker.set_loot(on, whole=whole)
            self.last_version = -1

    def _loot_toggle(self):
        w = self.worker
        if w:
            self._loot_set(not w.tracker.loot_on_at(time.time()), False)

    def _render_loot(self, s):
        lo = s.get("loot") or {}
        o = s.get("ortak") or {}
        sen = lo.get("sen")
        kis = lo.get("kisiler") or []
        names = ", ".join("%s (sen)" % k if k == sen else k for k in kis)
        where = (" · " + lo["slot"]) if lo.get("slot") else ""
        ozet = ""
        if o.get("n"):                                      # bu takipte pay edilenler (kapatılsa da görünür)
            me = (o.get("kisiler") or {}).get(sen) or {}
            net = me.get("net", 0)
            ozet = "  ·  ortak drop %d · payın %s%s" % (
                o["n"], core.fmt_coin(me.get("pay", 0)),
                " · alacak %s" % core.fmt_coin(net) if net > 0 else (" · borç %s" % core.fmt_coin(-net) if net < 0 else ""))
        btns = []
        if not self.worker:
            text, sub, col = "Takip yok", "takip sürerken partideysen ana ekranda sorulur", MUTED
        elif lo.get("ask"):
            text = "🤝 Partide ortak loot mu kasıyorsunuz?%s" % where
            sub = ("Evet dersen bu slotta düşen değerli eşyalar o an partideki kişilere eşit pay edilir (slotun "
                   "başından beri düşenler dahil) · partide %d kişi: %s" % (len(kis), names))
            col, btns = GOLD, [self.btn_loot_yes, self.btn_loot_no]
            if self._loot_asked != (lo.get("slot"), lo.get("since")):        # yeni soru: canlı olaylara bir kez
                self._loot_asked = (lo.get("slot"), lo.get("since"))
                self.add_event("🤝 Ortak loot mu kasıyorsunuz?%s — ana ekrandan cevapla (Telegram: /ortak evet · "
                               "/ortak hayır)" % where, "valuable")
        elif lo.get("on"):
            text = "AÇIK · %d kişiye eşit pay%s" % (len(kis), where)
            sub = names + ozet
            col, btns = GREEN, [self.btn_loot_tog]
            self.btn_loot_tog.config(text="Kapat")
        elif lo.get("karar"):
            text, sub, col = "KAPALI · herkes kendi aldığını alır%s" % where, names + ozet, MUTED
            if lo.get("party"):
                btns = [self.btn_loot_tog]
                self.btn_loot_tog.config(text="Aç")
        elif lo.get("party"):
            text, sub, col = "Karar yok%s" % where, names, MUTED
            btns = [self.btn_loot_tog]
            self.btn_loot_tog.config(text="Aç")
        else:
            text, sub, col = "Parti yok", "partideyken yeni slotta sorulur", MUTED
        self.lbl_loot.config(text=text, fg=col if col != MUTED else FG)
        self.lbl_loot_sub.config(text=sub)
        self.loot_stripe.config(bg=col if col != MUTED else ui.mix(GOLD, PANEL, 0.55))
        view = tuple(id(b) for b in btns)
        if view != self._loot_view:                         # düğmeler yalnız durum değişince yeniden dizilir
            self._loot_view = view
            for b in (self.btn_loot_yes, self.btn_loot_no, self.btn_loot_tog):
                b.pack_forget()
            for b in btns:
                b.pack(side="left", padx=(6, 0))

    def _refill_live(self, tr):
        """4.8: takibe devamda ana ekrandaki canlı olay akışını geri yüklenen takipten doldurur (drop'lar, coin
        satırları, olaylar; saat sırasıyla, en yeni üstte). Eski sürümün kaydından kurulan bölümde zamanlar saat
        içinde yaklaşık: saniyesiz ve '~' ile yazılır; o bölümün coin satırları (miktarlar ortalama) yazılmaz."""
        lb = getattr(self, "events_live", None)
        if lb is None:
            return
        with tr.lock:
            drops, coins, events = list(tr.drop_log), list(tr.coin_log), [list(e) for e in tr.events]
            approx, started = float(getattr(tr, "approx_until", 0) or 0), tr.started
        rows = [(t, "%s: %s" % (who, label), "drop") for t, who, label in drops]
        rows += [(t, "Picked up %d Coins" % c, "coin") for t, c in coins if t > approx]
        day = datetime.date.fromtimestamp(started)            # olaylarda yalnız saat var: gece yarısı geçilince gün +1
        prev = None
        for e in events:
            try:
                tm = datetime.datetime.strptime(str(e[0]), "%H:%M:%S").time()
            except ValueError:
                continue
            t = datetime.datetime.combine(day, tm).timestamp()
            if prev is not None and t < prev - 3600:
                day += datetime.timedelta(days=1)
                t = datetime.datetime.combine(day, tm).timestamp()
            prev = t
            kind = {"alarm": "alarm", "valuable": "valuable"}.get(e[3] if len(e) > 3 else "", "info")
            rows.append((t, e[2] if len(e) > 2 else "", kind))
        rows.sort(key=lambda r: r[0])
        rows = rows[-MAX_EVENTS:]
        for t, text, kind in reversed(rows):                  # güncellemeden sonraki olayların altına, yeniden eskiye
            ts = datetime.datetime.fromtimestamp(t)
            lb.insert("end", "%s  %s" % ("~" + ts.strftime("%H:%M") + "  " if t <= approx else ts.strftime("%H:%M:%S"),
                                         text))
            lb.itemconfig("end", fg="#d6b45c" if kind == "coin" else EVENT_COLORS.get(kind, FG))
        if lb.size() > MAX_EVENTS:
            lb.delete(MAX_EVENTS, "end")
        if coins:
            self._coin_feed_t = max(getattr(self, "_coin_feed_t", 0) or 0, coins[-1][0])   # coin akışı yinelemesin

    def _coin_feed(self, s):
        """4.8: Ana ekrandaki canlı olaylara 'Picked up X Coins' satırları."""
        lb = getattr(self, "events_live", None)
        cr = s.get("coin_recent") or []
        last = getattr(self, "_coin_feed_t", 0)
        new = [(t, c) for t, c in cr if t > last]
        if lb is None or not new:
            return
        for t, c in new:
            lb.insert(0, "%s  Picked up %d Coins" % (datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S"), c))
            lb.itemconfig(0, fg="#d6b45c")
        self._coin_feed_t = new[-1][0]
        if lb.size() > MAX_EVENTS:
            lb.delete(MAX_EVENTS, "end")

    def _refresh_extra(self, s, st):
        """4.2: mob, kendi can/mana, ağırlık, pot kartları."""
        act = max(1, s.get("active_sec", 0))
        k = s.get("kills", 0)
        kd = s.get("kills_drop") or 0                   # 4.8: coin gelmeyen moblar eşyadan tahmin
        kh = s.get("kills_hit") or 0                    # 4.8: coin gelmeyen moblar vuruşlardan
        sub = "" if self.chip_kill.sub is not None else None
        parts = []
        for n, word in ((kh, "vuruşlardan"), (kd, "drop'lardan tahmin")):
            if n:
                parts.append(word if n >= k else "%s: %d" % (word, n))
        if parts:
            sub = ("coin gelmiyor · " if kh + kd >= k else "") + " · ".join(parts)
        if k:
            self.chip_kill.set("%d%s%s" % (k, "  ·  ~%d/sa" % round(k * 3600.0 / act) if act >= 300 else "",
                                           "  ·  %s" % s["mob"] if s.get("mob") else ""), GREEN, sub=sub)
        else:
            self.chip_kill.set("—" if self.worker else "—", MUTED, sub=sub)
        me = s.get("self") or {}
        if not self.cfg.get("self_enabled"):
            self.chip_self.set("izlenmiyor", MUTED)
        elif me.get("hp"):
            hp = me["hp"]
            p = 100.0 * hp[0] / hp[1]
            t = "%%%d  (%d/%d)" % (p, hp[0], hp[1])
            if me.get("mp"):
                t += "  ·  mana %%%d" % (100.0 * me["mp"][0] / me["mp"][1])
            self.chip_self.set(t, BAD if st.get("self_hp") else (WARN if st.get("self_mp") else GOOD))
        else:
            self.chip_self.set("okunuyor…" if self.worker else "—", FG if self.worker else MUTED)
        wt = s.get("weight")
        if not self.cfg.get("weight_enabled"):
            self.chip_weight.set("izlenmiyor", MUTED)
        elif wt:
            p = 100.0 * wt[0] / wt[1]
            we = s.get("weight_eta")
            self.chip_weight.set("%%%d" % p, BAD if st.get("weight") else
                                 (WARN if p >= int(self.cfg.get("weight_pct", 95)) - 10 else GOOD),
                                 sub="~%s içinde dolar" % core.fmt_eta(we[1]) if we and we[1] > 0 else "")
        else:
            self.chip_weight.set("envanter kapalı" if self.worker else "—", MUTED)
        pots = s.get("pots") or {}
        if not self.cfg.get("pots_enabled"):
            self.chip_pot.set_rows([], MUTED, "izlenmiyor")
        elif any(v is not None for v in pots.values()):
            # 4.2: alt alta; her potun sayısı kendi renginde (HP kırmızı, MP'ler mavi tonları); eşiğin altındaysa ⚠ sarı
            rows, mp = [], 0
            for name, v in pots.items():
                if "HP" in name.upper():
                    col = "#ff6b6b"
                elif "genie" in name.lower():
                    col = GREEN
                elif "wolf" in name.lower():
                    col = "#ff9f68"
                else:
                    col = (BLUE, ui.CYAN, PURPLE)[mp % 3]
                    mp += 1
                pe = (s.get("pots_eta") or {}).get(name)
                label = name + ("  ·  ~%s" % core.fmt_eta(pe[1]) if pe else "")      # 4.3: bitişe kalan süre
                used = (s.get("pots_used") or {}).get(name)
                if used:
                    label += "  ·  %d harcandı" % used                                   # 4.6.1
                rows.append((label, "%d" % v if v is not None else "0", col))      # 4.8: envanterde yoksa 0
            self.chip_pot.set_rows(rows, GOOD)
        else:
            self.chip_pot.set_rows([], MUTED, "envanteri aç" if self.worker else "—")

    def _summary(self, s):
        s = self._view(s)                                              # 4.7
        self.big_drops.title.config(text=ui.upper("Bu tur drop · tur %d" % s.get("tur_n", 1) if s.get("_tur")
                                                   else "Toplam drop"))
        cnt = {"valuable": 0, "normal": 0, "unknown": 0}
        mine = self._mine()
        for who, ctr in s["items"].items():
            if mine and who != s["main"]:
                continue
            for label, c in ctr.items():
                cnt[self._kind(label, s)] += c
        total = sum(cnt.values())
        for k, c in self.chips.items():
            c.set(count=total if k == "all" else cnt[k])
        self.big_drops.set("%d" % total, "adet", "değerli %d · normal %d · tanınmayan %d" % (cnt["valuable"], cnt["normal"], cnt["unknown"]),
                           badge=("↑ +%d son 30 dk" % s.get("drops_30", 0)) if s.get("drops_30") else "",
                           badge_bg="#10281d", parts=[(cnt["valuable"], GOLD), (cnt["normal"], ui.BLUE), (cnt["unknown"], AMBER)])
        val = s["value_me"] if mine else s["value_total"]
        coin_val = s["coins"] if mine else s.get("coins_party", s["coins"])     # 4.5: partide coin ortak
        items_val = val - coin_val
        self.big_value.title.config(text=ui.upper("Tahmini kazancın" if mine else "Partinin tahmini toplamı"))
        pot = s.get("pot_cost") or 0
        self.big_value.set(core.fmt_int(val), "coin",
                           "Coin %s  ·  eşya %s%s%s" % (core.fmt_coin(coin_val), core.fmt_coin(items_val),
                                                       "  ·  pot −%s" % core.fmt_coin(pot) if pot else "",
                                                       "  ·  parti: %s" % core.fmt_coin(s["value_total"]) if mine else ""))
        self.chip_value.set(core.fmt_int(val), GOLD if val else MUTED,
                            sub="coin %s · eşya %s%s" % (core.fmt_coin(coin_val), core.fmt_coin(items_val),
                                                         " · pot −%s" % core.fmt_coin(pot) if pot else "")
                            + (" · %s" % ("bu tur" if s.get("_tur") else "oturum"))
                            + (" · " + core.tl_text(s.get("tl_rate"), val) if s.get("tl_rate") and val else ""))
        act = max(1, s.get("active_sec", 0))
        net = s.get("gold_net")
        if act >= 120:
            sub = ("Altın net: %s%s" % ("+" if (net or 0) >= 0 else "−", core.fmt_coin(abs(net))) if net is not None
                   else "Altın okunmuyor (envanter açık olmalı)")
            if pot and mine:                            # 4.6: pot masrafı düşülmüş net hız
                sub = "net ~%s / sa (pot düşülmüş)  ·  %s" % (core.fmt_coin((s["value_me"] - pot) * 3600.0 / act), sub)
            self.big_rate.set("~%s" % core.fmt_coin(val * 3600.0 / act), "/ saat", sub)
            # 4.7: yalnız topladığın coin ('Picked up X Coins'): eşya ve parti payı hariç
            c30 = s.get("coins_30")
            self.big_coin.set("~%s" % core.fmt_coin(s["coins"] * 3600.0 / act), "/ saat",
                              "toplam %s coin%s" % (core.fmt_coin(s["coins"]),
                                                   ("\n" + "son 30 dk: ~%s / sa" % core.fmt_coin(c30 * 2)) if c30 is not None and act >= 1800 else ""))
        else:
            self.big_rate.set("—", "", "2 dakika sonra hesaplanır")
            self.big_coin.set("—", "", "toplam %s coin" % core.fmt_coin(s.get("coins", 0)))
        dr = list(s.get("drops") or [])          # 4.6.9: kart 'Kişi' seçiminden bağımsız: partideki herkes
        if dr:
            t, who, label = dr[-1]
            ago = int(time.time() - t)
            # 4.6.9: partideki herkesin en son aldığı drop (en yeni en üstte)
            last = collections.OrderedDict()
            for t2, w2, l2 in reversed(dr):
                if w2 not in last:
                    last[w2] = (t2, l2)
            names = [s["main"]] + list(s.get("party_members") or [])
            for n in names:
                last.setdefault(n, None)
            L = []
            for w2, v in last.items():
                if v is None:
                    L.append("%s → —" % w2)
                else:
                    a2 = int(time.time() - v[0])
                    L.append("%s → %s · %s" % (w2, v[1], "%d dk" % (a2 // 60) if a2 >= 60 else "%d sn" % a2))
            self.big_last.set("%d dk %02d sn" % (ago // 60, ago % 60) if ago >= 60 else "%d sn" % ago, "önce",
                              "\n".join(L[:8]))
            self.chip_last.set("%s → %s · %s önce" % (who, label, "%d dk %02d sn" % (ago // 60, ago % 60) if ago >= 60
                                                      else "%d sn" % ago), BLUE, sub="\n".join(L[:8]))
        else:
            self.big_last.set("—", "", "henüz drop yok")
            self.chip_last.set("—", MUTED, sub="henüz drop yok")

    def _draw_charts(self, s):
        s = self._view(s)                                              # 4.7
        if not s:
            ui.draw_bars(self.dist_canvas, [])
            ui.draw_area_chart(self.chart_canvas, [], [])
            return
        rows = []
        vals = s.get("value", {})
        tot = sum(sum(c.values()) for c in s["items"].values()) or 1
        for name, ctr in sorted(s["items"].items(), key=lambda x: -sum(x[1].values()))[:6]:
            n = sum(ctr.values())
            v = vals.get(name, 0)
            rows.append((name, "%d drop%s" % (n, " · %s" % core.fmt_coin(v) if v else ""), n / float(tot)))
        ui.draw_bars(self.dist_canvas, rows)
        h = s.get("hourly") or []
        ui.draw_area_chart(self.chart_canvas, h, ["%d. sa" % (i + 1) for i in range(len(h))], GOLD, core.fmt_coin)
