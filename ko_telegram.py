# -*- coding: utf-8 -*-
"""KO Takip — Telegram bildirimi (resmi Bot API, ek kütüphane yok).

Kurulum (uygulamadaki Ayarlar → Telegram):
  1) Telegram'da @BotFather'a /newbot yaz, bir ad ver → sana bir 'token' verir.
  2) Token'ı Ayarlar'a yapıştır, 'Bağlan'a bas, sonra kendi botuna Telegram'dan /start yaz.
     Uygulama sohbet numaranı (chat id) kendisi bulur ve kaydeder.
Uyarılar (ölüm, DC, parti azaldı, envanter dolu, Genie, değerli drop) mesaj + ekran görüntüsü olarak gelir.
Bota yazabileceğin komutlar: /durum  /goruntu  /yardim  (yalnızca kayıtlı sohbetten kabul edilir).
Not: Telegram botları arama yapamaz; bildirim telefonda normal Telegram mesajı olarak çalar.
"""
import json, os, queue, threading, time, uuid, urllib.request, urllib.parse

import core

API = "https://api.telegram.org"
HELP = ("KO Takip komutları:\n"
        "/durum – anlık durum (bağlantı, karakter, parti, envanter, coin, mob)\n"
        "/goruntu (/ss) – oyunun şu anki ekran görüntüsü\n"
        "/pot – potlar ve ne kadar yeteceği\n"
        "/tur – yeni tur (eşyaları sattım); /tur geri – son yeni turu geri al\n"
        "/fiyat – pot / Genie fiyatları (Genie'ler oyun pazarından)\n"
        "/yakin – yakındaki oyuncular (❗ = yabancı)\n"
        "/tanidik Ad – bu kişiyi tanıdıklara ekle (uyarı gelmesin); /tanidik hepsi – yakındaki bütün yabancılar\n"
        "/ozet – son özetten bu yana kazanç\n"
        "/gun – bugünün özeti (/dun – dünün)\n"
        "/hafta – son 7 günün grafikli özeti\n"
        "/rapor – oturumun raporu\n"
        "/duraklat – takibi duraklat\n"
        "/devam – takibe devam et\n"
        "/yardim – bu liste")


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

    def __init__(self, cfg, status_fn=None, shot_fn=None, log_fn=None, cmd_fn=None):
        self.cfg = cfg
        self.status_fn = status_fn          # () -> metin
        self.shot_fn = shot_fn              # () -> jpg baytları ya da None
        self.cmd_fn = cmd_fn                # 4.2: (komut) -> yanıt metni ya da None (bilinmeyen komut)
        self.log_fn = log_fn or (lambda t: None)
        self.q = queue.Queue()
        self.stop_ev = threading.Event()
        self.last_error = ""
        self.sent = 0
        self._offset = None
        self._last_send = 0.0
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
    def notify(self, text, level="alarm", photo_fn=None, kind=None):
        """Uyarı/değerli drop bildirimi. photo_fn: () -> görüntü yolu (birkaç sn içinde hazır olur).
        4.2: sessiz saatlerde kritik olmayan uyarılar sessiz gelir (telefon çalmaz, bildirim yine görünür)."""
        if not self.ready():
            return
        if level == "valuable" and not self.cfg.get("tg_valuable", True):
            return
        if level == "alarm" and not self.cfg.get("tg_alarm", True):
            return
        icon = {"alarm": "🚨", "valuable": "💎"}.get(level, "ℹ️")
        silent = core.in_quiet_hours(self.cfg) and kind not in core.CRITICAL_KINDS
        self.q.put(("msg", "%s %s" % (icon, text), photo_fn if self.cfg.get("tg_photo", True) else None, silent))

    def send_photo(self, path, caption, silent=False):
        """4.6: Hazır bir görüntüyü açıklamasıyla gönder (haftalık grafik)."""
        self.q.put(("msg", caption, (lambda: path), silent))

    def send_text(self, text, silent=False):
        self.q.put(("msg", text, None, silent))

    def _sender(self):
        while not self.stop_ev.is_set():
            try:
                kind, text, photo_fn, silent = self.q.get(timeout=1.0)
            except queue.Empty:
                continue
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
                if path and os.path.exists(path):
                    with open(path, "rb") as f:
                        _req(self.token, "sendPhoto", dict({"chat_id": self.chat, "caption": text[:1000]}, **extra),
                             files={"photo": (os.path.basename(path), f.read())}, timeout=40)
                else:
                    _req(self.token, "sendMessage", dict({"chat_id": self.chat, "text": text[:4000]}, **extra))
                self.sent += 1
                self.last_error = ""
            except Exception as e:
                self.last_error = str(e)[:200]
                self.log_fn("Telegram gönderilemedi: %s" % self.last_error)
            self._last_send = time.time()

    # ------------------------------------------------------------ komutlar
    def _poller(self):
        while not self.stop_ev.is_set():
            if not (self.cfg.get("tg_enabled") and self.token and self.chat and self.cfg.get("tg_commands", True)):
                self.stop_ev.wait(5)
                continue
            try:
                params = {"timeout": 25, "allowed_updates": json.dumps(["message"])}
                if self._offset is not None:
                    params["offset"] = self._offset
                ups = _req(self.token, "getUpdates", params, timeout=35) or []
                for u in ups:
                    self._offset = u["update_id"] + 1
                    msg = u.get("message") or {}
                    if str((msg.get("chat") or {}).get("id")) != self.chat:
                        continue                                   # başkasından gelen komut: yok say
                    self._command((msg.get("text") or "").strip())
            except Exception as e:
                self.last_error = str(e)[:200]
                self.stop_ev.wait(15)

    def _command(self, text):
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
        elif cmd in ("/yardim", "/yardım", "/help", "/start"):
            self.send_text(HELP)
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
