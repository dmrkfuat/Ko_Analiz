# -*- coding: utf-8 -*-
"""Takibin anlık görüntüsü (snapshot: arayüz, Telegram, rapor ve geçmiş kaydı bunu okur) ve durum.json."""
import collections, datetime, json, os, time

import core
import ortak_drop
from takip.ortak import MAIN, trend_eta


class DurumBolumu(object):
    """Tracker'ın snapshot / status_dict metotları."""

    def active_alarms(self):
        """Şu an süren ve açık olan uyarılar (arayüz ve durum dosyası için)."""
        m = [("dc", "alarm_dc", "Bağlantı koptu"), ("dead", "alarm_dead", "Karakter öldü"),
             ("party_low", "alarm_party", "Parti azaldı"), ("game", "alarm_game", "Oyun penceresi kapalı"),
             ("frozen", "alarm_freeze", "Oyun dondu"),
             ("genie", "genie_enabled", "Genie kapalı"), ("inv", "inv_enabled", "Envanter dolu"),
             ("stall", "stall_enabled", "Kazanç yok (takılma)"),
             ("self_mp", "self_enabled", "Mana az"), ("weight", "weight_enabled", "Ağırlık dolu"),
             ("ks", "stranger_enabled", "KS olabilir (kazanç düştü)"),
             ("stuck", "stuck_enabled", "Parti üyesi takıldı")]
        with self.lock:
            out = [txt for k, opt, txt in m if self.state.get(k) and self.on(opt)]
            if self.state.get("stranger") and self.on("stranger_enabled") and self.cfg.get("stranger_mode") == "all":
                out.append("Yakında yabancı oyuncu")
            return out

    def snapshot(self):
        """Arayüz/rapor için kilit altında alınmış kopya."""
        with self.lock:
            main = self.main_display()
            items = collections.OrderedDict()
            unknown = set()
            junk = 0
            for nk, ctr in self.items.items():
                disp = main if nk in (MAIN, self.main_key) else self.names.display(nk)
                d = items.setdefault(disp, collections.Counter())
                for ik, c in ctr.items():
                    label = self.itemsb.display(ik)
                    if ik[0] == "v" and self.itemdb.junk(label):
                        junk += c
                        continue
                    d[label] += c
                    if ik[0] == "u":
                        unknown.add(label)
            prices = self._prices()          # 4.6.9: pazardan (takip başında sabitlenir) · 4.8: hariç tutulanlar yok
            items = collections.OrderedDict((n, c) for n, c in items.items() if c or n == main)
            # 4.5: partide coin ortak: tablodaki her üyeye senin partideyken aldığın coin de yazılır
            # 4.8: ama yalnız partiye katıldığı andan itibaren (sonradan gelen sıfırdan başlar)
            mcoin = self._member_coins() if self.coins_shared else collections.OrderedDict()
            members = list(mcoin)
            for m in members:
                items.setdefault(m, collections.Counter())
            value = {n: sum(c * prices.get(i, 0) for i, c in ctr.items()) for n, ctr in items.items()}
            value[main] = value.get(main, 0) + self.coins
            for m, c in mcoin.items():
                value[m] = value.get(m, 0) + c
            size = max(self.ref, self.party_now or 0) if self.party_known() else 1
            # tabloda adı okunamayan üyeler de coin alır: toplam = herkesin değeri + adsız üyelerin coini
            unnamed = max(0, size - 1 - len(self._party_seen or ())) if self.coins_shared else 0
            me = self.genie.get(main)
            # 4.8: ortak kasılan slotlarda değerli drop partideki kişilere pay edilir: kazancın payınla hesaplanır
            # (kartlar kimin ne aldığını göstermeye devam eder; 'value' dokunulmaz)
            ort = self._ortak(prices, main)
            d_me = sum(dv.get(main, 0) for _t, dv in ort["fark"]) if ort else 0
            return {
                "version": self.version, "main": main, "coins": self.coins,
                "coin_lines": self.coin_lines, "coin_bad": self.coin_bad,
                "items": items, "unknown": unknown, "prices": prices,
                "party_names": self._party_names(main),                # 4.8: Ana ekrandaki Parti kartı
                "coin_recent": list(self.coin_log)[-40:],              # 4.8: canlı olaylarda 'Picked up X Coins'
                "noearn": sorted(n for n, v in self.itemdb.items.items() if v.get("noearn")),
                "value": value, "value_total": sum(value.values()) + unnamed * self.coins_shared,
                "value_me": value.get(main, 0) + d_me,
                "ortak": self._ortak_out(ort, main),                  # 4.8: ortak drop payları / hesaplaşma
                "loot": self._loot_out(main),                          # 4.8: ana ekrandaki soru / aç-kapat
                "coins_shared": self.coins_shared, "party_members": members, "party_size": size,
                "coins_party": self.coins + sum(mcoin.values()) + self.coins_shared * unnamed,
                "coins_member": dict(mcoin),                           # 4.8: üye başına (katıldığından beri)
                "state": dict(self.state), "active": self.active_alarms(),
                "party_now": self.party_now, "ref": self.ref, "party_hp": [dict(m) for m in self.party_hp],
                "party_src": self.party_src,
                "genie": {k: dict(v) for k, v in self.genie.items()}, "my_genie": dict(me) if me else None,
                "events": [list(e) for e in self.events], "dbg": dict(self.dbg),
                "gaps": self.log_reader.gaps, "started": self.started, "ended": self.ended,
                "spot": self.cfg.get("spot", ""), "junk_hidden": junk,
                "paused": self.paused, "active_sec": self.active_seconds(), "inv": dict(self.inv),
                "solo": not self.party_known(),
                "drops": [d for d in self.drop_log if not self.itemdb.junk(d[2])][-800:],
                "drops_30": sum(1 for d in self.drop_log if d[0] >= time.time() - 1800 and not self.itemdb.junk(d[2])),
                "coins_30": sum(c for t, c in self.coin_log if t >= time.time() - 1800),          # 4.7: coin hızı kartı
                "value_30": self._value_since(time.time() - 1800, main, prices)        # 4.8: mini ekran 'son 30 dk'
                + self._ortak_since(ort, time.time() - 1800, main),
                "hour_k": self._hour_block()[0],                                     # 4.8: mini ekran saatlik hedef
                "value_hour": self._value_since(self._hour_block()[1], main, prices)
                + self._ortak_since(ort, self._hour_block()[1], main),
                "hourly": self._hourly(prices),
                "gold_start": self.gold["start"], "gold_now": self.gold["now"],
                "gold_net": (self.gold["now"] - self.gold["start"])
                if self.gold["start"] is not None and self.gold["now"] is not None else None,   # 4.8: devamda ilk okumaya dek
                # 4.2
                "kills": self.kills, "mob": self.mobs.most_common(1)[0][0] if self.mobs else "",
                "kills_drop": self.kills_drop,                         # 4.8: eşyadan tahmin edilen mob
                "kills_hit": self.kills_hit,                           # 4.8: vuruşlardan sayılan mob
                "kills_hour": self._kills_recent(),
                "last_gain": self.last_gain_t, "self": dict(self.self_st), "weight": self.weight,
                "pots": dict(self.pots), "pots_t": self.pots_t,
                # 4.6: pot masrafı ve net kazanç (yalnızca senin potların, senin kazancından düşülür)
                "pots_used": dict(self.pots_used), "pot_cost": self.pot_cost(), "pot_prices": self.pot_prices(),
                "item_market": dict(self.market_item_prices or {}),
                "esya_soru": [dict(q) for q in self.item_questions],        # 4.8: ana ekrandaki eşya sorusu
                "satis": dict(self.sale_prices),                            # 4.8: gerçek satış fiyatları
                # 4.8 (birleştirme): TL karşılığı (1 coin kaç TL; GB fiyatı girilmemişse None) ve oturum hedefi
                "tl_rate": core.tl_rate(self.cfg), "goal": int(self.cfg.get("goal") or 0), "goal_hit": bool(self.goal_hit),
                "takilan": {m: int((time.time() - v["since"]) // 60) for m, v in self._stuck.items()},   # 4.8
                "valuable_live": self._valuable_live(),               # 4.8: değerli eşyalar · canlı
                # 4.7: tur
                "tur_start": self.tur_start, "tur_n": len(self.turs) + 1, "turs": [dict(t) for t in self.turs],
                "tur_items": dict(self.tur_items(main)),
                "tur_coins": sum(c for t, c in self.coin_log if t >= self.tur_start),
                "tur_now": self._tur_summary(time.time(), prices),
                "tur_pot": self.pot_cost(self.tur_start, time.time() + 1),
                "tur_undo": bool(self._tur_undo and time.time() - self._tur_undo[2] <= 60),
                "net_me": value.get(main, 0) + d_me - self.pot_cost(),
                # 4.4
                "nearby": list(self.nearby), "nearby_t": self.nearby_t, "strangers": list(self.strangers),
                "ks_rate": self.ks_rate(),
                "pos": self.pos, "slot": self.slot,
                "slots": self.slot_stats(prices, main) if len(self.slot_segs) >= 2 else [],
                # 4.3: bitiş tahminleri: (saatlik hız, kalan sn) | None
                "pots_eta": {n: self._pot_eta(n, v, core.parse_thresholds(self.cfg.get("pots_every", ""), float),
                                              time.time()) for n, v in self.pots.items() if v is not None},
                "inv_eta": trend_eta(self.inv_hist, time.time(), self.inv.get("total") or 0, rising=True)
                if self.inv.get("total") else None,
                "weight_eta": trend_eta(self.weight_hist, time.time(),
                                        self.weight[1] * int(self.cfg.get("weight_pct", 95)) / 100.0, rising=True)
                if self.weight else None,
            }

    # ------------------------------------------------- 4.8: ortak drop
    def _ortak(self, prices, main):
        """Ortak kasılan slotlardaki değerli dropların pay hesabı (ortak_drop.pay_et); 'Ortak loot slotları' boşsa
        None. Drop, parti çizelgesi, slot, fiyat, Değerli işaretleri ya da ayar değişmedikçe yeniden hesaplanmaz.
        Kilit altında çağrılır."""
        cfg = self.cfg
        # 4.8: ana ekrandaki soruya 'evet' denmediyse ve ayarda sormadan ortak slot yoksa hesap yok
        if not (cfg.get("loot_slots") or "").strip() and not any(m[1] for m in self.loot_marks):
            return None
        db = self.itemdb
        val = frozenset(n for n, v in db.items.items() if v.get("valuable") and not v.get("noearn"))
        key = (len(self.drop_log), self.drop_log[-1][0] if self.drop_log else 0, tuple(map(tuple, (
            (t, tuple(n)) for t, n in self.party_timeline))), len(self.slot_segs), main, cfg.get("spot", ""),
            cfg.get("loot_slots"), cfg.get("loot_people"), cfg.get("loot_scope"), cfg.get("party_members"),
            cfg.get("own_chars"), hash(frozenset(prices.items())), val, tuple(self.loot_marks))
        if self._ortak_c[0] == key:
            return self._ortak_c[1]
        k = ortak_drop.kural_from_cfg(dict(cfg, main_name=main))
        # 4.8: + seviyesi işaretli drop ('Raptor (+7)') asıl eşyası Değerli ise değerlidir
        r = ortak_drop.pay_et(list(self.drop_log), k, prices.get, lambda n: db.resolve(n)[0] in val, self.party_timeline,
                              self.slot_segs, cfg.get("spot", ""), aktif=lambda t, _sl: bool(self.loot_on_at(t)))
        r["fark"] = ortak_drop.farklar(r["ortak"], r["sen"], main)
        self._ortak_c = (key, r)
        return r

    def _loot_out(self, main):
        """Ana ekran ortak loot kartı: durum, soru, o an partideki KİŞİLER (aynı kişinin hesapları tek)."""
        st = self.loot_state()
        k = ortak_drop.kural_from_cfg(dict(self.cfg, main_name=main))
        st["kisiler"] = ortak_drop.kisiler(k, st["chars"])
        st["sen"] = k.main_person
        return st

    @staticmethod
    def _ortak_since(ort, t0, main):
        """t0'dan beri ortak dropların senin kazancına etkisi (mini ekran: son 30 dk, bu saat)."""
        return sum(dv.get(main, 0) for t, dv in ort["fark"] if t >= t0) if ort else 0

    @staticmethod
    def _ortak_out(ort, main):
        """Anlık görüntüye: rapor satırları, kişi başı paylar, hesaplaşma ve geçmiş kaydı için drop listesi."""
        if not ort or not (ort["ortak"] or ort["fiyatsiz"]):
            return None
        saat = lambda t: datetime.datetime.fromtimestamp(t).strftime("%H:%M")
        return {"n": len(ort["ortak"]), "sen": ort["sen"],
                "lines": ortak_drop.rapor_satirlari(ort, core.fmt_coin, saat),
                "kisiler": {p: dict(d) for p, d in ort["kisiler"].items()},
                "aktarim": [list(a) for a in ort["aktarim"]],
                "recs": [dict(d, paylasan=list(d["paylasan"])) for d in ort["ortak"]],
                "fark_me": [(t, dv.get(main, 0)) for t, dv in ort["fark"]],
                "fiyatsiz": len(ort["fiyatsiz"])}

    def _valuable_live(self):
        """4.8: değerli işaretli eşyaların bu oturumdaki canlı bilgisi:
        {ad: {'n', 'who': {kişi: adet}, 'last_t', 'last_who', 'kills_since' (son drop'tan / takip başından beri mob)}}"""
        names = {n for n, v in self.itemdb.items.items() if v.get("valuable")}
        out = {n: {"n": 0, "who": collections.Counter(), "last_t": None, "last_who": ""} for n in names}
        for t, who, label in self.drop_log:
            d = out.get(label) or (out.get(self.itemdb.resolve(label)[0]) if label.endswith(")") else None)
            if d is not None:
                d["n"] += 1
                d["who"][who] += 1
                d["last_t"], d["last_who"] = t, who
        for d in out.values():
            if d["last_t"] is None:
                d["kills_since"] = self.kills
            else:
                k = 0
                for kt in reversed(self.kill_times):
                    if kt <= d["last_t"]:
                        break
                    k += 1
                d["kills_since"] = k
            d["who"] = dict(d["who"])
        return out

    def _kills_recent(self):
        """Son tam saatteki mob sayısı (saatlik dilimden)."""
        h = int((time.time() - self.started) // 3600)
        return self.hourly_kills.get(h, 0)

    def hours_detail(self):
        """Geçmiş/Analiz için: oturumun her saati -> coin ve kişi bazında eşya adetleri (değersizler hariç)."""
        with self.lock:
            n = int(((self.ended or time.time()) - self.started) // 3600) + 1
            hours = [{"coin": int(self.hourly_coin.get(i, 0)), "kills": int(self.hourly_kills.get(i, 0)), "items": {}}
                     for i in range(n)]
            for t, who, label in self.drop_log:
                i = int((t - self.started) // 3600)
                if 0 <= i < n and not self.itemdb.junk(label):
                    d = hours[i]["items"].setdefault(who, {})
                    d[label] = d.get(label, 0) + 1
            return hours

    def _hourly(self, prices):
        """Saat saat kazanç: coin + eşya değeri (oturumun başından itibaren)."""
        h = collections.Counter(self.hourly_coin)
        for t, _w, label in self.drop_log:
            if not self.itemdb.junk(label):
                h[int((t - self.started) // 3600)] += prices.get(label, 0)
        n = int((time.time() - self.started) // 3600) + 1
        return [h.get(i, 0) for i in range(n)]

    def status_dict(self, running=True):
        """durum.json: dışarıdan (ör. Claude) okunabilen canlı durum."""
        s = self.snapshot()
        now = time.time()
        return {
            "surum": core.VERSION, "guncelleme": datetime.datetime.now().isoformat(timespec="seconds"),
            "zaman": int(now), "calisiyor": running, "duraklatildi": s["paused"], "spot": s["spot"],
            "kaynak": s["dbg"].get("source"), "yakalama": s["dbg"].get("capture", ""),
            "uyari": s["dbg"].get("warn") or "",
            "oyun_kare_hizi": s["dbg"].get("fps_game", {}),
            "log_okuma": {k: self.log_reader.stats.get(k) for k in ("rows", "pitch", "align_fail", "late", "skipped", "ocr",
                                                                         "mem_veto")},
            "coin_satiri": self.coin_lines,
            "droptan_tahmini_mob": self.kills_drop,               # 4.8: coin gelmeyen moblar (eşyadan)
            "vurustan_mob": self.kills_hit,                       # 4.8: coin gelmeyen moblar (vuruşlardan)
            "kesik_coin_satiri": self.coin_cut,                    # 4.8
            "ocr": dict(core.OCR_STATS),                           # 4.8: tesseract / önbellek
            "baslangic": datetime.datetime.fromtimestamp(s["started"]).isoformat(timespec="seconds"),
            "sure_sn": s["active_sec"],
            "aktif_uyarilar": s["active"],
            "durum": {"baglanti_koptu": s["state"]["dc"], "oldu": s["state"]["dead"],
                      "oyun_dondu": s["state"].get("frozen", False),
                      "parti_azaldi": s["state"]["party_low"], "oyun_kapali": s["state"]["game"],
                      "genie_kapali": s["state"]["genie"], "envanter_dolu": s["state"]["inv"],
                      "can_dusuk": s["state"]["hp"]},
            "karakter": s["main"],
            "envanter": {"dolu": s["inv"]["used"], "toplam": s["inv"]["total"], "gorunur": s["inv"]["visible"]},
            "parti": {"solo": s["solo"], "sayi": s["party_now"], "referans": s["ref"],
                      "canlar": [{"ad": m["name"], "can": m["pct"]} for m in s["party_hp"]]},
            "genie": {k: ("acik" if v["running"] else "kapali" if v["running"] is False else "?") for k, v in s["genie"].items()},
            "coin": s["coins"], "tahmini_kazanc": s["value_me"], "parti_tahmini_kazanc": s["value_total"],
            "tl_karsiligi": round(s["value_me"] * s["tl_rate"], 2) if s.get("tl_rate") else None,      # 4.8
            "oturum_hedefi": s.get("goal") or None,
            "altin": {"baslangic": s["gold_start"], "simdi": s["gold_now"], "net": s["gold_net"]},
            "droplar": {n: dict(c) for n, c in s["items"].items()},
            "son_olaylar": [{"saat": e[0], "tur": e[1], "metin": e[2], "seviye": e[3]} for e in s["events"][-15:]],
            # 4.2
            "kesilen_mob": s["kills"], "mob": s["mob"],
            "son_kazanc_sn_once": int(now - s["last_gain"]),
            "can": list(s["self"]["hp"]) if s["self"].get("hp") else None,
            "mana": list(s["self"]["mp"]) if s["self"].get("mp") else None,
            "agirlik": list(s["weight"]) if s["weight"] else None, "potlar": s["pots"],
            "yakindakiler": s["nearby"], "yabancilar": s["strangers"],
            "konum": list(s["pos"]) if s["pos"] else None, "slot": s["slot"],
        }


def write_status(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
