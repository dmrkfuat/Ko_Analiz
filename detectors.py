# -*- coding: utf-8 -*-
"""Ek algılayıcılar: kayan yazı kutusu okuyucu (log/sohbet), parti can barları, Genie mesajları."""
import os, re, time, collections

import numpy as np
import cv2

import core


def _noise(text):
    """Sayılmayan mavi satır (can/mana yenilenmesi): önbellekten verilebilir."""
    t = re.sub(r"\s+", "", text or "").lower()
    return "recov" in t or "ecovere" in t


def _key(text):
    """4.6.8: kurtarma okumasında satırları metinle eşlemek için sade biçim."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _same_text(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) < 8:
        return False
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.9


def _distinct(k):
    """Sık tekrarlanan 'HP / SP Recovered' dışındaki satırlar (coin miktarı, eşya adı) ayırt edicidir."""
    return bool(k) and "recov" not in k and "ecovere" not in k


def _strict(a, b):
    """Piksel olarak aynı satır mı? (her 8 piksellik blok yakın olmalı: tek rakam farkı bile ayırır)"""
    return float(np.abs(a - b).reshape(12, 16, 8).mean(axis=(0, 2)).max())


_COIN_NUM = re.compile(r"(icked\s*up\D{0,4})(\d[\d.,']*)(\s*C)", re.I)


def _tight_span(frame, a, b, pad=2, ctx=8):
    """4.8: satırın yazısının gerçek üst / alt sınırı. Izgara kırpması (satır aralığına göre) komşu satırın
    kenarını da alabiliyor; o artık 9'u 3 okutuyordu (690 -> 630). Yazı maskesi bağlamlı hesaplanır (ince şeritte
    arka plan bulanıklığı bozulmasın), [a-pad, b+pad] içinde ızgarayla en çok örtüşen mürekkep satırı alınır;
    satırlar birbirine değmişse ızgaranın ±1 pikseline kırpılır."""
    H = frame.shape[0]
    c0, c1 = max(0, a - ctx), min(H, b + ctx)
    m = core.text_mask(frame[c0:c1]).any(axis=1)
    lo, hi = max(c0, a - pad), min(c1, b + pad)
    runs, s0 = [], None
    for y in range(lo, hi + 1):
        v = y < hi and m[y - c0]
        if v and s0 is None:
            s0 = y
        elif not v and s0 is not None:
            runs.append((s0, y))
            s0 = None
    if not runs:
        return a, b
    ra, rb = max(runs, key=lambda r: min(r[1], b) - max(r[0], a))
    if rb - ra > (b - a) + 3:
        ra, rb = max(ra, a - 1), min(rb, b + 1)
    return ra, rb


class LineReader(object):
    """Kayan bir yazı kutusundan (mesaj kutusu, sohbet) yalnızca YENİ satırları okur.

    KO'da satırlar sabit aralıklıdır (1080p'de 15 px). Satırlar bu ızgaraya oturtulur; böylece bir satır
    bir karede soluk kalıp görünmese bile satır sırası kaymaz. Her ızgara satırı için 'okundu' işareti
    tutulur ve kutu kaydıkça satırla birlikte taşınır: mavi (coin/drop) bir satır yalnızca bir kez sayılır,
    ilk karede gözden kaçmışsa bir sonraki karede yine (tek kez) sayılır.
    Hizalama bulunamazsa birkaç kare beklenir; yine olmazsa görünen satırlar 'okundu' sayılıp devam edilir
    (çift saymaktansa nadiren bir satır kaçırmak)."""
    MAX_WAIT = 0                    # 4.6.8: hizalama kaybolunca beklemeden kurtarma okuması (kayıtla denendi)
    HIST = 4                        # önceki kaç karenin mavi satırlarıyla karşılaştırılır
    MEM = 300                       # 4.8: okunmuş mavi satır hafızası (piksel imzası, kutudaki sırayla)
    MEM_SAME = 10.0                 # hafızadaki satırla aynı sayılma eşiği (_strict)

    def __init__(self, crop_right=38):
        self.crop_right = crop_right
        self.prev = None                # (imzalar, mavi, okundu, satır_var)
        self.blue_hist = collections.deque(maxlen=self.HIST)   # [(satır_no, imza)] son karelerin mavi satırları
        self.recorder = None            # teşhis: fn(kare, karar_sözlüğü)
        self.diffs = collections.deque(maxlen=400)   # blok başlangıç farkları (aralık tahmini için)
        self._p, self._p_n = None, 0
        self._ph = None                 # [sin, cos] toplamı (faz için)
        self.rows_avg = None
        self.fails = 0
        self.gaps = 0
        self.cache = collections.deque(maxlen=300)        # (imza, metin)
        self.stats = {"rows": 0, "blue": 0, "ocr": 0, "align_fail": 0, "last": "", "cached": 0,
                      "skipped": 0, "late": 0, "pitch": 0.0, "veto": 0, "recover": 0, "recovered": 0,
                      "mem_veto": 0, "coin_check": 0, "coin_fix": 0}
        self.recent = collections.deque(maxlen=120)        # 4.6.8: sırayla okunan mavi satırlar (sade metin)
        # 4.8: okunmuş (sayılmış ya da okunmuş sayılan) mavi satırların imzaları, kutudaki sırayla. Kutu yukarı
        # kaydırılıp (fare tekerleği / sohbet sekmesi) geri gelince eskiden son satırlar yeniden sayılıyordu: önceki
        # karelerin hafızası yalnız ~1 sn'ydi. Bu hafıza ile kutu ne kadar gidip gelirse gelsin okunan satır bir kez sayılır.
        self.mem = []

    def reset(self):
        self.prev = None
        self.fails = 0
        self.blue_hist.clear()
        self.mem = []

    def _cached(self, sig):
        for s, t in self.cache:
            d = np.abs(s - sig).reshape(12, 16, 8).mean(axis=(0, 2))
            if d.max() < 8.0:                                 # sıkı eşleşme: rakam farkı bile eşleşmez
                return t
        return None

    def _grid(self, rows):
        """Satır aralığı ve fazı (kareler boyunca kararlı tahmin).
        4.2: Aralık, son ~400 blok başlangıç farkının hepsini birden en iyi açıklayan EN BÜYÜK değer olarak seçilir
        (farklar aralığın tam katlarıdır: 15, 30, 45...). Eskiden tek karedeki farklardan seçiliyordu; ekranda
        yapışık satır blokları çoğalınca 30 öğreniliyor, satırlar bölünmüyor ve drop'lar kaçıyordu."""
        starts = [a for a, _b in rows]
        self.diffs.extend(y - x for x, y in zip(starts, starts[1:]) if 8 <= y - x <= 90)
        if len(self.diffs) < 12:
            return None
        if self._p is None or self._p_n >= 15 or len(self.diffs) < 150:   # veri azken her karede, sonra ~15 karede bir
            self._p_n = 0
            D = np.array(self.diffs, np.float64)
            fits = []
            for c in np.arange(9.0, 40.01, 0.25):
                k = np.round(D / c)
                ok = (k >= 1) & (np.abs(D - k * c) <= 1.0)
                fits.append((ok.mean(), c))
            top = max(f for f, _c in fits)
            c = max(c for f, c in fits if f >= 0.9 * top)    # hepsini açıklayanların en büyüğü (15; 7.5 ya da 30 değil)
            k = np.round(D / c)
            ok = (k >= 1) & (np.abs(D - k * c) <= 1.0)
            self._p = float(np.median(D[ok] / k[ok])) if ok.any() else c
        self._p_n += 1
        p = self._p
        ang = np.array(starts, np.float64) * 2 * np.pi / p
        sc = np.array([np.sin(ang).sum(), np.cos(ang).sum()])
        self._ph = sc if self._ph is None else 0.8 * self._ph + sc
        phase = (np.arctan2(self._ph[0], self._ph[1]) * p / (2 * np.pi)) % p
        self.stats["pitch"] = round(p, 2)
        return p, phase

    @classmethod
    def _align(cls, ps, pb, ph, cs, cb, ch):
        """Önce piksel-sıkı karşılaştırma (hasar sayıları farklı satırlar karışmaz), olmazsa gevşek."""
        r = cls._align1(ps, pb, ph, cs, cb, ch, lambda a, b: _strict(a, b) <= 10.0)
        if r is None:
            r = cls._align1(ps, pb, ph, cs, cb, ch, lambda a, b: core.sig_dist(a, b) <= 22.0)
        return r

    @staticmethod
    def _align1(ps, pb, ph, cs, cb, ch, same, min_ratio=0.85):
        """Izgara satırlarında kayma miktarı -> yeni satırların başladığı indeks (None: bulunamadı).
        Sadece iki karede de görünen satırlar karşılaştırılır. 4.7.2: oranı tutan kaymalardan EN ÇOK satırı
        eşleşen seçilir (eşitlikte yüksek oran, sonra az kayma). Eskiden en yüksek oran seçiliyordu: kutu hiç
        kaymamışken 25/26 (%96) eşleşmeyi, 24 satır kaymada yalnız 2 satırlık %100 eşleşme yeniyor, eski satırlar
        yeni sanılıp coin / drop ikinci kez sayılıyordu."""
        N = len(cs)
        best, bkey = None, None
        for sft in range(0, N):
            ov = N - sft
            ok = n = 0
            for i in range(ov):
                j = i + sft
                if not (ph[j] and ch[i]):
                    continue
                n += 1
                if pb[j] == cb[i] and same(ps[j], cs[i]):
                    ok += 1
            if n < min(4, max(2, ov // 3)):
                continue
            r = ok / float(n)
            if r >= min_ratio:
                key = (ok, r, -sft)
                if bkey is None or key > bkey:
                    best, bkey = ov, key
        return best

    def _seen_before(self, cur_blue):
        """Şimdiki mavi satırlardan, son karelerde zaten görünmüş olanlar (satır_no kümesi).
        Bir satır kutuda sadece yukarı kayar: önceki karedeki konumu >= şimdiki konum. Aynı yazılı
        satırlar bire bir eşlenir; böylece aynı metinli YENİ bir satır (en altta) eskisiyle karışmaz."""
        seen = set()
        for old in self.blue_hist:
            used = set()
            for i, sig in sorted(cur_blue):
                for j, osig in sorted(old):
                    if j >= i and j not in used and _strict(sig, osig) <= 8.0:
                        used.add(j)
                        seen.add(i)
                        break
        return seen

    # ------------------------------------------------ 4.8: okunmuş satır hafızası
    # komşu eşleşme adımları (görünen, hafıza): tam ardışık; hafızada bir satır görünmüyor (soluk); görünen bir satır
    # hafızada yok (hiç okunmamış); ikisi birden. Satırlar kutuda ardışıktır: daha büyük boşluk eşleşme sayılmaz.
    _STEPS = ((1, 1), (1, 2), (2, 1), (2, 2))

    def _chains(self, vis):
        """Görünen mavi satırları (üstten alta imzalar) hafızadaki okunmuş satırların ARDIŞIK bir parçasına oturtur.
        Aynı yazılı satırlar (SP Recovered, aynı drop) çok olduğu için tek satır değil, sıra eşlenir.
        Dönüş: (son_zincir, en_iyi_zincir) — son_zincir hafızanın son iki satırından birinde biten en uzun eşleşme
        (eşitlikte üstteki görünen satır: art arda gelen aynı iki drop'tan alttaki yeni sayılır); en_iyi_zincir
        hafızanın herhangi bir yerinde biten en uzun eşleşme. Zincir: [(görünen_sıra, hafıza_sıra)]"""
        S, m = len(self.mem), len(vis)
        if not S or not m:
            return [], []
        st = np.stack(self.mem).reshape(S, 12, 16, 8)
        M = np.zeros((m, S), bool)
        for k, sig in enumerate(vis):
            M[k] = np.abs(st - sig.reshape(1, 12, 16, 8)).mean(axis=(1, 3)).max(axis=1) <= self.MEM_SAME
        L = np.zeros((m + 2, S + 2), np.int32)       # L[k+2, q+2]: (k, q)'da biten zincirin uzunluğu
        for k in range(m):
            prev = np.maximum.reduce([L[k + 2 - dk, 2 - dq:S + 2 - dq] for dk, dq in self._STEPS])
            L[k + 2, 2:] = np.where(M[k], prev + 1, 0)

        def back(k, q):
            chain = [(k, q)]
            v = L[k + 2, q + 2]
            while v > 1:
                for dk, dq in self._STEPS:
                    if k - dk >= 0 and q - dq >= 0 and L[k - dk + 2, q - dq + 2] == v - 1:
                        k, q = k - dk, q - dq
                        break
                chain.append((k, q))
                v -= 1
            chain.reverse()
            return chain

        core_L = L[2:, 2:]
        best_t = None
        for q in (S - 1, S - 2):
            if q < 0:
                continue
            col = core_L[:, q]
            v = int(col.max())
            if v and (best_t is None or v > best_t[0]):
                best_t = (v, int(np.nonzero(col == v)[0].min()), q)
        tchain = back(best_t[1], best_t[2]) if best_t else []
        v = int(core_L.max())
        if not v:
            return tchain, []
        ks, qs = np.nonzero(core_L == v)
        q = int(qs.max())
        achain = back(int(ks[qs == q].min()), q)
        return tchain, achain

    def _mem_judge(self, vis, cand, jump=False):
        """cand: görünen sıraları (yeni sanılan mavi satırlar). jump: kutu sıçradı (hizalama bulunamadı).
        Dönüş: (zaten okunmuş olanlar kümesi, zincir) ya da hafıza bu kutuyu tanımıyorsa (None, zincir)."""
        tchain, achain = self._chains(vis)
        m = len(vis)
        if len(tchain) < 2 or (jump and len(tchain) < len(achain) - 1):
            # hafızanın sonuna oturmuyor. Görünenlerin hepsi (biri hariç) hafızanın ortasına oturuyorsa kutu geriye
            # kaydırılmıştır (fare tekerleği / sohbet sekmesi): hiçbiri yeni değil. Normal akışta (hizalama bulundu)
            # yalnız hafızanın sonu hiç tutmuyorsa ve en az 4 satır oturuyorsa: aynı yazılı satır kalıpları (SP
            # Recovered, aynı coin miktarı) hafızanın ortasında tesadüfen tekrar edebilir, yeni satırlar kaçmasın.
            if len(achain) >= max(3, m - 1) and (jump or len(achain) >= 4):
                return set(cand), achain
            return None, tchain
        chain = tchain
        qmap = dict(chain)
        first_k, (last_k, last_q) = chain[0][0], chain[-1]
        tail = len(self.mem) - 1
        old = set()
        for k in cand:
            if k in qmap or k < first_k:
                old.add(k)
            elif k > last_k:
                if last_q == tail - 1 and k == last_k + 1 and core.sig_dist(vis[k], self.mem[tail]) <= 22.0:
                    old.add(k)            # son okunan satır bu karede biraz farklı görünüyor
            else:
                # zincirin arasında eşleşmeyen satır: hafızada iki komşusunun arasında benzeri varsa eskidir; yoksa
                # hiç okunmamış (önceki karelerde soluk kalmış) satırdır -> yeni
                qa = max(q for kk, q in chain if kk < k)
                qb = min(q for kk, q in chain if kk > k)
                if any(core.sig_dist(vis[k], self.mem[q]) <= 22.0 for q in range(qa + 1, qb)):
                    old.add(k)
        return old, chain

    def _mem_update(self, vis, chain, strong, counted):
        """Okunan / okunmuş sayılan satırları hafızaya kutudaki sırasıyla ekler. Hafıza kutuyu tanımıyorsa (zayıf
        eşleşme) sonuna oturan satırlardan sonraki görünen satırların hepsi (artık okunmuş) sona eklenir; geçmiş
        silinmez (kutu çok geriye kaydırılıp dönünce son satırlar yine tanınsın)."""
        if not strong:
            self.mem.extend(vis[chain[-1][0] + 1:] if chain else vis)
        elif counted:
            qmap = dict(chain)
            last_k = chain[-1][0]
            ins, tail_add, prev_q = [], [], None
            for k in range(len(vis)):
                if k in qmap:
                    prev_q = qmap[k]
                elif k in counted:
                    if k > last_k:
                        tail_add.append(vis[k])
                    elif prev_q is not None:
                        ins.append((prev_q + 1, vis[k]))
            for pos, sig in reversed(ins):
                self.mem.insert(pos, sig)
            self.mem.extend(tail_add)
        if len(self.mem) > self.MEM:
            del self.mem[:len(self.mem) - self.MEM]

    def _ocr_rows(self, frame, spans):
        """Satırları okur: [(a, b)] -> [metin].
        4.8 (birleştirme, Engin'in okuyucusundan): bir karenin satırları TEK tesseract işleminde okunur (her işlem
        açılışı 80-250 ms; hızlı akan kutuda kare başına birkaç satır geliyordu).
        4.8: coin satırında miktar ikinci kez, satırın KENDİ yazısının sınırlarından kesilerek okunur; iki okuma
        tutmazsa üçüncü okuma (ölçek 5) hakemdir. 30.11 ölçümü: ızgara kırpmasına komşu satırın kenarı girince 9 -> 3
        okunuyordu (690 / 900 / 990 coin 630 / 300 / 930; 182 coin satırında 3 hata). Doğrulamalar da topludur:
        kare başına en çok 3 tesseract işlemi."""
        if not spans:
            return []
        texts = [t.strip() for t in core.ocr_many(
            [core.prep_for_ocr(frame[max(0, a - 2):b + 2], 4) for a, b in spans], psm=7)]
        chk = [(k, m) for k, m in ((k, _COIN_NUM.search(t)) for k, t in enumerate(texts)) if m]
        if not chk:
            return texts
        crops = []
        for k, _m in chk:
            ta, tb = _tight_span(frame, *spans[k])
            crops.append(frame[max(0, ta - 1):tb + 1])
        second = core.ocr_many([core.prep_for_ocr(c, 4) for c in crops], psm=7)
        self.stats["coin_check"] += len(chk)
        bad = []
        for j, (k, m) in enumerate(chk):
            r0 = re.sub(r"\D", "", m.group(2))
            m2 = _COIN_NUM.search(second[j])
            r1 = re.sub(r"\D", "", m2.group(2)) if m2 else ""
            if not (r1 and r1 == r0):
                bad.append((j, k, m, r0, r1))
        if bad:
            third = core.ocr_many([core.prep_for_ocr(crops[j], 5) for j, _k, _m, _r0, _r1 in bad], psm=7)
            self.stats["coin_check"] += len(bad)
            for (j, k, m, r0, r1), t3 in zip(bad, third):
                m3 = _COIN_NUM.search(t3)
                r2 = re.sub(r"\D", "", m3.group(2)) if m3 else ""
                best = collections.Counter(r for r in (r0, r1, r2) if r).most_common(1)
                val = best[0][0] if best and best[0][1] >= 2 else (r1 or r0)
                if val != r0:
                    self.stats["coin_fix"] += 1
                    texts[k] = texts[k][:m.start(2)] + val + texts[k][m.end(2):]
        return texts

    def _ocr_row(self, frame, a, b):
        return self._ocr_rows(frame, [(a, b)])[0]

    def read(self, frame, want):
        """want(mavi_mi) -> bool : o satır okunsun mu. Dönüş: [(mavi_mi, metin)]"""
        if self.crop_right:
            frame = frame[:, :max(40, frame.shape[1] - self.crop_right)]
        H = frame.shape[0]
        mask = core.text_mask(frame)
        # 4.1.1: bloklar bölünmeden alınır (her blok bir satırın tepesinden başlar: aralık/faz buradan öğrenilir),
        # sonra satır aralığına göre bölünür (birbirine değen satırlar ayrılır).
        raw = core.segment_rows(mask, split=False)
        p0 = self._p
        rows = core.split_rows(raw, p0) if p0 else core.segment_rows(mask)
        self.stats["rows"] = len(rows)
        # 4.8: satırların çoğu bölgenin sol kenarına değiyorsa bölge yazıyı kesiyor (mesaj kutusu genişlemiş / kaymış)
        self.stats["left_cut"] = round(sum(1 for a, b in rows if mask[a:b, :2].any()) / float(len(rows)), 2) if rows else 0.0
        # kutu bir anlığına örtülmüş (ipucu penceresi vb.): bu kareyi atla, hafızayı bozma
        if self.rows_avg and len(rows) < 0.6 * self.rows_avg:
            self.stats["skipped"] += 1
            return []
        if rows:
            self.rows_avg = len(rows) if self.rows_avg is None else 0.9 * self.rows_avg + 0.1 * len(rows)
        g = self._grid(raw)
        if g is None:
            return []
        p, phase = g
        rows = core.split_rows(raw, p)
        N = int((H - phase) / p) + 2
        empty = np.zeros((12, 128), np.float32)
        sigs, blue, has, span = [empty] * N, [False] * N, [False] * N, [None] * N
        ip = int(round(p))
        for a, _b in rows:
            k = int(round((a - phase) / p)) + 1
            if 0 <= k < N and not has[k]:
                # 4.1.1: her satır ızgaradaki sabit yüksekliğiyle kesilir. Komşusuna değip değmemesine göre satırın
                # yüksekliği (ve imzası) kareden kareye değişmesin; hizalama aynı satırı her karede aynı görsün.
                top = int(round(phase + (k - 1) * p))
                a, b = max(0, top - 1), min(H, top + ip - 1)
                if b - a < 6:
                    continue
                sigs[k] = core.row_sig(mask[a:b])
                blue[k] = bool(core.row_is_blue(frame[a:b], mask[a:b]))
                has[k], span[k] = True, (a, b)
        self.stats["blue"] = sum(blue)
        cur_blue0 = [(i, sigs[i]) for i in range(N) if has[i] and blue[i]]
        vis = [s for _i, s in cur_blue0]
        if self.prev is None or len(self.prev[0]) != N:
            self.prev = (sigs, blue, list(has), has)          # ilk kare: görünenler okunmuş sayılır
            self.blue_hist.appendleft(cur_blue0)
            if self.mem:                                      # ızgara değişti: hafızada olmayan alttakiler de okunmuş
                old, chain = self._mem_judge(vis, list(range(len(vis))), jump=True)
                self._mem_update(vis, chain, old is not None, set(range(len(vis))) - (old or set()))
            else:
                self.mem = list(vis)
            return []
        psigs, pblue, pdone, phas = self.prev
        idx = self._align(psigs, pblue, phas, sigs, blue, has)
        if idx is None:
            self.stats["align_fail"] += 1
            self.gaps += 1
            self.fails += 1
            if self.fails <= self.MAX_WAIT:
                if self.recorder:
                    self.recorder(frame, {"fail": self.fails, "N": N})
                return []                                     # eski hafızayla sonraki kareyi dene
            # 4.6.8: vazgeçip görünenleri 'okundu' saymak yerine kurtarma okuması: mavi satırları metinle son
            # okunanlara eşle, sonrakileri yeni say (kutu çok kaydıysa arada gelen coin / drop kaçmasın)
            out = self._recover(frame, N, sigs, blue, has, span, want)
            self.prev = (sigs, blue, list(has), has)
            self.blue_hist.appendleft(cur_blue0)
            self.fails = 0
            if self.recorder:
                self.recorder(frame, {"recover": True, "N": N, "out": [t for b, t in out if b]})
            return out
        self.fails = 0
        sft = N - idx
        done = [pdone[i + sft] if i < idx and i + sft < N else False for i in range(N)]
        cur_blue = cur_blue0
        seen = self._seen_before(cur_blue)
        out = []
        dec = {"idx": idx, "N": N, "new_blue": [], "veto": [], "mem_veto": []}
        # 4.8: yeni sanılan mavi satırlar okunmuş satır hafızasında var mı (kutu kaydırılıp geri gelmiş olabilir)
        vrow = {i: k for k, (i, _s) in enumerate(cur_blue)}
        cand = [vrow[i] for i in range(N) if has[i] and blue[i] and not done[i] and i not in seen and want(True)]
        mem_old, chain, strong = set(), None, False
        if cand:
            if self.mem:
                old, chain = self._mem_judge(vis, cand)
                strong = old is not None
                mem_old = {cur_blue[k][0] for k in (old or ())}
        counted = set()
        plan = []                                             # [(satır, önbellekteki metin | None)]
        for i in range(N):
            if not has[i]:
                continue
            if blue[i]:
                if done[i] or not want(True):
                    continue
                if i in seen:                                 # hizalama yanılsa bile: bu satır zaten görülmüştü
                    done[i] = True
                    self.stats["veto"] += 1
                    dec["veto"].append(i)
                    continue
                if i in mem_old:                              # 4.8: daha önce okunmuş (hafızada)
                    done[i] = True
                    self.stats["mem_veto"] += 1
                    dec["mem_veto"].append(i)
                    continue
                counted.add(vrow[i])
                if i < idx:
                    self.stats["late"] += 1                   # önceki karede soluk kalmış satır
                dec["new_blue"].append(i)
            elif done[i] or not want(False):
                # 4.8: beyaz satır da yalnız okunmamışsa (eskiden yalnız hizalamanın 'yeni' saydığı satırlar okunuyordu:
                # kutunun altındaki boş ızgara satırları yüzünden yeni beyaz satırların çoğu - ör. hasar - atlanıyordu)
                continue
            text = self._cached(sigs[i])
            # 4.2 hız: mavi satırlardan sadece 'HP/SP Recovered' gibi sayılmayan satırlar önbellekten gelir;
            # coin/drop satırları her zaman yeniden okunur.
            if text is not None and blue[i] and not _noise(text):
                text = None
            plan.append((i, text))
        # 4.8: okunacak satırlar tek seferde (toplu) okunur, sonra eski sırayla işlenir
        need = [i for i, t in plan if t is None]
        got = dict(zip(need, self._ocr_rows(frame, [span[i] for i in need])))
        for i, text in plan:
            if text is None:
                text = got[i]
                self.stats["ocr"] += 1
                if not blue[i] or _noise(text):
                    self.cache.append((sigs[i], text))
            else:
                self.stats["cached"] += 1
            done[i] = True
            self.stats["last"] = text[:40]
            out.append((blue[i], text))
            if blue[i]:
                self.recent.append(_key(text))
        if cand:
            self._mem_update(vis, chain, strong, counted)
        self.prev = (sigs, blue, done, has)
        self.blue_hist.appendleft(cur_blue)
        if self.recorder:
            dec["out"] = [t for b, t in out if b]
            self.recorder(frame, dec)
        return out

    def _recover(self, frame, N, sigs, blue, has, span, want):
        """4.6.8: hizalama kaybolunca kutudaki mavi satırları okuyup son okunan satırların sırasıyla eşler.
        En uzun eşleşen sıranın (ya da ayırt edici tek satırın: coin miktarı, eşya) altındakiler yeni sayılır.
        Hiçbiri tanınmıyorsa (kutu tamamen akıp gitmiş) hepsi yeni sayılır."""
        if not want(True):
            return []
        rows = [i for i in range(N) if has[i] and blue[i]]
        vis = [sigs[i] for i in rows]
        self.stats["recover"] += 1
        tch = []
        if self.mem:
            # 4.8: önce hafızayla: kutu geriye kaydırılmışsa (görünenler hafızanın ortasına oturuyor) hiçbiri yeni
            # değil; hafızanın sonuna oturuyorsa yalnız ondan sonra gelenler yeni. Aradaki eşleşmeyen satırlar burada
            # yeni sayılmaz (kutu yeni sıçradı; yeni satır yalnız altta olur).
            old, chain = self._mem_judge(vis, list(range(len(vis))), jump=True)
            tch = chain
            if old is not None:
                last_k = chain[-1][0]
                new = [k for k in range(len(vis)) if k not in old and k > last_k]
                self.stats["mem_veto"] += sum(1 for k in range(len(vis)) if k in old or k <= last_k)
                out = []
                pl = []
                for k in new:
                    t = self._cached(vis[k])
                    pl.append((k, None if (t is None or not _noise(t)) else t))
                nd = [k for k, t in pl if t is None]
                gt = dict(zip(nd, self._ocr_rows(frame, [span[rows[k]] for k in nd])))
                for k, t in pl:
                    if t is None:
                        t = gt[k]
                        self.stats["ocr"] += 1
                        if _noise(t):
                            self.cache.append((vis[k], t))
                    out.append((True, t))
                    self.recent.append(_key(t))
                self.stats["recovered"] += sum(1 for _b, t in out if not _noise(t))
                self._mem_update(vis, chain, True, set(new))
                return out
        texts = []
        pl = []
        for i in rows:
            t = self._cached(sigs[i])
            pl.append((i, None if (t is None or not _noise(t)) else t))
        nd = [i for i, t in pl if t is None]
        gt = dict(zip(nd, self._ocr_rows(frame, [span[i] for i in nd])))
        for i, t in pl:
            if t is None:
                t = gt[i]
                self.stats["ocr"] += 1
                if _noise(t):
                    self.cache.append((sigs[i], t))
            texts.append(t)
        keys = [_key(t) for t in texts]
        rec = list(self.recent)
        self._mem_update(vis, tch, False, None)     # 4.8: hafıza bu kutuyu tanımadı: görünenler sona eklenir
        if len(rec) < 3:
            start = len(keys)                       # neyle eşleyeceğini bilmiyor: çift saymamak için hiçbirini verme
        else:
            best, start = (0, False), None
            for j in range(len(keys) - 1, -1, -1):
                L, k = 0, 0
                while j - k >= 0 and k < len(rec) and _same_text(keys[j - k], rec[-1 - k]):
                    L += 1
                    k += 1
                if L == 0:
                    # son okunan satır bu değilse: bu satır son okunanlardan biri mi (ayırt ediciyse)
                    if _distinct(keys[j]) and any(_same_text(keys[j], r) for r in rec[-60:]):
                        cand = (1, False)
                    else:
                        continue
                else:
                    cand = (L, True)
                if cand > best:
                    best, start = cand, j + 1
            if start is None:
                known = [j for j, k in enumerate(keys) if _distinct(k) and any(_same_text(k, r) for r in rec)]
                start = (max(known) + 1) if known else 0
        out = []
        for j in range(start, len(keys)):
            out.append((True, texts[j]))
            self.recent.append(keys[j])
        self.stats["recovered"] += sum(1 for t in texts[start:] if not _noise(t))
        return out


# ------------------------------------------------------------------ Genie
GENIE_STOP = re.compile(r"ha?s?st[o0]p+[e3]d?us[i1l]n[gq][gq][e3]n[i1l][e3]", re.I)
GENIE_START = re.compile(r"us[e3]d[gq][e3]n[i1l][e3]", re.I)


def parse_genie(text):
    """'X has stopped using Genie.' -> ('stop', X) ; 'X used Genie.' -> ('start', X) ; değilse None"""
    ds = re.sub(r"\s+", "", text or "")
    m = GENIE_STOP.search(ds)
    if m:
        name = core._clean_name(ds[:m.start()])
        return ("stop", name) if len(name) >= 3 else None
    m = GENIE_START.search(ds)
    if m:
        name = core._clean_name(ds[:m.start()])
        return ("start", name) if len(name) >= 3 else None
    return None


# ------------------------------------------------------- parti can barları
class PartyHP(object):
    """Parti panelindeki can barlarının doluluk oranını piksel sayarak ölçer (OCR yok).
    Panel düzeni (her üye): renkli can barı, hemen altında mavi mana barı, altında sınıf simgesi + ad.

    4.8 (birleştirme): çözümleme Engin'in programındaki yönteme geçti. Eski yöntem yalnız KIRMIZI şeride bakıyordu;
    etki altındaki üyenin can barı turuncu / mor çizilir, canı azalan barın rengi de eşiğin altında kalabiliyordu.
    30.11 ölçümü (programın kaydettiği 595 olay görüntüsü, aynı kutu): parti tablosunun gösterdiği kişi sayısını eski
    yöntem 462 görüntünün 250'sinde (%54) buldu, yeni yöntem 384'ünde (%83; panelin göründüğü görüntülerde %96).
    Yeni yöntem renge değil YAPIYA bakar: önce mavi mana barları bulunur (rengi sabittir), sol kenarları panelin
    sütununu verir; her mana barının hemen üstündeki doygun renkli şerit o üyenin can barıdır. Canı 0 olan (ölü) üye
    mana barından, manası 0 olan üye ızgaradaki yerinden tanınır: slot sayısı = partideki kişi sayısı.
    scale: oyunun arayüz ölçeği (piksel ölçüleri bununla çarpılır)."""
    NAME_EVERY = 10.0
    NAME_Y = (24, 42)             # ad satırı: can barının üst kenarından itibaren (ölçek 1)
    NAME_X = 16                   # barın sol başından itibaren (sınıf simgesinin sağı)
    MANA_H = (2, 9)               # mana barının yüksekliği (piksel aralığı)
    PITCH0 = 51.0                 # ölçek 1'de üyeler arası dikey aralık (595 görüntüde 50-52)

    def __init__(self, scale=1.0):
        self.scale = scale if 0.5 <= scale <= 3.0 else 1.0
        self.tx0 = None           # barın sol başı
        self.full_end = None      # dolu barın sağ ucu (tx0 + görülen en uzun bar)
        self.full_len = 0         # görülen en uzun bar (panel taşınsa da geçerli)
        self.pitch = None         # üyeler arası dikey aralık (kesirli)
        self.dy = None            # can barı üstü -> mana barı üstü
        self.y0 = None
        self.bar_h = 8
        self.names = {}           # slot -> okunan ad
        self._name_t = 0.0
        self._nslots = 0

    def _px(self, v):
        return max(1, int(round(v * self.scale)))

    @staticmethod
    def red_mask(fr):
        """Kırmızı can barı pikseli (otomatik bölge bulucu paneli bununla arar)."""
        b, g, r = fr[:, :, 0], fr[:, :, 1], fr[:, :, 2]
        return (r > 120) & (g < 70) & (b < 70)

    @staticmethod
    def bar_mask(fr):
        """Can barı pikseli: doygun ve mavi olmayan her renk (kırmızı, turuncu, mor...)."""
        b, g, r = (fr[:, :, i].astype(np.int16) for i in range(3))
        mx = np.maximum(np.maximum(b, g), r)
        mn = np.minimum(np.minimum(b, g), r)
        return (mx > 95) & (mx - mn > 55) & (b - r <= 45)

    @staticmethod
    def mana_mask(fr):
        b, g, r = (fr[:, :, i].astype(np.int16) for i in range(3))
        return (b > 100) & (b - r > 60) & (b - g > 25)

    def _open(self, mask):
        """En az 8 piksel (ölçekli) uzunluğundaki yatay şeritleri bırakır: ad yazıları, seçili üyenin sarı çerçevesinin
        dikey kenarları ve sınıf simgelerinin ayrıntıları elenir."""
        k = np.ones((1, self._px(8)), np.uint8)
        return cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, k).astype(bool)

    @staticmethod
    def _row_runs(row):
        """Bir satırdaki kesintisiz True şeritleri: [(sol, sağ)]"""
        xs = np.flatnonzero(row)
        if not len(xs):
            return []
        cut = np.flatnonzero(np.diff(xs) > 1)
        starts = np.concatenate(([xs[0]], xs[cut + 1]))
        ends = np.concatenate((xs[cut], [xs[-1]]))
        return list(zip(starts.tolist(), ends.tolist()))

    @classmethod
    def _runs(cls, mask, hmin, hmax):
        """Yatay şerit bantları: [(üst, alt, sol, sağ)] — her bantta orta satırın en uzun şeridi."""
        on = mask.any(axis=1)
        bands, s = [], None
        for y, v in enumerate(on):
            if v and s is None:
                s = y
            elif not v and s is not None:
                bands.append((s, y))
                s = None
        if s is not None:
            bands.append((s, len(on)))
        out = []
        for a, b in bands:
            if not hmin <= b - a <= hmax:
                continue
            rr = cls._row_runs(mask[(a + b) // 2])
            if rr:
                x0, x1 = max(rr, key=lambda r: r[1] - r[0])
                out.append((a, b, x0, x1))
        return out

    def _icon(self, strip, y, off):
        """Can barı y'de olan üyenin ad satırındaki sınıf simgesi (camgöbeği zeminli küçük kare) var mı?"""
        box = strip[y + self._px(22):y + self._px(44), max(0, off - 2):off + self._px(20)]
        if not box.size:
            return False
        b, g, r = (box[:, :, i].astype(np.int16) for i in range(3))
        return int(((g > 110) & (b > 110) & (r < g - 40) & (np.abs(g - b) < 70)).sum()) >= 25 * self.scale * self.scale

    def _hp_above(self, col, m_top, off):
        """Mana barının (m_top) üstündeki can barı: (üst, alt, uzunluk) ya da None.
        col: panel sütununa kırpılmış 'renkli' maske; off: bar sol kenarının bu kırpımdaki x'i."""
        rows = []
        for y in range(max(0, m_top - self._px(24)), max(0, m_top - 2)):
            ln = 0
            for x0, x1 in self._row_runs(col[y]):
                if abs(x0 - off) <= 3:
                    ln = x1 - x0 + 1
                    break
            rows.append((y, ln))
        y = len(rows) - 1                              # mana barına en yakın, >= 3 satırlık renkli bant
        while y >= 0:
            if rows[y][1] >= 6:
                e = y
                while y >= 0 and rows[y][1] >= 6:
                    y -= 1
                if e - y >= 3:
                    grp = rows[y + 1:e + 1]
                    return grp[0][0], grp[-1][0] + 1, int(np.median([g[1] for g in grp]))
            else:
                y -= 1
        return None

    def analyze(self, fr, max_slots=8):
        """Dönüş: [{"slot": i, "y": can barının üstü, "pct": 0-100, "bar": can_barı_görüldü_mü, "mana": bool}]
        (en fazla max_slots; slot sayısı = partideki kişi sayısı). Oyun dünyasındaki renkli efektler, ad yazıları ve
        sınıf simgeleri 'mana barı + hemen üstünde aynı sol kenardan başlayan renkli şerit' yapısına uymadığı için
        can barı sanılmaz."""
        H, W = fr.shape[:2]
        mh = (self.MANA_H[0], self._px(self.MANA_H[1]))
        cand = self._runs(self._open(self.mana_mask(fr)), *mh)
        if cand:
            lefts = [c[2] for c in cand]
            best = max(lefts, key=lambda x: sum(1 for v in lefts if abs(v - x) <= 2))
            n = sum(1 for v in lefts if abs(v - best) <= 2)
            if n >= 2 or self.tx0 is None or not any(abs(v - self.tx0) <= 3 for v in lefts):
                self.tx0 = int(best)
        if self.tx0 is None:
            return []
        # ikinci geçiş: yalnız panelin sütunu (yandaki efektler bantları bozmasın). Bar uzunluğu henüz bilinmiyorsa
        # ilk turda tüm genişliğe bakılır, uzunluk öğrenilince dar sütunla bir kez daha okunur.
        x_lo = max(0, self.tx0 - 3)
        off = self.tx0 - x_lo
        raw, strip, col, dark, bm = [], None, None, None, None
        for _pass in (0, 1):
            wide = not self.full_len
            x_hi = W if wide else min(W, self.tx0 + max(self.full_len, self._px(60)) + 6)
            strip = fr[:, x_lo:x_hi]
            col = self._open(self.bar_mask(strip))
            dark = strip.max(axis=2) < 60
            bm = self._open(self.mana_mask(strip))
            mana = [m for m in self._runs(bm, *mh) if abs(m[2] - off) <= 3]
            raw, dys, hs = [], [], []
            for m in mana:
                hp = self._hp_above(col, m[0], off)
                if hp:
                    dys.append(m[0] - hp[0])
                    hs.append(hp[1] - hp[0])
                raw.append((m, hp))
            if dys:
                self.dy, self.bar_h = int(np.median(dys)), max(4, int(np.median(hs)))
                self.full_len = max([self.full_len] + [m[3] - off + 1 for m, _h in raw] + [h[2] for _m, h in raw if h])
                # barın tam uzunluğu: yuvanın sağındaki çerçeve çizgisine kadar (çizgide can ve mana satırları ne
                # renkli ne koyudur). Bulunursa kesin değer odur; bulunamazsa (kutu barı kesiyorsa) en uzun bar.
                edges = []
                for m, hp in raw:
                    hy0 = hp[0] if hp else m[0] - self.dy
                    if hy0 < 0:
                        continue
                    hy1 = hy0 + self.bar_h
                    e = ~col[hy0:hy1].any(axis=0) & ~bm[m[0]:m[1]].any(axis=0) \
                        & (dark[hy0:hy1].mean(axis=0) < 0.2) & (dark[m[0]:m[1]].mean(axis=0) < 0.2)
                    ex = np.flatnonzero(e[off + self._px(30):])
                    if len(ex):
                        edges.append(int(ex[0]) + self._px(30))
                if edges and self._px(60) <= sorted(edges)[len(edges) // 2] <= self._px(220):
                    self.full_len = sorted(edges)[len(edges) // 2]
            if not (wide and self.full_len):
                break
        dy = self.dy or self._px(14)
        if self.full_len < self._px(30):
            return []
        self.full_end = self.tx0 + self.full_len - 1
        span = float(self.full_len)
        found = {}
        for m, hp in raw:
            if hp and hp[2] < self.full_len - 5:        # barın boş kısmı koyu olmalı (yuva); değilse bar değildir
                rest = dark[(hp[0] + hp[1]) // 2, off + hp[2] + 1:off + self.full_len]
                if rest.size and rest.mean() < 0.7:
                    continue
            mp = min(100.0, (m[3] - off + 1) / span * 100.0)
            if hp:
                found[hp[0]] = {"y": hp[0], "pct": min(100.0, hp[2] / span * 100.0), "bar": True, "mana": True, "mp": mp}
                continue
            y = m[0] - dy                               # can barı görünmüyor: yuvası koyuysa canı 0 (ölü üye)
            if y < 0:
                continue
            seg = dark[y:y + self.bar_h, off:off + self.full_len]
            if seg.size and seg.mean() >= 0.8:
                found[y] = {"y": y, "pct": 0.0, "bar": False, "mana": True, "mp": mp}
        if not found:
            return []
        ys = sorted(found)
        if len(ys) >= 2:
            d = np.diff(ys).astype(np.float64)
            d = d[(d > self._px(20)) & (d < self._px(420))]
            if len(d):                                  # kesirli tutulur: yuvarlanınca 5. üyede ızgara kayar
                base = float(d.min())
                k = np.maximum(1.0, np.round(d / base))
                ok = np.abs(d / k - base) <= 3.0
                if ok.any():
                    self.pitch = float((d / k)[ok].mean())
        self.y0 = ys[0]
        if self.pitch:
            # manası 0 olan üye: ızgara konumunda renkli can barı + altında koyu (boş) mana yuvası
            kmax = int(round((ys[-1] - ys[0]) / self.pitch))
            for k in range(-1, kmax + 2):
                y = int(round(ys[0] + k * self.pitch))
                if y < 0 or y + dy + 4 > H or any(abs(y - v) <= 4 for v in found):
                    continue
                hp = self._hp_above(col, y + dy, off)
                mseg = dark[y + dy:y + dy + 4, off:off + self.full_len]
                if hp and abs(hp[0] - y) <= 3 and hp[2] >= 8 and mseg.size and mseg.mean() >= 0.8:
                    found[hp[0]] = {"y": hp[0], "pct": min(100.0, hp[2] / span * 100.0), "bar": True, "mana": False}
                    continue
                # iki barı da boş üye (ölü / uzakta): can ve mana yuvaları koyu. Listenin ortasındaysa yeter;
                # uçlardaysa altında sınıf simgesi de aranır (oyun dünyasındaki koyu alan üye sanılmasın).
                hseg = dark[y:y + self.bar_h, off:off + self.full_len]
                if hseg.size and mseg.size and hseg.mean() >= 0.85 and mseg.mean() >= 0.85 \
                        and (0 <= k <= kmax or self._icon(strip, y, off)):
                    found[y] = {"y": y, "pct": 0.0, "bar": False, "mana": False}
            ys = sorted(found)
        if len(found) == 1 and not self._icon(strip, ys[0], off):
            return []                                   # tek başına mavi şerit + simge yok: parti paneli değil
        slots = []
        for y in ys:
            s = found[y]
            s["slot"] = int(round((y - ys[0]) / self.pitch)) if self.pitch else len(slots)
            slots.append(s)
        return slots[:max_slots]

    def name_images(self, fr, slots):
        """Her üyenin ad satırını OCR'a hazırlar: [(slot, görüntü)]. Ad satırının yeri barın ölçülen kalınlığından
        DEĞİL sabit düzenden hesaplanır (kalınlık ölçümü 6-10 piksel arasında oynar: kesit yazının üstünü kırpıyor ya
        da alttaki üyenin çerçevesini içine alıyordu); arayüz ölçeği üyeler arası aralıktan (yoksa ayardan) gelir."""
        H, W = fr.shape[:2]
        k = self.pitch / self.PITCH0 if self.pitch and 0.7 <= self.pitch / self.PITCH0 <= 2.5 else self.scale
        x0 = min(W - 10, (self.tx0 or 0) + int(round(self.NAME_X * k)))
        out = []
        for s in slots:
            y0, y1 = s["y"] + int(round(self.NAME_Y[0] * k)), min(H, s["y"] + int(round(self.NAME_Y[1] * k)))
            if y1 - y0 < 8:
                continue
            out.append((s["slot"], core.prep_for_ocr(fr[y0:y1, x0:W], 4)))
        return out

    def read_names(self, fr, slots, force=False):
        """Ad satırlarını okur: {slot: ad}. Bütün üyeler tek Tesseract çağrısında okunur; okunan metnin TAMAMI
        kullanılır (Tesseract adın ortasına boşluk koyarsa 'Silent Boss' -> SilentBoss; eskiden yalnız ilk parça
        alınıyordu). 30.11 ölçümü: ad satırlarının %93'ü parti tablosundaki adla aynı / benzer okundu (eski kesit ve
        ilk parça kuralıyla %34). Yazı oyun dünyasının üstüne çizildiği için adın sonuna çöp harf eklenebilir
        ('SamGGya'): çağıran adı bilinen üyelere benzerlikle bağlar."""
        now = time.time()
        if not force and now - self._name_t < self.NAME_EVERY and len(slots) == self._nslots:
            return self.names
        self._name_t, self._nslots = now, len(slots)
        imgs = self.name_images(fr, slots)
        names = {}
        for (slot, _im), t in zip(imgs, core.ocr_many([im for _s, im in imgs], psm=7)):
            nm = core._clean_name(t)
            if len(nm) >= 3:
                names[slot] = nm
        self.names = names
        return names


# ---------------------------------------------------------------- envanter
class InventoryReader(object):
    """Ana envanter ızgarasındaki (varsayılan 7 sütun x 4 satır) dolu/boş slotları piksel ölçerek sayar.
    Boş slot: neredeyse siyah. Dolu slot: gri çerçeve + simge (koyu eşyalarda bile çerçeve görünür).
    Envanter penceresi kapalıysa (bölgede oyun dünyası varsa) 'görünmüyor' döner."""

    def __init__(self, cols=7, rows=4):
        self.cols, self.rows = cols, rows

    def cells(self, fr):
        H, W = fr.shape[:2]
        cw, ch = W / float(self.cols), H / float(self.rows)
        out = []
        for r in range(self.rows):
            for c in range(self.cols):
                x0, y0 = int(c * cw), int(r * ch)
                x1, y1 = int((c + 1) * cw), int((r + 1) * ch)
                mx, my = int(cw * 0.12), int(ch * 0.12)      # kenar boşluğu: komşu slot taşmasın
                out.append(fr[y0 + my:y1 - my, x0 + mx:x1 - mx])
        return out

    def gutter_level(self, fr):
        """Slotlar arasındaki aralıkların parlaklığı (envanter açıksa koyu)."""
        H, W = fr.shape[:2]
        g = fr.max(axis=2)
        vals = []
        for c in range(1, self.cols):
            x = int(c * W / float(self.cols))
            vals.append(g[:, max(0, x - 2):x + 2].ravel())
        for r in range(1, self.rows):
            y = int(r * H / float(self.rows))
            vals.append(g[max(0, y - 2):y + 2, :].ravel())
        v = np.concatenate(vals) if vals else g.ravel()
        return float(np.percentile(v, 40))

    def read(self, fr):
        """Dönüş: {"visible": bool, "used": n, "total": n, "cells": [True/False...]}"""
        total = self.cols * self.rows
        if fr is None or fr.size == 0 or fr.shape[0] < self.rows * 8 or fr.shape[1] < self.cols * 8:
            return {"visible": False, "used": 0, "total": total, "cells": []}
        cells = []
        for cell in self.cells(fr):
            g = cell.max(axis=2)
            bright = (g > 60).mean()
            cells.append(bool(bright > 0.04 or g.std() > 22))
        gut = self.gutter_level(fr)
        visible = gut < 45 and (sum(cells) < total or self._framed(fr))
        return {"visible": visible, "used": sum(cells), "total": total, "cells": cells, "gutter": gut}

    def _framed(self, fr):
        """Tamamen doluysa ek kontrol: her slotun kenarında gri çerçeve var mı (oyun dünyasında olmaz)."""
        ok = 0
        for cell in self.cells(fr):
            g = cell.max(axis=2).astype(np.int16)
            h, w = g.shape
            if h < 8 or w < 8:
                continue
            ring = np.concatenate([g[:3].ravel(), g[-3:].ravel(), g[:, :3].ravel(), g[:, -3:].ravel()])
            inner_edge = np.abs(np.diff(g, axis=1)).mean()
            if np.percentile(ring, 50) > 50 or inner_edge > 8:
                ok += 1
        return ok >= len(self.cells(fr)) * 0.8


# ------------------------------------------------- 4.8: mesaj kutusu kaydı / genişledi
def find_text_left(frame, box, search=200, max_gap=7):
    """Okuma bölgesi satırların başını kesiyorsa yazının gerçek sol kenarı (tam karede x) ya da None.
    Bölgedeki her satır sol kenardan sola doğru izlenir (harf arası boşluk <= max_gap px): KO'da satırlar sola
    yaslıdır, hepsi aynı x'te başlamalı. Satırların en az %60'ı aynı yerde (±3 px) başlamıyorsa (oyun sahnesi
    karıştı) None: yanlış düzeltme yapılmaz, yalnız uyarılır."""
    H, W = frame.shape[:2]
    b = core.clamp_box(box, W, H, min_h=6)
    if b is None:
        return None
    x0, y0, x1, y1 = b
    xs = max(0, x0 - search)
    if x0 - xs < 10:
        return None
    rows = core.segment_rows(core.text_mask(frame[y0:y1, x0:x1]))
    band = core.text_mask(frame[y0:y1, xs:x0 + 3])
    edge = x0 - xs
    starts = []
    for a, bb in rows:
        col = band[a:bb].any(axis=0)
        if not col[edge:edge + 3].any():
            continue                                    # bu satır kenara değmiyor
        left, gap, j = edge, 0, edge
        while j > 0:
            j -= 1
            if col[j]:
                left, gap = j, 0
            else:
                gap += 1
                if gap > max_gap:
                    break
        if left == 0:
            continue                                    # arama alanının sonuna kadar gitti: sahne karıştı
        starts.append(xs + left)
    if len(starts) < 3:
        return None
    c = collections.Counter(s // 2 for s in starts).most_common(1)[0][0] * 2
    near = [s for s in starts if abs(s - c) <= 3]
    if len(near) < 0.6 * len(starts):
        return None
    nx = min(near) - 5
    return nx if 3 <= x0 - nx <= search else None


def find_box_left(frame, box, dark=30, step=25):
    """4.8: okuma bölgesi mesaj kutusunun SOLUNDAKİ oyun sahnesini de içeriyorsa bölgenin yeni sol kenarı (tam karede x;
    kutunun içinde, yazıdan önceki boş şeritte) ya da None. KO'nun mesaj kutusunun zemini koyu ve düzdür (sütun
    ortancası ~5), sahne açık / desenlidir (~60). Sahnedeki desen ve sahne-kutu sınırı sol kenarda 'yazı' gibi görünüp
    'satırların başı kesik' yanlış uyarısını veriyor, okunmuş satır imzalarını da kameraya göre değiştiriyordu.
    Sahne de koyuysa (zindan, gece) fark yoktur: None (bölgeye dokunulmaz)."""
    H, W = frame.shape[:2]
    b = core.clamp_box(box, W, H, min_h=6)
    if b is None:
        return None
    x0, y0, x1, y1 = b
    if x1 - x0 < 120:
        return None
    reg = frame[y0:y1, x0:x1]
    med = np.median(reg[::3].max(axis=2), axis=0)
    n = len(med)
    for c in range(2, min(n - 60, 320)):
        if med[c] > dark or med[c - 1] <= dark:
            continue
        right = med[c:c + 40]
        if (med[max(0, c - 8):c].mean() - right.mean() >= step and np.percentile(right, 90) <= dark
                and (med[:c] > dark).mean() >= 0.7):
            # kenar: kutunun hemen içindeki boş şerit (sınır çizgisi / gölgesi ve yazı dışarıda kalsın)
            m = core.text_mask(reg[:, c:c + 12]).sum(axis=0)
            best = min(range(2, 8), key=lambda i: (int(m[i:i + 2].sum()), i))
            if m[best:best + 3].max() > 0.05 * (y1 - y0):
                return None                     # yazı kutunun kenarına yapışık: dokunma
            return x0 + c + best
    return None


# ------------------------------------------------------------------ 4.2: potlar
# Oyunun slot rakam yazı tipi (5x7 piksel). Envanterdeki gerçek sayılardan çıkarıldı (323, 155, 8, 352, 64, 68, 194, 7, 6014, 40).
DIGIT_FONT = {
    "0": [".###.", "##.##", "##.##", "##.##", "##.##", "##.##", ".###."],
    "1": ["..##.", "####.", "..##.", "..##.", "..##.", "..##.", "#####"],
    "2": ["####.", "...##", "...##", "...##", "..##.", ".##..", "#####"],
    "3": ["#####", "#..##", "...##", ".###.", "...##", "#..##", "####."],
    "4": ["..##.", "..###", ".####", "##.##", "#####", "...##", "...##"],
    "5": [".####", ".#...", ".####", "...##", "...##", "#..##", "####."],
    "6": ["..###", ".#...", "#####", "##.##", "##..#", "##.##", ".###."],
    "7": ["#####", "...##", "...##", "..##.", "..##.", ".##..", ".##.."],
    "8": [".####", "##.##", "##.##", ".####", "##.##", "##.##", ".####"],
    "9": [".###.", "##.##", "##.##", "##.##", ".####", "...##", "####."],
}
def _trim_glyph(g):
    """5'ten genişse kenardaki tek pikselli sütunları (taşma / çerçeve) kırpar."""
    g = np.asarray(g, bool)
    while g.shape[1] > 5 and (g[:, -1].sum() <= 1 or g[:, 0].sum() <= 1):
        g = g[:, :-1] if g[:, -1].sum() <= g[:, 0].sum() else g[:, 1:]
    return g


def _canvas(g, dy=0, dx=0):
    c = np.zeros((9, 9), bool)
    h, w = min(g.shape[0], 7), min(g.shape[1], 7)
    c[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] = g[:h, :w]
    return c


_FONT = {d: _canvas(np.array([[ch == "#" for ch in r] for r in rows], bool)) for d, rows in DIGIT_FONT.items()}


def classify_glyph(g):
    """4.2: Rakamı yazı tipiyle karşılaştırır: ±1 piksel kayma ve eksik satıra (ör. alt çizgisi slot çerçevesine
    değip silinen '1') dayanıklı benzerlik (Dice). Dönüş: (rakam | None, puan). Kararsızsa None."""
    g = _trim_glyph(g)
    if not g.any():
        return None, 0.0
    shifts = [_canvas(g, dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    sc = []
    for d, f in _FONT.items():
        fs = f.sum()
        best = max(2.0 * (c & f).sum() / float(c.sum() + fs) for c in shifts)
        sc.append((best, d))
    sc.sort(reverse=True)
    if sc[0][0] < 0.70 or sc[0][0] - sc[1][0] < 0.03:
        return None, sc[0][0]
    return sc[0][1], sc[0][0]


def _drop_long_runs(m, maxlen, vertical=False):
    """maxlen pikselden uzun kesintisiz yatay (ya da dikey) parlak çizgileri siler."""
    a = m.T.copy() if vertical else m.copy()
    for row in a:
        x, n = 0, len(row)
        while x < n:
            if row[x]:
                s = x
                while x < n and row[x]:
                    x += 1
                if x - s > maxlen:
                    row[s:x] = False
            else:
                x += 1
    return a.T if vertical else a


def read_slot_digits(region, thr=135, red=False):
    """Slotun alt kısmındaki adet rakamını okur (OCR yok: 5x7 yazı tipiyle karşılaştırma).
    region: simgenin alt ~%45'i, sol ~%80'i. red=True: kırmızı rakam (ör. Genie). Okunamazsa None."""
    if region is None or region.size == 0:
        return None
    if red:
        r = region[:, :, 2].astype(np.int16)
        gb = np.maximum(region[:, :, 0], region[:, :, 1]).astype(np.int16)
        m = (r >= thr) & (r - gb >= 60)
    else:
        m = region.min(axis=2) >= thr
    H, W = m.shape
    if H < 7:
        return None
    # slot çerçevesi çizgileri (rakam en fazla 5x7). 4.6.3: kırmızı maskede çerçeve olmaz; sıkıştırılmış görüntüde
    # yan yana iki rakamın alt çizgisi birleşir ('21' -> 10 piksel) ve silinirse 2, 7 / 1 okunur
    m = _drop_long_runs(_drop_long_runs(m, 12 if red else 6), 8, vertical=True)
    left = m[:, :max(6, int(W * 0.6))]
    cnt = left.sum(axis=1).astype(np.float32)
    best, by = -1, None
    for y in range(0, H - 6):
        s = cnt[y:y + 7].sum()
        if s > best:
            best, by = s, y
    if by is None or best < 8:
        return None
    band = m[by:by + 7]
    cols = band.any(axis=0)
    glyphs, x = [], 0
    while x < W:
        if not cols[x]:
            x += 1
            continue
        s = x
        while x < W and cols[x]:
            x += 1
        g = band[:, s:x]
        if x - s > 26:
            break                                   # simgeye ulaşıldı
        parts = []
        while g.shape[1] > 7:                       # rakamlar birbirine / çerçeve parçasına değiyor (ör. 47): en zayıf sütundan böl
            cs = g.sum(axis=0)
            k = min(range(4, min(8, g.shape[1] - 2)), key=lambda i: (cs[i], abs(i - 5)))
            parts.append(g[:, :k])
            g = g[:, k + 1:] if cs[k] <= 1 else g[:, k:]
        parts.append(g)
        stop = False
        for p in parts:
            if p.shape[1] >= 2 and p.any(axis=1).sum() >= 5:
                glyphs.append(p)
            elif glyphs:
                stop = True
        if stop:
            break
    out = ""
    for g in glyphs:
        d, _sc = classify_glyph(g)
        if d is None:
            return None                             # emin olunmayan rakam: okumayı hiç verme (eksik sayı vermektense)
        out += d
    return int(out) if out and len(out) <= 5 else None


class PotReader(object):
    """'potlar' klasöründeki pot simgelerini (ör. '1920 MP.png') oyun karesinde bulur ve slottaki adedi okur.
    Bölge çizmek gerekmez: simge karede şablon eşleştirmeyle aranır (envanter açık olmalı).
    4.8: aynı pottan birden çok yığın olabilir (Spirit of Genie 10'luk, Genie Hammer 30'luk yığılır): hepsi bulunur,
    adetleri toplanır."""
    MIN_SCORE = 0.85
    MAX_STACKS = 12             # 4.8: bir pottan en fazla bu kadar yığın aranır
    SAME_SLOT = 12              # 4.8: iki karede bu kadar pikselden yakın konum aynı yığın sayılır
    HIDDEN_READS = 3            # 4.8: kaybolan (boşalmamış) yığın bu kadar okuma sürerse yeni durum kabul edilir
    FULL_EVERY = 6              # 4.8 hız: her 6 okumada bir (~40 sn) tüm kare; arada potların çevresi
    ROI_MARGIN = 160            # 4.8 hız: son yerlerin çevresinde aranan pay (px)

    def __init__(self, dirs):
        self.tpl = collections.OrderedDict()        # ad -> (anahtar_parça, kx, ky, h, w)
        self.last = {}                              # ad -> son bulunan konum (simge sol üstü; ilk yığın)
        self.stacks = {}                            # 4.8: ad -> son kabul edilen karedeki yığın konumları
        self.counts = {}                            # 4.8: ad -> son okunan yığın adetleri (tanı için)
        self._hidden = collections.Counter()        # 4.8: ad -> art arda kaç okumada bir yığın örtülü kaldı
        self.rebase = set()                         # 4.8: bu okumada toplamı harcamasız alınacak potlar
        self._rebase_wait = set()                   # 4.8: rakamı okunamadığı için henüz verilemeyenler
        self._n = 0                                 # 4.8: okuma sayacı (tüm kare taraması sırası)
        self.seen_with = {}                         # 4.6.7: ad -> son bulunduğu karede yanında bulunan potlar
        self.found, self.gone = set(), set()
        for d in dirs:
            if not d or not os.path.isdir(d):
                continue
            for f in sorted(os.listdir(d)):
                name, ext = os.path.splitext(f)
                name = re.sub(r"^\d+\s*[-_.]\s*", "", name).strip()      # '1 - 1920 MP' -> '1920 MP' (sayı = sıra)
                if ext.lower() not in (".png", ".bmp", ".jpg") or not name or name in self.tpl:
                    continue
                img = cv2.imdecode(np.fromfile(os.path.join(d, f), np.uint8), cv2.IMREAD_COLOR)
                if img is None or img.shape[0] < 24 or img.shape[1] < 24:
                    continue
                h, w = img.shape[:2]
                ky, kx = 2, int(w * 0.30)
                self.tpl[name] = (np.ascontiguousarray(img[ky:int(h * 0.55), kx:w - 2]), kx, ky, h, w)

    def names(self):
        return list(self.tpl)

    def _roi(self, frame):
        """4.8 hız: potların son görüldüğü yerlerin çevresi (envanter / çanta). Tüm karede arama ~320 ms, burada ~30."""
        pts = [p for ps in self.stacks.values() for p in ps]
        if not pts:
            return None
        H, W = frame.shape[:2]
        hh = max(t[3] for t in self.tpl.values())
        ww = max(t[4] for t in self.tpl.values())
        m = self.ROI_MARGIN
        x0, y0 = max(0, min(p[0] for p in pts) - m), max(0, min(p[1] for p in pts) - m)
        x1, y1 = min(W, max(p[0] for p in pts) + ww + m), min(H, max(p[1] for p in pts) + hh + m)
        return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None

    def _locate_all(self, frame, name, roi=None):
        """4.8: simgenin karedeki TÜM yerleri (yukarıdan aşağı, soldan sağa). roi verilirse yalnız o bölgede."""
        key, kx, ky, h, w = self.tpl[name]
        ox, oy = 0, 0
        if roi is not None:
            ox, oy = roi[0], roi[1]
            frame = frame[roi[1]:roi[3], roi[0]:roi[2]]
        H, W = frame.shape[:2]
        if H < key.shape[0] or W < key.shape[1]:
            return []
        r = cv2.matchTemplate(frame, key, cv2.TM_CCOEFF_NORMED)
        out = []
        for _ in range(self.MAX_STACKS):
            _, mv, _, ml = cv2.minMaxLoc(r)
            if mv < self.MIN_SCORE:
                break
            out.append((ox + ml[0] - kx, oy + ml[1] - ky))
            r[max(0, ml[1] - h // 2):ml[1] + h // 2 + 1, max(0, ml[0] - w // 2):ml[0] + w // 2 + 1] = -1
        out.sort(key=lambda p: (p[1] // 8, p[0]))
        return out

    @staticmethod
    def _count_at(frame, pos, h, w):
        """Slotun altındaki adet (okunamazsa None)."""
        ox, oy = pos
        reg = frame[max(0, oy + int(h * 0.55)):oy + h + 2, max(0, ox):ox + int(w * 0.8)]
        for red in (False, True):                       # 4.3: önce beyaz rakam; yoksa kırmızı (ör. Genie)
            reads = [read_slot_digits(reg, t, red) for t in ((110, 125, 140) if red else (125, 145, 165))]   # 4.6.3
            c = collections.Counter(r for r in reads if r is not None).most_common(1)
            if c and c[0][1] >= 2:                      # üç parlaklık eşiğinden en az ikisi aynı okumalı
                return c[0][0]
        return None

    def read(self, frame):
        """{ad: adet | None (görünmüyor)}. 4.8: birden çok yığın varsa adetler toplanır."""
        out = collections.OrderedDict()
        self.found = set()                          # 4.6.2: bu karede simgesi bulunan potlar (rakamı okunamasa da)
        self.gone = set()                           # 4.6.7: son görüldüğü slot artık BOŞ olan potlar (bitti)
        self.rebase = set()                         # 4.8: toplamı bir yığın görünmez olduğu için değişen potlar
        self._n += 1
        roi = None if self._n % self.FULL_EVERY == 1 else self._roi(frame)       # arada bir tüm kare
        for name, (_key, _kx, _ky, h, w) in self.tpl.items():
            prev = self.stacks.get(name) or []
            if roi is not None and not prev and name not in self.last:
                out[name] = None                    # hiç görülmemiş pot: yalnız tüm karenin tarandığı turda aranır
                continue
            stacks = self._locate_all(frame, name, roi)
            if roi is not None and len(stacks) < len(prev):
                stacks = self._locate_all(frame, name)       # bir yığın bölgenin dışına taşınmış olabilir
            if not stacks:
                out[name] = None
                continue
            self.found.add(name)
            self.last[name] = stacks[0]
            if len(stacks) < len(prev):
                # 4.8: önceki okumadaki bir yığın yok. Slotu boşsa bitti (toplam doğru); boş değilse üstü örtülü
                # (araç ipucu, pencere) ya da çanta kapandı: eksik toplam 'harcandı' sayılmasın diye bu okuma
                # verilmez. Durum art arda HIDDEN_READS okuma sürerse yeni hâli kabul edilir.
                d = self.SAME_SLOT
                missing = [p for p in prev if not any(abs(p[0] - q[0]) <= d and abs(p[1] - q[1]) <= d for q in stacks)]
                empty = sum(1 for p in missing if self._empty_at(frame, p, h, w))
                if len(stacks) + empty < len(prev):
                    self._hidden[name] += 1
                    if self._hidden[name] < self.HIDDEN_READS:
                        out[name] = None
                        continue
                    self._rebase_wait.add(name)         # yeni toplam harcama sayılmasın (görünmeyen yığın bitmedi)
            self._hidden[name] = 0
            self.stacks[name] = stacks
            vals = [self._count_at(frame, p, h, w) for p in stacks]
            self.counts[name] = vals
            out[name] = None if any(v is None for v in vals) else sum(vals)    # bir yığın okunamazsa toplam verilmez
            if out[name] is not None and name in self._rebase_wait:
                self._rebase_wait.discard(name)
                self.rebase.add(name)
        # 4.6.7: bitti = son görüldüğünde yanında görünen potların HEPSİ şimdi yine görünüyor (envanter açık ve
        # örtülü değil), yalnız bu potun slotu boş. Birden çok pot birlikte kaybolduysa (sohbet kutusu / araç ipucu /
        # başka pencere örttü) hiçbiri bitti sayılmaz.
        for name in self.tpl:
            if name in self.found:
                self.seen_with[name] = self.found - {name}
            elif name in self.last:
                comp = self.seen_with.get(name) or set()
                if comp and comp <= self.found and self.slot_empty(frame, name):
                    self.gone.add(name)
        return out

    def slot_empty(self, frame, name):
        """4.6.7: potun son görüldüğü slot boş mu (koyu, düz). Üstü örtülüyse (araç ipucu, başka pencere,
        imleç) ya da envanter kaymışsa boş sayılmaz: yanlışlıkla 'bitti' denmesin."""
        return self._empty_at(frame, self.last[name], self.tpl[name][3], self.tpl[name][4])

    @staticmethod
    def _empty_at(frame, pos, h, w):
        ox, oy = pos
        c = frame[max(0, oy + int(h * 0.2)):oy + int(h * 0.8), max(0, ox + int(w * 0.2)):ox + int(w * 0.8)]
        if c.size == 0 or c.shape[0] < 5 or c.shape[1] < 5:
            return False
        g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY) if c.ndim == 3 else c
        return float(g.mean()) < 22 and float(g.std()) < 5


# ------------------------------------------------- 4.4: yakındaki oyuncular
class NearbyReader(object):
    """Sol alttaki 'Location' listesi (etraftaki oyuncular). Her satırın solunda renkli bir durum noktası var;
    satırlar bu noktalardan bulunur. Liste alttan yukarı büyür ve en alttaki satır kendi karakterindir.
    Oyun sahnesindeki renkli pikseller sahte nokta sayılmasın diye satırlar en alttaki noktadan yukarı
    PITCH aralıklı ızgarayla zincirlenir. Aynı satır pikselleri tekrar OCR'lanmaz (önbellek)."""
    PITCH = 20
    DOT_W = 22          # nokta sütununun genişliği (bölgenin solundan)
    TEXT_X = 37         # isim yazısının başladığı yer (bölgenin solundan; soldaki rozet/simge dışarıda kalır)

    def __init__(self, scale=1.0):
        """scale: oyunun arayüz ölçeği (4.8 birleştirme). 1.0'da ölçüler aynen; değilse satır aralığı ve yerleşim
        ölçekle büyür (otomatik bölge bulucu ölçer, ayarda 'ui_scale')."""
        self.cache = collections.OrderedDict()      # satır imzası -> okunan ad
        k = float(scale or 1.0)
        if abs(k - 1.0) > 1e-6:
            self.PITCH = self.PITCH * k
            self.DOT_W = int(round(self.DOT_W * k))
            self.TEXT_X = int(round(self.TEXT_X * k))
            self.GAP = int(round(self.GAP * k))
        self._k = k

    def _dots(self, c):
        a = c[:, :self.DOT_W].astype(np.int16)
        mx, mn = a.max(2), a.min(2)
        m = (mx >= 110) & (mx - mn >= 60)           # doygun renkli (yeşil/mavi/kırmızı) nokta
        ys = np.where(m.sum(1) >= 3)[0]
        runs = []
        for y in ys:
            if runs and y - runs[-1][1] <= 2:
                runs[-1][1] = y
            else:
                runs.append([y, y])
        # 4.8: kutunun üst / alt kenarına değen parça nokta değil (ör. alttaki sayfa çubuğunun sarı çerçevesi
        # kutuya birkaç piksel girince 'en alttaki nokta' sanılıyor, liste hiç bulunmuyordu); o satır zaten okunamaz
        last = c.shape[0] - 1
        hi = 9 if self._k == 1.0 else int(round(9 * self._k)) + 1
        return [(a0 + b0) / 2.0 for a0, b0 in runs if 3 <= b0 - a0 + 1 <= hi and a0 > 0 and b0 < last]

    def _chain(self, cs, start):
        """start noktasından yukarı PITCH aralıklı zincir: (bulunan gerçek nokta sayısı, satır merkezleri)."""
        out, miss, hits = [start], 0, 1
        y = start - self.PITCH
        while y > 6 and miss < 2:
            near = [v for v in cs if abs(v - y) <= 3]
            if near:
                out.append(near[0])
                y = near[0] - self.PITCH
                miss = 0
                hits += 1
            else:                                    # bir nokta okunamadıysa (ör. üstüne imleç gelmiş) atla
                out.append(y)
                y -= self.PITCH
                miss += 1
        while miss and len(out) > 1:                 # en üstteki boş adımlar satır değil
            out.pop()
            miss -= 1
        return hits, sorted(out)

    def rows(self, c):
        """Satır merkezleri (yukarıdan aşağı). 4.8: en alttaki aday yerine en çok noktayı birleştiren zincir
        (eşitlikte en alttaki): listenin altındaki tek bir renkli parça artık listeyi kaybettirmez."""
        cs = sorted(self._dots(c))
        best = None
        for s in reversed(cs):
            hits, out = self._chain(cs, s)
            if best is None or hits > best[0]:
                best = (hits, out)
        return best[1] if best else []

    GAP = 10            # adda harfler arası boşluk bundan küçük (KO adlarında boşluk yok)

    def _name_part(self, r):
        """4.8: kutu sağdaki sohbet alanına taşacak kadar geniş çizilince sohbet yazısı ada ekleniyordu
        ('SamGGNauc'): adın bittiği ilk geniş boşlukta kesilir (önündeki birkaç piksellik parazit ad sayılmaz)."""
        xs = np.flatnonzero(core.text_mask(r).any(0))
        if len(xs) < 2:
            return r
        start = xs[0]
        for g in np.flatnonzero(np.diff(xs) > self.GAP):
            if xs[g] - start >= 12:
                return r[:, :xs[g] + 3]
            start = xs[g + 1]
        return r

    def read(self, c):
        """Listedeki adlar (yukarıdan aşağı). Liste görünmüyorsa []."""
        if c is None or c.size == 0 or c.shape[1] <= self.TEXT_X + 20:
            return []
        names = []
        for cy in self.rows(c):
            half = 9 if self._k == 1.0 else int(round(9 * self._k))
            y0, y1 = int(cy - half), int(cy + half)
            if y0 < 0 or y1 > c.shape[0]:
                continue
            r = self._name_part(c[y0:y1, self.TEXT_X:])
            sig = (core.text_mask(r)[:, ::2]).tobytes()
            nm = self.cache.get(sig)
            if nm is None:
                nm = core._clean_name(core.ocr_text(core.prep_for_ocr(r, 4), psm=7).strip())
                self.cache[sig] = nm
                while len(self.cache) > 400:
                    self.cache.popitem(last=False)
            if len(nm) >= 3:
                names.append(nm)
        return names
