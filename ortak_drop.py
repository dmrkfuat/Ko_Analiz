# -*- coding: utf-8 -*-
"""4.8: partide ortak kasılan slotlarda düşen değerli eşyaların kişiler arasında pay edilmesi ve hesaplaşma.

Oyunda eşyayı kim alırsa onun envanterine girer; ortak kasılan slotta ise o eşya partideki herkesindir. Bu modül
takibin drop kaydından (zaman, alan karakter, eşya) her ortak drop için:
  * o an partide olan KİŞİLERİ bulur: parti tablosunun zaman çizelgesinden otomatik (katılan / ayrılan değişir);
    bir kişinin birden çok hesabı tek kişidir ('Ali+Ali2'), listede olmayan karakter kendi başına bir kişidir,
  * eşyanın bugünkü değerini kişi sayısına böler,
  * kişi başına 'payı' ve 'elinde tuttuğu' ortak eşyaların değerini toplar,
  * en az aktarımla kim kime ne kadar coin vermeli (hesaplaşma) çıkarır.

Arayüzden ve takipçiden bağımsızdır: girdiler düz veri, çıktı sözlük + rapor satırları. Takipçi (takip/durum.py)
her anlık görüntüde çağırır. Hangi anda ortak kasıldığına takipçi karar verir (ana ekrandaki soru, aç / kapat,
ayardaki slotlar). Ayarlar (Ayarlar > Karakter ve parti):
  loot_slots   'Dark Knight, Uruk Tron'  bu slotlarda sormadan ortak ('*' = hepsi)
  loot_people  'Ali+Ali2, Veli+Veli2'    aynı kişinin hesapları (isteğe bağlı; sen + diğer hesapların her zaman tek)
               'Engin=SilentBoss+shh'      4.8: başına 'Ad=' yazılırsa pay ve hesaplaşmada kişi o adla görünür
  loot_scope   'degerli' (Değerli işaretliler; varsayılan) | 'hepsi' (fiyatı olan her eşya)
"""
import collections
import difflib
import re

SEN = "sen"
OKUNAMAYAN = "Okunamayan ad"        # isimler.UNREAD_NAME: sahibinin adı okunamayan drop (kişi değildir, pay edilmez)


def _key(name):
    # OCR büyük I ile küçük l'yi karıştırır ('VeIi2' = 'Veli2'): karşılaştırmada ikisi aynı
    return re.sub(r"[^a-z0-9]", "", (name or "").replace("I", "l").lower())


def _split(text):
    return [x.strip() for x in re.split(r"[,;\n]", text or "") if x.strip()]


