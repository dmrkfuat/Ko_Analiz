# -*- coding: utf-8 -*-
"""Okunan metni çözme: mesaj kutusu satırları (parse_line), parti tablosu, altın, can / mana / ağırlık
kesirleri, adet, karakter satırı, konum ve slot tanımı."""
import re, collections

import cv2
import numpy as np

from ocr import ocr_many, ocr_text, prep_for_ocr, text_mask
from isimler import fuzzy_find, _clean_name, _ds, _ratio


POS_RE = re.compile(r"([A-Za-z][A-Za-z' ]{1,30}?)\s*(\d{1,4})\s*[,.]\s*(\d{1,4})")


def read_pos(frame):
    """Sol üstteki 'El Morad 406, 1685' -> ('El Morad', 406, 1685) | None"""
    m = POS_RE.search(ocr_text(prep_white(frame, 4), psm=7))
    if not m:
        return None
    zone = re.sub(r"\s+", " ", m.group(1)).strip()
    return zone, int(m.group(2)), int(m.group(3))


SLOT_RE = re.compile(r"^\s*(.+?)\s*=\s*([^:=]+?)\s*:\s*(\d+)\s*,\s*(\d+)\s*$")


def parse_slots(text):
    """'Uruk Tron 2li=El Morad:430,1690; Sabah=El Morad:97,1201' -> [(ad, bölge, x, y)]"""
    out = []
    for part in re.split(r"[;\n]", text or ""):
        m = SLOT_RE.match(part)
        if m:
            out.append((m.group(1), m.group(2), int(m.group(3)), int(m.group(4))))
    return out


def format_slots(slots):
    return "; ".join("%s=%s:%d,%d" % s for s in slots)


# OCR'ın sık karıştırdığı harf→rakam düzeltmeleri (sadece coin miktarında kullanılır)
_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "I": "1", "l": "1", "|": "1",
                            "i": "1", "Z": "2", "z": "2", "S": "5", "s": "5", "B": "8", "G": "6",
                            "g": "9", "q": "9"})


PICK_RE = re.compile(r"^[^A-Za-z]{0,3}[Pp][il1|][cs]\w{0,4}\s*u[pq]\s*(.*)$")


COINNUM_RE = re.compile(r"^([0-9ODQIl|iZzSsBGgq.,]{1,12})[^A-Za-z0-9]{0,3}([A-Za-z]{2,6})")


GOT_SPACED = re.compile(r"\s[gq][o0]t\s", re.I)


CUT_COIN_RE = re.compile(r"^[^A-Za-z0-9]{0,3}([A-Za-z]{0,5})\s*u[pq]\s+([0-9ODQIl|iZzSsBGgq.,]{1,12})"
                         r"[^A-Za-z0-9]{0,3}[CcGg][o0a][il1|]n")


GOT_ANY = re.compile(r"[gq][o0]t", re.I)


def parse_line(text, name_score=None):
    """Bir log satırını çözer:
      ('coin', miktar) | ('coin_bad',) | ('pickup', eşya) | ('item', isim, eşya) | None
    'Picked up <eşya>' kendi aldığın eşyadır; partide hemen ardından '<sen> got <eşya>' gelir."""
    raw = (text or "").strip()
    ds = re.sub(r"\s+", "", raw)
    if len(ds) < 6:
        return None
    low = ds.lower()
    if "damage" in low or "received" in low or "recovered" in low:
        return None

    pm = PICK_RE.match(raw) or PICK_RE.match(ds)
    if pm:
        rest = pm.group(1).strip()
        cm = COINNUM_RE.match(rest)
        w = cm.group(2).lower() if cm else ""
        ndig = sum(ch.isdigit() for ch in cm.group(1)) if cm else 0
        if cm and (_ratio(w, "coins") >= 0.6 or w[:2] in ("co", "ca", "c0", "go", "ga")
                   or (ndig >= 2 and w[:1] in ("c", "g"))):
            num = re.sub(r"[.,]", "", cm.group(1).translate(_DIGIT_FIX))
            if num.isdigit() and 1 <= int(num) <= 50000000:
                return ("coin", int(num))
            return ("coin_bad",)
        if re.search(r"c[o0a][il1]n", rest.lower()):
            return ("coin_bad",)
        item = rest.strip(" .,:;")
        return ("pickup", item) if len(_ds(item)) >= 3 else None

    # 4.8: mesaj kutusu genişleyince / kayınca okuma bölgesi satırın başını keser ('ed up 1118 Coins.'): coin yine
    # sayılır ve 'kesik' diye işaretlenir (takipçi bölgeyi düzeltir / uyarır). Eskiden bu satırlar hiç sayılmıyordu.
    cm = CUT_COIN_RE.match(raw)
    if cm:
        frag = cm.group(1).lower()
        if frag == "" or "picked".endswith(frag) or (len(frag) >= 2 and _ratio(frag, "picked"[-len(frag):]) >= 0.5):
            num = re.sub(r"[.,]", "", cm.group(2).translate(_DIGIT_FIX))
            if num.isdigit() and 1 <= int(num) <= 50000000:
                return ("coin", int(num), "kesik")
            return ("coin_bad",)

    # '<isim> got <eşya>'
    sm = GOT_SPACED.search(raw)
    if sm:
        name, item = raw[:sm.start()], raw[sm.end():]
        if len(_clean_name(name)) >= 3 and len(_ds(item)) >= 3:
            return ("item", _clean_name(name), item.strip(" .,:;"))
    # boşluksuz/bozuk metin: her 'got' adayını dene, ad kısmı parti adına en çok benzeyeni seç
    best = None
    for m in GOT_ANY.finditer(ds):
        name, item = _clean_name(ds[:m.start()]), ds[m.end():].strip(" .,:;")
        if len(name) < 3 or len(_ds(item)) < 3:
            continue
        sc = name_score(name) if name_score else 0.0
        if best is None or sc > best[0] + 1e-9:
            best = (sc, name, item)
        if not name_score:
            break
    if best:
        return ("item", best[1], best[2])
    return None


