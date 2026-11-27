# -*- coding: utf-8 -*-
"""Takipçi: tüm algılamaları birleştirir. İşçi iş parçacığı yazar, arayüz snapshot() ile okur
(ikisi de self.lock altında). Ayarlar self.cfg'den CANLI okunur: Ayarlar sekmesindeki aç/kapa
değişiklikleri takip sürerken hemen etki eder."""
import os, re, json, time, datetime, threading, collections

import numpy as np
import cv2

import core
import detectors
from itemdb import ItemDB

MAIN = ("m", "")       # kendi karakterin (adı henüz bilinmiyorsa)
SHOT_DIR = os.path.join(core.APP_DIR, "Raporlar", "Goruntuler")
SHOT_SLUG = {"oyun": "oyun", "dead": "olum", "dc": "baglanti", "parti": "parti", "genie": "genie", "envanter": "envanter",
             "can": "can", "degerli": "degerli", "takilma": "takilma", "kendi_can": "kendi_can", "mana": "mana",
             "agirlik": "agirlik", "pot": "pot", "yabanci": "yabanci"}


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


def default_itemdb(path=None):
    return ItemDB.load(path, core.ITEM_VOCAB + core.load_items_txt())


class Tracker(object):
    PICKUP_WINDOW = 4.0      # 'Picked up X' sonrası '<ad> got X' bekleme süresi (sn)

    def __init__(self, cfg, emit, itemdb=None):
        self.cfg = cfg
        self.emit = emit              # emit(kind, text, level)
        self.lock = threading.RLock()
        self.names = core.NameBook()
        self.itemdb = itemdb if itemdb is not None else default_itemdb()
        self.itemsb = core.ItemBook(self.itemdb.vocab())
        self.log_reader = detectors.LineReader(crop_right=38)
        self.chat_reader = detectors.LineReader(crop_right=0)
        self.hp = detectors.PartyHP()
        self.inv_reader = detectors.InventoryReader()
        self.nearby_reader = detectors.NearbyReader()      # 4.4
        self.slots_dirty = False                           # 4.4: yeni slot eklendi -> arayüz ayarı kaydetsin
        self.regions_dirty = False                         # 4.8: mesaj kutusu bölgesi kendiliğinden düzeltildi
        self.pot_reader = None                  # 4.2: ilk kullanımda yüklenir (potlar klasörü)
        self.market_prices = {}                 # 4.6.4: takip başında alınan pazar fiyatları {'genie': 4280000}
        self.market_item_prices = {}            # 4.6.9: değerli eşyaların pazardan drop değeri {'Raptor': 7300000}
        self.reset()
        self._rec_n = 0
        self._rec_dir = None
        if self.on("debug_record", True):
            self.log_reader.recorder = self._record_log

    REC_MAX = 900                    # ~5 dk (3 kare/sn)

    def _record_log(self, frame, dec):
        """Teşhis: log kutusunun kayıpsız karesi + okuyucunun kararı (Raporlar/teshis_log). Oturum başında sıfırlanır."""
        if self._rec_n >= self.REC_MAX:
            self.log_reader.recorder = None
            return
        try:
            if self._rec_dir is None:
                self._rec_dir = os.path.join(core.APP_DIR, "Raporlar", "teshis_log")
                os.makedirs(self._rec_dir, exist_ok=True)
                for f in os.listdir(self._rec_dir):
                    try:
                        os.remove(os.path.join(self._rec_dir, f))
                    except OSError:
                        pass
            self._rec_n += 1
            cv2.imwrite(os.path.join(self._rec_dir, "%05d.png" % self._rec_n), frame)
            dec = dict(dec, n=self._rec_n, t=round(time.time(), 2), coins=self.coins, gold=self.gold.get("now"))
            with open(os.path.join(self._rec_dir, "karar.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(dec, ensure_ascii=False) + "\n")
        except Exception:
            self.log_reader.recorder = None

    # ------------------------------------------------------------ durum
    def reset(self):
        with self.lock:
            self.coins = 0
            self.coin_lines = 0
            self.coin_cut = 0
            self.coin_bad = 0
            self.items = collections.defaultdict(collections.Counter)  # ad anahtarı -> {eşya anahtarı: adet}
            self.pending = collections.deque()
            self.recent_got = collections.deque(maxlen=20)
            self.events = []             # [saat, tür, metin, seviye, görüntü_yolu]
            self.shot_requests = []
            name = (self.cfg.get("main_name") or "").strip()
            self.main_fixed = bool(name)
            self.main_key = self.names.add_main(name, fixed=True) if name else None
            self.party_hist = collections.deque(maxlen=8)
            self.ref = int(self.cfg.get("ref_party", 0) or 0)
            self.ref_auto = self.ref == 0
            self.party_now = None
            self._low_since = None
            self._party_alarm = (None, 0.0)          # (son parti uyarısı (referans, okunan), zamanı)
            self._party_silent = False               # şu anki düşüş susturulmuş bir tekrar mı
            self._party_flap_logged = False
            self.state = {"dc": False, "dead": False, "party_low": False, "game": False,
                          "genie": False, "inv": False, "hp": False,
                          "stall": False, "self_hp": False, "self_mp": False, "weight": False, "pot": False,
                          "stranger": False, "ks": False}
            self._pos = {"dc": 0, "dead": 0}
            self._neg = {"dc": 0, "dead": 0}
            self.genie = collections.OrderedDict()   # görünen ad -> {"stopped", "running", "alarmed"}
            self._inv_t = 0.0
            self._inv_cool = 0.0
            self.party_hp = []
            self._hp_low = {}                  # 4.6.9: parti listesindeki SIRA (slot) -> canın düştüğü an
            self._hp_alarmed = set()           # 4.6.9: uyarısı verilmiş slotlar
            self._unk_names = {}               # 4.7.4: tanınmayan ad -> {"n", "items"} (2. görülüşte üye sayılır)
            self._hp_name = {}                 # slot -> son düzgün okunan ad
            self._hp_seen = {}                 # slot -> son görüldüğü an
            self._hp_ok_since = {}             # 4.7.1: slot -> canın eşiğin üstüne çıktığı an (10 sn sürmeli)
            self._hp_last_alarm = {}           # 4.7.1: ad -> son uyarı zamanı (aynı kişiye 3 dk'da bir)
            self.inv = {"visible": False, "used": 0, "total": 0, "seen": False}
            self._inv_src = ""
            self._inv_full_n = 0
            self._inv_hidden_since = None
            self._inv_hidden_logged = False
            self.gold = {"start": None, "now": None, "t": None}
            self._hour = (None, None)                           # 4.8: saatlik hedef: (aktif saat no, o saatin başladığı an)
            self.drop_log = collections.deque(maxlen=30000)     # (zaman, kim, eşya)
            # 4.7: tur (town / satış arası). Arka planda her şey kalır; ekran yalnız 'tur_start'tan sonrasını gösterir.
            self.tur_start = time.time()
            self.turs = []                                      # biten turlar: {start, end, reason, drops, value, sold}
            self._tur_gold0 = None                              # tur başındaki altın
            self._tur_undo = None                               # (önceki başlangıç, önceki altın, zaman)
            self._inv_ref = None                                # son kararlı dolu slot sayısı
            self._inv_reads = collections.deque(maxlen=60)      # 4.8: son envanter okumaları (zaman, dolu slot)
            self._gain_from = 0                                 # 4.8: satış altını bu andan önce sayıldı
            self._sell_cand = None                              # {"t", "from", "to"}: envanter boşaldı, kanıt bekleniyor
            self._gold_hist = collections.deque(maxlen=600)     # (zaman, altın, o andaki coin toplamı)
            self._dead_t = 0
            self.town_dirty = False
            self.hourly_coin = collections.Counter()           # saat dilimi -> coin
            # 4.2: mob sayacı (her 'Picked up X Coins' bir kesilen mob), takılma, kendi can / ağırlık / pot
            self.kills = 0
            self.hourly_kills = collections.Counter()
            # 4.8: coin vermeyen moblarda mob sayısı senin aldığın eşyalardan tahmin edilir (aynı anda gelenler tek mob)
            self.kills_drop = 0                                # bunlardan kaçı eşyadan tahmin
            self._coin_kill_t = collections.deque(maxlen=500)  # coin satırlarının zamanı (tahminde: coin gelmiş mi)
            self._loot_burst = collections.deque()             # karar bekleyen eşya grupları (başlangıç zamanı)
            self._loot_last = 0.0
            self.mobs = collections.Counter()                  # 'X received N damage' satırlarındaki ad
            self._mob_t = 0.0
            self.last_gain_t = time.time()                     # son coin / drop zamanı
            self.self_st = {"hp": None, "mp": None, "t": None}
            self.weight = None                                 # (şimdi, en fazla)
            self.pots = collections.OrderedDict()             # pot adı -> son okunan adet
            self.pots_t = None                                 # potların en son görüldüğü an
            self._pot_cand = {}                                # pot adı -> (aday değer, art arda okunma sayısı)
            # 4.3: bitiş tahmini için geçmiş [(zaman, değer)]
            self.pot_hist = collections.defaultdict(lambda: collections.deque(maxlen=2000))
            self.inv_hist = collections.deque(maxlen=2000)
            self.weight_hist = collections.deque(maxlen=2000)
            self._lowcnt = collections.Counter()               # art arda düşük okuma sayısı
            # 4.4: yakındaki oyuncular
            self.nearby = []                                   # son okunan liste
            self.nearby_t = None
            self.strangers = []                                # şu an yakındaki (doğrulanmış) yabancılar
            self.near_learned = []                             # başlangıçta etrafta olup tanıdık sayılanlar
            self._near_learn_end = None
            self._near_cnt = {}                                # ad -> art arda görülme sayısı
            self._near_alerted = {}                            # ad -> uyarıdan sonra en son görüldüğü an
            self._near_pending = []                            # uyarı arası beklenirken gelen yabancılar
            self._near_last = 0.0                              # son yabancı uyarısının zamanı
            self.kill_times = collections.deque(maxlen=30000)  # KS / slot: kesilen her mobun zamanı
            self.loot_times = collections.deque(maxlen=30000)  # 4.8: kendi aldığın eşyaların zamanı (slot: coin vermeyen mob)
            self.coin_log = collections.deque(maxlen=30000)    # 4.4: (zaman, coin) — slot bazlı kazanç
            # 4.5: partide coin ortak — senin aldığın her coini her üye de alır
            self.coins_shared = 0                              # partideyken aldığın coin (her üyeye de yazılır)
            self.party_keys = []                               # parti tablosundaki üyeler (sen hariç)
            # 4.8: üye başına coin — her üye partiye katıldığı andan itibaren senin aldığın coini alır
            # (sonradan gelen sıfırdan başlar, ayrılanın coini ayrıldığı anda durur)
            self.coins_member = collections.Counter()
            # 4.6: parti değişimi bildirimi (ad ad): duyurulan üye kümesi ve aday küme (art arda okunma)
            self._party_seen = None
            self._party_cand = (None, 0)
            self._party_last = (None, 0.0, 0)    # 4.8: son değişiklikten önceki küme, zamanı ve o anki ortak coin
            # 4.6: pot masrafı — harcanan pot adedi (alım sayılmaz) ve zamanı (slot bazlı masraf için)
            self.pots_used = collections.Counter()
            self.pot_use_log = collections.deque(maxlen=30000)    # (zaman, pot adı, adet)
            self._pot_absent = collections.Counter()                # 4.6.2: envanterde art arda görünmeyen pot
            # 4.4: slot (spot) algılama
            self.pos = None                                    # son okunan (bölge, x, y)
            self._pos_hist = collections.deque(maxlen=400)     # (zaman, bölge, x, y)
            self._pos_cand = None
            self._mob_hist = collections.deque(maxlen=400)     # (zaman, mob adı)
            self.slot = None                                   # şu anki slot adı
            self.slot_segs = []                                # [{"name", "start", "zone", "x", "y"}] (bitişi: sonrakinin başı)
            self._slot_t = 0.0
            self._ks_t = 0.0
            self._gold_cand = None
            self._manual_str = None
            self._apply_manual()
            self.paused = False
            self.paused_total = 0.0
            self._pause_t = None
            self.carried = []                   # 4.8: sürdürülen takibin geçmişteki önceki parçaları (bitince silinir)
            self.started = time.time()
            self.ended = None
            self.version = 0
            self.dbg = {"ticks": 0, "ms": 0, "rows": 0, "blue": 0, "ocr": 0, "last": "",
                        "align_fail": 0, "board": -1, "stage": "-", "errors": 0, "warn": "", "source": "-",
                        "chat": 0}

    def pause(self):
        with self.lock:
            if not self.paused:
                self.paused, self._pause_t = True, time.time()
                self.log("bilgi", "Takip duraklatıldı")

    def resume(self):
        with self.lock:
            if self.paused:
                d = time.time() - (self._pause_t or time.time())
                self.paused_total += d
                self.paused, self._pause_t = False, None
                for g in self.genie.values():           # Genie sayacı duraklamada ilerlemesin
                    if g["stopped"]:
                        g["stopped"] += d
                for k in list(self._hp_low):
                    self._hp_low[k] += d
                self.last_gain_t += d                    # takılma sayacı duraklamada ilerlemesin
                # KS: duraklama süresi 'normal mob hızını' düşürmesin
                self.kill_times = collections.deque((t + d for t in self.kill_times), maxlen=self.kill_times.maxlen)
                self._coin_kill_t = collections.deque((t + d for t in self._coin_kill_t), maxlen=self._coin_kill_t.maxlen)
                self._loot_burst.clear()
                self._pos_hist.clear()                   # slot: duraklamadaki konumlar sayılmasın
                # duraklamadayken akan satırlar sayılmasın, parti geçmişi yeniden başlasın
                self.log_reader.reset()
                self.chat_reader.reset()
                self.party_hist.clear()
                self.pending.clear()
                self._inv_full_n = 0
                self.log("bilgi", "Takip devam ediyor")

    def active_seconds(self, now=None):
        now = now or self.ended or time.time()
        p = self.paused_total + ((now - self._pause_t) if self.paused and self._pause_t else 0)
        return max(0, int(now - self.started - p))

    def _hour_block(self):
        """4.8: aktif sürenin şu anki saati (0, 1, 2…; duraklamalar sayılmaz) ve o saatin başladığı an.
        Saat dönünce (anlık görüntü saniyede bir alınır) başlangıç o an kaydedilir."""
        now = self.ended or time.time()
        act = self.active_seconds(now)
        k = act // 3600
        if self._hour[0] != k:
            self._hour = (k, now - (act - k * 3600))
        return self._hour

    def _apply_manual(self):
        """Ayarlardaki 'Parti üyeleri' değiştiyse isim defterine işle."""
        v = (self.cfg.get("party_members") or "").strip()
        if v != self._manual_str:
            self._manual_str = v
            self.names.set_manual([x.strip() for x in v.split(",") if x.strip()])

    def merge_names(self, src_disp, dst_disp):
        """Drop listesinde 'Bu kişi aslında X': src'nin tüm droplarını dst'ye taşır ve yazımını öğrenir."""
        with self.lock:
            src = self.names.find(src_disp)
            dst = self.main_key if dst_disp == self.main_display() and self.main_key else self.names.find(dst_disp)
            if src is None or dst is None or src == dst:
                return False
            if src in self.items:
                self.items[dst].update(self.items.pop(src))
            self.names.merge(src, dst)
            self.drop_log = collections.deque(((t, dst_disp if w == src_disp else w, l) for t, w, l in self.drop_log),
                                              maxlen=self.drop_log.maxlen)   # 4.1.1: 5000'e düşüp geçmişi kesiyordu
            self.version += 1
            self.log("bilgi", "'%s' → '%s' olarak birleştirildi" % (src_disp, dst_disp))
            return True

    def process_gold(self, frame):
        """Envanterdeki altını okur: net bakiye değişimi = şimdi - başlangıç (harcamalar dahil)."""
        if not self.on("gold_enabled") or (self.on("inv_enabled") and self.inv.get("seen") and not self.inv.get("visible")):
            return
        v = core.read_gold(frame)
        if v is None:
            return
        with self.lock:
            last = self.gold["now"]
            # tek okumaya güvenme: ilk değer ve büyük sıçramalar iki kez üst üste aynı okunmalı
            ok = (self._gold_cand is not None and abs(v - self._gold_cand) <= max(2000, self._gold_cand // 200)) \
                or (last is not None and abs(v - last) <= 300000)
            self._gold_cand = v
            if not ok:
                return
            if self.gold["start"] is None:
                self.gold["start"] = v
            self.gold["now"], self.gold["t"] = v, time.time()
            self._gold_hist.append((time.time(), v, self.coins))
            if self._tur_gold0 is None:
                self._tur_gold0 = v
            self.version += 1
            self._tur_check(time.time())

    def party_known(self):
        """Partide miyiz? (Party War Board en az 2 kişi gösteriyor ya da referans >= 2)"""
        return (self.party_now or 0) >= 2 or self.ref >= 2

    def on(self, key, default=True):
        return bool(self.cfg.get(key, default))

    def log(self, kind, text, level="info"):
        with self.lock:
            self.events.append([datetime.datetime.now().strftime("%H:%M:%S"), kind, text, level, None])
            self.version += 1
            idx = len(self.events) - 1
            if (level == "alarm" and self.on("shots_enabled")) or (level == "valuable" and self.on("shots_valuable")):
                self.shot_requests.append(idx)
        self.emit(kind, text, level, idx)            # idx: Telegram fotoğrafı tam bu olaya bağlanır

    def shot_path(self, idx):
        """idx numaralı olayın ekran görüntüsü (henüz kaydedilmediyse None)."""
        with self.lock:
            if 0 <= idx < len(self.events):
                return self.events[idx][4]
        return None

    def _alarm(self, kind, text, enabled):
        self.log(kind, text, "alarm" if enabled else "info")

    # ------------------------------------------------- ekran görüntüleri
    def take_shot_requests(self):
        with self.lock:
            r, self.shot_requests = self.shot_requests, []
            return r

    def save_shot(self, idx, frame):
        """Olayın anındaki oyun görüntüsünü kaydeder (cv2.imencode: Türkçe yollarda da çalışır)."""
        try:
            with self.lock:
                kind = self.events[idx][1]
            os.makedirs(SHOT_DIR, exist_ok=True)
            name = "%s_%s.jpg" % (datetime.datetime.now().strftime("%Y%m%d_%H%M%S"), SHOT_SLUG.get(kind, "olay"))
            path = os.path.join(SHOT_DIR, name)
            n = 1
            while os.path.exists(path):
                n += 1
                path = os.path.join(SHOT_DIR, name.replace(".jpg", "_%d.jpg" % n))
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                with open(path, "wb") as f:
                    f.write(buf.tobytes())
                with self.lock:
                    self.events[idx][4] = path
                    self.version += 1
                return path
        except Exception:
            pass
        return None

    # -------------------------------------------------- okunan satırlar
    def _save_lines(self, src, texts):
        if not texts or not self.on("save_lines", False):
            return
        try:
            d = os.path.join(core.APP_DIR, "Raporlar")
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, "okunan_satirlar_%s.txt" % datetime.date.today().strftime("%Y%m%d"))
            now = datetime.datetime.now().strftime("%H:%M:%S")
            with open(p, "a", encoding="utf-8") as f:
                for t in texts:
                    f.write("[%s] %-6s %s\n" % (now, src, t))
        except OSError:
            pass

    # ---------------------------------------------------- mesaj kutusu
    MOB_EVERY = 30.0          # beyaz satırlar bu kadar saniyede bir okunur (sadece mob adı için)
    MOB_RE = re.compile(r"([A-Za-z][A-Za-z' ]{2,30}?)\s+r[eo]c[eo]i\w*\s+\d+\s*d", re.I)

    def process_log(self, frame):
        # 4.2 hız: beyaz satırlar (hasar, 'SP Used', 'Using X') eskiden 'envanter' açıkken hep OCR'lanıyordu ama
        # sadece 'envanter dolu mesajı' ayarı açıkken işe yarıyor. Artık okunmuyor; mob adı için 30 sn'de bir okunur.
        want_all = (self.on("inv_enabled") and self.on("inv_msg", False)) or self.on("save_lines", False) \
            or not self.on("only_blue")
        now0 = time.time()
        # 4.4: mob adı henüz bilinmiyorsa 5 sn'de bir bak (ilk dakikada gelsin); bulununca 30 sn'de bir
        mob_turn = now0 - self._mob_t >= (self.MOB_EVERY if self.mobs else 5.0)
        lines = self.log_reader.read(frame, lambda blue: blue or want_all or mob_turn)
        if mob_turn and any(not b for b, _t in lines):
            self._mob_t = now0
        for b, t in lines:
            if not b:
                m = self.MOB_RE.search(t)
                if m:
                    with self.lock:
                        mob = re.sub(r"\s+", " ", m.group(1)).strip().title()
                        self.mobs[mob] += 1
                        self._mob_hist.append((time.time(), mob))
        only_blue = self.on("only_blue")
        st = self.log_reader.stats
        self.dbg.update(rows=st["rows"], blue=st["blue"], ocr=st["ocr"], last=st["last"], align_fail=st["align_fail"])
        self._save_lines("log", [t for _b, t in lines])
        now = time.time()
        with self.lock:
            for blue, text in lines:
                if blue or not only_blue:
                    self.handle_line(text)
                self._check_inventory(text, now)
                g = detectors.parse_genie(text)
                if g:
                    self._genie(g[0], g[1], now)
            self._flush_pending(now)

    def _add_item(self, nk, ik, t=None):
        self.items[nk][ik] += 1
        self.version += 1
        self.last_gain_t = time.time()
        self._gain_back()
        is_me = nk in (MAIN, self.main_key)
        if is_me:
            t = t or time.time()                    # satırın okunduğu an ('Picked up' satırı 4 sn bekletilir)
            self.loot_times.append(t)               # 4.8: değersiz eşya da sayılır (slot algılama: burada mob kesiliyor)
            if t - self._loot_last > self.LOOT_GAP:
                self._loot_burst.append(t)          # yeni grup: bir mob (coin gelmediyse sayılır)
            self._loot_last = max(self._loot_last, t)
        who = self.main_display() if is_me else self.names.display(nk)
        label = self.itemsb.display(ik)
        if ik[0] == "v" and self.itemdb.junk(label):
            return                                  # değersiz: listede ve olaylarda görünmez
        self.drop_log.append((time.time(), who, label))
        self.emit("drop", "%s: %s" % (who, label), "info")
        if is_me and self.state["inv"] and self._inv_src == "msg" and time.time() - self._inv_t > 20:
            self.state["inv"] = False
            self._inv_cool = time.time() + 60
            self.log("envanter", "Envanter: yeniden eşya alınabiliyor")
        if ik[0] == "v" and self.itemdb.valuable(label) and self.on("valuable_enabled") \
                and (self.cfg.get("valuable_scope") != "me" or is_me):
            self.log("degerli", "DEĞERLİ DROP: %s → %s" % (who, label), "valuable")

    def handle_line(self, text):
        with self.lock:
            p = core.parse_line(text, self.names.score)
            if not p:
                return
            kind = p[0]
            if kind in ("coin", "coin_bad"):
                # 4.2: KO'da kesilen her mob 'Picked up X Coins' satırı verir -> mob sayacı (tahmini)
                h = int((time.time() - self.started) // 3600)
                self.kills += 1
                self.hourly_kills[h] += 1
                self.kill_times.append(time.time())
                self._coin_kill_t.append(time.time())
                self.last_gain_t = time.time()
                self._gain_back()
            if kind == "coin":
                self.coin_log.append((time.time(), p[1]))
                if self.party_known():
                    self.coins_shared += p[1]
                    for k in self._party_seen or ():          # 4.8: yalnız o an partide olan (onaylı) üyeler
                        self.coins_member[k] += p[1]
                self.hourly_coin[h] += p[1]
                self.coins += p[1]
                self.coin_lines += 1
                if len(p) > 2:
                    self.coin_cut += 1                   # 4.8: satır başı kesik okundu (mesaj kutusu kaymış)
                self.version += 1
            elif kind == "coin_bad":
                self.coin_bad += 1
            elif kind == "pickup":
                ik = self.itemsb.resolve(p[1])
                if ik:
                    now = time.time()
                    for i, (t, gk) in enumerate(self.recent_got):   # 'got' satırı önce gelmiş: zaten sayıldı
                        if gk == ik and now - t <= self.PICKUP_WINDOW:
                            del self.recent_got[i]
                            return
                    self.pending.append((now, ik))
            elif kind == "item":
                pk = self.party_known()
                nk = self.names.resolve(p[1], party_only=pk, create=not pk)
                ik = self.itemsb.resolve(p[2])
                if ik is None:
                    return
                if nk is None:
                    nk = self._unknown_member(p[1], ik)
                    if nk is None:
                        return
                self._add_item(nk, ik)
                for i, (_t, pk) in enumerate(self.pending):     # aynı eşyanın 'Picked up' satırı
                    if pk == ik:
                        del self.pending[i]
                        break
                else:
                    self.recent_got.append((time.time(), ik))

    def _unknown_member(self, raw, ik):
        """4.7.4: partideyken drop satırında tanınmayan ad. Bozuk okunan satırların adı ('yvemos', 'egisimen') tek
        seferliktir; gerçek yeni üye (tabloda / ayarda yok, ör. SilentBoss) tekrar tekrar görünür. Aynı ad 2. kez
        görülünce parti üyesi sayılır ve ilk drop'u da yazılır; tek görülenler sayılmaz."""
        nm = core._clean_name(raw)
        if len(nm) < 4:
            return None
        d = core._ds(nm)
        key = next((k for k in self._unk_names if core._ratio(d, core._ds(k)) >= 0.85), None)
        rec = self._unk_names.setdefault(key or nm, {"n": 0, "items": []})
        rec["n"] += 1
        if rec["n"] < 2:
            rec["items"].append(ik)
            return None
        self._unk_names.pop(key or nm, None)
        k = self.names.party.add(nm)
        self.names.trusted.add(k)
        nk = ("p", k)
        for it in rec["items"]:
            self._add_item(nk, it)
        self.log("parti", "Partide yeni ad: %s (tabloda / ayarda yok; 'Parti üyeleri'ne ekleyebilirsin)" % nm)
        return nk

    def _flush_pending(self, now):
        """'Picked up X' satırının ardından '<ad> got X' gelmediyse (partisiz oyun) eşyayı sana yazar."""
        while self.pending and now - self.pending[0][0] > self.PICKUP_WINDOW:
            _t, ik = self.pending.popleft()
            # partide her eşya '<kişi> got X' satırıyla sayılır; eşleşmeyen 'Picked up' satırını bana yazmak
            # hem çift saymaya hem yanlış kişiye yazmaya yol açıyordu. Sadece solo oyunda sayılır.
            if not self.party_known():
                self._add_item(self.main_key or MAIN, ik, _t)
        self._loot_kills(now)

    LOOT_GAP = 1.5            # 4.8: bu kadar saniye içinde gelen eşyalar aynı mobdan
    LOOT_COIN_WIN = 60.0      # 4.8: son bu kadar saniyede coin satırı geldiyse eşyadan mob sayılmaz (coin'li mob)

    def _loot_kills(self, now):
        """4.8: coin vermeyen moblarda (ör. seviyene göre çok düşük mob) 'Picked up X Coins' satırı hiç gelmez, mob
        sayacı 0 kalıyordu. Kendi aldığın eşyalar gruplanır (1,5 sn içinde gelenler tek mob); grubun çevresinde
        (60 sn önce .. 4 sn sonra) coin satırı yoksa o grup bir kesilen mob sayılır. Hiç eşya düşürmeyen moblar
        sayılamaz (tahmin eksik kalır). Coin'li moblarda değişen bir şey yok."""
        while self._loot_burst and now - self._loot_burst[0] > 4.0:
            t = self._loot_burst.popleft()
            if any(t - self.LOOT_COIN_WIN <= c <= t + 4.0 for c in self._coin_kill_t):
                continue
            self.kills += 1
            self.kills_drop += 1
            self.hourly_kills[int((t - self.started) // 3600)] += 1
            self.kill_times.append(t)
            self.version += 1

    # --------------------------------------------------- envanter dolu
    def _inv_keywords(self):
        return [k.strip().lower() for k in re.split(r"[|\n]", self.cfg.get("inv_keywords") or "") if len(k.strip()) >= 4]

    def _check_inventory(self, text, now):
        if not self.on("inv_enabled") or not self.on("inv_msg", False) or not text:
            return
        low = text.lower()
        for kw in self._inv_keywords():
            if core.fuzzy_find(low, kw, 0.85):
                if not self.state["inv"] and now >= self._inv_cool:
                    self.state["inv"] = True
                    self._inv_src = "msg"
                    self._inv_t = now
                    self.log("envanter", "ENVANTER DOLU: \"%s\"" % text.strip()[:70], "alarm")
                return

    def process_inventory(self, frame):
        """Envanter penceresindeki dolu slotları sayar; 'boş slot <= ayar' olunca uyarır."""
        if not self.on("inv_enabled"):
            return
        cols, rows = int(self.cfg.get("inv_cols", 7)), int(self.cfg.get("inv_rows", 4))
        if (self.inv_reader.cols, self.inv_reader.rows) != (cols, rows):
            self.inv_reader = detectors.InventoryReader(cols, rows)
        r = self.inv_reader.read(frame)
        now = time.time()
        lim = int(self.cfg.get("inv_free", 0))
        with self.lock:
            if not r["visible"]:
                self.inv["visible"] = False
                self._inv_full_n = 0
                self._inv_hidden_since = self._inv_hidden_since or now
                if self.inv["seen"] and not self._inv_hidden_logged and now - self._inv_hidden_since > 30:
                    self._inv_hidden_logged = True
                    self.log("envanter", "Envanter penceresi görünmüyor — envanter takibi yapılamıyor (oyunda envanteri aç)")
                self.version += 1
                return
            if self._inv_hidden_logged:
                self.log("envanter", "Envanter penceresi yeniden görünüyor")
            self._inv_hidden_since, self._inv_hidden_logged = None, False
            self.inv.update(visible=True, used=r["used"], total=r["total"], seen=True)
            self._tur_inv(r["used"], now)
            if self.inv_hist and r["used"] < self.inv_hist[-1][1] - 1:
                self.inv_hist.clear()                    # eşya satıldı / atıldı: hız yeniden ölçülsün
            self.inv_hist.append((now, r["used"]))
            free = r["total"] - r["used"]
            if free <= lim:
                self._inv_full_n += 1
                if self._inv_full_n >= 3 and not self.state["inv"]:     # ~6 sn üst üste dolu
                    self.state["inv"] = True
                    self._inv_src = "slot"
                    msg = ("ENVANTER DOLU (%d/%d)" % (r["used"], r["total"]) if free <= 0
                           else "Envanterde %d boş slot kaldı (%d/%d)" % (free, r["used"], r["total"]))
                    self.log("envanter", msg, "alarm")
            else:
                self._inv_full_n = 0
                if self.state["inv"] and self._inv_src == "slot":
                    self.state["inv"] = False
                    self.log("envanter", "Envanterde yer açıldı (%d boş slot)" % free)
            self.version += 1

    # ------------------------------------------------------------ Genie
    def process_chat(self, frame):
        lines = self.chat_reader.read(frame, lambda blue: True)
        self.dbg["chat"] = self.chat_reader.stats["ocr"]
        self._save_lines("sohbet", [t for _b, t in lines])
        now = time.time()
        with self.lock:
            for _b, text in lines:
                g = detectors.parse_genie(text)
                if g:
                    self._genie(g[0], g[1], now)

    def _genie(self, kind, raw_name, now):
        nk = self.names.resolve(raw_name)
        if nk is None:
            return
        is_me = nk == self.main_key
        if not is_me and not (self.cfg.get("genie_party") and nk[0] == "p"):
            return
        who = self.main_display() if is_me else self.names.display(nk)
        g = self.genie.setdefault(who, {"stopped": None, "running": None, "alarmed": False})
        if kind == "stop":
            if g["running"] is not False:
                g.update(stopped=now, running=False, alarmed=False)
                self.log("genie", "%s Genie'yi durdurdu" % who)
        else:
            was = g["alarmed"]
            g.update(stopped=None, running=True, alarmed=False)
            self.log("genie", "%s Genie'yi %sbaşlattı" % (who, "yeniden " if was else ""))
        self.state["genie"] = any(x["alarmed"] for x in self.genie.values())
        self.version += 1

    # ------------------------------------------------------------ 4.7: tur
    TUR_INV_N, TUR_INV_SEC = 3, 5.0      # 4.8: bir envanter değişimi en az 3 okuma ve 5 sn sürmeli
    TUR_GAP, TUR_GAP_FIRST = 600, 120    # 4.8: tur başladıktan sonra bu kadar sn yeni otomatik tur açılmaz

    def _tur_inv(self, used, now):
        """Envanterde dolu slot belirgin azaldı mı (satış / bankaya koyma)?
        4.8: tek tük yanlış okumalar (eşya ışıltısı, ipucu kutusu, sürükleme) tur açıyordu: tek bir fazla okuma
        referansı yükseltiyor, sonraki doğru okuma 'boşaldı' gibi görünüyordu. Artık hem artış hem azalış ancak
        art arda en az TUR_INV_N okumada ve TUR_INV_SEC sn boyunca sürerse sayılır."""
        r = self._inv_reads
        if r and now - r[-1][0] > 30:
            r.clear()                             # envanter bir süre görünmedi: eski okumalarla karşılaştırılmaz
        r.append((now, used))
        win = []
        for t, u in reversed(r):
            win.append(u)
            if len(win) >= self.TUR_INV_N and now - t >= self.TUR_INV_SEC:
                break
        else:
            return                                # henüz yeterince uzun okuma yok
        lo, hi = min(win), max(win)
        if self._inv_ref is None or lo > self._inv_ref:
            self._inv_ref = lo                    # ilk referans / kararlı artış (eşya toplandı)
        elif hi <= self._inv_ref - max(1, int(self.cfg.get("tur_min_slots", 3) or 3)):
            if not self._sell_cand:
                self._sell_cand = {"t": now, "from": self._inv_ref, "to": hi}
            else:
                self._sell_cand["to"] = hi
            self._inv_ref = hi
            self._tur_check(now)
        elif hi < self._inv_ref:
            self._inv_ref = hi                    # 1-2 slotluk kararlı azalma (pot bitti vb.): yeni referans

    def _gold_gain(self, t0, t1):
        """[t0, t1] arasında coin dışı altın artışı (satış)."""
        pts = [(t, g, c) for t, g, c in self._gold_hist if t0 <= t <= t1]
        before = [(t, g, c) for t, g, c in self._gold_hist if t < t0]
        if before:
            pts.insert(0, before[-1])
        if len(pts) < 2:
            return 0
        (ta, ga, ca), (tb, gb, cb) = pts[0], pts[-1]
        return (gb - ga) - (cb - ca)

    def town_list(self):
        """Öğrenilen town konumları. 4.8: bir slotun dibindeki konum town sayılmaz — slotta altın artınca (takas,
        yanlış okuma) slot town diye öğreniliyordu ve orada her envanter oynaması 'Yeni tur' açıyordu."""
        out = []
        for part in re.split(r"[;\n]", self.cfg.get("town_spots") or ""):
            m = re.match(r"\s*(.+?):\s*(\d+)\s*,\s*(\d+)\s*$", part)
            if m:
                z, x, y = m.group(1).strip(), int(m.group(2)), int(m.group(3))
                if not self._near_slot(z, x, y):
                    out.append((z, x, y))
        return out

    def _near_slot(self, zone, x, y):
        """4.8: konum kayıtlı bir slotun ya da şu anki slotun yarıçapı içinde mi?"""
        R = int(self.cfg.get("slot_radius", 150) or 150)
        pts = [(z, sx, sy) for _n, z, sx, sy in core.parse_slots(self.cfg.get("slots", ""))]
        if self.slot_segs:
            g = self.slot_segs[-1]
            pts.append((g["zone"], g["x"], g["y"]))
        return any(core.same_zone(z, zone) and abs(sx - x) + abs(sy - y) <= R for z, sx, sy in pts)

    def _away(self):
        """Town'da mı / slottan uzakta mı (konuma göre) ya da az önce öldü mü?"""
        if time.time() - self._dead_t < 900:
            return "öldün"
        p = self.pos
        if not p:
            return None
        for z, x, y in self.town_list():
            if core.same_zone(z, p[0]) and abs(x - p[1]) + abs(y - p[2]) <= 80:
                return "town"
        if self.slot_segs:
            g = self.slot_segs[-1]
            R = int(self.cfg.get("slot_radius", 150))
            if not core.same_zone(g["zone"], p[0]) or abs(g["x"] - p[1]) + abs(g["y"] - p[2]) > 2 * R:
                return "slottan uzakta"
        return None

    def _tur_check(self, now):
        """Envanter boşaldıysa ve (altın arttı | town'da / slottan uzakta | az önce öldün) -> yeni tur.
        Kanıt 3 dk içinde gelmezse (eşyalar başka çantaya taşındı) aday unutulur."""
        c = self._sell_cand
        if not c or not self.on("tur_auto"):
            return
        gain = self._gold_gain(max(c["t"] - 180, self._gain_from), now)      # 4.8: aynı satış iki kez sayılmaz
        why = None
        if gain >= 10000:
            why = "satış"
        else:
            why = self._away()
        if why:
            self._sell_cand = None
            if now - self.tur_start < (self.TUR_GAP if self.turs else self.TUR_GAP_FIRST):
                # 4.8: tur az önce başladı (town'da ikinci satış / bankaya koyma ya da okuma hatası): yeni tur yok.
                # Satışsa altını biten tura eklenir.
                if why == "satış" and self.turs:
                    self.turs[-1]["sold"] = (self.turs[-1].get("sold") or 0) + gain
                    if self._tur_gold0 is not None:
                        self._tur_gold0 += gain
                    self._gain_from = now
                    self.version += 1
                    self.log("tur", "Satış önceki tura eklendi: altın +%s" % core.fmt_coin(gain))
                return
            self.new_tur(why, auto=True, sold=gain if gain > 0 else 0, learn=(why == "satış"))
        elif now - c["t"] > 180:
            self._sell_cand = None
            self.log("tur", "Envanterde %d → %d slot: satış / town görülmedi, yeni tur başlatılmadı (eşyaları sattıysan "
                            "'Yeni tur')" % (c["from"], c["to"]))

    def tur_items(self, main=None):
        """Bu turda senin aldığın eşyalar {eşya: adet} (değersizler hariç)."""
        main = main or self.main_display()
        ctr = collections.Counter()
        for t, who, label in self.drop_log:
            if t >= self.tur_start and who == main:
                ctr[label] += 1
        return ctr

    def _tur_summary(self, now, prices):
        main = self.main_display()
        items = self.tur_items(main)
        coins = sum(c for t, c in self.coin_log if t >= self.tur_start)
        value = coins + sum(c * prices.get(i, 0) for i, c in items.items())
        return {"start": self.tur_start, "end": None, "drops": sum(items.values()), "value": value, "coins": coins}

    def _value_since(self, t0, main, prices):
        """4.8: t0'dan beri senin kazancın (topladığın coin + aldığın eşyaların değeri; 'value_me' ile aynı hesap)."""
        total = sum(c for t, c in self.coin_log if t >= t0)
        for t, who, label in reversed(self.drop_log):                  # kayıt zaman sırasında: eskiye gelince dur
            if t < t0:
                break
            if who == main and not self.itemdb.junk(label):
                total += prices.get(label, 0)
        return total

    def _member_coins(self):
        """4.8: {üye adı: coin} — her üye partiye katıldığı andan itibaren aldığın coini alır. Şu anki üyeler
        tablodaki sırayla önce, partiden ayrılanlar (coini ayrıldığı anda durur) sonra."""
        seen = self._party_seen or frozenset()
        order = [k for k in self.party_keys if k in seen]
        order += sorted((k for k in seen if k not in order), key=str)
        order += sorted((k for k in self.coins_member if k not in seen and self.coins_member[k] > 0), key=str)
        out = collections.OrderedDict()
        for k in order:
            n = self.names.display(("p", k))
            out[n] = out.get(n, 0) + self.coins_member.get(k, 0)
        return out

    def _party_names(self, main):
        """4.8: partideki oyuncular (sen hariç): Party War Board'dan okunanlar, yoksa 'Parti üyeleri' ayarı."""
        if not self.party_known():
            return []
        if self.party_keys:
            return [self.names.display(("p", k)) for k in self.party_keys]
        return [n for n in (self.names.manual or []) if not core.same_player(n, main)]

    def _prices(self):
        """Kazanç hesabında kullanılan birim değerler. 4.8: 'kazanca dahil değil' işaretli eşyalar girmez."""
        db = self.itemdb
        p = {n: v["price"] for n, v in db.items.items() if v.get("price") and not v.get("noearn")}
        p.update({n: v for n, v in (self.market_item_prices or {}).items() if not db.noearn(n)})
        return p

    def new_tur(self, reason="elle", auto=False, sold=None, learn=False):
        """Yeni tur: önceki tur kapanır (geçmişte kalır), ekran bundan sonrasını gösterir. Parti üyeleri sıfırlanmaz."""
        now = time.time()
        with self.lock:
            prev = self._tur_summary(now, self._prices())
            g0, g1 = self._tur_gold0, self.gold.get("now")
            if sold is None:
                sold = max(0, (g1 - g0) - prev["coins"]) if g0 is not None and g1 is not None else 0
            prev.update(end=now, reason=reason, sold=sold)
            self.turs.append(prev)
            self._tur_undo = (self.tur_start, self._tur_gold0, now)
            self.tur_start, self._tur_gold0 = now, g1
            self._gain_from = now
            self._sell_cand = None
            self._inv_ref = self.inv.get("used") if self.inv.get("visible") else None
            if learn and self.pos and not self._near_slot(*self.pos):        # 4.8: slotta satış town öğretmez
                z, x, y = self.pos
                if not any(core.same_zone(tz, z) and abs(tx - x) + abs(ty - y) <= 80 for tz, tx, ty in self.town_list()):
                    spots = [s for s in (self.cfg.get("town_spots") or "").split(";") if s.strip()]
                    spots.append("%s:%d,%d" % (z, x, y))
                    self.cfg["town_spots"] = "; ".join(s.strip() for s in spots[-6:])
                    self.town_dirty = True
            self.version += 1
        mins = int((prev["end"] - prev["start"]) // 60)
        self.log("tur", "🛒 Yeni tur (%s) · önceki tur %d dk: %d drop, tahmini %s%s" % (
            {"satış": "eşyalar satıldı", "town": "town'da envanter boşaldı", "öldün": "öldükten sonra envanter boşaldı",
             "slottan uzakta": "slottan ayrılıp envanteri boşalttın", "elle": "elle"}.get(reason, reason),
            mins, prev["drops"], core.fmt_coin(prev["value"]),
            " · satışta altın +%s" % core.fmt_coin(sold) if sold else ""), "notice" if auto else "info")
        return prev

    def undo_tur(self):
        """Son yeni turu geri al (5 dk içinde)."""
        with self.lock:
            u = self._tur_undo
            if not u or time.time() - u[2] > 300 or not self.turs:
                return False
            self.turs.pop()
            self.tur_start, self._tur_gold0 = u[0], u[1]
            self._tur_undo = None
            self.version += 1
        self.log("tur", "Yeni tur geri alındı")
        return True

    def check_timers(self, now=None):
        now = now or time.time()
        mins = int(self.cfg.get("genie_minutes", 5) or 5)
        with self.lock:
            for who, g in self.genie.items():
                if g["stopped"] and not g["alarmed"] and now - g["stopped"] >= mins * 60:
                    g["alarmed"] = True
                    self._alarm("genie", "%s: Genie %d dakikadır kapalı" % (who, mins), self.on("genie_enabled"))
            self.state["genie"] = any(x["alarmed"] for x in self.genie.values())
            # 4.4: slot algılama (10 sn'de bir)
            if self.on("spot_auto") and now - self._slot_t >= 10:
                self._slot_t = now
                self._update_slot(now)
            # 4.4: KS — kazanç düştü ve yakında yabancı var
            if self.on("stranger_enabled") and self.cfg.get("stranger_mode", "ks") == "ks" and now - self._ks_t >= 5:
                self._ks_t = now
                self._check_ks(now)
            # 4.2: takılma — X dakikadır hiç coin/drop gelmedi (karakter takıldı, mob bitti, Genie durdu...)
            smin = int(self.cfg.get("stall_min", 10) or 10)
            if (self.on("stall_enabled") and not self.paused and not self.state["stall"]
                    and not self.state["game"] and now - self.last_gain_t >= smin * 60):
                self.state["stall"] = True
                self._alarm("takilma", "%d DAKİKADIR KAZANÇ YOK (coin/drop gelmedi) — karakter takılmış, mob bitmiş "
                                       "ya da Genie durmuş olabilir" % smin, True)

    def _gain_back(self):
        if self.state.get("stall"):
            self.state["stall"] = False
            self.log("takilma", "Kazanç yeniden geliyor")

    # --------------------------------------------- 4.2: kendi can/mana, ağırlık, pot
    def _low_alarm(self, key, low, high, kind, msg, ok_msg, need=2):
        """Ortak düşük/yüksek eşik mantığı: 'need' okuma üst üste düşükse uyar; 'high' olunca biter."""
        if low:
            self._lowcnt[key] += 1
            if self._lowcnt[key] >= need and not self.state[key]:
                self.state[key] = True
                self.log(kind, msg, "alarm")
        else:
            self._lowcnt[key] = 0
            if self.state[key] and high:
                self.state[key] = False
                self.log(kind, ok_msg)

    def process_self(self, frame):
        if not self.on("self_enabled"):
            return
        v = core.read_fracs(frame)
        if not v:
            return
        with self.lock:
            hp = v[0]
            mp = v[1] if len(v) > 1 else None
            self.self_st = {"hp": hp, "mp": mp, "t": time.time()}
            self.version += 1
            # 4.7.4: kendi can eşiği uyarısı kaldırıldı (kullanıcı isteği); can okunup gösterilmeye devam eder
            mthr = int(self.cfg.get("self_mp_pct", 0) or 0)
            if mthr and mp:
                pct = 100.0 * mp[0] / mp[1]
                self._low_alarm("self_mp", pct < mthr, pct >= mthr + 10, "mana",
                                "MANA AZ: %%%d (%d/%d)" % (pct, mp[0], mp[1]), "Mana düzeldi (%%%d)" % pct)

    def process_weight(self, frame):
        if not self.on("weight_enabled"):
            return
        v = core.read_fracs(frame, psm=7)
        if not v:
            return
        cur, mx = v[0]
        with self.lock:
            self.weight = (cur, mx)
            now = time.time()
            if self.weight_hist and cur < self.weight_hist[-1][1] - 20:
                self.weight_hist.clear()
            self.weight_hist.append((now, cur))
            self.version += 1
            lim = int(self.cfg.get("weight_pct", 95))
            pct = 100.0 * cur / mx
            self._low_alarm("weight", pct >= lim, pct < lim - 3, "agirlik",
                            "AĞIRLIK DOLMAK ÜZERE: %%%d (%s/%s)" % (pct, cur, mx), "Ağırlık azaldı (%%%d)" % pct)

    def _pot_eta(self, name, n, every, now):
        """(saatlik kullanım, kalan sn). Kullanım süresi bilinen (Wolf=2 dk, Genie=120 dk): adet × süre;
        diğerleri: ölçülen tüketim hızından."""
        m = every.get(name.lower())
        if m:
            return 60.0 / m, n * m * 60.0
        return trend_eta(self.pot_hist[name], now, 0, rising=False)

    def _pot_confirm(self, name, v):
        """Okunan pot adedinin kabulü (yanlış okumaya karşı):
        - olağan tüketim (en fazla %15 + 2 adet azalma, ör. 100 -> 99) hemen kabul edilir: pot sürekli azalırken
          art arda aynı değer gelmeyebilir (4.3 düzeltmesi: eskiden sayı eski değerde takılı kalıyordu);
        - artış (pot alımı) ve diğer değişimler art arda 2 kez aynı okunmalı;
        - büyük sıçrama (yarısından aza düşme ya da 3 katından fazla artma, ör. 81 -> 8) art arda 3 kez.
        Dönüş: şu an kabul edilmiş değer (henüz yoksa None)."""
        cur = self.pots.get(name)
        if v == cur:
            self._pot_cand.pop(name, None)
            return cur
        if cur is not None and cur * 0.85 - 2 <= v < cur:
            self._pot_spent(name, cur - v)
            self.pots[name] = v
            self._pot_cand.pop(name, None)
            return v
        cv, cnt = self._pot_cand.get(name, (None, 0))
        cnt = cnt + 1 if cv == v else 1
        self._pot_cand[name] = (v, cnt)
        jump = cur is not None and (v < cur * 0.5 or v > max(cur, 1) * 3)
        if cnt >= (3 if jump else 2):
            if cur is not None and v > cur:
                self.pot_hist[name].clear()              # pot alındı: tüketim hızı yeniden ölçülsün
            elif cur is not None and v < cur and not jump:
                self._pot_spent(name, cur - v)           # 4.6: büyük sıçrama (bankaya koyma, okuma hatası) sayılmaz
            self.pots[name] = v
            self._pot_cand.pop(name, None)
            return v
        return cur

    def _pot_spent(self, name, n):
        if n > 0 and not self.paused:
            self.pots_used[name] += n
            self.pot_use_log.append((time.time(), name, n))

    def pot_prices(self):
        """4.6: pot fiyatları {'1920 mp': 1500, ...}. 4.6.4: pazar fiyatları (takip başında sabitlenir) +
        ayardaki fiyatlar (elle yazılan önceliklidir)."""
        pr = dict(self.market_prices or {})
        pr.update(core.parse_thresholds(self.cfg.get("pots_price", "")))
        return pr

    def pots_used_between(self, a, b):
        """4.6.6: [a, b) aralığında harcanan adetler {pot adı: adet} (slot kaydı için)."""
        out = collections.Counter()
        for t, k, n in self.pot_use_log:
            if a <= t < b:
                out[k] += n
        return dict(out)

    def pot_cost(self, a=None, b=None):
        """Harcanan potların değeri (a-b zaman aralığında; verilmezse tamamı)."""
        pr = self.pot_prices()
        if not pr:
            return 0
        if a is None:
            return sum(n * pr.get(k.lower(), 0) for k, n in self.pots_used.items())
        return sum(n * pr.get(k.lower(), 0) for t, k, n in self.pot_use_log if a <= t < b)

    def process_pots(self, frame):
        """4.2: 'potlar' klasöründeki pot simgeleri TÜM karede aranır (bölge çizmek gerekmez), adetleri okunur.
        Envanter kapalıysa potlar görünmez: son okunan değerler kalır."""
        if not self.on("pots_enabled"):
            return
        if self.pot_reader is None:
            self.pot_reader = detectors.PotReader(core.POT_DIRS)
        res = self.pot_reader.read(frame)
        seen = {k: v for k, v in res.items() if v is not None}
        if not seen:
            return
        now = time.time()
        with self.lock:
            for name in res:
                self.pots.setdefault(name, None)
            accepted = {}
            rebase = getattr(self.pot_reader, "rebase", None) or set()
            for name, v in seen.items():
                if name in rebase:
                    # 4.8: bir yığın uzun süre görünmedi (pencere örttü / çanta kapandı): yeni toplam harcama
                    # sayılmadan alınır; yığın yeniden görününce artış da pot alımı gibi kabul edilir
                    self.pots[name] = v
                    self._pot_cand.pop(name, None)
                    self.pot_hist[name].clear()
                    accepted[name] = v
                    continue
                n = self._pot_confirm(name, v)
                if n is not None:
                    accepted[name] = n
            # 4.6.3: biten eşyanın slotu envanterden kalkar (ör. son Genie Hammer): 0 sayılır, son adetler harcama.
            # 4.6.7: yalnızca son görüldüğü slot gerçekten BOŞSA (art arda 2 okuma, ~20 sn). Slotun üstü örtülüyse
            # (araç ipucu, başka pencere) eski değer kalır (4.6.3-4.6.6'da '0 kaldı' diye yanlış uyarıyordu).
            gone = getattr(self.pot_reader, "gone", None)
            if gone is not None:
                for name in res:
                    if name in gone and self.pots.get(name):
                        self._pot_absent[name] += 1
                        if self._pot_absent[name] >= self.POT_GONE_READS:
                            n = self._pot_confirm(name, 0)
                            if n is not None:
                                accepted[name] = n
                    else:
                        self._pot_absent[name] = 0
            self.pots_t = time.time()
            self.version += 1
            for name, n in accepted.items():
                self.pot_hist[name].append((now, n))
            # 4.8: pot eşiği ve 'bitmeden uyar' kaldırıldı (kullanıcı isteği): potlar yalnız okunur / gösterilir
            self.state["pot"] = False

    POT_GONE_READS = 2          # 4.6.7: slotu art arda bu kadar okuma boş olan pot bitti sayılır (~10 sn'de bir okunur)

    # ------------------------------------------- 4.4: yakındaki yabancı oyuncular
    def known_players(self):
        """Tanıdık sayılanlar: kendin, parti üyeleri (tablo / drop satırları / ayar), ayardaki tanıdıklar,
        takip başında etrafta olanlar."""
        with self.lock:
            out = [self.main_display()] if self.main_key else []
            out += core.split_names(self.cfg.get("stranger_known", ""))
            out += core.split_names(self.cfg.get("party_members", ""))
            for sp in self.names.party.spell.values():
                out += list(sp)
            out += self.near_learned
            return out

    def is_known(self, name, known=None):
        known = self.known_players() if known is None else known
        return any(core.same_player(name, k) for k in known)

    @staticmethod
    def _find(name, d):
        for k in d:
            if core.same_player(name, k):
                return k
        return None

    def process_nearby(self, frame):
        """Sol alttaki 'Location' listesini okur; tanımadığın biri yakına gelince (2 okuma üst üste) uyarır.
        Liste görünmüyorsa (sekme kapalı / pencere küçük) hiçbir şey değişmez."""
        if not self.on("stranger_enabled"):
            return
        names = self.nearby_reader.read(frame)
        if not names:
            return
        now = time.time()
        learn = int(self.cfg.get("stranger_learn_sec", 60) or 0)
        repeat = float(self.cfg.get("stranger_repeat_min", 10) or 0) * 60
        with self.lock:
            self.nearby, self.nearby_t = names, now
            self.version += 1
            known = self.known_players()
            if self._near_learn_end is None:
                self._near_learn_end = now + learn
            if now < self._near_learn_end:                   # başlangıç: etrafta olanlar tanıdık
                for n in names:
                    if not self.is_known(n, known):
                        self.near_learned.append(n)
                        known.append(n)
                return
            if self._near_learn_end and self.near_learned:
                self.log("yabanci", "Takip başlarken etrafta olanlar tanıdık sayıldı: %s" % ", ".join(self.near_learned))
            self._near_learn_end = 0.0                        # öğrenme bitti (bir kez yazılır)
            strangers = [n for n in names if not self.is_known(n, known)]
            cnt = {}
            for n in strangers:                              # tek okumalık OCR hatası uyarı çaldırmasın
                k = self._find(n, self._near_cnt)
                cnt[n] = (self._near_cnt.get(k, 0) if k else 0) + 1
            self._near_cnt = cnt
            sure = [n for n, c in cnt.items() if c >= 2]
            new = []
            for n in sure:
                k = self._find(n, self._near_alerted)
                if k is None or now - self._near_alerted[k] >= repeat:
                    new.append(n)
                if k is not None:
                    del self._near_alerted[k]
                self._near_alerted[n] = now
            self.strangers = sure
            self.state["stranger"] = bool(sure)
            # kalabalık spotta art arda mesaj gelmesin: iki uyarı arasında en az 'gap'; arada gelenler biriktirilir
            gap = float(self.cfg.get("stranger_gap_min", 2) or 0) * 60
            self._near_pending = [n for n in self._near_pending if n in sure] + new
            if not self._near_pending or now - self._near_last < gap:
                return
            new, self._near_pending, self._near_last = self._near_pending, [], now
            if new:
                others = [x for x in sure if x not in new]
                every = self.cfg.get("stranger_mode", "ks") == "all"
                self.log("yabanci", "%s: %s  (etrafta %d kişi%s)" % (
                    "YABANCI OYUNCU YAKINDA" if every else "Yakına yabancı geldi", ", ".join(new), len(names),
                    "; diğer yabancılar: " + ", ".join(others) if others else ""), "alarm" if every else "info")

    # ------------------------------------------------- 4.4: konum ve slot
    def process_pos(self, frame):
        """Sol üstteki konumu okur. Tek bir yanlış okuma ('97, 14') sayılmasın: kabul edilen son konuma ya da bir
        önceki okumaya yakınsa (art arda iki tutarlı okuma: yürürken de, ışınlanınca da) kabul edilir."""
        if not self.on("spot_auto"):
            return
        p = core.read_pos(frame)
        if not p or not (0 < p[1] < 5000 and 0 < p[2] < 5000):
            return
        now = time.time()

        def close(a):
            return a and core.same_zone(a[0], p[0]) and abs(a[1] - p[1]) + abs(a[2] - p[2]) <= 60

        with self.lock:
            ok = close(self.pos) or close(self._pos_cand)
            self._pos_cand = p
            if not ok:
                return
            self.pos = p
            self._pos_hist.append((now, p[0], p[1], p[2]))
            self.version += 1

    def _slot_name_for(self, zone, x, y):
        R = int(self.cfg.get("slot_radius", 150))
        best = None
        for name, z, sx, sy in core.parse_slots(self.cfg.get("slots", "")):
            dd = ((sx - x) ** 2 + (sy - y) ** 2) ** 0.5
            if core.same_zone(z, zone) and dd <= R and (best is None or dd < best[0]):
                best = (dd, name)
        return best[1] if best else None

    def _new_slot(self, zone, x, y, now):
        """Bilinmeyen yer: ad = orada kesilen mobun adı ('Uruk Tron', aynı mobun ikinci yeri 'Uruk Tron 2').
        Adı Ayarlar > Slotlar'dan değiştirilebilir."""
        slots = core.parse_slots(self.cfg.get("slots", ""))
        used = {s[0].casefold() for s in slots}
        mobs = collections.Counter(m for t, m in self._mob_hist if now - t <= 900)
        base = mobs.most_common(1)[0][0] if mobs else zone
        name, i = base, 2
        while name.casefold() in used:
            name = "%s %d" % (base, i)
            i += 1
        slots.append((name, zone, x, y))
        self.cfg["slots"] = core.format_slots(slots)
        self.slots_dirty = True
        return name

    def _farm_events(self, a, b):
        """4.8: [a, b] aralığında kesilen mob sayısı (slot algılama için). Coin satırı her mob için gelir; coin
        vermeyen moblarda (ör. seviyesi çok düşük mob) coin satırı hiç gelmez, o zaman kendi aldığın eşyalar sayılır
        (1,5 sn içinde gelenler tek mob). Eskiden yalnız coin sayıldığı için bu yerler hiç slot olmuyordu."""
        kills = sum(1 for t in self.kill_times if a <= t <= b)
        loot, nxt = 0, None
        for t in reversed(self.loot_times):
            if t < a:
                break
            if t <= b and (nxt is None or nxt - t > 1.5):
                loot += 1
            if t <= b:
                nxt = t
        return max(kills, loot)

    def _update_slot(self, now):
        """Son 3 dk'da hep aynı yerdeysen (yarıçap içinde) ve mob kestiysen burası bir slottur. Kasabaya gidiş
        gibi mob kesilmeyen yerler slot sayılmaz; o süre mevcut slotta kalır."""
        # ilk slot 90 sn'de (Spot kutusu çabuk dolsun); slot değişimi 3 dk (kısa yürüyüşler slot değiştirmesin)
        win = 90 if self.slot is None else 180
        pts = [p for p in self._pos_hist if now - p[0] <= win]
        if len(pts) < 6 or now - pts[0][0] < win * 0.6:
            return
        zone = collections.Counter(p[1] for p in pts).most_common(1)[0][0]
        xs = sorted(p[2] for p in pts if p[1] == zone)
        ys = sorted(p[3] for p in pts if p[1] == zone)
        if len(xs) < 0.8 * len(pts):
            return
        mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
        R = int(self.cfg.get("slot_radius", 150))
        far = sum(1 for p in pts if p[1] != zone or abs(p[2] - mx) + abs(p[3] - my) > R)
        if far > 0.2 * len(pts):
            return                                            # yürüyor / yer değiştiriyor
        # yalnızca BU YERE vardıktan sonra kesilen moblar (kasabaya gelmeden önceki kesimler kasabayı slot yapmasın)
        arrived = next((p[0] for p in pts if p[1] == zone and abs(p[2] - mx) + abs(p[3] - my) <= R), now)
        if self._farm_events(arrived, now) < (2 if self.slot is None else 3):
            return                                            # burada mob kesilmiyor (kasaba, bekleme)
        name = self._slot_name_for(zone, mx, my)
        if name is None:
            name = self._new_slot(zone, mx, my, now)
        if name == self.slot:
            return
        prev = self.slot
        # slota geçiş: bu yerde ilk görüldüğün an (ilk slot: takibin başı)
        start = self.started if prev is None else arrived
        self.slot = name
        self.slot_segs.append({"name": name, "start": start, "zone": zone, "x": mx, "y": my})
        if self.on("spot_auto"):
            self.cfg["spot"] = name
        self.version += 1
        self.log("bilgi", ("Slot: %s (%s %d, %d)" % (name, zone, mx, my)) if prev is None else
                 "Slot değişti: %s → %s (%s %d, %d)" % (prev, name, zone, mx, my))

    def slot_stats(self, prices=None, main=None):
        """Slot başına: süre, mob, coin, eşyalar, kazanç (rapor ve geçmiş için)."""
        segs = self.slot_segs
        if not segs:
            return []
        end_all = self.ended or time.time()
        total = max(1.0, end_all - self.started)
        act = self.active_seconds()
        prices = prices or {}
        main = main or self.main_display()
        out = []
        for i, g in enumerate(segs):
            a = g["start"]
            b = segs[i + 1]["start"] if i + 1 < len(segs) else end_all
            kills = sum(1 for t in self.kill_times if a <= t < b)
            coins = sum(c for t, c in self.coin_log if a <= t < b)
            items = collections.defaultdict(collections.Counter)
            for t, who, label in self.drop_log:
                if a <= t < b and not self.itemdb.junk(label):
                    items[who][label] += 1
            val_main = coins + sum(c * prices.get(l, 0) for l, c in items.get(main, {}).items())
            # 4.8: üyelerin coini (her biri katıldığından beri) slotlara senin coinin oranında dağıtılır
            share = sum(self.coins_member.values()) / float(self.coins) if self.coins and self.coins_shared else 0
            val_all = coins * (1 + share) + sum(c * prices.get(l, 0) for ctr in items.values() for l, c in ctr.items())
            # 4.8: üyelerin coin payı bu slota da senin coinin oranında (gün / hafta özetinde diğer hesaplar için)
            mc = {n: int(round(c * coins / float(self.coins))) for n, c in self._member_coins().items()
                  if c} if self.coins and self.coins_shared else {}
            out.append({"name": g["name"], "start": a, "end": b, "sec": int(act * (b - a) / total),
                        "pot_cost": self.pot_cost(a, b), "pots_used": self.pots_used_between(a, b),
                        "zone": g["zone"], "x": g["x"], "y": g["y"], "kills": kills, "coins": coins,
                        "items": {w: dict(c) for w, c in items.items()}, "value_main": val_main, "value_total": val_all,
                        "member_coins": mc})
        return out

    def slot_hours(self, seg):
        """Geçmiş/Analiz için bir slotun saat saat coin / mob / eşyaları (hours_detail biçiminde)."""
        a, b = seg["start"], seg["end"]
        n = int((b - a) // 3600) + 1
        hours = [{"coin": 0, "kills": 0, "items": {}} for _ in range(n)]
        for t, c in self.coin_log:
            if a <= t < b:
                hours[int((t - a) // 3600)]["coin"] += c
        for t in self.kill_times:
            if a <= t < b:
                hours[int((t - a) // 3600)]["kills"] += 1
        for t, who, label in self.drop_log:
            if a <= t < b and not self.itemdb.junk(label):
                d = hours[int((t - a) // 3600)]["items"].setdefault(who, {})
                d[label] = d.get(label, 0) + 1
        return hours

    def ks_rate(self, now=None):
        """KS için mob hızı: (son pencerede kesilen, normal hızla beklenen). Normal hız: pencereden önceki en çok
        60 dakika 5'er dakikalık dilimlere bölünüp dilimlerin MEDYANından (önceki bir KS / ölüm gibi kısa bir düşüş
        normali aşağı çekmesin). En az 30 dk veri gerekir; yoksa None (takibin ilk ~45 dk'sı)."""
        now = now or time.time()
        W = int(self.cfg.get("ks_window_min", 15) or 15) * 60
        C = 300
        b1 = now - W
        n = min(12, int((b1 - self.started) // C))
        if n < 6:
            return None
        chunks = [0] * n
        recent = 0
        for t in self.kill_times:
            if b1 < t <= now:
                recent += 1
            elif t <= b1:
                i = int((b1 - t) // C)
                if i < n:
                    chunks[i] += 1
        if sum(chunks) < 30:
            return None
        chunks.sort()
        mid = n // 2
        med = chunks[mid] if n % 2 else (chunks[mid - 1] + chunks[mid]) / 2.0
        return recent, med * float(W) / C

    def recent_strangers(self, now=None, within=300):
        """Son 'within' saniyede yakında görülmüş yabancılar."""
        now = now or time.time()
        return [n for n, t in self._near_alerted.items() if now - t <= within]

    def _check_ks(self, now):
        r = self.ks_rate(now)
        pct = int(self.cfg.get("ks_drop_pct", 60)) / 100.0
        W = int(self.cfg.get("ks_window_min", 15) or 15)
        near = self.recent_strangers(now)
        busy = self.paused or self.state["dead"] or self.state["dc"] or self.state["game"]
        if not self.state["ks"]:
            # KS'de moblar yine kesilir, sadece daha az. Son 5 dk'da neredeyse hiç mob yoksa (kasabaya gidildi,
            # takıldı, öldü) bu KS değil, takılma uyarısının işi: hız 0'a inerken %60 bandından geçmesi alarm çaldırmasın.
            last5 = sum(1 for t in self.kill_times if now - 300 < t <= now) if r else 0
            alive = r and last5 >= 0.2 * r[1] * 300.0 / (W * 60)
            if r and near and not busy and alive and r[1] >= 10 and 0.2 * r[1] <= r[0] < pct * r[1]:
                self.state["ks"] = True
                self.log("yabanci", "KS OLABİLİR: son %d dk'da %d mob kesildi (normalde ~%d, %%%d düştü) — yakında "
                                    "yabancı: %s" % (W, r[0], round(r[1]), round(100 * (1 - r[0] / r[1])), ", ".join(near)),
                         "alarm")
        elif not r or busy:
            self.state["ks"] = False
        elif r[0] >= min(1.0, pct + 0.15) * r[1]:
            self.state["ks"] = False
            self.log("yabanci", "Kazanç normale döndü (son %d dk'da %d mob, normalde ~%d)" % (W, r[0], round(r[1])))
        elif not near:
            self.state["ks"] = False
            self.log("yabanci", "Yabancılar gitti (son %d dk'da %d mob, normalde ~%d)" % (W, r[0], round(r[1])))

    def add_known(self, names):
        """Telegram /tanidik ya da arayüzden: adları tanıdıklara ekler (ayar kaydı çağırana ait).
        names: 'Ad', 'Ad1, Ad2' ya da 'hepsi' (şu an yakındaki bütün yabancılar). Dönüş: eklenen adlar."""
        with self.lock:
            if (names or "").strip().lower() in ("hepsi", "tumu", "tümü", "all"):
                todo = list(self.strangers)
            else:
                todo = [n for n in (core._clean_name(x) for x in core.split_names(names)) if len(n) >= 3]
            cur = core.split_names(self.cfg.get("stranger_known", ""))
            for name in todo:
                if not any(core.same_player(name, k) for k in cur):
                    cur.append(name)
                self.strangers = [s for s in self.strangers if not core.same_player(s, name)]
                self._near_pending = [s for s in self._near_pending if not core.same_player(s, name)]
                for s in [s for s in self._near_alerted if core.same_player(s, name)]:
                    del self._near_alerted[s]
            self.cfg["stranger_known"] = ", ".join(cur)
            self.state["stranger"] = bool(self.strangers)
            self.version += 1
            return todo

    # --------------------------------------------------- parti can barları
    def process_party_hp(self, frame):
        if not self.on("hp_enabled") or not self.party_known():
            with self.lock:
                self.party_hp, self._hp_low, self._hp_alarmed = [], {}, set()
                self._hp_seen = {}
                self.state["hp"] = False
            return
        max_slots = max(2, min(8, max(self.party_now or 0, self.ref)))
        slots = self.hp.analyze(frame, max_slots)
        names = self.hp.read_names(frame, slots)
        now = time.time()
        with self.lock:
            # 4.6.9: uyarı durumu adla değil parti listesindeki SIRAYLA (slot) tutulur. Ad her karede farklı okunabiliyor
            # ('SamGG' / 'iSemGG'): eskiden her yeni yazım ayrı kişi sayılıp ölen üye için peş peşe uyarı geliyordu.
            # Bir slot birkaç kare görünmese de uyarısı sıfırlanmaz (30 sn); yalnız can düzelince biter.
            members = []
            manual = list(self.names.manual)
            for s in slots:
                slot = s["slot"]
                raw = names.get(slot)
                if manual:
                    # 4.7.1: 'Parti üyeleri' yazılıysa yalnız o adlar: OCR'lı ad en yakınına bağlanır, yeni kişi uydurulmaz
                    m = core.match_manual(raw, manual) if raw else None
                    if not s.get("bar", True) and m is None and slot not in self._hp_name:
                        continue
                    if m:
                        self._hp_name[slot] = m
                    who = self._hp_name.get(slot) or "Üye %d" % (slot + 1)
                else:
                    nk = self.names.resolve(raw, party_only=True, create=False) if raw else None
                    if not s.get("bar", True) and (nk is None or nk[0] != "p"):
                        continue                    # boş bar + partide olmayan ad: oyun dünyası, sayma
                    if nk is not None and nk[0] == "p":
                        who = self.main_display() if nk == self.main_key else self.names.display(nk)
                        self._hp_name[slot] = who
                    else:
                        who = self._hp_name.get(slot) or (self.names.display(nk) if nk else "Üye %d" % (slot + 1))
                self._hp_seen[slot] = now
                pct = int(round(s["pct"]))
                members.append({"name": who, "pct": pct, "watched": True, "low": False})
                # 4.7.4: parti can eşiği uyarısı kaldırıldı (kullanıcı isteği); barlar yalnız Parti sekmesinde gösterilir
            for slot in list(self._hp_seen):
                if now - self._hp_seen[slot] > 30:          # 30 sn'dir görünmeyen slot (parti küçüldü)
                    self._hp_seen.pop(slot, None)
                    self._hp_low.pop(slot, None)
                    self._hp_alarmed.discard(slot)
            self.party_hp = members
            self.state["hp"] = False
            self.version += 1

    # ------------------------------------------------------------ parti
    def process_board(self, frame):
        n, idx = core.read_board(frame)
        now = time.time()
        with self.lock:
            self._apply_manual()
            if idx:
                keys = self.names.add_party([idx[k] for k in sorted(idx)])
                # 4.5: tablonun tamamı okunduysa (her satır bir kişi) parti üyeleri = bu satırlar (sen hariç)
                if keys and n == len(idx) == len(keys) and n >= 2:
                    mk = self.main_key[1] if self.main_key else None
                    me = self.main_display()
                    pk = [k for k in keys if k != mk and not core.same_player(self.names.display(("p", k)), me)]
                    if len(pk) == n - 1:
                        self.party_keys = pk
                        self._party_change(pk)
            self.party_hist.append(n)
            self.dbg["board"] = n
            h = list(self.party_hist)
            # OCR satır kaçırabilir ama olmayan satırı uyduramaz: son okumaların en büyüğü güvenilirdir
            self.party_now = max(h[-3:])
            self.version += 1
            if len(h) < 4:
                return
            if self.ref_auto:
                if not self.ref:
                    # 4.1.1: tek bir hatalı okuma referansı belirlemesin: son 5 okumanın en az 3'ünde aynı sayı
                    if len(h) >= 5:
                        val, cnt = collections.Counter(h[-5:]).most_common(1)[0]
                        if val >= 2 and cnt >= 3:             # partide en az 2 kişi olur; 1 = okuma hatası
                            self.ref = val
                            self.log("parti", "Referans parti sayısı: %d" % self.ref)
                    return
                if min(h[-4:]) > self.ref and min(h[-4:]) >= 2:
                    self.ref = min(h[-4:])
                    self.log("parti", "Partiye katılım: yeni referans %d" % self.ref)
            if not self.ref:
                return
            # 4.1.1: 4 değil 6 okuma (~10 sn) boyunca hep düşükse gerçekten azalmıştır. Tablo birkaç saniye
            # okunamayınca (üstüne bir şey gelmesi, satırın renk değiştirmesi) sahte uyarı çıkıyordu.
            if len(h) < 6:
                return
            cur = max(h[-6:])
            # 4.1.1: Uyarı 4 düşük okumayla başlıyor ama tek bir normal okumayla bitiyordu. Tablonun bir satırı
            # aralıklı okunamayınca uyarı dakikada birkaç kez açılıp kapanıyor (gecede 114 sahte uyarı) ve
            # 120 sn'lik 'yeni referans' sayacı hep sıfırlanıyordu. Artık bitmesi için de ~5 sn kesintisiz
            # normal okuma gerekiyor; aynı düşüş 10 dk içinde tekrar ederse yeniden alarm çalınmıyor.
            if not self.state["party_low"]:
                if cur < self.ref:
                    self.state["party_low"] = True
                    self._low_since = now
                    if cur == 0:
                        msg = "Parti tablosu görünmüyor (parti dağıldı ya da pencere kapandı)"
                    else:
                        msg = "Parti %d → %d kişi (azaldı)" % (self.ref, cur)
                    key, last_t = self._party_alarm
                    if key == (self.ref, cur) and now - last_t < 600:
                        # okuma gidip geliyor: pencere her tekrarda uzar, yalnızca ilk tekrar listeye yazılır
                        self._party_alarm = (key, now)
                        self._party_silent = True
                        self.dbg["party_flap"] = self.dbg.get("party_flap", 0) + 1
                        if not self._party_flap_logged:
                            self._party_flap_logged = True
                            self.log("parti", msg + " — tekrar ediyor (tablo okuması gidip geliyor); "
                                              "10 dk sakin kalana kadar yeniden alarm çalınmayacak")
                    else:
                        self._party_alarm = ((self.ref, cur), now)
                        self._party_silent = False
                        self._party_flap_logged = False
                        self._alarm("parti", msg, self.on("alarm_party"))
                return
            if min(h[-4:]) >= self.ref:                     # ~5 sn kesintisiz normal
                self.state["party_low"] = False
                if not self._party_silent:
                    self.log("parti", "Parti sayısı normale döndü (%d)" % self.ref)
            elif self.ref_auto and now - self._low_since > 120:
                self.state["party_low"] = False
                if cur >= self.ref:                          # okuma gidip geliyor ama sayı aslında tam
                    if not self._party_silent:
                        self.log("parti", "Parti sayısı normale döndü (%d)" % self.ref)
                elif cur >= 2:
                    self.log("parti", "Parti %d kişiyle devam ediyor, yeni referans %d" % (cur, cur))
                    self.ref = cur
                else:
                    self.log("parti", "Partisiz (solo) devam ediliyor")
                    self.ref = 0
                    self.party_hp, self._hp_low, self._hp_alarmed = [], {}, set()
                    self.state["hp"] = False

    def _party_change(self, pk):
        """4.6: Parti üyeleri ad ad değiştiyse bildir (katılan / ayrılan). Okuma hatasına karşı yeni küme
        art arda 3 tam okumada aynı çıkmalı. İlk okuma sadece kaydedilir."""
        cur = frozenset(pk)
        if self._party_seen is None:
            self._party_seen = cur
            for k in cur:                     # 4.8: ilk okunan üyeler takip başından beri partide sayılır
                self.coins_member[k] = self.coins_shared
            return
        if cur == self._party_seen:
            self._party_cand = (None, 0)
            return
        cand, cnt = self._party_cand
        cnt = cnt + 1 if cand == cur else 1
        self._party_cand = (cur, cnt)
        if cnt < 3:
            return
        joined = [self.names.display(("p", k)) for k in pk if k not in self._party_seen]
        left = [self.names.display(("p", k)) for k in self._party_seen if k not in cur]
        prev, t_prev, c_prev = self._party_last
        now = time.time()
        old = self._party_seen
        self._party_last = (old, now, self.coins_shared)
        self._party_seen = cur
        self._party_cand = (None, 0)
        if prev is not None and cur == prev and now - t_prev < 120:
            # 4.8: o arada gelen coin yanlış kişilere yazıldı: geri al (okunmayan üye kaybetmez, uydurma ad almaz)
            d = self.coins_shared - c_prev
            for k in cur - old:
                self.coins_member[k] += d
            for k in old - cur:
                self.coins_member[k] -= d
                if self.coins_member[k] <= 0:
                    del self.coins_member[k]
            # 4.8: 2 dk içinde eski hâline döndü: okuma hatası (ad gidip geliyor), bildirim yok
            self.log("parti", "Parti okuması eski hâline döndü (%s) — okuma hatası sayıldı, bildirilmedi"
                     % ", ".join(sorted(joined + left, key=str.casefold)), "info")
            return
        size = len(pk) + 1
        parts = []
        if left:
            parts.append("Partiden ayrıldı: %s" % ", ".join(sorted(left, key=str.casefold)))
        if joined:
            parts.append("Partiye katıldı: %s" % ", ".join(sorted(joined, key=str.casefold)))
        if parts:
            self.log("parti", "%s — parti artık %d kişi (coin %d kişiye yazılıyor)" % (" · ".join(parts), size, size),
                     "notice" if self.on("party_change_enabled") else "info")

    # ------------------------------------------------------- ölüm / dc
    def process_alert(self, frame):
        # 4.8 hız: 2x yerine 1,5x (2 sn'de bir okunan en pahalı iş). 21 gerçek ölüm / DC görüntüsünün hepsi 1,25x'te
        # bile yakalandı, değerli drop karelerinde yanlış alarm yok; pay bırakmak için 1,5x.
        txt = core.ocr_text(core.prep_for_ocr(frame, 1.5), psm=6)
        dc, dead = core.alert_flags(txt)
        now = time.time()
        with self.lock:
            self._check_inventory(txt, now)
            for key, val, msg, opt in (("dc", dc, "BAĞLANTI KOPTU (disconnect)", "alarm_dc"),
                                       ("dead", dead, "KARAKTER ÖLDÜ", "alarm_dead")):
                if val:
                    self._pos[key] += 1
                    self._neg[key] = 0
                    if self._pos[key] >= 2 and not self.state[key]:
                        self.state[key] = True
                        if key == "dead":
                            self._dead_t = now                  # 4.7: ölüp town'da doğunca satış -> yeni tur
                        self._alarm(key, msg, self.on(opt))
                else:
                    self._neg[key] += 1
                    self._pos[key] = 0
                    # tek karelik okuma hatası durumu sıfırlamasın
                    if self.state[key] and self._neg[key] >= 3:
                        self.state[key] = False
                        self.log(key, msg.split(" (")[0] + " durumu sona erdi")

    def set_game_lost(self, lost):
        with self.lock:
            if lost and not self.state["game"]:
                self.state["game"] = True
                self._alarm("oyun", "OYUN PENCERESİ KAPANDI (oyun kapanmış ya da çökmüş olabilir)", self.on("alarm_game"))
            elif not lost and self.state["game"]:
                self.state["game"] = False
                self.log("oyun", "Oyun penceresi yeniden bulundu")
            if lost:
                self.log_reader.reset()
                self.chat_reader.reset()
                self.party_hist.clear()

    def read_main_name(self, frame):
        if self.main_fixed:
            return
        nm = core.read_hud(frame)
        if not nm:
            return
        with self.lock:
            first = self.main_key is None
            self.main_key = self.names.add_main(nm)
            self.version += 1
        if first:
            self.log("bilgi", "Karakter: %s" % self.main_display())

    def main_display(self):
        with self.lock:
            return self.names.display(self.main_key) if self.main_key else "Karakter"

    # ------------------------------------------------- eşya listesi
    def update_itemdb(self, db):
        """Eşyalar sekmesindeki değişiklikleri takip sürerken uygular; tanınmayan sayımları yeni adlara taşır."""
        with self.lock:
            self.itemdb = db
            self.itemsb.set_vocab(db.vocab())
            for ctr in self.items.values():
                for ik in [k for k in ctr if k[0] == "u"]:
                    c = self.itemsb.match_vocab(self.itemsb.display(ik))
                    if c:
                        ctr[("v", c)] += ctr.pop(ik)
            self.version += 1

    # ------------------------------------------------- 4.8: takibe devam (güncelleme / yeniden başlatma)
    STATE_VER = 1

    def export_state(self, now=None):
        """Takibin sürmesi için gereken her şey (JSON'a yazılabilir). Güncellemede kaydedilir; yeni süreç
        import_state ile kaldığı yerden sürdürür (rapor / geçmiş / 'Takip bitti' yalnız takip gerçekten bitince)."""
        now = now or time.time()
        with self.lock:
            main = self.main_display()
            items = []
            for nk, ctr in self.items.items():
                is_main = nk in (MAIN, self.main_key)
                who = main if is_main else self.names.display(nk)
                for ik, c in ctr.items():
                    if c:
                        items.append([who, is_main, self.itemsb.display(ik), int(c)])
            return {
                "v": self.STATE_VER, "saved": now, "main": main,
                "started": self.started, "active": self.active_seconds(now),
                "coins": self.coins, "coin_lines": self.coin_lines, "coin_cut": self.coin_cut, "coin_bad": self.coin_bad,
                "kills": self.kills, "kills_drop": self.kills_drop,
                "hourly_coin": {str(k): int(v) for k, v in self.hourly_coin.items()},
                "hourly_kills": {str(k): int(v) for k, v in self.hourly_kills.items()},
                "items": items,
                "drop_log": [list(x) for x in self.drop_log],
                "kill_times": list(self.kill_times), "coin_log": [list(x) for x in self.coin_log],
                "loot_times": list(self.loot_times),
                "coins_shared": self.coins_shared,
                "coins_member": {self.names.display(("p", k)): int(c) for k, c in self.coins_member.items() if c},
                "pots_used": {k: int(n) for k, n in self.pots_used.items() if n},
                "pot_use_log": [list(x) for x in self.pot_use_log],
                "gold_start": self.gold.get("start"),
                "events": [list(e) for e in self.events],
                "mobs": dict(self.mobs),
                "slot_segs": [dict(g) for g in self.slot_segs], "slot": self.slot,
                "turs": [dict(t) for t in self.turs], "tur_start": self.tur_start,
                "carried": list(self.carried),
            }

    def _key_for(self, who, is_main):
        """Kayıttaki görünen ad -> kişi anahtarı (sen ya da parti üyesi)."""
        if is_main or (who and who == self.main_display()):
            return self.main_key or MAIN
        k = self.names.find(who)
        if k:
            return k
        keys = self.names.add_party([who])
        return ("p", keys[0]) if keys else None

    def import_state(self, st, now=None):
        """export_state'in (ya da geçmiş kaydından kurulan durumun) sürdürülmesi. Aradaki süre (güncelleme,
        yeniden açılış) duraklama sayılır: aktif süre kaldığı yerden devam eder."""
        now = now or time.time()
        with self.lock:
            self.started = float(st["started"])
            self.paused_total = max(0.0, (now - self.started) - float(st.get("active") or 0))
            self.ended = None
            for k in ("coins", "coin_lines", "coin_cut", "coin_bad", "kills", "kills_drop", "coins_shared"):
                setattr(self, k, int(st.get(k) or 0))
            self.hourly_coin = collections.Counter({int(k): int(v) for k, v in (st.get("hourly_coin") or {}).items()})
            self.hourly_kills = collections.Counter({int(k): int(v) for k, v in (st.get("hourly_kills") or {}).items()})
            self.items = collections.defaultdict(collections.Counter)
            for who, is_main, label, c in st.get("items") or []:
                nk, ik = self._key_for(who, is_main), self.itemsb.resolve(label)
                if nk and ik:
                    self.items[nk][ik] += int(c)
            self.drop_log = collections.deque((tuple(x) for x in st.get("drop_log") or []), maxlen=self.drop_log.maxlen)
            self.kill_times = collections.deque(st.get("kill_times") or [], maxlen=self.kill_times.maxlen)
            self.coin_log = collections.deque((tuple(x) for x in st.get("coin_log") or []), maxlen=self.coin_log.maxlen)
            self.loot_times = collections.deque(st.get("loot_times") or [], maxlen=self.loot_times.maxlen)
            self.coins_member = collections.Counter()
            for n, c in (st.get("coins_member") or {}).items():
                nk = self._key_for(n, False)
                if nk and nk[0] == "p":
                    self.coins_member[nk[1]] += int(c)
            self.pots_used = collections.Counter({k: int(n) for k, n in (st.get("pots_used") or {}).items()})
            self.pot_use_log = collections.deque((tuple(x) for x in st.get("pot_use_log") or []),
                                                 maxlen=self.pot_use_log.maxlen)
            if st.get("gold_start") is not None:
                self.gold["start"] = int(st["gold_start"])          # şimdiki altın yeniden okunur
            self.events = [list(e) for e in st.get("events") or []]
            self.mobs = collections.Counter(st.get("mobs") or {})
            self.slot_segs = [dict(g) for g in st.get("slot_segs") or []]
            self.slot = st.get("slot")
            if self.slot and self.on("spot_auto"):
                self.cfg["spot"] = self.slot
            self.turs = [dict(t) for t in st.get("turs") or []]
            # 4.8: 'Bu tur' görünümü tur_start'tan sonrasını gösterir. Biten tur yoksa tur takibin tamamıdır: tur_start
            # = takibin başı (eskiden yeniden açılış anında kalıyordu, ekranda yalnız ondan sonrası görünüyordu)
            self.tur_start = float(st["tur_start"]) if self.turs and st.get("tur_start") else self.started
            self.carried = list(st.get("carried") or [])
            self.last_gain_t = now
            self.version += 1

    def finish(self):
        with self.lock:
            if self.paused:
                self.resume()
            self.ended = time.time()
            self._flush_pending(float("inf"))

    def active_alarms(self):
        """Şu an süren ve açık olan uyarılar (arayüz ve durum dosyası için)."""
        m = [("dc", "alarm_dc", "Bağlantı koptu"), ("dead", "alarm_dead", "Karakter öldü"),
             ("party_low", "alarm_party", "Parti azaldı"), ("game", "alarm_game", "Oyun penceresi kapalı"),
             ("genie", "genie_enabled", "Genie kapalı"), ("inv", "inv_enabled", "Envanter dolu"),
             ("stall", "stall_enabled", "Kazanç yok (takılma)"),
             ("self_mp", "self_enabled", "Mana az"), ("weight", "weight_enabled", "Ağırlık dolu"),
             ("ks", "stranger_enabled", "KS olabilir (kazanç düştü)")]
        with self.lock:
            out = [txt for k, opt, txt in m if self.state.get(k) and self.on(opt)]
            if self.state.get("stranger") and self.on("stranger_enabled") and self.cfg.get("stranger_mode") == "all":
                out.append("Yakında yabancı oyuncu")
            return out

    def snapshot(self):
        """Arayüz/rapor için kilit altında alınmış kopya."""
        with self.lock:
            main = self.main_display()
            items = collections.OrderedDict()
            unknown = set()
            junk = 0
            for nk, ctr in self.items.items():
                disp = main if nk in (MAIN, self.main_key) else self.names.display(nk)
                d = items.setdefault(disp, collections.Counter())
                for ik, c in ctr.items():
                    label = self.itemsb.display(ik)
                    if ik[0] == "v" and self.itemdb.junk(label):
                        junk += c
                        continue
                    d[label] += c
                    if ik[0] == "u":
                        unknown.add(label)
            prices = self._prices()          # 4.6.9: pazardan (takip başında sabitlenir) · 4.8: hariç tutulanlar yok
            items = collections.OrderedDict((n, c) for n, c in items.items() if c or n == main)
            # 4.5: partide coin ortak: tablodaki her üyeye senin partideyken aldığın coin de yazılır
            # 4.8: ama yalnız partiye katıldığı andan itibaren (sonradan gelen sıfırdan başlar)
            mcoin = self._member_coins() if self.coins_shared else collections.OrderedDict()
            members = list(mcoin)
            for m in members:
                items.setdefault(m, collections.Counter())
            value = {n: sum(c * prices.get(i, 0) for i, c in ctr.items()) for n, ctr in items.items()}
            value[main] = value.get(main, 0) + self.coins
            for m, c in mcoin.items():
                value[m] = value.get(m, 0) + c
            size = max(self.ref, self.party_now or 0) if self.party_known() else 1
            # tabloda adı okunamayan üyeler de coin alır: toplam = herkesin değeri + adsız üyelerin coini
            unnamed = max(0, size - 1 - len(self._party_seen or ())) if self.coins_shared else 0
            me = self.genie.get(main)
            return {
                "version": self.version, "main": main, "coins": self.coins,
                "coin_lines": self.coin_lines, "coin_bad": self.coin_bad,
                "items": items, "unknown": unknown, "prices": prices,
                "party_names": self._party_names(main),                # 4.8: Ana ekrandaki Parti kartı
                "coin_recent": list(self.coin_log)[-40:],              # 4.8: canlı olaylarda 'Picked up X Coins'
                "noearn": sorted(n for n, v in self.itemdb.items.items() if v.get("noearn")),
                "value": value, "value_total": sum(value.values()) + unnamed * self.coins_shared,
                "value_me": value.get(main, 0),
                "coins_shared": self.coins_shared, "party_members": members, "party_size": size,
                "coins_party": self.coins + sum(mcoin.values()) + self.coins_shared * unnamed,
                "coins_member": dict(mcoin),                           # 4.8: üye başına (katıldığından beri)
                "state": dict(self.state), "active": self.active_alarms(),
                "party_now": self.party_now, "ref": self.ref, "party_hp": [dict(m) for m in self.party_hp],
                "genie": {k: dict(v) for k, v in self.genie.items()}, "my_genie": dict(me) if me else None,
                "events": [list(e) for e in self.events], "dbg": dict(self.dbg),
                "gaps": self.log_reader.gaps, "started": self.started, "ended": self.ended,
                "spot": self.cfg.get("spot", ""), "junk_hidden": junk,
                "paused": self.paused, "active_sec": self.active_seconds(), "inv": dict(self.inv),
                "solo": not self.party_known(),
                "drops": [d for d in self.drop_log if not self.itemdb.junk(d[2])][-800:],
                "drops_30": sum(1 for d in self.drop_log if d[0] >= time.time() - 1800 and not self.itemdb.junk(d[2])),
                "coins_30": sum(c for t, c in self.coin_log if t >= time.time() - 1800),          # 4.7: coin hızı kartı
                "value_30": self._value_since(time.time() - 1800, main, prices),       # 4.8: mini ekran 'son 30 dk'
                "hour_k": self._hour_block()[0],                                     # 4.8: mini ekran saatlik hedef
                "value_hour": self._value_since(self._hour_block()[1], main, prices),
                "hourly": self._hourly(prices),
                "gold_start": self.gold["start"], "gold_now": self.gold["now"],
                "gold_net": (self.gold["now"] - self.gold["start"])
                if self.gold["start"] is not None and self.gold["now"] is not None else None,   # 4.8: devamda ilk okumaya dek
                # 4.2
                "kills": self.kills, "mob": self.mobs.most_common(1)[0][0] if self.mobs else "",
                "kills_drop": self.kills_drop,                         # 4.8: eşyadan tahmin edilen mob
                "kills_hour": self._kills_recent(),
                "last_gain": self.last_gain_t, "self": dict(self.self_st), "weight": self.weight,
                "pots": dict(self.pots), "pots_t": self.pots_t,
                # 4.6: pot masrafı ve net kazanç (yalnızca senin potların, senin kazancından düşülür)
                "pots_used": dict(self.pots_used), "pot_cost": self.pot_cost(), "pot_prices": self.pot_prices(),
                "item_market": dict(self.market_item_prices or {}),
                "valuable_live": self._valuable_live(),               # 4.8: değerli eşyalar · canlı
                # 4.7: tur
                "tur_start": self.tur_start, "tur_n": len(self.turs) + 1, "turs": [dict(t) for t in self.turs],
                "tur_items": dict(self.tur_items(main)),
                "tur_coins": sum(c for t, c in self.coin_log if t >= self.tur_start),
                "tur_now": self._tur_summary(time.time(), prices),
                "tur_pot": self.pot_cost(self.tur_start, time.time() + 1),
                "tur_undo": bool(self._tur_undo and time.time() - self._tur_undo[2] <= 60),
                "net_me": value.get(main, 0) - self.pot_cost(),
                # 4.4
                "nearby": list(self.nearby), "nearby_t": self.nearby_t, "strangers": list(self.strangers),
                "ks_rate": self.ks_rate(),
                "pos": self.pos, "slot": self.slot,
                "slots": self.slot_stats(prices, main) if len(self.slot_segs) >= 2 else [],
                # 4.3: bitiş tahminleri: (saatlik hız, kalan sn) | None
                "pots_eta": {n: self._pot_eta(n, v, core.parse_thresholds(self.cfg.get("pots_every", ""), float),
                                              time.time()) for n, v in self.pots.items() if v is not None},
                "inv_eta": trend_eta(self.inv_hist, time.time(), self.inv.get("total") or 0, rising=True)
                if self.inv.get("total") else None,
                "weight_eta": trend_eta(self.weight_hist, time.time(),
                                        self.weight[1] * int(self.cfg.get("weight_pct", 95)) / 100.0, rising=True)
                if self.weight else None,
            }

    def _valuable_live(self):
        """4.8: değerli işaretli eşyaların bu oturumdaki canlı bilgisi:
        {ad: {'n', 'who': {kişi: adet}, 'last_t', 'last_who', 'kills_since' (son drop'tan / takip başından beri mob)}}"""
        names = {n for n, v in self.itemdb.items.items() if v.get("valuable")}
        out = {n: {"n": 0, "who": collections.Counter(), "last_t": None, "last_who": ""} for n in names}
        for t, who, label in self.drop_log:
            d = out.get(label)
            if d is not None:
                d["n"] += 1
                d["who"][who] += 1
                d["last_t"], d["last_who"] = t, who
        for d in out.values():
            if d["last_t"] is None:
                d["kills_since"] = self.kills
            else:
                k = 0
                for kt in reversed(self.kill_times):
                    if kt <= d["last_t"]:
                        break
                    k += 1
                d["kills_since"] = k
            d["who"] = dict(d["who"])
        return out

    def _kills_recent(self):
        """Son tam saatteki mob sayısı (saatlik dilimden)."""
        h = int((time.time() - self.started) // 3600)
        return self.hourly_kills.get(h, 0)

    def hours_detail(self):
        """Geçmiş/Analiz için: oturumun her saati -> coin ve kişi bazında eşya adetleri (değersizler hariç)."""
        with self.lock:
            n = int(((self.ended or time.time()) - self.started) // 3600) + 1
            hours = [{"coin": int(self.hourly_coin.get(i, 0)), "kills": int(self.hourly_kills.get(i, 0)), "items": {}}
                     for i in range(n)]
            for t, who, label in self.drop_log:
                i = int((t - self.started) // 3600)
                if 0 <= i < n and not self.itemdb.junk(label):
                    d = hours[i]["items"].setdefault(who, {})
                    d[label] = d.get(label, 0) + 1
            return hours

    def _hourly(self, prices):
        """Saat saat kazanç: coin + eşya değeri (oturumun başından itibaren)."""
        h = collections.Counter(self.hourly_coin)
        for t, _w, label in self.drop_log:
            if not self.itemdb.junk(label):
                h[int((t - self.started) // 3600)] += prices.get(label, 0)
        n = int((time.time() - self.started) // 3600) + 1
        return [h.get(i, 0) for i in range(n)]

    def status_dict(self, running=True):
        """durum.json: dışarıdan (ör. Claude) okunabilen canlı durum."""
        s = self.snapshot()
        now = time.time()
        return {
            "surum": core.VERSION, "guncelleme": datetime.datetime.now().isoformat(timespec="seconds"),
            "zaman": int(now), "calisiyor": running, "duraklatildi": s["paused"], "spot": s["spot"],
            "kaynak": s["dbg"].get("source"), "yakalama": s["dbg"].get("capture", ""),
            "uyari": s["dbg"].get("warn") or "",
            "oyun_kare_hizi": s["dbg"].get("fps_game", {}),
            "log_okuma": {k: self.log_reader.stats.get(k) for k in ("rows", "pitch", "align_fail", "late", "skipped", "ocr",
                                                                         "mem_veto")},
            "coin_satiri": self.coin_lines,
            "droptan_tahmini_mob": self.kills_drop,               # 4.8: coin gelmeyen moblar (eşyadan)
            "kesik_coin_satiri": self.coin_cut,                    # 4.8
            "ocr": dict(core.OCR_STATS),                           # 4.8: tesseract / önbellek
            "baslangic": datetime.datetime.fromtimestamp(s["started"]).isoformat(timespec="seconds"),
            "sure_sn": s["active_sec"],
            "aktif_uyarilar": s["active"],
            "durum": {"baglanti_koptu": s["state"]["dc"], "oldu": s["state"]["dead"],
                      "parti_azaldi": s["state"]["party_low"], "oyun_kapali": s["state"]["game"],
                      "genie_kapali": s["state"]["genie"], "envanter_dolu": s["state"]["inv"],
                      "can_dusuk": s["state"]["hp"]},
            "karakter": s["main"],
            "envanter": {"dolu": s["inv"]["used"], "toplam": s["inv"]["total"], "gorunur": s["inv"]["visible"]},
            "parti": {"solo": s["solo"], "sayi": s["party_now"], "referans": s["ref"],
                      "canlar": [{"ad": m["name"], "can": m["pct"]} for m in s["party_hp"]]},
            "genie": {k: ("acik" if v["running"] else "kapali" if v["running"] is False else "?") for k, v in s["genie"].items()},
            "coin": s["coins"], "tahmini_kazanc": s["value_me"], "parti_tahmini_kazanc": s["value_total"],
            "altin": {"baslangic": s["gold_start"], "simdi": s["gold_now"], "net": s["gold_net"]},
            "droplar": {n: dict(c) for n, c in s["items"].items()},
            "son_olaylar": [{"saat": e[0], "tur": e[1], "metin": e[2], "seviye": e[3]} for e in s["events"][-15:]],
            # 4.2
            "kesilen_mob": s["kills"], "mob": s["mob"],
            "son_kazanc_sn_once": int(now - s["last_gain"]),
            "can": list(s["self"]["hp"]) if s["self"].get("hp") else None,
            "mana": list(s["self"]["mp"]) if s["self"].get("mp") else None,
            "agirlik": list(s["weight"]) if s["weight"] else None, "potlar": s["pots"],
            "yakindakiler": s["nearby"], "yabancilar": s["strangers"],
            "konum": list(s["pos"]) if s["pos"] else None, "slot": s["slot"],
        }


def write_status(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ------------------------------------------------------------- tek seferlik test
def diagnose(frame, regions, cfg=None):
    """'Test Et' düğmesi: her bölgeyi bir kez okur ve ne gördüğünü döndürür."""
    cfg = cfg or {}
    H, W = frame.shape[:2]
    out = collections.OrderedDict()
    nb = core.NameBook()
    for k in core.REGION_NAMES:
        box = core.clamp_box(regions.get(k), W, H)
        if box is None:
            out[k] = {"crop": None, "lines": ["Bölge oyun görüntüsünün dışında ya da çok küçük. 'Bölgeleri Ayarla' ile yeniden çiz."]}
            continue
        x0, y0, x1, y1 = box
        crop = np.ascontiguousarray(frame[y0:y1, x0:x1])
        lines = []
        if k == "hud":
            nm = core.read_hud(crop)
            lines.append("Okunan ad: %s" % nm if nm else "Karakter adı okunamadı (kutu 'Lv70 Ad' satırını içermeli).")
        elif k == "board":
            n, idx = core.read_board(crop)
            lines.append("Parti sayısı: %d" % n)
            lines += ["  %d. %s" % (i, core.board_name(idx[i])) for i in sorted(idx)]
            nb.add_party([idx[i] for i in sorted(idx)])
            if n == 0:
                lines.append("Parti tablosu okunamadı (Party War Board açık ve kutunun içinde mi?).")
        elif k in ("log", "chat"):
            fr = crop[:, :max(40, crop.shape[1] - 38)] if k == "log" else crop
            mask = core.text_mask(fr)
            rows = core.segment_rows(mask)
            if k == "log":
                sel = [(a, b) for a, b in rows if core.row_is_blue(fr[a:b], mask[a:b])]
                lines.append("%d satır, %d mavi (drop/coin) satır" % (len(rows), len(sel)))
            else:
                sel = rows
                lines.append("%d satır" % len(rows))
            for a, b in sel[-8:]:
                t = core.ocr_text(core.prep_for_ocr(fr[max(0, a - 2):b + 2], 4), psm=7).strip()
                g = detectors.parse_genie(t)
                p = core.parse_line(t) if k == "log" else None
                if g:
                    desc = "Genie %s: %s" % ("durdu" if g[0] == "stop" else "başladı", g[1])
                elif not p:
                    desc = "—"
                elif p[0] == "coin":
                    desc = "coin +%d" % p[1]
                elif p[0] == "item":
                    desc = "%s → %s" % (p[1], p[2])
                elif p[0] == "pickup":
                    desc = "kendi aldığın: %s" % p[1]
                else:
                    desc = "coin (miktar okunamadı)"
                lines.append("  %s   [%s]" % (t, desc))
            if not rows:
                lines.append("Hiç yazı satırı bulunamadı (kutu doğru yerde mi?).")
        elif k == "inventory":
            r = detectors.InventoryReader(int(cfg.get("inv_cols", 7)), int(cfg.get("inv_rows", 4))).read(crop)
            if not r["visible"]:
                lines.append("Envanter görünmüyor (oyunda envanteri aç; kutu sadece slot ızgarasını kapsamalı).")
            else:
                lines.append("Dolu slot: %d / %d  (boş: %d)" % (r["used"], r["total"], r["total"] - r["used"]))
                c = int(cfg.get("inv_cols", 7))
                g = "".join("■" if x else "□" for x in r["cells"])
                lines += ["   " + " ".join(g[i:i + c]) for i in range(0, len(g), c)]
        elif k == "gold":
            v = core.read_gold(crop)
            lines.append("Altın: %s" % (core.fmt_int(v) if v is not None else "okunamadı (kutu sadece altın rakamını kapsamalı, envanter açık olmalı)"))
        elif k == "self_hp":
            v = core.read_fracs(crop)
            if not v:
                lines.append("Can/mana okunamadı (kutu sol üstteki iki barı kapsamalı: 1690/2373 gibi).")
            else:
                lines.append("Can: %d/%d (%%%d)" % (v[0][0], v[0][1], 100.0 * v[0][0] / v[0][1]))
                if len(v) > 1:
                    lines.append("Mana: %d/%d (%%%d)" % (v[1][0], v[1][1], 100.0 * v[1][0] / v[1][1]))
        elif k == "weight":
            v = core.read_fracs(crop, psm=7)
            lines.append("Ağırlık: %s/%s (%%%d)" % (v[0][0], v[0][1], 100.0 * v[0][0] / v[0][1]) if v else
                         "Ağırlık okunamadı (envanter açık olmalı; kutu 'Weight 1106.1/1850.0' yazısını kapsamalı).")
        elif k == "pos":
            p = core.read_pos(crop)
            lines.append("Konum: %s %d, %d" % p if p else
                         "Konum okunamadı (kutu sol üstteki 'El Morad 406, 1685' satırını kapsamalı).")
        elif k == "nearby":
            names = detectors.NearbyReader().read(crop)
            if not names:
                lines.append("Liste bulunamadı (sol alttaki 'Location' sekmesi açık olmalı; kutu soldaki renkli "
                             "noktaları ve adları kapsamalı).")
            else:
                lines.append("Yakında %d kişi:" % len(names))
                lines += ["  " + n for n in names]
        elif k == "party_hp":
            ph = detectors.PartyHP()
            slots = ph.analyze(crop)
            names = ph.read_names(crop, slots, force=True)
            if not slots:
                lines.append("Can barı bulunamadı (kutu sağdaki parti panelini kapsamalı).")
            for s in slots:
                raw = names.get(s["slot"])
                key = nb.resolve(raw) if raw else None
                who = nb.display(key) if key and key[0] == "p" else (raw or "Üye %d" % (s["slot"] + 1))
                lines.append("  %-14s %%%d" % (who, round(s["pct"])))
        else:
            dc, dead = core.alert_flags(core.ocr_text(core.prep_for_ocr(crop, 2), psm=6))
            lines.append("Disconnect yazısı: %s · Ölüm yazısı: %s" % ("VAR" if dc else "yok", "VAR" if dead else "yok"))
        out[k] = {"crop": crop, "lines": lines}
    # 4.2: potlar — simgeler tüm karede aranır
    pr = detectors.PotReader(core.POT_DIRS)
    if not pr.names():
        out["potlar"] = {"crop": None, "lines": ["'potlar' klasöründe pot simgesi yok (ör. '1920 MP.png')."]}
    else:
        res = pr.read(frame)
        lines = ["  %-10s %s%s" % (n, v if v is not None else "bulunamadı (envanter açık mı?)",
                                   # 4.8: birden çok yığın: '58 (30 + 28)'
                                   " (%s)" % " + ".join(str(c) for c in pr.counts[n])
                                   if v is not None and len(pr.counts.get(n) or []) > 1 else "")
                 for n, v in res.items()]
        out["potlar"] = {"crop": None, "lines": lines}
    return out


def parse_coin(text):
    """'2M 230K' / '296K' / '1428' (fmt_coin) -> sayı; okunamazsa None."""
    t = (text or "").replace(".", "").strip()
    m = re.fullmatch(r"(?:(\d+)M)?\s*(?:(\d+)K)?\s*(\d+)?", t)
    if not t or not m or not any(m.groups()):
        return None
    a, b, c = (int(x) if x else 0 for x in m.groups())
    return a * 1000000 + b * 1000 + c


def report_extras(text):
    """4.8: rapor metninden geçmiş kaydında olmayanlar: altının başlangıcı ve üyelerin coin payı (yuvarlanmış)."""
    out = {"gold_start": None, "member_coins": {}}
    who = None
    for ln in (text or "").splitlines():
        m = re.match(r"^Altın\s*:\s*([\d.]+)\s*→", ln)
        if m:
            out["gold_start"] = int(m.group(1).replace(".", ""))
            continue
        m = re.match(r"^(\S.*?)\s{3,}\(\d+ eşya\)", ln)
        if m:
            who = m.group(1).strip()
            continue
        m = re.match(r"^\s+(.+?) Coin\s+\(partide ortak", ln)
        if m and who:
            v = parse_coin(m.group(1))
            if v:
                out["member_coins"][who] = v
    return out


def state_from_history(parts, report_text="", now=None):
    """4.8: önceki sürümün güncellemede bitirip geçmişe yazdığı takip parçalarından (aynı rapora ait kayıtlar) devam
    durumu. Toplamlar birebir; drop / mob zamanları saat içinde eşit dağıtılır (kayıtta saat saat tutulur)."""
    parts = sorted(parts, key=lambda p: p.get("start", 0))
    start = parts[0]["start"]
    ex = report_extras(report_text)
    items = collections.Counter()
    drop_log, kill_times, coin_log = [], [], []
    hourly_coin, hourly_kills = collections.Counter(), collections.Counter()
    pots, pot_log, mobs, events = collections.Counter(), [], collections.Counter(), []
    mc = collections.Counter()
    main = parts[-1].get("main") or ""
    for p in parts:
        a, b = p["start"], max(p["start"] + 1, p.get("end") or p["start"] + 1)
        for who, ctr in (p.get("items") or {}).items():
            for label, c in ctr.items():
                items[(who, label)] += c
        hours = p.get("hours") or []
        if not hours:
            hours = [{"coin": p.get("coins", 0), "kills": p.get("kills", 0), "items": p.get("items") or {}}]
        span = (b - a) / float(len(hours)) if len(hours) > 1 else min(3600.0, b - a)
        for i, h in enumerate(hours):
            h0 = a + i * 3600.0 if len(hours) > 1 else a
            h1 = min(b, h0 + (3600.0 if len(hours) > 1 else span))
            w = max(1.0, h1 - h0)
            ev = [(who, label) for who, ctr in (h.get("items") or {}).items() for label, c in ctr.items()
                  for _ in range(int(c))]
            for j, (who, label) in enumerate(ev):
                drop_log.append((h0 + (j + 0.5) * w / len(ev), who, label))
            k, c = int(h.get("kills") or 0), int(h.get("coin") or 0)
            idx = int(((h0 + h1) / 2.0 - start) // 3600)
            hourly_coin[idx] += c
            hourly_kills[idx] += k
            for j in range(k):
                t = h0 + (j + 0.5) * w / k
                kill_times.append(t)
                coin_log.append((t, c // k + (c % k if j == 0 else 0)))
            if c and not k:
                coin_log.append((h0 + w / 2.0, c))
        for k2, n in (p.get("pots_used") or {}).items():
            if n:
                pots[k2] += n
                pot_log.append((b - 1, k2, n))
        if p.get("mob"):
            mobs[p["mob"]] += p.get("kills", 0) or 1
        for kind, n in (p.get("counts") or {}).items():
            for _ in range(int(n)):
                events.append([datetime.datetime.fromtimestamp(a).strftime("%H:%M:%S"), kind,
                               "(güncellemeden önce) %s" % core.EVENT_KINDS.get(kind, kind), "alarm", None])
        for n, c in (p.get("member_coins") or {}).items():
            mc[n] += c
    if not mc:
        mc.update(ex["member_coins"])
    segs = []
    if len(parts) > 1:
        for p in parts:
            pos = p.get("slot_pos") or [None, None, None]
            if pos[0] is not None:
                segs.append({"name": p.get("spot") or "", "start": p["start"], "zone": pos[0], "x": pos[1], "y": pos[2]})
    drop_log.sort()
    return {
        "v": Tracker.STATE_VER, "saved": max(p.get("end") or 0 for p in parts), "main": main, "started": start,
        "active": sum(int(p.get("duration") or 0) for p in parts),
        "coins": sum(int(p.get("coins") or 0) for p in parts), "coin_lines": len(coin_log),
        "kills": sum(int(p.get("kills") or 0) for p in parts),
        "hourly_coin": {str(k): v for k, v in hourly_coin.items()},
        "hourly_kills": {str(k): v for k, v in hourly_kills.items()},
        "items": [[who, who == main, label, c] for (who, label), c in items.items()],
        "drop_log": [list(x) for x in drop_log], "kill_times": sorted(kill_times),
        "coin_log": [list(x) for x in sorted(coin_log)],
        "coins_shared": max(mc.values()) if mc else 0, "coins_member": dict(mc),
        "pots_used": dict(pots), "pot_use_log": [list(x) for x in pot_log],
        "gold_start": ex["gold_start"], "events": events, "mobs": dict(mobs),
        "slot_segs": segs, "slot": segs[-1]["name"] if segs else None,
        "turs": [], "tur_start": start,             # kayıtta tur yok: tur = takibin tamamı
        "carried": [p["id"] for p in parts],
    }


def session_parts(sessions, now=None, within=900):
    """4.8: en son biten takibin geçmişteki parçaları (aynı rapora yazılmış kayıtlar) — yalnız 'within' saniye
    içinde bittiyse (güncellemeden hemen önce); yoksa []."""
    now = now or time.time()
    if not sessions:
        return []
    last = max(sessions, key=lambda s: s.get("end") or 0)
    if now - (last.get("end") or 0) > within:
        return []
    rep = last.get("report") or ""
    if not rep:
        return [last]
    return [s for s in sessions if s.get("report") == rep]
