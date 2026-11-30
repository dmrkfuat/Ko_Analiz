# -*- coding: utf-8 -*-
"""Pot ve karakter durumu: envanterdeki pot adetleri (onaylı okuma), harcanan pot ve masrafı, bitiş tahmini,
kendi can / mana ve ağırlık uyarıları."""
import collections, time

import core
import detectors
from takip.ortak import trend_eta


class PotBolumu(object):
    """Tracker'ın pot, kendi can / mana ve ağırlık metotları."""

    HP_ZERO_N = 4             # 4.8: can art arda bu kadar okumada 0 ise (≈ 8 sn) karakter ölü sayılır

    def process_self(self, frame):
        if not self.on("self_enabled"):
            if self._dead["can"]:
                with self.lock:
                    self._dead_src("can", False, time.time())
            return
        v = core.read_fracs(frame)
        if not v:
            return
        with self.lock:
            hp = v[0]
            mp = v[1] if len(v) > 1 else None
            self.self_st = {"hp": hp, "mp": mp, "t": time.time()}
            self.version += 1
            # 4.8 (birleştirme): can 0 okunuyorsa karakter ölüdür — ekranda ölüm yazısı görünmese de (uyarı bölgesi
            # kaymış, yazı kapatılmış). Engin'in programındaki ikinci kaynak; bizde can SAYISINDAN okunur (bar değil:
            # 30.11 ölçümünde sayı okuması kesin, bar yüzdesi görüntülerin %5'inde yanlıştı). Tek okuma yetmez: aynı
            # ölçümde 556 görüntünün 1'inde can yanlışlıkla 0 okundu.
            if hp[1] > 0 and hp[0] == 0:
                self._hp_zero, self._hp_alive = self._hp_zero + 1, 0
                if self._hp_zero >= self.HP_ZERO_N:
                    self._dead_src("can", True, time.time())
            elif hp[0] > 0:
                self._hp_zero, self._hp_alive = 0, self._hp_alive + 1
                if self._hp_alive >= 2:
                    self._dead_src("can", False, time.time())
            # 4.7.4: kendi can eşiği uyarısı kaldırıldı (kullanıcı isteği); can okunup gösterilmeye devam eder
            mthr = int(self.cfg.get("self_mp_pct", 0) or 0)
            if mthr and mp:
                pct = 100.0 * mp[0] / mp[1]
                self._low_alarm("self_mp", pct < mthr, pct >= mthr + 10, "mana",
                                "MANA AZ: %%%d (%d/%d)" % (pct, mp[0], mp[1]), "Mana düzeldi (%%%d)" % pct)

    def process_weight(self, frame):
        if not self.on("weight_enabled"):
            return
        v = core.read_fracs(frame, psm=7)
        if not v:
            return
        cur, mx = v[0]
        with self.lock:
            self.weight = (cur, mx)
            now = time.time()
            if self.weight_hist and cur < self.weight_hist[-1][1] - 20:
                self.weight_hist.clear()
            self.weight_hist.append((now, cur))
            self.version += 1
            lim = int(self.cfg.get("weight_pct", 95))
            pct = 100.0 * cur / mx
            self._low_alarm("weight", pct >= lim, pct < lim - 3, "agirlik",
                            "AĞIRLIK DOLMAK ÜZERE: %%%d (%s/%s)" % (pct, cur, mx), "Ağırlık azaldı (%%%d)" % pct)

    def _pot_eta(self, name, n, every, now):
        """(saatlik kullanım, kalan sn). Kullanım süresi bilinen (Wolf=2 dk, Genie=120 dk): adet × süre;
        diğerleri: ölçülen tüketim hızından."""
        m = every.get(name.lower())
        if m:
            return 60.0 / m, n * m * 60.0
        return trend_eta(self.pot_hist[name], now, 0, rising=False)

    def _pot_confirm(self, name, v):
        """Okunan pot adedinin kabulü (yanlış okumaya karşı):
        - olağan tüketim (en fazla %15 + 2 adet azalma, ör. 100 -> 99) hemen kabul edilir: pot sürekli azalırken
          art arda aynı değer gelmeyebilir (4.3 düzeltmesi: eskiden sayı eski değerde takılı kalıyordu);
        - artış (pot alımı) ve diğer değişimler art arda 2 kez aynı okunmalı;
        - büyük sıçrama (yarısından aza düşme ya da 3 katından fazla artma, ör. 81 -> 8) art arda 3 kez.
        4.8: adet POT_UNDO_WIN içinde eski düzeyine dönerse aradaki değişim okuma hatasıdır (imleç / araç ipucu
        rakamın üstündeyken '30' -> '20'): harcama geri alınır ya da hiç sayılmaz (_pot_down / _pot_up).
        Dönüş: şu an kabul edilmiş değer (henüz yoksa None)."""
        cur = self.pots.get(name)
        if v == cur:
            self._pot_cand.pop(name, None)
            return cur
        now = time.time()
        if cur is not None and cur * 0.85 - 2 <= v < cur:
            self._pot_down(name, cur, v, now)
            self._pot_cand.pop(name, None)
            return v
        cv, cnt = self._pot_cand.get(name, (None, 0))
        cnt = cnt + 1 if cv == v else 1
        self._pot_cand[name] = (v, cnt)
        jump = cur is not None and (v < cur * 0.5 or v > max(cur, 1) * 3)
        if cnt >= (3 if jump else 2):
            if cur is not None and v > cur:
                self._pot_up(name, cur, v, now)
            elif cur is not None and v < cur and not jump:
                self._pot_down(name, cur, v, now)
            else:
                self._pot_set(name, v, now)          # 4.6: büyük sıçrama (bankaya koyma, okuma hatası) sayılmaz
            self._pot_cand.pop(name, None)
            return v
        return cur

    POT_UNDO_WIN = 180.0        # 4.8: bu sürede eski düzeyine dönen adet değişimi okuma hatası sayılır (sn)

    def _pot_set(self, name, v, now):
        self.pots[name] = v
        self._pot_trail[name].append((now, v))

    def _pot_high(self, name, now):
        """4.8: son POT_UNDO_WIN sn'de kabul edilen en yüksek adet (pencerenin başındaki adet dahil)."""
        hi = None
        for t, v in self._pot_trail.get(name, ()):
            if now - t > self.POT_UNDO_WIN:
                hi = v                                   # pencereden önceki son adet: pencerenin başındaki düzey
            else:
                hi = v if hi is None else max(hi, v)
        return hi

    def _pot_down(self, name, cur, v, now):
        """Kabul edilen azalma = harcama. 4.8: hemen önceki artış okuma hatasıysa (adet artıştan önceki düzeyine
        döndü, ör. 62 -> '72' -> 62) yalnız o düzeyin altına inen kısım harcamadır."""
        spent = cur - v
        rise = self._pot_rise.pop(name, None)
        if rise and now - rise[0] <= self.POT_UNDO_WIN and abs(v - rise[1]) <= max(2, int(rise[1] * 0.05)):
            spent = max(0, rise[1] - v)
        self._pot_spent(name, spent)
        self._pot_set(name, v, now)

    def _pot_up(self, name, cur, v, now):
        """Kabul edilen artış. Son POT_UNDO_WIN sn'deki en yüksek adeti aşmıyorsa eski düzeyine dönmüştür (okuma
        hatası geçti: 62 -> '52' -> 62, ya da örtü kalktı): o arada sayılan harcama geri alınır, alım sayılmaz.
        Aşıyorsa pot alımıdır (ya da yanlış okunan artış: geri inerse _pot_down harcama saymaz)."""
        hi = self._pot_high(name, now)
        if hi is not None and v <= hi:
            self._pot_refund(name, v - cur, now)
        else:
            self.pot_hist[name].clear()                  # pot alındı: tüketim hızı yeniden ölçülsün
            self._pot_rise[name] = (now, cur)
        self._pot_set(name, v, now)

    POT_ONE_BY_ONE = ("genie hammer",)      # tek tek harcanan (bir okumada 2+ azalamaz) potlar

    def _pot_fix_old(self):
        """4.8: onceki surumun kaydindan devam (guncelleme): eski kural yanlis okumayi harcama sayiyordu. Tek tek
        harcanan potta (Genie Hammer) bir okumada 2+ adetlik 'harcama' okuma hatasidir ('30' -> '20'): kayittan
        cikarilir, toplam duzeltilir. Bir kez calisir (yeni kayitlarda 'pot_fix' isareti var)."""
        keep, cut = [], collections.Counter()
        for t, k, n in self.pot_use_log:
            if k.lower() in self.POT_ONE_BY_ONE and n >= 2:
                cut[k] += n
            else:
                keep.append((t, k, n))
        if not cut:
            return
        self.pot_use_log = collections.deque(keep, maxlen=self.pot_use_log.maxlen)
        for k, n in cut.items():
            left = self.pots_used.get(k, 0) - n
            if left > 0:
                self.pots_used[k] = left
            else:
                self.pots_used.pop(k, None)
        self._pot_fixed = dict(cut)

    def _pot_refund(self, name, n, now):
        """4.8: son POT_UNDO_WIN sn'de sayılan harcamadan en fazla n adedi geri alır (en yeniden). Dönüş: geri alınan."""
        log, i, back = self.pot_use_log, len(self.pot_use_log) - 1, 0
        while n > back and i >= 0 and now - log[i][0] <= self.POT_UNDO_WIN:
            t, k, c = log[i]
            if k == name and c > 0:
                d = min(c, n - back)
                back += d
                if c - d:
                    log[i] = (t, k, c - d)
                else:
                    del log[i]
            i -= 1
        if back:
            self.pots_used[name] -= back
            if self.pots_used[name] <= 0:
                del self.pots_used[name]
        return back

    def _pot_spent(self, name, n):
        if n > 0 and not self.paused:
            self.pots_used[name] += n
            self.pot_use_log.append((time.time(), name, n))

    def pot_prices(self):
        """4.6: pot fiyatları {'1920 mp': 1500, ...}. 4.6.4: pazar fiyatları (takip başında sabitlenir) +
        ayardaki fiyatlar (elle yazılan önceliklidir)."""
        pr = dict(self.market_prices or {})
        pr.update(core.parse_thresholds(self.cfg.get("pots_price", "")))
        return pr

    def pots_used_between(self, a, b):
        """4.6.6: [a, b) aralığında harcanan adetler {pot adı: adet} (slot kaydı için)."""
        out = collections.Counter()
        for t, k, n in self.pot_use_log:
            if a <= t < b:
                out[k] += n
        return dict(out)

    def pot_cost(self, a=None, b=None):
        """Harcanan potların değeri (a-b zaman aralığında; verilmezse tamamı)."""
        pr = self.pot_prices()
        if not pr:
            return 0
        if a is None:
            return sum(n * pr.get(k.lower(), 0) for k, n in self.pots_used.items())
        return sum(n * pr.get(k.lower(), 0) for t, k, n in self.pot_use_log if a <= t < b)

    def process_pots(self, frame):
        """4.2: 'potlar' klasöründeki pot simgeleri TÜM karede aranır (bölge çizmek gerekmez), adetleri okunur.
        Envanter kapalıysa potlar görünmez: son okunan değerler kalır."""
        if not self.on("pots_enabled"):
            return
        if self.pot_reader is None:
            self.pot_reader = detectors.PotReader(core.POT_DIRS)
        res = self.pot_reader.read(frame)
        seen = {k: v for k, v in res.items() if v is not None}
        if not seen:
            return
        now = time.time()
        with self.lock:
            for name in res:
                self.pots.setdefault(name, None)
            accepted = {}
            rebase = getattr(self.pot_reader, "rebase", None) or set()
            for name, v in seen.items():
                if name in rebase:
                    # 4.8: bir yığın uzun süre görünmedi (pencere örttü / çanta kapandı): yeni toplam harcama
                    # sayılmadan alınır; yığın yeniden görününce artış da pot alımı gibi kabul edilir
                    self._pot_set(name, v, now)
                    self._pot_rise.pop(name, None)
                    self._pot_cand.pop(name, None)
                    self.pot_hist[name].clear()
                    accepted[name] = v
                    continue
                n = self._pot_confirm(name, v)
                if n is not None:
                    accepted[name] = n
            # 4.6.3: biten eşyanın slotu envanterden kalkar (ör. son Genie Hammer): 0 sayılır, son adetler harcama.
            # 4.6.7: yalnızca son görüldüğü slot gerçekten BOŞSA (art arda 2 okuma, ~20 sn). Slotun üstü örtülüyse
            # (araç ipucu, başka pencere) eski değer kalır (4.6.3-4.6.6'da '0 kaldı' diye yanlış uyarıyordu).
            gone = getattr(self.pot_reader, "gone", None)
            if gone is not None:
                for name in res:
                    if name in gone and self.pots.get(name):
                        self._pot_absent[name] += 1
                        if self._pot_absent[name] >= self.POT_GONE_READS:
                            n = self._pot_confirm(name, 0)
                            if n is not None:
                                accepted[name] = n
                    else:
                        self._pot_absent[name] = 0
            self.pots_t = time.time()
            self.version += 1
            for name, n in accepted.items():
                self.pot_hist[name].append((now, n))
            # 4.8: pot eşiği ve 'bitmeden uyar' kaldırıldı (kullanıcı isteği): potlar yalnız okunur / gösterilir
            self.state["pot"] = False

    POT_GONE_READS = 2          # 4.6.7: slotu art arda bu kadar okuma boş olan pot bitti sayılır (~10 sn'de bir okunur)
