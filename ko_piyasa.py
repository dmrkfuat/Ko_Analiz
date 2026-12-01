"""4.6.4: Pazar fiyatları. Genie gibi fiyatı sabit olmayan eşyaların coin fiyatı oyundaki pazar ilanlarından
hesaplanır: aynı satıcının aynı fiyatlı ilanları teke indirilir, uç değerler (çeyrekler arası açıklığın 1,5 katı dışı)
atılır, kalanların medyanı (ya da ortalaması) alınır. Arayüzden bağımsızdır.
4.8: ilanlar 'Pazar Fiyat API'sinden (önbellekli JSON, X-API-Key ile) alınır; enucuzgb.com 23.11'den beri otomatik
erişimi engelliyordu (Cloudflare).

KUYRUK (4.8 birleştirme; Engin'in programındaki yöntem, 30.11'de canlı serviste doğrulandı): servis fiyatları kendi
önbelleğinden sunar; önbellekte olmayan / eskimiş eşya sorulunca asıl kaynağa gidilir (dakikada birkaç istek) ve istek
sıraya girer. 'wait=false' ile sorulur: bağlantı hemen kapanır ve
  * 200 + cache.refreshing yok        -> fiyat hazır (HIT / MISS; STALE ise tazelenemedi: not düşülür),
  * 202 ya da cache.refreshing = true -> kayıt tazeleniyor: cache.retry_after_seconds sonra aynı istek yinelenir,
  * 503                               -> o eşya şu an alınamıyor: birkaç kez denenir, olmazsa yalnız o eşya atlanır,
  * 429                               -> Retry-After kısa ise beklenip bir kez yinelenir, değilse tur biter.
Önce bütün eşyalar bir kez sorulur (hepsinin tazelemesi serviste birlikte başlar), sonra sırada bekleyenler süreleri
doldukça yinelenir; toplam bekleme MAX_WAIT'i aşarsa eldeki eski ilanlar kullanılır. (Eskiden 'wait' verilmiyordu:
önbelleksiz her eşya bağlantıyı 150 sn'ye kadar açık tutuyor, 40 eşyalık tur saatlerce sürebiliyordu.)"""
import datetime
import hashlib
import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import itemdb

DEFAULT_API = "https://test.theai.com.tr"       # 4.8: Pazar Fiyat API (ayardaki 'market_api' ile değiştirilebilir)
API_PATH = "/api/v1/market"
UA = "KO-Takip"
MIN_N = 5                   # en az bu kadar tekil ilan yoksa fiyat verilmez (son bilinen kalır)
TIMEOUT = 30                # 4.8: 'wait=false' ile sorulur, yanıt hemen gelir (eskiden 200: servis bağlantıyı açık tutardı)
MAX_WAIT = 600              # 4.8: sırada bekleyen eşyalar için bir turda en çok bu kadar sn beklenir
PAGE = 1000                 # bir yanıttaki en çok ilan (servisin üst sınırı)
MAX_PAGES = 5               # bir eşyanın bütün seviyeleri bu kadar sayfayı aşarsa kalanı okunmaz
ENV_NAME = "PAZAR_API_KEY"   # 4.8: anahtar programın klasöründeki .env dosyasında (git'e gönderilmez)
BUNDLE = getattr(sys, "_MEIPASS", None)   # 4.8: exe'nin içine gömülü dosyaların açıldığı klasör (exe değilse None)


def read_env(path):
    """'.env' dosyası: AD=değer satırları ('#' açıklama, tırnaklar atılır). Yoksa / okunamazsa {}."""
    out = {}
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k = k.strip()
                if k.lower().startswith("export "):
                    k = k[7:].strip()
                out[k] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def api_key(cfg, folder=None):
    """Kullanılacak anahtar: Ayarlar'daki (yazıldıysa), yoksa PAZAR_API_KEY ortam değişkeni, yoksa programın
    klasöründeki .env dosyasındaki PAZAR_API_KEY, o da yoksa exe'nin içine gömülü .env (programla gelen anahtar:
    derlemede yerel .env'den alınır, depoda durmaz). Klasördeki .env gömülü olanın önüne geçer."""
    k = (cfg.get("market_api_key") or "").strip() or os.environ.get(ENV_NAME, "").strip()
    if not k and folder:
        k = read_env(os.path.join(folder, ".env")).get(ENV_NAME, "").strip()
    if not k and BUNDLE:
        k = read_env(os.path.join(BUNDLE, ".env")).get(ENV_NAME, "").strip()
    return k