def alert_flags(txt):
    t = (txt or "").lower()
    dc = fuzzy_find(t, "disconnected from server") or fuzzy_find(t, "disconnected")
    dead = (fuzzy_find(t, "teleport back") or fuzzy_find(t, "re-spawn point")
            or fuzzy_find(t, "respawn point"))
    return dc, dead


BOARD_ROW_RE = re.compile(r"(?<!\d)([1-8])\s*[.,:]\s*([A-Za-z0-9_]{3,})")


# 4.1.1: üye satırı '87.0%' gibi bir yüzde içerir. Eskiden içinde '%' geçen her satır sayılıyordu; bölgedeki
# başlık satırı ('Party War Board' + simgeler) OCR'da '§ [=| {9 ...' gibi çöpe dönüp arada '%' çıkınca
# olmayan bir üye sayılıyordu (2 kişilik partide 'referans 3', ardından sahte 'Parti 3 → 2' uyarısı).
BOARD_PCT_RE = re.compile(r"\d\s*[.,]?\s*\d*\s*%")


def read_board(frame):
    """Party War Board'u üç farklı ayarla okur, sonuçları birleştirir.
    Dönüş: (kişi sayısı, {sıra: [o satırın okunan yazımları]})"""
    idx, pct = collections.OrderedDict(), 0
    for i, (psm, sc) in enumerate(((6, 3), (4, 4), (6, 4))):
        lines = ocr_text(prep_for_ocr(frame, sc), psm=psm).splitlines()
        p = sum(1 for l in lines if BOARD_PCT_RE.search(l) and "war b" not in l.lower())
        pct = max(pct, p)
        rows = set()
        for l in lines:
            m = BOARD_ROW_RE.search(l)
            if m:
                idx.setdefault(int(m.group(1)), []).append(m.group(2))
                rows.add(int(m.group(1)))
        # 4.2 hız: ilk okumada sıra numaraları 1..n eksiksiz ve yüzde satırı sayısıyla aynıysa diğer ikisine gerek yok
        if i == 0 and p >= 1 and rows == set(range(1, p + 1)):
            break
    return max(pct, len(idx)), idx


def board_name(spells):
    return collections.Counter(spells).most_common(1)[0][0] if spells else "?"


def parse_gold(txt):
    """Envanterdeki altın yazısı: '3.703.472' -> 3703472 (okunamazsa None)."""
    best = None
    for g in re.findall(r"[0-9OoDIlSB][0-9OoDIlSB.,' ]{2,16}", txt or ""):
        d = re.sub(r"[^0-9]", "", g.translate(_DIGIT_FIX))
        if len(d) >= 1 and (best is None or len(d) > len(best)):
            best = d
    if not best or len(best) > 10:
        return None
    v = int(best)
    return v if v <= 2100000000 else None


def read_gold(frame):
    """Altını üç ölçekte okur, en az ikisi aynıysa o değeri döndürür (tek okumaya güvenmez)."""
    # 4.8 hız: ilk iki ölçek tek tesseract işleminde; aynıysa üçüncüye gerek yok
    vals = [parse_gold(t) for t in ocr_many([prep_for_ocr(frame, 3), prep_for_ocr(frame, 4)], 7)]
    v = _agree(vals)
    if v is not None:
        return v
    vals.append(parse_gold(ocr_text(prep_for_ocr(frame, 5), psm=7)))
    return _agree(vals)


# ------------------------------------------------- 4.2: can/mana, ağırlık, pot
_FRAC_RE = re.compile(r"([0-9OoDQIlSBZ][0-9OoDQIlSBZ.,]{0,8})\s*[/|\\]\s*([0-9OoDQIlSBZ][0-9OoDQIlSBZ.,]{0,8})")


def _num(s):
    s = s.translate(_DIGIT_FIX)
    if re.match(r"^\d+[.,]\d$", s):              # ağırlık: 1106.1
        return float(s.replace(",", "."))
    d = re.sub(r"[^0-9]", "", s)
    return int(d) if d else None


def parse_fracs(txt):
    """'1690/2373  1186/2804' -> [(1690, 2373), (1186, 2804)] (sadece mantıklı olanlar)."""
    out = []
    for a, b in _FRAC_RE.findall(txt or ""):
        x, y = _num(a), _num(b)
        if x is not None and y and 0 <= x <= y <= 10000000:
            out.append((x, y))
    return out


