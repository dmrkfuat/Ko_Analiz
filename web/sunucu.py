# -*- coding: utf-8 -*-
"""Web arayüzünün yerel sunucusu (birleştirme: Engin'in web arayüzü, bizim çekirdeğin üstünde).

GÜVENLİK
- Yalnız bu bilgisayardan erişilir: sunucu 127.0.0.1'e bağlanır (ağdaki başka cihaz göremez).
- Her veri / komut isteği, sunucu açılırken üretilen rastgele anahtarı taşımalıdır. Komutlar (POST) anahtarı
  'X-KT' başlığında ve gövdeyi JSON olarak göndermek zorundadır: başka bir sitenin sayfası bu başlığı ekleyemez
  (tarayıcı izin vermez), dolayısıyla komut çağıramaz. Görsel / rapor adresleri (başlık eklenemeyen istekler) anahtarı
  'k' parametresinde taşır.
- 'Host' başlığı 127.0.0.1 / localhost değilse istek reddedilir (DNS yeniden bağlama saldırısına karşı).
- Dosya yolu istemciden alınmaz: sayfanın dosyaları sabit bir listeden, görüntüler yalnız Görüntüler klasöründen
  dosya ADIYLA, raporlar geçmiş kaydının numarasıyla bulunur.
- Sayfaya 'Content-Security-Policy' verilir: yalnız kendi dosyaları çalışır, dışarıya istek gitmez.

Sunucu Tk'ye dokunmaz: veri takipçinin kilitli kopyasından okunur (web/veri.py), komutlar uygulamanın kendi iş
parçacığında çalıştırılır (App.web_komut)."""
import html, json, os, re, secrets, threading, time, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import core
import ortam
from web import veri

DOSYALAR = {"/": "index.html", "/index.html": "index.html", "/app.css": "app.css", "/app.js": "app.js"}
TUR = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8"}
JSON_TUR = "application/json; charset=utf-8"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'")
CSP_RAPOR = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
GOVDE_EN_COK = 256 * 1024
GOVDE_AT = 8 * 1024 * 1024          # sınırı aşan gövdenin okunup atılacak en çok kısmı


def web_klasoru():
    """Sayfanın dosyaları: exe'nin içinde (RES_DIR/webui), kaynaktan çalışırken deponun 'webui' klasörü."""
    for d in (os.path.join(core.RES_DIR, "webui"), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "webui")):
        if os.path.isdir(d):
            return d
    return os.path.join(core.RES_DIR, "webui")


