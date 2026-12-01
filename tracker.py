# -*- coding: utf-8 -*-
"""Takipçi: tüm algılamaları birleştirir. İşçi iş parçacığı yazar, arayüz snapshot() ile okur
(ikisi de self.lock altında). Ayarlar self.cfg'den CANLI okunur: Ayarlar sekmesindeki aç/kapa
değişiklikleri takip sürerken hemen etki eder.

Tracker parçalardan kurulur (takip/ klasörü: satırlar, parti, slot, tur, pot, devam, durum); bu dosyada bütün
durum alanları (reset), duraklatma, olay kaydı / ekran görüntüsü, zamanlayıcılar ve Test Et (diagnose) var.
Eski adlar buradan da okunur (tracker.state_from_history, tracker.write_status, tracker.MAIN ...)."""
import os, json, time, datetime, threading, collections

import numpy as np
import cv2

import core
import detectors
import ortak_drop
import uyum
from itemdb import ItemDB, seed_from_bundle
from takip import (ortak as _ortak, satirlar as _satirlar, parti as _parti, slot as _slot, tur as _tur, pot as _pot,
                   devam as _devam, durum as _durum)
from takip.ortak import MAIN, trend_eta
from takip.satirlar import SatirBolumu
from takip.parti import PartiBolumu
from takip.slot import SlotBolumu
from takip.tur import TurBolumu
from takip.pot import PotBolumu
from takip.devam import DevamBolumu, parse_coin, report_extras, state_from_history, session_parts
from takip.durum import DurumBolumu, write_status

# tracker.X = ... (ör. testlerin sahte saati: tracker.time = ...) parçalara da yazılır (bkz. uyum.py)
uyum.eski_adlari_yansit(__name__, [_ortak, _satirlar, _parti, _slot, _tur, _pot, _devam, _durum])

SHOT_DIR = os.path.join(core.APP_DIR, "Raporlar", "Goruntuler")
SHOT_SLUG = {"oyun": "oyun", "dead": "olum", "dc": "baglanti", "parti": "parti", "genie": "genie", "envanter": "envanter",
             "can": "can", "degerli": "degerli", "takilma": "takilma", "kendi_can": "kendi_can", "mana": "mana",
             "agirlik": "agirlik", "pot": "pot", "yabanci": "yabanci", "donma": "donma"}


def default_itemdb(path=None):
    if path and core.FROZEN:
        # 4.8: exe'nin içindeki ortak liste: ilk açılışta yerel esyalar.json yoksa oradan başlanır (tabanıyla birlikte)
        seed_from_bundle(path, core.RES_DIR, os.path.join(os.path.dirname(os.path.abspath(path)), "esyalar_sunucu.json"))
    return ItemDB.load(path, core.ITEM_VOCAB + core.load_items_txt())


