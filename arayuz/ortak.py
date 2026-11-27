# -*- coding: utf-8 -*-
"""Arayüz bölümlerinin ortak sabitleri (renkler, bölge açıklamaları, olay renkleri) ve küçük yardımcılar."""
import core
import ui

REGION_HELP = {
    "log": "Sistem/loot mesajları kutusu (sağ alttaki yazı kutusu)",
    "board": "Party War Board'daki oyuncu satırları (başlık hariç)",
    "alert": "Ekran ortası (Disconnect / ölüm kutusunun çıkacağı alan)",
    "hud": "Sol üstteki karakter adı satırı (Lv70 Ad)",
    "chat": "Sohbet kutusunun yazı alanı (soldaki isim listesi hariç) — Genie mesajları",
    "party_hp": "Sağdaki parti paneli: can barları + adlar (8 kişiye yetecek kadar uzun çiz)",
    "inventory": "Envanter penceresindeki ana slot ızgarası (7×4): envanteri açıp slotların dış kenarından çiz",
    "gold": "Envanterdeki altın miktarı (ör. 3.703.472): sadece rakamı kapsayan dar bir kutu çiz",
    "self_hp": "Sol üstteki KENDİ can ve mana barların (1690/2373 ve 1186/2804 yazan iki bar)",
    "weight": "Envanterdeki ağırlık yazısı (Weight 1106.1/1850.0)",
    "nearby": "Sol alttaki 'Location' listesi (etraftaki oyuncular): soldaki renkli noktalar + adlar, en alttaki satıra kadar",
    "pos": "Sol üstteki konum satırı (El Morad 406, 1685): slot algılama için",
}
REGION_STEPS = [(k, "%d/%d  %s" % (i + 1, len(REGION_HELP), REGION_HELP[k])) for i, k in enumerate(core.REGION_NAMES)]
BG, FG, PANEL, MUTED, DIM = ui.BG, ui.FG, ui.PANEL, ui.MUTED, ui.DIM
GOOD, BAD, WARN, GOLD, GREEN, AMBER = ui.GREEN, ui.RED, ui.AMBER, ui.GOLD, ui.GREEN, ui.AMBER
BLUE, PURPLE = ui.BLUE, ui.PURPLE
EVENT_COLORS = {"alarm": "#ff6b6b", "drop": "#8fa3b8", "warn": WARN, "info": FG, "valuable": GOLD}
MAX_EVENTS = 500
CAPTURE_MODES = [("auto", "Otomatik (önce oyun penceresi)"), ("window", "Sadece oyun penceresi"), ("screen", "Sadece ekran")]
KIND_LABELS = [("normal", "Normal"), ("valuable", "Değerli"), ("junk", "Değersiz (listede gösterme)")]


def _ago_txt(sec):
    """4.8: Drop'lar kapalı satır özeti: '40 sn' / '3 dk' / '1 sa 5 dk'."""
    sec = int(max(0, sec))
    if sec < 60:
        return "%d sn" % sec
    if sec < 3600:
        return "%d dk" % (sec // 60)
    return "%d sa %d dk" % (sec // 3600, sec % 3600 // 60)
