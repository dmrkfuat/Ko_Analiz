# -*- coding: utf-8 -*-
"""Takibe devam: süren takibi dışa yazma / geri yükleme (devam.json, güncellemede) ve önceki sürümün geçmiş
kaydından (gecmis.json + rapor) devam durumu kurma."""
import collections, datetime, re, time

import core
from takip.ortak import MAIN


class DevamBolumu(object):
    """Tracker'ın dışa yazma / geri yükleme metotları."""

    # ------------------------------------------------- 4.8: takibe devam (güncelleme / yeniden başlatma)
    STATE_VER = 1

    def export_state(self, now=None):
        """Takibin sürmesi için gereken her şey (JSON'a yazılabilir). Güncellemede kaydedilir; yeni süreç
        import_state ile kaldığı yerden sürdürür (rapor / geçmiş / 'Takip bitti' yalnız takip gerçekten bitince)."""
        now = now or time.time()
        with self.lock:
            main = self.main_display()
            items = []
            for nk, ctr in self.items.items():
                is_main = nk in (MAIN, self.main_key)
                who = main if is_main else self.names.display(nk)
                for ik, c in ctr.items():
                    if c:
                        items.append([who, is_main, self.itemsb.display(ik), int(c)])
            return {
                "v": self.STATE_VER, "saved": now, "main": main,
                "started": self.started, "active": self.active_seconds(now),
                "coins": self.coins, "coin_lines": self.coin_lines, "coin_cut": self.coin_cut, "coin_bad": self.coin_bad,
                "kills": self.kills, "kills_drop": self.kills_drop, "kills_hit": self.kills_hit,
                "hourly_coin": {str(k): int(v) for k, v in self.hourly_coin.items()},
                "hourly_kills": {str(k): int(v) for k, v in self.hourly_kills.items()},
                "items": items,
                "drop_log": [list(x) for x in self.drop_log],
                "esya_soru": [dict(q) for q in self.item_questions],          # 4.8
                "esya_soru_gorulen": [list(k) for k in self._item_q_seen],
                "satis": dict(self.sale_prices),
                "goal_hit": bool(self.goal_hit),                              # 4.8: oturum hedefi haberi verildi
                "kill_times": list(self.kill_times), "coin_log": [list(x) for x in self.coin_log],
                "loot_times": list(self.loot_times),
                "coins_shared": self.coins_shared,
                "coins_member": {self.names.display(("p", k)): int(c) for k, c in self.coins_member.items() if c},
                "pots_used": {k: int(n) for k, n in self.pots_used.items() if n},
                "pot_use_log": [list(x) for x in self.pot_use_log],
                "pot_fix": 1,                                  # 4.8: pot harcamasi yeni kuralla sayildi
                "gold_start": self.gold.get("start"),
                "events": [list(e) for e in self.events],
                "mobs": dict(self.mobs),
                "slot_segs": [dict(g) for g in self.slot_segs], "slot": self.slot,
                "party_timeline": [[t, list(n)] for t, n in self.party_timeline],     # 4.8: ortak drop
                "loot_marks": [list(m) for m in self.loot_marks],                     # 4.8: ortak loot kararları
                "alt_map": list(self._alt) if self._alt else None,                    # 4.8: yan hesap dönüşümü
                "turs": [dict(t) for t in self.turs], "tur_start": self.tur_start,
                "carried": list(self.carried),
                "approx_until": self.approx_until,
            }

    def _key_for(self, who, is_main):
        """Kayıttaki görünen ad -> kişi anahtarı (sen ya da parti üyesi)."""
        if is_main or (who and who == self.main_display()):
            return self.main_key or MAIN
        k = self.names.find(who)
        if k:
            return k
        keys = self.names.add_party([who])
        return ("p", keys[0]) if keys else None

    def import_state(self, st, now=None):
        """export_state'in (ya da geçmiş kaydından kurulan durumun) sürdürülmesi. Aradaki süre (güncelleme,
        yeniden açılış) duraklama sayılır: aktif süre kaldığı yerden devam eder."""
        now = now or time.time()
        with self.lock:
            self.started = float(st["started"])
            self.paused_total = max(0.0, (now - self.started) - float(st.get("active") or 0))
            self.ended = None
            for k in ("coins", "coin_lines", "coin_cut", "coin_bad", "kills", "kills_drop", "kills_hit", "coins_shared"):
                setattr(self, k, int(st.get(k) or 0))
            self.hourly_coin = collections.Counter({int(k): int(v) for k, v in (st.get("hourly_coin") or {}).items()})
            self.hourly_kills = collections.Counter({int(k): int(v) for k, v in (st.get("hourly_kills") or {}).items()})
            self.items = collections.defaultdict(collections.Counter)
            for who, is_main, label, c in st.get("items") or []:
                # 4.8: + seviyesi etiketi ('Raptor (+7)') ad eşleştirmesine girmez (yoksa 'Raptor'a bağlanırdı)
                nk = self._key_for(who, is_main)
                ik = ("v", label) if self.itemdb.resolve(label)[1] is not None else self.itemsb.resolve(label)
                if nk and ik:
                    self.items[nk][ik] += int(c)
            self.drop_log = collections.deque((tuple(x) for x in st.get("drop_log") or []), maxlen=self.drop_log.maxlen)
            self.item_questions = [dict(q) for q in st.get("esya_soru") or [] if isinstance(q, dict) and q.get("name")]
            self._item_q_seen = set(tuple(k) for k in st.get("esya_soru_gorulen") or [] if len(k) == 2)
            self.sale_prices = {str(k): int(v) for k, v in (st.get("satis") or {}).items() if v}
            self.goal_hit = bool(st.get("goal_hit"))
            self.kill_times = collections.deque(st.get("kill_times") or [], maxlen=self.kill_times.maxlen)
            self.coin_log = collections.deque((tuple(x) for x in st.get("coin_log") or []), maxlen=self.coin_log.maxlen)
            self.loot_times = collections.deque(st.get("loot_times") or [], maxlen=self.loot_times.maxlen)
            self.coins_member = collections.Counter()
            for n, c in (st.get("coins_member") or {}).items():
                nk = self._key_for(n, False)
                if nk and nk[0] == "p":
                    self.coins_member[nk[1]] += int(c)
            self.pots_used = collections.Counter({k: int(n) for k, n in (st.get("pots_used") or {}).items()})
            self.pot_use_log = collections.deque((tuple(x) for x in st.get("pot_use_log") or []),
                                                 maxlen=self.pot_use_log.maxlen)
            if not st.get("pot_fix"):
                self._pot_fix_old()
            if st.get("gold_start") is not None:
                self.gold["start"] = int(st["gold_start"])          # şimdiki altın yeniden okunur
            self.events = [list(e) for e in st.get("events") or []]
            self.mobs = collections.Counter(st.get("mobs") or {})
            self.slot_segs = [dict(g) for g in st.get("slot_segs") or []]
            self.party_timeline = [(float(t), list(n)) for t, n in st.get("party_timeline") or []]   # 4.8
            self.loot_marks = [(float(m[0]), bool(m[1]), str(m[2]), str(m[3])) for m in st.get("loot_marks") or []]
            if st.get("alt_map"):
                self._alt = tuple(st["alt_map"])
            self.slot = st.get("slot")
            if self.slot and self.on("spot_auto"):
                self.cfg["spot"] = self.slot
            self.turs = [dict(t) for t in st.get("turs") or []]
            # 4.8: 'Bu tur' görünümü tur_start'tan sonrasını gösterir. Biten tur yoksa tur takibin tamamıdır: tur_start
            # = takibin başı (eskiden yeniden açılış anında kalıyordu, ekranda yalnız ondan sonrası görünüyordu)
            self.tur_start = float(st["tur_start"]) if self.turs and st.get("tur_start") else self.started
            self.carried = list(st.get("carried") or [])
            self.approx_until = float(st.get("approx_until") or 0)
            self.last_gain_t = now
            self.version += 1


