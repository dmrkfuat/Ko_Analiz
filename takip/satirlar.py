# -*- coding: utf-8 -*-
"""Mesaj kutusu ve sohbet satırları: coin ('Picked up N Coins'), drop ('<ad> got X'), kesilen mob sayımı (coin
vermeyen mobda eşyalardan tahmin), tanınmayan adlar, altın, Genie mesajları ve ölüm / kopma kutusu."""
import collections, os, re, time

import core
import detectors
import itemdb
from takip.ortak import MAIN

_JR_HINT = re.compile(r"\bgot\b|icked|btain", re.I)       # 4.8: okunamayan drop / coin satırı da günlüğe
_ITEM_RE = re.compile(r"^[A-Z][A-Za-z']+(?: (?:[A-Za-z'][A-Za-z']*|\(\+?\d+\)|\+\d+))*$")


def looks_item(label):
    """4.8: tanınmayan ad gerçek bir eşya adına benziyor mu ('Priest Impact' evet, 'P1est lmp#' hayır): yalnız
    bunlar 'değerli mi?' diye sorulur, OCR artığı sorulmaz."""
    return bool(_ITEM_RE.match(label or "")) and len(re.sub(r"[^A-Za-z]", "", label)) >= 5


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
        ts = time.time()
        self.drop_log.append((ts, who, label))
        self.emit("drop", "%s: %s" % (who, label), "info")
        if is_me and self.state["inv"] and self._inv_src == "msg" and time.time() - self._inv_t > 20:
            self.state["inv"] = False
            self._inv_cool = time.time() + 60
            self.log("envanter", "Envanter: yeniden eşya alınabiliyor")
        if ik[0] == "v" and self.itemdb.valuable(label) and self.on("valuable_enabled") \
                and (self.cfg.get("valuable_scope") != "me" or is_me):
            msg = "DEĞERLİ DROP: %s → %s" % (who, label)
            if not self._prices().get(label) and self.on("item_ask", True):
                # 4.8: fiyatı yok (pazarda ilan yok, listede 0): ortak loot payı ve kazanç hesaplanamaz
                msg += " · fiyatı yok: /fiyat %s 5m ya da ana ekrandan yaz" % label
                self._item_q("price", label, who)
            self.log("degerli", msg, "valuable")
        elif ik[0] == "u" and self.on("item_ask", True) and looks_item(label) and self._item_q("new", label, who):
            # 4.8: listede olmayan eşya (30.11: Priest Impact): değerli mi diye sorulur
            self.log("esya", "🆕 Yeni eşya düştü: %s → %s (listede yok). Değerli mi? Ana ekrandan cevapla · Telegram: "
                             "/degerli %s 5m · /normal %s · /degersiz %s" % (who, label, label, label, label), "notice")
        return ts                                   # drop kaydındaki zamanı (değersiz eşyada kayıt yok: None)

    # ---------------------------------------------- 4.8: okunan satır günlüğü
    JOURNAL_MAX = 1500000          # dosya bu boyutu geçince '_eski' olur

    def _jr(self, text, sonuc):
        """Okunan satır günlüğü: ne okundu, neye bağlandı (Drop'lar > Okunan satırlar, Telegram /satirlar,
        Raporlar/satir_gunlugu.txt). 30.11: düşen eşya yakalandı mı, neye yazıldı görülemiyordu."""
        e = "%s  %s  →  %s" % (time.strftime("%d.%m %H:%M:%S"), re.sub(r"\s+", " ", text or "").strip(), sonuc)
        self.line_log.append(e)
        self._line_new.append(e)

    def journal_path(self):
        return os.path.join(core.APP_DIR, "Raporlar", "satir_gunlugu.txt")

    def flush_journal(self):
        """Yeni günlük satırlarını dosyaya ekler (okuma döngüsünden; kilit dışında yazılır)."""
        with self.lock:
            new, self._line_new = self._line_new, []
        if not new or not self.on("line_journal", True):
            return
        p = self.journal_path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if os.path.exists(p) and os.path.getsize(p) > self.JOURNAL_MAX:
                os.replace(p, p[:-4] + "_eski.txt")
            with open(p, "a", encoding="utf-8") as f:
                f.write("\n".join(new) + "\n")
        except OSError:
            pass

    def journal_lines(self, q="", n=300):
        """Son n günlük satırı (q verilirse içinde q geçenler), eskiden yeniye."""
        with self.lock:
            L = list(self.line_log)
        if q:
            q = q.casefold()
            L = [x for x in L if q in x.casefold()]
        return L[-n:]

    def journal_preload(self):
        """Güncellemeden sonra: önceki sürümün dosyaya yazdığı son satırlar belleğe (pencere / Telegram görsün)."""
        p = self.journal_path()
        try:
            with open(p, encoding="utf-8") as f:
                tail = f.read()[-400000:].splitlines()[-self.line_log.maxlen:]
        except OSError:
            return
        with self.lock:
            old = list(self.line_log)
            self.line_log.clear()
            self.line_log.extend([x for x in tail if x.strip()] + old)

    # ---------------------------------------------- 4.8: eşya soruları, satış fiyatı
    ITEM_Q_MAX = 5

    def _item_q(self, kind, label, who):
        """Ana ekranda / Telegram'da sorulacak eşya sorusu: oturumda eşya başına bir kez. Kilit altında çağrılır."""
        key = (kind, label.casefold())
        if key in self._item_q_seen:
            return False
        self._item_q_seen.add(key)
        qs = [q for q in self.item_questions if q["name"].casefold() != label.casefold()]
        self.item_questions = (qs + [{"kind": kind, "name": label, "who": who, "t": time.time()}])[-self.ITEM_Q_MAX:]
        self.version += 1
        return True

    def answer_item_q(self, name):
        """Soru cevaplandı (ya da 'Sonra'): karttan kalkar, bu oturumda yeniden sorulmaz."""
        with self.lock:
            n = len(self.item_questions)
            self.item_questions = [q for q in self.item_questions if q["name"].casefold() != (name or "").casefold()]
            self.version += 1
            return len(self.item_questions) != n

    def set_sale(self, label, price):
        """Gerçek satış fiyatı (tanesi): bu takipte kazanç, ortak loot payı ve rapor bu fiyatla. price None/0: kaldır."""
        with self.lock:
            label = re.sub(r"\s+", " ", label or "").strip()
            if not label:
                return False
            if price:
                self.sale_prices[label] = int(price)
                self.log("bilgi", "Satış fiyatı: %s tanesi %s (bu takipte kazanç bu fiyatla)"
                         % (label, core.fmt_coin(int(price))), "info")
            elif self.sale_prices.pop(label, None) is None:
                return False
            else:
                self.log("bilgi", "Satış fiyatı kaldırıldı: %s" % label, "info")
            self._ortak_c = (None, None)
            self.version += 1
            return True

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

    def set_grade(self, who, label, level, ts=None):
        """4.8 (birleştirme): bir dropun + seviyesini işaretler. Oyunun mesajında seviye yazmaz; işaretlenmeyen drop
        eşyanın varsayılan seviyesinde sayılır (silah / zırh +1, takı +0). Drop 'Ad (+N)' etiketine taşınır (varsayılan
        seviye: ekisiz 'Ad'); adet, kazanç, ortak loot payı ve rapor o seviyenin fiyatıyla. ts: dropun zamanı
        (verilmezse kişinin bu etiketteki SON dropu). Dönüş: yeni etiket; yapılamazsa ValueError (nedeniyle)."""
        with self.lock:
            try:
                level = int(level)
            except (TypeError, ValueError):
                raise ValueError("+ seviyesi sayı olmalı")
            if not 0 <= level <= itemdb.MAX_GRADE:
                raise ValueError("+ seviyesi 0 ile %d arasında olmalı" % itemdb.MAX_GRADE)
            db = self.itemdb
            base, _old = db.resolve(label)
            if base not in db.items:
                raise ValueError("Önce eşyayı listeye ekle: %s" % label)
            new = itemdb.grade_label(base, level, db.base_grade(base))
            idx = None
            for i in range(len(self.drop_log) - 1, -1, -1):
                t, w, l = self.drop_log[i]
                if w == who and l == label and (ts is None or abs(t - float(ts)) < 0.002):
                    idx = i
                    break
            if idx is None:
                raise ValueError("Bu drop bulunamadı: %s · %s" % (who, label))
            if new == label:
                return new
            main = self.main_display()
            nk = next((k for k in self.items if self.items[k].get(("v", label), 0) > 0
                       and (main if k in (MAIN, self.main_key) else self.names.display(k)) == who), None)
            if nk is None:
                raise ValueError("Bu drop sayımda bulunamadı: %s · %s" % (who, label))
            ctr = self.items[nk]
            ctr[("v", label)] -= 1
            if ctr[("v", label)] <= 0:
                del ctr[("v", label)]
            ctr[("v", new)] += 1
            self.drop_log[idx] = (self.drop_log[idx][0], who, new)
            self._ortak_c = (None, None)
            self.version += 1
            price = self._prices().get(new, 0)
            shown = new if new != base else "%s (+%d)" % (base, level)
            self.log("bilgi", "+ seviyesi: %s · %s → %s%s" % (who, label, shown,
                                                           " · tanesi %s" % core.fmt_coin(price) if price else ""), "info")
            return new

    def handle_line(self, text):
        with self.lock:
            p = core.parse_line(text, self.names.score)
            if not p:
                if _JR_HINT.search(text or ""):
                    self._jr(text, "okunamadı (satır biçimi tanınmadı)")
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
                self._jr(text, "coin +%s%s" % (core.fmt_int(p[1]), " (satır başı kesik)" if len(p) > 2 else ""))
            elif kind == "coin_bad":
                self.coin_bad += 1
                self._jr(text, "coin satırı (miktar okunamadı)")
            elif kind == "pickup":
                self._hit_loot(time.time())             # 4.8: loot geldi: vurulan mob öldü
                ik = self.itemsb.resolve(p[1])
                if ik:
                    now = time.time()
                    for i, (t, gk) in enumerate(self.recent_got):   # 'got' satırı önce gelmiş: zaten sayıldı
                        if gk == ik and now - t <= self.PICKUP_WINDOW:
                            del self.recent_got[i]
                            self._jr(text, "kendi aldığın: %s ('got' satırıyla zaten sayıldı)" % self.itemsb.display(ik))
                            return
                    self.pending.append((now, ik))
                    self._jr(text, "kendi aldığın: %s%s" % (self.itemsb.display(ik), " ('got' satırı beklenir)"
                                                             if self.party_known() else ""))
            elif kind == "item":
                pk = self.party_known()
                nk = self.names.resolve(p[1], party_only=pk, create=not pk)
                ik = self.itemsb.resolve(p[2])
                if ik is None:
                    self._jr(text, "eşya adı okunamadı")
                    return
                rec, note = None, ""
                if nk is None:
                    nk, rec, note = self._unknown_member(p[1])
                ts = self._add_item(nk, ik)
                if rec is not None:                     # aday ad: kişi açılırsa bu drop ona taşınacak
                    rec["items"].append(ik)
                    if ts is not None:
                        rec["ts"].append(ts)
                who = self.main_display() if nk in (MAIN, self.main_key) else self.names.display(nk)
                label = self.itemsb.display(ik)
                self._jr(text, "%s → %s%s%s" % (who, label, " (listede yok)" if ik[0] == "u" else (
                    " ★ değerli" if self.itemdb.valuable(label) else (" (değersiz)" if self.itemdb.junk(label) else "")),
                    note))
                for i, (_t, pk) in enumerate(self.pending):     # aynı eşyanın 'Picked up' satırı
                    if pk == ik:
                        del self.pending[i]
                        break
                else:
                    self.recent_got.append((time.time(), ik))

    def _roster_full(self):
        """Parti tablosu şu an okunuyor ve tablodaki herkesin adı onaylı mı (sen + onaylı üyeler >= tablodaki kişi)?"""
        n = self.party_now or 0
        return n >= 2 and self._party_seen is not None and len(self._party_seen) + 1 >= n

    def _unknown_member(self, raw):
        """Partideyken drop satırındaki ad bilinen üyelere bağlanamadı -> (kişi anahtarı, aday kaydı | None, günlük
        notu). Drop her durumda SAYILIR (4.8 birleştirme: Engin'in kuralı bizim ad defterine uyarlandı; eskiden tek
        görülen ad hiç sayılmıyordu, parti toplamı eksik kalıyordu):
          * Parti tablosu tam okunuyorsa (herkesin adı belli) bu ad yeni biri OLAMAZ, bozuk okunmuştur: belirgin biçimde
            en yakın üyeye yazılır (NameBook.nearest); o da yoksa 'Okunamayan ad' satırında toplanır.
          * Tablo tam değilse ya da ad bilinen bir üyenin yan hesabı gibi duruyorsa (PressDreasen / PressDreas) ad
            ADAYDIR: drop 'Okunamayan ad'da bekler, aynı ad 2. kez görülünce parti üyesi sayılır ve bekleyen dropları
            ona taşınır (4.7.4: bozuk okunan ad tek seferliktir, gerçek yeni üye tekrar tekrar görünür).
        'Okunamayan ad'daki droplar Drop'lar'da 'Bu kişi aslında…' ile doğru kişiye taşınır."""
        nm = core._clean_name(raw)
        full = self._roster_full()
        if len(nm) < 4 or (full and not self.names.twin(nm)):
            k = self.names.nearest(nm) if full else None
            if k is not None:
                return ("p", k), None, " · ad bozuk okundu ('%s'): en yakın üye" % nm
            return core.UNREAD, None, " · ad okunamadı ('%s'): Drop'lar'da 'Bu kişi aslında…' ile taşıyabilirsin" % nm
        d = core._ds(nm)
        key = next((k for k in self._unk_names if core._ratio(d, core._ds(k)) >= 0.85
                    and not core.distinct_names(core._nk(nm), core._nk(k))), None)
        rec = self._unk_names.setdefault(key or nm, {"n": 0, "items": [], "ts": []})
        rec["n"] += 1
        if rec["n"] < 2:
            return core.UNREAD, rec, " · '%s' partide tanınmadı: aynı ad 2. kez görülünce o kişiye taşınır" % nm
        self._unk_names.pop(key or nm, None)
        k = self.names.party.add(nm)
        self.names.trusted.add(k)
        nk = ("p", k)
        self._unread_move(nk, rec)
        self.log("parti", "Partide yeni ad: %s (tabloda / ayarda yok; 'Parti üyeleri'ne ekleyebilirsin)" % nm)
        return nk, None, ""

    def _unread_move(self, nk, rec):
        """Aday adın 'Okunamayan ad'da bekleyen droplarını açılan kişiye taşır (adetler + drop kaydı)."""
        held = self.items.get(core.UNREAD)
        if held is None:
            return
        for it in rec["items"]:
            if held.get(it, 0) > 0:
                held[it] -= 1
                if held[it] <= 0:
                    del held[it]
                self.items[nk][it] += 1
        if not held:
            del self.items[core.UNREAD]
        ts = set(rec["ts"])
        if ts:
            disp = self.names.display(nk)
            self.drop_log = collections.deque(
                ((t, disp if (w == core.UNREAD_NAME and t in ts) else w, l) for t, w, l in self.drop_log),
                maxlen=self.drop_log.maxlen)
        self._ortak_c = (None, None)
        self.version += 1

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
    def _dead_src(self, src, val, now):
        """4.8 (birleştirme): ölüm durumu iki kaynaktan — 'yazi' (ekrandaki ölüm yazısı) ve 'can' (kendi can 0
        okunuyor). Biri yeterse karakter ölü sayılır; ikisi de bitince durum sona erer (iki kaynak birbirinin
        uyarısını açıp kapatmasın). Kilit altında çağrılır."""
        self._dead[src] = bool(val)
        dead = any(self._dead.values())
        if dead and not self.state["dead"]:
            self.state["dead"] = True
            self._dead_t = now                              # 4.7: ölüp town'da doğunca satış -> yeni tur
            self._alarm("dead", "KARAKTER ÖLDÜ" + (" (can 0 okunuyor)" if src == "can" else ""), self.on("alarm_dead"))
        elif not dead and self.state["dead"]:
            self.state["dead"] = False
            self.log("dead", "KARAKTER ÖLDÜ durumu sona erdi")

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
                    if self._pos[key] >= 2:
                        if key == "dead":
                            self._dead_src("yazi", True, now)
                        elif not self.state[key]:
                            self.state[key] = True
                            self._alarm(key, msg, self.on(opt))
                else:
                    self._neg[key] += 1
                    self._pos[key] = 0
                    # tek karelik okuma hatası durumu sıfırlamasın
                    if self._neg[key] >= 3:
                        if key == "dead":
                            self._dead_src("yazi", False, now)
                        elif self.state[key]:
                            self.state[key] = False
                            self.log(key, msg.split(" (")[0] + " durumu sona erdi")
