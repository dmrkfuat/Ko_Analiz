# -*- coding: utf-8 -*-
"""Ad karşılaştırma: aynı oyuncunun farklı okunan adları (NameBook), eşya adlarını sözlüğe oturtma (ItemBook) ve
benzerlik yardımcıları."""
import re, difflib, collections

# 4.8 (birleştirme): partideyken sahibinin adı okunamayan droplar bu 'kişi'de toplanır (sayılır, kimseye yazılmaz)
UNREAD_NAME = "Okunamayan ad"
UNREAD = ("x", UNREAD_NAME)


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


def other_char(ka, kb):
    """4.8: ortak başlangıç / son atılınca kalan farklı parçalar uzun ve birbirine benzemiyorsa başka karakterdir
    ('PressNaughtyHunter' / 'PressNaughtyThief': 'hunter' / 'thief'; 'SilentArcher' / 'SilentBoss': 'archer' / 'boss').
    OCR'ın yuttuğu / değiştirdiği 1-2 harf ('NaughtyThlef', 'Degisikhenf', 'achh' / 'shh') bundan etkilenmez.
    ka, kb: karşılaştırma anahtarları (_nk)."""
    i = 0
    while i < min(len(ka), len(kb)) and ka[i] == kb[i]:
        i += 1
    j = 0
    while j < min(len(ka), len(kb)) - i and ka[-1 - j] == kb[-1 - j]:
        j += 1
    da, db = ka[i:len(ka) - j], kb[i:len(kb) - j]
    return max(len(da), len(db)) >= 4 and _ratio(da, db) < 0.5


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
    if other_char(ka, kb):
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
        if "x" in (src[0], dst[0]):
            return                      # 'Okunamayan ad' bir yazım değildir: öğrenilmez
        sb = self.party if src[0] == "p" else self.other
        db = self.party if dst[0] == "p" else self.other
        if src == dst or src[1] not in sb.spell:
            return
        for sp, c in sb.spell.pop(src[1]).items():
            db.spell.setdefault(dst[1], collections.Counter())[sp] += c
        sb.fixed.pop(src[1], None)

    def find(self, display):
        if display == UNREAD_NAME:
            return UNREAD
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

    def _trusted_spells(self):
        for k in self.party.spell:
            if k in self.trusted:
                yield k, [v for v, _ in self.party.spell[k].most_common(4)] + (
                    [self.party.fixed[k]] if k in self.party.fixed else [])

    def twin(self, raw):
        """4.8 (birleştirme): okunan ad, güvenilir bir üyenin adından TÜREMİŞ başka bir karakter mi? Üyenin adını içerip
        3+ harf uzun (yan hesap: 'PressDreasen' / 'Dreasen') ya da aynı başlayıp sonu 2+ harf uzun / kısa
        ('PressDreasen' / 'PressDreas'). Böyle bir ad bozuk okuma değildir: en yakın üyeye yazılmaz, aday olur. Satır
        başı kesik okunan ad ('ntBoss') buraya girmez (o, üyenin adının SONUDUR: bkz. _suffix_member)."""
        d = _nk(_clean_name(raw))
        for _k, vs in self._trusted_spells():
            for v in vs:
                e = _nk(v)
                if not e or d == e:
                    continue
                if longer_name(d, e):
                    return True
                s, l = (d, e) if len(d) <= len(e) else (e, d)
                if len(s) >= 4 and l.startswith(s) and len(l) - len(s) >= 2:
                    return True
        return False

    def nearest(self, raw, min_ratio=0.55, margin=0.12):
        """4.8 (birleştirme): partinin tamamı biliniyorken bozuk okunan ad -> belirgin biçimde en yakın güvenilir üye
        (anahtar) ya da None. Eşikler Engin'in gerçek bir oturumundaki bozuk okumalardan: 'achh' (shh) 0,57 bağlanır,
        'UsingThrust' 0,52 bağlanmaz. Başka karakter olduğu belli adlar (distinct_names) puan almaz; yazım öğrenilmez
        (tek seferlik bozuk okuma kişinin yazımları arasına girip sonraki okumaları çekmesin)."""
        nm = _clean_name(raw)
        keys = [k for k in self.party.spell if k in self.trusted]
        if len(nm) < 3 or not keys or self.twin(nm):
            return None
        sc = self.party.scores(nm, keys)
        b1 = sc[0][0]
        b2 = sc[1][0] if len(sc) > 1 else 0.0
        if b1 < min_ratio or b1 - b2 < margin:
            return None
        # ortak eki olan ama gövdesi başka ad ('PressBoss' / 'SilentBoss') en yakın üyeye yazılmaz
        vs = dict(self._trusted_spells())[sc[0][1]]
        return sc[0][1] if any(not other_char(_nk(nm), _nk(v)) for v in vs) else None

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
        if ns == "x":
            return k                    # 'Okunamayan ad'
        return (self.party if ns == "p" else self.other).display(k)