def parse_items(text):
    """'Genie=Spirit of Genie/10, Genie Hammer=Genie Hammer/30' -> [('Genie', 'Spirit of Genie', 10), ...]
    (sol: Potlar'daki ad, sağ: pazardaki eşya adı; sağ boşsa sol kullanılır). 4.6.5: '/N' = pazardaki ilan N
    tanelik paket; envanterde tane tane harcandığı için masrafta paket fiyatı N'ye bölünür (yazılmazsa 1)."""
    out = []
    for part in (text or "").replace(";", ",").split(","):
        if not part.strip():
            continue
        k, _, v = part.partition("=")
        k, v = k.strip(), v.strip()
        pack = 1
        if "/" in v:
            v, _, n = v.rpartition("/")
            v = v.strip()
            try:
                pack = max(1, int(n.strip()))
            except ValueError:
                pack = 1
        v = v or k
        if k:
            out.append((k, v, pack))
    return out


def set_entry(text, name, value=None):
    """4.8: '1920 MP=1500, Genie=430000' içinde name'in değerini değiştirir (yoksa ekler); value None: siler.
    Diğer parçalar olduğu gibi kalır."""
    out, done = [], False
    for part in re.split(r"[,;\n]", text or ""):
        p = part.strip()
        if not p:
            continue
        k = p.rsplit("=", 1)[0].strip() if "=" in p else p
        if k.lower() == name.lower():
            if value is not None and not done:
                out.append("%s=%d" % (k, value))
            done = True
            continue
        out.append(p)
    if value is not None and not done:
        out.append("%s=%d" % (name, value))
    return ", ".join(out)


def _resolve(q, pots, items):
    """Ad -> ('pot' | 'esya', asıl ad) ya da (None, [benzer adlar]). Önce tam ad (büyük/küçük harf fark etmez),
    sonra adın içinde geçen tek bir ad; pot ve eşya aynı adda ise pot."""
    qf = q.casefold().strip()
    if not qf:
        return None, []
    for kind, names in (("pot", pots), ("esya", items)):
        for n in names:
            if n.casefold() == qf:
                return kind, n
    hits, seen = [], set()
    for kind, names in (("pot", pots), ("esya", items)):
        for n in names:
            if qf in n.casefold() and n.casefold() not in seen:
                seen.add(n.casefold())
                hits.append((kind, n))
    if len(hits) == 1:
        return hits[0]
    return None, [n for _, n in hits]


def parse_price_cmd(arg, pots, items, packs=None):
    """4.8 Telegram: '/fiyat Raptor 12m' · '/fiyat Genie 430k' (pot: tanesi) · '/fiyat Genie paket 4.3m' (pazardaki
    paket fiyatı, paket adedine bölünür) · '/fiyat Genie sil' (elle yazılan pot fiyatı kalkar, pazara döner).
    pots / items: bilinen adlar; packs: {'genie': 10}. Dönüş: {'kind', 'name', 'price' (tane; sil: None), 'pack'}
    ya da kullanıcıya gidecek hata metni (str)."""
    words = (arg or "").split()
    if not words:
        return "Kullanım: /fiyat Raptor 12m · pot için tanesi: /fiyat Genie 430k"
    if words[-1].lower() in ("sil", "kaldır", "kaldir"):
        cands = [(words[:-1], None)]
    else:
        cands = []
        for i in range(len(words) - 1, 0, -1):                 # önce en kısa fiyat parçası ('Item 2 500k')
            try:
                cands.append((words[:i], itemdb.parse_price(" ".join(words[i:]))))
            except ValueError:
                continue
        if not cands:
            return "Fiyatı da yaz: /fiyat %s 12m (k = bin, m = milyon)" % " ".join(words)
    first_err = None
    for name_w, price in cands:
        paket = any(w.lower() == "paket" for w in name_w)
        q = " ".join(w for w in name_w if w.lower() != "paket")
        kind, name = _resolve(q, pots, items)
        if kind is None:
            if first_err is None:
                first_err = ("'%s' için birden çok ad uyuyor: %s. Adı tam yaz." % (q, ", ".join(name[:8]))
                             if name else "'%s' bulunamadı. Adı Eşyalar sekmesindeki (pot ise 'potlar' klasöründeki) "
                                          "gibi yaz." % q)
            continue
        if price is None:
            if kind != "pot":
                return "Eşya fiyatı silinmez; yenisini yaz: /fiyat %s 12m" % name
            return {"kind": kind, "name": name, "price": None, "pack": 1}
        if price <= 0:
            return "Fiyat 0'dan büyük olmalı."
        pack = 1
        if paket:
            if kind != "pot":
                return "'paket' yalnız potlar için (ör. /fiyat Genie paket 4.3m)."
            pack = max(1, int((packs or {}).get(name.lower(), 1)))
        return {"kind": kind, "name": name, "price": int(round(price / float(pack))), "pack": pack}
    return first_err


