# -*- coding: utf-8 -*-
"""Ad karşılaştırma: aynı oyuncunun farklı okunan adları (NameBook), eşya adlarını sözlüğe oturtma (ItemBook) ve
benzerlik yardımcıları."""
import re, difflib, collections


# ---------------------------------------------------------- metin işleme
def _ds(x):
    return re.sub(r"[^a-z0-9]", "", (x or "").lower())


def _ratio(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


_NAME_FIX = str.maketrans({"5": "s", "4": "a", "0": "o", "1": "l", "2": "z", "8": "b", "6": "g",
                           "3": "e", "7": "t", "9": "g", "|": "l"})


def _nk(x):
    """İsim karşılaştırma anahtarı: küçük harf + OCR'ın karıştırdığı rakamlar harf (54mGG -> samgg)."""
    return re.sub(r"[^a-z]", "", (x or "").lower().translate(_NAME_FIX)).replace("rn", "m")


def _clean_name(s):
    return re.sub(r"[^A-Za-z0-9_]", "", s or "")


def longer_name(read, known):
    """4.8: okunan ad bilinen adı içerip ondan en az 3 harf uzunsa başka karakterdir (yan hesap: 'PressDreasen' ≠
    'Dreasen', 'PressNaughtyThief' ≠ 'NaughtyThief'). OCR bir adın önüne / arkasına koca bir parça eklemez; eskiden
    %50 benzerlik yettiği için yan hesaplar ayardaki eski adlara bağlanıyordu."""
    return len(read) - len(known) >= 3 and known in read


def distinct_names(a, b):
    """4.8: iki düzgün ad kesinlikle başka karakter mi: biri ötekini içerip 3+ harf uzun (yan hesap: PressDreasen /
    Dreasen) ya da ilk 4+ harfi ortak olup biri ötekinin sonuna 2+ harf eklenmiş hali (PressDreasen / PressDreas,
    Dreasen / Dreas). 30.11 ölçümünde 'Parti üyeleri'nde ikisi birden varken PressDreasen'in dropu PressDreas'a
    yazılıyordu. OCR adın sonuna iki harf eklemez / yutmaz; tek harf farkı (PressDreasn) yine aynı kişidir."""
    if longer_name(a, b) or longer_name(b, a):
        return True
    s, l = (a, b) if len(a) <= len(b) else (b, a)
    return len(s) >= 4 and l.startswith(s) and len(l) - len(s) >= 2


def same_player(a, b):
    """İki okunan oyuncu adı aynı kişi mi? (OCR: 54adali54 ~ S4adalis4, Degisikherif ~ Degisikhenf)"""
    ka, kb = _nk(a), _nk(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if distinct_names(ka, kb):
        return False
    # 4.8: ortak başlangıç / son atılınca kalan farklı parçalar uzun ve birbirine benzemiyorsa başka karakter
    # ('PressNaughtyHunter' / 'PressNaughtyThief': 'hunter' / 'thief'; ortak 'Press' eki benzerliği %80'e çıkarıyordu).
    # OCR'ın yuttuğu / değiştirdiği 1-2 harf ('NaughtyThlef', 'Degisikhenf') bundan etkilenmez.
    i = 0
    while i < min(len(ka), len(kb)) and ka[i] == kb[i]:
        i += 1
    j = 0
    while j < min(len(ka), len(kb)) - i and ka[-1 - j] == kb[-1 - j]:
        j += 1
    da, db = ka[i:len(ka) - j], kb[i:len(kb) - j]
    if max(len(da), len(db)) >= 4 and _ratio(da, db) < 0.5:
        return False
    n = min(len(ka), len(kb))
    if n < 5:                                   # kısa adlarda tek harf bile başka kişi demek
        return False
    # 5-7 harf: OCR'ın yuttuğu tek harfe izin var (Iglesyo ~ Iglesiyo) ama farklı harfe yok (Avci1 ≠ Avci2)
    return _ratio(ka, kb) >= (0.86 if n < 8 else 0.8)


def same_zone(a, b):
    return _ds(a) == _ds(b) or _ratio(_ds(a), _ds(b)) >= 0.8


def split_names(text):
    return [x.strip() for x in re.split(r"[,;\n]", text or "") if x.strip()]


def fuzzy_find(text, key, thr=0.78):
    text, key = text.lower(), key.lower()
    L = len(key)
    if len(text) < L - 2:
        return False
    for i in range(0, max(1, len(text) - L + 3)):
        if difflib.SequenceMatcher(None, text[i:i + L], key).ratio() >= thr:
            return True
    return False


class Clusters(object):
    """OCR varyantlarını kümeler. Anahtar = ilk görülen yazım; görünen ad = en sık yazım
    (ya da kullanıcının sabitlediği ad)."""
    def __init__(self, keyfn=None):
        self.spell = collections.OrderedDict()   # anahtar -> Counter(yazım)
        self.fixed = {}
        self.keyfn = keyfn or _ds

    def scores(self, s, keys=None):
        d = self.keyfn(s)
        out = []
        for k in (self.spell if keys is None else keys):
            cands = [v for v, _ in self.spell[k].most_common(4)]
            if k in self.fixed:
                cands.append(self.fixed[k])
            # 4.8: okunan ad bu kişinin adını içerip çok daha uzunsa (yan hesap) bu kişi değildir
            best = max(0.0 if distinct_names(d, self.keyfn(v)) else _ratio(d, self.keyfn(v)) for v in cands)
            out.append((best, k))
        out.sort(key=lambda x: -x[0])
        return out

    def add(self, s, key=None):
        if key is None:
            key = s
        self.spell.setdefault(key, collections.Counter())[s] += 1
        return key

    def display(self, key):
        if key in self.fixed:
            return self.fixed[key]
        c = self.spell.get(key)
        return c.most_common(1)[0][0] if c else key


def match_manual(raw, manual, min_ratio=0.6, margin=0.1):
    """4.7.1: OCR'lı adı ayarlardaki 'Parti üyeleri'nden en yakınına bağlar ('iSemGG' / 'mGG' / 'Sam6G' -> 'SamGG').
    Yeterince benzemiyorsa ya da iki aday birbirine çok yakınsa None (yeni kişi uydurulmaz)."""
    nm = _ds(_clean_name(raw or ""))
    if len(nm) < 2 or not manual:
        return None
    for m in manual:                    # 4.8: listede birebir varsa o (yan hesabın kendisi de listede olabilir)
        if _ds(m) == nm:
            return m
    # 4.8: en az %60 benzerlik ve en çok 2 harf boy farkı (eskiden %50: 'PressBoss' -> 'SilentBoss' oluyordu)
    sc = sorted(((_ratio(nm, _ds(m)), m) for m in manual if abs(len(_ds(m)) - len(nm)) <= 2), reverse=True)
    # 4.8: tablodaki ad listedeki bir adı içerip çok daha uzunsa yan hesaptır ('PressDreasen' ne 'Dreasen' ne de
    # başka bir üye): yalnız listedeki yan hesap adlarına (kendisi de bir adı içeren) bağlanabilir, yoksa hiçbirine.
    if any(longer_name(nm, _ds(m)) for m in manual):
        sc = [x for x in sc if any(longer_name(_ds(x[1]), _ds(m)) for m in manual)]
    sc = [x for x in sc if not distinct_names(nm, _ds(x[1]))]       # PressDreasen ≠ PressDreas
    if not sc:
        return None
    b1 = sc[0][0]
    b2 = sc[1][0] if len(sc) > 1 else 0.0
    if b1 >= 0.85 or (b1 >= min_ratio and b1 - b2 >= margin):
        return sc[0][1]
    return None


class NameBook(object):
    """Oyuncu adları. Parti tablosundan ve ayarlardan gelen adlar güvenilirdir; drop satırındaki
    OCR'lı ad bunlara ancak yeterince benziyor ve ikinci en iyi adayla karışmıyorsa bağlanır.
    (Eski sürüm %55 benzerlikle bağlıyordu: SilentArcher/SilentBoss gibi adlar karışabiliyordu.)"""

    def __init__(self):
        self.party = Clusters(_nk)
        self.other = Clusters(_nk)
        self.manual = []
        self.trusted = set()            # 4.7.4: parti tablosundan / ayardan / ana karakterden gelen (güvenilir) kişiler

    def set_manual(self, names):
        """Ayarlardaki 'Parti üyeleri': kesin adlar. Okunan her isim önce bunlara bağlanır."""
        names = [n for n in (_clean_name(x) for x in names) if len(n) >= 3]
        for nm in names:
            sc = self.party.scores(nm)
            key = sc[0][1] if sc and sc[0][0] >= 0.85 else nm
            self.party.add(nm, key)
            self.party.fixed[key] = nm
            self.trusted.add(key)
        self.manual = names

    def merge(self, src, dst):
        """src kişisini dst kişisine katar (ör. '54mGG' aslında 'SamGG'). Anahtarlar ('p'|'o', k)."""
        sb = self.party if src[0] == "p" else self.other
        db = self.party if dst[0] == "p" else self.other
        if src == dst or src[1] not in sb.spell:
            return
        for sp, c in sb.spell.pop(src[1]).items():
            db.spell.setdefault(dst[1], collections.Counter())[sp] += c
        sb.fixed.pop(src[1], None)

    def find(self, display):
        for ns, b in (("p", self.party), ("o", self.other)):
            for k in b.spell:
                if b.display(k) == display:
                    return (ns, k)
        return None

    def add_party(self, rows):
        """rows: parti tablosundaki her satır için o satırın okunan yazımları (liste).
        Aynı satırın farklı okumaları aynı kişiye; farklı satırlar farklı kişilere gider."""
        used = set()
        keys = []
        for spells in rows:
            if isinstance(spells, str):
                spells = [spells]
            spells = [x for x in (_clean_name(v) for v in spells) if len(x) >= 3]
            if not spells:
                continue
            best = None
            if self.manual:
                # 4.8: 'Parti üyeleri' yazılıysa tablodaki OCR'lı ad en yakın üyeye bağlanır ('Samce' -> SamGG).
                # Eskiden yeni kişi sayılıp her okumada 'SamGG ayrıldı · Samce katıldı' bildirimi gidiyordu.
                for sp in spells:
                    m = match_manual(sp, self.manual)
                    if m:
                        sc = self.party.scores(_clean_name(m))
                        if sc and sc[0][0] >= 0.99 and sc[0][1] not in used:
                            best = (1.0, sc[0][1])
                            break
            for sp in spells:
                if best is not None and best[0] >= 1.0:
                    break
                need = 0.9 if self._longer_of_known(sp) else 0.85        # 4.8: yan hesap adı
                for r, k in self.party.scores(sp):
                    if k not in used:
                        if r >= need and (best is None or r > best[0]):
                            best = (r, k)
                        break
            if best:
                key = best[1]
            else:
                key = collections.Counter(spells).most_common(1)[0][0]
                while key in used:          # aynı okumadaki iki ayrı satır tek kişiye karışmasın
                    key += "_"
            for sp in spells:
                self.party.add(sp, key)
            used.add(key)
            keys.append(key)
            self.trusted.add(key)
        return keys                                  # 4.5: satır satır kişi anahtarları

    def add_main(self, name, fixed=False):
        nm = _clean_name(name)
        if len(nm) < 3:
            return None
        sc = self.party.scores(nm)
        key = sc[0][1] if sc and sc[0][0] >= 0.85 else nm
        self.party.add(nm, key)
        if fixed:
            self.party.fixed[key] = nm
        self.trusted.add(key)
        return ("p", key)

    def _longer_of_known(self, nm):
        """4.8: okunan ad bilinen bir kişinin adını içerip ondan çok daha uzun mu (yan hesap)?"""
        d = _nk(nm)
        for k, c in self.party.spell.items():
            vs = [v for v, _ in c.most_common(4)] + ([self.party.fixed[k]] if k in self.party.fixed else [])
            if any(longer_name(d, _nk(v)) for v in vs):
                return True
        return False

    def score(self, raw):
        nm = _clean_name(raw)
        if len(nm) < 3 or not self.party.spell:
            return 0.0
        return self.party.scores(nm)[0][0]

    def _suffix_member(self, nm):
        """4.8: satır başı kesik okunan ad ('ntBoss', 'rcher', 'herif'): güvenilir TEK bir üyenin adının sonuysa o üye.
        Mesaj kutusu kayınca bu adlar partiye yeni üye diye ekleniyor, drop'lar ikinci bir 'kişi'ye yazılıyordu."""
        d = _nk(nm)
        if len(d) < 4:
            return None
        hits = set()
        for k in self.party.spell:
            if k not in self.trusted:
                continue
            vs = [v for v, _ in self.party.spell[k].most_common(4)] + ([self.party.fixed[k]] if k in self.party.fixed else [])
            if any(len(_nk(v)) > len(d) and _nk(v).endswith(d) for v in vs):
                hits.add(k)
        return hits.pop() if len(hits) == 1 else None

    def resolve(self, raw, party_only=False, create=True):
        """party_only: partideyken drop satırları sadece parti üyelerinden gelir; en yakın üye seçilir.
        4.7.4 create=False: güvenilir kişilerden (tablo / ayar / ana karakter) hiçbirine benzemiyorsa None döner;
        bozuk okunan bir satırdaki ad ('yvemos', 'egisimen') partiye yeni üye diye eklenmez."""
        nm = _clean_name(raw)
        if len(nm) < 3:
            return None
        if self._longer_of_known(nm):
            # 4.8: bilinen bir adı içeren çok daha uzun ad (yan hesap): yalnız neredeyse aynı yazımlı kişiye bağlanır
            sc = self.party.scores(nm, [k for k in self.party.spell if k in self.trusted] if not create else None)
            if sc and sc[0][0] >= 0.9:
                return ("p", sc[0][1])
            if party_only and not create:
                return None
            if party_only:
                return ("p", self.party.add(nm))
        if party_only and not create and self.trusted:
            sc = self.party.scores(nm, [k for k in self.party.spell if k in self.trusted])
            if not sc:
                return None
            b1 = sc[0][0]
            b2 = sc[1][0] if len(sc) > 1 else 0.0
            if len(nm) < 4 and b1 < 0.8:
                return None                          # 'RES', 'SEN': 3 harfli parça okuma, kimseye bağlanmaz
            if b1 >= 0.8 or (b1 >= 0.6 and b1 - b2 >= 0.15) or (b1 >= 0.75 and b1 - b2 >= 0.1):
                return ("p", sc[0][1])
            if any(ch.isdigit() for ch in nm) and b1 >= 0.4 and b1 - b2 >= 0.1:
                self.party.add(nm, sc[0][1])
                return ("p", sc[0][1])
            k = self._suffix_member(nm)
            if k is not None:
                return ("p", k)
            return None
        sc = self.party.scores(nm)
        if sc:
            b1 = sc[0][0]
            b2 = sc[1][0] if len(sc) > 1 else 0.0
            if b1 >= 0.8 or (b1 >= 0.6 and b1 - b2 >= 0.15):
                return ("p", sc[0][1])
            if b1 >= 0.75 and b1 - b2 >= 0.1:
                return ("p", sc[0][1])
            # 4.0.1: yalnızca rakam içeren (OCR'ın bozduğu: 54mGG, 2aMGsS) adlar en yakın üyeye bağlanır.
            # 'SilentBoss' gibi düzgün okunmuş ama listede olmayan bir ad ayrı kişidir; SilentArcher'a yazılmaz.
            if party_only and any(ch.isdigit() for ch in nm) and b1 >= 0.4 and b1 - b2 >= 0.1:
                self.party.add(nm, sc[0][1])
                return ("p", sc[0][1])
            if party_only:
                return ("p", self.party.add(nm))
        so = self.other.scores(nm)
        if so and so[0][0] >= 0.8:
            return ("o", self.other.add(nm, so[0][1]))
        return ("o", self.other.add(nm))

    def display(self, key):
        ns, k = key
        return (self.party if ns == "p" else self.other).display(k)


def _words(name):
    """'Blessed Upgrade Scroll' / 'BlessedUpgradeScroll' -> ['blessed', 'upgrade', 'scroll'] (sade harf / rakam)."""
    n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name or "")
    return [w for w in (re.sub(r"[^a-z0-9]", "", x.lower()) for x in re.split(r"[\s_]+", n)) if w]


class ItemBook(object):
    """Eşya adları: bilinen listeye (ad + takma adlar) benzerse oraya bağlanır;
    bilinmeyen adlar kendi aralarında kümelenir (OCR varyantları tek satırda toplanır)."""

    def __init__(self, vocab):
        self.unk = Clusters()
        self.set_vocab(vocab)

    def set_vocab(self, vocab):
        self.vds = []
        self.vwords = {}
        self.vqual = {}                 # 4.8: ad -> parantezli tür ('magic')
        for v in vocab:
            m, c = (v, v) if isinstance(v, str) else v
            d = _ds(m)
            if d:
                self.vds.append((d, c))
                self.vwords[d] = _words(m)
                self.vqual[d] = self._qual(m)

    @staticmethod
    def _qual(name):
        """4.8: adın sonundaki parantezli tür: 'Blessed Enchant Scroll(HP)' -> 'hp' (OCR ')'yi düşürebilir)."""
        m = re.search(r"\(\s*([A-Za-z0-9 +]{1,12}?)\s*\)?\s*$", name or "")
        return re.sub(r"[^a-z0-9]", "", m.group(1).lower()) if m else None

    def _words_ok(self, raw_words, vd, qa=None):
        """4.7.3: çok kelimeli adlarda kelime kelime de bak: OCR bir kelimenin birkaç harfini bozar ('Scrol',
        'B1essed') ama onu bambaşka bir kelimeye çevirmez. 'Blessed Reduce Scroll' %82 benzerlikle 'Blessed
        Upgrade Scroll' sayılıyordu (ve değerli drop uyarısı veriyordu)."""
        vw = self.vwords.get(vd) or []
        # 4.8: parantezli tür farkı belirleyicidir: 'Blessed Enchant Scroll(HP)' %85 benzerlikle '...(MAGIC)' sayılıp
        # değerli drop uyarısı veriyordu. İkisinde de tür varsa ve birbirine benzemiyorsa aynı eşya değildir.
        qb = self.vqual.get(vd)
        if qa and qb and qa != qb and _ratio(qa, qb) < 0.6:
            return False
        if len(raw_words) != len(vw):
            # 4.8: kelime sayısı farklı: OCR bir kelimeyi ikiye bölebilir ('Pot ion of Soul') ama koca bir kelime
            # eklemez / düşürmez ('Upgrade Scroll' -> 'Blessed Upgrade Scroll', 'Rapt Bow' -> 'Raptor' değil)
            ra, vj = "".join(raw_words), "".join(vw)
            if abs(len(ra) - len(vj)) >= 4:
                return False
            for a in raw_words:
                if len(a) >= 3 and a not in vj and max(
                        _ratio(a, vj[i:i + len(a)]) for i in range(max(1, len(vj) - len(a) + 1))) < 0.65:
                    return False
            return True
        if len(raw_words) < 2:
            return True
        for a, b in zip(raw_words, vw):
            # 4.8: eşik 0.5 -> 0.65 ve 3 harfli kelimeler de: listede olmayan 'Priest Impact' %82 benzerlikle
            # 'Priest Mace' sayılıyordu (impact / mace %60), değerli drop uyarısı da verilmiyordu; 'Great Axe' ->
            # 'Great Mace' gibi. OCR bir kelimenin bir iki harfini bozar, bambaşka kelimeye çevirmez.
            if min(len(a), len(b)) >= 3 and _ratio(a, b) < 0.65:
                return False
        return True

    def match_vocab(self, raw):
        d = _ds(raw)
        if len(d) < 3 or not self.vds:
            return None
        best = {}
        rw = _words(raw)
        qa = self._qual(raw)
        for vd, c in self.vds:
            r = _ratio(d, vd)
            if r >= 0.72 and not self._words_ok(rw, vd, qa):
                r = 0.0
            if r > best.get(c, 0):
                best[c] = r
        sc = sorted(best.items(), key=lambda x: -x[1])
        c1, b1 = sc[0]
        b2 = sc[1][1] if len(sc) > 1 else 0.0
        if b1 >= 0.82 or (b1 >= 0.72 and b1 - b2 >= 0.15):
            return c1
        return None

    def resolve(self, raw):
        raw = re.sub(r"\s+", " ", raw or "").strip(" .,:;'\"-*_|")
        if len(_ds(raw)) < 3:
            return None
        c = self.match_vocab(raw)
        if c:
            return ("v", c)
        if " " not in raw:
            raw = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw)
        su = self.unk.scores(raw)
        if su and su[0][0] >= 0.85:
            return ("u", self.unk.add(raw, su[0][1]))
        return ("u", self.unk.add(raw))

    def display(self, key):
        ns, k = key
        return k if ns == "v" else self.unk.display(k)
