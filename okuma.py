# -*- coding: utf-8 -*-
"""Okuma döngüsü: oyun penceresinden kare alıp bölgeleri Tracker'a işleyen arka plan iş parçacığı (Worker)
ve tek kare yakalama (grab_game: Başlat, Test Et, Bölgeleri Ayarla, Telegram görüntüsü)."""
import time, datetime, threading, traceback

import numpy as np

import core
import capture
import tracker
import detectors                     # 4.8: mesaj kutusu bölgesi düzeltmesi
from ortam import STATUS_PATH, CAPTURE_DIAG_PATH, log_error, save_cfg_file


def grab_game(cfg, diag=False):
    """Tek kare: (kare, uyarı, kaynak, pencere_bulundu_mu[, teşhis]). Ana iş parçacığında kullanılır."""
    with capture.Capturer(cfg.get("capture"), cfg.get("game_process"), cfg.get("game_title")) as cap:
        if capture.to_client_space(cfg, cap):
            save_cfg_file(cfg)
        fr, warn = cap.grab(wait=2.0)
        res = ((None if fr is None else fr.copy()), warn, cap.source, cap.hwnd is not None)
        if diag:
            rep = cap.report()
            write_capture_diag(rep)
            return res + (rep,)
        return res


def write_capture_diag(text):
    """Yakalama teşhisi: hangi pencere bulundu, hangi yöntem çalıştı (Claude da okuyabilir)."""
    try:
        with open(CAPTURE_DIAG_PATH, "w", encoding="utf-8") as f:
            f.write("KO Takip v%s · %s\n%s\n" % (core.VERSION, datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S"), text))
    except Exception:
        pass


# ======================================================================= işçi
class Worker(threading.Thread):
    """Oyun görüntüsünü alıp bölgeleri işleyen arka plan iş parçacığı.
    Tek bir karede hata olursa takip durmaz; hata kaydedilir ve devam edilir."""
    LOST_ALARM_SEC = 10

    def __init__(self, cfg, q, db):
        super().__init__(daemon=True)
        self.cfg, self.q = cfg, q
        self.stop_ev = threading.Event()
        self.tracker = tracker.Tracker(cfg, lambda k, t, l="info", i=None: q.put((k, t, l, i)), db)
        self.errors = 0
        self._consec = 0
        self.last_tick = time.time()
        self.cap = None
        self.last_frame = None
        self._side_frame = None
        self._side = None
        self._cut_n, self._cut_t, self._cut_warned = 0, 0.0, 0.0      # 4.8: mesaj kutusu bölgesi kesiyor mu
        self._scene_t = 0.0             # 4.8: bölge kutunun solundaki sahneyi içeriyor mu (son bakış)
        self._reg_new = None            # 4.8: takip sürerken yeniden çizilen bölgeler (döngü kendi sırasında uygular)

    def regions_changed(self, keys):
        """4.8: 'Bölgeleri Ayarla' takip sürerken yapıldı. Yeni kutular cfg['regions']'tan zaten okunur; mesaj /
        sohbet kutusu değiştiyse satır okuyucularının eski satır geçmişi döngünün kendi iş parçacığında silinir."""
        self._reg_new = set(keys)

    def _apply_regions(self):
        new, self._reg_new = self._reg_new, None
        if not new:
            return
        tr = self.tracker
        if "log" in new:
            tr.log_reader.reset()
            self._cut_n = 0
        if "chat" in new:
            tr.chat_reader.reset()

    # 4.6.8: yavaş (OCR'lı) işler ayrı iş parçacığında: log kutusu her karede okunsun. Eskiden hepsi aynı döngüdeydi;
    # altın / uyarı / parti tablosu / can / ağırlık aynı tura denk gelince log 2-5 sn okunmuyor, savaşta kutu akıp
    # gidiyor ve coin / drop satırları kaçıyordu. (ad, kaç saniyede bir, açan ayar)
    SIDE_JOBS = (("board", 1.3, None), ("party_hp", 2.0, "party_panel"), ("gold", 2.0, "gold_enabled"), ("alert", 2.0, None),
                 ("self_hp", 2.0, "self_enabled"), ("nearby", 2.0, "stranger_enabled"), ("weight", 4.0, "weight_enabled"),
                 ("pos", 5.0, "spot_auto"), ("pots", 6.7, "pots_enabled"), ("hud", 10.0, None))

    LOG_CUT_FRAMES = 6          # 4.8: art arda bu kadar karede satırlar sol kenara değerse bölge kesiyor sayılır
    LOG_SCENE_SEC = 20          # 4.8: bölge kutunun solundaki sahneyi içeriyor mu, bu aralıkla bakılır

    def _log_scene_trim(self, frame):
        """4.8: okuma bölgesi mesaj kutusunun solundaki oyun sahnesini de içeriyorsa sol kenar kutunun içine çekilir.
        Sahne (çimen, yapı, büyü ışığı) sol kenarda 'yazı' gibi görünüp 'satırların başı kesik' yanlış uyarısını
        veriyordu (kullanıcının bölgesi kutunun 65 px solundan başlıyordu). True = düzeltildi."""
        box = list(self.cfg["regions"].get("log") or [])
        nx = detectors.find_box_left(frame, box) if len(box) == 4 else None
        if nx is None or nx <= box[0]:
            return False
        tr = self.tracker
        old = box[0]
        box[0] = nx
        self.cfg["regions"]["log"] = box
        tr.log_reader.reset()
        tr.regions_dirty = True
        self._cut_n = 0
        tr.log("okuma", "Mesaj kutusu bölgesi kutunun solundaki oyun sahnesini de içeriyordu: sol kenar kutuya çekildi "
                        "(%d → %d)" % (old, nx), "notice")
        return True

    def _log_cut_check(self, frame):
        """4.8: oyunda mesaj kutusu genişleyince / kayınca okuma bölgesi satırların başını keser: 'Picked up X Coins'
        tanınmaz (coin / mob durur), kesik adlar ('rcher', 'herif') partiye yeni üye diye eklenir. 23.11 gecesi böyle
        oldu. Yazının gerçek sol kenarı bulunabiliyorsa bölge kendiliğinden düzeltilir; bulunamazsa uyarılır.
        Bölge kutunun solundaki sahneyi içeriyorsa (yanlış alarm) önce bölge kutuya çekilir."""
        tr = self.tracker
        now = time.time()
        if now - self._scene_t >= self.LOG_SCENE_SEC:
            self._scene_t = now
            if self._log_scene_trim(frame):
                return
        if tr.log_reader.stats.get("left_cut", 0) < 0.5:
            self._cut_n = 0
            return
        self._cut_n += 1
        if self._cut_n < self.LOG_CUT_FRAMES or now - self._cut_t < 30:
            return
        self._cut_t = now
        if self._log_scene_trim(frame):
            return
        box = list(self.cfg["regions"].get("log") or [])
        nx = detectors.find_text_left(frame, box) if len(box) == 4 else None
        if nx is not None:
            old = box[0]
            box[0] = nx
            self.cfg["regions"]["log"] = box
            tr.log_reader.reset()
            tr.regions_dirty = True
            self._cut_n = 0
            tr.log("okuma", "Mesaj kutusu genişlemiş / kaymış: okuma bölgesi kendiliğinden düzeltildi (sol kenar %d → %d)"
                   % (old, nx), "notice")
        elif now - self._cut_warned > 1800:
            self._cut_warned = now
            tr.log("okuma", "MESAJ KUTUSU BÖLGESİ SATIRLARIN BAŞINI KESİYOR — coin ve oyuncu adları eksik okunuyor. "
                            "'Bölgeleri Ayarla'dan mesaj kutusunu yeniden çiz.", "alarm")

    def _crop(self, frame, k):
        H, W = frame.shape[:2]
        box = core.clamp_box(self.cfg["regions"].get(k), W, H, min_h=6)
        if box is None:
            if k not in ("gold", "weight", "self_hp", "nearby", "pos", "party_hp"):
                self.tracker.dbg["warn"] = "'%s' bölgesi oyun görüntüsünün dışında" % core.REGION_NAMES.get(k, k)
            return None
        x0, y0, x1, y1 = box
        return np.ascontiguousarray(frame[y0:y1, x0:x1])

    def _side_loop(self):
        """Yavaş işler: en son kareyle, her biri kendi aralığında (en çok gecikmiş olan önce), sırayla."""
        tr = self.tracker
        fns = {"board": tr.process_board, "party_hp": tr.process_panel, "gold": tr.process_gold, "alert": tr.process_alert,
               "self_hp": tr.process_self,
               "nearby": tr.process_nearby, "weight": tr.process_weight, "pos": tr.process_pos, "pots": tr.process_pots,
               "hud": tr.read_main_name}
        last = {}
        while not self.stop_ev.is_set():
            fr = self._side_frame
            if fr is None or tr.paused:
                self.stop_ev.wait(0.2)
                continue
            now = time.time()
            due = [j for j in self.SIDE_JOBS if (j[2] is None or self.cfg.get(j[2])) and now - last.get(j[0], 0) >= j[1]]
            if not due:
                self.stop_ev.wait(0.05)
                continue
            name = max(due, key=lambda j: (now - last.get(j[0], 0)) / j[1])[0]
            last[name] = now
            img = fr if name == "pots" else self._crop(fr, name)
            if img is None:
                continue
            try:
                fns[name](img)
            except Exception:
                self._err(name, traceback.format_exc())

    def _frozen_why(self, cap):
        """4.8 (birleştirme, Engin'in uyarısı): OYUN DONDU — pencere açık kaldığı için 'oyun kapandı' gelmez. Ölçü:
        Windows pencereye 15 sn'dir 'yanıt vermiyor' diyor, ya da oyun öndeyken (ya da arkadayken de çiziyorken)
        freeze_sec saniyedir yeni kare üretmedi. Simge durumundaki oyun çizmez: bakılmaz. Dönüş: neden ('' = donmadı).
        Bu yan denetim okuma döngüsünü asla durdurmaz: hata olursa bir kez kaydedilir ve donmadı sayılır."""
        try:
            hwnd = getattr(cap, "hwnd", None)
            if not hwnd or capture.is_iconic(hwnd):
                self._hung_since = None
                return ""
            self._hung_since = (self._hung_since or time.time()) if capture.is_hung(hwnd) else None
            if self._hung_since and time.time() - self._hung_since >= 15:
                return "oyun penceresi yanıt vermiyor"
            age = cap.frame_age()
            lim = max(15, int(self.cfg.get("freeze_sec", 45) or 45))
            if age is not None and age >= lim and (capture.is_foreground(hwnd) or cap.rates.get("arkada", 0) >= 1.0):
                return "%d sn'dir yeni görüntü yok" % age
        except Exception:
            if not self._frozen_err:
                self._frozen_err = True
                log_error("oyun dondu denetimi", traceback.format_exc())
        return ""

    def run(self):
        try:
            cap = capture.Capturer(self.cfg.get("capture"), self.cfg.get("game_process"), self.cfg.get("game_title"))
        except Exception:
            self.q.put(("fatal", "Görüntü yakalama başlatılamadı: " + traceback.format_exc().strip().splitlines()[-1], "alarm"))
            return
        self.cap = cap
        period = 1.0 / max(1, int(self.cfg.get("fps", 3)))
        tick = 0
        tr = self.tracker
        lost_since = None
        self._hung_since, self._frozen_err = None, False
        diag_written = False
        self._side = threading.Thread(target=self._side_loop, daemon=True)
        self._side.start()
        with cap:
            while not self.stop_ev.is_set():
                if tr.paused:                                   # duraklatıldı: hiçbir şey okunmaz
                    tr.dbg.update(stage="duraklatıldı")
                    self.last_tick = time.time()
                    if tick % 10 == 0 and self.cfg.get("status_file", True):
                        try:
                            tracker.write_status(STATUS_PATH, tr.status_dict(True))
                        except Exception:
                            pass
                    tick += 1
                    self.stop_ev.wait(0.5)
                    continue
                t0 = time.time()
                had_err = False
                frame = None
                try:
                    self._apply_regions()
                    frame, warn = cap.grab()
                    tr.dbg["source"] = cap.source
                    tr.dbg["capture"] = "WGC: %s · PrintWindow: %s" % (cap.diag["wgc"], cap.diag["printwindow"])
                    tr.dbg["fps_game"] = dict(cap.rates)
                    if not diag_written and (tick >= 10 or frame is not None and tick >= 3):
                        diag_written = True
                        write_capture_diag(cap.report())
                    if cap.window_lost():
                        lost_since = lost_since or time.time()
                        if time.time() - lost_since >= self.LOST_ALARM_SEC:
                            tr.set_game_lost(True)
                    else:
                        lost_since = None
                        tr.set_game_lost(False)
                    why = self._frozen_why(cap)
                    tr.set_frozen(bool(why), why)
                    if frame is None:
                        tr.dbg["warn"] = warn or "Görüntü alınamadı"
                    else:
                        tr.dbg["warn"] = ""
                        self.last_frame = frame
                        self._side_frame = frame                     # 4.6.8: yavaş işler bu kareyi kendi sırasıyla okur
                        jobs = [("log", tr.process_log)]
                        if tick % 2 == 0 and (self.cfg.get("genie_enabled") or self.cfg.get("save_lines")):
                            jobs.append(("chat", tr.process_chat))
                        if tick % 6 == 3 and self.cfg.get("inv_enabled"):
                            jobs.append(("inventory", tr.process_inventory))     # hızlı (renk sayımı)
                        for name, fn in jobs:
                            if self.stop_ev.is_set():
                                break
                            img = self._crop(frame, name)
                            if img is None:
                                continue
                            tr.dbg["stage"] = name
                            try:
                                fn(img)
                            except Exception:
                                had_err = True
                                self._err(name, traceback.format_exc())
                    if frame is not None:
                        try:
                            self._log_cut_check(frame)
                        except Exception:
                            self._err("mesaj kutusu bölgesi", traceback.format_exc())
                    tr.check_timers()
                    for idx in tr.take_shot_requests():          # olay anının ekran görüntüsü
                        if frame is not None:
                            tr.save_shot(idx, frame)
                    if tick % 15 == 0 and self.cfg.get("status_file", True):
                        tracker.write_status(STATUS_PATH, tr.status_dict(True))
                    if tick % 15 == 0:
                        tr.flush_journal()                      # 4.8: okunan satır günlüğü
                except Exception:
                    had_err = True
                    self._err("görüntü yakalama", traceback.format_exc())
                    self.stop_ev.wait(1.0)
                self._consec = self._consec + 1 if had_err else 0
                if self._consec >= 200:
                    self.q.put(("fatal", "Takip art arda hata verdiği için durdu (ayrıntı: hata_kaydi.txt)", "alarm"))
                    return
                tick += 1
                dt = time.time() - t0
                tr.dbg.update(stage="bekle", ticks=tick, ms=int(dt * 1000), errors=self.errors)
                self.last_tick = time.time()
                wait = period - dt if frame is not None else 1.0
                if wait > 0:
                    self.stop_ev.wait(wait)
        if self._side is not None:
            self._side.join(timeout=5)

    def _err(self, where, tb):
        self.errors += 1
        log_error(where, tb)
        if self.errors in (1, 5, 20) or self.errors % 100 == 0:
            self.q.put(("error", "%s: %s (toplam %d hata)" % (where, tb.strip().splitlines()[-1], self.errors), "warn"))

    def stop(self):
        self.stop_ev.set()
