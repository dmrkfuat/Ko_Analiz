# -*- coding: utf-8 -*-
"""Mesaj kutusu ve sohbet satırları: coin ('Picked up N Coins'), drop ('<ad> got X'), kesilen mob sayımı (coin
vermeyen mobda eşyalardan tahmin), tanınmayan adlar, altın, Genie mesajları ve ölüm / kopma kutusu."""
import collections, re, time

import core
import detectors
from takip.ortak import MAIN


class SatirBolumu(object):
    """Tracker'ın satır okuma sonuçlarını işleyen metotları."""

    PICKUP_WINDOW = 4.0      # 'Picked up X' sonrası '<ad> got X' bekleme süresi (sn)

    def process_gold(self, frame):
        """Envanterdeki altını okur: net bakiye değişimi = şimdi - başlangıç (harcamalar dahil)."""
        if not self.on("gold_enabled") or (self.on("inv_enabled") and self.inv.get("seen") and not self.inv.get("visible")):
            return
        v = core.read_gold(frame)
        if v is None:
            return
        with self.lock:
            last = self.gold["now"]
            # tek okumaya güvenme: ilk değer ve büyük sıçramalar iki kez üst üste aynı okunmalı
            ok = (self._gold_cand is not None and abs(v - self._gold_cand) <= max(2000, self._gold_cand // 200)) \
                or (last is not None and abs(v - last) <= 300000)
            self._gold_cand = v
            if not ok:
                return
            if self.gold["start"] is None:
                self.gold["start"] = v
            self.gold["now"], self.gold["t"] = v, time.time()
            self._gold_hist.append((time.time(), v, self.coins))
            if self._tur_gold0 is None:
                self._tur_gold0 = v
            self.version += 1
            self._tur_check(time.time())

    # ---------------------------------------------------- mesaj kutusu
    MOB_EVERY = 30.0          # beyaz satırlar bu kadar saniyede bir okunur (sadece mob adı için)

    MOB_RE = re.compile(r"([A-Za-z][A-Za-z' ]{2,30}?)\s+r[eo]c[eo]i\w*\s+\d+\s*d", re.I)

    def process_log(self, frame):
        # 4.2 hız: beyaz satırlar (hasar, 'SP Used', 'Using X') eskiden 'envanter' açıkken hep OCR'lanıyordu ama
        # sadece 'envanter dolu mesajı' ayarı açıkken işe yarıyor. Artık okunmuyor; mob adı için 30 sn'de bir okunur.
        want_all = (self.on("inv_enabled") and self.on("inv_msg", False)) or self.on("save_lines", False) \
            or not self.on("only_blue")
        now0 = time.time()
        # 4.4: mob adı henüz bilinmiyorsa 5 sn'de bir bak (ilk dakikada gelsin); bulununca 30 sn'de bir
        mob_turn = now0 - self._mob_t >= (self.MOB_EVERY if self.mobs else 5.0)
        hits = self.on("kills_hits", True)            # 4.8: hasar satırları her karede okunur (mob vuruşlardan)
        lines = self.log_reader.read(frame, lambda blue: blue or want_all or mob_turn or hits)
        if mob_turn and any(not b for b, _t in lines):
            self._mob_t = now0
        for b, t in lines:
            if not b:
                m = self.MOB_RE.search(t)
                if m:
                    with self.lock:
                        mob = re.sub(r"\s+", " ", m.group(1)).strip().title()
                        self.mobs[mob] += 1
                        self._mob_hist.append((time.time(), mob))
        only_blue = self.on("only_blue")
        st = self.log_reader.stats
        self.dbg.update(rows=st["rows"], blue=st["blue"], ocr=st["ocr"], last=st["last"], align_fail=st["align_fail"])
        self._save_lines("log", [t for _b, t in lines])
        now = time.time()
        with self.lock:
            for blue, text in lines:
                if not blue and hits:
                    self._hit_line(text, now)
                if blue or not only_blue:
                    self.handle_line(text)
                self._check_inventory(text, now)
                g = detectors.parse_genie(text)
                if g:
                    self._genie(g[0], g[1], now)
            self._flush_pending(now)

    def _add_item(self, nk, ik, t=None):
        self.items[nk][ik] += 1
        self.version += 1
        self.last_gain_t = time.time()
        self._gain_back()
        is_me = nk in (MAIN, self.main_key)
        if is_me:
            t = t or time.time()                    # satırın okunduğu an ('Picked up' satırı 4 sn bekletilir)
            self.loot_times.append(t)               # 4.8: değersiz eşya da sayılır (slot algılama: burada mob kesiliyor)
            if t - self._loot_last > self.LOOT_GAP:
                self._loot_burst.append(t)          # yeni grup: bir mob (coin gelmediyse sayılır)
            self._loot_last = max(self._loot_last, t)
        who = self.main_display() if is_me else self.names.display(nk)
        label = self.itemsb.display(ik)
        if ik[0] == "v" and self.itemdb.junk(label):
            return                                  # değersiz: listede ve olaylarda görünmez
        self.drop_log.append((time.time(), who, label))
        self.emit("drop", "%s: %s" % (who, label), "info")
        if is_me and self.state["inv"] and self._inv_src == "msg" and time.time() - self._inv_t > 20:
            self.state["inv"] = False
            self._inv_cool = time.time() + 60
            self.log("envanter", "Envanter: yeniden eşya alınabiliyor")
        if ik[0] == "v" and self.itemdb.valuable(label) and self.on("valuable_enabled") \
                and (self.cfg.get("valuable_scope") != "me" or is_me):
            self.log("degerli", "DEĞERLİ DROP: %s → %s" % (who, label), "valuable")

    def fix_drop(self, who, label, target, n=1):
        """4.8: Drop'lar'da 'Yanlış okundu: aslında…': kişinin 'label' olarak sayılmış son n dropu 'target'
        eşyasına taşınır (30.11: listede olmayan Priest Impact, Priest Mace sayılmıştı). Adetler, drop kaydı (saatleri
        korunur), ortak loot payı ve raporlar buna göre; uyarı / Telegram gönderilmez. Taşınan adet döner."""
        with self.lock:
            nk = self.main_key if (who == self.main_display() and self.main_key) else self.names.find(who)
            target = re.sub(r"\s+", " ", target or "").strip()
            if nk is None or nk not in self.items or not target or target == label:
                return 0
            ik = next((k for k in self.items[nk] if self.itemsb.display(k) == label and self.items[nk][k] > 0), None)
            if ik is None:
                return 0
            tk_ = ("v", target) if target in self.itemdb.items else self.itemsb.resolve(target)
            if tk_ is None or tk_ == ik:
                return 0
            n = max(1, min(int(n), self.items[nk][ik]))
            self.items[nk][ik] -= n
            if self.items[nk][ik] <= 0:
                del self.items[nk][ik]
            self.items[nk][tk_] += n
            to = self.itemsb.display(tk_)
            # drop kaydı: o kişinin bu eşyadaki son n satırı yeni ada (değersiz eşyalar kayıtta yoktu: şimdi eklenir)
            log, left = list(self.drop_log), n
            for i in range(len(log) - 1, -1, -1):
                if left and log[i][1] == who and log[i][2] == label:
                    log[i] = (log[i][0], who, to)
                    left -= 1
            if left and not (tk_[0] == "v" and self.itemdb.junk(to)):
                log += [(time.time(), who, to)] * left
                log.sort(key=lambda x: x[0])
            if tk_[0] == "v" and self.itemdb.junk(to):
                log = [x for x in log if not (x[1] == who and x[2] == to)]
            self.drop_log = collections.deque(log, maxlen=self.drop_log.maxlen)
            self._ortak_c = (None, None)
            self.version += 1
            val = tk_[0] == "v" and self.itemdb.valuable(to)
            self.log("bilgi", "Drop düzeltildi: %s %d × %s → %s%s" % (who, n, label, to, " (★ değerli)" if val else ""),
                     "info")
            return n

    def handle_line(self, text):
        with self.lock:
            p = core.parse_line(text, self.names.score)
            if not p:
                return
            kind = p[0]
            if kind in ("coin", "coin_bad"):
                # 4.2: KO'da kesilen her mob 'Picked up X Coins' satırı verir -> mob sayacı (tahmini)
                h = int((time.time() - self.started) // 3600)
                self.kills += 1
                self.hourly_kills[h] += 1
                self.kill_times.append(time.time())
                self._coin_kill_t.append(time.time())
                self.last_gain_t = time.time()
                self._gain_back()
            if kind == "coin":
                self.coin_log.append((time.time(), p[1]))
                if self.party_known():
                    self.coins_shared += p[1]
                    for k in self._party_seen or ():          # 4.8: yalnız o an partide olan (onaylı) üyeler
                        self.coins_member[k] += p[1]
                self.hourly_coin[h] += p[1]
                self.coins += p[1]
                self.coin_lines += 1
                if len(p) > 2:
                    self.coin_cut += 1                   # 4.8: satır başı kesik okundu (mesaj kutusu kaymış)
                self.version += 1
            elif kind == "coin_bad":
                self.coin_bad += 1
            elif kind == "pickup":
                self._hit_loot(time.time())             # 4.8: loot geldi: vurulan mob öldü
                ik = self.itemsb.resolve(p[1])
                if ik:
                    now = time.time()
                    for i, (t, gk) in enumerate(self.recent_got):   # 'got' satırı önce gelmiş: zaten sayıldı
                        if gk == ik and now - t <= self.PICKUP_WINDOW:
                            del self.recent_got[i]
                            return
                    self.pending.append((now, ik))
            elif kind == "item":
                pk = self.party_known()
                nk = self.names.resolve(p[1], party_only=pk, create=not pk)
                ik = self.itemsb.resolve(p[2])
                if ik is None:
                    return
                if nk is None:
                    nk = self._unknown_member(p[1], ik)
                    if nk is None:
                        return
                self._add_item(nk, ik)
                for i, (_t, pk) in enumerate(self.pending):     # aynı eşyanın 'Picked up' satırı
                    if pk == ik:
                        del self.pending[i]
                        break
                else:
                    self.recent_got.append((time.time(), ik))

    def _unknown_member(self, raw, ik):
        """4.7.4: partideyken drop satırında tanınmayan ad. Bozuk okunan satırların adı ('yvemos', 'egisimen') tek
        seferliktir; gerçek yeni üye (tabloda / ayarda yok, ör. SilentBoss) tekrar tekrar görünür. Aynı ad 2. kez
        görülünce parti üyesi sayılır ve ilk drop'u da yazılır; tek görülenler sayılmaz."""
        nm = core._clean_name(raw)
        if len(nm) < 4:
            return None
        d = core._ds(nm)
        key = next((k for k in self._unk_names if core._ratio(d, core._ds(k)) >= 0.85), None)
        rec = self._unk_names.setdefault(key or nm, {"n": 0, "items": []})
        rec["n"] += 1
        if rec["n"] < 2:
            rec["items"].append(ik)
            return None
        self._unk_names.pop(key or nm, None)
        k = self.names.party.add(nm)
        self.names.trusted.add(k)
        nk = ("p", k)
        for it in rec["items"]:
            self._add_item(nk, it)
        self.log("parti", "Partide yeni ad: %s (tabloda / ayarda yok; 'Parti üyeleri'ne ekleyebilirsin)" % nm)
        return nk

    def _flush_pending(self, now):
        """'Picked up X' satırının ardından '<ad> got X' gelmediyse (partisiz oyun) eşyayı sana yazar."""
        while self.pending and now - self.pending[0][0] > self.PICKUP_WINDOW:
            _t, ik = self.pending.popleft()
            # partide her eşya '<kişi> got X' satırıyla sayılır; eşleşmeyen 'Picked up' satırını bana yazmak
            # hem çift saymaya hem yanlış kişiye yazmaya yol açıyordu. Sadece solo oyunda sayılır.
            if not self.party_known():
                self._add_item(self.main_key or MAIN, ik, _t)
        self._hit_tick(now)
        self._loot_kills(now)

    LOOT_GAP = 1.5            # 4.8: bu kadar saniye içinde gelen eşyalar aynı mobdan

    LOOT_COIN_WIN = 60.0      # 4.8: son bu kadar saniyede coin satırı geldiyse eşyadan mob sayılmaz (coin'li mob)

    def _loot_kills(self, now):
        """4.8: coin vermeyen moblarda (ör. seviyene göre çok düşük mob) 'Picked up X Coins' satırı hiç gelmez, mob
        sayacı 0 kalıyordu. Kendi aldığın eşyalar gruplanır (1,5 sn içinde gelenler tek mob); grubun çevresinde
        (60 sn önce .. 4 sn sonra) coin satırı yoksa o grup bir kesilen mob sayılır. Hiç eşya düşürmeyen moblar
        sayılamaz (tahmin eksik kalır). Coin'li moblarda değişen bir şey yok."""
        while self._loot_burst and now - self._loot_burst[0] > 4.0:
            t = self._loot_burst.popleft()
            if any(t - self.LOOT_COIN_WIN <= c <= t + 4.0 for c in self._coin_kill_t):
                continue
            if self._dmg_last_t and abs(t - self._dmg_last_t) <= self.LOOT_COIN_WIN:
                continue                                # 4.8: vuruşlar görünüyor: mob vuruşlardan sayılır
            self.kills += 1
            self.kills_drop += 1
            self.hourly_kills[int((t - self.started) // 3600)] += 1
            self.kill_times.append(t)
            self.version += 1

    # ------------------------------------------------- 4.8: kesilen mob senin vuruşlarından
    DMG_RE = re.compile(r"^[^A-Za-z\[]*(.+?)\s+r[eo]c[eo]i\w*\s+([0-9OoIl|,.]{1,7})\s*d", re.I)
    ATK_RE = re.compile(r"[Bb]eg\w*\s+att?ac?k\s+[o0]n\s+(.+?)\s*$")
    HIT_GAP = 20.0            # bu kadar sn vuruş olmazsa hedef bitmiş sayılır
    HIT_LEARN = 3             # mobun canı en az bu kadar biten hedefin hasarından öğrenilir

    @staticmethod
    def _mob_key(name):
        return re.sub(r"[^a-z]", "", (name or "").lower())

    def _same_mob(self, a, b):
        ka, kb = self._mob_key(a), self._mob_key(b)
        return bool(ka) and (ka == kb or (min(len(ka), len(kb)) >= 4 and core._ratio(ka, kb) >= 0.8))

    def _hit_hp_est(self, mob):
        """Mobun canı: biten hedeflerdeki hasarların ortancası (en az HIT_LEARN örnek)."""
        v = sorted(self._hit_hp.get(self._mob_key(mob)) or ())
        return v[len(v) // 2] if len(v) >= self.HIT_LEARN else None

    def _hit_line(self, text, now):
        """Beyaz satır: 'Silan received 1035 damage' (vuruşun) ya da 'Beginning attack on Silan' (hedef)."""
        m = self.DMG_RE.search(text or "")
        if m:
            mob = re.sub(r"\s+", " ", m.group(1)).strip(" .,:;'\"-_|")
            num = re.sub(r"[.,]", "", m.group(2).translate(core._DIGIT_FIX))
            if len(self._mob_key(mob)) < 3 or self._mob_key(mob) in ("you", "yau") or not num.isdigit():
                return
            h = self._hit
            if h and h["dmg"] > 0:
                if not self._same_mob(mob, h["mob"]):
                    self._hit_close("hedef", now)       # başka mob vuruluyor: önceki bitti
                else:
                    hp = self._hit_hp_est(mob)
                    if hp and h["dmg"] >= hp:
                        self._hit_close("can", now)     # önceki aynı adlı mobun canı doldu: bu vuruş yeni moba
            if not self._hit:
                self._hit = {"mob": mob, "dmg": 0, "n": 0, "t0": now, "t": now}
            self._hit["dmg"] += int(num)
            self._hit["n"] += 1
            self._hit["t"] = now
            self._dmg_last_t = now
            return
        a = self.ATK_RE.search(text or "")
        if a and self._hit and self._hit["dmg"] > 0 and not self._same_mob(a.group(1), self._hit["mob"]):
            self._hit_close("hedef", now)               # başka moba saldırı başladı

    def _hit_loot(self, now):
        if self._hit and self._hit["dmg"] > 0:
            self._hit_close("loot", now)

    def _hit_close(self, why, now):
        h, self._hit = self._hit, None
        if not h or h["dmg"] <= 0:
            return
        if why in ("hedef", "loot"):
            self._hit_hp[self._mob_key(h["mob"])].append(h["dmg"])     # mobun canını öğren
        self._hit_pending.append((h["t"], h["mob"], h["dmg"], why))

    def _hit_tick(self, now):
        """Vuruş kesildiyse hedefi bitir; biten hedefler 4 sn sonra (coin satırı gelebilir) mob sayılır. Coin'li
        moblarda mob coin satırından sayılır (değişmedi); vazgeçilen hedef (öğrenilen canın yarısından az hasar) sayılmaz."""
        if self._hit and now - self._hit["t"] > self.HIT_GAP:
            self._hit_close("ara", now)
        while self._hit_pending and now - self._hit_pending[0][0] > 4.0:
            t, mob, dmg, why = self._hit_pending.popleft()
            if any(t - self.LOOT_COIN_WIN <= c <= t + 4.0 for c in self._coin_kill_t):
                continue
            hp = self._hit_hp_est(mob)
            if why in ("hedef", "ara") and hp and dmg < 0.5 * hp:
                continue
            self.kills += 1
            self.kills_hit += 1
            self.hourly_kills[int((t - self.started) // 3600)] += 1
            self.kill_times.append(t)
            self.version += 1

    # ------------------------------------------------------------ Genie
    def process_chat(self, frame):
        lines = self.chat_reader.read(frame, lambda blue: True)
        self.dbg["chat"] = self.chat_reader.stats["ocr"]
        self._save_lines("sohbet", [t for _b, t in lines])
        now = time.time()
        with self.lock:
            for _b, text in lines:
                g = detectors.parse_genie(text)
                if g:
                    self._genie(g[0], g[1], now)

    def _genie(self, kind, raw_name, now):
        nk = self.names.resolve(raw_name)
        if nk is None:
            return
        is_me = nk == self.main_key
        if not is_me and not (self.cfg.get("genie_party") and nk[0] == "p"):
            return
        who = self.main_display() if is_me else self.names.display(nk)
        g = self.genie.setdefault(who, {"stopped": None, "running": None, "alarmed": False})
        if kind == "stop":
            if g["running"] is not False:
                g.update(stopped=now, running=False, alarmed=False)
                self.log("genie", "%s Genie'yi durdurdu" % who)
        else:
            was = g["alarmed"]
            g.update(stopped=None, running=True, alarmed=False)
            self.log("genie", "%s Genie'yi %sbaşlattı" % (who, "yeniden " if was else ""))
        self.state["genie"] = any(x["alarmed"] for x in self.genie.values())
        self.version += 1

    # ------------------------------------------------------- ölüm / dc
    def process_alert(self, frame):
        # 4.8 hız: 2x yerine 1,5x (2 sn'de bir okunan en pahalı iş). 21 gerçek ölüm / DC görüntüsünün hepsi 1,25x'te
        # bile yakalandı, değerli drop karelerinde yanlış alarm yok; pay bırakmak için 1,5x.
        txt = core.ocr_text(core.prep_for_ocr(frame, 1.5), psm=6)
        dc, dead = core.alert_flags(txt)
        now = time.time()
        with self.lock:
            self._check_inventory(txt, now)
            for key, val, msg, opt in (("dc", dc, "BAĞLANTI KOPTU (disconnect)", "alarm_dc"),
                                       ("dead", dead, "KARAKTER ÖLDÜ", "alarm_dead")):
                if val:
                    self._pos[key] += 1
                    self._neg[key] = 0
                    if self._pos[key] >= 2 and not self.state[key]:
                        self.state[key] = True
                        if key == "dead":
                            self._dead_t = now                  # 4.7: ölüp town'da doğunca satış -> yeni tur
                        self._alarm(key, msg, self.on(opt))
                else:
                    self._neg[key] += 1
                    self._pos[key] = 0
                    # tek karelik okuma hatası durumu sıfırlamasın
                    if self.state[key] and self._neg[key] >= 3:
                        self.state[key] = False
                        self.log(key, msg.split(" (")[0] + " durumu sona erdi")
