# -*- coding: utf-8 -*-
"""Web arayüzünün uygulamaya bağlantısı (birleştirme: Engin'in web arayüzü, bizim çekirdeğin üstünde).

Web arayüzü ikinci bir penceredir: aynı takibi, aynı ayarları, aynı eşya listesini gösterir; masaüstü penceresi
yerinde durur (bölge çizme, Test Et ve ayarların tamamı hâlâ orada). Sunucu (web/sunucu.py) ayrı iş parçacığında
çalışır ve Tk'ye dokunamaz:
  - VERİ: sunucu takipçinin kilitli kopyasını okur (web/veri.py); arayüz iş parçacığı beklemez.
  - KOMUT: sunucu web_komut(...) çağırır; iş kuyruğa konur, arayüz iş parçacığı _web_pump ile (60 ms'de bir) çalıştırır,
    sunucu sonucu bekler. Böylece Başlat / Durdur / eşya kaydı gibi işler düğmeye basılmış gibi aynı yoldan geçer.
Komutlar (_wk_<ad>) kullanıcıya gösterilecek reddi ValueError ile bildirir; pencere açan (modal) yollar kullanılmaz:
web'den gelen komut masaüstünde bir soru penceresinin kapanmasını beklemez."""
import collections, os, queue, re, threading, time, traceback

import capture
import core
import itemdb
from ortam import REPORT_DIR, SHOT_DIR, log_error, open_path
from web import pencere, sunucu