class Blocked(Exception):
    """4.8: servis isteği reddetti ya da ulaşılamadı (401 anahtar, 403, 429 / 503 yoğunluk, JSON yerine sayfa).
    Tur o istekte durur, sonraki denemeler seyrek. retry: servisin 'Retry-After' süresi (sn); auth: anahtar sorunu."""
    def __init__(self, msg, retry=None, auth=False):
        Exception.__init__(self, msg)
        self.retry, self.auth = retry, auth


class Pending(Exception):
    """4.8 (birleştirme): servis bu kaydı tazeliyor / şu an veremiyor: 'retry' sn sonra aynı istek yinelenmeli.
    have: eldeki eski yanıt (varsa; bekleme süresi dolarsa o kullanılır). soft: kaynak yanıt vermiyor (503):
    birkaç denemeden sonra yalnız o eşyadan vazgeçilir."""
    def __init__(self, retry, have=None, why="sırada", soft=False):
        Exception.__init__(self, why)
        try:
            retry = int(float(10 if retry is None else retry))
        except (TypeError, ValueError):
            retry = 10
        self.retry, self.have, self.why, self.soft = max(2, min(180, retry)), have, why, soft


def key_fp(key):
    """API anahtarının kısa izi (piyasa.json'a anahtarın kendisi yazılmaz; anahtar değişince hemen denensin diye)."""
    key = (key or "").strip()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:10] if key else ""


