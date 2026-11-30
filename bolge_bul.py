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
Kare diske yazılmaz; yalnız bellekte işlenir.

ARAYÜZ ÖLÇEĞİ (birleştirme, Engin'in autodetect'inden): arayüz çözünürlükle büyümez ama oyun ayarlarındaki arayüz
ölçeği (UI scale) her şeyi büyütür (1.1'de envanter slot aralığı 49 -> 54 px). Ölçek sol üstteki can / mana
barlarının yüksekliğinden kabaca, envanter slot aralığından (yoksa parti panelindeki üye aralığından) ince ölçülür;
aşağıdaki bütün uzaklıklar 1920x1080, ölçek 1.0 içindir ve ölçekle çarpılır. Ölçek 1.0'a yakınsa tam 1.0 alınır:
kutular ölçeksiz hâliyle birebir aynıdır. Son ölçülen ölçek: son_olcek."""
import collections, traceback

import numpy as np
import cv2

import core
import detectors

OLCEK_TABAN = 27.5      # ölçek 1.0'da kırmızı can barının üstünden mavi mana barının altına (piksel; gerçek karede 27)
INV_ARALIK = 49.0       # ölçek 1.0'da envanter slot aralığı
PARTI_ARALIK = 51.0     # ölçek 1.0'da parti panelinde üyeler arası
son_olcek = 1.0         # son bul() çağrısında ölçülen arayüz ölçeği (bilgi: ayara yazılır, yakındakiler okuyucusu kullanır)


def _olc(v, k):
    """Ölçek 1.0'da ölçülmüş uzaklığın k ölçeğindeki karşılığı (k = 1.0 ise aynen v)."""
    return int(round(v * k))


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
    """(bar_sol_x, kırmızı_üst, mavi_alt, kaba ölçek) ya da None. Ölçek bilinmeden arandığı için bant ölçüleri 0.75 -
    1.8 ölçek aralığını kapsar; ölçek barların yüksekliğinden kabaca ölçülür (bul() envanter / parti aralığıyla
    inceltir)."""
    H, W = fr.shape[:2]
    sub = fr[:min(H, 430), :min(W, 900)]
    b, g, r = _i16(sub)
    red = (r >= 100) & (g <= 70) & (b <= 70) & (r - np.maximum(g, b) >= 60)
    blue = (b >= 110) & (b - r >= 80) & (b - g >= 60)
    reds = _row_bands(red, 15, 6, 34)
    blues = _row_bands(blue, 8, 5, 34)
    for a, bb, xl, _xr in reds:                       # en üstteki eşleşme
        for c, d, xb, _ in blues:
            if 0 <= c - bb <= 26 and abs(xl - xb) <= 8 and 18 <= d - a <= 54:
                return xl, a, d, (d - a) / OLCEK_TABAN
    for a, bb, xl, xr in reds:                        # mana boşsa: yalnız can barı
        if xr - xl >= 60 and xl < 290 and a < 290:
            k = (bb - a) / 12.0
            return xl, a, bb + _olc(16, k), k
    return None


# ------------------------------------------------------------------ Party War Board
def _board_cands(fr, skip=None, k=1.0):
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
            if w < _olc(100, k) or not _olc(12, k) <= h <= _olc(260, k) or area < 0.35 * w * h:
                continue
            bands = _row_bands(mask[y:y + h, x:x + w].astype(bool), max(12, w // 8), max(5, _olc(8, k)), _olc(24, k) + 1)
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
            pitch = int(np.median(d)) if d and _olc(14, k) <= np.median(d) <= _olc(30, k) else _olc(18, k)
            fp = float(pitch)
            if d and k != 1.0:                        # ölçekli arayüzde aralık kesirlidir: ilk ve son bardan
                steps = int(round((bands[-1][0] - bands[0][0]) / fp))
                if steps >= 1 and abs((bands[-1][0] - bands[0][0]) / float(steps) - fp) <= 1.0:
                    fp = (bands[-1][0] - bands[0][0]) / float(steps)
            box = [left - _olc(28, k), top - _olc(23, k), right + _olc(4, k), top + int(round(8 * fp)) + _olc(5, k)]
            if any(max(abs(p - q) for p, q in zip(box, f[1])) <= 3 for f in found):
                continue                                               # komşu renk aralığından aynı tablo
            found.append(((len(bands), area), box, pitch))
    found.sort(key=lambda t: t[0], reverse=True)
    out = [bx for _s, bx, _p in found[:5]]
    for _s, bx, p in found[:2]:
        out += [[bx[0], bx[1] - k * p, bx[2], bx[3] - k * p] for k in (1, 2)]
    return out


# ------------------------------------------------------------------ parti paneli
def _party_panel(fr, self_box, k=1.0):
    """(kutu, üyeler arası aralık, bulunan can barı sayısı) ya da None."""
    H, W = fr.shape[:2]
    sub = fr[:int(H * 0.85), :int(W * 0.6)]
    red = detectors.PartyHP.red_mask(sub).astype(np.uint8)
    b, g, r = _i16(sub)
    blue = ((b >= 110) & (b - r >= 80) & (b - g >= 50)).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(red, connectivity=8)
    bars = []
    for i in range(1, n):
        x, y, w, h, area = [int(v) for v in st[i]]
        if not max(3, _olc(4, k)) <= h <= _olc(14, k) + 1 or w < _olc(30, k) or area < 0.6 * w * h:
            continue
        if self_box and core.boxes_overlap([x, y, x + w, y + h], self_box):
            continue                                  # kendi can barın
        bars.append((x, y, w, h))
    best = None
    for x, _y, _w, _h in bars:
        grp = sorted([bb for bb in bars if abs(bb[0] - x) <= max(4, _olc(4, k))], key=lambda t: t[1])
        if len(grp) >= 2:
            d = [grp[i + 1][1] - grp[i][1] for i in range(len(grp) - 1)]
            dd = [v for v in d if _olc(25, k) <= v <= _olc(120, k)]
            if not dd:
                continue
            pitch = min(dd)
            if any(abs(v / float(pitch) - round(v / float(pitch))) * pitch > max(4, _olc(4, k)) for v in d):
                continue
        else:                                         # tek üye: altında aynı yerden başlayan mana barı olmalı
            xb, yb, wb, hb = grp[0]
            below = blue[yb + hb:yb + hb + _olc(12, k), max(0, xb - 2):xb + _olc(40, k)]
            if wb < _olc(60, k) or below.sum() < 30:
                continue
            pitch = _olc(PARTI_ARALIK, k)
        if best is None or len(grp) > best[0]:
            best = (len(grp), grp, pitch)
    if best is None:
        return None
    _n, grp, pitch = best
    if len(grp) >= 2:
        # aralık ilk ve son bardan: komşu farkı barın üst satırına göre 1 px oynar (gerçek karede 50 / 52 / 51) ve en
        # küçüğü alınınca panelin altı 8 px kısa kalıyordu; ölçekli arayüzde aralık zaten kesirlidir
        steps = int(round((grp[-1][1] - grp[0][1]) / float(pitch)))
        if steps >= 1 and abs((grp[-1][1] - grp[0][1]) / float(steps) - pitch) <= 1.5 * max(1.0, k):
            pitch = (grp[-1][1] - grp[0][1]) / float(steps)
    x0 = int(np.median([bb[0] for bb in grp]))
    x1 = max(bb[0] + bb[2] for bb in grp)
    top = grp[0][1] - _olc(32, k)
    return ([x0 - _olc(3, k), top, max(x1, x0 + _olc(106, k)) + _olc(9, k), top + int(round(8 * pitch)) + _olc(31, k)],
            pitch, len(grp))


# ------------------------------------------------------------------ mesaj kutusu (sağ alt, yarı saydam koyu kutu)
# Kutu YARI SAYDAMDIR: zemininin parlaklığı arkasındaki sahneye göre 5 ile 50 arasında değişir (30.11: kayıtlı 590
# olay görüntüsünde ölçüldü). Eski bulucu sabit bir koyuluk eşiğiyle (32) arıyordu: sahne açıkken kutuyu hiç
# bulamıyordu. Değişmeyen şey kutunun kenarlarıdır: kenar boyunca dışarısı içeriden hep belirgin açıktır (kutu sahneyi
# belli bir oranda karartır) ve bu geçiş upuzun düz bir çizgidir; sahnede böyle çizgi olmaz.
LOG_ORAN = 0.25         # kenar: dışarısı içeriden en az bu oranda açık
LOG_FRAC = 0.7          # kenar çizgisi boyunca piksellerin en az bu kadarı o geçişi göstermeli
LOG_GAP = 25            # sol kenar çizgisinde bu kadar satırlık kesinti (sahnenin koyu yeri) çizgiyi bitirmez
LOG_ALT = 77            # kutunun alt kenarı ekranın altından bu kadar yukarıda (ölçek 1.0; 12 günün karelerinde 1003)


def _steps(s):
    """s: (n, m) parlaklık. Her n için: önceki 3 sıranın ortalaması sonraki 3 sıranınkinden belirgin açık olan m
    oranı (açıktan koyuya geçiş: kutunun sol / üst kenarı). 'Belirgin': fark >= max(4, LOG_ORAN x önceki)."""
    s = s.astype(np.float32)
    n = s.shape[0]
    a = np.zeros(n, np.float32)
    if n < 9:
        return a
    c = np.cumsum(np.vstack([np.zeros((1, s.shape[1]), np.float32), s]), axis=0)
    before = (c[3:n - 4] - c[0:n - 7]) / 3.0
    after = (c[8:n + 1] - c[5:n - 2]) / 3.0
    a[3:n - 4] = ((before - after) >= np.maximum(4.0, LOG_ORAN * before)).mean(axis=1)
    return a


def _log_box(fr, k=1.0):
    """Sağ alta yaslı mesaj kutusu. Önce SOL kenar çizgisi (kutunun alt yarısındaki satırlarda en belirgin düz
    geçiş), sonra o çizginin başladığı / bittiği yer (kutunun üstü / altı); üst kenar yatay çizgiyle doğrulanır.
    Doğrulanamazsa None (yanlış kutu yerine eski kutu kalır)."""
    H, W = fr.shape[:2]
    g = fr.max(axis=2).astype(np.float32)
    sb = _olc(45, k)                                   # sağdaki kaydırma çubuğu kenar aramasına girmez
    r1 = H - _olc(110, k)
    r0 = r1 - 190
    if r0 < 10 or W - sb < 400:
        return None
    ls = _steps(g[r0:r1, :W - sb].T)
    xs = [v for v in range(W - _olc(190, k), int(W * 0.45), -1) if ls[v] >= LOG_FRAC]
    if not xs:
        return None
    top_sc = max(float(ls[v]) for v in xs)            # en belirgin çizgi; eşitlikte sağdaki (kutunun kendi kenarı)
    x = next(v for v in xs if ls[v] >= top_sc - 0.05)
    lo = x
    while lo - 1 >= 5 and ls[lo - 1] >= LOG_FRAC:
        lo -= 1
    xe = max(range(lo + 1, x + 5), key=lambda v: float((g[r0:r1, v - 1] - g[r0:r1, v + 1]).mean()))
    # sol kenar çizgisi satır satır: çizginin sürdüğü aralık kutunun dikey boyudur
    out = g[:, xe - 4:xe - 1].mean(axis=1)
    inn = g[:, xe + 1:xe + 4].mean(axis=1)
    e = (out - inn) >= np.maximum(4.0, LOG_ORAN * out)
    E = cv2.blur(e.astype(np.float32).reshape(-1, 1), (1, 15)).ravel()

    def walk(step):
        y, last, gap = (r0 + r1) // 2, (r0 + r1) // 2, 0
        while 0 <= y < H:
            if E[y] >= 0.5:
                last, gap = y, 0
            else:
                gap += 1
                if gap > LOG_GAP:
                    break
            y += step
        return last

    ta, ba = walk(-1), walk(1)
    top = next((y for y in range(max(0, ta - 9), min(H - 4, ta + 9)) if e[y:y + 4].all()), ta)
    bot = next((y for y in range(min(H - 1, ba + 9), max(3, ba - 9), -1) if e[y - 3:y + 1].all()), ba)
    # alt kenar: kutu ekranın altına sabit uzaklıkta durur (yalnız üstten / soldan büyür): çizgi oraya kadar
    # sürüyorsa (ya da sahnedeki bir desen yüzünden daha aşağı sürmüş görünüyorsa) alt kenar o bilinen yerdir;
    # çizgi başka yerde bitiyorsa kutu orada değildir (bulunamadı).
    prior = H - _olc(LOG_ALT, k)
    if abs(bot - prior) > _olc(12, k) and not (
            bot > prior and E[max(0, prior - _olc(60, k)):prior - _olc(10, k)].mean() >= 0.5):
        return None
    bot = prior
    # üst kenar: çizginin başladığı yerin yakınındaki en güçlü yatay geçiş (kutunun bütün genişliğinde)
    c0, c1 = xe + _olc(8, k), W - sb
    if c1 - c0 < 100:
        return None
    hs = _steps(g[:, c0:c1])
    cand = [(float(hs[y]), y) for y in range(max(4, top - _olc(40, k)), min(H - 5, top + _olc(60, k))) if hs[y] >= LOG_FRAC]
    if not cand:
        return None
    best = max(sc for sc, _y in cand)
    y = min((yy for sc, yy in cand if sc >= best - 0.05), key=lambda yy: abs(yy - top))
    ye = max(range(max(1, y - 3), min(H - 1, y + 4)), key=lambda v: float((g[v - 1, c0:c1] - g[v + 1, c0:c1]).mean()))
    if bot - ye < _olc(100, k):
        return None
    # bölge: sol kenarın içinde yazıdan önceki boş şerit, ilk satırın üstü, son satırın altı (elle çizilenle aynı pay)
    return [xe + _olc(8, k), ye - _olc(2, k), W - 2, bot + _olc(3, k)]


# ------------------------------------------------------------------ yakındakiler + sohbet (sol alt pencere)
def _nearby(fr, k=1.0):
    """'Location' listesindeki 20 px aralıklı renkli noktalar: (nokta_sol_x, en_alttaki_nokta_merkezi) ya da None."""
    H, W = fr.shape[:2]
    ax1, ay0 = int(W * 0.35), int(H * 0.4)
    sub = fr[ay0:, :ax1].astype(np.int16)
    mx, mn = sub.max(axis=2), sub.min(axis=2)
    m = ((mx >= 110) & (mx - mn >= 60)).astype(np.uint8)
    n, _l, st, cen = cv2.connectedComponentsWithStats(m, connectivity=8)
    dots = [(int(st[i][0]), float(st[i][1] + st[i][3] / 2.0), int(st[i][2]), int(st[i][3])) for i in range(1, n)
            if max(4, _olc(5, k)) <= st[i][3] <= _olc(14, k) + 1 and max(3, _olc(4, k)) <= st[i][2] <= _olc(40, k)]
    best = None
    for xl, _cy, _w, _h in dots:
        col = sorted((d for d in dots if abs(d[0] - xl) <= 2), key=lambda d: d[1])
        # en uzun 20 px zinciri; zincirdeki noktalar aynı boyda (listenin altındaki sayfa çubuğunun sarı oku nokta değil)
        for s in col:
            chain, cur = [s], s
            while True:
                nxt = [d for d in col if _olc(17, k) <= d[1] - cur[1] <= _olc(23, k) + 1 * (k != 1.0)
                       and abs(d[3] - s[3]) <= 1 and abs(d[2] - s[2]) <= 2]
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
def _inventory(fr, cols, rows, k=1.0):
    """([ızgara kutusu adayları, çizgi kanıtı en güçlü olan önce], ölçülen slot aralığı) ya da None."""
    H, W = fr.shape[:2]
    ax0 = int(W * 0.45)
    sub = fr[:, ax0:]
    g = sub.max(axis=2)
    dark = (g <= 22).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(dark, connectivity=4)
    cells = [(int(x), int(y), int(w), int(h)) for x, y, w, h, a in st[1:]
             if _olc(30, k) <= w <= _olc(70, k) and _olc(30, k) <= h <= _olc(70, k) and abs(w - h) <= max(8, _olc(8, k))
             and a >= 0.6 * w * h]
    if len(cells) < 2:
        return None
    # ızgara aralığı: aynı satırdaki komşu boş slotların sol kenar farkı
    diffs = []
    for x, y, w, h in cells:
        for x2, y2, _w2, _h2 in cells:
            if abs(y2 - y) <= 4 and _olc(30, k) <= x2 - x <= _olc(75, k):
                diffs.append(x2 - x)
            if abs(x2 - x) <= 4 and _olc(30, k) <= y2 - y <= _olc(75, k):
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
    # aralık kümenin iki ucundan yeniden ölçülür (komşu farkı tam sayıdır; ölçekli arayüzde 61,25 gibi kesirli aralık
    # 7 sütunda 2 px kayar). Ölçek 1.0'da uçlar tam 49'un katıdır: aralık değişmez.
    span = [(max(c[0] for c in grp) - xr) / float(cmax)] if cmax else []
    span += [(max(c[1] for c in grp) - yr) / float(rmax)] if rmax else []
    if span and abs(np.mean(span) - p) <= 1.5:
        p = float(np.mean(span))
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

    cands = []
    for c0 in range(cmax - cols + 1, 1):
        for r0 in range(rmax - rows + 1, 1):
            gx0 = xr + c0 * p - gap / 2.0
            gy0 = yr + r0 * p - gap / 2.0
            s = sum(line(gx0 + i * p, gy0, True, int(rows * p)) for i in range(cols + 1))
            s += sum(line(gx0, gy0 + i * p, False, int(cols * p)) for i in range(rows + 1))
            cands.append((s, gx0, gy0))
    if not cands:
        return None
    cands.sort(key=lambda t: -t[0])                   # (kararlı sıralama: eşitlikte ilk denenen)
    return [[int(round(ax0 + gx0)), int(round(gy0)), int(round(ax0 + gx0 + cols * p)), int(round(gy0 + rows * p))]
            for _sc, gx0, gy0 in cands[:3]], p


# ------------------------------------------------------------------ doğrulama
def _check(key, crop, cfg, k=1.0):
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
        s = detectors.PartyHP(k).analyze(crop)
        return bool(s), "%d can barı" % len(s)
    if key == "nearby":
        names = detectors.NearbyReader(k).read(crop)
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
        # mesaj kutusu en önemli bölge: içinde yazı satırı görülmeyen kutu kabul edilmez (eski kutu yerinde kalır)
        return (n >= 3 or key != "log"), "%d satır" % n
    return True, ""


NEDEN = {
    "hud": "sol üstteki can / mana barları bulunamadı",
    "self_hp": "sol üstteki can / mana barları bulunamadı",
    "pos": "sol üstteki can / mana barları bulunamadı",
    "board": "Party War Board görünmüyor (partide değilsen ya da tablo kapalıysa)",
    "party_hp": "parti panelinde can barı görünmüyor",
    "log": "sağ alttaki mesaj kutusu bulunamadı (kenar çizgisi seçilemedi: sahne çok koyu ya da kutunun üstü kapalı)",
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
            res = _safe(_check, key, crop, cfg, k)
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

    # ---- arayüz ölçeği: barlardan kaba, envanter slot aralığından (yoksa parti üye aralığından) ince
    global son_olcek
    bars = _safe(_bars, frame)
    k = 1.0
    if bars and 0.7 <= bars[3] <= 1.9:
        k = bars[3]
        if abs(k - 1.0) <= 0.06:
            k = 1.0
    cols, rows = int(cfg.get("inv_cols", 7)), int(cfg.get("inv_rows", 4))
    inv = _safe(_inventory, frame, cols, rows, k)
    if inv is None and k != 1.0:
        inv = _safe(_inventory, frame, cols, rows, 1.0)
    rough_self = [bars[0] - _olc(3, k), bars[1] - _olc(3, k), bars[0] + _olc(198, k), bars[2] + _olc(7, k)] if bars else None
    pp = _safe(_party_panel, frame, rough_self, k)
    fine = None
    if inv:
        fine = inv[1] / INV_ARALIK
    elif pp and pp[2] >= 2:
        fine = pp[1] / PARTI_ARALIK
    if fine is not None and 0.7 <= fine <= 1.9 and (not bars or abs(fine - k) <= 0.15):
        k_new = 1.0 if abs(fine - 1.0) <= 0.035 else fine           # ince ölçü varsa hep o (barlardaki pay ~%4)
        if k_new != k:
            k = k_new
            pp = _safe(_party_panel, frame, rough_self, k)          # eşikler yeni ölçekle
    son_olcek = round(k, 3)

    self_box = None
    if bars:
        L, rt, bb = bars[:3]
        self_box = [L - _olc(3, k), rt - _olc(3, k), L + _olc(198, k), bb + _olc(7, k)]
        put("self_hp", [self_box, [L - _olc(3, k), rt - _olc(5, k), L + _olc(206, k), bb + _olc(9, k)]])
        put("hud", [[L - _olc(17, k), rt - _olc(33, k), L + _olc(216, k), rt - 1],
                    [L - _olc(20, k), rt - _olc(40, k), L + _olc(236, k), rt - 1]])
        put("pos", shifted([L + _olc(12, k), bb + _olc(8, k), L + _olc(183, k), bb + _olc(29, k)])
            + [[L, bb + _olc(4, k), L + _olc(220, k), bb + _olc(34, k)]])
    put("board", _safe(_board_cands, frame, self_box, k) or [])
    if pp:
        put("party_hp", [pp[0]])
    lb = _safe(_log_box, frame, k)
    if lb:
        put("log", [lb])
    nb = _safe(_nearby, frame, k)
    if nb:
        dx, cy = nb
        near = [dx - _olc(3, k), int(cy) - _olc(125, k), dx + _olc(160, k), int(cy) + _olc(16, k)]
        if put("nearby", [near, [dx - _olc(3, k), int(cy) - _olc(125, k), dx + _olc(140, k), int(cy) + _olc(16, k)]]):
            put("chat", [[near[2], near[1] + _olc(3, k), near[2] + _olc(383, k), near[3] + _olc(23, k)]])
    if inv:
        # Izgaranın yeri çizgi kanıtıyla seçilir; envanter neredeyse doluyken (boş slot az) bir sıra / sütun kayabilir
        # ve okuyucu kaymış ızgarayı da 'envanter' sayar. Altın satırı ızgaranın hemen üstünde sabit bir yerdedir:
        # altını okunan ilk aday doğru ızgaradır. Hiçbirinde okunamazsa en güçlü aday kalır (eski davranış).
        empty = {kk: dict(out[kk]) for kk in ("inventory", "gold", "weight")}
        first = None
        for bx in inv[0]:
            for kk in empty:
                out[kk] = dict(empty[kk])
            if not put("inventory", [bx]):
                continue
            gx, gy = out["inventory"]["box"][:2]
            got = put("gold", shifted([gx + _olc(45, k), gy - _olc(42, k), gx + _olc(181, k), gy - _olc(21, k)]))
            if first is None:
                first = {kk: dict(out[kk]) for kk in empty}
            if got:
                first = None
                put("weight", shifted([gx + _olc(6, k), gy - _olc(63, k), gx + _olc(177, k), gy - _olc(42, k)]))
                break
        if first is not None:                         # altın hiçbir adayda okunamadı: en güçlü aday
            for kk in empty:
                out[kk] = first[kk]
            gx, gy = out["inventory"]["box"][:2]
            put("weight", shifted([gx + _olc(6, k), gy - _olc(63, k), gx + _olc(177, k), gy - _olc(42, k)]))
    out["alert"] = {"box": [int(W * 0.31), int(H * 0.333), int(W * 0.6875), int(H * 0.643)], "bulundu": True,
                    "not": "ekranın ortası"}
    return out


# 4.8: Başlat'ta denenen bölgeler (açan ayar): okunamayan bölge otomatik bulunup düzeltilir. Mesaj / sohbet kutusu
# burada yok: onların kayması okuma döngüsünde zaten izlenir (satır başı kesik uyarısı, sol kenar düzeltmesi).
KONTROL = (("hud", None), ("board", None), ("self_hp", "self_enabled"), ("pos", None), ("gold", "gold_enabled"),
           ("weight", "weight_enabled"), ("inventory", "inv_enabled"), ("nearby", "stranger_enabled"),
           ("party_hp", "party_panel"))


def kontrol(frame, cfg):
    """Takip başında: açık özelliklerin bölgeleri okunuyor mu; okunamayanlar için otomatik bulunan, okuyucunun
    doğruladığı kutu. Dönüş: {anahtar: (eski kutu, yeni kutu, okunan)} — boşsa sorun yok ya da bulunamadı (ör. envanter
    kapalı: ikisi de okunamaz, dokunulmaz)."""
    regs = cfg.get("regions") or {}
    bad = []
    try:
        sc = float(cfg.get("ui_scale") or 1.0)          # kayıtlı arayüz ölçeği (yakındakiler okuyucusu için)
    except (TypeError, ValueError):
        sc = 1.0
    for k, opt in KONTROL:
        if opt and not cfg.get(opt, True):
            continue
        crop, b = _crop(frame, regs.get(k)) if core._valid_box(regs.get(k)) else (None, None)
        r = _safe(_check, k, crop, cfg, sc) if crop is not None else None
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


__all__ = ["bul", "uygula", "kontrol", "NEDEN", "son_olcek"]
