# -*- coding: utf-8 -*-
"""OCR: Tesseract'in bulunması (exe'ye gömülü olan önce), tek / toplu okuma ve önbellek, mesaj kutusu satırlarını
ayırma ve yeni satırları hizalama."""
import os, datetime, collections, threading, hashlib

import numpy as np
import cv2

from ayar import APP_DIR, RES_DIR

try:
    import pytesseract
    _exe = "tesseract.exe" if os.name == "nt" else "tesseract"
    for _p in (os.path.join(RES_DIR, "tesseract", _exe),          # exe'ye gömülü Tesseract
               os.path.join(APP_DIR, "tesseract", _exe),
               r"C:\Program Files\Tesseract-OCR\tesseract.exe",
               r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
               os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe")):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            _td = os.path.join(os.path.dirname(_p), "tessdata")
            if os.path.isdir(_td) and os.path.dirname(_p).startswith((RES_DIR, APP_DIR)):
                os.environ["TESSDATA_PREFIX"] = _td        # gömülü Tesseract kendi dil dosyasını bulsun
            break
except ImportError:  # pragma: no cover
    pytesseract = None


# ------------------------------------------------------- görüntü işleme
def prep_for_ocr(bgr, scale=3):
    """Renkli (mavi/kırmızı/sarı/beyaz) yazıları tek tip, açık zemin üzerinde koyu OCR girdisine çevirir."""
    mx = bgr.max(axis=2)
    big = cv2.resize(mx, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    bg = cv2.GaussianBlur(big, (0, 0), 25)
    d = cv2.subtract(big, bg)
    d = cv2.normalize(d, None, 0, 255, cv2.NORM_MINMAX)
    return 255 - d


LAST_ERR = [""]


def tesseract_version():
    if pytesseract is None:
        return None
    try:
        return str(pytesseract.get_tesseract_version())
    except Exception:
        return None


def ocr_text(img, psm=6, whitelist=None):
    """Tesseract ile okur.
    NOT: Karakter listesi (whitelist) bilerek kullanılmıyor. Windows'ta pytesseract tırnaklı
    parametreyi bölüyor; boşluksuz liste de Tesseract'ın kelime aralarındaki boşlukları silmesine
    yol açıyordu ('Pickedup518Coins'). Listesiz okuma aynı doğrulukta ve boşlukları koruyor."""
    if pytesseract is None or img is None or img.size == 0:
        return ""
    # 4.8 hız: her okuma ayrı bir tesseract işlemi başlatır (80-250 ms). Altın, ağırlık, konum, can gibi alanlar
    # çoğu zaman kare kare aynı kalır: piksel piksel aynı girdi için önceki sonuç kullanılır (sonuç değişmez).
    key = (psm, img.shape, hashlib.blake2b(np.ascontiguousarray(img).tobytes(), digest_size=16).digest())
    with _OCR_LOCK:
        hit = _OCR_CACHE.get(key)
        if hit is not None:
            _OCR_CACHE.move_to_end(key)
            OCR_STATS["onbellek"] += 1
            return hit
    try:
        txt = pytesseract.image_to_string(img, config="--psm %d" % psm, timeout=8)
    except Exception as e:
        LAST_ERR[0] = "%s %s" % (datetime.datetime.now().strftime("%H:%M"), repr(e)[:70])
        return ""
    with _OCR_LOCK:
        OCR_STATS["tesseract"] += 1
        _OCR_CACHE[key] = txt
        while len(_OCR_CACHE) > _OCR_CACHE_MAX:
            _OCR_CACHE.popitem(last=False)
    return txt


def _ocr_key(img, psm):
    return (psm, img.shape, hashlib.blake2b(np.ascontiguousarray(img).tobytes(), digest_size=16).digest())


def _tess_batch(imgs, psm):
    """4.8 hız: birden çok görüntüyü TEK tesseract işleminde okur (görüntü listesi dosyasıyla). Her görüntünün metni
    ayrı döner; tesseract sayfaları '\\f' ile ayırır. Biçim pytesseract.image_to_string ile aynı tutulur."""
    import subprocess, tempfile, shutil
    d = tempfile.mkdtemp(prefix="kotess_")
    try:
        paths = []
        for n, img in enumerate(imgs):
            p = os.path.join(d, "%d.png" % n)
            if not cv2.imwrite(p, img):
                return None
            paths.append(p)
        lst = os.path.join(d, "liste.txt")
        with open(lst, "w", encoding="utf-8") as f:
            f.write("\n".join(paths) + "\n")
        r = subprocess.run([pytesseract.pytesseract.tesseract_cmd, lst, "stdout", "--psm", str(psm)],
                           capture_output=True, timeout=12, creationflags=0x08000000 if os.name == "nt" else 0)
        if r.returncode != 0:
            return None
        parts = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").split("\f")
        if parts and not parts[-1].strip():
            parts = parts[:-1]
        return parts
    finally:
        shutil.rmtree(d, ignore_errors=True)


def ocr_many(imgs, psm=6):
    """4.8 hız: aynı psm'li birkaç görüntü (ör. altının 3x ve 4x ölçeği) tek tesseract işleminde okunur: her açılış
    ~75 ms sürüyor. Önbellekte olanlar hiç okunmaz. Bir şey ters giderse görüntüler tek tek okunur (sonuç aynı)."""
    out, todo = [None] * len(imgs), []
    for i, img in enumerate(imgs):
        if pytesseract is None or img is None or img.size == 0:
            out[i] = ""
            continue
        key = _ocr_key(img, psm)
        with _OCR_LOCK:
            hit = _OCR_CACHE.get(key)
            if hit is not None:
                _OCR_CACHE.move_to_end(key)
                OCR_STATS["onbellek"] += 1
                out[i] = hit
                continue
        todo.append((i, key, img))
    texts = None
    if len(todo) >= 2:
        try:
            texts = _tess_batch([img for _i, _k, img in todo], psm)
        except Exception as e:
            LAST_ERR[0] = "%s %s" % (datetime.datetime.now().strftime("%H:%M"), repr(e)[:70])
            texts = None
    if texts is not None and len(texts) == len(todo):
        with _OCR_LOCK:
            OCR_STATS["tesseract"] += 1
            OCR_STATS["toplu_goruntu"] += len(todo)
            for (i, key, _img), t in zip(todo, texts):
                out[i] = t
                _OCR_CACHE[key] = t
            while len(_OCR_CACHE) > _OCR_CACHE_MAX:
                _OCR_CACHE.popitem(last=False)
    else:
        for i, _key, img in todo:
            out[i] = ocr_text(img, psm)
    return out


_OCR_CACHE = collections.OrderedDict()      # 4.8: (psm, boyut, görüntü özeti) -> metin


_OCR_CACHE_MAX = 600


_OCR_LOCK = threading.Lock()


OCR_STATS = collections.Counter()           # 4.8: {'tesseract': n, 'onbellek': n} (teşhis / durum.json)


def text_mask(bgr):
    """Yazı piksellerini yerel kontrasta göre bulur."""
    mx = bgr.max(axis=2)
    bg = cv2.GaussianBlur(mx, (0, 0), 6)
    # 4.0.1: eşik 110 -> 70. KO'nun mavi (coin/drop) ve kırmızı satırları koyu zeminde ~100-130 parlaklıkta;
    # eski eşikte bu satırlar karede kare görünüp kayboluyor, satır sırası kayıyor ve eski satırlar yeniden sayılıyordu.
    return (mx.astype(np.int16) - bg.astype(np.int16) > 32) & (mx > 70)


def split_rows(rows, pitch):
    """Birbirine değen satırları bilinen satır aralığına göre böler.
    4.1.1: KO'da satırlar arası boşluk ~4 px; 'p', 'g', 'y' kuyrukları alttaki satıra değince iki satır tek
    blok görünüyordu. Ortanca yüksekliğe göre bölme, blokların çoğu birleşik olunca ortancanın kendisi
    iki satır boyuna çıktığı için çalışmıyordu ('Picked up X' + '<ad> got X' tek satır OCR'lanıp drop kayboluyordu)."""
    out = []
    for a, b in rows:
        n = max(1, int(round((b - a) / float(pitch))))
        for k in range(n):
            s = a + int(round(k * pitch))
            e = b if k == n - 1 else a + int(round((k + 1) * pitch))
            out.append((s, e))
    return out


def segment_rows(mask, min_h=6, gap=2, split=True):
    prof = mask.sum(axis=1)
    on = prof >= 2
    rows, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            rows.append([start, i])
            start = None
    if start is not None:
        rows.append([start, len(on)])
    merged = []
    for r in rows:
        if merged and r[0] - merged[-1][1] <= gap:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    merged = [(a, b) for a, b in merged if b - a >= min_h]
    if not merged or not split:
        return merged
    hs = sorted(b - a for a, b in merged)
    med = hs[len(hs) // 2]
    out = []
    for a, b in merged:           # birleşmiş (dokunan) satırları böl
        h = b - a
        n = max(1, int(round(h / float(med)))) if h > 1.6 * med else 1
        for k in range(n):
            out.append((a + int(round(k * h / float(n))), a + int(round((k + 1) * h / float(n)))))
    return out


def row_sig(mask_row):
    a = cv2.resize(mask_row.astype(np.uint8) * 255, (128, 12), interpolation=cv2.INTER_AREA)
    return a.astype(np.float32)


def sig_dist(a, b):
    d = np.sort(np.abs(a - b).reshape(12, 16, 8).mean(axis=(0, 2)))
    return float(d[:12].mean())        # en kötü 4 blok (kaydırma çubuğu, parlak leke) sayılmaz


def row_is_blue(bgr_row, mask_row):
    px = bgr_row[mask_row]
    if len(px) < 8:
        return False
    lum = px.astype(np.int32).sum(axis=1)
    top = px[lum >= np.percentile(lum, 60)].astype(np.float32)
    b, g, r = top.mean(axis=0)
    return b > r + 20 and b > g + 20


def align_new_rows(prev, cur, tol=22.0, min_ratio=0.85, pb=None, cb=None):
    """Log yukarı kayar. Önceki ve şimdiki satır imzalarından YENİ satırların
    başlangıç indeksini bulur. Renk (mavi/değil) de eşleşmeli; en iyi eşleşme seçilir.
    Hizalanamazsa None döner."""
    n, m = len(prev), len(cur)
    if n == 0:
        return None
    best, bests = None, 0.0
    for sft in range(0, n + 1):
        ov = n - sft
        if ov <= 0 or m < ov:
            continue
        if ov < min(4, n):
            break
        ok = 0
        for i in range(ov):
            if pb is not None and pb[sft + i] != cb[i]:
                continue
            if sig_dist(prev[sft + i], cur[i]) <= tol:
                ok += 1
        r = ok / float(ov)
        if r >= min_ratio and r > bests + 1e-9:
            best, bests = n - sft, r
    return best
