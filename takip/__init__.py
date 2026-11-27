# -*- coding: utf-8 -*-
"""Takipçinin (tracker.Tracker) parçaları. Her dosya bir işi taşıyan karışım (mixin) sınıfıdır; hepsi aynı Tracker
nesnesinin alanlarını paylaşır (alanların tam listesi tracker.Tracker.reset'te). Okuma döngüsü (okuma.Worker)
process_* metotlarını çağırır, arayüz snapshot() ile okur; ikisi de self.lock altında.
  satirlar  mesaj kutusu / sohbet satırları: coin, drop, mob sayımı, Genie, ölüm / kopma kutusu
  parti     parti tablosu, parti can barları, üye coin payı, ad birleştirme
  slot      konum, slot (spot) bölümleri, yakındaki oyuncular, KS
  tur       envanter, satış ve tur (town arası) takibi
  pot       pot, kendi can / mana, ağırlık, pot masrafı
  devam     takibe devam: durumu dışa yazma / geri yükleme (devam.json), geçmiş kaydından devam
  durum     snapshot (arayüz, Telegram, rapor), durum.json"""