def _agree(reads):
    """Okumalardan en az ikisi aynıysa o değer (tek OCR okumasına güvenilmez)."""
    reads = [r for r in reads if r]
    if not reads:
        return None
    v, n = collections.Counter(reads).most_common(1)[0]
    return v if n >= 2 else None


def prep_white(bgr, scale=4):
    """Renkli bar / simge üzerindeki BEYAZ yazı: en düşük kanal (beyazda yüksek, kırmızı/mavi barda düşük)
    + Otsu eşiği -> beyaz zemin üzerinde siyah yazı."""
    mn = bgr.min(axis=2)
    big = cv2.resize(mn, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    _, th = cv2.threshold(big, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.copyMakeBorder(255 - th, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)


def read_fracs(frame, psm=6):
    """Bölgedeki 'a/b' değerleri; iki ölçekte aynı okunmalı (olmazsa üçüncü ölçek hakem)."""
    # 4.8 hız: ilk iki ölçek tek tesseract işleminde; üçüncü yalnız anlaşamazlarsa
    reads = [tuple(parse_fracs(t)) for t in ocr_many([prep_white(frame, 3), prep_white(frame, 4)], psm)]
    v = _agree(reads)
    if v:
        return list(v)
    reads.append(tuple(parse_fracs(ocr_text(prep_white(frame, 5), psm=psm))))
    v = _agree(reads)
    return list(v) if v else None


def read_count(frame):
    """Slot üzerindeki adet rakamı (ör. 352)."""
    reads = []
    for sc in (4, 5, 6):
        m = re.findall(r"\d+", ocr_text(prep_white(frame, sc), psm=7).translate(str.maketrans("OoDQIl|", "0000111")))
        reads.append(int(max(m, key=len)) if m and len(max(m, key=len)) <= 5 else None)
        v = _agree(reads)
        if v is not None:
            return v
    return None


# 4.8: 'L' sık sık '_', '|', 'I' ya da hiç okunmuyor ('_v70 Ad'); seviye 1-2 hane
HUD_RE = re.compile(r"[Ll|I1_]?[vV]\s*\d{1,2}\s*([A-Za-z0-9_]{3,})")


def _hud_name(text):
    m = HUD_RE.search(text or "")
    nm = m.group(1).strip("_") if m else ""
    return nm if len(nm) >= 3 else None


def _row_runs(mask):
    """Her satırdaki en uzun kesintisiz yazı pikseli dizisi."""
    out = np.zeros(mask.shape[0], int)
    for y, row in enumerate(mask):
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        s, e = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        if len(s):
            out[y] = int((e - s).max())
    return out


def _hud_band(frame):
    """4.8: kutudaki 'Lv70 Ad' yazısının satır aralığı (y0, y1). Kutu alttaki can barının çerçevesini de içine
    alınca tek satır OCR hiçbir şey okumuyordu: uzun yatay çizgi olan satırlar (harflerde böyle uzun çizgi
    yok) ayırıcı sayılır, en çok yazı pikseli olan aralık (birkaç piksel payla, çizgiye taşmadan) alınır."""
    m = text_mask(frame)
    H, W = m.shape
    line = _row_runs(m) >= max(18, int(0.1 * W))
    on = (m.sum(1) >= 3) & ~line
    runs, s = [], None
    for y in range(H + 1):
        v = y < H and on[y]
        if v and s is None:
            s = y
        elif not v and s is not None:
            if y - s >= 6:
                runs.append((s, y))
            s = None
    if not runs:
        return None
    a, b = max(runs, key=lambda r: int(m[r[0]:r[1]].sum()))
    y0, y1 = a, b
    while y0 > 0 and a - y0 < 3 and not line[y0 - 1]:
        y0 -= 1
    while y1 < H and y1 - b < 3 and not line[y1]:
        y1 += 1
    return y0, y1


def read_hud(frame):
    """'Lv70 Ad' satırındaki karakter adı. 4.8: yalnız yazı satırı birkaç ölçekte okunur (kutu can barının
    çerçevesini de içerse bile), en az iki okuma aynıysa o ad; anlaşamazlarsa tüm kutu da okunur.
    Tek okuma kirli olabilir ('NaughtyThief__', 'fLv70')."""
    if frame is None or frame.size == 0:
        return None
    imgs = []
    band = _hud_band(frame)
    if band:
        r = frame[band[0]:band[1]]
        imgs += [prep_for_ocr(r, 3), prep_for_ocr(r, 4), prep_for_ocr(r, 5)]
    imgs.append(prep_for_ocr(frame, 4))                      # eski yol: tüm kutu, tek satır
    reads = [_hud_name(t) for t in ocr_many(imgs, psm=7)]
    v = _agree(reads)
    if v:
        return v
    reads += [_hud_name(t) for t in ocr_many([prep_for_ocr(frame, 3), prep_for_ocr(frame, 4)], psm=6)]
    v = _agree(reads)
    if v:
        return v
    names = {r for r in reads if r}
    return names.pop() if len(names) == 1 else None