class Tracker(SatirBolumu, PartiBolumu, SlotBolumu, TurBolumu, PotBolumu, DevamBolumu, DurumBolumu):
    """Takipçi: parçaların (takip/ klasörü) birleşimi + durum alanları (reset), duraklatma, kayıt ve zamanlayıcılar."""

    def __init__(self, cfg, emit, itemdb=None):
        self.cfg = cfg
        self.emit = emit              # emit(kind, text, level)
        self.lock = threading.RLock()
        self.names = core.NameBook()
        self.itemdb = itemdb if itemdb is not None else default_itemdb()
        self.itemsb = core.ItemBook(self.itemdb.vocab())
        self.log_reader = detectors.LineReader(crop_right=38)
        self.chat_reader = detectors.LineReader(crop_right=0)
        self.hp = detectors.PartyHP(self._ui_scale())
        self.inv_reader = detectors.InventoryReader()
        self.nearby_reader = detectors.NearbyReader(self._ui_scale())      # 4.4 (4.8: arayüz ölçeğiyle)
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
            self._main_cand = None               # 4.8: sol üstte okunan başka karakter (art arda okunma)
            self._alt = None                     # 4.8: (eski ana ad, yeni ana ad): yan hesap adı dönüşümü
            self._set_loaded = False             # 4.8: karakter geçişinde yeni karakterin hesap seti yüklendi
            self.cfg_dirty = False               # 4.8: karakter / yan hesap ayara yazıldı (arayüz kaydeder)
            self.party_hist = collections.deque(maxlen=8)
            self._panel_hist = collections.deque(maxlen=6)   # 4.8: (zaman, parti panelindeki kişi sayısı)
            self.party_src = ""                              # 4.8: kişi sayısının kaynağı: 'tablo' | 'panel'
            self._panel_log_t = 0.0
            self.ref = int(self.cfg.get("ref_party", 0) or 0)
            self.ref_auto = self.ref == 0
            self.party_now = None
            self._low_since = None
            self._solo_since = None              # 4.8: tablo art arda 1 kişi (ya da hiç) gösteriyor: başladığı an
            self._party_alarm = (None, 0.0)          # (son parti uyarısı (referans, okunan), zamanı)
            self._party_silent = False               # şu anki düşüş susturulmuş bir tekrar mı
            self._party_flap_logged = False
            self.state = {"dc": False, "dead": False, "party_low": False, "game": False, "frozen": False,
                          "genie": False, "inv": False, "hp": False,
                          "stall": False, "self_hp": False, "self_mp": False, "weight": False, "pot": False,
                          "stranger": False, "ks": False, "stuck": False}
            self._stuck, self._stuck_t = {}, 0.0         # 4.8: takılan parti üyeleri {ad: bilgi}, son bakış
            self._pos = {"dc": 0, "dead": 0}
            self._neg = {"dc": 0, "dead": 0}
            self._dead = {"yazi": False, "can": False}   # 4.8: ölüm durumunun kaynakları (ölüm yazısı / can 0)
            self._hp_zero, self._hp_alive = 0, 0
            self.genie = collections.OrderedDict()   # görünen ad -> {"stopped", "running", "alarmed"}
            self._inv_t = 0.0
            self._inv_cool = 0.0
            self.party_hp = []
            self._hp_low = {}                  # 4.6.9: parti listesindeki SIRA (slot) -> canın düştüğü an
            self._hp_alarmed = set()           # 4.6.9: uyarısı verilmiş slotlar
            self._unk_names = {}               # tanınmayan (aday) ad -> {"n", "items", "ts"}: 2. görülüşte üye sayılır
            self._hp_name = {}                 # slot -> son düzgün okunan ad
            self._hp_seen = {}                 # slot -> son görüldüğü an
            self._hp_ok_since = {}             # 4.7.1: slot -> canın eşiğin üstüne çıktığı an (10 sn sürmeli)
            self._hp_last_alarm = {}           # 4.7.1: ad -> son uyarı zamanı (aynı kişiye 3 dk'da bir)
            self.inv = {"visible": False, "used": 0, "total": 0, "seen": False}
            self._inv_src = ""
            self._inv_warned = False           # 4.8: 'envanter N dk sonra dolacak' haberi verildi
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
            # 4.8: coin gelmeyen moblarda mob senin vuruşlarından sayılır ('X received N damage'): hedef değişince /
            # loot gelince / mobun öğrenilen canı dolunca / vuruş kesilince hedef biter
            self.kills_hit = 0                                 # bunlardan kaçı vuruşlardan
            self._hit = None                                   # şu anki hedef {"mob", "dmg", "n", "t0", "t"}
            self._hit_hp = collections.defaultdict(lambda: collections.deque(maxlen=15))   # mob -> biten hedef hasarları
            self._hit_pending = collections.deque()            # karar bekleyen biten hedefler (bitiş, mob, hasar, neden)
            self._dmg_last_t = 0.0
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
            # 4.8: kabul edilen adetlerin kısa geçmişi ve son artış (okuma hatası geri dönünce harcama düzeltilir)
            self._pot_trail = collections.defaultdict(lambda: collections.deque(maxlen=64))
            self._pot_rise = {}                                # pot adı -> (zaman, artıştan önceki adet)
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
            # 4.8: parti zaman çizelgesi [(zaman, [partideki karakterler, sen dahil])]: ortak drop o an partide
            # olanlara pay edilir (ortak_drop). Onaylı değişiklikte, solo kararında ve partiye dönünce yazılır.
            self.party_timeline = []
            # 4.8: ortak loot kararları [(zaman, açık mı, slot bölümü anahtarı, slot adı)]: ana ekrandaki soru / aç-kapat
            self.loot_marks = []
            self._ortak_c = (None, None)         # 4.8: ortak drop hesabı önbelleği (anahtar, sonuç)
            # 4.8: listede olmayan eşya / fiyatsız değerli drop soruları (ana ekran kartı, Telegram); oturumda eşya
            # başına bir kez sorulur
            self.item_questions = []
            self._item_q_seen = set()
            self.sale_prices = {}                # 4.8: gerçek satış fiyatı {eşya: tanesi}: bu takipte kazanç bununla
            self.goal_hit = False                # 4.8: oturum hedefine ulaşıldı (bir kez haber verilir)
            self._goal_t = 0.0
            self.line_log = collections.deque(maxlen=3000)   # 4.8: okunan satır günlüğü (ne okundu, neye bağlandı)
            self._line_new = []                  # dosyaya henüz yazılmamış günlük satırları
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
            self.approx_until = 0.0             # 4.8: bu andan önceki drop / coin zamanları yaklaşık (geçmişten devam)
            self.started = time.time()
            self.ended = None
            self.version = 0
            self.dbg = {"ticks": 0, "ms": 0, "rows": 0, "blue": 0, "ocr": 0, "last": "",
                        "align_fail": 0, "board": -1, "stage": "-", "errors": 0, "warn": "", "source": "-",
                        "chat": 0}

    def pause(self, quiet=False):
        with self.lock:
            if not self.paused:
                self.paused, self._pause_t = True, time.time()
                if not quiet:
                    self.log("bilgi", "Takip duraklatıldı")

    def resume(self, quiet=False):
        """quiet: olaylara 'Takip devam ediyor' yazılmaz (4.8: takip bitirilirken / güncellemede devam etmiyor)."""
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
                self._panel_hist.clear()
                self.pending.clear()
                self._inv_full_n = 0
                if not quiet:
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

    def on(self, key, default=True):
        return bool(self.cfg.get(key, default))

    def _ui_scale(self):
        """4.8: oyunun arayüz ölçeği (ayar 'ui_scale'; otomatik bölge bulucu ölçer). Geçersizse 1.0."""
        try:
            k = float(self.cfg.get("ui_scale") or 1.0)
        except (TypeError, ValueError):
            k = 1.0
        return k if 0.7 <= k <= 1.9 else 1.0

    def set_ui_scale(self, k):
        """Takip sürerken ölçek değişti (bölgeler yeniden bulundu): ölçeğe bağlı okuyucu yeniden kurulur."""
        self.cfg["ui_scale"] = k
        self.nearby_reader = detectors.NearbyReader(self._ui_scale())
        self.hp.scale = self._ui_scale()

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
            self._check_stuck(now)                      # 4.8: parti üyesi takıldı (DC / AFK)
            # 4.8 (birleştirme): oturum hedefi — kazancın hedefe ulaşınca bir kez haber verilir (20 sn'de bir bakılır)
            goal = int(self.cfg.get("goal") or 0)
            if goal > 0 and not self.goal_hit and not self.paused and now - self._goal_t >= 20:
                self._goal_t = now
                if self.snapshot()["value_me"] >= goal:
                    self.goal_hit = True
                    self.log("hedef", "🎯 Oturum hedefine ulaşıldı: %s (%s)" % (
                        core.fmt_coin(goal), core._hms(self.active_seconds())), "notice")
            # 4.2: takılma — X dakikadır hiç coin/drop gelmedi (karakter takıldı, mob bitti, Genie durdu...)
            smin = int(self.cfg.get("stall_min", 10) or 10)
            if (self.on("stall_enabled") and not self.paused and not self.state["stall"]
                    and not self.state["game"] and now - self.last_gain_t >= smin * 60):
                self.state["stall"] = True
                self._alarm("takilma", "%d DAKİKADIR KAZANÇ YOK (coin/drop gelmedi) — karakter takılmış, mob bitmiş "
                                       "ya da Genie durmuş olabilir" % smin, True)

    def set_goal(self, goal):
        """4.8: oturum hedefini değiştirir (coin; 0 = hedef yok). Yeni hedef zaten aşılmışsa haber verilmez."""
        with self.lock:
            self.cfg["goal"] = max(0, min(10 ** 13, int(goal or 0)))
            self.goal_hit = bool(self.cfg["goal"]) and self.snapshot()["value_me"] >= self.cfg["goal"]
            self._goal_t = 0.0
            self.version += 1
            return self.cfg["goal"]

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
                self._panel_hist.clear()

    def set_frozen(self, frozen, why=""):
        """4.8 (birleştirme): oyun yeni görüntü üretmiyor / yanıt vermiyor (pencere açık kaldığı için 'oyun kapandı'
        uyarısı gelmez; eskiden ancak 10 dk sonra 'kazanç yok' uyarısıyla fark ediliyordu)."""
        with self.lock:
            if frozen and not self.state["frozen"]:
                self.state["frozen"] = True
                self._alarm("donma", "OYUN DONDU (%s)" % why, self.on("alarm_freeze"))
            elif not frozen and self.state["frozen"]:
                self.state["frozen"] = False
                self.log("donma", "Oyun yeniden görüntü üretiyor")

    MAIN_SWITCH_READS = 2           # 4.8: sol üstte başka karakter bu kadar okumada (~10 sn arayla) aynıysa geçilir

    def read_main_name(self, frame):
        nm = core.read_hud(frame)
        if not nm:
            return
        if self.main_fixed:
            self._main_check(nm)
            return
        with self.lock:
            first = self.main_key is None
            self.main_key = self.names.add_main(nm)
            self.version += 1
        if first:
            self.log("bilgi", "Karakter: %s" % self.main_display())

    def _main_check(self, nm):
        """4.8: ayarda karakter adı yazılı ama sol üstte açıkça başka bir karakter okunuyor (yan hesaba geçildi):
        art arda okunursa ana karakter o olur. Eskiden ayardaki ad sabit kaldığı için yeni karakterin dropları
        eski ada benzetilerek yazılıyordu."""
        cur = self.main_display()
        if core.same_player(nm, cur):
            self._main_cand = None
            return
        c, n = self._main_cand or (None, 0)
        n = n + 1 if c and core.same_player(c, nm) else 1
        self._main_cand = (nm, n)
        if n >= self.MAIN_SWITCH_READS:
            self._main_cand = None
            self.switch_main(nm)

    def switch_main(self, new):
        """4.8: ana karakter yeni ada geçer: birikmiş veri (coin, droplar) aynı kişide kalır, adı değişir; tabloda
        ayrı kişi diye okunmuş yeni ad varsa sana katılır; ayardaki 'Karakter adı' güncellenir. Yeni ad eskisinin
        önüne / arkasına ek almışsa (PressNaughtyThief = Press + NaughtyThief) aynı ek yan hesaplara da uygulanır."""
        with self.lock:
            old = self.main_display()
            if self.main_key is None:
                self.main_key = self.names.add_main(new, fixed=True)
            else:
                other = self.names.find(new)
                if other and other != self.main_key and other[0] == "p":
                    self.merge_names(new, old)
                k = self.main_key[1]
                self.names.party.add(new, k)
                self.names.party.fixed[k] = new
            self.main_fixed = True
            self.cfg["main_name"] = new
            self.cfg_dirty = True
            # 4.8: hesap seti: eski karakterin grupları saklanır, yeninin seti varsa yüklenir
            self._set_loaded = core.hesap_seti(self.cfg, old if old != "Karakter" else None, new)
            lo, ln = old.lower(), new.lower()
            if old != "Karakter" and len(new) - len(old) >= 2 and (ln.endswith(lo) or ln.startswith(lo)):
                self._alt = (old, new)
            self.version += 1
        self.log("bilgi", "Karakter değişti: %s → %s (sol üstten okundu; ayardaki karakter adı güncellendi)"
                 % (old, new), "notice")
        if self._set_loaded:
            self.log("bilgi", "Hesap seti yüklendi: %s · Diğer hesaplarım: %s · Aynı kişinin hesapları: %s" % (
                new, self.cfg.get("own_chars") or "—", self.cfg.get("loot_people") or "—"), "info")
        self._apply_alt_map()

    def alt_name(self, name):
        """4.8: yan hesap adı: ana karakterin aldığı ek ('Press' + ad) bu ada da uygulanır; dönüşüm yoksa None."""
        if not self._alt or not name:
            return None
        old, new = self._alt
        if new.lower().endswith(old.lower()):
            return new[:len(new) - len(old)] + name
        return name + new[len(old):]

    def _apply_alt_map(self):
        """4.8: yan hesaba geçildi: tabloda 'ek + eski ad' olarak görünen karakterin bu takipteki eski adlı kayıtları
        ona katılır (eski ad tabloda yoksa); 'Diğer hesaplarım' ve ortak loot gruplarına yan hesap adları eklenir."""
        if not self._alt:
            return
        with self.lock:
            board = {self.names.display(("p", k)) for k in self.party_keys}
            if not board:
                return
            # 4.8: iki ad da 'Parti üyeleri'nde açıkça varsa (Dreas ve PressDreas ayrı karakterler) eski adın kayıtları
            # gerçekten onundur: katılmaz. Yalnız listede olmayan (eski sürümün yanlış bağladığı) kayıtlar katılır.
            man = {x.casefold() for x in core.split_names(self.cfg.get("party_members", ""))}
            for k in list(self.names.party.spell):
                d = self.names.display(("p", k))
                t = self.alt_name(d)
                if t and t in board and d not in board and ("p", k) != self.main_key                         and not (d.casefold() in man and t.casefold() in man):
                    self.merge_names(d, t)
            own = core.split_names(self.cfg.get("own_chars", ""))
            add = []
            for o in own:
                t = self.alt_name(o)
                if t in board and t not in own and t not in add:
                    add.append(t)
            if getattr(self, "_set_loaded", False):
                return                          # 4.8: yeni karakterin kendi hesap seti yüklendi: ayara ekleme yok
            if add:
                self.cfg["own_chars"] = ", ".join(own + add)
                self.cfg_dirty = True
            groups, extra_all = [], []
            for name, mem in ortak_drop.parse_groups(self.cfg.get("loot_people", "")):   # 4.8: 'Ad=' korunur
                extra = []
                for m in mem:
                    t = self.alt_name(m)
                    if t in board and t not in mem and t not in extra:
                        extra.append(t)
                extra_all += extra
                groups.append((name, mem + extra))
            if extra_all:
                self.cfg["loot_people"] = ortak_drop.join_groups(groups)
                self.cfg_dirty = True
            if add or extra_all:
                self.log("bilgi", "Yan hesaplar ayara eklendi: %s" % ", ".join(add + extra_all), "info")

    def main_display(self):
        with self.lock:
            return self.names.display(self.main_key) if self.main_key else "Karakter"

    # ------------------------------------------------- eşya listesi
    def update_itemdb(self, db):
        """Eşyalar sekmesindeki değişiklikleri takip sürerken uygular; tanınmayan sayımları yeni adlara taşır."""
        with self.lock:
            self.itemdb = db
            self.itemsb.set_vocab(db.vocab())
            ren = {}
            for ctr in self.items.values():
                for ik in [k for k in ctr if k[0] == "u"]:
                    old = self.itemsb.display(ik)
                    c = self.itemsb.match_vocab(old)
                    if c:
                        ctr[("v", c)] += ctr.pop(ik)
                        ren[old] = c
            if ren:      # 4.8: drop kaydı (ortak loot, saatlik akış) da listedeki adla; soru da kalkar
                self.drop_log = collections.deque(((t, w, ren.get(l, l)) for t, w, l in self.drop_log),
                                                  maxlen=self.drop_log.maxlen)
                self.item_questions = [q for q in self.item_questions if q["name"] not in ren]
            self._ortak_c = (None, None)
            self.version += 1

    def rename_item(self, old, new):
        """4.8 (birleştirme, Engin'in mantığı): listedeki bir eşyanın ADI takip sürerken değişti. Bu takipteki sayım,
        + seviyesi işaretli droplar ('Eski (+7)' -> 'Yeni (+7)'), drop kaydı, satış fiyatı ve eşya sorusu yeni ada
        taşınır. (Eskiden taşınmıyordu: eski adla kalan sayım listede karşılık bulamadığı için değeri 0 görünüyordu.)
        Taşınan sayaç anahtarı sayısını döndürür."""
        import itemdb as _itemdb
        old, new = " ".join(str(old or "").split()), " ".join(str(new or "").split())
        if not old or not new or old == new:
            return 0

        def conv(label):
            if label == old:
                return new
            if label.endswith(")"):
                base, lv = _itemdb.split_grade(label)
                if lv is not None and base == old:
                    return "%s (+%d)" % (new, lv)
            return label

        n = 0
        with self.lock:
            for ctr in self.items.values():
                for ik in [k for k in ctr if k[0] == "v" and conv(k[1]) != k[1]]:
                    ctr[("v", conv(ik[1]))] += ctr.pop(ik)
                    n += 1
            self.pending = collections.deque(((t, ("v", conv(ik[1])) if ik[0] == "v" else ik) for t, ik in self.pending))
            self.recent_got = collections.deque(((t, ("v", conv(ik[1])) if ik[0] == "v" else ik) for t, ik in self.recent_got),
                                                maxlen=self.recent_got.maxlen)
            self.drop_log = collections.deque(((t, w, conv(l)) for t, w, l in self.drop_log), maxlen=self.drop_log.maxlen)
            self.sale_prices = {conv(k): v for k, v in self.sale_prices.items()}
            if self.market_item_prices:
                self.market_item_prices = {conv(k): v for k, v in self.market_item_prices.items()}
            for q in self.item_questions:
                q["name"] = conv(q["name"])
            self._ortak_c = (None, None)
            self.version += 1
        return n

    def finish(self):
        with self.lock:
            if self.paused:
                self.resume(quiet=True)          # takip bitiyor, devam etmiyor
            self.ended = time.time()
            self._flush_pending(float("inf"))
        self.flush_journal()                     # 4.8: okunan satır günlüğünün son satırları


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
            try:
                sc = float((cfg or {}).get("ui_scale") or 1.0)
            except (TypeError, ValueError):
                sc = 1.0
            names = detectors.NearbyReader(sc).read(crop)
            if not names:
                lines.append("Liste bulunamadı (sol alttaki 'Location' sekmesi açık olmalı; kutu soldaki renkli "
                             "noktaları ve adları kapsamalı).")
            else:
                lines.append("Yakında %d kişi:" % len(names))
                lines += ["  " + n for n in names]
        elif k == "party_hp":
            ph = detectors.PartyHP(float((cfg or {}).get("ui_scale") or 1.0))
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


__all__ = ["Tracker", "default_itemdb", "diagnose", "trend_eta", "MAIN", "SHOT_DIR", "SHOT_SLUG", "parse_coin",
           "report_extras", "state_from_history", "session_parts", "write_status"]
