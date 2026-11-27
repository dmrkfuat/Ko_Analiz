# -*- coding: utf-8 -*-
"""KO Takip arayüzü. Ana pencere (App) bölümlerden kurulur: her dosya bir sekmeyi ya da bir işi (oturum,
Telegram, güncelleme ...) taşıyan bir karışım (mixin) sınıfıdır. Bütün bölümler aynı App nesnesini paylaşır
(self.cfg, self.worker, self.tg ...); metot adları bölünmeden önceki tek dosyadakiyle aynıdır."""
