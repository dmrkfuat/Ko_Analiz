# -*- coding: utf-8 -*-
"""4.8: 'Bölgeleri Ayarla' otomatik — okuma bölgeleri oyun karesinden bulunur.

KO'nun arayüz parçaları piksel boyutu sabit (çözünürlükle büyümez) pencerelerdir; her biri görüntüde kendine özgü
bir işaretle bulunur, bölge o işarete göre yerleştirilir ve programın kendi okuyucusuyla doğrulanır:

  sol üst can / mana barları (kırmızı bar, hemen altında aynı yerden başlayan mavi bar)
        → kendi can / mana, üstündeki 'Lv60 Ad' satırı (karakter adı), altındaki konum satırı
  Party War Board'un renkli yüzde barları (alt alta, aynı yerden başlayan)   → parti tablosu
  parti panelindeki alt alta, düzenli aralıklı kırmızı can barları            → parti paneli
  sağ alttaki koyu, düz zeminli kutu                                         → mesaj kutusu
  sol alttaki 'Location' listesinin 20 px aralıklı renkli noktaları          → yakındaki oyuncular,
        aynı pencerenin sağındaki yazı alanı                                 → sohbet kutusu
  envanterdeki koyu, kare, ızgara dizilmiş boş slotlar                         → envanter ızgarası,
        ızgaranın üstündeki altın ve ağırlık satırları
  ekranın ortası                                                              → ekran ortası (DC / ölüm yazısı)

Bulunamayan ya da okuyucusu doğrulamayan bölge için eski kutu korunur (ör. envanter kapalıysa, partide değilsen).
Kare diske yazılmaz; yalnız bellekte işlenir."""
import collections, traceback

import numpy as np
import cv2

import core
import detectors

DARK = 32               # mesaj kutusu zemini (~15) ile oyun sahnesini ayıran parlaklık


def _i16(fr):
    f = fr.astype(np.int16)
    return f[:, :, 0], f[:, :, 1], f[:, :, 2]


def _row_bands(mask, min_c, hmin, hmax):
    """Maskede alt alta satır bantları: [(üst, alt, sol_x, sağ_x)] (sol_x satır başlarının ortancası)."""
    cnt = mask.sum(axis=1)
    out, s = [], None
    for y, c in enumerate(list(cnt) + [0]):
        if c >= min_c and s is None:
            s = y
        elif c < min_c and s is not None:
            if hmin <= y - s <= hmax:
                rows = [mask[r] for r in range(s, y) if cnt[r] >= min_c]
                lefts = [int(np.argmax(rw)) for rw in rows]
                rights = [len(rw) - 1 - int(np.argmax(rw[::-1])) for rw in rows]
                out.append((s, y, int(np.median(lefts)), int(max(rights))))
            s = None
    return out


def _crop(fr, box):
    H, W = fr.shape[:2]
    b = core.clamp_box(box, W, H, min_h=6)
    if b is None:
        return None, None
    x0, y0, x1, y1 = b
    return np.ascontiguousarray(fr[y0:y1, x0:x1]), [x0, y0, x1, y1]


# ------------------------------------------------------------------ sol üst: can / mana barları
def _bars(fr):
    """(bar_sol_x, kırmızı_üst, mavi_alt) ya da None."""
    H, W = fr.shape[:2]
    sub = fr[:min(H, 260), :min(W, 520)]
    b, g, r = _i16(sub)
    red = (r >= 100) & (g <= 70) & (b <= 70) & (r - np.maximum(g, b) >= 60)
    blue = (b >= 110) & (b - r >= 80) & (b - g >= 60)
    reds = _row_bands(red, 15, 6, 18)
    blues = _row_bands(blue, 8, 5, 18)
    for a, bb, xl, _xr in reds:                       # en üstteki eşleşme
        for c, d, xb, _ in blues:
            if 0 <= c - bb <= 14 and abs(xl - xb) <= 4:
                return xl, a, d
    for a, bb, xl, xr in reds:                        # mana boşsa: yalnız can barı
        if xr - xl >= 60 and xl < 160 and a < 160:
            return xl, a, bb + 16
    return None


