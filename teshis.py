# -*- coding: utf-8 -*-
"""KO Takip teshis: ekrani bir kez yakalar, her bolgeyi OCR'lar, sonuclari ve kesit resimlerini kaydeder."""
import os, sys, time, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass
import numpy as np, cv2, mss
import core

out = os.path.join(HERE, "teshis"); os.makedirs(out, exist_ok=True)
L = []
def p(*a):
    s = " ".join(str(x) for x in a); print(s); L.append(s)

p("Tesseract yolu:", getattr(core.pytesseract.pytesseract, "tesseract_cmd", None) if core.pytesseract else "pytesseract YOK")
p("Tesseract kurulu mu:", shutil.which("tesseract") or os.path.exists(r"C:\Program Files\Tesseract-OCR\tesseract.exe"))
try:
    p("Surum:", core.pytesseract.get_tesseract_version())
except Exception as e:
    p("TESSERACT CALISMIYOR:", repr(e))

cfg = core.load_config(os.path.join(HERE, "ko_takip.json"))
with mss.mss() as s:
    mon = s.monitors[1]
    frame = np.array(s.grab(mon))[:, :, :3]
p("Ekran:", frame.shape[1], "x", frame.shape[0], "(beklenen 1920x1080)")
full = frame.copy()
for k, (x0, y0, x1, y1) in cfg["regions"].items():
    p("\n== %s  bolge=%s" % (k, [x0, y0, x1, y1]))
    crop = np.ascontiguousarray(frame[y0:y1, x0:x1])
    cv2.rectangle(full, (x0, y0), (x1, y1), (0, 255, 0), 2)
    cv2.imwrite(os.path.join(out, k + ".png"), crop)
    t0 = time.time()
    if k == "log":
        mask = core.text_mask(crop); rows = core.segment_rows(mask)
        nb = 0
        for a, b in rows:
            if core.row_is_blue(crop[a:b], mask[a:b]):
                nb += 1
                txt = core.ocr_text(core.prep_for_ocr(crop[max(0, a-2):b+2], 4), 7, core.WHITELIST).strip()
                p("  mavi satir:", repr(txt), "->", core.parse_line(txt))
        p("  toplam satir:", len(rows), " mavi:", nb)
    else:
        txt = core.ocr_text(core.prep_for_ocr(crop, 3 if k == "board" else 2), 6).strip()
        p("  OCR:", repr(txt[:300]))
    p("  sure: %.2f sn" % (time.time() - t0))
cv2.imwrite(os.path.join(out, "ekran_bolgeler.png"), full)
open(os.path.join(out, "teshis.txt"), "w", encoding="utf-8").write("\n".join(L))
p("\nTamam. 'teshis' klasorundeki teshis.txt ve png dosyalarini bana gonder.")
