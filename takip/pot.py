# -*- coding: utf-8 -*-
"""Pot ve karakter durumu: envanterdeki pot adetleri (onaylı okuma), harcanan pot ve masrafı, bitiş tahmini,
kendi can / mana ve ağırlık uyarıları."""
import collections, time

import core
import detectors
from takip.ortak import trend_eta


class PotBolumu(object):
    """Tracker'ın pot, kendi can / mana ve ağırlık metotları."""

    def process_self(self, frame):
        if not self.on("self_enabled"):
            return
        v = core.read_fracs(frame)
        if not v:
            return
        with self.lock:
            hp = v[0]
            mp = v[1] if len(v) > 1 else None
            self.self_st = {"hp": hp, "mp": mp, "t": time.time()}
            self.version += 1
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
        Dönüş: şu an kabul edilmiş değer (henüz yoksa None)."""
        cur = self.pots.get(name)
        if v == cur:
            self._pot_cand.pop(name, None)
            return cur
        if cur is not None and cur * 0.85 - 2 <= v < cur:
            self._pot_spent(name, cur - v)
            self.pots[name] = v
            self._pot_cand.pop(name, None)
            return v
        cv, cnt = self._pot_cand.get(name, (None, 0))
        cnt = cnt + 1 if cv == v else 1
        self._pot_cand[name] = (v, cnt)
        jump = cur is not None and (v < cur * 0.5 or v > max(cur, 1) * 3)
        if cnt >= (3 if jump else 2):
            if cur is not None and v > cur:
                self.pot_hist[name].clear()              # pot alındı: tüketim hızı yeniden ölçülsün
            elif cur is not None and v < cur and not jump:
                self._pot_spent(name, cur - v)           # 4.6: büyük sıçrama (bankaya koyma, okuma hatası) sayılmaz
            self.pots[name] = v
            self._pot_cand.pop(name, None)
            return v
        return cur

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
                    self.pots[name] = v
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