def _http_get(url, timeout=10, key=None):
    h = {"User-Agent": UA, "Accept": "application/json"}
    if key:
        h["X-API-Key"] = key
    rq = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(rq, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Blocked("API anahtarı geçersiz ya da yok (HTTP 401)", auth=True)
        if e.code in (403, 429, 503):
            try:
                retry = int((e.headers or {}).get("Retry-After") or 0) or None
            except (TypeError, ValueError):
                retry = None
            if e.code == 503:              # 4.8: kaynak bu eşyayı şu an veremiyor (yerel kayıt da yok): tur bitmez
                raise Pending(retry or 20, None, "veri kaynağı şu an yanıt vermiyor (503)", soft=True)
            raise Blocked("HTTP %d" % e.code, retry=retry)
        raise
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        # 4.8: servis kapalı / cevap yok: turun kalan ~40 isteği de beklemesin
        raise Blocked("servise ulaşılamadı (%s)" % str(getattr(e, "reason", e))[:60])
    try:
        return json.loads(body)
    except ValueError:
        raise Blocked("JSON yerine sayfa (doğrulama?)")


def _iso_t(s):
    """'2026-11-28T21:22:37.466Z' -> epoch (okunamazsa None)."""
    try:
        d = datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return d.timestamp()
    except (TypeError, ValueError):
        return None


def query_url(base, item, server, kind="sell", match="exact", offset=0):
    """İstek adresi. 'wait=false': servis yanıtı bekletmez (kayıt tazeleniyorsa 202 / cache.refreshing döner)."""
    q = [("item", item), ("server", server.upper()), ("side", kind), ("match", match), ("limit", PAGE)]
    if offset:
        q.append(("offset", int(offset)))
    q.append(("wait", "false"))
    return (base or DEFAULT_API).rstrip("/") + API_PATH + "?" + urllib.parse.urlencode(q)


def _ask(url, get, info=None, stale_ok=False):
    """Tek istek + biçim denetimi: yanıt sözlüğü. Servis kaydı tazeliyorsa Pending (eldeki eski ilanlarla);
    stale_ok: bekleme süresi doldu, tazeleniyor olsa da eldeki yanıt kullanılır (STALE diye işaretlenir).
    info (dict): servisin önbellek durumu ('status': HIT / MISS / STALE) ve fiyatın güncellendiği an ('t')."""
    d = get(url)
    if not isinstance(d, dict) or not isinstance(d.get("items"), list):
        raise ValueError("pazar cevabı beklenmedik: %s" % str(d)[:120])
    c = d.get("cache") if isinstance(d.get("cache"), dict) else {}
    status = str(c.get("status") or "")
    if c.get("refreshing"):
        # süre dolduysa (stale_ok) eldeki eski ilanlarla yetinilir; hiç ilan yoksa yine 'sırada' (ilan yok sayılmaz)
        if not stale_ok or not d["items"]:
            raise Pending(c.get("retry_after_seconds"), d if d["items"] else None,
                          "tazeleniyor" if d["items"] else "servis sırada bekletiyor: yanıt gelmedi")
        status = "STALE"
    if info is not None:
        info["status"] = status
        info["t"] = _iso_t((d.get("summary") or {}).get("price_updated_at"))
    return d


def _more_pages(d, url_fn, get):
    """İlk sayfaya sığmayan ilanlar (çok seviyeli / çok ilanlı eşya): kayıt önbellekte olduğu için hemen döner."""
    items = d["items"]
    try:
        total = int((d.get("summary") or {}).get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    if total <= len(items) or len(items) < 100:
        return items
    items = list(items)
    for _ in range(MAX_PAGES - 1):
        if len(items) >= total:
            break
        try:
            more = get(url_fn(len(items)))
            more = more.get("items") if isinstance(more, dict) else None
        except (Blocked, Pending, ValueError, OSError):
            more = None
        if not isinstance(more, list) or not more:
            break
        items.extend(more)
    return items


def fetch(item, server, get=_http_get, kind="sell", match=None, base=DEFAULT_API, info=None, stale_ok=False):
    """İlanlar: [(satıcı, fiyat, sunucu kanalı)] (adı 'match' (yoksa item) ile tam tutan, sunucusu 'server' ile başlayan).
    kind='sell': satış ilanları (pazarda satılan), 'buy': alış ilanları (alıcıların verdiği fiyat).
    4.8: Pazar Fiyat API: tam ad ('Raptor (+1)' derecesiyle) sorulur, ilanların hepsi (en çok 1000) alınır.
    Servis kaydı tazeliyorsa Pending fırlatır (bkz. _ask)."""
    want = (match or item).strip()
    d = _ask(query_url(base, want, server, kind, "exact"), get, info, stale_ok)
    want = want.lower()
    out = []
    for it in d["items"]:
        try:
            # 4.8: Pazar Fiyat API alanları (eski sitenin alan adları da okunur)
            name = str(it.get("item_name", it.get("ItemName", "")) or "")
            price = int(it.get("item_price", it.get("ItemPrice")) or 0)
        except (AttributeError, TypeError, ValueError):
            continue
        srv = str(it.get("server_name", it.get("strServerName")) or "")
        who = str(it.get("user_name", it.get("strUserName")) or "")
        if name.strip().lower() == want and price > 0 and srv.upper().startswith(server.upper()):
            out.append((who, price, srv))
    return out


def fetch_grades(item, server, get=_http_get, kind="sell", base=DEFAULT_API, info=None, stale_ok=False):
    """4.8 (birleştirme): bir eşyanın BÜTÜN + seviyelerinin ilanları tek istekte ('match=contains'):
    {seviye: [(satıcı, fiyat, sunucu kanalı)]}. Pazardaki yazım silah / zırhta 'Raptor (+7)', takılarda boşluksuz
    'Kekuri Ring(+1)'; eki olmayan ad (takının +0'ı, seviyesiz eşya) 0. seviyedir. Adı başka olan ilanlar
    ('Hepas Raptor (+3)', 'Exceptional Raptor (+1)') sayılmaz. 1000 ilanı aşan yanıtta sonraki sayfalar da okunur."""
    want = itemdb.split_grade(item)[0].strip()
    d = _ask(query_url(base, want, server, kind, "contains"), get, info, stale_ok)
    rows = _more_pages(d, lambda off: query_url(base, want, server, kind, "contains", off), get)
    out = {}
    for it in rows:
        try:
            name = str(it.get("item_name", it.get("ItemName", "")) or "")
            price = int(it.get("item_price", it.get("ItemPrice")) or 0)
        except (AttributeError, TypeError, ValueError):
            continue
        b, g = itemdb.split_grade(name)
        srv = str(it.get("server_name", it.get("strServerName")) or "")
        if b.lower() == want.lower() and price > 0 and srv.upper().startswith(server.upper()):
            out.setdefault(g or 0, []).append((str(it.get("user_name", it.get("strUserName")) or ""), price, srv))
    return out


def robust_price(listings, mode="medyan", min_n=MIN_N):
    """(fiyat, tekil ilan sayısı, atılan uç değer sayısı) | None. mode: 'medyan' ya da 'ortalama'."""
    uniq = sorted({(s, p) for s, p, _ in listings}, key=lambda x: x[1])
    prices = [p for _, p in uniq]
    if len(prices) < min_n:
        return None
    q = statistics.quantiles(prices, n=4)
    lo, hi = q[0] - 1.5 * (q[2] - q[0]), q[2] + 1.5 * (q[2] - q[0])
    clean = [p for p in prices if lo <= p <= hi] or prices
    v = statistics.mean(clean) if mode == "ortalama" else statistics.median(clean)
    return int(round(v)), len(clean), len(prices) - len(clean)


def best_prices(sells, buys):
    """4.6.9: değerli eşya: (en düşük satış, en yüksek alış, satış ilanı sayısı, alış ilanı sayısı).
    Satış medyanının yarısından ucuz satış ilanı (tuzak / yanlış fiyat) ve en düşük satıştan pahalı alış
    teklifi sayılmaz. İlan yoksa ilgili fiyat None."""
    us = {(n, p) for n, p, _v in sells}          # aynı satıcının aynı fiyatlı ilanları tek ilan
    ub = {(n, p) for n, p, _v in buys}
    sp = sorted(p for _n, p in us)
    bp = sorted(p for _n, p in ub)
    sell = None
    if sp:
        med = statistics.median(sp)
        ok = [p for p in sp if p >= med * 0.5]
        sell = ok[0] if ok else None
    ok_b = [p for p in bp if sell is None or p <= sell]
    buy = ok_b[-1] if ok_b else None
    return sell, buy, len(sp), len(bp)


def item_value(sell, buy, mode):
    """Drop değeri: 'satis' (en düşük satış ilanı; varsayılan), 'alis' (en yüksek alış teklifi; yoksa satış),
    'orta' (ikisinin ortalaması; biri yoksa olan). Satış yoksa alış kullanılır."""
    if mode == "satis":
        return sell or buy
    if mode == "orta":
        return int(round((sell + buy) / 2.0)) if sell and buy else (sell or buy)
    return buy or sell


class Market(object):
    """Önbellekli pazar fiyatları. prices(cfg): TANE fiyatı {'genie': 421000, ...} (Potlar'daki adın küçük harfi).
    Önbellek 'piyasa.json': {ad: {'item', 'price' (ilan / paket fiyatı), 'n', 'out', 't'}, '_err': ..., '_t': ...}."""
    GAP = 0.2                       # 4.8: istekler arası kısa nefes (sn); sırayı servis kendisi yönetir (wait=false)
    MAX_WAIT = MAX_WAIT             # sırada bekleyenler için bir turda toplam bekleme (sn)
    RETRY_429 = 120                 # 429'da Retry-After bu kadar sn'yi aşmıyorsa beklenip bir kez yinelenir
    BACKOFF_H = (1, 2, 4, 8, 12)    # 4.8: site engellerse sonraki denemeler (saat)

    def __init__(self, path, get=_http_get, gap=None):
        self.path, self.get = path, get
        self.gap = (self.GAP if get is _http_get else 0.0) if gap is None else gap
        self.lock = threading.Lock()
        self.busy = False
        self.data = {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.data = d
        except (OSError, ValueError):
            pass

    def prices(self, cfg=None):
        """Bilinen pazar fiyatları: ayardaki eşyaların TANE fiyatı (paket fiyatı / paket adedi); cfg yoksa ilan fiyatı."""
        packs = None if cfg is None else {k.lower(): p for k, _, p in parse_items(cfg.get("market_items", ""))}
        with self.lock:
            return {k: int(round(float(v["price"]) / (packs[k] if packs else 1))) for k, v in self.data.items()
                    if not k.startswith("_") and isinstance(v, dict) and v.get("price") and (packs is None or k in packs)}

    def item_prices(self, cfg, names=None):
        """4.6.9: değerli eşyaların pazardan drop değeri {eşya adı: fiyat} (ayardaki 'alis' / 'satis' / 'orta')."""
        mode = cfg.get("market_item_mode", "satis")
        want = None if names is None else {n.lower() for n in names}
        with self.lock:
            out = {}
            for k, v in (self.data.get("_esya") or {}).items():
                if want is not None and k not in want:
                    continue
                p = item_value(v.get("sell"), v.get("buy"), mode)
                if p:
                    out[v["name"]] = int(p)
            return out

    def info(self):
        with self.lock:
            return json.loads(json.dumps(self.data))

    def api_key(self, cfg):
        """4.8: Ayarlar'daki anahtar, yoksa PAZAR_API_KEY (ortam değişkeni ya da piyasa.json'un klasöründeki .env)."""
        return api_key(cfg, os.path.dirname(os.path.abspath(self.path)))

    def blocked(self):
        """4.8: servis engelliyorsa {'t': son deneme, 'n': kaçıncı, 'why', 'next': sonraki deneme} yoksa None.
        Eski sitenin (enucuzgb, Cloudflare) engel kaydı ('src' yok) yeni servis için sayılmaz."""
        with self.lock:
            b = self.data.get("_blocked")
            if not b or not b.get("src"):
                return None
            b = dict(b)
        if b.get("retry"):                     # servis 'Retry-After' ile ne zaman denenmesini istediğini söyledi
            b["next"] = b["t"] + max(60, int(b["retry"]))
        else:
            b["next"] = b["t"] + self.BACKOFF_H[min(len(self.BACKOFF_H), max(1, b.get("n", 1))) - 1] * 3600
        return b

    @staticmethod
    def _cfg_key(cfg):
        return [cfg.get("market_server", ""), cfg.get("market_items", ""), cfg.get("market_mode", ""),
                (cfg.get("market_api") or DEFAULT_API).strip().rstrip("/")]

    def due(self, cfg, now=None, items=None):
        if not cfg.get("market_enabled"):
            return False
        now = now or time.time()
        hours = max(1, int(cfg.get("market_hours", 6) or 6))
        names = {k.lower() for k, _, _ in parse_items(cfg.get("market_items", ""))}
        with self.lock:
            last = self.data.get("_t") or 0
            have = {k for k in self.data if not k.startswith("_")}
            # 4.8: servis adresi de ayardır (eski kayıtta yok: yeni servise geçince hemen çekilir)
            same = self.data.get("_cfg") == self._cfg_key(cfg)
            if items is not None and cfg.get("market_items_auto", True):
                same = same and sorted(i.lower() for i in items) == sorted((self.data.get("_esya") or {}).keys())
        b = self.blocked()
        if b:
            if b.get("auth") and b.get("key") != key_fp(self.api_key(cfg)):
                return now - last >= 60        # 4.8: anahtar değişti: hemen dene
            if same:                           # 4.8: engelliyken yalnız geri çekilme süresi dolunca tek deneme
                return now >= b["next"]
        if not same:
            return now - last >= 60            # ayar değişti: hemen (en fazla dakikada bir)
        if not names <= have:
            # 4.8: pazarda yeterli ilanı olmayan eşya yüzünden bütün tur (~20 istek) her dakika tekrarlanıyordu
            return now - last >= 3600
        return now - last >= hours * 3600

    def refresh(self, cfg, items=None):
        """Ayardaki eşyaları pazardan çeker (bloklar; arka planda çağır). items: 4.6.9 değerli eşya adları
        (en düşük satış / en yüksek alış). Dönüş: yeni veri."""
        server = (cfg.get("market_server") or "CARNAC").strip()
        mode = cfg.get("market_mode", "medyan")
        base = (cfg.get("market_api") or DEFAULT_API).strip().rstrip("/")
        key = self.api_key(cfg)
        new, errs = {}, []
        # 4.8: istekler GAP sn arayla; servis engellerse (401 / 403 / 429 / doğrulama sayfası) ya da ulaşılamazsa
        # tur hemen biter, kalanlar gönderilmez
        st = {"n": 0, "blocked": None, "ok": 0, "retry": None, "auth": False}
        real = self.get is _http_get
        if real and not key:
            # 4.8: Pazar Fiyat API anahtarsız cevap vermez: istek gönderilmez, son bilinen fiyatlar kalır
            st["blocked"] = "API anahtarı yok (.env dosyasında PAZAR_API_KEY ya da Ayarlar → Pazar → API anahtarı)"
            st["auth"] = True

        def get(url):
            if st["blocked"]:
                raise Blocked(st["blocked"])
            if st["n"] and self.gap:
                time.sleep(self.gap)
            st["n"] += 1
            for again in (False, True):
                try:
                    d = _http_get(url, timeout=TIMEOUT, key=key) if real else self.get(url)
                    break
                except Blocked as e:
                    r = getattr(e, "retry", None)
                    if not again and r and not getattr(e, "auth", False) and r <= self.RETRY_429:
                        time.sleep(r)          # 429: servis kısa bir bekleme istedi; bir kez yinelenir
                        continue
                    st["blocked"] = str(e) or "engellendi"
                    st["retry"], st["auth"] = r, getattr(e, "auth", False)
                    raise
            st["ok"] += 1
            return d

        def stamp(info, label):
            """4.8: fiyatın serviste güncellendiği an (yoksa şimdi); servis güncelleyemediyse (STALE) not düşülür."""
            if info.get("status") == "STALE":
                errs.append("%s: servisteki kayıt eski (güncellenemedi)" % label)
            return info.get("t") or time.time()

        esya = {}

        def pot_job(name, item):
            def fn(final):
                inf = {}
                r = robust_price(fetch(item, server, get, base=base, info=inf, stale_ok=final), mode)
                if r is None:
                    errs.append("%s: pazarda yeterli ilan yok" % item)
                    return
                new[name.lower()] = {"name": name, "item": item, "price": r[0], "n": r[1], "out": r[2],
                                     "t": stamp(inf, item)}
            return fn

        def item_job(b, labels):
            """Bir eşyanın (temel ad) satış + alış ilanları tek 'contains' isteğiyle: seviyesiz etiket ('Raptor': düz adlı
            ilanlar, yoksa '(+1)' ilanları) ve işaretlenmiş + seviyeleri ('Raptor (+7)') aynı yanıttan seçilir."""
            def fn(final):
                inf, got, pend = {}, {}, []
                for kind in ("sell", "buy"):       # ikisi de sorulur: tazelemeleri serviste birlikte başlasın
                    try:
                        got[kind] = fetch_grades(b, server, get, kind, base=base, info=inf if kind == "sell" else None,
                                                 stale_ok=final)
                    except Pending as e:
                        pend.append(e)
                if pend and (not final or not got):
                    raise Pending(max(e.retry for e in pend), None, pend[0].why, all(e.soft for e in pend))
                if pend:                           # süre doldu: bir yön geldi, öteki gelmedi -> gelen kullanılır
                    inf["status"] = "STALE"
                    got = {kind: got.get(kind) or {} for kind in ("sell", "buy")}
                t = stamp(inf, b)
                for label, lv in labels:
                    if lv is None:
                        s_l, b_l, var = got["sell"].get(0, []), got["buy"].get(0, []), ""
                        if not s_l and not b_l:
                            # 4.6.9: silahlar pazarda artısıyla satılıyor ('Raptor (+1)'); drop genelde +1
                            s_l, b_l = got["sell"].get(1, []), got["buy"].get(1, [])
                            var = "+1" if (s_l or b_l) else ""
                        r = best_prices(s_l, b_l)
                        esya[label.lower()] = {"name": label, "sell": r[0], "buy": r[1], "ns": r[2], "nb": r[3],
                                               "var": var, "t": t}
                    else:
                        r = best_prices(got["sell"].get(lv, []), got["buy"].get(lv, []))
                        esya[label.lower()] = {"name": label, "sell": r[0], "buy": r[1], "ns": r[2], "nb": r[3],
                                               "var": "", "t": t, "lv": lv}
            return fn

        jobs = [(item, pot_job(name, item)) for name, item, _pack in parse_items(cfg.get("market_items", ""))]
        if items and cfg.get("market_items_auto", True):
            groups = {}                                # temel ad -> [(etiket, seviye | None)] (ilk görülme sırasıyla)
            for name in items:
                b, lv = itemdb.split_grade(name)
                groups.setdefault(b, []).append((name, lv))
            jobs += [(b, item_job(b, labels)) for b, labels in groups.items()]

        waiting = []                                   # [zamanı, etiket, iş, deneme]

        def run(label, fn, tries=0, final=False):
            try:
                fn(final)
            except Pending as e:
                if final or (e.soft and tries >= 3):
                    errs.append("%s: %s" % (label, e.why))
                else:
                    waiting.append([time.time() + e.retry, label, fn, tries + 1])
            except Exception as e:                     # ağ / site hatası: son bilinen fiyat kalır
                errs.append("%s: %s" % (label, str(e)[:80]))

        for label, fn in jobs:                         # 1. tur: her eşya bir kez sorulur (beklemeden)
            if st["blocked"]:
                break
            run(label, fn)
        deadline = time.time() + self.MAX_WAIT
        st["queued"] = len(waiting)
        while waiting and not st["blocked"]:           # 2. tur: sırada bekleyenler, süreleri doldukça
            waiting.sort(key=lambda w: w[0])
            due, label, fn, tries = waiting.pop(0)
            final = due > deadline                     # süre doldu: eldeki (eski) ilanlarla yetinilir
            wait = min(due, deadline) - time.time()
            if wait > 0:
                time.sleep(wait)
            run(label, fn, tries, final)
        with self.lock:
            for k, v in new.items():
                self.data[k] = v
            if items is not None and cfg.get("market_items_auto", True):
                old = self.data.get("_esya") or {}
                self.data["_esya"] = {k: esya.get(k) or old.get(k) or {"name": n, "sell": None, "buy": None, "ns": 0,
                                                                      "nb": 0, "t": time.time()}
                                      for k, n in ((i.lower(), i) for i in items)}
            self.data["_t"] = time.time()
            if st["blocked"] and st["ok"]:
                errs.append("tur yarıda kaldı: %s" % st["blocked"])
            self.data["_err"] = "; ".join(errs) if errs or not st["blocked"] else st["blocked"]
            if st["blocked"] and not st["ok"]:
                prev = self.data.get("_blocked") or {}
                n = int(prev.get("n", 0)) + 1 if prev.get("src") else 1      # eski sitenin sayacı sürmez
                self.data["_blocked"] = {"t": time.time(), "n": n, "why": st["blocked"], "src": base}
                if st["retry"]:
                    self.data["_blocked"]["retry"] = int(st["retry"])
                if st["auth"]:
                    self.data["_blocked"].update(auth=True, key=key_fp(key))
            elif st["ok"]:
                self.data.pop("_blocked", None)        # site yine cevap veriyor: normal aralığa dön
            self.data["_cfg"] = self._cfg_key(cfg)
            snap = json.loads(json.dumps(self.data))
        self._save(snap)
        return snap

    def _save(self, snap):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def set_manual(self, name, price):
        """4.8: Telegram'dan elle yazılan fiyat (/fiyat Raptor 12m). Pazardan çekilen değerli eşyada pazar kaydının
        yerine geçer (site engelliyken eski pazar fiyatı elle yazılanı ezmesin); site yine cevap verirse yeni pazar
        fiyatı bunun yerine geçer (son gelen geçerli). Pazar listesinde olmayan eşyada bir şey yapmaz (False)."""
        k = name.lower()
        with self.lock:
            es = self.data.get("_esya") or {}
            if k not in es:
                return False
            es[k] = {"name": es[k].get("name") or name, "sell": int(price), "buy": int(price), "ns": 0, "nb": 0,
                     "var": "", "t": time.time(), "elle": True}
            snap = json.loads(json.dumps(self.data))
        self._save(snap)
        return True

    def refresh_async(self, cfg, done=None, items=None):
        if self.busy:
            return False
        self.busy = True

        def job():
            try:
                snap = self.refresh(cfg, items)
            except Exception:
                snap = None
            finally:
                self.busy = False
            if done:
                done(snap)
        threading.Thread(target=job, daemon=True).start()
        return True

    def text(self, fmt, cfg):
        """'/fiyat' ve Ayarlar için: 'Genie (Spirit of Genie): paket (10) 4,28M → tanesi 428K · 22 ilan · 14:55'."""
        d = self.info()
        L = []
        for name, item, pack in parse_items(cfg.get("market_items", "")):
            v = d.get(name.lower())
            if v and v.get("price"):
                pr = ("paket (%d) %s → tanesi %s" % (pack, fmt(v["price"]), fmt(v["price"] / float(pack)))
                      if pack > 1 else fmt(v["price"]))
                L.append("%s%s: %s · %d ilan%s · %s" % (
                    name, " (%s)" % item if item.lower() != name.lower() else "", pr, v.get("n", 0),
                    " (%d uç değer atıldı)" % v["out"] if v.get("out") else "",
                    time.strftime("%d.%m %H:%M", time.localtime(v.get("t", 0)))))
            else:
                L.append("%s: henüz yok" % name)
        if cfg.get("market_items_auto", True) and d.get("_esya"):
            mode = cfg.get("market_item_mode", "satis")
            for k, v in sorted(d["_esya"].items()):
                p = item_value(v.get("sell"), v.get("buy"), mode)
                if v.get("elle"):
                    L.append("%s: %s (elle yazıldı · %s)" % (v["name"], fmt(v["sell"]),
                                                            time.strftime("%d.%m %H:%M", time.localtime(v.get("t", 0)))))
                    continue
                if not v.get("sell") and not v.get("buy"):
                    L.append("%s: pazarda yok (listedeki fiyat kalır)" % v["name"])
                    continue
                L.append("%s%s: satış en düşük %s (%d) · alış en yüksek %s (%d) → %s" % (
                    v["name"], " (+1)" if v.get("var") == "+1" else "", fmt(v["sell"]) if v.get("sell") else "—", v.get("ns", 0),
                    fmt(v["buy"]) if v.get("buy") else "—", v.get("nb", 0), fmt(p) if p else "—"))
        if d.get("_err"):
            L.append("Son deneme: %s" % d["_err"])
        return L
