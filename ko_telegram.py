# -*- coding: utf-8 -*-
"""KO Takip — Telegram bildirimi (resmi Bot API, ek kütüphane yok).

Kurulum (uygulamadaki Ayarlar → Telegram):
  1) Telegram'da @BotFather'a /newbot yaz, bir ad ver → sana bir 'token' verir.
  2) Token'ı Ayarlar'a yapıştır, 'Bağlan'a bas, sonra kendi botuna Telegram'dan /start yaz.
     Uygulama sohbet numaranı (chat id) kendisi bulur ve kaydeder.
Uyarılar (ölüm, DC, parti azaldı, envanter dolu, Genie, değerli drop) mesaj + ekran görüntüsü olarak gelir.
Bota yazabileceğin komutlar: /durum  /goruntu  /yardim  (yalnızca kayıtlı sohbetten kabul edilir).
4.8 (birleştirme): komutları ezberlemek gerekmez — /menu düğmeli menü açar, yazı kutusunun yanındaki Menü (/) düğmesi
komutları listeler, uyarı ve değerli drop mesajlarının altında Görüntü / Durum / Gördüm düğmeleri gelir.
Not: Telegram botları arama yapamaz; bildirim telefonda normal Telegram mesajı olarak çalar.
"""
import collections, datetime, json, os, queue, threading, time, uuid, urllib.request, urllib.parse

import core

API = "https://api.telegram.org"
HELP = ("KO Takip komutları:\n"
        "/durum – anlık durum (bağlantı, karakter, parti, envanter, coin, mob)\n"
        "/goruntu (/ss) – oyunun şu anki ekran görüntüsü\n"
        "/pot – potlar ve ne kadar yeteceği\n"
        "/tur – yeni tur (eşyaları sattım); /tur geri – son yeni turu geri al\n"
        "/fiyat – pot / Genie fiyatları (Genie'ler oyun pazarından)\n"
        "/fiyat Raptor 12m – fiyatı elle yaz (pot için tanesi: /fiyat Genie 430k; /fiyat Genie sil – pazara dön)\n"
        "/degerli – değerli eşyalar: bu oturum, son drop'tan beri kaç mob, geçmişe göre kaç mobda bir\n"
        "/degerli Priest Impact 5m – eşyayı değerli yap (fiyat isteğe bağlı); /normal Ad · /degersiz Ad\n"
        "/satis Priest Impact 12m – gerçek satış fiyatı (bu takipte kazanç bununla); /satis Ad sil\n"
        "/duzelt NaughtyHunter Priest Mace > Priest Impact – yanlış okunan dropu düzelt (birden çoksa sonuna x2)\n"
        "/seviye Raptor 7 – o eşyanın son dropu +7 sayılır (oyun mesajında + seviyesi yazmaz); başkasının: /seviye Ad Raptor 7\n"
        "/hedef 20m – oturum hedefi (ulaşınca haber verilir); /hedef – ne kadarı tamam; /hedef sil\n"
        "/gb 380 – 1 GB'nin TL fiyatı (kazancın TL karşılığı için); /gb – şimdiki; /gb sil\n"
        "/satirlar Impact – okunan satırlar ve neye bağlandıkları (son 15; kelime isteğe bağlı)\n"
        "/ortak – ortak loot: pay edilen değerli droplar, paylar ve kim kime ne verecek; /ortak evet · /ortak hayır – aç / kapat\n"
        "/yakin – yakındaki oyuncular (❗ = yabancı)\n"
        "/tanidik Ad – bu kişiyi tanıdıklara ekle (uyarı gelmesin); /tanidik hepsi – yakındaki bütün yabancılar\n"
        "/ozet – son özetten bu yana kazanç\n"
        "/gun – bugünün özeti (/dun – dünün)\n"
        "/hafta – son 7 günün grafikli özeti\n"
        "/rapor – oturumun raporu\n"
        "/duraklat – takibi duraklat\n"
        "/devam – takibe devam et\n"
        "/baslat – takibi başlat; /durdur – takibi bitir (önce sorar), raporu kaydet ve gönder\n"
        "/gordum – süren uyarıyı onayla (bilgisayardaki ses kesilir)\n"
        "/guncelle – yeni sürüm varsa kur ve yeniden başlat (takip kaldığı yerden sürer)\n"
        "/menu – düğmeli menü\n"
        "/yardim – bu liste")