def _similar(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def parse_groups(text):
    """'Engin=SilentBoss+shh, Dreas+Dreasen' -> [('Engin', ['SilentBoss', 'shh']), (None, ['Dreas', 'Dreasen'])].
    4.8: 'Ad=' kişinin adı (isteğe bağlı)."""
    out = []
    for g in _split(text):
        name = None
        if "=" in g:
            name, g = g.split("=", 1)
            name = name.strip() or None
        chars = [c.strip() for c in g.split("+") if c.strip()]
        if chars:
            out.append((name, chars))
    return out


def join_groups(groups):
    """parse_groups'un tersi."""
    return ", ".join(("%s=" % n if n else "") + "+".join(c) for n, c in groups)


# ------------------------------------------------------------------ kural (ayarlardan)
class Kural(object):
    """Kimin hangi kişi olduğu, hangi slotlarda sormadan ortak kasıldığı, neyin pay edildiği. 4.8: listede olmayan
    karakter (partiye sonradan katılan biri) kendi başına bir kişidir (auto)."""

    def __init__(self, people, slots, scope="degerli", main=None, auto=True):
        self.people = people                    # [(kişi adı, [hesap adları])]; ilk kişi sen (main verildiyse)
        self.slots = slots                      # None = her slot; set(küçük harfli adlar)
        self.scope = scope
        self.auto = auto
        self.main_person = people[0][0] if main and people else None
        self._char = {}
        for person, chars in people:
            for c in chars:
                self._char[_key(c)] = person

    def person_of(self, name, present=None, thr=0.85):
        """Karakter adı -> kişi. Önce listedeki hesaplar (OCR farkına karşı benzerlikle); yoksa (auto) o an partide
        okunan adlardan benzeri, o da yoksa adın kendisi. Boş adda ya da auto kapalıyken listede yoksa None."""
        k = _key(name)
        if not k:
            return None
        if k in self._char:
            return self._char[k]
        best, br = None, 0.0
        for ck, person in self._char.items():
            r = _similar(k, ck)
            if r > br:
                best, br = person, r
        if br >= thr:
            return best
        if not self.auto:
            return None
        for c in present or []:                 # parti tablosundaki yazımı (drop satırında kesik / bozuk okunmuşsa)
            if _key(c) == k or _similar(k, _key(c)) >= thr:
                return self.person_of(c, None) if _key(c) in self._char else c.strip()
        return name.strip()

    def slot_shared(self, slot):
        if self.slots is None:
            return True
        return (slot or "").strip().lower() in self.slots


def kural_from_cfg(cfg):
    """Ayarlardan kural. Sen ve 'diğer hesaplarım' tek kişi; loot_people'daki gruplar (aynı kişinin hesapları) tek
    kişi; diğer herkes partide görüldükçe kendi başına kişi. loot_slots: sormadan ortak sayılan slotlar."""
    main = (cfg.get("main_name") or "").strip()
    own = _split(cfg.get("own_chars", ""))
    people, seen = [], set()
    groups = parse_groups(cfg.get("loot_people", ""))
    me = [main] + own if main else list(own)
    if me:
        mine, my_name = [c for c in me if c], None
        for name, g in groups:                   # listede senin hesaplarınla aynı grupta olanlar da sen
            if any(_key(c) in {_key(m) for m in mine} for c in g):
                mine += [c for c in g if _key(c) not in {_key(m) for m in mine}]
                my_name = my_name or name
        people.append((my_name or main or mine[0], mine))
        seen.update(_key(c) for c in mine)
    for name, g in groups:
        g = [c for c in g if _key(c) not in seen]
        if g:
            people.append((name or g[0], g))
            seen.update(_key(c) for c in g)
    raw = (cfg.get("loot_slots") or "").strip()
    slots = None if raw == "*" else {s.lower() for s in _split(raw)}
    return Kural(people, slots, cfg.get("loot_scope") or "degerli", main=bool(me))


def kisiler(kural, chars):
    """Partideki karakterlerden kişiler (sen önce, sonra tablodaki sırayla): ['NaughtyThief', 'Dreas', ...]."""
    out = []
    for c in sorted(chars or [], key=str.casefold):
        p = kural.person_of(c, chars)
        if p and p not in out:
            out.append(p)
    order = [p for p, _c in kural.people]
    return sorted(out, key=lambda p: (order.index(p) if p in order else len(order), p.casefold()))


# ------------------------------------------------------------------ zaman çizelgeleri
def slot_at(slot_segs, t, spot=""):
    """O andaki slot: başlangıcı t'den önce olan son bölüm (slot_segs: [{'name', 'start'}]); yoksa spot."""
    name = None
    for g in slot_segs or []:
        if g.get("start", 0) <= t:
            name = g.get("name")
        else:
            break
    return name or spot


def present_at(timeline, t):
    """O an partide olan karakterler (timeline: [(başlangıç, [adlar])], zamana göre sıralı). İlk kayıttan önceki
    drop için ilk kayıt (takip başında parti tablosu henüz okunmamıştı). Çizelge boşsa None."""
    cur = None
    for t0, names in timeline or []:
        if t0 <= t or cur is None:
            cur = names
        if t0 > t:
            break
    return cur


# ------------------------------------------------------------------ pay ve hesaplaşma
def hesaplas(net):
    """{kişi: net} (artı = alacaklı, eksi = borçlu) -> [(borçlu, alacaklı, tutar)]. Büyük borç büyük alacağa:
    en çok (kişi sayısı - 1) aktarım."""
    al = [[v, k] for k, v in sorted(net.items(), key=lambda x: (-x[1], x[0])) if v > 0]
    bo = [[-v, k] for k, v in sorted(net.items(), key=lambda x: (x[1], x[0])) if v < 0]
    out, i, j = [], 0, 0
    while i < len(al) and j < len(bo):
        m = min(al[i][0], bo[j][0])
        if m > 0:
            out.append((bo[j][1], al[i][1], m))
        al[i][0] -= m
        bo[j][0] -= m
        if al[i][0] <= 0:
            i += 1
        if bo[j][0] <= 0:
            j += 1
    return out


def _yeni():
    return {"pay": 0, "elinde": 0, "adet": 0, "aldigi": 0}


def hesap(recs, order=None):
    """Ortak drop kayıtlarından (pay_et'in 'ortak' listesi ya da bir zaman aralığı) kişi başına pay / elinde / net
    ve hesaplaşma. Dönüş: ({kişi: {...}}, [(borçlu, alacaklı, tutar)])."""
    kisi = collections.OrderedDict((p, _yeni()) for p in order or [])
    for d in recs:
        n = len(d["paylasan"])
        rest = d["deger"] - d["pay"] * n                        # küsurat eşyayı tutanda kalır
        for p in d["paylasan"]:
            k = kisi.setdefault(p, _yeni())
            k["pay"] += d["pay"] + (rest if p == d["kisi"] else 0)
            k["adet"] += 1
        h = kisi.setdefault(d["kisi"], _yeni())
        h["elinde"] += d["deger"]
        h["aldigi"] += 1
    for d in kisi.values():
        d["net"] = d["pay"] - d["elinde"]                       # artı: alacak (coin almalı), eksi: borç (vermeli)
    kisiler = collections.OrderedDict((p, d) for p, d in kisi.items() if d["adet"] or d["aldigi"])
    return kisiler, hesaplas({p: d["net"] for p, d in kisiler.items() if d["net"]})


def farklar(recs, main_person, main_disp):
    """Kazanç hesabına her ortak drop'un etkisi: [(t, {gösterilen ad: fark})]. Eşyayı alan karakterin kazancından
    eşyanın değeri düşer, paylaşan her kişiye payı eklenir (senin payın ana karakterine)."""
    out = []
    for d in recs:
        dv = collections.Counter()
        dv[d["kim"]] -= d["deger"]
        rest = d["deger"] - d["pay"] * len(d["paylasan"])
        for p in d["paylasan"]:
            dv[main_disp if p == main_person else p] += d["pay"] + (rest if p == d["kisi"] else 0)
        out.append((d["t"], {k: v for k, v in dv.items() if v}))
    return out


def pay_et(drops, kural, price_fn, is_valuable, timeline=None, slot_segs=None, spot="", aktif=None):
    """drops: [(zaman, alan karakter, eşya)]. price_fn(eşya) -> bugünkü birim değer (yoksa 0 / None).
    is_valuable(eşya) -> Değerli işaretli mi. timeline: parti tablosunun zaman çizelgesi (sen dahil karakterler);
    o an partide olanlar otomatik kişi olur. aktif(t, slot) -> o an ortak loot açık mı (takipçi: ana ekrandaki
    soru / aç-kapat / ayardaki slotlar); verilmezse 'ortak loot slotları'.
    Dönüş: {'ortak', 'ortak_degil', 'fiyatsiz', 'kisiler', 'aktarim', 'sen'}"""
    ortak, degil, fiyatsiz = [], [], []
    order = [p for p, _c in kural.people]
    aktif = aktif or (lambda _t, sl: kural.slot_shared(sl))
    for t, who, label in sorted(drops, key=lambda d: d[0]):
        if kural.scope != "hepsi" and not is_valuable(label):
            continue
        v = int(price_fn(label) or 0)
        if kural.scope == "hepsi" and v <= 0:
            continue
        slot = slot_at(slot_segs, t, spot)
        chars = present_at(timeline, t)
        holder = None if who == OKUNAMAYAN else kural.person_of(who, chars)
        rec = {"t": t, "slot": slot, "kim": who, "kisi": holder, "esya": label, "deger": v}
        if not aktif(t, slot):
            degil.append(dict(rec, neden="ortak loot kapalı"))
            continue
        if holder is None:
            degil.append(dict(rec, neden="alan kişinin adı okunamadı (Drop'lar'da kişiye bağlanınca pay edilir)"
                              if who == OKUNAMAYAN else "alan kişi listede yok"))
            continue
        if chars is None:
            persons = list(order)                                # çizelge yok: ayardaki kişiler
        else:
            persons = []
            for c in sorted(chars, key=str.casefold):
                p = kural.person_of(c, chars)
                if p is not None and p not in persons:
                    persons.append(p)
        if holder not in persons:
            persons.append(holder)
        for p in sorted(persons, key=str.casefold):
            if p not in order:
                order.append(p)                                  # partide görülen yeni kişi (otomatik, alfabetik)
        persons.sort(key=order.index)
        if len(persons) < 2:
            degil.append(dict(rec, neden="o an partide başka kişi yok"))
            continue
        if v <= 0:
            fiyatsiz.append(dict(rec, paylasan=persons))
            continue
        ortak.append(dict(rec, paylasan=persons, pay=v // len(persons)))
    kisiler_, aktarim = hesap(ortak, order)
    return {"ortak": ortak, "ortak_degil": degil, "fiyatsiz": fiyatsiz, "kisiler": kisiler_, "aktarim": aktarim,
            "sen": kural.main_person}


def kayit(recs, sen):
    """Geçmiş kaydı için sade biçim (bir oturum ya da slot aralığının ortak dropları). Ortak drop yoksa None."""
    if not recs:
        return None
    kisiler, aktarim = hesap(recs)
    return {"sen": sen,
            "drops": [[d["t"], d["kim"], d["esya"], d["deger"], list(d["paylasan"]), d["pay"]] for d in recs],
            "kisiler": {p: [d["pay"], d["elinde"], d["net"]] for p, d in kisiler.items()},
            "aktarim": [list(a) for a in aktarim]}


# ------------------------------------------------------------------ rapor bölümü
def rapor_satirlari(sonuc, fmt, saat):
    """Rapora eklenecek 'Ortak değerli droplar' bölümü. fmt(coin) -> '2M 350K', saat(t) -> '14:32'."""
    if not (sonuc["ortak"] or sonuc["fiyatsiz"]):
        return []
    sen = sonuc.get("sen")
    ad = lambda p: "%s (sen)" % p if p == sen else p
    L = ["Ortak değerli droplar (ortak kasılan slotlarda partideki kişilere eşit pay; değer bugünkü fiyat):"]
    for d in sorted(sonuc["ortak"] + sonuc["fiyatsiz"], key=lambda x: x["t"]):
        if "pay" in d:
            L.append("   %s  %-14s %-28s %9s   %d kişi · kişi başı %s" % (
                saat(d["t"]), d["kim"], "→ " + d["esya"], fmt(d["deger"]), len(d["paylasan"]), fmt(d["pay"])))
        else:
            L.append("   %s  %-14s %-28s %9s   fiyatı yok: Eşyalar'da fiyat yazınca pay edilir" % (
                saat(d["t"]), d["kim"], "→ " + d["esya"], "—"))
    L.append("   Paylar:")
    for p, d in sonuc["kisiler"].items():
        durum = ("alacak %s" % fmt(d["net"])) if d["net"] > 0 else ("borç %s" % fmt(-d["net"]) if d["net"] < 0 else "denk")
        L.append("      %-22s payı %-9s elinde %-9s → %s" % (ad(p), fmt(d["pay"]), fmt(d["elinde"]), durum))
    if sonuc["aktarim"]:
        L.append("   Hesaplaşma (en az aktarım):")
        for a, b, m in sonuc["aktarim"]:
            L.append("      %s → %s   %s" % (ad(a), ad(b), fmt(m)))
    if sonuc["ortak_degil"]:
        c = collections.Counter(d["neden"] for d in sonuc["ortak_degil"])
        L.append("   Pay edilmeyen değerli droplar: %s" % ", ".join("%d %s" % (n, r) for r, n in c.most_common()))
    return L


def aktarim_satirlari(aktarim, sen, fmt):
    """Telegram / kısa özet: 'SilentBoss → NaughtyThief (sen) 3M 353K'."""
    ad = lambda p: "%s (sen)" % p if p == sen else p
    return ["%s → %s  %s" % (ad(a), ad(b), fmt(m)) for a, b, m in aktarim]
