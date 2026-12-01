# -*- coding: utf-8 -*-
"""KO Takip - çekirdek: ekran okuma, algılama, drop sayacı, rapor.
Sadece ekran görüntüsüne bakar; oyuna müdahale etmez, oyun belleğine dokunmaz.

Bölümler (core bunların bütün adlarını verir: core.VERSION, core.parse_line, core.build_report ...):
  ayar.py     sürüm, uygulama klasörü, varsayılan ayarlar ve ayar dosyası, güncelleme yardımcıları
  ocr.py      Tesseract, tek / toplu OCR, mesaj kutusu satırlarını ayırma
  isimler.py  ad karşılaştırma: NameBook (oyuncu adları), ItemBook (eşya adları)
  cozumle.py  okunan metni çözme: mesaj satırı, parti tablosu, altın, kesirler, konum, slot
  rapor.py    biçim (coin, sayı, süre) ve oturum raporu (txt / html / csv)
core.X = ... değişikliği (testler okuyucuları böyle değiştirir, ör. core.read_board) X'in tanımlı olduğu bölüme de
yazılır (bkz. uyum.py)."""
import uyum
import ayar, ocr, isimler, cozumle, rapor
from ayar import *
from ocr import *
from isimler import *
from cozumle import *
from rapor import *
# bölüm içi (alt çizgili) adlar da core.X olarak kullanılır (ör. core._hms, core._clean_name)
from ayar import _valid_box
from ocr import _ocr_key, _tess_batch, _OCR_CACHE, _OCR_CACHE_MAX, _OCR_LOCK
from isimler import _ds, _ratio, _NAME_FIX, _nk, _clean_name, same_item, item_costs
from cozumle import _DIGIT_FIX, _FRAC_RE, _num, _agree
from rapor import _duration, _hms, _event_summary, _notes

uyum.eski_adlari_yansit(__name__, [ayar, ocr, isimler, cozumle, rapor])