# 4.8 (birleştirme): yazı kutusunun yanındaki Menü (/) düğmesinde listelenenler (setMyCommands). Komutların tamamı
# /yardim'da; burada telefondan en çok kullanılanlar.
COMMANDS = [("menu", "Düğmeli menü"), ("durum", "Anlık durum: bağlantı, karakter, parti, kazanç"),
            ("goruntu", "Oyunun şu anki ekran görüntüsü"), ("degerli", "Değerli droplar"),
            ("ozet", "Son özetten bu yana kazanç"), ("rapor", "Şu ana kadarki rapor (takip sürer)"),
            ("ortak", "Ortak loot: paylar ve kim kime ne verecek"), ("pot", "Potlar ve ne kadar yeteceği"),
            ("tur", "Yeni tur (eşyaları sattım)"), ("hedef", "Oturum hedefi"),
            ("baslat", "Takibi başlat"), ("duraklat", "Takibi duraklat"), ("devam", "Takibe devam et"),
            ("durdur", "Takibi bitir, raporu kaydet ve gönder"),
            ("guncelle", "Yeni sürüm varsa kur ve yeniden başlat"), ("yardim", "Bütün komutlar")]


def _markup(rows):
    """Mesajın altındaki düğmeler (inline keyboard): rows = [[(yazı, veri), ...], ...]"""
    return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]},
                      ensure_ascii=False)


ALERT_MARKUP = _markup([[("📷 Görüntü", "goruntu"), ("📊 Durum", "durum"), ("✓ Gördüm", "gordum")]])
CONFIRM_STOP = _markup([[("⏹ Evet, bitir", "durdur"), ("Vazgeç", "iptal")]])
# düğmeden gelen veri -> komut (yalnız bunlar kabul edilir; 'durdur?' önce onay ister)
BUTTON_CMDS = {"degerli": "/degerli", "rapor": "/rapor", "ortak": "/ortak", "pot": "/pot", "ozet": "/ozet",
               "duraklat": "/duraklat", "devam": "/devam", "baslat": "/baslat", "durdur": "/durdur",
               "gordum": "/gordum"}


def menu_markup(running, paused):
    rows = [[("📊 Durum", "durum"), ("📷 Görüntü", "goruntu")],
            [("💎 Değerli droplar", "degerli"), ("📄 Rapor", "rapor")],
            [("🤝 Ortak loot", "ortak"), ("🧪 Potlar", "pot")]]
    rows.append([("▶ Devam et", "devam") if paused else ("⏸ Duraklat", "duraklat"), ("⏹ Bitir", "durdur?")] if running
                else [("▶ Takibi başlat", "baslat")])
    return _markup(rows)