# ------------------------------------------------------------------ Party War Board
def _board_cands(fr, skip=None):
    """Party War Board'un yüzde barları: alt alta, aynı x'ten başlayan, tek renkli yatay şeritler. Barların rengi
    duruma göre değişir (29.11 mor, 30.11 yeşil): her renk aralığı ayrı denenir. En çok hizalı barı olanlar önce;
    ilk ikisinin bir / iki bar yukarı kaydırılmışı da aday (ilk sıradaki bar başka renkteyse). skip: kendi can / mana
    barların (tablo sanılmasın)."""
    hsv = cv2.cvtColor(np.ascontiguousarray(fr), cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    col = (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 70)
    found = []
    for h0 in range(0, 180, 10):
        mask = (col & ((hue - h0) % 180 < 20)).astype(np.uint8)
        if int(mask.sum()) < 400:
            continue
        m = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 15), np.uint8))
        n, _lab, st, _c = cv2.connectedComponentsWithStats(m, connectivity=8)
        for i in range(1, n):
            x, y, w, h, area = [int(v) for v in st[i]]
            if w < 100 or not 12 <= h <= 260 or area < 0.35 * w * h:
                continue
            bands = _row_bands(mask[y:y + h, x:x + w].astype(bool), max(12, w // 8), 8, 24)
            if not bands:
                continue
            sub = mask[y:y + h, x:x + w]
            # bar dolu bir şerittir (üstündeki yazının dışında en az bir satırı baştan sona renkli); mesaj kutusundaki
            # renkli yazı satırları da hizalı ve aralıklıdır ama hiçbir satırı dolu değildir
            bands = [bd for bd in bands if sub[bd[0]:bd[1], bd[2]:bd[3] + 1].mean(axis=1).max() >= 0.9]
            if not bands:
                continue
            med = sorted(bl for _a, _b, bl, _r in bands)[len(bands) // 2]
            bands = [bd for bd in bands if abs(bd[2] - med) <= 3]          # barlar aynı x'ten başlar
            left = x + med
            right = x + max(br for _a, _b, _l, br in bands)
            top = y + bands[0][0]
            if skip and core.boxes_overlap([left, top, right, y + bands[-1][1]], skip):
                continue
            d = [bands[k + 1][0] - bands[k][0] for k in range(len(bands) - 1)]
            pitch = int(np.median(d)) if d and 14 <= np.median(d) <= 30 else 18
            box = [left - 28, top - 23, right + 4, top + 8 * pitch + 5]
            if any(max(abs(p - q) for p, q in zip(box, f[1])) <= 3 for f in found):
                continue                                               # komşu renk aralığından aynı tablo
            found.append(((len(bands), area), box, pitch))
    found.sort(key=lambda t: t[0], reverse=True)
    out = [bx for _s, bx, _p in found[:5]]
    for _s, bx, p in found[:2]:
        out += [[bx[0], bx[1] - k * p, bx[2], bx[3] - k * p] for k in (1, 2)]
    return out


# ------------------------------------------------------------------ parti paneli
def _party_panel(fr, self_box):
    H, W = fr.shape[:2]
    sub = fr[:int(H * 0.85), :int(W * 0.6)]
    red = detectors.PartyHP.red_mask(sub).astype(np.uint8)
    b, g, r = _i16(sub)
    blue = ((b >= 110) & (b - r >= 80) & (b - g >= 50)).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(red, connectivity=8)
    bars = []
    for i in range(1, n):
        x, y, w, h, area = [int(v) for v in st[i]]
        if not 4 <= h <= 14 or w < 30 or area < 0.6 * w * h:
            continue
        if self_box and core.boxes_overlap([x, y, x + w, y + h], self_box):
            continue                                  # kendi can barın
        bars.append((x, y, w, h))
    best = None
    for x, _y, _w, _h in bars:
        grp = sorted([bb for bb in bars if abs(bb[0] - x) <= 4], key=lambda t: t[1])
        if len(grp) >= 2:
            d = [grp[k + 1][1] - grp[k][1] for k in range(len(grp) - 1)]
            dd = [v for v in d if 25 <= v <= 120]
            if not dd:
                continue
            pitch = min(dd)
            if any(abs(v / float(pitch) - round(v / float(pitch))) * pitch > 4 for v in d):
                continue
        else:                                         # tek üye: altında aynı yerden başlayan mana barı olmalı
            xb, yb, wb, hb = grp[0]
            below = blue[yb + hb:yb + hb + 12, max(0, xb - 2):xb + 40]
            if wb < 60 or below.sum() < 30:
                continue
            pitch = 51
        if best is None or len(grp) > best[0]:
            best = (len(grp), grp, pitch)
    if best is None:
        return None
    _n, grp, pitch = best
    x0 = int(np.median([bb[0] for bb in grp]))
    x1 = max(bb[0] + bb[2] for bb in grp)
    top = grp[0][1] - 32
    return [x0 - 3, top, max(x1, x0 + 106) + 9, top + 8 * pitch + 31]


# ------------------------------------------------------------------ mesaj kutusu (sağ alt, koyu düz zemin)
def _log_box(fr):
    H, W = fr.shape[:2]
    ax0, ay0 = int(W * 0.5), int(H * 0.3)
    g = fr[ay0:, ax0:].max(axis=2)
    dark = (g <= DARK).astype(np.float32)
    frac = cv2.blur(dark, (31, 31))
    m = (frac >= 0.7).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(m, connectivity=4)
    best = None
    for i in range(1, n):
        x, y, w, h, area = [int(v) for v in st[i]]
        if w < 150 or h < 120 or x + w < g.shape[1] - 60:
            continue                                  # sağ kenara dayalı, yeterince büyük
        if w > W * 0.45 or h > H * 0.75:
            continue                                  # koyu sahneyle birleşmiş: güvenilmez
        if best is None or area > best[4]:
            best = (x, y, w, h, area)
    if best is None:
        return None
    x, y, w, h, _a = best
    gi = g.astype(np.int16)
    # kenarlar kutunun alt kısmından ölçülür: üstüne bitişik koyu bir pencere (ör. envanter) bileşene karışsa da
    # sol kenar ve zemin seviyesi yalnız mesaj kutusundan gelir
    lo = slice(max(y + 10, y + h - 130), y + h - 20)
    colp = np.percentile(gi[lo], 40, axis=0)
    thr = float(np.median(colp[-200:])) + 8
    left = _vedge(colp, len(colp) - 3, -1, -1, thr)      # sağ kenardan sola: koyu zemin bitene dek
    if len(colp) - left < 150:
        return None
    cols = slice(left + 10, g.shape[1] - 10)
    rowp = np.percentile(gi[:, cols], 40, axis=1)
    thr = float(np.median(rowp[lo])) + 8
    top = _vedge(rowp, y + h - 60, -1, max(-1, y - 40), thr)
    bot = _vedge(rowp, y + h - 60, 1, y + h + 40, thr)
    if bot - top < 100:
        return None
    # üstte 2 px pay (ilk satırın üst kenarı), altta kutunun kendi çerçevesi
    box = [ax0 + left, ay0 + max(0, top - 2), min(W, ax0 + g.shape[1] - 2), ay0 + bot + 4]
    # sol kenar: 'satır başı kesik' denetimiyle aynı yer (kutunun içindeki boş şerit)
    fl = detectors.find_box_left(fr, [box[0] - 40] + box[1:])
    if fl is not None and abs(fl - box[0]) <= 8:
        box[0] = fl
    return box


def _vedge(prof, start, step, limit, thr):
    """start'tan step yönünde, iki ardışık açık satırdan önceki son koyu satır (limit'e kadar). Kutunun ortasındaki
    vurgulu bir satır kenar sanılmasın diye arama kenarın yakınından (bileşen sınırının 25 px içinden) başlar."""
    i, last, bright = start, start, 0
    while 0 <= i < len(prof) and (i - limit) * step < 0:
        if prof[i] > thr:
            bright += 1
            if bright >= 2:
                return last
        else:
            bright, last = 0, i
        i += step
    return last


# ------------------------------------------------------------------ yakındakiler + sohbet (sol alt pencere)
def _nearby(fr):
    """'Location' listesindeki 20 px aralıklı renkli noktalar: (nokta_sol_x, en_alttaki_nokta_merkezi) ya da None."""
    H, W = fr.shape[:2]
    ax1, ay0 = int(W * 0.35), int(H * 0.4)
    sub = fr[ay0:, :ax1].astype(np.int16)
    mx, mn = sub.max(axis=2), sub.min(axis=2)
    m = ((mx >= 110) & (mx - mn >= 60)).astype(np.uint8)
    n, _l, st, cen = cv2.connectedComponentsWithStats(m, connectivity=8)
    dots = [(int(st[i][0]), float(st[i][1] + st[i][3] / 2.0), int(st[i][2]), int(st[i][3])) for i in range(1, n)
            if 5 <= st[i][3] <= 14 and 4 <= st[i][2] <= 40]
    best = None
    for xl, _cy, _w, _h in dots:
        col = sorted((d for d in dots if abs(d[0] - xl) <= 2), key=lambda d: d[1])
        # en uzun 20 px zinciri; zincirdeki noktalar aynı boyda (listenin altındaki sayfa çubuğunun sarı oku nokta değil)
        for s in col:
            chain, cur = [s], s
            while True:
                nxt = [d for d in col if 17 <= d[1] - cur[1] <= 23 and abs(d[3] - s[3]) <= 1 and abs(d[2] - s[2]) <= 2]
                if not nxt:
                    break
                cur = nxt[0]
                chain.append(cur)
            cx = int(np.median([d[0] for d in chain]))
            if len(chain) >= 2 and (best is None or len(chain) > best[0] or (len(chain) == best[0] and cx < best[1])):
                best = (len(chain), cx, chain[-1][1])
    if best is None:
        return None
    return best[1], ay0 + best[2]


# ------------------------------------------------------------------ envanter ızgarası
def _inventory(fr, cols, rows):
    H, W = fr.shape[:2]
    ax0 = int(W * 0.45)
    sub = fr[:, ax0:]
    g = sub.max(axis=2)
    dark = (g <= 22).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(dark, connectivity=4)
    cells = [(int(x), int(y), int(w), int(h)) for x, y, w, h, a in st[1:]
             if 30 <= w <= 70 and 30 <= h <= 70 and abs(w - h) <= 8 and a >= 0.6 * w * h]
    if len(cells) < 2:
        return None
    # ızgara aralığı: aynı satırdaki komşu boş slotların sol kenar farkı
    diffs = []
    for x, y, w, h in cells:
        for x2, y2, _w2, _h2 in cells:
            if abs(y2 - y) <= 4 and 30 <= x2 - x <= 75:
                diffs.append(x2 - x)
            if abs(x2 - x) <= 4 and 30 <= y2 - y <= 75:
                diffs.append(y2 - y)
    p = float(np.median(diffs)) if diffs else float(np.median([w for _x, _y, w, _h in cells]) + 4)
    # en kalabalık hizalı küme
    best = None
    for xr, yr, _w, _h in cells:
        grp = [c for c in cells if abs((c[0] - xr) / p - round((c[0] - xr) / p)) * p <= 4
               and abs((c[1] - yr) / p - round((c[1] - yr) / p)) * p <= 4]
        if best is None or len(grp) > len(best):
            best = grp
    grp = best
    xr, yr = min(c[0] for c in grp), min(c[1] for c in grp)
    ci = {c: (int(round((c[0] - xr) / p)), int(round((c[1] - yr) / p))) for c in grp}
    cmax, rmax = max(v[0] for v in ci.values()), max(v[1] for v in ci.values())
    if cmax >= cols + 3 or rmax >= rows + 3:
        return None
    gi = g.astype(np.int16)
    gw = float(np.median([c[2] for c in grp]))
    gap = max(1.0, p - gw)

    def line(xpos, ypos, vertical, length):
        """Slotlar arası çizginin gücü (aralıktaki en parlak - slot içi)."""
        xpos, ypos = int(round(xpos)), int(round(ypos))
        if vertical:
            if xpos - 3 < 0 or xpos + 3 >= gi.shape[1] or ypos < 0 or ypos + length > gi.shape[0]:
                return -99.0
            band = gi[ypos:ypos + length, xpos - 3:xpos + 4]
        else:
            if ypos - 3 < 0 or ypos + 3 >= gi.shape[0] or xpos < 0 or xpos + length > gi.shape[1]:
                return -99.0
            band = gi[ypos - 3:ypos + 4, xpos:xpos + length].T
        return float(np.median(band.max(axis=1)) - np.median(band.min(axis=1)))

    best = None
    for c0 in range(cmax - cols + 1, 1):
        for r0 in range(rmax - rows + 1, 1):
            gx0 = xr + c0 * p - gap / 2.0
            gy0 = yr + r0 * p - gap / 2.0
            s = sum(line(gx0 + k * p, gy0, True, int(rows * p)) for k in range(cols + 1))
            s += sum(line(gx0, gy0 + k * p, False, int(cols * p)) for k in range(rows + 1))
            if best is None or s > best[0]:
                best = (s, gx0, gy0)
    if best is None:
        return None
    _s, gx0, gy0 = best
    return [int(round(ax0 + gx0)), int(round(gy0)), int(round(ax0 + gx0 + cols * p)), int(round(gy0 + rows * p))]


# ------------------------------------------------------------------ doğrulama
def _check(key, crop, cfg):
    """(geçti_mi, açıklama)"""
    if crop is None:
        return False, "görüntünün dışında"
    if key == "hud":
        nm = core.read_hud(crop)
        return bool(nm), ("ad: %s" % nm) if nm else "ad okunamadı"
    if key == "self_hp":
        v = core.read_fracs(crop)
        return bool(v), ("can %d/%d" % tuple(v[0])) if v else "can / mana okunamadı"
    if key == "pos":
        p = core.read_pos(crop)
        return bool(p), ("%s %d, %d" % p) if p else "konum okunamadı"
    if key == "board":
        n, idx = core.read_board(crop)                      # ilk sıra (1.) kutuda olmalı: tablonun üstü kesilmesin
        return n >= 1 and (min(idx) == 1 if idx else True), "%d kişi" % n
    if key == "party_hp":
        s = detectors.PartyHP().analyze(crop)
        return bool(s), "%d can barı" % len(s)
    if key == "nearby":
        names = detectors.NearbyReader().read(crop)
        return bool(names), "%d kişi" % len(names)
    if key == "inventory":
        r = detectors.InventoryReader(int(cfg.get("inv_cols", 7)), int(cfg.get("inv_rows", 4))).read(crop)
        return bool(r["visible"]), ("%d/%d dolu" % (r["used"], r["total"])) if r["visible"] else "envanter görünmüyor"
    if key == "gold":
        v = core.read_gold(crop)
        return v is not None, ("altın %s" % core.fmt_int(v)) if v is not None else "altın okunamadı"
    if key == "weight":
        v = core.read_fracs(crop, psm=7)
        return bool(v), ("ağırlık %s/%s" % tuple(v[0])) if v else "ağırlık okunamadı"
    if key in ("log", "chat"):
        fr = crop[:, :max(40, crop.shape[1] - 38)] if key == "log" else crop
        n = len(core.segment_rows(core.text_mask(fr)))
        return True, "%d satır" % n
    return True, ""


NEDEN = {
    "hud": "sol üstteki can / mana barları bulunamadı",
    "self_hp": "sol üstteki can / mana barları bulunamadı",
    "pos": "sol üstteki can / mana barları bulunamadı",
    "board": "Party War Board görünmüyor (partide değilsen ya da tablo kapalıysa)",
    "party_hp": "parti panelinde can barı görünmüyor",
    "log": "sağ alttaki mesaj kutusu bulunamadı (sahne çok koyuysa ayırt edilemiyor)",
    "nearby": "sol alttaki 'Location' listesi görünmüyor",
    "chat": "sohbet kutusu 'Location' listesinin yanında aranır; liste görünmüyor",
    "inventory": "envanter kapalı (oyunda envanteri açıp tekrar dene)",
    "gold": "envanter kapalı (oyunda envanteri açıp tekrar dene)",
    "weight": "envanter kapalı (oyunda envanteri açıp tekrar dene)",
}


def _safe(fn, *args):
    """Bir bulucunun hatası diğer bölgeleri engellemesin: hata kaydına yazılır, o bölge bulunamamış sayılır."""
    try:
        return fn(*args)
    except Exception:
        try:
            from ortam import log_error
            log_error("bolge_bul.%s" % getattr(fn, "__name__", "?"), traceback.format_exc())
        except Exception:
            pass
        return None


def bul(frame, cfg=None):
    """Her bölge için {"box": [x0,y0,x1,y1] | None, "bulundu": bool, "not": açıklama}. Sıra: core.REGION_NAMES."""
    cfg = cfg or {}
    H, W = frame.shape[:2]
    out = collections.OrderedDict((k, {"box": None, "bulundu": False, "not": NEDEN.get(k, "")})
                                  for k in core.REGION_NAMES)

    def put(key, cands):
        """Adaylardan okuyucunun doğruladığı ilki."""
        last = None
        for box in cands:
            crop, b = _crop(frame, box)
            if b is None:
                continue
            res = _safe(_check, key, crop, cfg)
            ok, note = res if res else (False, "okuma hatası")
            if ok:
                out[key] = {"box": b, "bulundu": True, "not": note}
                return True
            last = note
        if last:
            out[key]["not"] = "%s — %s" % (NEDEN.get(key, "bulunamadı"), last)
        return False

    def shifted(box, dys=(0, -3, 3, -6, 6)):
        return [[box[0], box[1] + d, box[2], box[3] + d] for d in dys]

    bars = _safe(_bars, frame)
    self_box = None
    if bars:
        L, rt, bb = bars
        self_box = [L - 3, rt - 3, L + 198, bb + 7]
        put("self_hp", [self_box, [L - 3, rt - 5, L + 206, bb + 9]])
        put("hud", [[L - 17, rt - 33, L + 216, rt - 1], [L - 20, rt - 40, L + 236, rt - 1]])
        put("pos", shifted([L + 12, bb + 8, L + 183, bb + 29]) + [[L, bb + 4, L + 220, bb + 34]])
    put("board", _safe(_board_cands, frame, self_box) or [])
    pp = _safe(_party_panel, frame, self_box)
    if pp:
        put("party_hp", [pp])
    lb = _safe(_log_box, frame)
    if lb:
        put("log", [lb])
    nb = _safe(_nearby, frame)
    if nb:
        dx, cy = nb
        near = [dx - 3, int(cy) - 125, dx + 160, int(cy) + 16]
        if put("nearby", [near, [dx - 3, int(cy) - 125, dx + 140, int(cy) + 16]]):
            put("chat", [[near[2], near[1] + 3, near[2] + 383, near[3] + 23]])
    cols, rows = int(cfg.get("inv_cols", 7)), int(cfg.get("inv_rows", 4))
    inv = _safe(_inventory, frame, cols, rows)
    if inv and put("inventory", [inv]):
        gx, gy = out["inventory"]["box"][:2]
        put("gold", shifted([gx + 45, gy - 42, gx + 181, gy - 21]))
        put("weight", shifted([gx + 6, gy - 63, gx + 177, gy - 42]))
    out["alert"] = {"box": [int(W * 0.31), int(H * 0.333), int(W * 0.6875), int(H * 0.643)], "bulundu": True,
                    "not": "ekranın ortası"}
    return out


# 4.8: Başlat'ta denenen bölgeler (açan ayar): okunamayan bölge otomatik bulunup düzeltilir. Mesaj / sohbet kutusu
# burada yok: onların kayması okuma döngüsünde zaten izlenir (satır başı kesik uyarısı, sol kenar düzeltmesi).
KONTROL = (("hud", None), ("board", None), ("self_hp", "self_enabled"), ("pos", None), ("gold", "gold_enabled"),
           ("weight", "weight_enabled"), ("inventory", "inv_enabled"), ("nearby", "stranger_enabled"),
           ("party_hp", "hp_enabled"))


def kontrol(frame, cfg):
    """Takip başında: açık özelliklerin bölgeleri okunuyor mu; okunamayanlar için otomatik bulunan, okuyucunun
    doğruladığı kutu. Dönüş: {anahtar: (eski kutu, yeni kutu, okunan)} — boşsa sorun yok ya da bulunamadı (ör. envanter
    kapalı: ikisi de okunamaz, dokunulmaz)."""
    regs = cfg.get("regions") or {}
    bad = []
    for k, opt in KONTROL:
        if opt and not cfg.get(opt, True):
            continue
        crop, b = _crop(frame, regs.get(k)) if core._valid_box(regs.get(k)) else (None, None)
        r = _safe(_check, k, crop, cfg) if crop is not None else None
        if not (r and r[0]):
            bad.append(k)
    if not bad:
        return {}
    res = bul(frame, cfg)
    new = uygula(regs, {k: res[k] for k in bad})
    return {k: (regs.get(k), new[k], res[k]["not"]) for k in bad
            if res[k]["bulundu"] and list(new.get(k) or []) != list(regs.get(k) or [])}


YAKIN = 4               # bulunan kutu eskisinden en çok bu kadar farklıysa eski kutu yerinde kalır


def uygula(old, sonuc):
    """Bulunanlar yeni kutularıyla, bulunamayanlar eski kutularıyla: yeni bölge sözlüğü. Bulunan kutu eskisine çok
    yakınsa (her kenar <= YAKIN px) eski kutu kalır: takip sürerken mesaj / sohbet kutusunun satır geçmişi boşuna
    sıfırlanmaz."""
    new = {k: list(v) for k, v in (old or {}).items()}
    for k, r in sonuc.items():
        if not (r["bulundu"] and r["box"]):
            continue
        o = new.get(k)
        if o and len(o) == 4 and max(abs(a - b) for a, b in zip(o, r["box"])) <= YAKIN:
            continue
        new[k] = list(r["box"])
    return new


__all__ = ["bul", "uygula", "kontrol", "NEDEN"]
