# -*- coding: utf-8 -*-
"""Parti: parti tablosu (Party War Board) okumaları, üye sayısı uyarısı, parti değişimi bildirimi, parti can
barları, üye başına coin payı ve aynı oyuncunun farklı okunan adlarını birleştirme."""
import collections, time

import core


class PartiBolumu(object):
    """Tracker'ın parti metotları."""

    def merge_names(self, src_disp, dst_disp):
        """Drop listesinde 'Bu kişi aslında X': src'nin tüm droplarını dst'ye taşır ve yazımını öğrenir."""
        with self.lock:
            src = self.names.find(src_disp)
            dst = self.main_key if dst_disp == self.main_display() and self.main_key else self.names.find(dst_disp)
            if src is None or dst is None or src == dst:
                return False
            if src in self.items:
                self.items[dst].update(self.items.pop(src))
            if src[0] == "p" and dst[0] == "p" and src[1] in self.coins_member:
                # 4.8: aynı karakterin iki adı: parti coin'i (katıldığından beri) toplanmaz, büyüğü kalır
                self.coins_member[dst[1]] = max(self.coins_member.get(dst[1], 0), self.coins_member.pop(src[1]))
            self.names.merge(src, dst)
            self.drop_log = collections.deque(((t, dst_disp if w == src_disp else w, l) for t, w, l in self.drop_log),
                                              maxlen=self.drop_log.maxlen)   # 4.1.1: 5000'e düşüp geçmişi kesiyordu
            self.party_timeline = [(t, [dst_disp if n == src_disp else n for n in names])         # 4.8
                                   for t, names in self.party_timeline]
            self.version += 1
            self.log("bilgi", "'%s' → '%s' olarak birleştirildi" % (src_disp, dst_disp))
            return True

    def party_known(self):
        """Partide miyiz? (Party War Board en az 2 kişi gösteriyor ya da referans >= 2)"""
        return (self.party_now or 0) >= 2 or self.ref >= 2

    def _member_coins(self):
        """4.8: {üye adı: coin} — her üye partiye katıldığı andan itibaren aldığın coini alır. Şu anki üyeler
        tablodaki sırayla önce, partiden ayrılanlar (coini ayrıldığı anda durur) sonra."""
        seen = self._party_seen or frozenset()
        order = [k for k in self.party_keys if k in seen]
        order += sorted((k for k in seen if k not in order), key=str)
        order += sorted((k for k in self.coins_member if k not in seen and self.coins_member[k] > 0), key=str)
        out = collections.OrderedDict()
        for k in order:
            n = self.names.display(("p", k))
            out[n] = out.get(n, 0) + self.coins_member.get(k, 0)
        return out

    def _tl_names(self, keys):
        """4.8: çizelge için partideki karakter adları (sen dahil)."""
        return [self.main_display()] + sorted((self.names.display(("p", k)) for k in keys), key=str.casefold)

    def _tl_note(self, t, names):
        """4.8: parti zaman çizelgesine yeni küme (son kayıttan farklıysa; zaman geriye gitmez)."""
        tl = self.party_timeline
        if tl and {n.lower() for n in tl[-1][1]} == {n.lower() for n in names}:
            return
        if tl:
            t = max(t, tl[-1][0])
        tl.append((t, list(names)))

    # ------------------------------------------------- 4.8: ortak loot modu (ana ekrandaki soru / aç-kapat)
    def _loot_seg_at(self, t):
        """t anındaki slot bölümü: (anahtar, başlangıç, ad). Slot algılanmıyorsa takip başı + spot."""
        g = None
        for x in self.slot_segs:
            if x.get("start", 0) <= t:
                g = x
            else:
                break
        if g is None:
            sp = self.cfg.get("spot", "") or ""
            st = float(self.started or 0)
            return "%s@%d" % (sp, int(st)), st, sp
        st = float(g.get("start", 0))
        return "%s@%d" % (g.get("name") or "", int(st)), st, g.get("name") or ""

    def loot_auto(self, slot):
        """Ayardaki 'ortak loot slotları': sormadan ortak ('*' = hepsi)."""
        raw = (self.cfg.get("loot_slots") or "").strip()
        if raw == "*":
            return True
        return bool(slot) and slot.strip().lower() in {x.strip().lower() for x in raw.split(",") if x.strip()}

    def loot_on_at(self, t):
        """O an ortak loot açık mı (True / False) ya da karar yok (None): o slot bölümündeki son karar; yoksa bu
        takipte aynı slot için verilen son cevap (slota geri dönülünce yeniden sorulmaz); yoksa ayardaki slotlar."""
        key, _st, name = self._loot_seg_at(t)
        v = None
        for t0, on, k, _n in self.loot_marks:
            if k == key and t0 <= t:
                v = on
        if v is None:
            for t0, on, _k, n in self.loot_marks:
                if name and n == name and t0 <= t:
                    v = on
        if v is None and self.loot_auto(name):
            v = True
        return v

    def set_loot(self, on, whole=True, now=None):
        """Ortak loot kararı (ana ekrandaki soru, aç / kapat, Telegram /ortak). whole: bu slot bölümünün başından
        (soruya cevap: o ana kadar düşenler de), değilse şu andan. Aynı bölümde bu andan sonraki eski kararlar silinir."""
        now = now or time.time()
        with self.lock:
            key, st, name = self._loot_seg_at(now)
            t0 = st if whole else now
            self.loot_marks = [m for m in self.loot_marks if not (m[2] == key and m[0] >= t0)]
            self.loot_marks.append((t0, bool(on), key, name))
            self.loot_marks.sort(key=lambda m: m[0])
            self.version += 1
            self.log("parti", "Ortak loot %s%s" % ("AÇIK: değerli droplar partideki kişilere pay edilir" if on
                                                   else "KAPALI: herkes kendi aldığını alır",
                                                   " · " + name if name else ""), "info")

    def loot_state(self, now=None):
        """Ana ekran için: {'on', 'karar', 'slot', 'since', 'ask', 'party', 'chars'}. ask: partideyken bu slot
        için karar yok (ve 'Ortak loot sorusu' açık): ana ekranda soru."""
        now = now or time.time()
        _key, st, name = self._loot_seg_at(now)
        on = self.loot_on_at(now)
        chars = list(self.party_timeline[-1][1]) if self.party_timeline else []
        party = self.party_known() and len(chars) >= 2
        return {"on": bool(on), "karar": on is not None, "slot": name, "since": st, "party": party, "chars": chars,
                "ask": bool(on is None and party and self.cfg.get("loot_ask", True))}

    def _party_names(self, main):
        """4.8: partideki oyuncular (sen hariç): Party War Board'dan okunanlar, yoksa 'Parti üyeleri' ayarı."""
        if not self.party_known():
            return []
        if self.party_keys:
            return [self.names.display(("p", k)) for k in self.party_keys]
        return [n for n in (self.names.manual or []) if not core.same_player(n, main)]

    # --------------------------------------------------- parti can barları
    def process_party_hp(self, frame):
        if not self.on("hp_enabled") or not self.party_known():
            with self.lock:
                self.party_hp, self._hp_low, self._hp_alarmed = [], {}, set()
                self._hp_seen = {}
                self.state["hp"] = False
            return
        max_slots = max(2, min(8, max(self.party_now or 0, self.ref)))
        slots = self.hp.analyze(frame, max_slots)
        names = self.hp.read_names(frame, slots)
        now = time.time()
        with self.lock:
            # 4.6.9: uyarı durumu adla değil parti listesindeki SIRAYLA (slot) tutulur. Ad her karede farklı okunabiliyor
            # ('SamGG' / 'iSemGG'): eskiden her yeni yazım ayrı kişi sayılıp ölen üye için peş peşe uyarı geliyordu.
            # Bir slot birkaç kare görünmese de uyarısı sıfırlanmaz (30 sn); yalnız can düzelince biter.
            members = []
            manual = list(self.names.manual)
            for s in slots:
                slot = s["slot"]
                raw = names.get(slot)
                if manual:
                    # 4.7.1: 'Parti üyeleri' yazılıysa yalnız o adlar: OCR'lı ad en yakınına bağlanır, yeni kişi uydurulmaz
                    m = core.match_manual(raw, manual) if raw else None
                    if not s.get("bar", True) and m is None and slot not in self._hp_name:
                        continue
                    if m:
                        self._hp_name[slot] = m
                    who = self._hp_name.get(slot) or "Üye %d" % (slot + 1)
                else:
                    nk = self.names.resolve(raw, party_only=True, create=False) if raw else None
                    if not s.get("bar", True) and (nk is None or nk[0] != "p"):
                        continue                    # boş bar + partide olmayan ad: oyun dünyası, sayma
                    if nk is not None and nk[0] == "p":
                        who = self.main_display() if nk == self.main_key else self.names.display(nk)
                        self._hp_name[slot] = who
                    else:
                        who = self._hp_name.get(slot) or (self.names.display(nk) if nk else "Üye %d" % (slot + 1))
                self._hp_seen[slot] = now
                pct = int(round(s["pct"]))
                members.append({"name": who, "pct": pct, "watched": True, "low": False})
                # 4.7.4: parti can eşiği uyarısı kaldırıldı (kullanıcı isteği); barlar yalnız Parti sekmesinde gösterilir
            for slot in list(self._hp_seen):
                if now - self._hp_seen[slot] > 30:          # 30 sn'dir görünmeyen slot (parti küçüldü)
                    self._hp_seen.pop(slot, None)
                    self._hp_low.pop(slot, None)
                    self._hp_alarmed.discard(slot)
            self.party_hp = members
            self.state["hp"] = False
            self.version += 1

    # ------------------------------------------------------------ parti
    def process_board(self, frame):
        n, idx = core.read_board(frame)
        now = time.time()
        with self.lock:
            self._apply_manual()
            if idx:
                keys = self.names.add_party([idx[k] for k in sorted(idx)])
                # 4.5: tablonun tamamı okunduysa (her satır bir kişi) parti üyeleri = bu satırlar (sen hariç)
                if keys and n == len(idx) == len(keys) and n >= 2:
                    mk = self.main_key[1] if self.main_key else None
                    me = self.main_display()
                    pk = [k for k in keys if k != mk and not core.same_player(self.names.display(("p", k)), me)]
                    if len(pk) == n - 1:
                        self.party_keys = pk
                        self._party_change(pk)
                        if self._party_seen is not None:
                            self._tl_note(now, self._tl_names(self._party_seen))     # 4.8: ortak drop
                        if self._alt:
                            self._apply_alt_map()                                    # 4.8: yan hesaplar
            self.party_hist.append(n)
            self.dbg["board"] = n
            # 4.8: parti tek kişiye ne zaman indi (solo kararı 2 dk sonra verilir; çizelgeye bu an yazılır)
            if n >= 2:
                self._solo_since = None
            elif self._solo_since is None:
                self._solo_since = now
            h = list(self.party_hist)
            if not self.party_timeline and len(h) >= 4 and max(h[-4:]) < 2 and not self.ref:
                self._tl_note(self.started or now, [self.main_display()])           # 4.8: takip partisiz başladı
            # OCR satır kaçırabilir ama olmayan satırı uyduramaz: son okumaların en büyüğü güvenilirdir
            self.party_now = max(h[-3:])
            self.version += 1
            if len(h) < 4:
                return
            if self.ref_auto:
                if not self.ref:
                    # 4.1.1: tek bir hatalı okuma referansı belirlemesin: son 5 okumanın en az 3'ünde aynı sayı
                    if len(h) >= 5:
                        val, cnt = collections.Counter(h[-5:]).most_common(1)[0]
                        if val >= 2 and cnt >= 3:             # partide en az 2 kişi olur; 1 = okuma hatası
                            self.ref = val
                            self.log("parti", "Referans parti sayısı: %d" % self.ref)
                    return
                if min(h[-4:]) > self.ref and min(h[-4:]) >= 2:
                    self.ref = min(h[-4:])
                    self.log("parti", "Partiye katılım: yeni referans %d" % self.ref)
            if not self.ref:
                return
            # 4.1.1: 4 değil 6 okuma (~10 sn) boyunca hep düşükse gerçekten azalmıştır. Tablo birkaç saniye
            # okunamayınca (üstüne bir şey gelmesi, satırın renk değiştirmesi) sahte uyarı çıkıyordu.
            if len(h) < 6:
                return
            cur = max(h[-6:])
            # 4.1.1: Uyarı 4 düşük okumayla başlıyor ama tek bir normal okumayla bitiyordu. Tablonun bir satırı
            # aralıklı okunamayınca uyarı dakikada birkaç kez açılıp kapanıyor (gecede 114 sahte uyarı) ve
            # 120 sn'lik 'yeni referans' sayacı hep sıfırlanıyordu. Artık bitmesi için de ~5 sn kesintisiz
            # normal okuma gerekiyor; aynı düşüş 10 dk içinde tekrar ederse yeniden alarm çalınmıyor.
            if not self.state["party_low"]:
                if cur < self.ref:
                    self.state["party_low"] = True
                    self._low_since = now
                    if cur == 0:
                        msg = "Parti tablosu görünmüyor (parti dağıldı ya da pencere kapandı)"
                    else:
                        msg = "Parti %d → %d kişi (azaldı)" % (self.ref, cur)
                    key, last_t = self._party_alarm
                    if key == (self.ref, cur) and now - last_t < 600:
                        # okuma gidip geliyor: pencere her tekrarda uzar, yalnızca ilk tekrar listeye yazılır
                        self._party_alarm = (key, now)
                        self._party_silent = True
                        self.dbg["party_flap"] = self.dbg.get("party_flap", 0) + 1
                        if not self._party_flap_logged:
                            self._party_flap_logged = True
                            self.log("parti", msg + " — tekrar ediyor (tablo okuması gidip geliyor); "
                                              "10 dk sakin kalana kadar yeniden alarm çalınmayacak")
                    else:
                        self._party_alarm = ((self.ref, cur), now)
                        self._party_silent = False
                        self._party_flap_logged = False
                        self._alarm("parti", msg, self.on("alarm_party"))
                return
            if min(h[-4:]) >= self.ref:                     # ~5 sn kesintisiz normal
                self.state["party_low"] = False
                if not self._party_silent:
                    self.log("parti", "Parti sayısı normale döndü (%d)" % self.ref)
            elif self.ref_auto and now - self._low_since > 120:
                self.state["party_low"] = False
                if cur >= self.ref:                          # okuma gidip geliyor ama sayı aslında tam
                    if not self._party_silent:
                        self.log("parti", "Parti sayısı normale döndü (%d)" % self.ref)
                elif cur >= 2:
                    self.log("parti", "Parti %d kişiyle devam ediyor, yeni referans %d" % (cur, cur))
                    self.ref = cur
                else:
                    self.log("parti", "Partisiz (solo) devam ediliyor")
                    self.ref = 0
                    self._tl_note(self._solo_since or now, [self.main_display()])    # 4.8: ortak drop
                    self.party_hp, self._hp_low, self._hp_alarmed = [], {}, set()
                    self.state["hp"] = False

    def _party_change(self, pk):
        """4.6: Parti üyeleri ad ad değiştiyse bildir (katılan / ayrılan). Okuma hatasına karşı yeni küme
        art arda 3 tam okumada aynı çıkmalı. İlk okuma sadece kaydedilir."""
        cur = frozenset(pk)
        if self._party_seen is None:
            self._party_seen = cur
            for k in cur:                     # 4.8: ilk okunan üyeler takip başından beri partide sayılır
                self.coins_member[k] = self.coins_shared
            return
        if cur == self._party_seen:
            self._party_cand = (None, 0)
            return
        cand, cnt = self._party_cand
        cnt = cnt + 1 if cand == cur else 1
        self._party_cand = (cur, cnt)
        if cnt < 3:
            return
        joined = [self.names.display(("p", k)) for k in pk if k not in self._party_seen]
        left = [self.names.display(("p", k)) for k in self._party_seen if k not in cur]
        prev, t_prev, c_prev = self._party_last
        now = time.time()
        old = self._party_seen
        self._party_last = (old, now, self.coins_shared)
        self._party_seen = cur
        self._party_cand = (None, 0)
        if prev is not None and cur == prev and now - t_prev < 120:
            # 4.8: o arada gelen coin yanlış kişilere yazıldı: geri al (okunmayan üye kaybetmez, uydurma ad almaz)
            d = self.coins_shared - c_prev
            for k in cur - old:
                self.coins_member[k] += d
            for k in old - cur:
                self.coins_member[k] -= d
                if self.coins_member[k] <= 0:
                    del self.coins_member[k]
            # 4.8: çizelgedeki yanlış küme silinir (ortak drop o arada yanlış kişilere pay edilmesin)
            tl = self.party_timeline
            if len(tl) >= 2 and {n.lower() for n in tl[-1][1]} == {n.lower() for n in self._tl_names(old)}:
                tl.pop()
            # 4.8: 2 dk içinde eski hâline döndü: okuma hatası (ad gidip geliyor), bildirim yok
            self.log("parti", "Parti okuması eski hâline döndü (%s) — okuma hatası sayıldı, bildirilmedi"
                     % ", ".join(sorted(joined + left, key=str.casefold)), "info")
            return
        size = len(pk) + 1
        parts = []
        if left:
            parts.append("Partiden ayrıldı: %s" % ", ".join(sorted(left, key=str.casefold)))
        if joined:
            parts.append("Partiye katıldı: %s" % ", ".join(sorted(joined, key=str.casefold)))
        if parts:
            self.log("parti", "%s — parti artık %d kişi (coin %d kişiye yazılıyor)" % (" · ".join(parts), size, size),
                     "notice" if self.on("party_change_enabled") else "info")
