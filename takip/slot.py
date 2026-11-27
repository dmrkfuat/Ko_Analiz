# -*- coding: utf-8 -*-
"""Slot (spot): konum satırından slot bölümleri, slot başına kazanç / saat tablosu, yakındaki oyuncular (yabancı
uyarısı, tanıdıklar) ve KS (mob kesme hızı düşüşü) algılama."""
import collections, time

import core


class SlotBolumu(object):
    """Tracker'ın slot, yakındakiler ve KS metotları."""

    # ------------------------------------------- 4.4: yakındaki yabancı oyuncular
    def known_players(self):
        """Tanıdık sayılanlar: kendin, parti üyeleri (tablo / drop satırları / ayar), ayardaki tanıdıklar,
        takip başında etrafta olanlar."""
        with self.lock:
            out = [self.main_display()] if self.main_key else []
            out += core.split_names(self.cfg.get("stranger_known", ""))
            out += core.split_names(self.cfg.get("party_members", ""))
            for sp in self.names.party.spell.values():
                out += list(sp)
            out += self.near_learned
            return out

    def is_known(self, name, known=None):
        known = self.known_players() if known is None else known
        return any(core.same_player(name, k) for k in known)

    @staticmethod
    def _find(name, d):
        for k in d:
            if core.same_player(name, k):
                return k
        return None

    def process_nearby(self, frame):
        """Sol alttaki 'Location' listesini okur; tanımadığın biri yakına gelince (2 okuma üst üste) uyarır.
        Liste görünmüyorsa (sekme kapalı / pencere küçük) hiçbir şey değişmez."""
        if not self.on("stranger_enabled"):
            return
        names = self.nearby_reader.read(frame)
        if not names:
            return
        now = time.time()
        learn = int(self.cfg.get("stranger_learn_sec", 60) or 0)
        repeat = float(self.cfg.get("stranger_repeat_min", 10) or 0) * 60
        with self.lock:
            self.nearby, self.nearby_t = names, now
            self.version += 1
            known = self.known_players()
            if self._near_learn_end is None:
                self._near_learn_end = now + learn
            if now < self._near_learn_end:                   # başlangıç: etrafta olanlar tanıdık
                for n in names:
                    if not self.is_known(n, known):
                        self.near_learned.append(n)
                        known.append(n)
                return
            if self._near_learn_end and self.near_learned:
                self.log("yabanci", "Takip başlarken etrafta olanlar tanıdık sayıldı: %s" % ", ".join(self.near_learned))
            self._near_learn_end = 0.0                        # öğrenme bitti (bir kez yazılır)
            strangers = [n for n in names if not self.is_known(n, known)]
            cnt = {}
            for n in strangers:                              # tek okumalık OCR hatası uyarı çaldırmasın
                k = self._find(n, self._near_cnt)
                cnt[n] = (self._near_cnt.get(k, 0) if k else 0) + 1
            self._near_cnt = cnt
            sure = [n for n, c in cnt.items() if c >= 2]
            new = []
            for n in sure:
                k = self._find(n, self._near_alerted)
                if k is None or now - self._near_alerted[k] >= repeat:
                    new.append(n)
                if k is not None:
                    del self._near_alerted[k]
                self._near_alerted[n] = now
            self.strangers = sure
            self.state["stranger"] = bool(sure)
            # kalabalık spotta art arda mesaj gelmesin: iki uyarı arasında en az 'gap'; arada gelenler biriktirilir
            gap = float(self.cfg.get("stranger_gap_min", 2) or 0) * 60
            self._near_pending = [n for n in self._near_pending if n in sure] + new
            if not self._near_pending or now - self._near_last < gap:
                return
            new, self._near_pending, self._near_last = self._near_pending, [], now
            if new:
                others = [x for x in sure if x not in new]
                every = self.cfg.get("stranger_mode", "ks") == "all"
                self.log("yabanci", "%s: %s  (etrafta %d kişi%s)" % (
                    "YABANCI OYUNCU YAKINDA" if every else "Yakına yabancı geldi", ", ".join(new), len(names),
                    "; diğer yabancılar: " + ", ".join(others) if others else ""), "alarm" if every else "info")

    # ------------------------------------------------- 4.4: konum ve slot
    def process_pos(self, frame):
        """Sol üstteki konumu okur. Tek bir yanlış okuma ('97, 14') sayılmasın: kabul edilen son konuma ya da bir
        önceki okumaya yakınsa (art arda iki tutarlı okuma: yürürken de, ışınlanınca da) kabul edilir."""
        if not self.on("spot_auto"):
            return
        p = core.read_pos(frame)
        if not p or not (0 < p[1] < 5000 and 0 < p[2] < 5000):
            return
        now = time.time()

        def close(a):
            return a and core.same_zone(a[0], p[0]) and abs(a[1] - p[1]) + abs(a[2] - p[2]) <= 60

        with self.lock:
            ok = close(self.pos) or close(self._pos_cand)
            self._pos_cand = p
            if not ok:
                return
            self.pos = p
            self._pos_hist.append((now, p[0], p[1], p[2]))
            self.version += 1

    def _slot_name_for(self, zone, x, y):
        R = int(self.cfg.get("slot_radius", 150))
        best = None
        for name, z, sx, sy in core.parse_slots(self.cfg.get("slots", "")):
            dd = ((sx - x) ** 2 + (sy - y) ** 2) ** 0.5
            if core.same_zone(z, zone) and dd <= R and (best is None or dd < best[0]):
                best = (dd, name)
        return best[1] if best else None

    def _new_slot(self, zone, x, y, now):
        """Bilinmeyen yer: ad = orada kesilen mobun adı ('Uruk Tron', aynı mobun ikinci yeri 'Uruk Tron 2').
        Adı Ayarlar > Slotlar'dan değiştirilebilir."""
        slots = core.parse_slots(self.cfg.get("slots", ""))
        used = {s[0].casefold() for s in slots}
        mobs = collections.Counter(m for t, m in self._mob_hist if now - t <= 900)
        base = mobs.most_common(1)[0][0] if mobs else zone
        name, i = base, 2
        while name.casefold() in used:
            name = "%s %d" % (base, i)
            i += 1
        slots.append((name, zone, x, y))
        self.cfg["slots"] = core.format_slots(slots)
        self.slots_dirty = True
        return name

    def _farm_events(self, a, b):
        """4.8: [a, b] aralığında kesilen mob sayısı (slot algılama için). Coin satırı her mob için gelir; coin
        vermeyen moblarda (ör. seviyesi çok düşük mob) coin satırı hiç gelmez, o zaman kendi aldığın eşyalar sayılır
        (1,5 sn içinde gelenler tek mob). Eskiden yalnız coin sayıldığı için bu yerler hiç slot olmuyordu."""
        kills = sum(1 for t in self.kill_times if a <= t <= b)
        loot, nxt = 0, None
        for t in reversed(self.loot_times):
            if t < a:
                break
            if t <= b and (nxt is None or nxt - t > 1.5):
                loot += 1
            if t <= b:
                nxt = t
        return max(kills, loot)

    def _update_slot(self, now):
        """Son 3 dk'da hep aynı yerdeysen (yarıçap içinde) ve mob kestiysen burası bir slottur. Kasabaya gidiş
        gibi mob kesilmeyen yerler slot sayılmaz; o süre mevcut slotta kalır."""
        # ilk slot 90 sn'de (Spot kutusu çabuk dolsun); slot değişimi 3 dk (kısa yürüyüşler slot değiştirmesin)
        win = 90 if self.slot is None else 180
        pts = [p for p in self._pos_hist if now - p[0] <= win]
        if len(pts) < 6 or now - pts[0][0] < win * 0.6:
            return
        zone = collections.Counter(p[1] for p in pts).most_common(1)[0][0]
        xs = sorted(p[2] for p in pts if p[1] == zone)
        ys = sorted(p[3] for p in pts if p[1] == zone)
        if len(xs) < 0.8 * len(pts):
            return
        mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
        R = int(self.cfg.get("slot_radius", 150))
        far = sum(1 for p in pts if p[1] != zone or abs(p[2] - mx) + abs(p[3] - my) > R)
        if far > 0.2 * len(pts):
            return                                            # yürüyor / yer değiştiriyor
        # yalnızca BU YERE vardıktan sonra kesilen moblar (kasabaya gelmeden önceki kesimler kasabayı slot yapmasın)
        arrived = next((p[0] for p in pts if p[1] == zone and abs(p[2] - mx) + abs(p[3] - my) <= R), now)
        if self._farm_events(arrived, now) < (2 if self.slot is None else 3):
            return                                            # burada mob kesilmiyor (kasaba, bekleme)
        name = self._slot_name_for(zone, mx, my)
        if name is None:
            name = self._new_slot(zone, mx, my, now)
        if name == self.slot:
            return
        prev = self.slot
        # slota geçiş: bu yerde ilk görüldüğün an (ilk slot: takibin başı)
        start = self.started if prev is None else arrived
        self.slot = name
        self.slot_segs.append({"name": name, "start": start, "zone": zone, "x": mx, "y": my})
        if self.on("spot_auto"):
            self.cfg["spot"] = name
        self.version += 1
        self.log("bilgi", ("Slot: %s (%s %d, %d)" % (name, zone, mx, my)) if prev is None else
                 "Slot değişti: %s → %s (%s %d, %d)" % (prev, name, zone, mx, my))

    def slot_stats(self, prices=None, main=None):
        """Slot başına: süre, mob, coin, eşyalar, kazanç (rapor ve geçmiş için)."""
        segs = self.slot_segs
        if not segs:
            return []
        end_all = self.ended or time.time()
        total = max(1.0, end_all - self.started)
        act = self.active_seconds()
        prices = prices or {}
        main = main or self.main_display()
        out = []
        for i, g in enumerate(segs):
            a = g["start"]
            b = segs[i + 1]["start"] if i + 1 < len(segs) else end_all
            kills = sum(1 for t in self.kill_times if a <= t < b)
            coins = sum(c for t, c in self.coin_log if a <= t < b)
            items = collections.defaultdict(collections.Counter)
            for t, who, label in self.drop_log:
                if a <= t < b and not self.itemdb.junk(label):
                    items[who][label] += 1
            val_main = coins + sum(c * prices.get(l, 0) for l, c in items.get(main, {}).items())
            # 4.8: üyelerin coini (her biri katıldığından beri) slotlara senin coinin oranında dağıtılır
            share = sum(self.coins_member.values()) / float(self.coins) if self.coins and self.coins_shared else 0
            val_all = coins * (1 + share) + sum(c * prices.get(l, 0) for ctr in items.values() for l, c in ctr.items())
            # 4.8: üyelerin coin payı bu slota da senin coinin oranında (gün / hafta özetinde diğer hesaplar için)
            mc = {n: int(round(c * coins / float(self.coins))) for n, c in self._member_coins().items()
                  if c} if self.coins and self.coins_shared else {}
            out.append({"name": g["name"], "start": a, "end": b, "sec": int(act * (b - a) / total),
                        "pot_cost": self.pot_cost(a, b), "pots_used": self.pots_used_between(a, b),
                        "zone": g["zone"], "x": g["x"], "y": g["y"], "kills": kills, "coins": coins,
                        "items": {w: dict(c) for w, c in items.items()}, "value_main": val_main, "value_total": val_all,
                        "member_coins": mc})
        return out

    def slot_hours(self, seg):
        """Geçmiş/Analiz için bir slotun saat saat coin / mob / eşyaları (hours_detail biçiminde)."""
        a, b = seg["start"], seg["end"]
        n = int((b - a) // 3600) + 1
        hours = [{"coin": 0, "kills": 0, "items": {}} for _ in range(n)]
        for t, c in self.coin_log:
            if a <= t < b:
                hours[int((t - a) // 3600)]["coin"] += c
        for t in self.kill_times:
            if a <= t < b:
                hours[int((t - a) // 3600)]["kills"] += 1
        for t, who, label in self.drop_log:
            if a <= t < b and not self.itemdb.junk(label):
                d = hours[int((t - a) // 3600)]["items"].setdefault(who, {})
                d[label] = d.get(label, 0) + 1
        return hours

    def ks_rate(self, now=None):
        """KS için mob hızı: (son pencerede kesilen, normal hızla beklenen). Normal hız: pencereden önceki en çok
        60 dakika 5'er dakikalık dilimlere bölünüp dilimlerin MEDYANından (önceki bir KS / ölüm gibi kısa bir düşüş
        normali aşağı çekmesin). En az 30 dk veri gerekir; yoksa None (takibin ilk ~45 dk'sı)."""
        now = now or time.time()
        W = int(self.cfg.get("ks_window_min", 15) or 15) * 60
        C = 300
        b1 = now - W
        n = min(12, int((b1 - self.started) // C))
        if n < 6:
            return None
        chunks = [0] * n
        recent = 0
        for t in self.kill_times:
            if b1 < t <= now:
                recent += 1
            elif t <= b1:
                i = int((b1 - t) // C)
                if i < n:
                    chunks[i] += 1
        if sum(chunks) < 30:
            return None
        chunks.sort()
        mid = n // 2
        med = chunks[mid] if n % 2 else (chunks[mid - 1] + chunks[mid]) / 2.0
        return recent, med * float(W) / C

    def recent_strangers(self, now=None, within=300):
        """Son 'within' saniyede yakında görülmüş yabancılar."""
        now = now or time.time()
        return [n for n, t in self._near_alerted.items() if now - t <= within]

    def _check_ks(self, now):
        r = self.ks_rate(now)
        pct = int(self.cfg.get("ks_drop_pct", 60)) / 100.0
        W = int(self.cfg.get("ks_window_min", 15) or 15)
        near = self.recent_strangers(now)
        busy = self.paused or self.state["dead"] or self.state["dc"] or self.state["game"]
        if not self.state["ks"]:
            # KS'de moblar yine kesilir, sadece daha az. Son 5 dk'da neredeyse hiç mob yoksa (kasabaya gidildi,
            # takıldı, öldü) bu KS değil, takılma uyarısının işi: hız 0'a inerken %60 bandından geçmesi alarm çaldırmasın.
            last5 = sum(1 for t in self.kill_times if now - 300 < t <= now) if r else 0
            alive = r and last5 >= 0.2 * r[1] * 300.0 / (W * 60)
            if r and near and not busy and alive and r[1] >= 10 and 0.2 * r[1] <= r[0] < pct * r[1]:
                self.state["ks"] = True
                self.log("yabanci", "KS OLABİLİR: son %d dk'da %d mob kesildi (normalde ~%d, %%%d düştü) — yakında "
                                    "yabancı: %s" % (W, r[0], round(r[1]), round(100 * (1 - r[0] / r[1])), ", ".join(near)),
                         "alarm")
        elif not r or busy:
            self.state["ks"] = False
        elif r[0] >= min(1.0, pct + 0.15) * r[1]:
            self.state["ks"] = False
            self.log("yabanci", "Kazanç normale döndü (son %d dk'da %d mob, normalde ~%d)" % (W, r[0], round(r[1])))
        elif not near:
            self.state["ks"] = False
            self.log("yabanci", "Yabancılar gitti (son %d dk'da %d mob, normalde ~%d)" % (W, r[0], round(r[1])))

    def add_known(self, names):
        """Telegram /tanidik ya da arayüzden: adları tanıdıklara ekler (ayar kaydı çağırana ait).
        names: 'Ad', 'Ad1, Ad2' ya da 'hepsi' (şu an yakındaki bütün yabancılar). Dönüş: eklenen adlar."""
        with self.lock:
            if (names or "").strip().lower() in ("hepsi", "tumu", "tümü", "all"):
                todo = list(self.strangers)
            else:
                todo = [n for n in (core._clean_name(x) for x in core.split_names(names)) if len(n) >= 3]
            cur = core.split_names(self.cfg.get("stranger_known", ""))
            for name in todo:
                if not any(core.same_player(name, k) for k in cur):
                    cur.append(name)
                self.strangers = [s for s in self.strangers if not core.same_player(s, name)]
                self._near_pending = [s for s in self._near_pending if not core.same_player(s, name)]
                for s in [s for s in self._near_alerted if core.same_player(s, name)]:
                    del self._near_alerted[s]
            self.cfg["stranger_known"] = ", ".join(cur)
            self.state["stranger"] = bool(self.strangers)
            self.version += 1
            return todo
