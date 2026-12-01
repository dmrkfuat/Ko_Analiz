# -*- coding: utf-8 -*-
"""Telegram: komutlar (/durum, /ozet, /tur, /fiyat ...), saatlik / gün / hafta özeti gönderimi, hatırlatmalar,
parti değişimi bildirimi, bağlan / dene. Metinlerin kendisi metinler.py'de; burada ne zaman ve neyle gönderileceği."""
import datetime, os, re, threading, time, traceback

from tkinter import messagebox

import cv2

import analiz
import core
import itemdb
import ko_piyasa
import metinler
import ko_telegram as tgmod
from arayuz.ortak import GOOD, WARN, AMBER
from ortam import FROZEN, REPORT_DIR, log_error, save_cfg_file
from okuma import grab_game


class TelegramBolumu(object):
    """App'in Telegram metotları (bazıları Telegram iş parçacığından çağrılır: yalnız veri okur)."""

    # ------------------------------------------------------------ telegram
    def _shot_path_for(self, text):
        w = self.worker
        if not w:
            return None
        with w.tracker.lock:
            for e in reversed(w.tracker.events[-30:]):
                if e[2] == text and len(e) > 4 and e[4]:
                    return e[4]
        return None

    def _tg_error(self, text):
        if text != self._tg_err:
            self._tg_err = text
            self.add_event(text, "warn")
        if hasattr(self, "lbl_tg"):
            self.lbl_tg.config(text="⚠ " + text, fg=WARN)

    def _tg_shot(self):
        w = self.worker
        fr = getattr(w, "last_frame", None) if w else None
        if fr is None and not w:                      # 4.6: takip kapalıyken de oyun penceresini yakala
            try:
                fr = grab_game(self.cfg)[0]
            except Exception:
                log_error("telegram görüntü", traceback.format_exc())
        if fr is None:
            return None
        h, wd = fr.shape[:2]
        if wd > 1600:
            fr = cv2.resize(fr, (1600, int(h * 1600.0 / wd)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return buf.tobytes() if ok else None

    def _tg_status(self):
        """Telegram /durum yanıtı (arka plan iş parçacığından çağrılır: sadece veri okur)."""
        w = self.worker
        if not w:
            return "KO Takip açık, takip ÇALIŞMIYOR."
        s = w.tracker.snapshot()
        txt = metinler.status_text(self.cfg, s)
        bn = self.spot_bench(s)                         # 4.8 (birleştirme): bu spotun geçmiş ortalamasına göre
        if bn and bn["pct"] is not None:
            txt += "\nSpot ortalamasına göre: %+d%% (geçmiş ort. ~%s / sa, %d oturum)" % (
                bn["pct"], core.fmt_coin(bn["avg"]), bn["n"])
        return txt

    # ------------------------------------------------- 4.2: Telegram ekleri
    _extra_lines = staticmethod(metinler.extra_lines)

    _pots_text = staticmethod(metinler.pots_text)

    _drops_total = staticmethod(metinler.drops_total)

    def _session_text(self, s):
        """Oturumun tamamı: süre, altın net, coin, kazanç, mob, drop, uyarılar."""
        return metinler.session_text(self.cfg, s)

    def _own_chars(self, s):
        return metinler.own_chars(self.cfg, s)

    _own_now = staticmethod(metinler.own_now)

    _own_lines = staticmethod(metinler.own_lines)

    def _own_block(self, s):
        return metinler.own_block(self.cfg, s)

    def _summary_text(self, s, reset=True):
        """Son özetten bu yana olanlar (saatlik özet ve /ozet); reset=True: sonraki özet bundan sonrasını yazar."""
        text, cur = metinler.summary_text(self.cfg, s, self._sum_base, self.started_at)
        if reset:
            self._sum_base = cur
        return text

    # ---------------------------------------------- 4.8: değerli eşyalar · canlı
    def _valuable_rates(self, mob):
        """Geçmişte (bu mobda) değerli eşyaların düşme oranı {ad: (mob, adet)} (oturum sayısı / mob değişince yenilenir)."""
        key = (len(self.history.sessions), mob)
        if getattr(self, "_vrate_cache", (None,))[0] != key:
            names = [n for n, v in self.itemdb.items.items() if v.get("valuable")]
            self._vrate_cache = (key, {n: analiz.item_rate(self.history.sessions, n, mob or None) for n in names})
        return self._vrate_cache[1]

    def _valuable_lines(self, s, limit=8):
        return metinler.valuable_lines(s, self._valuable_rates, self.itemdb, self.market, limit)

    def _pot_names(self):
        """4.8: bilinen pot adları: 'potlar' klasöründeki simgeler, Pazar eşyaları, elle yazılan pot fiyatları."""
        out = []

        def add(n):
            n = (n or "").strip()
            if n and not any(n.casefold() == o.casefold() for o in out):
                out.append(n)
        for d in core.POT_DIRS:
            try:
                files = sorted(os.listdir(d))
            except OSError:
                continue
            for f in files:
                name, ext = os.path.splitext(f)
                if ext.lower() in (".png", ".bmp", ".jpg"):
                    add(re.sub(r"^\d+\s*[-_.]\s*", "", name))           # '6 - Genie' -> 'Genie' (PotReader gibi)
        for k, _, _ in ko_piyasa.parse_items(self.cfg.get("market_items", "")):
            add(k)
        for part in re.split(r"[,;\n]", self.cfg.get("pots_price", "") or ""):
            if "=" in part:
                add(part.rsplit("=", 1)[0])
        return out

    def _tg_set_price(self, arg):
        """4.8: Telegram '/fiyat Raptor 12m': pazar sitesi engelliyken fiyatı elle yaz. Pot: Ayarlar'daki 'Pot
        fiyatları'na yazılır (elle yazılan pazardan önce gelir). Eşya: Eşyalar listesindeki fiyatı değişir; pazardan
        çekilen değerli eşyada pazar kaydının yerine de geçer (site yine açılınca yeni pazar fiyatı gelir).
        İkisi de süren takibe hemen uygulanır."""
        packs = {k.lower(): p for k, _, p in ko_piyasa.parse_items(self.cfg.get("market_items", ""))}
        items = [n for n in self.itemdb.items if not self.itemdb.junk(n)]
        r = ko_piyasa.parse_price_cmd(arg, self._pot_names(), items, packs)
        if isinstance(r, str):
            return r
        name, price, w = r["name"], r["price"], self.worker
        if r["kind"] == "pot":
            old = core.parse_thresholds(self.cfg.get("pots_price", "")).get(name.lower())
            mk = self.market.prices(self.cfg).get(name.lower()) if self.cfg.get("market_enabled") else None
            self.cfg["pots_price"] = ko_piyasa.set_entry(self.cfg.get("pots_price", ""), name, price)
            self.q.put(("ui", self._pots_price_saved, None))
            if price is None:
                if old is None:
                    return "%s için elle yazılmış fiyat yok." % name
                return "🗑 %s: elle yazılan fiyat (%s) kaldırıldı · %s" % (
                    name, core.fmt_coin(old), "pazar fiyatı geçerli: tanesi %s" % core.fmt_coin(mk) if mk
                    else "pazar fiyatı da yok: pot masrafına girmez")
            L = ["✅ %s: tanesi %s%s (elle)" % (name, core.fmt_coin(price), " · paket (%d) %s" % (
                r["pack"], core.fmt_coin(price * r["pack"])) if r["pack"] > 1 else "")]
            if old is not None:
                L.append("Önceki elle yazılan: %s" % core.fmt_coin(old))
            elif mk:
                L.append("Pazardan gelen: tanesi %s" % core.fmt_coin(mk))
            L.append("Pot masrafında hemen geçerli. Pazar fiyatına dönmek için: /fiyat %s sil" % name)
            return "\n".join(L)
        cur = (w.tracker.market_item_prices or {}).get(name) if w else None
        es = (self.market.info().get("_esya") or {}).get(name.lower()) or {}
        old = cur or self.itemdb.price(name)
        src = ("elle" if es.get("elle") else "pazar") if cur else "listede"

        def apply():
            self.itemdb.set(name, price, self.itemdb.valuable(name), junk=self.itemdb.junk(name))
            on_market = self.market.set_manual(name, price)
            if w and (cur or on_market) and self.cfg.get("market_enabled"):
                d = dict(w.tracker.market_item_prices or {})
                d[name] = price
                w.tracker.market_item_prices = d
            self._items_changed()
        self.q.put(("ui", apply, None))
        L = ["✅ %s: %s (elle)" % (name, core.fmt_coin(price))]
        if old:
            L.append("Önceki: %s (%s)" % (core.fmt_coin(old), src))
        if w:
            L.append("Süren takipte de geçerli.")
        if name.lower() in (self.market.info().get("_esya") or {}):
            L.append("Pazar sitesi yine cevap verirse yeni pazar fiyatı bunun yerine geçer.")
        return "\n".join(L)

    def _goal_tl_saved(self):
        """Telegram'dan yazılan GB fiyatı / oturum hedefi: ayar dosyasına ve açık ayar ekranına."""
        save_cfg_file(self.cfg)
        sv = getattr(self, "sv", {})
        if sv.get("gb_tl") is not None:
            sv["gb_tl"].set(self.cfg.get("gb_tl", ""))
        if sv.get("goal") is not None:
            sv["goal"].set(itemdb.price_text(self.cfg.get("goal")) if self.cfg.get("goal") else "")
        self.last_version = -1

    def _pots_price_saved(self):
        """Telegram'dan yazılan pot fiyatını ayar dosyasına ve açık ayar ekranına yazar."""
        save_cfg_file(self.cfg)
        v = getattr(self, "sv", {}).get("pots_price")
        if v is not None:
            v.set(self.cfg.get("pots_price", ""))
        self.last_version = -1

    # ---- 4.8: eşya sorusu cevabı, satış fiyatı, drop düzeltme, satır günlüğü
    def _name_price(self, arg):
        """'Priest Impact 5m' -> ('Priest Impact', 5000000); fiyat yoksa ('Priest Impact', None)."""
        t = arg.strip().split()
        if len(t) >= 2 and re.search(r"\d", t[-1]):
            try:
                return " ".join(t[:-1]), itemdb.parse_price(t[-1])
            except ValueError:
                pass
        return arg.strip(), None

    def _canon_item(self, name, extra=()):
        """Yazılan adın listedeki (ya da sorudaki / dropdaki) yazımı; yoksa yazıldığı gibi."""
        cf = name.casefold()
        for n in list(self.itemdb.items) + list(extra):
            if n.casefold() == cf:
                return n
        return name

    def _tg_item_kind(self, cmd, arg):
        kind = {"/normal": "normal", "/degersiz": "junk", "/değersiz": "junk"}.get(cmd, "valuable")
        name, price = self._name_price(arg)
        if not name:
            return "Kullanım: /degerli Priest Impact 5m (fiyat isteğe bağlı) · /normal Ad · /degersiz Ad"
        w = self.worker
        qs = [q["name"] for q in (w.tracker.snapshot().get("esya_soru") or [])] if w else []
        name = self._canon_item(name, qs)
        self.q.put(("ui", lambda: self._item_answer(name, kind, price), None))
        return "✅ %s: %s%s" % (name, {"valuable": "değerli", "normal": "normal eşya", "junk": "değersiz"}[kind],
                                (" · tanesi %s" % core.fmt_coin(price)) if price and kind != "junk" else "")

    def _tg_sale(self, arg):
        w = self.worker
        if not w:
            return "Takip çalışmıyor."
        s = w.tracker.snapshot()
        labels = {l for c in s["items"].values() for l in c}
        a = arg.strip()
        if not a:
            sp = s.get("satis") or {}
            return ("💰 Satış fiyatları (bu takip): " + ", ".join("%s %s" % (k, core.fmt_coin(v)) for k, v in sp.items())
                    if sp else "Bu takipte satış fiyatı girilmedi.") + "\nYaz: /satis Priest Impact 12m · kaldır: /satis Ad sil"
        if a.lower().endswith(" sil"):
            name = self._canon_item(a[:-4].strip(), labels)
            return ("🗑 %s: satış fiyatı kaldırıldı." % name) if w.tracker.set_sale(name, None) else \
                "%s için satış fiyatı yok." % name
        name, price = self._name_price(a)
        if not price:
            return "Kullanım: /satis Priest Impact 12m"
        name = self._canon_item(name, labels)
        w.tracker.set_sale(name, price)
        self.last_version = -1
        return "✅ Satış fiyatı: %s tanesi %s — bu takipte kazanç, ortak loot payı ve rapor bu fiyatla" % (
            name, core.fmt_coin(price))

    def _tg_fix(self, arg):
        import difflib
        w = self.worker
        if not w:
            return "Takip çalışmıyor."
        m = re.match(r"^\s*(\S+)\s+(.+?)\s*>\s*(.+?)(?:\s+[xX*](\d+))?\s*$", arg or "")
        if not m:
            return "Kullanım: /duzelt NaughtyHunter Priest Mace > Priest Impact (birden çoksa sonuna x2)"
        who_in, frm, to, n = m.group(1), m.group(2), m.group(3), int(m.group(4) or 1)
        s = w.tracker.snapshot()
        people = [p for p, c in s["items"].items() if c]
        cf = who_in.casefold()
        who = next((p for p in people if p.casefold() == cf), None)
        if who is None:
            cand = [p for p in people if p.casefold().startswith(cf)]
            who = cand[0] if len(cand) == 1 else None
        if who is None:
            return "Kişi bulunamadı: %s (droplardakiler: %s)" % (who_in, ", ".join(people) or "—")
        mine = list(s["items"][who])
        frm_c = next((l for l in mine if l.casefold() == frm.casefold()), None) or \
            (difflib.get_close_matches(frm, mine, 1, 0.6) or [None])[0]
        if frm_c is None:
            return "%s'in dropları arasında '%s' yok (%s)" % (who, frm, ", ".join(mine[:12]))
        to_c = self._canon_item(to)
        moved = w.tracker.fix_drop(who, frm_c, to_c, n)
        self.last_version = -1
        return ("✅ Düzeltildi: %s %d × %s → %s" % (who, moved, frm_c, to_c)) if moved else "Düzeltilemedi."

    def _tg_grade(self, arg):
        """4.8: '/seviye Raptor 7' — o eşyanın SON dropunun + seviyesi işaretlenir (başkasının dropu: başa adını yaz).
        Telegram iş parçacığından: takipçi kilit altında değişir, eşya listesi / pazar arayüz iş parçacığında."""
        w = self.worker
        if not w:
            return "Takip çalışmıyor."
        m = re.match(r"^\s*(.+?)\s+\+?(\d{1,2})\s*$", arg or "")
        if not m:
            return ("Kullanım: /seviye Raptor 7 — o eşyanın son dropu +7 sayılır (oyun mesajında seviye yazmaz).\n"
                    "Başkasının dropu: /seviye SilentBoss Raptor 7")
        rest, level = m.group(1).strip(), int(m.group(2))
        s = w.tracker.snapshot()
        who = None
        parts = rest.split(None, 1)
        if len(parts) == 2:
            people = list(s["items"]) + [s["main"]] + list(s.get("party_names") or [])     # dropu olmayan da kişidir
            cand = [p for p in people if p.casefold() == parts[0].casefold()]
            if cand:
                who, rest = cand[0], parts[1].strip()
        base = self.itemdb.resolve(self._canon_item(rest))[0]
        if base not in self.itemdb.items:
            return "'%s' eşya listesinde yok (adı Eşyalar sekmesindeki gibi yaz)." % rest
        hit = next(((t, wh, l) for t, wh, l in reversed(s["drops"])
                    if (who is None or wh == who) and self.itemdb.resolve(l)[0] == base), None)
        if hit is None:
            return "%s%s dropu yok." % ("%s için " % who if who else "Bu takipte ", base)
        t, wh, label = hit
        try:
            new = w.tracker.set_grade(wh, label, level, t)
        except ValueError as e:
            return "Yapılamadı: %s" % e
        self.q.put(("ui", lambda: self._grade_after(new), None))
        p = w.tracker.snapshot()["prices"].get(new)
        return "✅ + seviyesi: %s · %s → %s%s%s" % (
            wh, label, new if new != base else "%s (+%d)" % (base, level), " · tanesi %s" % core.fmt_coin(p) if p else "",
            "" if self.itemdb.level_price(new) or new == base else
            "\nBu seviyenin fiyatı girilmedi: pazardan sorulur; elle: Eşyalar → + seviye fiyatları")

    def _tg_journal(self, arg):
        w = self.worker
        q = arg.strip()
        if w:
            L = w.tracker.journal_lines(q, 15)
        else:
            try:
                with open(os.path.join(REPORT_DIR, "satir_gunlugu.txt"), encoding="utf-8") as f:
                    L = [x for x in f.read()[-200000:].splitlines() if x.strip() and (not q or q.casefold() in x.casefold())]
            except OSError:
                L = []
            L = L[-15:]
        if not L:
            return "Okunan satır yok%s." % (" ('%s' geçen)" % q if q else "")
        return "📜 Okunan satırlar%s (son %d):\n%s" % (" · '%s'" % q if q else "", len(L), "\n".join(L))[:3900]

    def _tg_command(self, cmd, arg=""):
        """Telegram komutları (arka plan iş parçacığından): arayüzü değiştirenler ana iş parçacığına aktarılır."""
        w = self.worker
        if cmd in ("/degerli", "/değerli", "/normal", "/degersiz", "/değersiz") and arg.strip():   # 4.8
            return self._tg_item_kind(cmd, arg)
        if cmd in ("/satis", "/satış", "/sattim", "/sattım"):                                          # 4.8
            return self._tg_sale(arg)
        if cmd in ("/duzelt", "/düzelt"):                                                              # 4.8
            return self._tg_fix(arg)
        if cmd in ("/seviye", "/arti", "/artı"):                                                       # 4.8
            return self._tg_grade(arg)
        if cmd in ("/gb", "/tl"):                                         # 4.8: 1 GB'nin TL fiyatı
            a = arg.strip()
            if a:
                if a.lower() in ("sil", "yok", "0"):
                    self.cfg["gb_tl"] = ""
                else:
                    p = core.parse_dec(a, -1.0)
                    if not 0 < p < 1e7:
                        return "Kullanım: /gb 380 (1 GB'nin TL fiyatı; ör. 380 ya da 380,50) · kaldır: /gb sil"
                    self.cfg["gb_tl"] = a.replace("₺", "").replace("TL", "").strip()
                self.q.put(("ui", self._goal_tl_saved, None))
            rate = core.tl_rate(self.cfg)
            if not rate:
                return "GB fiyatı girilmedi: TL karşılığı gösterilmiyor. Yaz: /gb 380"
            L = ["💱 1 GB = %s ₺ (1 GB = %s coin)" % (core.fmt_tl(core.gb_price(self.cfg)),
                                                    core.fmt_coin(int(self.cfg.get("gb_coin") or 0)))]
            if w:
                s = w.tracker.snapshot()
                L.append("Bu takip: %s %s" % (core.fmt_coin(s["value_me"]), core.tl_text(rate, s["value_me"])))
            return "\n".join(L)
        if cmd in ("/hedef", "/goal"):                                    # 4.8: oturum hedefi
            a = arg.strip()
            if a:
                try:
                    g = 0 if a.lower() in ("sil", "yok", "kapat") else int(itemdb.parse_price(a))
                except ValueError:
                    return "Kullanım: /hedef 20m (bu takipte ulaşmak istediğin kazanç) · kaldır: /hedef sil"
                if w:
                    w.tracker.set_goal(g)
                else:
                    self.cfg["goal"] = max(0, g)
                self.q.put(("ui", self._goal_tl_saved, None))
            g = int(self.cfg.get("goal") or 0)
            if not g:
                return "Oturum hedefi yok. Yaz: /hedef 20m"
            return "🎯 Oturum " + (core.goal_text(w.tracker.snapshot()) if w else "hedefi %s (takip başlayınca izlenir)"
                                    % core.fmt_coin(g))
        if cmd in ("/satirlar", "/satırlar", "/gunluk", "/günlük"):                                    # 4.8
            return self._tg_journal(arg)
        if cmd in ("/degerli", "/değerli"):                               # 4.8
            if not w:
                return "Takip çalışmıyor."
            return "💎 Değerli eşyalar · canlı\n" + "\n".join(self._valuable_lines(w.tracker.snapshot()))
        if cmd in ("/ortak", "/pay", "/hesap"):                           # 4.8: ortak loot
            if not w:
                return "Takip çalışmıyor."
            a = arg.strip().lower()
            if a in ("evet", "e", "aç", "ac", "açık", "acik", "on"):
                w.tracker.set_loot(True, whole=True)                  # kilit altında; ekran bir sonraki yenilemede
                return ("🤝 Ortak loot AÇIK (bu slotun başından beri): değerli droplar o an partideki kişilere eşit "
                        "pay edilir. Kapatmak için /ortak hayır")
            if a in ("hayır", "hayir", "h", "kapat", "kapalı", "kapali", "off"):
                w.tracker.set_loot(False, whole=True)
                return "Ortak loot KAPALI: herkes kendi aldığını alır. Açmak için /ortak evet"
            s = w.tracker.snapshot()
            o, lo = s.get("ortak"), s.get("loot") or {}
            if o:
                return "🤝 " + "\n".join(x[3:] if x.startswith("   ") else x for x in o["lines"])
            if lo.get("ask"):
                return "🤝 Partide ortak loot mu kasıyorsunuz?%s — /ortak evet · /ortak hayır" % (
                    " (%s)" % lo["slot"] if lo.get("slot") else "")
            if lo.get("on"):
                return "🤝 Ortak loot açık; henüz pay edilecek değerli drop yok."
            return "Ortak loot kapalı. Açmak için /ortak evet"
        if cmd in ("/tur", "/yenitur"):                                  # 4.7
            if not w:
                return "Takip çalışmıyor."
            if arg.strip().lower().startswith("geri"):
                return "Son yeni tur geri alındı." if w.tracker.undo_tur() else "Geri alınacak tur yok (5 dk geçti)."
            prev = w.tracker.new_tur("elle (Telegram)")
            self.q.put(("ui", lambda: self._show_tur_undo(True), None))
            return "🛒 Yeni tur başladı · önceki tur: %d drop, tahmini %s" % (prev["drops"], core.fmt_coin(prev["value"]))
        if cmd in ("/fiyat", "/fiyatlar"):                               # 4.6.4
            if arg.strip():
                return self._tg_set_price(arg)                           # 4.8: /fiyat Raptor 12m
            manual = core.parse_thresholds(self.cfg.get("pots_price", ""))
            L = ["💰 Pot / Genie fiyatları (coin)"]
            if manual:
                L.append("Elle yazılan: " + self.cfg.get("pots_price", "").strip())
            if self.cfg.get("market_enabled") and (self.cfg.get("market_server") or "").strip():
                L.append("Pazar (%s, %s):" % (self.cfg["market_server"], self.cfg.get("market_mode", "medyan")))
                L += ["• " + t for t in self.market.text(core.fmt_coin, self.cfg)]
                if w and w.tracker.market_prices:
                    nm = {k.lower(): k for k, _, _ in ko_piyasa.parse_items(self.cfg.get("market_items", ""))}
                    L.append("Bu oturumda kullanılan (tanesi): " + ", ".join(
                        "%s %s" % (nm.get(k, k), core.fmt_coin(v)) for k, v in w.tracker.market_prices.items()))
            else:
                L.append("Pazar fiyatı kapalı (Ayarlar > Karakter durumu > Pazar sunucusu).")
            L.append("\nElle yaz: /fiyat Raptor 12m · pot tanesi: /fiyat Genie 430k · paketi: /fiyat Genie paket 4.3m"
                     " · elle pot fiyatını kaldır: /fiyat Genie sil")
            return "\n".join(L)
        if cmd in ("/pot", "/potlar"):                                   # 4.4
            if not w:
                return "Takip çalışmıyor."
            s = w.tracker.snapshot()
            p = {k: v for k, v in (s.get("pots") or {}).items() if v is not None}
            if not p:
                return "Pot okunamadı (envanter açık mı? 'potlar' klasöründe simge var mı?)"
            p = {k: (v if v is not None else 0) for k, v in (s.get("pots") or {}).items()}     # 4.8: yoksa 0
            pe = s.get("pots_eta") or {}
            L = ["🧪 Potlar" + (" · %d sn önce okundu" % (time.time() - s["pots_t"]) if s.get("pots_t") else "")]
            pu = s.get("pots_used") or {}
            for k, v in p.items():
                L.append("%s %s: %d%s%s" % ("•", k, v,
                                            " (~%s yeter)" % core.fmt_eta(pe[k][1]) if pe.get(k) else "",
                                            " · %d harcandı" % pu[k] if pu.get(k) else ""))
            pl = core.pot_line(s, max(1, s.get("active_sec", 0)))
            if pl:
                L.append(pl)
            return "\n".join(L)
        if cmd in ("/yakin", "/yakın", "/yakindakiler"):                    # 4.4
            if not w:
                return "Takip çalışmıyor."
            s = w.tracker.snapshot()
            if not s.get("nearby"):
                return "Yakındakiler listesi okunamadı (sol alttaki 'Location' sekmesi açık mı?)"
            strange = s.get("strangers") or []
            L = ["👥 Yakında %d kişi (%d sn önce)" % (len(s["nearby"]), time.time() - (s.get("nearby_t") or time.time()))]
            L += ["%s %s" % ("❗" if n in strange else "•", n) for n in s["nearby"]]
            kr = s.get("ks_rate")
            if kr:
                L.append("\nSon %d dk: %d mob (normalde ~%d)%s" % (int(self.cfg.get("ks_window_min", 15)), kr[0],
                                                                  round(kr[1]), " ⚠ KS olabilir" if s["state"].get("ks") else ""))
            if strange:
                L.append("\nTanıdıksa: /tanidik %s" % strange[0])
            return "\n".join(L)
        if cmd in ("/tanidik", "/tanıdık"):                                 # 4.4
            if not arg.strip():
                known = core.split_names(self.cfg.get("stranger_known", ""))
                return ("Tanıdıklar: %s" % ", ".join(known) if known else "Tanıdık listen boş.") + \
                    "\nEklemek için: /tanidik Ad  ·  birden çok: /tanidik Ad1, Ad2  ·  yakındaki bütün yabancılar: /tanidik hepsi"
            if w:
                added = w.tracker.add_known(arg)
            else:
                added = [n for n in (core._clean_name(x) for x in core.split_names(arg)) if len(n) >= 3]
                cur = core.split_names(self.cfg.get("stranger_known", ""))
                cur += [n for n in added if not any(core.same_player(n, k) for k in cur)]
                self.cfg["stranger_known"] = ", ".join(cur)
            if not added:
                return "Eklenecek ad yok (şu an yakında yabancı yok ya da ad en az 3 harf olmalı)."
            self.q.put(("ui", self._known_saved, None))
            return "✅ Tanıdıklara eklendi: %s — artık uyarı gelmeyecek." % ", ".join(added)
        if cmd in ("/gun", "/gün", "/bugun", "/bugün", "/dun", "/dün"):            # 4.6
            day = datetime.date.today() - datetime.timedelta(days=1 if cmd in ("/dun", "/dün") else 0)
            return self._period_text("gun", day)[0]
        if cmd in ("/hafta", "/haftalik", "/haftalık"):                            # 4.6: son 7 gün, grafikli
            start = datetime.date.today() - datetime.timedelta(days=6)
            return self._period_text("hafta", start, photo=True)[0]
        if cmd in ("/ozet", "/özet", "/summary"):
            return self._summary_text(w.tracker.snapshot(), reset=False) if w else "Takip çalışmıyor."
        if cmd in ("/rapor", "/report"):
            if not w:
                return "Takip çalışmıyor."
            text = core.build_report(w.tracker)
            return text if len(text) <= 3900 else text[:3900] + "\n… (devamı uygulamadaki raporda)"
        if cmd in ("/baslat", "/başlat", "/start_takip"):                 # 4.8 (birleştirme)
            if w:
                return "Takip zaten çalışıyor."
            self.q.put(("ui", self._tg_start, None))
            return "▶ Takip başlatılıyor…"
        if cmd in ("/durdur", "/stop", "/bitir"):                         # 4.8: onayı ko_telegram ister
            if not w:
                return "Takip zaten çalışmıyor."
            self.q.put(("ui", self._tg_stop, None))
            return "⏹ Takip bitiriliyor; rapor birazdan gelir."
        if cmd in ("/gordum", "/gördüm", "/sustur", "/tamam"):            # 4.8: süren uyarıyı onayla
            if not getattr(self, "alarm", None):
                return "Süren uyarı yok."
            self.q.put(("ui", self.ack_alarm, None))
            return "✓ Uyarı onaylandı (bilgisayardaki ses kesildi)."
        if cmd in ("/guncelle", "/güncelle", "/update"):                  # 4.8: telefondan güncelle
            return self._tg_update()
        if cmd in ("/duraklat", "/pause"):
            if not w:
                return "Takip çalışmıyor."
            if w.tracker.paused:
                return "Takip zaten duraklatılmış."
            self.q.put(("ui", self.toggle_pause, None))
            return "❚❚ Takip duraklatıldı. Devam için /devam"
        if cmd in ("/devam", "/resume"):
            if not w:
                return "Takip çalışmıyor."
            if not w.tracker.paused:
                return "Takip zaten çalışıyor."
            self.q.put(("ui", self.toggle_pause, None))
            return "▶ Takip devam ediyor."
        return None

    # ------------------------------------------------- 4.8 (birleştirme): telefondan başlat / bitir / güncelle
    def _tg_start(self):
        """/baslat (arayüz iş parçacığında). Başlamazsa nedeni (olay akışına düşen son uyarı) yazılır."""
        if self.worker:
            return
        mark = self._ev_log[-1] if self._ev_log else None
        if self.start(quiet=True):                      # quiet: uyarılar pencere açmaz, olay akışına düşer
            self.tg.send_text("▶ Takip başladı.")
        else:
            self.tg.send_text("Takip başlatılamadı: %s" % (self._web_son_uyari(mark) or "ayrıntı programın ekranında"))

    def _tg_stop(self):
        """/durdur (arayüz iş parçacığında): rapor penceresi / fiyat sorusu açılmaz; rapor yazılır, 'Takip bitti'
        özeti Telegram'a her zamanki gibi gider."""
        if not self.worker:
            return
        self.stop(show=False)
        try:
            self._price_pr(blocking=False)
        except Exception:
            log_error("fiyat PR (telegram)", traceback.format_exc())

    def _tg_update(self):
        """/guncelle (Telegram iş parçacığından): hazır bekleyen ya da depoda görülen yeni sürüm onay penceresi
        açılmadan kurulur (komutu yazmak onaydır). İndirilen dosya her zamanki gibi yalnız bizim depodan ve sürüm
        notundaki SHA256 tutuyorsa kurulur."""
        if not FROZEN:
            return "Güncelleme yalnız KO_Takip.exe ile çalışırken yapılabilir."
        if self._upd_busy:
            return "Güncelleme zaten indiriliyor."
        st, rel = getattr(self, "_upd_staged", None), self._upd_release
        if st:
            # mesaj gitsin diye biraz beklenir (program kapanınca gönderim iş parçacığı da kapanır)
            self.q.put(("ui", lambda: self.after(3000, lambda: self._apply_update(st[0], st[1], ask=False)), None))
            return "⟳ %s kuruluyor: program kapanıp yeni sürümle açılacak%s." % (
                st[1], ", takip kaldığı yerden sürecek" if self.worker else "")
        if rel:
            self.q.put(("ui", lambda: self._download_update(*rel, ask=False), None))
            return "⬇ %s indiriliyor (~%d MB). İnince kurulup yeniden açılacak%s." % (
                rel[0], (rel[2] // 1048576) or 190, "; takip kaldığı yerden sürecek" if self.worker else "")
        self.q.put(("ui", self._check_update, None))
        return "Yeni sürüm görünmüyor (kurulu: %s). Yeniden denetleniyor; çıkarsa haber veririm, sonra /guncelle yaz." \
               % core.VERSION

    # ------------------------------------------------- 4.6: gün / hafta özeti, değerli drop gelmiyor
    def _all_sessions(self):
        """Geçmiş + şu an süren takip (henüz geçmişe yazılmadı)."""
        ses = list(self.history.sessions)
        w = self.worker
        if w:
            try:
                ses.append(itemdb.session_from_snapshot(w.tracker.snapshot(), self.cfg.get("spot", ""), ""))
            except Exception:
                log_error("süren oturum", traceback.format_exc())
        return ses

    def _period_text(self, kind, day, photo=False, silent=False):
        """kind='gun': o gün; 'hafta': day'den başlayan 7 gün. photo=True: grafiği de gönder."""
        t0, t1 = analiz.day_bounds(day) if kind == "gun" else analiz.week_bounds(day)
        title = metinler.period_title(kind, day)
        ses = self._all_sessions()
        d = analiz.period_summary(ses, t0, t1, "Ben", self._an_price)
        # 4.8: 'Diğer hesaplarım' (o dönemde partide bulunmuşsa)
        own = [(n, analiz.own_period(ses, t0, t1, n, self._an_price))
               for n in metinler.own_names(self.cfg)]
        mains = [s.get("main") for s in ses if t0 <= s.get("start", 0) < t1 and s.get("main")]
        own = [(n, o) for n, o in own if not any(n.casefold() == str(m).casefold() for m in mains)]
        text = metinler.period_text(d, title, own, mains[-1] if mains else self.cfg.get("main_name", ""))
        if photo and d["n"]:
            path = analiz.week_chart(os.path.join(REPORT_DIR, "haftalik_%s.png" % day.strftime("%Y%m%d")), d,
                                     title.replace("📈 ", ""))
            if path:
                self.tg.send_photo(path, title, silent=silent)
        return text, d["n"]

    def _report_tick(self):
        """Dakikada bir: gün sonu / haftalık özet zamanı geldiyse gönder (her biri bir kez)."""
        if not self.tg.ready() or not (self.cfg.get("tg_daily", True) or self.cfg.get("tg_weekly", True)):
            return
        due = analiz.due_reports(datetime.datetime.now(), self.cfg.get("tg_daily_last", ""),
                                 self.cfg.get("tg_weekly_last", ""), self.cfg.get("tg_daily_time", "00:00"))
        if not due:
            return
        silent = core.in_quiet_hours(self.cfg)
        for kind, day in due:
            self.cfg["tg_daily_last" if kind == "gun" else "tg_weekly_last"] = day.isoformat()
            if not self.cfg.get("tg_daily" if kind == "gun" else "tg_weekly", True):
                continue
            try:
                text, n = self._period_text(kind, day, photo=(kind == "hafta"), silent=silent)
                if n:                                    # o gün / hafta takip yoksa mesaj yok
                    self.tg.send_text(text, silent=silent, kind=kind)
            except Exception:
                log_error("gün/hafta özeti", traceback.format_exc())
        save_cfg_file(self.cfg)

    def _dry_tick(self):
        """Dakikada bir: bu mobda değerli drop normalden çok uzun süredir gelmediyse bildir."""
        w = self.worker
        if not (w and self.cfg.get("dry_enabled", True)) or w.tracker.paused:
            return
        s = w.tracker.snapshot()
        mob = s.get("mob")
        if not mob:
            return
        n = len(self.history.sessions)
        if not self._dry_cache or self._dry_cache[0] != n:
            self._dry_cache = (n, analiz.drop_table(self.history.sessions, "Ben", self._an_price))
        dv = int(self.cfg.get("dry_value", 100000) or 0)
        iv = analiz.rare_interval(self._dry_cache[1], mob, dv, self.itemdb.valuable)
        if not iv:
            return
        prices = s.get("prices") or {}
        rare = [t for t, who, label in s.get("drops") or [] if who == s["main"] and
                analiz.is_rare(label, prices.get(label, 0), dv, self.itemdb.valuable)]
        last = max(rare + [self.started_at or time.time()])
        limit = max(1800.0, iv * int(self.cfg.get("dry_mult", 3) or 3))
        if time.time() - last >= limit and self._dry_note != last:
            self._dry_note = last
            text = ("Değerli drop gelmiyor: %s'de son %s'dir değerli drop yok (geçmişe göre normalde ~%s'de bir)"
                    % (mob, core.fmt_eta(time.time() - last), core.fmt_eta(iv)))
            self.add_event(text, "info")
            self.tg.notify(text, "info", kind="degerli")

    PARTY_HOLD = 125                # 4.8: parti değişimi bildirimi bu kadar sn bekletilir (okuma hatası ayıklanır)

    def _flush_party_notices(self):
        now = time.time()
        while self._held_party and now - self._held_party[0][0] >= self.PARTY_HOLD:
            _t, text = self._held_party.pop(0)
            self.tg.notify(text, "info", kind="parti")

    REMIND = (("dead", "alarm_dead", "KARAKTER HÂLÂ ÖLÜ"), ("dc", "alarm_dc", "BAĞLANTI HÂLÂ KOPUK"),
              ("game", "alarm_game", "OYUN PENCERESİ HÂLÂ KAPALI"), ("stall", "stall_enabled", "HÂLÂ KAZANÇ YOK"))

    def _tg_tick(self):
        """Saniyede bir: saatlik özet ve süren kritik uyarıların hatırlatması."""
        w = self.worker
        if not (w and self.tg.ready()):
            return
        now = time.time()
        smin = int(self.cfg.get("tg_summary_min", 0) or 0)
        base_t = self._sum_base["t"] if self._sum_base else (self.started_at or now)
        if smin and not w.tracker.paused and now - base_t >= smin * 60:
            txt = self._summary_text(w.tracker.snapshot())
            self.tg.send_text(txt, silent=core.in_quiet_hours(self.cfg), kind="ozet")
        rmin = int(self.cfg.get("tg_repeat_min", 0) or 0)
        st = w.tracker.state
        for key, opt, text in self.REMIND:
            if not (st.get(key) and self.cfg.get(opt, True)) or w.tracker.paused:
                self._remind.pop(key, None)
                continue
            first, last, n = self._remind.setdefault(key, (now, now, 0))
            # 4.8: sorun sürdükçe 5 dk'da bir gidiyordu (gece boyunca 'HÂLÂ KAZANÇ YOK' / 'OYUN HÂLÂ KAPALI' seli):
            # aralık her hatırlatmada ikiye katlanır (5, 10, 20, 40 dk), en çok saatte bir
            if rmin and now - last >= min(60, rmin * (2 ** n)) * 60:
                self._remind[key] = (first, now, n + 1)
                kind = {"game": "oyun", "stall": "takilma"}.get(key, key)
                self.tg.notify("%s (%d dk'dır)" % (text, (now - first) // 60), "alarm", kind=kind)

    def _tg_connect(self):
        token = self.sv["tg_token"].get().strip()
        if not token:
            messagebox.showinfo("KO Takip", "Önce @BotFather'dan aldığın token'ı yapıştır.")
            return
        self.lbl_tg.config(text="Bağlanıyor… Telegram'da botuna /start yaz (60 sn bekleniyor)", fg=AMBER)

        def job():
            try:
                name = tgmod.bot_name(token)
                self.q.put(("ui", lambda: self.lbl_tg.config(
                    text="Bot bulundu: @%s — şimdi Telegram'da bu bota /start yaz…" % name, fg=AMBER), None))
                r = tgmod.find_chat(token, wait=60)
            except Exception as e:
                msg = str(e)
                self.q.put(("ui", lambda: self.lbl_tg.config(text="⚠ Bağlanamadı: %s" % msg, fg=WARN), None))
                return

            def done():
                if not r:
                    self.lbl_tg.config(text="⚠ 60 sn içinde /start mesajı gelmedi. Tekrar dene.", fg=WARN)
                    return
                chat, who = r
                self.sv["tg_chat"].set(chat)
                self.sv["tg_enabled"].set(True)
                self._settings_save()
                self.lbl_tg.config(text="✓ Bağlandı: %s (sohbet %s). Test mesajı gönderildi." % (who, chat), fg=GOOD)
                self.tg.send_text("✅ KO Takip bağlandı. Uyarılar buraya gelecek.\n\n" + tgmod.HELP, kind="baglandi")
            self.q.put(("ui", done, None))
        threading.Thread(target=job, daemon=True).start()

    def _tg_test(self):
        if not (self.sv["tg_token"].get().strip() and self.sv["tg_chat"].get().strip()):
            messagebox.showinfo("KO Takip", "Önce 'Bağlan' ile botu bağla.")
            return
        self._settings_save()
        self.tg.send_text("🔔 KO Takip test mesajı · %s" % datetime.datetime.now().strftime("%H:%M:%S"), kind="test")
        self.lbl_tg.config(text="Test mesajı gönderildi; Telegram'a bak.", fg=GOOD)