class WebBolumu(object):
    """App'in web arayüzü metotları."""

    WEB_PUMP_MS = 60
    WEB_CANLI_SN = 7.0             # sayfa bu kadar saniye içinde durum sorduysa açık sayılır (gizliyken 5 sn'de bir sorar)
    WEB_BEKLE_SN = 25.0            # uygulama penceresi bu sürede hiç durum sormazsa sayfa varsayılan tarayıcıda açılır
    WEB_YAVAS = {"baslat": 60.0, "durdur": 60.0, "devam": 60.0, "devam_bitir": 60.0}      # uzun sürebilen komutlar (sn)

    def _web_init(self):
        self.web = None                                   # açıkken web.sunucu.Sunucu
        self._web_q = queue.Queue()                       # sunucudan gelen işler (arayüz iş parçacığında çalışır)
        self._ev_log = collections.deque(maxlen=600)      # canlı olaylar (zaman, metin, tür): web 'Olaylar' sayfası
        self._rs_data = None                              # yarım kalan takip kartı (başlık, neden) ya da None
        self._web_son_rapor = None                        # web'den durdurulan son takibin geçmiş kaydı (rapor için)

    # ------------------------------------------------------------ sunucu / pencere
    def web_baslat(self):
        """Sunucuyu (kapalıysa) açar ve döndürür."""
        if self.web is None:
            self.web = sunucu.Sunucu(self)
            self.after(self.WEB_PUMP_MS, self._web_pump)
            self.add_event("Web arayüzü açık (yalnız bu bilgisayardan erişilir)", "info")
        return self.web

    def web_ac(self, sayfa="canli"):
        """Başlıktaki 'Web' düğmesi / tepsi menüsü: sunucuyu açar, sayfayı ayrı pencerede gösterir."""
        try:
            srv = self.web_baslat()
        except Exception:
            log_error("web arayüzü", traceback.format_exc())
            self.add_event("Web arayüzü açılamadı (ayrıntı: hata_kaydi.txt)", "warn")
            return None
        # Sayfa zaten açıksa (son saniyelerde bu sunucunun anahtarıyla durum sorduysa) yeni pencere açılmaz, açık olan
        # öne getirilir. Eski anahtarlı (program yeniden açılmadan kalma) sayfa sorgu atamaz: yenisi açılır.
        if time.time() - srv.son_istek < self.WEB_CANLI_SN:
            try:
                hw = pencere.acik_pencere(capture.list_windows())
            except Exception:
                hw = None
            if hw and pencere.one_getir(hw):
                return "acik"
        t0 = time.time()
        how = pencere.ac(srv.adres(sayfa))
        if how is None:
            self.add_event("Web arayüzünün penceresi açılamadı: Edge / Chrome ya da varsayılan tarayıcı bulunamadı", "warn")
        elif how == "uygulama":
            self.after(int(self.WEB_BEKLE_SN * 1000), lambda: self._web_acildi_mi(srv, t0, sayfa))
        return how

    def _web_acildi_mi(self, srv, t0, sayfa):
        """Güvenlik ağı: Edge / Chrome penceresi açıldıysa sayfa bu arada durum sormuştur. Hiç sormadıysa pencere
        açılamamıştır (tarayıcı başlamadı / engellendi): düğme 'hiçbir şey yapmıyor' görünmesin diye sayfa varsayılan
        tarayıcıda açılır."""
        if self.web is not srv or srv.son_istek >= t0:
            return
        if pencere.tarayicida_ac(srv.adres(sayfa)):
            self.add_event("Web arayüzünün penceresi açılmadı: sayfa varsayılan tarayıcıda açıldı", "warn")
        else:
            self.add_event("Web arayüzünün penceresi açılamadı (Edge / Chrome başlamadı, varsayılan tarayıcı da açılamadı)", "warn")

    def web_durdur(self):
        srv, self.web = self.web, None
        if srv is not None:
            srv.durdur()

    def _web_pump(self):
        """Sunucunun kuyruğa koyduğu işleri arayüz iş parçacığında çalıştırır (sunucu açıkken 60 ms'de bir)."""
        if self.web is None:
            return
        for _ in range(20):
            try:
                job = self._web_q.get_nowait()
            except queue.Empty:
                break
            job()
        self.after(self.WEB_PUMP_MS, self._web_pump)

    def _web_call(self, fn, timeout=10.0):
        """Sunucunun iş parçacığından: fn'i arayüz iş parçacığında çalıştırır, sonucunu döndürür. fn'in ValueError'ı
        (kullanıcıya gösterilecek ret) aynen iletilir; başka hata kaydedilip genel bir ret olur."""
        box, done = {}, threading.Event()

        def job():
            try:
                box["r"] = fn()
            except ValueError as e:
                box["v"] = str(e)
            except Exception:
                box["x"] = traceback.format_exc()
            done.set()

        self._web_q.put(job)
        if not done.wait(timeout):
            raise TimeoutError("arayüz yanıt vermedi")
        if "v" in box:
            raise ValueError(box["v"])
        if "x" in box:
            log_error("web komutu", box["x"])
            raise ValueError("İşlem başarısız (ayrıntı: hata_kaydi.txt)")
        return box.get("r")

    def web_komut(self, b):
        """Sunucunun iş parçacığından çağrılır: {'a': komut, ...} -> sonuç sözlüğü. Bilinmeyen komut ValueError."""
        a = str(b.get("a") or "")
        fn = getattr(self, "_wk_" + a, None) if re.match(r"^[a-z_]{1,24}$", a) else None
        if fn is None:
            raise ValueError("Bilinmeyen komut: %s" % a[:24])
        return self._web_call(lambda: fn(b), self.WEB_YAVAS.get(a, 10.0))

    # ------------------------------------------------------------ komutlar (arayüz iş parçacığında)
    def _web_son_uyari(self, mark):
        """mark'tan sonra olay akışına düşen son uyarı metni (Başlat'ın neden başlamadığı)."""
        for e in reversed(list(self._ev_log)):
            if e is mark:
                break
            if e[2] in ("warn", "alarm"):
                return e[1]
        return ""

    def _wk_baslat(self, b):
        if self.worker:
            return {"ok": True}
        mark = self._ev_log[-1] if self._ev_log else None
        ok = bool(self.start(quiet=True))                  # quiet: uyarılar pencere açmaz, olay akışına düşer
        return {"ok": ok, "mesaj": "" if ok else self._web_son_uyari(mark)}

    def _wk_durdur(self, b):
        if not self.worker:
            return {"ok": True}
        once = {s.get("id") for s in self.history.sessions}
        self.stop(show=False)                              # rapor penceresi / fiyat sorusu açılmaz; rapor yine yazılır
        try:
            self._price_pr(blocking=False)
        except Exception:
            log_error("fiyat PR (web)", traceback.format_exc())
        yeni = [s for s in self.history.sessions if s.get("id") not in once and s.get("report")]
        self._web_son_rapor = max(yeni, key=lambda s: s.get("end") or 0)["id"] if yeni else None
        return {"ok": True, "rapor": self._web_son_rapor}

    def _wk_duraklat(self, b):
        self.toggle_pause()
        return {"duraklatildi": bool(self.worker and self.worker.tracker.paused)}

    def _wk_tur(self, b):
        self._new_tur()

    def _wk_tur_geri(self, b):
        self._undo_tur()

    def _wk_uyari_kapat(self, b):
        self.ack_alarm()

    def _wk_ses(self, b):
        self.toggle_mute()
        return {"sessiz": bool(self.muted)}

    def _wk_spot(self, b):
        name = re.sub(r"\s+", " ", str(b.get("ad") or "")).strip()[:60]
        self._spot_placeholder(False)
        self.var_spot.set(name)
        self._spot_commit()
        self._spot_placeholder(True)
        return {"spot": self.cfg.get("spot", "")}

    @staticmethod
    def _web_fiyat(v):
        """Sayfadan gelen fiyat: '20m' gibi metin ya da sayı -> coin (okunamazsa ValueError)."""
        if isinstance(v, str):
            return int(itemdb.parse_price(v))
        if isinstance(v, bool) or not isinstance(v, (int, float)) and v is not None:
            raise ValueError("Fiyat anlaşılamadı")
        return int(v or 0)

    def _wk_hedef(self, b):
        g = max(0, min(10 ** 13, self._web_fiyat(b.get("v"))))
        if self.worker:
            self.worker.tracker.set_goal(g)
        else:
            self.cfg["goal"] = g
        self._goal_tl_saved()
        return {"hedef": int(self.cfg.get("goal") or 0)}

    def _wk_gb(self, b):
        t = str(b.get("v") or "").replace("₺", "").replace("TL", "").strip()[:20]
        if t and not 0 < core.parse_dec(t, -1.0) < 1e7:
            raise ValueError("Fiyatı sayı olarak yaz (ör. 380 ya da 380,50); boş = TL gösterilmez.")
        self.cfg["gb_tl"] = t
        self._goal_tl_saved()
        return {"gb_tl": t}

    def _wk_seviye(self, b):
        new, err = self._grade_set(str(b.get("kim") or ""), str(b.get("ad") or ""), b.get("sv"), b.get("t"))
        if err:
            raise ValueError(err)
        return {"ad": new}

    def _wk_satis(self, b):
        w = self.worker
        if not w:
            raise ValueError("Satış fiyatı takip sürerken girilir.")
        label = re.sub(r"\s+", " ", str(b.get("ad") or "")).strip()
        price = self._web_fiyat(b.get("v")) or None
        if not label or (not w.tracker.set_sale(label, price) and price is None):
            raise ValueError("Bu eşya için satış fiyatı yok.")
        self.last_version = -1

    def _wk_duzelt(self, b):
        w = self.worker
        if not w:
            raise ValueError("Drop düzeltme takip sürerken yapılır.")
        who, label, target = str(b.get("kim") or ""), str(b.get("ad") or ""), str(b.get("hedef") or "").strip()
        try:
            n = max(1, int(b.get("adet") or 1))
        except (TypeError, ValueError):
            n = 1
        if not target or target == label:
            raise ValueError("Doğru eşyanın adını seç ya da yaz.")
        moved = w.tracker.fix_drop(who, label, target, n)
        if not moved:
            raise ValueError("Düzeltilemedi: %s'in '%s' dropu bulunamadı." % (who, label))
        self.last_version = -1
        return {"adet": moved}

    def _wk_esya_kaydet(self, b):
        haric = b.get("haric")
        name = self._item_write(b.get("ad"), b.get("fiyat") if b.get("fiyat") is not None else "", str(b.get("tur") or "normal"),
                                old=b.get("eski") or None, noearn=None if haric is None else bool(haric),
                                levels_text=None if b.get("seviye") is None else str(b.get("seviye")), bg=b.get("dusen"))
        return {"ad": name}

    def _wk_esya_sil(self, b):
        n = str(b.get("ad") or "")
        if n not in self.itemdb.items:
            raise ValueError("Eşya listede yok: %s" % n)
        self.itemdb.delete(n)
        self._items_changed()

    def _wk_esya_cevap(self, b):
        kind, name = str(b.get("tur") or ""), str(b.get("ad") or "").strip()
        if kind not in ("valuable", "normal", "junk", "price", "later") or not name:
            raise ValueError("Cevap anlaşılamadı")
        price = self._web_fiyat(b.get("fiyat")) if b.get("fiyat") not in (None, "") and kind not in ("later", "junk") else None
        if kind == "price" and not price:
            raise ValueError("Fiyatı yaz (ör. 5m).")
        return {"mesaj": self._item_answer(name, kind, price) or ""}

    def _wk_ortak(self, b):
        if not self.worker:
            raise ValueError("Ortak loot takip sürerken ayarlanır.")
        self._loot_set(bool(b.get("acik")), bool(b.get("bastan")))

    def _wk_devam(self, b):
        """Yarım kalan takibe kaldığı yerden devam (karttaki düğme; kayıt ne kadar eski olursa olsun sorulmaz)."""
        if self.worker:
            return {"ok": True}
        mark = self._ev_log[-1] if self._ev_log else None
        self._resume_force = True
        try:
            ok = bool(self.start(quiet=True))
        finally:
            self._resume_force = False
        return {"ok": ok, "mesaj": "" if ok else self._web_son_uyari(mark)}

    def _wk_devam_bitir(self, b):
        """Yarım kalan takibi son kaydından raporla ve bitir (rapor penceresi açılmaz)."""
        if self.worker:
            return {"ok": False}
        d = self._load_resume()
        self._resume_card_show(None)
        once = {s.get("id") for s in self.history.sessions}
        ok = bool(d and self._finish_saved(d["tracker"], show=False))
        yeni = [s for s in self.history.sessions if s.get("id") not in once and s.get("report")]
        self._web_son_rapor = max(yeni, key=lambda s: s.get("end") or 0)["id"] if yeni else None
        return {"ok": ok, "rapor": self._web_son_rapor}

    def _wk_pazar(self, b):
        if not self.cfg.get("market_enabled") or not (self.cfg.get("market_server") or "").strip():
            raise ValueError("Pazar fiyatı kapalı ya da sunucu yazılmadı (masaüstü penceresi: Ayarlar → Karakter durumu).")
        self._market_force = True
        self._market_tick()

    def _wk_klasor(self, b):
        path = {"raporlar": REPORT_DIR, "goruntuler": SHOT_DIR}.get(str(b.get("ne") or ""))
        if not path:
            raise ValueError("Bilinmeyen klasör")
        os.makedirs(path, exist_ok=True)
        open_path(path)

    def _wk_pencere(self, b):
        """Masaüstü penceresini öne getirir (bölge çizme, Test Et ve ayarların tamamı orada)."""
        self.show_from_tray()
