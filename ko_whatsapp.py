# -*- coding: utf-8 -*-
"""KO Takip — WhatsApp bildirimi (4.3). Varsayılan: CallMeBot (ücretsiz, sadece metin, kişisel kullanım).

Kurulum (CallMeBot):
  1) https://www.callmebot.com/blog/free-api-whatsapp-messages/ sayfasındaki numarayı telefon rehberine ekle.
  2) WhatsApp'tan o numaraya: I allow callmebot to send me messages
  3) Gelen mesajdaki APIKEY'i ve kendi numaranı (ülke koduyla, ör. +905xxxxxxxxx) Ayarlar → WhatsApp'a yaz.
Başka bir servis (ör. TextMeBot) kullanılacaksa 'Adres şablonu' değiştirilir: {phone} {apikey} {text} yer tutucuları.
Fotoğraf gönderilmez (ücretsiz servis desteklemiyor); fotoğraflar Telegram'dan gelir.
Sessiz saatlerde sadece kritik uyarılar (ölüm, DC, oyun kapanması, kendi canın) gönderilir.
"""
import queue, threading, time, urllib.parse, urllib.request

import core

MIN_GAP = 6.0            # mesajlar arası en az süre (sn): ücretsiz servis sık mesajı reddedebilir
MAX_LEN = 900            # uzun metin kısaltılır (URL ile gönderiliyor)


def build_url(template, phone, apikey, text):
    q = urllib.parse.quote
    return (template.replace("{phone}", q(phone.strip(), safe="+"))
            .replace("{apikey}", q(apikey.strip(), safe=""))
            .replace("{text}", q(text[:MAX_LEN], safe="")))


def send(cfg, text, timeout=30):
    """Tek mesaj gönderir; başarısızsa hata fırlatır."""
    url = build_url(cfg.get("wa_url") or "", cfg.get("wa_phone") or "", cfg.get("wa_apikey") or "", text)
    if not url.lower().startswith("https://"):
        raise RuntimeError("Adres şablonu https:// ile başlamalı")
    rq = urllib.request.Request(url, headers={"User-Agent": "KO-Takip"})
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        body = r.read(2000).decode("utf-8", "replace")
    low = body.lower()
    if any(w in low for w in ("apikey is invalid", "invalid apikey", "error", "not allowed", "blocked")) \
            and "queued" not in low and "sent" not in low:
        raise RuntimeError(" ".join(body.split())[:160])
    return body


class WhatsApp(object):
    """Arka planda gönderim kuyruğu. Ağ hatası takibi asla durdurmaz."""

    def __init__(self, cfg, log_fn=None):
        self.cfg = cfg
        self.log_fn = log_fn or (lambda t: None)
        self.q = queue.Queue()
        self.stop_ev = threading.Event()
        self.last_error = ""
        self.sent = 0
        self._last = 0.0
        threading.Thread(target=self._sender, daemon=True).start()

    def ready(self):
        c = self.cfg
        return bool(c.get("wa_enabled") and (c.get("wa_phone") or "").strip() and (c.get("wa_apikey") or "").strip()
                    and c.get("wa_url"))

    def stop(self):
        self.stop_ev.set()

    def notify(self, text, level="alarm", kind=None):
        """Uyarı / değerli drop. Sessiz saatlerde kritik olmayanlar gönderilmez (WhatsApp'ta 'sessiz mesaj' yok)."""
        if not self.ready():
            return
        if level == "valuable" and not self.cfg.get("wa_valuable", True):
            return
        if level == "alarm" and not self.cfg.get("wa_alarm", True):
            return
        if core.in_quiet_hours(self.cfg) and kind not in core.CRITICAL_KINDS:
            return
        icon = {"alarm": "🚨", "valuable": "💎"}.get(level, "ℹ️")
        self.q.put("%s KO Takip: %s" % (icon, text))

    def send_text(self, text, summary=False, critical=False):
        """Özet / bilgi mesajı. summary=True ise 'Özetleri gönder' ayarına bakılır."""
        if not self.ready() or (summary and not self.cfg.get("wa_summary", False)):
            return
        if core.in_quiet_hours(self.cfg) and not critical:
            return
        self.q.put(text)

    def _sender(self):
        while not self.stop_ev.is_set():
            try:
                text = self.q.get(timeout=1.0)
            except queue.Empty:
                continue
            wait = MIN_GAP - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                send(self.cfg, text)
                self.sent += 1
                self.last_error = ""
            except Exception as e:
                self.last_error = str(e)[:200]
                self.log_fn("WhatsApp gönderilemedi: %s" % self.last_error)
            self._last = time.time()
