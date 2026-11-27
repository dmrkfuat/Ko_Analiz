# -*- coding: utf-8 -*-
"""Takip parçalarının ortak sabit ve yardımcıları."""
import numpy as np


MAIN = ("m", "")       # kendi karakterin (adı henüz bilinmiyorsa)


def trend_eta(hist, now, target, rising, window=3600, min_span=600):
    """4.3: hist [(zaman, değer)] -> (saatlik hız, hedefe kalan sn) | None.
    Son 'window' sn içindeki noktalara doğru uydurulur (tek okuma hatası sonucu bozmaz). rising: değer artıyor mu
    (envanter, ağırlık) yoksa azalıyor mu (pot). En az 'min_span' sn veri ve o yönde bir değişim gerekir."""
    pts = [(t, v) for t, v in hist if now - t <= window]
    if len(pts) < 3 or pts[-1][0] - pts[0][0] < min_span:
        return None
    t = np.array([p[0] for p in pts], np.float64)
    v = np.array([p[1] for p in pts], np.float64)
    slope = float(np.polyfit(t - t[0], v, 1)[0])         # birim / sn
    rate = slope if rising else -slope
    if rate <= 1e-6:
        return None
    remain = (target - v[-1]) if rising else (v[-1] - target)
    return rate * 3600.0, max(0.0, remain / rate)