class Sunucu(object):
    """127.0.0.1 üzerinde arka plan iş parçacığında çalışan sunucu. app: uygulama (veri.durum(app), app.web_komut)."""

    def __init__(self, app, port=0):
        self.app = app
        self.anahtar = secrets.token_urlsafe(18)
        self.klasor = web_klasoru()
        self._ikon_png = None
        self.son_istek = 0.0            # bu sunucunun anahtarıyla gelen son durum sorgusu (açık bir sayfa var mı)
        srv = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "KOTakip"
            sys_version = ""

            def log_message(self, *a):
                pass

            # ------------------------------------------------------ yanıt
            def _gonder(self, kod, govde=b"", tur=JSON_TUR, ek=None):
                if isinstance(govde, str):
                    govde = govde.encode("utf-8")
                self.send_response(kod)
                self.send_header("Content-Type", tur)
                self.send_header("Content-Length", str(len(govde)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                for k, v in (ek or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                try:
                    self.wfile.write(govde)
                except OSError:
                    pass

            def _json(self, obj, kod=200):
                self._gonder(kod, json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":")))

            # ------------------------------------------------------ yetki
            def _yerel(self):
                """İstek bu bilgisayarın adresine mi geldi ('Host' başlığı 127.0.0.1 / localhost + bizim port)?"""
                host = (self.headers.get("Host") or "").strip().lower()
                return host in ("127.0.0.1:%d" % srv.port, "localhost:%d" % srv.port)

            def _anahtar(self, q, baslik_sart=False):
                key = self.headers.get("X-KT") or ("" if baslik_sart else (q.get("k") or ""))
                return bool(key) and secrets.compare_digest(str(key), srv.anahtar)

            # ------------------------------------------------------ GET
            def do_GET(self):
                try:
                    u = urllib.parse.urlparse(self.path)
                    q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                    if not self._yerel():
                        return self._json({"hata": "yetkisiz"}, 403)
                    p = u.path
                    if p in DOSYALAR:
                        return self._dosya(DOSYALAR[p])
                    if p == "/favicon.ico":
                        return self._ikon()
                    if not p.startswith("/api/"):
                        return self._gonder(404, "bulunamadı", "text/plain; charset=utf-8")
                    if not self._anahtar(q):
                        return self._json({"hata": "yetkisiz"}, 403)
                    app = srv.app
                    if p == "/api/durum":
                        srv.son_istek = time.time()
                        return self._json(veri.durum(app))
                    if p == "/api/esyalar":
                        return self._json(veri.esyalar(app))
                    if p == "/api/gecmis":
                        return self._json(veri.gecmis(app))
                    if p == "/api/oturum":
                        d = veri.oturum_ayrinti(app, q.get("id") or "")
                        return self._json(d) if d else self._json({"hata": "Oturum bulunamadı"}, 404)
                    if p == "/api/rapor":
                        return self._rapor(q.get("id") or "")
                    if p == "/api/goruntu":
                        return self._goruntu(q.get("f") or "")
                    return self._json({"hata": "bilinmeyen adres"}, 404)
                except Exception:
                    ortam.log_error("web sunucusu", traceback.format_exc())
                    self._json({"hata": "sunucu hatası (ayrıntı: hata_kaydi.txt)"}, 500)

            def _dosya(self, ad):
                yol = os.path.join(srv.klasor, ad)
                try:
                    with open(yol, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._gonder(404, "bulunamadı: %s" % ad, "text/plain; charset=utf-8")
                ek = {"Content-Security-Policy": CSP} if ad.endswith(".html") else None
                self._gonder(200, data, TUR[os.path.splitext(ad)[1]], ek)

            def _ikon(self):
                """Pencerenin simgesi: ikon.ico (kaynaktan çalışırken); exe'de dosya yoktur, tepsi simgesinin çizimi
                PNG olarak verilir."""
                for d in (core.RES_DIR, core.APP_DIR):
                    try:
                        with open(os.path.join(d, "ikon.ico"), "rb") as f:
                            return self._gonder(200, f.read(), "image/x-icon")
                    except OSError:
                        continue
                if srv._ikon_png is None:
                    try:
                        import io
                        import tray
                        buf = io.BytesIO()
                        tray.make_icon_image(64).save(buf, "PNG")
                        srv._ikon_png = buf.getvalue()
                    except Exception:
                        srv._ikon_png = b""
                if srv._ikon_png:
                    return self._gonder(200, srv._ikon_png, "image/png")
                self._gonder(404, b"", "text/plain")

            def _goruntu(self, ad):
                """Olay görüntüsü: yalnız Görüntüler klasöründeki .jpg, dosya adıyla (yol kabul edilmez)."""
                ad = os.path.basename(str(ad).replace("\\", "/"))
                if not re.match(r"^[A-Za-z0-9_.\-]{1,80}\.jpg$", ad):
                    return self._gonder(404, b"", "text/plain")
                try:
                    with open(os.path.join(ortam.SHOT_DIR, ad), "rb") as f:
                        data = f.read()
                except OSError:
                    return self._gonder(404, b"", "text/plain")
                self._gonder(200, data, "image/jpeg")

            def _rapor(self, sid):
                """Geçmişteki oturumun raporu (html; yoksa txt). Rapordaki olay görüntüleri rapor klasörüne göre
                yazılıdır ('Goruntuler/ad.jpg'): sunucudan okununca açılmaz, /api/goruntu adresine çevrilir."""
                s = veri.dene(lambda: srv.app.history.get(sid))
                yol = srv.app._report_path(s.get("report")) if s else None
                if not yol:
                    return self._gonder(404, "Bu oturumun rapor dosyası bulunamadı.", "text/plain; charset=utf-8")
                try:
                    with open(yol, encoding="utf-8") as f:
                        text = f.read()
                except (OSError, ValueError):
                    return self._gonder(404, "Rapor okunamadı.", "text/plain; charset=utf-8")
                if yol.lower().endswith(".html"):
                    k = urllib.parse.quote(srv.anahtar)
                    text = re.sub(r"\b(href|src)='(?:\./)?Goruntuler/([^'/]+)'", lambda m: "%s='/api/goruntu?f=%s&amp;k=%s'" % (
                        m.group(1), urllib.parse.quote(html.unescape(m.group(2))), k), text)
                else:
                    text = ("<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'><title>KO Takip Raporu</title></head>"
                            "<body style='background:#14171c;color:#e6e6e6;font:13px Consolas,monospace;padding:20px'>"
                            "<pre>%s</pre></body></html>" % html.escape(text))
                self._gonder(200, text, "text/html; charset=utf-8", {"Content-Security-Policy": CSP_RAPOR})

            # ------------------------------------------------------ POST
            def do_POST(self):
                try:
                    u = urllib.parse.urlparse(self.path)
                    try:
                        n = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        n = -1
                    if n < 0 or n > GOVDE_EN_COK:
                        # gövde işlenmez: gönderen yanıtı okuyabilsin diye (sınırlı olarak) okunup atılır, bağlantı
                        # yeniden kullanılmaz
                        kalan = min(max(n, 0), GOVDE_AT)
                        while kalan > 0:
                            parca = self.rfile.read(min(65536, kalan))
                            if not parca:
                                break
                            kalan -= len(parca)
                        self.close_connection = True
                        return self._json({"hata": "istek çok büyük"}, 413)
                    raw = self.rfile.read(n) if n else b""
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if u.path != "/api/komut" or not self._yerel() or not self._anahtar({}, baslik_sart=True)                             or ctype != "application/json":
                        return self._json({"hata": "yetkisiz"}, 403)
                    try:
                        body = json.loads(raw.decode("utf-8") or "{}")
                    except ValueError:
                        return self._json({"hata": "istek anlaşılamadı"}, 400)
                    if not isinstance(body, dict):
                        return self._json({"hata": "istek anlaşılamadı"}, 400)
                    try:
                        self._json(srv.app.web_komut(body) or {"ok": True})
                    except ValueError as e:                  # kullanıcıya gösterilecek ret (ör. 'Fiyat anlaşılamadı')
                        self._json({"hata": str(e)})
                    except TimeoutError:
                        self._json({"hata": "Program yanıt vermedi (meşgul olabilir); birazdan yeniden dene."})
                except Exception:
                    ortam.log_error("web sunucusu", traceback.format_exc())
                    self._json({"hata": "İşlem başarısız (ayrıntı: hata_kaydi.txt)"}, 500)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", int(port or 0)), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self._th = threading.Thread(target=self.httpd.serve_forever, name="web-sunucu", daemon=True)
        self._th.start()

    def adres(self, sayfa="canli"):
        """Sayfanın adresi (anahtarıyla). Sayfa açılınca anahtarı adres çubuğundan kaldırır."""
        return "http://127.0.0.1:%d/?k=%s#/%s" % (self.port, urllib.parse.quote(self.anahtar), sayfa)

    def durdur(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
