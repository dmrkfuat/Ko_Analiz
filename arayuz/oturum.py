# -*- coding: utf-8 -*-
"""Takip oturumu: başlat / durdur / duraklat, rapor ve geçmiş kaydı, takibe devam (devam.json ya da güncellemeden
önceki geçmiş kaydı), bitişte fiyatı olmayan eşyaları sorma ve fiyat PR'ı."""
import collections, datetime, json, os, threading, time, traceback

import tkinter as tk
from tkinter import messagebox

import bolge_bul
import core
import itemdb
import ko_fiyat_pr
import tracker
import ui
from arayuz.ortak import BG, FG, PANEL, MUTED, GREEN, AMBER
from ortam import REPORT_DIR, STATUS_PATH, RESUME_PATH, log_error, save_cfg_file, open_path
from okuma import Worker, grab_game


class OturumBolumu(object):
    """App'in takip yaşam döngüsü metotları."""

    def _required_regions(self):
        req = ["log", "board", "alert", "hud"]
        if self.cfg.get("genie_enabled"):
            req.append("chat")
        if self.cfg.get("inv_enabled"):
            req.append("inventory")
        for opt, k in (("self_enabled", "self_hp"), ("weight_enabled", "weight")):
            if self.cfg.get(opt):
                req.append(k)
        return req

    def start(self, quiet=False):
        if self.worker:
            return True
        if not core.tesseract_version():
            self._warn("Tesseract OCR bulunamadı ya da çalışmıyor. Kur_ve_Baslat.bat'ı tekrar çalıştır.", quiet)
            return False
        if self.cfg.get("spot_auto", True):          # 4.4: Spot boş başlar, slot algılanınca kendiliğinden dolar
            self._spot_placeholder(False)
            self.var_spot.set("")
            self._spot_placeholder(True)
            self.cfg["spot"] = ""
        else:
            self._spot_commit()
            self.cfg["spot"] = self._spot_name()
        try:
            fr, warn, src, found = grab_game(self.cfg)
        except Exception:
            log_error("başlangıç yakalama", traceback.format_exc())
            fr, warn, src, found = None, "Görüntü alınamadı", "-", False
        if fr is None:
            self._warn("%s — oyunu aç (küçültülmüş olmasın) ve tekrar dene." % warn, quiet)
            return False
        H, W = fr.shape[:2]
        bad = [core.REGION_NAMES[k] for k in self._required_regions() if core.clamp_box(self.cfg["regions"].get(k), W, H) is None]
        if bad:
            self._warn("Şu bölgeler oyun görüntüsünün dışında ya da çok küçük: %s. 'Bölgeleri Ayarla' ile yeniden çiz "
                       "(ya da o özelliği Ayarlar'dan kapat)." % ", ".join(bad), quiet)
            return False
        save_cfg_file(self.cfg)
        self.tree.delete(*self.tree.get_children())
        self.ttree.delete(*self.ttree.get_children())
        self.events_live.delete(0, "end")
        self._coin_feed_t = 0
        self.alarm = None
        self.last_version = -1
        self.worker = self._new_worker()
        # 4.7.3: her Başlat'ta pazardan güncel veri (gelince bu takibe uygulanır; o ana kadar son bilinen fiyat)
        self._market_force = True
        self._market_apply_until = time.time() + 120
        self._market_tick()
        self.started_at = time.time()
        self.last_autosave = time.time()
        self._resume_t, self._resume_fail = time.time(), False       # 4.8: ilk devam kaydı bir dakika sonra
        self._sum_base, self._remind = None, {}
        self._dry_note = None
        try:
            self._apply_resume(quiet)            # 4.8: önceki (güncelleme / çökme öncesi) takip kaldığı yerden
        except Exception:
            # kayıt yüklenemedi: bozuk kayıt kenara alınır (her Başlat'ta yeniden denenmesin), takip temiz başlar
            log_error("takibe devam", traceback.format_exc())
            self._resume_quarantine()
            self.worker = self._new_worker()
            self.add_event("Önceki takip yüklenemedi (ayrıntı: hata_kaydi.txt): yeni takip başladı", "warn")
        self._resume_card_show(None)
        self.worker.start()
        if self.cfg.get("region_check", True):           # 4.8: bölgeler denenir, okunamayan otomatik düzeltilir
            w0 = self.worker
            self.after(15000, lambda: self._region_check(w0))
        paused = self.worker.tracker.paused              # 4.8: güncellemeden önce duraklatılmış takip
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_pause.config(state="normal", text="▶  Devam" if paused else "❚❚  Duraklat")
        self.btn_tur.config(state="normal")
        self._running_text = None
        if paused:                                       # şerit: 'Duraklatıldı … Devam ile sürdür' (ilk yenilemede)
            self._pill("❚❚ DURAKLATILDI", AMBER, "#2a2112")
        else:
            self._pill("● ÇALIŞIYOR", GREEN, "#10281d")
            self.set_banner("Takip çalışıyor…")
        self.add_event("Takip başladı%s (%s)" % (" · " + self.cfg["spot"] if self.cfg["spot"] else "",
                                                "oyun penceresi bulundu" if found else "oyun penceresi bulunamadı, ekrandan okunacak"), "info")
        return True

    def _new_worker(self):
        w = Worker(self.cfg, self.q, self.itemdb.copy())
        w.tracker.market_prices = self.market.prices(self.cfg) if self.cfg.get("market_enabled") else {}
        w.tracker.market_item_prices = self._market_items_now()
        return w

    def _region_check(self, w, tries=0):
        """4.8: takip başladıktan ~15 sn sonra açık özelliklerin bölgeleri denenir; okunamayan bölge için otomatik
        bulunan (okuyucunun doğruladığı) kutu kaydedilir. Oyun penceresi henüz yoksa birkaç kez yeniden denenir."""
        if w is not self.worker or w is None:
            return
        fr = getattr(w, "last_frame", None)
        if fr is None:
            if tries < 8:
                self.after(10000, lambda: self._region_check(w, tries + 1))
            return
        fr, cfg = fr.copy(), self.cfg

        def work():
            try:
                res = bolge_bul.kontrol(fr, cfg)
            except Exception:
                log_error("bölge kontrolü", traceback.format_exc())
                return
            if res:
                self.q.put(("ui", lambda: self._region_fix(w, res), None))
        threading.Thread(target=work, daemon=True).start()

    def _region_fix(self, w, res):
        if w is not self.worker:
            return
        regions = {k: list(v) for k, v in self.cfg["regions"].items()}
        for k, (_old, new, _note) in res.items():
            regions[k] = list(new)
        self._calibrate_save(regions, self.cfg.get("regions_space", "client"))
        names = ", ".join("%s (%s)" % (core.REGION_NAMES.get(k, k), r[2]) for k, r in res.items())
        w.tracker.log("bilgi", "Okunamayan bölgeler otomatik düzeltildi: %s · istersen 'Bölgeleri Ayarla'dan bak"
                      % names, "notice")

    def _finish_worker(self):
        w = self.worker
        if not w:
            return None
        w.stop()
        w.join(timeout=10)
        w.tracker.finish()
        self.worker = None
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.btn_pause.config(state="disabled", text="❚❚  Duraklat")
        self.btn_tur.config(state="disabled")
        self._show_tur_undo(False)
        self._pill("● HAZIR", AMBER, "#2a2112")
        self.btn_cal.config(state="normal")
        self.alarm = None
        if self.cfg.get("status_file", True):
            try:
                tracker.write_status(STATUS_PATH, w.tracker.status_dict(False))
            except Exception:
                log_error("durum dosyası", traceback.format_exc())
        return w.tracker

    def stop(self, show=True, ask=False):
        tr = self._finish_worker()
        if not tr:
            return
        self._end_session(tr, show, ask)

    # ------------------------------------------------- 4.8: takibe devam (güncelleme / çökme / zorla kapanma)
    # Takip sürerken durum RESUME_EVERY sn'de bir devam.json'a yazılır (birleştirme: Engin'in 'oturuma devam'ı).
    # Program çökerse, zorla kapatılırsa ya da bilgisayar kapanırsa takip kaybolmaz: açılışta ana ekranda 'Kaldığı
    # yerden devam' / 'Raporla ve bitir' kartı çıkar; kapalı kalınan süre duraklama sayılır. Takip düzgün bitince
    # (rapor + geçmiş yazılınca) kayıt silinir. Kayıttaki "neden": "otomatik" (takip sürerken yazıldı: açılışta
    # bulunursa program beklenmedik kapanmıştır) | "guncelleme" | "hata" (takip art arda hatayla durdu).
    RESUME_EVERY = 60
    RESUME_MAX_AGE = 24 * 3600      # açılışta bundan eski yarım kayıt sorulmadan raporlanır
    RESUME_TRIVIAL_SEC = 120        # bundan kısa ve boş (coin / drop yok) kayıt sorulmaz, silinir
    RESUME_WHY = {"guncelleme": "güncellemeden önceki takip", "otomatik": "yarım kalan takip",
                  "hata": "hatayla duran takip"}

    def _resume_tick(self):
        """Her saniye çağrılır; takip sürüyorsa RESUME_EVERY sn'de bir devam kaydını yazar."""
        w = self.worker
        if not w or time.time() - getattr(self, "_resume_t", 0.0) < self.RESUME_EVERY:
            return
        self._resume_t = time.time()
        tr = w.tracker
        ok = self._save_resume(tr, reason="otomatik", paused=bool(tr.paused), quiet=getattr(self, "_resume_fail", False))
        self._resume_fail = not ok

    def _save_resume(self, tr, reason="guncelleme", paused=False, quiet=False):
        """Süren takibi devam.json'a yazar (yeni süreç _apply_resume ile kaldığı yerden sürdürür). True = yazıldı.
        paused: takip duraklatılmıştı (yeni süreç de duraklatılmış yükler). quiet: hata kaydına yazma (dakikalık
        kayıt art arda yazılamıyorsa aynı hata her dakika yinelenmesin)."""
        try:
            st = tr.export_state()
            st["paused"] = bool(paused)
            data = {"surum": core.VERSION, "neden": reason, "tracker": st,
                    "app": {"sum_base": self._sum_base, "started_at": self.started_at}}
            tmp = RESUME_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, RESUME_PATH)
            return True
        except Exception:
            if not quiet:
                log_error("takibe devam kaydı", traceback.format_exc())
            return False

    def _load_resume(self):
        try:
            with open(RESUME_PATH, encoding="utf-8") as f:
                d = json.load(f)
            return d if (d.get("tracker") or {}).get("started") else None
        except (OSError, ValueError):
            return None

    def _drop_resume(self):
        for p in (RESUME_PATH, RESUME_PATH + ".tmp"):
            try:
                os.remove(p)
            except OSError:
                pass

    def _resume_quarantine(self):
        """Yüklenemeyen kayıt silinmez, kenara alınır (devam.json.bozuk): neden yüklenemediği incelenebilsin."""
        try:
            os.replace(RESUME_PATH, RESUME_PATH + ".bozuk")
        except OSError:
            self._drop_resume()

    def _resume_trivial(self, st):
        """Birkaç saniyelik, coin / drop görmemiş takip: sorulacak / sürdürülecek bir şey yok."""
        try:
            return (float(st.get("active") or 0) < self.RESUME_TRIVIAL_SEC and not int(st.get("coins") or 0)
                    and not st.get("items"))
        except (TypeError, ValueError):
            return False

    def _resume_brief(self, d):
        """Kayıtlı takibin kısa tanımı: (başlık, açıklama). Kart, olay akışı ve soru penceresi aynı metni kullanır."""
        st = d["tracker"]
        drops = sum(int(x[3]) for x in st.get("items") or [] if len(x) >= 4)
        head = "%s'de başlayan takip · süre %s · %s coin%s" % (
            datetime.datetime.fromtimestamp(float(st["started"])).strftime("%d.%m %H:%M"),
            core._hms(int(st.get("active") or 0)), core.fmt_coin(st.get("coins") or 0),
            " · %d drop" % drops if drops else "")
        saved = datetime.datetime.fromtimestamp(float(st.get("saved") or 0)).strftime("%d.%m %H:%M")
        why = {"otomatik": "Program takip sürerken kapanmış",
               "hata": "Takip art arda hata verip durmuştu",
               "guncelleme": "Güncelleme sırasında kaydedilmiş"}.get(d.get("neden"), "Önceki çalışmadan kalmış")
        return head, "%s (son kayıt %s)" % (why, saved)

    def _resume_boot(self):
        """Açılışta: önceki çalışmadan kalan devam kaydı (program takip sürerken çökmüş / zorla kapatılmış /
        bilgisayar kapanmış ya da güncellemeden sonra takip başlatılamamış). Çok eskiyse sorulmadan raporlanır;
        değilse ana ekranda 'Kaldığı yerden devam' / 'Raporla ve bitir' kartı çıkar."""
        if self.worker:
            return
        d = self._load_resume()
        if not d:
            return
        st = d["tracker"]
        if self._resume_trivial(st):
            self._drop_resume()
            return
        head, why = self._resume_brief(d)
        if time.time() - float(st.get("saved") or 0) > self.RESUME_MAX_AGE:
            if self._finish_saved(st):
                self.add_event("Yarım kalan takip son kaydından raporlandı: %s" % head, "info")
            return
        self._resume_card_show(d)
        msg = "Yarım kalan takip bulundu: %s. %s." % (head, why)
        self.add_event(msg + " Ana ekrandan 'Kaldığı yerden devam' ya da 'Raporla ve bitir'.", "warn")
        if d.get("neden") != "guncelleme":
            if self.tray:
                self.tray.notify("Yarım kalan takip var: programı açıp devam et ya da raporla.")
            if self.tg.ready():
                self.tg.notify("⚠️ KO Takip takip sürerken kapanmış. " + msg + " Programı açıp 'Kaldığı yerden devam' "
                               "ya da 'Raporla ve bitir'i seç.", "info", kind="devam")

    def _resume_continue(self):
        """Karttaki 'Kaldığı yerden devam': kayıt ne kadar eski olursa olsun sorulmadan sürdürülür."""
        if self.worker:
            return
        self._resume_force = True
        try:
            self.start()
        finally:
            self._resume_force = False

    def _resume_finish(self):
        """Karttaki 'Raporla ve bitir': kayıt son yazıldığı andaki hâliyle rapora ve geçmişe yazılır."""
        if self.worker:
            return
        d = self._load_resume()
        self._resume_card_show(None)
        if d:
            self._finish_saved(d["tracker"], show=True)      # rapor penceresi de açılır (düğmeye basan görmek ister)

    RESUME_ASK_SEC = 1800       # devam kaydı bundan eskiyse (ör. güncellemeden sonra oyun açılmadı) sorulur

    def _resume_state(self, quiet):
        """Sürdürülecek durum: (tracker durumu, app durumu, açıklama) ya da (None, None, None).
        1) devam.json (bu sürümün güncellemesi: birebir); 2) güncellemeden hemen sonra geçmişteki son takip
        (önceki sürüm güncellemede takibi bitirip geçmişe / rapora yazar: toplamlar birebir, zamanlar yaklaşık).
        Yalnız güncellemeden sonraki ilk Başlat'ta: 'Durdur ve Rapor'dan sonra Başlat her zaman yeni takip açar."""
        after_update, self._after_update = self._after_update, False
        force = bool(getattr(self, "_resume_force", False))
        d = self._load_resume()
        if d and self._resume_trivial(d["tracker"]) and not force:
            self._drop_resume()                     # birkaç saniyelik boş takip: sürdürülecek bir şey yok
            d = None
        if d:
            st = d["tracker"]
            age = time.time() - float(st.get("saved") or 0)
            if force or age <= self.RESUME_ASK_SEC:
                pass
            elif quiet:
                # kendiliğinden başlatmada (zamanlayıcı) eski kayıt sorulmadan sürdürülmez. Kayıt artık her dakika
                # yeniden yazıldığı için yerinde de bırakılamaz: kaybolmasın diye rapora ve geçmişe yazılır.
                self._finish_saved(st)
                return None, None, None
            else:
                head, why = self._resume_brief(d)
                q = ("%s:\n%s\n\nKaldığı yerden devam edilsin mi?\n"
                     "(Hayır: o takip rapora ve geçmişe yazılır, yeni takip başlar.)" % (why, head))
                if not messagebox.askyesno("KO Takip — takibe devam", q):
                    self._finish_saved(st)
                    return None, None, None
            # kayıt burada silinmez: _apply_resume yükleme başarılı olunca siler (yüklenemeyen kayıt kenara alınır)
            self._resume_file = True
            return st, d.get("app") or {}, self.RESUME_WHY.get(d.get("neden"), "önceki takip")
        if after_update:
            parts = tracker.session_parts(self.history.sessions, within=900)
            # yalnız bu program açılmadan önce biten takip (önceki sürüm güncellemede bitirip yazdı); bu programda
            # 'Durdur ve Rapor' ile biten takip sürdürülmez
            boot = getattr(self, "_boot_t", time.time())
            parts = [p for p in parts if (p.get("end") or 0) <= boot]
            if parts:
                text = ""
                rep = parts[0].get("report") or ""
                try:
                    with open(rep + ".txt", encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    pass
                return tracker.state_from_history(parts, text), None, "önceki sürümün kaydettiği takip"
        return None, None, None

    def _apply_resume(self, quiet):
        st, app, what = self._resume_state(quiet)
        if not st:
            return
        tr = self.worker.tracker
        if st.get("carried") and not st.get("approx_until"):
            # 4.8: eski sürümün devam kaydında yaklaşık bölümün sonu yok: devralınan geçmiş kaydının bitişi
            ends = [h.get("end") or 0 for h in self.history.sessions if h.get("id") in st["carried"]]
            if ends:
                st["approx_until"] = max(ends)
        tr.import_state(st)
        if getattr(self, "_resume_file", False):
            # yüklendi: kullanılan kayıt silinir, sürdürülen takibin kaydı ilk saniyede yeniden yazılır
            self._resume_file = False
            self._drop_resume()
            self._resume_t = 0.0
        tr.journal_preload()                                 # 4.8: okunan satır günlüğü güncellemeden önceyle
        paused = bool(st.get("paused"))
        if paused:
            tr.pause(quiet=True)                             # 4.8: güncellemeden önce duraklatılmıştı
        fixed = getattr(tr, "_pot_fixed", None)
        if fixed:                                            # 4.8: eski kuralla sayılmış yanlış okumalar çıkarıldı
            tr.log("pot", "Pot masrafı düzeltildi: yanlış okumadan sayılan %s harcamadan çıkarıldı" % ", ".join(
                "%s ×%d" % x for x in fixed.items()))
        s = tr.snapshot()
        if app and app.get("sum_base"):
            self._sum_base = app["sum_base"]                 # saatlik özet kaldığı saatten sürer
            self.started_at = app.get("started_at") or self.started_at
        else:
            self._summary_text(s, reset=True)                # sonraki saatlik özet yalnız bundan sonrasını yazar
        self.cfg["spot"] = s.get("slot") or self.cfg.get("spot", "")
        try:
            self._refill_live(tr)                            # 4.8: ana ekrandaki olay akışı da kaldığı yerden
        except Exception:
            log_error("olay akışını doldurma", traceback.format_exc())
        msg = "Takip kaldığı yerden %s (%s): süre %s · coin %s · tahmini kazancın %s" % (
            "yüklendi, DURAKLATILMIŞ" if paused else "sürüyor",
            what, core._hms(s.get("active_sec", 0)), core.fmt_coin(s["coins"]), core.fmt_coin(s["value_me"]))
        if paused:
            msg += " — devam için '▶ Devam' ya da Telegram'dan /devam"
        self.add_event(msg, "info")
        if self.tg.ready():
            self.tg.notify("♻️ " + msg, "info", kind="devam")

    def _finish_saved(self, st, show=False):
        """Sürdürülmeyen devam kaydını bitmiş takip olarak rapora / geçmişe yazar. True = yazıldı (kayıt silindi).
        Yazılamazsa kayıt silinmez, devam.json.bozuk olarak kenara alınır (takip kaybolmasın; eskiden siliniyordu)."""
        try:
            tr = tracker.Tracker(self.cfg, lambda *a, **k: None, self.itemdb.copy())
            tr.import_state(st, now=float(st.get("saved") or time.time()))
            tr.finish()
            tr.ended = float(st.get("saved") or tr.ended)
            self._end_session(tr, show=show)
            return True
        except Exception:
            log_error("devam kaydını bitirme", traceback.format_exc())
            self._resume_quarantine()
            self._resume_card_show(None)
            self.add_event("Yarım kalan takip raporlanamadı (ayrıntı: hata_kaydi.txt); kayıt silinmedi, "
                           "devam.json.bozuk adıyla saklandı", "warn")
            return False

    def _end_session(self, tr, show=True, ask=False):
        """Takibin sonu. Rapor ve geçmiş yazılınca devam kaydı silinir (sonraki Başlat yeni takip açar). Yazılırken
        hata olursa kayıt kalır: açılışta 'devam et' / 'raporla ve bitir' sorulur, takip kaybolmaz."""
        self._end_session_do(tr, show, ask)
        self._drop_resume()
        self._resume_card_show(None)

    def _end_session_do(self, tr, show=True, ask=False):
        """Rapor, geçmiş kaydı, Telegram bitiş özeti (4.8: sürdürülen takipte önceki parçalar silinir)."""
        snap = tr.snapshot()
        # 4.4: fiyatı olmayan eşyaları sor (zamanlayıcı / kapatma gibi kendiliğinden durmalarda sorulmaz)
        if ask and show and self.cfg.get("price_ask", True):
            rows = self._unpriced(snap)
            if rows:
                try:
                    if self._ask_prices(rows):
                        self._items_changed()
                        tr.update_itemdb(self.itemdb.copy())
                        snap = tr.snapshot()
                except Exception:
                    log_error("fiyat sorma", traceback.format_exc())
        try:
            snap["hours"] = tr.hours_detail()
        except Exception:
            log_error("saatlik veri", traceback.format_exc())
        self.last_snap = snap
        try:
            self._refresh(snap, force=True)
        except Exception:
            # 4.8: ekran yenilemesindeki bir hata raporun / geçmiş kaydının yazılmasını engellemesin
            log_error("bitişte ekran yenileme", traceback.format_exc())
        min_sec = int(self.cfg.get("report_min_min", 15) or 0) * 60
        dur = int(snap.get("active_sec") or 0)
        if min_sec and dur < min_sec:
            # 4.8: kısa takip (ör. yanlışlıkla Başlat): rapor, geçmiş kaydı ve Telegram bitiş özeti oluşmaz
            msg = "Takip %s sürdü (%d dk'dan kısa): rapor ve geçmiş kaydı oluşturulmadı." % (core._hms(dur), min_sec // 60)
            self.set_banner("Durduruldu. " + msg)
            self.add_event(msg, "info")
            if show:
                self._price_pr(blocking=False)
            return
        self.set_banner("Durduruldu. Rapor hazır.")
        res = self._save_report(tr)
        try:
            for sid in getattr(tr, "carried", None) or []:     # 4.8: güncellemeden önceki parça tek kayda katılır
                self.history.delete(sid)
            segs0 = snap.get("slots") or []
            segs = itemdb.merge_short_slots(segs0, min_sec)      # 4.8: kısa slot parçası komşusuna katılır
            if len(segs) >= 2 or (len(segs0) >= 2 and segs):     # 4.4: slot değiştiyse her slot ayrı kayıt
                for g in segs:
                    self.history.add(itemdb.session_from_slot(snap, g, tr.slot_hours(g), res[1] if res else ""))
            else:
                self.history.add(itemdb.session_from_snapshot(snap, self.cfg.get("spot", ""), res[1] if res else ""))
            self._fill_history()
        except Exception:
            log_error("geçmiş", traceback.format_exc())
        if self.tray:
            self.tray.notify("Takip durdu. Tahmini kazancın: %s" % core.fmt_coin(snap["value_me"]))
        if self.tg.ready() and self.cfg.get("tg_end_summary", True):            # 4.2: bitiş özeti
            try:
                self.tg.send_text("🏁 Takip bitti\n" + self._session_text(snap), silent=core.in_quiet_hours(self.cfg), kind="bitti")
            except Exception:
                log_error("telegram bitiş özeti", traceback.format_exc())
        if show:
            self._price_pr(blocking=False)             # 4.5: fiyat değişikliklerini PR olarak gönder
        if res and show:
            self._show_report(*res)

    # ------------------------------------------------- 4.5: fiyat PR'ı
    def _price_pr_payload(self):
        local = {"items": [dict(name=n, **v) for n, v in self.itemdb.items.items()]}
        try:
            with open(self.ITEMS_BASE, encoding="utf-8") as f:
                base = json.load(f)
        except (OSError, ValueError):
            base = {}
        ch = ko_fiyat_pr.local_changes(itemdb.parse_items_json(local), itemdb.parse_items_json(base))
        key = json.dumps(ch, sort_keys=True)
        return local, base, ch, key

    def _price_pr(self, blocking=False):
        """Yerel fiyat değişikliklerini depoya PR olarak gönderir. blocking: program kapanırken (en çok ~15 sn)."""
        if not (self.cfg.get("price_pr") and self.cfg.get("gh_token", "").strip()):
            return
        th = getattr(self, "_pr_thread", None)
        if th is not None and th.is_alive():
            # bir gönderim zaten sürüyor (ör. Durdur'dan hemen sonra kapatıldı): ikinciyi başlatma, bitmesini bekle
            if blocking:
                self.set_banner("Fiyat değişiklikleri gönderiliyor…")
                self.update_idletasks()
                th.join(timeout=20)
                self._drain()
            return
        local, base, ch, key = self._price_pr_payload()
        if not ch or key == getattr(self, "_pr_sent", None):
            return
        token = self.cfg["gh_token"].strip()
        # dal / PR başlığı: karakter adı (token kullanıcı adını okuyamayabilir)
        who = (self.cfg.get("main_name") or "").strip() or (self.last_snap or {}).get("main", "")
        who = "" if who in ("", "Karakter") else who

        def report(res=None, err=None):
            if err:
                self.add_event("Fiyat PR'ı gönderilemedi: %s" % err, "warn")
                return
            self._pr_sent = key
            if res["status"] in ("acildi", "guncellendi"):
                txt = "Fiyat PR'ı %s: #%s (%s)" % ("açıldı" if res["status"] == "acildi" else "güncellendi", res["pr"],
                                                   ", ".join(res["items"][:5]) + (" …" if len(res["items"]) > 5 else ""))
                self.add_event(txt, "info")
                if self.tg.ready():
                    self.tg.send_text("📝 %s\n%s" % (txt, res.get("url") or ""), silent=True, kind="fiyat_pr")

        def job(http=None):
            try:
                res = ko_fiyat_pr.send(token, local, base, who=who, **({"http": http} if http else {}))
                return res, None
            except ko_fiyat_pr.PRError as e:
                return None, str(e)
            except Exception as e:                       # ağ hatası vb.: takip/kapanış asla bozulmasın
                log_error("fiyat PR", traceback.format_exc())
                return None, str(e)[:150]

        if blocking:
            self.set_banner("Fiyat değişiklikleri gönderiliyor…")
            self.update_idletasks()
            res, err = job(lambda m, u, t, d=None: ko_fiyat_pr._http(m, u, t, d, timeout=6))
            report(res, err)
        else:
            def bg():
                res, err = job()
                if res is not None:
                    self._pr_sent = key                 # kapanış hemen gelirse aynı içerik tekrar gönderilmesin
                self.q.put(("ui", lambda: report(res, err), None))
            self._pr_thread = threading.Thread(target=bg, daemon=True)
            self._pr_thread.start()

    def toggle_pause(self):
        w = self.worker
        if not w:
            return
        if w.tracker.paused:
            w.tracker.resume()
            self.btn_pause.config(text="❚❚  Duraklat")
        else:
            w.tracker.pause()
            self.btn_pause.config(text="▶  Devam")
        self._running_text = None

    # ------------------------------------------------- 4.4: fiyatı olmayan eşyalar
    def _unpriced(self, s):
        """Oturumda düşen ama fiyatı olmayan eşyalar: [(ad, adet)] (çoktan aza). Değersizler ve 'sorma' denenler hariç."""
        skip = {x.lower() for x in core.split_names(self.cfg.get("price_skip", ""))}
        prices = s.get("prices") or {}
        noearn = set(s.get("noearn") or ())                    # 4.8: kazanca dahil olmayanın fiyatı sorulmaz
        cnt = collections.Counter()
        for _who, ctr in s["items"].items():
            for label, c in ctr.items():
                if label != "Coin" and not prices.get(label) and label.lower() not in skip and label not in noearn:
                    cnt[label] += c
        return cnt.most_common(30)

    def _ask_prices(self, rows):
        """Fiyat sorma penceresi (modal). Dönüş: değişiklik yapıldıysa True."""
        win = tk.Toplevel(self)
        win.title("Fiyatı olmayan eşyalar")
        win.configure(bg=BG)
        win.transient(self)
        tk.Label(win, text="Bu oturumda düşen ama fiyatı olmayan eşyalar", bg=BG, fg=FG,
                 font=ui.font(12, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(win, text="Fiyat: 50000, 50k, 1.5m gibi · boş = sonra sor · 0 = fiyatsız kalsın, bir daha sorma\n"
                           "Değersiz: sayılmaz, rapora ve drop listesine girmez",
                 bg=BG, fg=MUTED, font=ui.font(9), justify="left").pack(anchor="w", padx=14, pady=(0, 8))
        box = tk.Frame(win, bg=PANEL)
        box.pack(fill="both", expand=True, padx=14)
        ents = []
        for i, (name, c) in enumerate(rows):
            tk.Label(box, text=name, bg=PANEL, fg=FG, anchor="w", font=ui.font(10)).grid(row=i, column=0, sticky="w",
                                                                                         padx=(10, 6), pady=2)
            tk.Label(box, text="×%d" % c, bg=PANEL, fg=MUTED, font=ui.font(9)).grid(row=i, column=1, padx=6)
            pv, jv = tk.StringVar(), tk.BooleanVar(value=False)
            self._entry(box, pv, 12).grid(row=i, column=2, padx=6, pady=2)
            tk.Checkbutton(box, text="değersiz", variable=jv, bg=PANEL, fg=FG, selectcolor=PANEL,
                           activebackground=PANEL, activeforeground=FG).grid(row=i, column=3, padx=(6, 10))
            ents.append((name, pv, jv))
        res = {"changed": False}

        def save():
            skip = core.split_names(self.cfg.get("price_skip", ""))
            todo = []
            for name, pv, jv in ents:
                txt = pv.get().strip()
                try:
                    price = itemdb.parse_price(txt) if txt else None
                except ValueError as e:
                    messagebox.showerror("KO Takip", str(e), parent=win)
                    return
                todo.append((name, price, jv.get()))
            for name, price, junk in todo:
                prev = self.itemdb.items.get(name, {})
                if junk:
                    self.itemdb.set(name, prev.get("price", 0), False, prev.get("aliases"), junk=True)
                elif price:
                    self.itemdb.set(name, price, prev.get("valuable", False), prev.get("aliases"))
                elif price == 0:
                    if name not in self.itemdb.items:
                        self.itemdb.set(name, 0, False)
                    if name.lower() not in {x.lower() for x in skip}:
                        skip.append(name)
                else:
                    continue
                res["changed"] = True
            self.cfg["price_skip"] = ", ".join(skip)
            save_cfg_file(self.cfg)
            win.destroy()

        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", padx=14, pady=12)
        self._btn(row, "Kaydet ve rapora geç", save, bg="#2f9e5a", bold=True).pack(side="left")
        self._btn(row, "Atla", win.destroy).pack(side="left", padx=8)
        win.bind("<Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        win.focus_set()
        self.wait_window(win)
        return res["changed"]

    def _resume_after_update(self):
        """Güncellemeden sonra takibi kendiliğinden başlat (oyun penceresi henüz hazır değilse 30 sn'de bir, 10 dk)."""
        if self.worker:
            return
        if self.start(quiet=True):
            self.add_event("Güncellemeden sonra takip yeniden başladı", "info")
            return
        n = getattr(self, "_resume_try", 0) + 1
        self._resume_try = n
        if n < 20:
            self.after(30000, self._resume_after_update)
        else:
            self._resume_boot()             # 4.8: 10 dk'da başlatılamadı (oyun kapalı): karar ana ekrandaki kartta

    # ---------------------------------------------------------- rapor
    def _autosave(self):
        try:
            os.makedirs(REPORT_DIR, exist_ok=True)
            with open(os.path.join(REPORT_DIR, "_otomatik_kayit.txt"), "w", encoding="utf-8") as f:
                f.write(core.build_report(self.worker.tracker))
        except Exception:
            log_error("otomatik kayıt", traceback.format_exc())

    def _save_report(self, tr):
        try:
            os.makedirs(REPORT_DIR, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            base = os.path.join(REPORT_DIR, "rapor_" + stamp)
            text = core.build_report(tr)
            with open(base + ".txt", "w", encoding="utf-8") as f:
                f.write(text)
            with open(base + ".html", "w", encoding="utf-8") as f:
                f.write(core.build_html(tr, base_dir=REPORT_DIR))
            with open(base + ".csv", "w", encoding="utf-8-sig") as f:
                f.write(core.build_csv(tr))
            return text, base
        except Exception:
            tb = traceback.format_exc()
            log_error("rapor", tb)
            messagebox.showerror("KO Takip", "Rapor kaydedilemedi:\n%s" % tb.strip().splitlines()[-1])
            return None

    def _show_report(self, text, base):
        win = tk.Toplevel(self)
        win.title("KO Takip Raporu")
        win.geometry("560x620")
        win.configure(bg=BG)
        box = tk.Text(win, bg=PANEL, fg=FG, font=("Consolas", 11), relief="flat", wrap="word")
        box.pack(fill="both", expand=True, padx=10, pady=10)
        box.insert("1.0", text)
        box.config(state="disabled")
        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", padx=10, pady=(0, 10))

        def copy():
            self.clipboard_clear()
            self.clipboard_append(text)

        self._btn(row, "Kopyala", copy).pack(side="left")
        self._btn(row, "Tarayıcıda aç", lambda: open_path(base + ".html")).pack(side="left", padx=6)
        self._btn(row, "Klasörü aç", lambda: open_path(REPORT_DIR)).pack(side="left")
        tk.Label(win, text="Kaydedildi: Raporlar\\%s.txt / .html / .csv  ·  Geçmiş sekmesine eklendi" % os.path.basename(base),
                 bg=BG, fg=MUTED).pack(anchor="w", padx=10, pady=(0, 8))
