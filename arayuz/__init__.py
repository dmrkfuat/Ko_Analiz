# -*- coding: utf-8 -*-
"""KO Takip arayüzü. Ana pencere (App) bölümlerden kurulur: her dosya bir sekmeyi ya da bir işi (oturum,
Telegram, güncelleme ...) taşıyan bir karışım (mixin) sınıfıdır. Bütün bölümler aynı App nesnesini paylaşır
(self.cfg, self.worker, self.tg ...); metot adları bölünmeden önceki tek dosyadakiyle aynıdır."""
import tkinter as tk

from arayuz import (ortak, cerceve, sekme_ana, sekme_droplar, sekme_esyalar, sekme_gecmis, sekme_analiz, sekme_ayarlar,
                    oturum, telegram, pazar, guncelleme, mini_tepsi, web)
from arayuz.cerceve import Cerceve
from arayuz.sekme_ana import AnaEkranSekmesi
from arayuz.sekme_droplar import DroplarSekmesi
from arayuz.sekme_esyalar import EsyalarSekmesi
from arayuz.sekme_gecmis import GecmisSekmesi
from arayuz.sekme_analiz import AnalizSekmesi
from arayuz.sekme_ayarlar import AyarlarSekmesi
from arayuz.oturum import OturumBolumu
from arayuz.telegram import TelegramBolumu
from arayuz.pazar import PazarBolumu
from arayuz.guncelleme import GuncellemeBolumu
from arayuz.mini_tepsi import MiniTepsiBolumu
from arayuz.web import WebBolumu

# ko_takip.X = ... değişikliklerinin de yazıldığı modüller (bkz. ko_takip._EskiAdlar)
MODULLER = [ortak, cerceve, sekme_ana, sekme_droplar, sekme_esyalar, sekme_gecmis, sekme_analiz, sekme_ayarlar, oturum,
            telegram, pazar, guncelleme, mini_tepsi, web]


class App(Cerceve, AnaEkranSekmesi, DroplarSekmesi, EsyalarSekmesi, GecmisSekmesi, AnalizSekmesi, AyarlarSekmesi,
          OturumBolumu, TelegramBolumu, PazarBolumu, GuncellemeBolumu, MiniTepsiBolumu, WebBolumu, tk.Tk):
    """KO Takip ana penceresi. Bölümlerde aynı adlı metot yoktur; sıra yalnız okunurluk içindir."""