# ---- aynı eşya mı, yoksa adı benzeyen BAŞKA bir eşya mı?
# 4.8 (birleştirme): iki programın kuralı tek kuralda. Adın tamamına bakan benzerlik (%82) OCR hatalarını tolere eder
# ama aynı kalıptaki farklı eşyaları da yutar: 'Priest Cracker' ile 'Priest Hacker' %88, 'Timber Axe' ile 'Lumber Axe'
# %80, 'Blessed Enchant Scroll(INT)' ile '(HP)' %89 benzer; listede yalnızca biri varsa öteki sessizce onun adına (ve
# fiyatına) sayılıyordu. OCR hatası HARFLERİ bozar, farklı eşya ise bir KELİMEYİ değiştirir. Engin'in programındaki
# kural: listedeki adın her kelimesi okunan metinde en çok 1 harf (8+ harfli kelimede 2 harf) farkla bulunmalı; ayırt
# edici kısa ekler (parantez içi, BÜYÜK harfli kısaltma, sayı: HP / MP / INT / +7) 3 harfe kadar birebir tutmalı;
# okunan metinde fazladan ya da eksik kelime olmamalı. Bizim eski kuralımız kelime benzerliğine (%65) bakıyordu:
# 30.11 ölçümünde 160 eşyalık listede 4 yanlış bağlama (Cracker / Hacker / Breaker, Timber / Lumber), Engin'inkinde 0.
# Engin'in kuralının zayıf yanı düzeltildi: 'rn' ile 'm' (ve 'vv' ile 'w') ÖNCEDEN tek harfe katlanıyordu, bu yüzden
# içinde 'rn' geçen kelimede ('Horn', 'Morning', 'Warrior') tek harflik OCR hatası iki harf sayılıp eşya tanınmıyordu
# (aynı ölçümde 28 kaçırma). Artık bu çiftler hizalama sırasında ücretsiz sayılır, harfler olduğu gibi karşılaştırılır.
# İkinci düzeltme: adın SONUNA eklenen harf son kelimeye yazılıyordu; son kelime kısa bir ekse ('(HP)') tek çöp harf
# eşyayı kaçırtıyordu. Gerçek okumalarda sonda tek çöp harf sıktır ('Potion of Soul F', 'Spiked Club x', 'Abyss Gem a':
# 30.11 günlüğünde 1008 drop satırının 19'u), bu yüzden sondaki fazlalık ayrı sayılır ve 1 harfe kadar serbesttir.
ITEM_TAIL_MAX = 1
_ITEM_FOLD = str.maketrans({"0": "o", "1": "l", "i": "l", "5": "s", "8": "b", "6": "g", "9": "g", "q": "g",
                            "2": "z", "3": "e", "4": "a", "7": "t"})
_ITEM_WORD = re.compile(r"[A-Za-z0-9]+")
_ITEM_PAIRS = (("rn", "m"), ("vv", "w"))          # OCR iki harfi tek harf (ya da tersini) okur: fark sayılmaz


def _item_words(name):
    """Eşya adının kelimeleri: [(OCR'ın karıştırdığı harfleri katlanmış kelime, ayırt edici mi)]."""
    s = re.sub(r"['’`´]", "", name or "")
    out, depth, pos = [], 0, 0
    for m in _ITEM_WORD.finditer(s):
        for ch in s[pos:m.start()]:
            depth += 1 if ch in "([{" else -1 if ch in ")]}" and depth else 0
        pos = m.end()
        w = m.group(0)
        strict = depth > 0 or (len(w) >= 2 and w.isupper()) or any(ch.isdigit() for ch in w)
        f = w.lower().translate(_ITEM_FOLD)
        if f:
            out.append((f, strict))
    return out


def _word_budget(n, strict):
    if strict and n <= 3:
        return 0
    return 1 if n <= 7 else 2