def parse_coin(text):
    """'2M 230K' / '296K' / '1428' (fmt_coin) -> sayı; okunamazsa None."""
    t = (text or "").replace(".", "").strip()
    m = re.fullmatch(r"(?:(\d+)M)?\s*(?:(\d+)K)?\s*(\d+)?", t)
    if not t or not m or not any(m.groups()):
        return None
    a, b, c = (int(x) if x else 0 for x in m.groups())
    return a * 1000000 + b * 1000 + c


def report_extras(text):
    """4.8: rapor metninden geçmiş kaydında olmayanlar: altının başlangıcı ve üyelerin coin payı (yuvarlanmış)."""
    out = {"gold_start": None, "member_coins": {}}
    who = None
    party = False                                   # 4.8: 'Parti coin'i (partide ortak ...):' bölümünün içinde
    for ln in (text or "").splitlines():
        m = re.match(r"^Altın\s*:\s*([\d.]+)\s*→", ln)
        if m:
            out["gold_start"] = int(m.group(1).replace(".", ""))
            continue
        if ln.startswith("Parti coin'i (partide ortak"):
            party, who = True, None
            continue
        if party:
            m = re.match(r"^\s+(\S+(?: \S+)?)\s{2,}(\S.*)$", ln)   # '   193K      NaughtyHunter, SilentBoss'
            v = parse_coin(m.group(1)) if m else 0
            if v:
                for n in m.group(2).split(", "):
                    if n.strip():
                        out["member_coins"][n.strip()] = v
                continue
            party = False
        m = re.match(r"^(\S.*?)\s{3,}\(\d+ eşya\)", ln)
        if m:
            who = m.group(1).strip()
            continue
        m = re.match(r"^\s+(.+?) Coin\s+\(partide ortak", ln)
        if m and who:
            v = parse_coin(m.group(1))
            if v:
                out["member_coins"][who] = v
    return out


