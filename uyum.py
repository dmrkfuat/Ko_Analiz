# -*- coding: utf-8 -*-
"""Bölünen modüllerin eski adları için uyumluluk.

ko_takip.py ve tracker.py bölünmeden önce tek dosyaydı; testler ve eski betikler yolları / yardımcıları
'ko_takip.HISTORY_PATH = ...', 'tracker.time = sahte_saat' gibi değiştirir. eski_adlari_yansit() böyle bir
değişikliği, eskiden o dosyada olan kodun taşındığı alt modüllerde aynı adı taşıyan değişkene de yazar; böylece
bölünmeden önceki gibi bütün kod aynı değeri görür. Program çalışırken kimse bu adları değiştirmez."""
import sys, types


def eski_adlari_yansit(modul_adi, alt_moduller):
    """sys.modules[modul_adi].X = değer atamasını alt_moduller'de X'i tanımlı olanlara da uygular."""
    alt = list(alt_moduller)

    class EskiAdlar(types.ModuleType):
        def __setattr__(self, name, value):
            super().__setattr__(name, value)
            for m in alt:
                if name in vars(m):
                    setattr(m, name, value)

    sys.modules[modul_adi].__class__ = EskiAdlar