def item_costs(raw, cand):
    """Okunan 'raw' metni 'cand' adına hizalanır:
    ([(kelime, ayırt edici mi, o kelimeye düşen harf farkı)], adın sonundan sonra kalan fazla harf sayısı).
    Hizalanacak bir şey yoksa None."""
    cw = _item_words(cand)
    a = "".join(w for w, _s in _item_words(raw))
    b = "".join(w for w, _s in cw)
    if not a or not b:
        return None
    if a == b:
        return [(w, st, 0) for w, st in cw], 0
    word_of = [k for k, (w, _s) in enumerate(cw) for _ in w]         # b'nin her harfi hangi kelimede
    n, m = len(a), len(b)
    D = [list(range(m + 1))] + [[i] + [0] * m for i in range(1, n + 1)]
    for i in range(1, n + 1):
        ai, row, up = a[i - 1], D[i], D[i - 1]
        for j in range(1, m + 1):
            v = min(up[j - 1] + (ai != b[j - 1]), up[j] + 1, row[j - 1] + 1)
            for two, one in _ITEM_PAIRS:
                if i >= 2 and ai == two[1] and a[i - 2] == two[0] and b[j - 1] == one:
                    v = min(v, D[i - 2][j - 1])
                if j >= 2 and ai == one and b[j - 1] == two[1] and b[j - 2] == two[0]:
                    v = min(v, up[j - 2])
            row[j] = v
    cost = [0] * len(cw)
    i, j = n, m
    tail = 0
    while i > 0 and D[i][m] == D[i - 1][m] + 1:                      # adın sonundan sonra gelen fazla harfler
        tail += 1
        i -= 1
    while i > 0 or j > 0:
        hop = None
        for two, one in _ITEM_PAIRS:
            if i >= 2 and j >= 1 and a[i - 2:i] == two and b[j - 1] == one and D[i][j] == D[i - 2][j - 1]:
                hop = (i - 2, j - 1)
            elif i >= 1 and j >= 2 and a[i - 1] == one and b[j - 2:j] == two and D[i][j] == D[i - 1][j - 2]:
                hop = (i - 1, j - 2)
            if hop:
                break
        if hop:
            i, j = hop
        elif i > 0 and j > 0 and D[i][j] == D[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            if a[i - 1] != b[j - 1]:
                cost[word_of[j - 1]] += 1                             # harf değişmiş
            i, j = i - 1, j - 1
        elif j > 0 and D[i][j] == D[i][j - 1] + 1:
            cost[word_of[j - 1]] += 1                                 # addaki harf okunan metinde yok
            j -= 1
        else:                                                         # okunan metinde fazladan harf: iki kelimenin
            for k in {word_of[j - 1] if j > 0 else None, word_of[j] if j < m else None} - {None}:
                cost[k] += 1                                          # arasındaysa ikisine de yazılır
            i -= 1
    return [(w, st, c) for (w, st), c in zip(cw, cost)], tail


def same_item(raw, cand):
    """Okunan 'raw' metni, 'cand' adındaki eşyanın (OCR hatalı da olsa) kendisi olabilir mi? Kelimelerinden biri
    bütünüyle farklıysa, ya da okunan metinde fazladan / eksik bir kelime varsa başka bir eşyadır."""
    res = item_costs(raw, cand)
    if not res:
        return False
    cs, tail = res
    return tail <= ITEM_TAIL_MAX and all(c <= _word_budget(len(w), st) for w, st, c in cs)


class ItemBook(object):
    """Eşya adları: bilinen listeye (ad + takma adlar) benzerse oraya bağlanır;
    bilinmeyen adlar kendi aralarında kümelenir (OCR varyantları tek satırda toplanır).
    Benzerlik tek başına yetmez: aday ayrıca same_item() denetiminden geçmelidir (adı benzeyen başka eşya yutulmasın)."""

    def __init__(self, vocab):
        self.unk = Clusters()
        self.set_vocab(vocab)

    def set_vocab(self, vocab):
        self.vds = []
        for v in vocab:
            m, c = (v, v) if isinstance(v, str) else v
            d = _ds(m)
            if d:
                self.vds.append((d, c, m))

    def match_vocab(self, raw):
        d = _ds(raw)
        if len(d) < 3 or not self.vds:
            return None
        best, cands = {}, []
        for vd, c, m in self.vds:
            r = _ratio(d, vd)
            if r > best.get(c, 0):
                best[c] = r
            if r >= 0.72:
                cands.append((r, c, m))
        cands.sort(key=lambda x: -x[0])                  # (sıralama kararlı: eşit benzerlikte listedeki sıra korunur)
        ok = []                                          # kelime denetiminden geçen eşyalar, benzerlik sırasıyla
        for r, c, m in cands:
            if c not in [x[1] for x in ok] and same_item(raw, m):
                ok.append((r, c))
        if not ok:
            return None
        b1, c1 = ok[0]
        if b1 >= 0.82:
            return c1
        # %72-82: zayıf benzerlik. Ya öteki eşyalardan açık farkla öndedir, ya da kelime denetiminden geçen TEK
        # eşyadır (kısa adda tek harf hatası benzerliği %80'e düşürür: 'Shard' / 'Sbard').
        b2 = max([r for c, r in best.items() if c != c1] or [0.0])
        if b1 - b2 >= 0.15 or len(ok) == 1:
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
        for r, k in self.unk.scores(raw):                # tanınmayan adlar da kelime denetimiyle kümelenir:
            if r < 0.85:                                 # '…Scroll(STR)' ile '…Scroll(DEX)' ayrı satırlarda kalır
                break
            sp = [v for v, _ in self.unk.spell[k].most_common(4)] + ([self.unk.fixed[k]] if k in self.unk.fixed else [])
            if any(same_item(raw, v) for v in sp):
                return ("u", self.unk.add(raw, k))
        return ("u", self.unk.add(raw))

    def display(self, key):
        ns, k = key
        return k if ns == "v" else self.unk.display(k)