def _req(token, method, data=None, files=None, timeout=20):
    url = "%s/bot%s/%s" % (API, token, method)
    if files:
        boundary = uuid.uuid4().hex
        body = b""
        for k, v in (data or {}).items():
            body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode("utf-8")
        for k, (fname, blob) in files.items():
            body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                     "Content-Type: image/jpeg\r\n\r\n" % (boundary, k, fname)).encode("utf-8") + blob + b"\r\n"
        body += ("--%s--\r\n" % boundary).encode("utf-8")
        rq = urllib.request.Request(url, data=body, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    else:
        rq = urllib.request.Request(url, data=urllib.parse.urlencode(data or {}).encode("utf-8"))
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        out = json.loads(r.read().decode("utf-8"))
    if not out.get("ok"):
        raise RuntimeError(out.get("description") or "Telegram hatası")
    return out.get("result")


class Telegram(object):
    """Arka planda çalışır: gönderim kuyruğu + komut dinleme. Ağ hatası oyunu/takibi asla durdurmaz."""

    def __init__(self, cfg, status_fn=None, shot_fn=None, log_fn=None, cmd_fn=None, state_fn=None):
        self.cfg = cfg
        self.status_fn = status_fn          # () -> metin
        self.shot_fn = shot_fn              # () -> jpg baytları ya da None
        self.cmd_fn = cmd_fn                # 4.2: (komut) -> yanıt metni ya da None (bilinmeyen komut)
        self.state_fn = state_fn or (lambda: (False, False))     # 4.8: () -> (takip sürüyor mu, duraklatıldı mı)
        self._cmd_token = None              # 4.8: komut listesi (Menü düğmesi) hangi bot için kaydedildi
        self.log_fn = log_fn or (lambda t: None)
        self.q = queue.Queue()
        self.stop_ev = threading.Event()
        self.last_error = ""
        self.sent = 0
        self._offset = None
        self._last_send = 0.0
        # 4.8: bildirim seli koruması ve gönderim kaydı
        self._gate_lock = threading.Lock()
        self._last_text = {}                # (tür, metin) -> son gönderim
        self._win = collections.deque()     # son FLOOD_SEC içindeki kritik olmayan gönderimler
        self._held = []                     # özete alınanlar [(zaman, tür, metin)]
        self.log_path = os.path.join(core.APP_DIR, "telegram_kaydi.txt")
        threading.Thread(target=self._sender, daemon=True).start()
        threading.Thread(target=self._poller, daemon=True).start()

    # ------------------------------------------------------------ ayarlar
    @property
    def token(self):
        return (self.cfg.get("tg_token") or "").strip()

    @property
    def chat(self):
        return str(self.cfg.get("tg_chat") or "").strip()

    def ready(self):
        return bool(self.cfg.get("tg_enabled") and self.token and self.chat)

    def stop(self):
        self.stop_ev.set()

    # ------------------------------------------------------------ gönderim
    # ------------------------------------------------------------ 4.8: sel koruması / kayıt
    DEDUP_SEC = 300                 # aynı tür + aynı metin bu süre içinde bir kez gider
    FLOOD_N, FLOOD_SEC = 12, 600    # 10 dk'da 12'den fazla kritik olmayan bildirim: fazlası tek özet mesajda
    FREE_KINDS = ("komut", "ozet", "bitti", "gun", "hafta", "rapor", "test", "baglandi", "ozet_sel")
    LOG_MAX = 512 * 1024

    def _log_line(self, status, kind, text, silent=False, photo=False):
        """telegram_kaydi.txt: gönderilen / tekrar diye atlanan / özete alınan her bildirim (sorun ararken bakılır)."""
        try:
            if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > self.LOG_MAX:
                os.replace(self.log_path, self.log_path.replace(".txt", "_eski.txt"))
            first = (text or "").strip().splitlines()[0][:140] if (text or "").strip() else ""
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write("[%s] %-22s %-10s%s%s | %s\n" % (datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S"), status,
                                                         kind or "-", " sessiz" if silent else "",
                                                         " foto" if photo else "", first))
        except OSError:
            pass

    def _gate(self, kind, text, level="info"):
        """True = gönder. 4.8: aynı metin 5 dk içinde ikinci kez gitmez; kritik olmayan bildirimler 10 dk'da 12'yi
        geçerse fazlası tek bir özet mesajda toplanır (ölüm / DC / oyun kapandı / değerli drop / komut cevabı / özetler
        her zaman gider)."""
        if kind in self.FREE_KINDS:
            return True
        now = time.time()
        with self._gate_lock:
            for k in [k for k, t in self._last_text.items() if now - t > self.DEDUP_SEC]:
                del self._last_text[k]
            key = (kind, text)
            if key in self._last_text:
                self._log_line("tekrar: gönderilmedi", kind, text)
                return False
            self._last_text[key] = now
            if kind in core.CRITICAL_KINDS or level == "valuable":
                return True
            while self._win and now - self._win[0] > self.FLOOD_SEC:
                self._win.popleft()
            if len(self._win) >= self.FLOOD_N:
                self._held.append((now, kind, text))
                self._log_line("çok sık: özete alındı", kind, text)
                return False
            self._win.append(now)
        return True

    def _flush_held(self):
        """Özete alınanları (en eskisi 10 dk olunca) tek mesajda gönder."""
        with self._gate_lock:
            if not self._held or time.time() - self._held[0][0] < self.FLOOD_SEC:
                return
            held, self._held = self._held, []
        lines = ["📦 Son %d dk'da %d bildirim daha geldi (çok sık olduğu için tek mesajda):"
                 % (max(1, int((time.time() - held[0][0]) // 60)), len(held))]
        for t, _k, text in held[:25]:
            lines.append("• %s %s" % (time.strftime("%H:%M", time.localtime(t)), text.strip().splitlines()[0][:110]))
        if len(held) > 25:
            lines.append("… ve %d tane daha (telegram_kaydi.txt)" % (len(held) - 25))
        self.q.put(("msg", "\n".join(lines), None, True, "ozet_sel"))

    def notify(self, text, level="alarm", photo_fn=None, kind=None):
        """Uyarı/değerli drop bildirimi. photo_fn: () -> görüntü yolu (birkaç sn içinde hazır olur).
        4.2: sessiz saatlerde kritik olmayan uyarılar sessiz gelir (telefon çalmaz, bildirim yine görünür)."""
        if not self.ready():
            return
        if level == "valuable" and not self.cfg.get("tg_valuable", True):
            return
        if level == "alarm" and not self.cfg.get("tg_alarm", True):
            return
        if not self._gate(kind or level, text, level):
            return
        icon = {"alarm": "🚨", "valuable": "💎"}.get(level, "ℹ️")
        silent = core.in_quiet_hours(self.cfg) and kind not in core.CRITICAL_KINDS
        # 4.8: uyarı / değerli drop mesajının altında Görüntü · Durum · Gördüm düğmeleri
        markup = ALERT_MARKUP if level in ("alarm", "valuable") and self.cfg.get("tg_buttons", True) else None
        self.q.put(("msg", "%s %s" % (icon, text), photo_fn if self.cfg.get("tg_photo", True) else None, silent,
                    kind or level, markup))

    def send_photo(self, path, caption, silent=False, kind="hafta"):
        """4.6: Hazır bir görüntüyü açıklamasıyla gönder (haftalık grafik)."""
        self.q.put(("msg", caption, (lambda: path), silent, kind))

    def send_text(self, text, silent=False, kind="komut", markup=None):
        """markup: mesajın altındaki düğmeler (_markup çıktısı)."""
        if not self._gate(kind, text):
            return
        self.q.put(("msg", text, None, silent, kind, markup))

    def send_menu(self, text="KO Takip · ne yapmak istersin?"):
        try:
            running, paused = self.state_fn()
        except Exception:
            running, paused = False, False
        self.send_text(text, markup=menu_markup(running, paused))

    def set_commands(self):
        """Komutları bota kaydeder: Telegram'da yazı kutusunun yanındaki Menü (/) düğmesi bunları listeler."""
        _req(self.token, "setMyCommands", {"commands": json.dumps(
            [{"command": c, "description": d[:60]} for c, d in COMMANDS], ensure_ascii=False)})

    def _sender(self):
        while not self.stop_ev.is_set():
            self._flush_held()
            try:
                item = self.q.get(timeout=1.0)
            except queue.Empty:
                continue
            _m, text, photo_fn, silent, kind = item[:5]
            markup = item[5] if len(item) > 5 else None
            if not (self.token and self.chat):
                continue
            wait = 1.1 - (time.time() - self._last_send)          # Telegram sınırı: sohbet başına ~1 mesaj/sn
            if wait > 0:
                time.sleep(wait)
            try:
                path = None
                if photo_fn:
                    for _ in range(12):                            # görüntü kaydı birkaç sn sürebilir
                        path = photo_fn()
                        if path and os.path.exists(path):
                            break
                        time.sleep(0.5)
                extra = {"disable_notification": "true"} if silent else {}
                if markup:
                    extra["reply_markup"] = markup
                if path and os.path.exists(path):
                    with open(path, "rb") as f:
                        _req(self.token, "sendPhoto", dict({"chat_id": self.chat, "caption": text[:1000]}, **extra),
                             files={"photo": (os.path.basename(path), f.read())}, timeout=40)
                else:
                    _req(self.token, "sendMessage", dict({"chat_id": self.chat, "text": text[:4000]}, **extra))
                self.sent += 1
                self.last_error = ""
                self._log_line("gönderildi", kind, text, silent, bool(path and os.path.exists(path)))
            except Exception as e:
                self.last_error = str(e)[:200]
                self.log_fn("Telegram gönderilemedi: %s" % self.last_error)
                self._log_line("HATA: " + self.last_error[:40], kind, text, silent)
            self._last_send = time.time()

    # ------------------------------------------------------------ komutlar
    def _poller(self):
        while not self.stop_ev.is_set():
            if not (self.cfg.get("tg_enabled") and self.token and self.chat and self.cfg.get("tg_commands", True)):
                self.stop_ev.wait(5)
                continue
            try:
                if self._cmd_token != self.token:
                    self._cmd_token = self.token                   # kaydedilemezse her turda yeniden denenmez
                    try:
                        self.set_commands()
                    except Exception:
                        pass
                params = {"timeout": 25, "allowed_updates": json.dumps(["message", "callback_query"])}
                if self._offset is not None:
                    params["offset"] = self._offset
                ups = _req(self.token, "getUpdates", params, timeout=35) or []
                for u in ups:
                    self._offset = u["update_id"] + 1
                    cq = u.get("callback_query")
                    if cq:                                         # 4.8: mesajın altındaki düğmeye basıldı
                        ok = str(((cq.get("message") or {}).get("chat") or {}).get("id")) == self.chat
                        try:
                            _req(self.token, "answerCallbackQuery", {
                                "callback_query_id": cq.get("id"), "text": "" if ok else "Bu bot başka bir sohbete bağlı."})
                        except Exception:
                            pass
                        if ok:
                            self._button(str(cq.get("data") or ""))
                        continue
                    msg = u.get("message") or {}
                    if str((msg.get("chat") or {}).get("id")) != self.chat:
                        continue                                   # başkasından gelen komut: yok say
                    self._command((msg.get("text") or "").strip())
            except Exception as e:
                self.last_error = str(e)[:200]
                self.stop_ev.wait(15)

    def _button(self, data):
        """Düğme verisi (callback_data). Yalnız bilinen veriler işlenir; 'Bitir' önce onay ister."""
        if data == "durum":
            self._command("/durum")
        elif data == "goruntu":
            self._command("/goruntu")
        elif data == "menu":
            self.send_menu()
        elif data == "durdur?":                                    # yanlışlıkla basılmasın
            self.send_text("Takip bitirilsin ve rapor kaydedilsin mi?", markup=CONFIRM_STOP)
        elif data == "iptal":
            self.send_text("Vazgeçildi; takip sürüyor.")
        elif data in BUTTON_CMDS:
            self._command(BUTTON_CMDS[data], confirmed=True)

    def _command(self, text, confirmed=False):
        parts = text.split(None, 1)
        if not parts:
            return
        cmd = parts[0].split("@")[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""            # 4.4: /tanidik Ad (adın büyük/küçük harfi korunur)
        if cmd in ("/durum", "/status"):
            self.send_text(self.status_fn() if self.status_fn else "Durum alınamadı.")
        elif cmd in ("/goruntu", "/görüntü", "/ss", "/screenshot"):
            blob = self.shot_fn() if self.shot_fn else None
            if not blob:
                self.send_text("Şu an oyun görüntüsü yok (takip çalışmıyor ya da oyun okunamıyor).")
                return
            try:
                _req(self.token, "sendPhoto", {"chat_id": self.chat, "caption": "Oyun ekranı · %s" % time.strftime("%H:%M:%S")},
                     files={"photo": ("ekran.jpg", blob)}, timeout=40)
            except Exception as e:
                self.last_error = str(e)[:200]
        elif cmd in ("/menu", "/menü"):
            self.send_menu()
        elif cmd in ("/durdur", "/stop", "/bitir") and not confirmed and arg.lower() not in ("evet", "e", "yes"):
            running = False
            try:
                running = bool(self.state_fn()[0])
            except Exception:
                pass
            if running:                                            # 4.8: yazarak da olsa önce onay
                self.send_text("Takip bitirilsin ve rapor kaydedilsin mi?", markup=CONFIRM_STOP)
            else:
                self.send_text("Takip zaten çalışmıyor.")
        elif cmd in ("/yardim", "/yardım", "/help", "/start"):
            self.send_menu(HELP)
        elif cmd.startswith("/"):
            reply = None
            if self.cmd_fn:
                try:
                    reply = self.cmd_fn(cmd, arg)
                except Exception as e:
                    reply = "Komut çalıştırılamadı: %s" % str(e)[:150]
            self.send_text(reply or ("Bilinmeyen komut: %s\n\n%s" % (cmd, HELP)))


def find_chat(token, wait=60, stop_ev=None):
    """Kullanıcı botuna /start yazınca sohbet numarasını döndürür (yoksa None). Bağlan düğmesi kullanır."""
    end = time.time() + wait
    offset = None
    while time.time() < end and not (stop_ev and stop_ev.is_set()):
        params = {"timeout": 10}
        if offset is not None:
            params["offset"] = offset
        ups = _req(token, "getUpdates", params, timeout=20) or []
        for u in ups:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("id") is not None:
                _req(token, "getUpdates", {"offset": offset, "timeout": 0})     # okundu say
                name = chat.get("first_name") or chat.get("username") or ""
                return str(chat["id"]), name
    return None


def bot_name(token):
    return (_req(token, "getMe") or {}).get("username", "")