def state_from_history(parts, report_text="", now=None):
    """4.8: önceki sürümün güncellemede bitirip geçmişe yazdığı takip parçalarından (aynı rapora ait kayıtlar) devam
    durumu. Toplamlar birebir; drop / mob zamanları saat içinde eşit dağıtılır (kayıtta saat saat tutulur)."""
    parts = sorted(parts, key=lambda p: p.get("start", 0))
    start = parts[0]["start"]
    ex = report_extras(report_text)
    items = collections.Counter()
    drop_log, kill_times, coin_log = [], [], []
    hourly_coin, hourly_kills = collections.Counter(), collections.Counter()
    pots, pot_log, mobs, events = collections.Counter(), [], collections.Counter(), []
    mc = collections.Counter()
    main = parts[-1].get("main") or ""
    for p in parts:
        a, b = p["start"], max(p["start"] + 1, p.get("end") or p["start"] + 1)
        for who, ctr in (p.get("items") or {}).items():
            for label, c in ctr.items():
                items[(who, label)] += c
        hours = p.get("hours") or []
        if not hours:
            hours = [{"coin": p.get("coins", 0), "kills": p.get("kills", 0), "items": p.get("items") or {}}]
        span = (b - a) / float(len(hours)) if len(hours) > 1 else min(3600.0, b - a)
        for i, h in enumerate(hours):
            h0 = a + i * 3600.0 if len(hours) > 1 else a
            h1 = min(b, h0 + (3600.0 if len(hours) > 1 else span))
            w = max(1.0, h1 - h0)
            ev = [(who, label) for who, ctr in (h.get("items") or {}).items() for label, c in ctr.items()
                  for _ in range(int(c))]
            for j, (who, label) in enumerate(ev):
                drop_log.append((h0 + (j + 0.5) * w / len(ev), who, label))
            k, c = int(h.get("kills") or 0), int(h.get("coin") or 0)
            idx = int(((h0 + h1) / 2.0 - start) // 3600)
            hourly_coin[idx] += c
            hourly_kills[idx] += k
            for j in range(k):
                t = h0 + (j + 0.5) * w / k
                kill_times.append(t)
                coin_log.append((t, c // k + (c % k if j == 0 else 0)))
            if c and not k:
                coin_log.append((h0 + w / 2.0, c))
        for k2, n in (p.get("pots_used") or {}).items():
            if n:
                pots[k2] += n
                pot_log.append((b - 1, k2, n))
        if p.get("mob"):
            mobs[p["mob"]] += p.get("kills", 0) or 1
        for kind, n in (p.get("counts") or {}).items():
            for _ in range(int(n)):
                events.append([datetime.datetime.fromtimestamp(a).strftime("%H:%M:%S"), kind,
                               "(güncellemeden önce) %s" % core.EVENT_KINDS.get(kind, kind), "alarm", None])
        for n, c in (p.get("member_coins") or {}).items():
            mc[n] += c
    if not mc:
        mc.update(ex["member_coins"])
    segs = []
    if len(parts) > 1:
        for p in parts:
            pos = p.get("slot_pos") or [None, None, None]
            if pos[0] is not None:
                segs.append({"name": p.get("spot") or "", "start": p["start"], "zone": pos[0], "x": pos[1], "y": pos[2]})
    drop_log.sort()
    return {
        "v": DevamBolumu.STATE_VER, "saved": max(p.get("end") or 0 for p in parts), "main": main, "started": start,
        "active": sum(int(p.get("duration") or 0) for p in parts),
        "coins": sum(int(p.get("coins") or 0) for p in parts), "coin_lines": len(coin_log),
        "kills": sum(int(p.get("kills") or 0) for p in parts),
        "hourly_coin": {str(k): v for k, v in hourly_coin.items()},
        "hourly_kills": {str(k): v for k, v in hourly_kills.items()},
        "items": [[who, who == main, label, c] for (who, label), c in items.items()],
        "drop_log": [list(x) for x in drop_log], "kill_times": sorted(kill_times),
        "coin_log": [list(x) for x in sorted(coin_log)],
        "coins_shared": max(mc.values()) if mc else 0, "coins_member": dict(mc),
        "pots_used": dict(pots), "pot_use_log": [list(x) for x in pot_log],
        "pot_fix": 1,
        "gold_start": ex["gold_start"], "events": events, "mobs": dict(mobs),
        "slot_segs": segs, "slot": segs[-1]["name"] if segs else None,
        "turs": [], "tur_start": start,             # kayıtta tur yok: tur = takibin tamamı
        "carried": [p["id"] for p in parts],
        # kayıt saat saat tutulur: bu ana dek drop / mob zamanları saat içinde dağıtılmış, coin miktarları ortalama
        "approx_until": max(p.get("end") or 0 for p in parts),
    }


def session_parts(sessions, now=None, within=900):
    """4.8: en son biten takibin geçmişteki parçaları (aynı rapora yazılmış kayıtlar) — yalnız 'within' saniye
    içinde bittiyse (güncellemeden hemen önce); yoksa []."""
    now = now or time.time()
    if not sessions:
        return []
    last = max(sessions, key=lambda s: s.get("end") or 0)
    if now - (last.get("end") or 0) > within:
        return []
    rep = last.get("report") or ""
    if not rep:
        return [last]
    return [s for s in sessions if s.get("report") == rep]
