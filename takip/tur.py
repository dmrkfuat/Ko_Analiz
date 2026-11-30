# -*- coding: utf-8 -*-
"""Envanter ve tur: envanter doluluğu, satış algılama ve tur (town / satış arası) başlatma, geri alma, özet."""
import collections, re, time

import core
import detectors
from takip.ortak import trend_eta


class TurBolumu(object):
    """Tracker'ın envanter ve tur metotları."""

    # --------------------------------------------------- envanter dolu
    def _inv_keywords(self):
        return [k.strip().lower() for k in re.split(r"[|\n]", self.cfg.get("inv_keywords") or "") if len(k.strip()) >= 4]

    def _check_inventory(self, text, now):
        if not self.on("inv_enabled") or not self.on("inv_msg", False) or not text:
            return
        low = text.lower()
        for kw in self._inv_keywords():
            if core.fuzzy_find(low, kw, 0.85):
                if not self.state["inv"] and now >= self._inv_cool:
                    self.state["inv"] = True
                    self._inv_src = "msg"
                    self._inv_t = now
                    self.log("envanter", "ENVANTER DOLU: \"%s\"" % text.strip()[:70], "alarm")
                return

    INV_HIDDEN_WARN = 300          # 4.8: envanter bu kadar saniye görünmezse uyarılır (eskiden 30)

    def process_inventory(self, frame):
        """Envanter penceresindeki dolu slotları sayar; 'boş slot <= ayar' olunca uyarır."""
        if not self.on("inv_enabled"):
            return
        cols, rows = int(self.cfg.get("inv_cols", 7)), int(self.cfg.get("inv_rows", 4))
        if (self.inv_reader.cols, self.inv_reader.rows) != (cols, rows):
            self.inv_reader = detectors.InventoryReader(cols, rows)
        r = self.inv_reader.read(frame)
        now = time.time()
        lim = int(self.cfg.get("inv_free", 0))
        with self.lock:
            if not r["visible"]:
                self.inv["visible"] = False
                self._inv_full_n = 0
                self._inv_hidden_since = self._inv_hidden_since or now
                # 4.8: envanteri kısa süre kapatıp açınca yazılmaz (30.11: 2 saatte 10 kez 'görünmüyor / yeniden
                # görünüyor'); yalnız uzun süre kapalı kalırsa (envanter dolu uyarısı o arada verilemez)
                if self.inv["seen"] and not self._inv_hidden_logged and now - self._inv_hidden_since > self.INV_HIDDEN_WARN:
                    self._inv_hidden_logged = True
                    self.log("envanter", "Envanter penceresi görünmüyor — envanter takibi yapılamıyor (oyunda envanteri aç)")
                self.version += 1
                return
            if self._inv_hidden_logged:
                self.log("envanter", "Envanter penceresi yeniden görünüyor")
            self._inv_hidden_since, self._inv_hidden_logged = None, False
            self.inv.update(visible=True, used=r["used"], total=r["total"], seen=True)
            self._tur_inv(r["used"], now)
            if self.inv_hist and r["used"] < self.inv_hist[-1][1] - 1:
                self.inv_hist.clear()                    # eşya satıldı / atıldı: hız yeniden ölçülsün
            self.inv_hist.append((now, r["used"]))
            free = r["total"] - r["used"]
            # 4.8 (birleştirme): envanter dolmadan ÖNCE haber (Engin'in programındaki ön uyarı). Doluş hızına göre
            # 'inv_warn_min' dk içinde dolacaksa bir kez bildirilir (Telegram'a da gider); süre iki katına çıkınca
            # (eşya satıldı, hız düştü) yeniden kurulur. 'Kaç boş slot kalınca' uyarısından bağımsızdır.
            warn = int(self.cfg.get("inv_warn_min", 10) or 0)
            eta = trend_eta(self.inv_hist, now, r["total"], rising=True) if warn else None
            if eta and 0 < eta[1] <= warn * 60 and free > lim and not self._inv_warned:
                self._inv_warned = True
                self.log("envanter", "Envanter yaklaşık %d dk sonra dolacak (%d boş slot kaldı)"
                         % (max(1, int(round(eta[1] / 60.0))), free), "notice")
            elif not eta or eta[1] > warn * 120:
                self._inv_warned = False
            if free <= lim:
                self._inv_full_n += 1
                if self._inv_full_n >= 3 and not self.state["inv"]:     # ~6 sn üst üste dolu
                    self.state["inv"] = True
                    self._inv_src = "slot"
                    msg = ("ENVANTER DOLU (%d/%d)" % (r["used"], r["total"]) if free <= 0
                           else "Envanterde %d boş slot kaldı (%d/%d)" % (free, r["used"], r["total"]))
                    self.log("envanter", msg, "alarm")
            else:
                self._inv_full_n = 0
                if self.state["inv"] and self._inv_src == "slot":
                    self.state["inv"] = False
                    self.log("envanter", "Envanterde yer açıldı (%d boş slot)" % free)
            self.version += 1

    # ------------------------------------------------------------ 4.7: tur
    TUR_INV_N, TUR_INV_SEC = 3, 5.0      # 4.8: bir envanter değişimi en az 3 okuma ve 5 sn sürmeli

    TUR_GAP, TUR_GAP_FIRST = 600, 120    # 4.8: tur başladıktan sonra bu kadar sn yeni otomatik tur açılmaz

    def _tur_inv(self, used, now):
        """Envanterde dolu slot belirgin azaldı mı (satış / bankaya koyma)?
        4.8: tek tük yanlış okumalar (eşya ışıltısı, ipucu kutusu, sürükleme) tur açıyordu: tek bir fazla okuma
        referansı yükseltiyor, sonraki doğru okuma 'boşaldı' gibi görünüyordu. Artık hem artış hem azalış ancak
        art arda en az TUR_INV_N okumada ve TUR_INV_SEC sn boyunca sürerse sayılır."""
        r = self._inv_reads
        if r and now - r[-1][0] > 30:
            r.clear()                             # envanter bir süre görünmedi: eski okumalarla karşılaştırılmaz
        r.append((now, used))
        win = []
        for t, u in reversed(r):
            win.append(u)
            if len(win) >= self.TUR_INV_N and now - t >= self.TUR_INV_SEC:
                break
        else:
            return                                # henüz yeterince uzun okuma yok
        lo, hi = min(win), max(win)
        if self._inv_ref is None or lo > self._inv_ref:
            self._inv_ref = lo                    # ilk referans / kararlı artış (eşya toplandı)
        elif hi <= self._inv_ref - max(1, int(self.cfg.get("tur_min_slots", 3) or 3)):
            if not self._sell_cand:
                self._sell_cand = {"t": now, "from": self._inv_ref, "to": hi}
            else:
                self._sell_cand["to"] = hi
            self._inv_ref = hi
            self._tur_check(now)
        elif hi < self._inv_ref:
            self._inv_ref = hi                    # 1-2 slotluk kararlı azalma (pot bitti vb.): yeni referans

    def _gold_gain(self, t0, t1):
        """[t0, t1] arasında coin dışı altın artışı (satış)."""
        pts = [(t, g, c) for t, g, c in self._gold_hist if t0 <= t <= t1]
        before = [(t, g, c) for t, g, c in self._gold_hist if t < t0]
        if before:
            pts.insert(0, before[-1])
        if len(pts) < 2:
            return 0
        (ta, ga, ca), (tb, gb, cb) = pts[0], pts[-1]
        return (gb - ga) - (cb - ca)

    def town_list(self):
        """Öğrenilen town konumları. 4.8: bir slotun dibindeki konum town sayılmaz — slotta altın artınca (takas,
        yanlış okuma) slot town diye öğreniliyordu ve orada her envanter oynaması 'Yeni tur' açıyordu."""
        out = []
        for part in re.split(r"[;\n]", self.cfg.get("town_spots") or ""):
            m = re.match(r"\s*(.+?):\s*(\d+)\s*,\s*(\d+)\s*$", part)
            if m:
                z, x, y = m.group(1).strip(), int(m.group(2)), int(m.group(3))
                if not self._near_slot(z, x, y):
                    out.append((z, x, y))
        return out

    def _near_slot(self, zone, x, y):
        """4.8: konum kayıtlı bir slotun ya da şu anki slotun yarıçapı içinde mi?"""
        R = int(self.cfg.get("slot_radius", 150) or 150)
        pts = [(z, sx, sy) for _n, z, sx, sy in core.parse_slots(self.cfg.get("slots", ""))]
        if self.slot_segs:
            g = self.slot_segs[-1]
            pts.append((g["zone"], g["x"], g["y"]))
        return any(core.same_zone(z, zone) and abs(sx - x) + abs(sy - y) <= R for z, sx, sy in pts)

    def _away(self):
        """Town'da mı / slottan uzakta mı (konuma göre) ya da az önce öldü mü?"""
        if time.time() - self._dead_t < 900:
            return "öldün"
        p = self.pos
        if not p:
            return None
        for z, x, y in self.town_list():
            if core.same_zone(z, p[0]) and abs(x - p[1]) + abs(y - p[2]) <= 80:
                return "town"
        if self.slot_segs:
            g = self.slot_segs[-1]
            R = int(self.cfg.get("slot_radius", 150))
            if not core.same_zone(g["zone"], p[0]) or abs(g["x"] - p[1]) + abs(g["y"] - p[2]) > 2 * R:
                return "slottan uzakta"
        return None

    def _tur_check(self, now):
        """Envanter boşaldıysa ve (altın arttı | town'da / slottan uzakta | az önce öldün) -> yeni tur.
        Kanıt 3 dk içinde gelmezse (eşyalar başka çantaya taşındı) aday unutulur."""
        c = self._sell_cand
        if not c or not self.on("tur_auto"):
            return
        gain = self._gold_gain(max(c["t"] - 180, self._gain_from), now)      # 4.8: aynı satış iki kez sayılmaz
        why = None
        if gain >= 10000:
            why = "satış"
        else:
            why = self._away()
        if why:
            self._sell_cand = None
            if now - self.tur_start < (self.TUR_GAP if self.turs else self.TUR_GAP_FIRST):
                # 4.8: tur az önce başladı (town'da ikinci satış / bankaya koyma ya da okuma hatası): yeni tur yok.
                # Satışsa altını biten tura eklenir.
                if why == "satış" and self.turs:
                    self.turs[-1]["sold"] = (self.turs[-1].get("sold") or 0) + gain
                    if self._tur_gold0 is not None:
                        self._tur_gold0 += gain
                    self._gain_from = now
                    self.version += 1
                    self.log("tur", "Satış önceki tura eklendi: altın +%s" % core.fmt_coin(gain))
                return
            self.new_tur(why, auto=True, sold=gain if gain > 0 else 0, learn=(why == "satış"))
        elif now - c["t"] > 180:
            self._sell_cand = None
            self.log("tur", "Envanterde %d → %d slot: satış / town görülmedi, yeni tur başlatılmadı (eşyaları sattıysan "
                            "'Yeni tur')" % (c["from"], c["to"]))

    def tur_items(self, main=None):
        """Bu turda senin aldığın eşyalar {eşya: adet} (değersizler hariç)."""
        main = main or self.main_display()
        ctr = collections.Counter()
        for t, who, label in self.drop_log:
            if t >= self.tur_start and who == main:
                ctr[label] += 1
        return ctr

    def _tur_summary(self, now, prices):
        main = self.main_display()
        items = self.tur_items(main)
        coins = sum(c for t, c in self.coin_log if t >= self.tur_start)
        value = coins + sum(c * prices.get(i, 0) for i, c in items.items())
        return {"start": self.tur_start, "end": None, "drops": sum(items.values()), "value": value, "coins": coins}

    def _value_since(self, t0, main, prices):
        """4.8: t0'dan beri senin kazancın (topladığın coin + aldığın eşyaların değeri; 'value_me' ile aynı hesap)."""
        total = sum(c for t, c in self.coin_log if t >= t0)
        for t, who, label in reversed(self.drop_log):                  # kayıt zaman sırasında: eskiye gelince dur
            if t < t0:
                break
            if who == main and not self.itemdb.junk(label):
                total += prices.get(label, 0)
        return total

    def _prices(self):
        """Kazanç hesabında kullanılan birim değerler. 4.8: 'kazanca dahil değil' işaretli eşyalar girmez."""
        db = self.itemdb
        p = {n: v["price"] for n, v in db.items.items() if v.get("price") and not v.get("noearn")}
        p.update({n: v for n, v in (self.market_item_prices or {}).items() if not db.noearn(n)})
        # 4.8: + seviyesi işaretli droplar ('Ad (+N)'): pazardan geldiyse o; yoksa listedeki seviye fiyatı; o da
        # girilmemişse varsayılan seviyenin fiyatı (hiç değilse eşya değersiz görünmesin)
        for label in self._grade_labels():
            if label not in p and not db.noearn(label):
                v = db.level_price(label) or p.get(db.resolve(label)[0], 0)
                if v:
                    p[label] = v
        p.update({n: v for n, v in (getattr(self, "sale_prices", None) or {}).items() if v})   # 4.8: gerçek satış
        return p

    def _grade_labels(self):
        """Bu takipte + seviyesi işaretlenmiş drop etiketleri ('Raptor (+7)'). Kilit altında çağrılır."""
        db, out = self.itemdb, set()
        for ctr in self.items.values():
            for ik in ctr:
                if ik[0] == "v" and ik[1].endswith(")") and db.resolve(ik[1])[1] is not None:
                    out.add(ik[1])
        return out

    def new_tur(self, reason="elle", auto=False, sold=None, learn=False):
        """Yeni tur: önceki tur kapanır (geçmişte kalır), ekran bundan sonrasını gösterir. Parti üyeleri sıfırlanmaz."""
        now = time.time()
        with self.lock:
            prev = self._tur_summary(now, self._prices())
            g0, g1 = self._tur_gold0, self.gold.get("now")
            if sold is None:
                sold = max(0, (g1 - g0) - prev["coins"]) if g0 is not None and g1 is not None else 0
            prev.update(end=now, reason=reason, sold=sold)
            self.turs.append(prev)
            self._tur_undo = (self.tur_start, self._tur_gold0, now)
            self.tur_start, self._tur_gold0 = now, g1
            self._gain_from = now
            self._sell_cand = None
            self._inv_ref = self.inv.get("used") if self.inv.get("visible") else None
            if learn and self.pos and not self._near_slot(*self.pos):        # 4.8: slotta satış town öğretmez
                z, x, y = self.pos
                if not any(core.same_zone(tz, z) and abs(tx - x) + abs(ty - y) <= 80 for tz, tx, ty in self.town_list()):
                    spots = [s for s in (self.cfg.get("town_spots") or "").split(";") if s.strip()]
                    spots.append("%s:%d,%d" % (z, x, y))
                    self.cfg["town_spots"] = "; ".join(s.strip() for s in spots[-6:])
                    self.town_dirty = True
            self.version += 1
        mins = int((prev["end"] - prev["start"]) // 60)
        self.log("tur", "🛒 Yeni tur (%s) · önceki tur %d dk: %d drop, tahmini %s%s" % (
            {"satış": "eşyalar satıldı", "town": "town'da envanter boşaldı", "öldün": "öldükten sonra envanter boşaldı",
             "slottan uzakta": "slottan ayrılıp envanteri boşalttın", "elle": "elle"}.get(reason, reason),
            mins, prev["drops"], core.fmt_coin(prev["value"]),
            " · satışta altın +%s" % core.fmt_coin(sold) if sold else ""), "notice" if auto else "info")
        return prev

    def undo_tur(self):
        """Son yeni turu geri al (5 dk içinde)."""
        with self.lock:
            u = self._tur_undo
            if not u or time.time() - u[2] > 300 or not self.turs:
                return False
            self.turs.pop()
            self.tur_start, self._tur_gold0 = u[0], u[1]
            self._tur_undo = None
            self.version += 1
        self.log("tur", "Yeni tur geri alındı")
        return True
