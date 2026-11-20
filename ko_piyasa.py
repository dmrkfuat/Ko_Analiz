"""4.6.4: Pazar fiyatları (enucuzgb.com, oturum açmadan). Genie gibi fiyatı sabit olmayan eşyaların coin fiyatı
oyundaki pazar ilanlarından hesaplanır: aynı satıcının aynı fiyatlı ilanları teke indirilir, uç değerler (çeyrekler
arası açıklığın 1,5 katı dışı) atılır, kalanların medyanı (ya da ortalaması) alınır. Arayüzden bağımsızdır."""
import json
import os
import statistics
import threading
import time
import urllib.parse
import urllib.request

API = "https://www.enucuzgb.com/api/market/ares"
UA = "KO-Takip"
MIN_N = 5                   # en az bu kadar tekil ilan yoksa fiyat verilmez (son bilinen kalır)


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


def _http_get(url, timeout=10):
    rq = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch(item, server, get=_http_get):
    """Satıştaki ilanlar: [(satıcı, fiyat, sunucu kanalı)] (ad tam tutan, sunucusu 'server' ile başlayan)."""
    q = urllib.parse.urlencode({"query": item, "minPrice": "", "maxPrice": "", "server": server.upper(), "grade": "",
                                "type": "sell", "priceshort": "asc", "stats": ""})
    d = get(API + "?" + q)
    if not isinstance(d, dict) or not d.get("success"):
        raise ValueError("pazar cevabı beklenmedik: %s" % str(d)[:120])
    out = []
    for it in d.get("items") or []:
        try:
            name, price = str(it.get("ItemName", "")), int(it.get("ItemPrice") or 0)
        except (TypeError, ValueError):
            continue
        srv = str(it.get("strServerName") or "")
        if name.strip().lower() == item.strip().lower() and price > 0 and srv.upper().startswith(server.upper()):
            out.append((str(it.get("strUserName") or ""), price, srv))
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


class Market(object):
    """Önbellekli pazar fiyatları. prices(cfg): TANE fiyatı {'genie': 421000, ...} (Potlar'daki adın küçük harfi).
    Önbellek 'piyasa.json': {ad: {'item', 'price' (ilan / paket fiyatı), 'n', 'out', 't'}, '_err': ..., '_t': ...}."""
    def __init__(self, path, get=_http_get):
        self.path, self.get = path, get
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

    def info(self):
        with self.lock:
            return json.loads(json.dumps(self.data))

    def due(self, cfg, now=None):
        if not cfg.get("market_enabled"):
            return False
        now = now or time.time()
        hours = max(1, int(cfg.get("market_hours", 6) or 6))
        names = {k.lower() for k, _, _ in parse_items(cfg.get("market_items", ""))}
        with self.lock:
            last = self.data.get("_t") or 0
            have = {k for k in self.data if not k.startswith("_")}
            same = self.data.get("_cfg") == [cfg.get("market_server", ""), cfg.get("market_items", ""), cfg.get("market_mode", "")]
        if not same or not names <= have:
            return now - last >= 60            # ayar değişti / eksik eşya: hemen (en fazla dakikada bir)
        return now - last >= hours * 3600

    def refresh(self, cfg):
        """Ayardaki eşyaları pazardan çeker (bloklar; arka planda çağır). Dönüş: yeni veri."""
        server = (cfg.get("market_server") or "CARNAC").strip()
        mode = cfg.get("market_mode", "medyan")
        new, errs = {}, []
        for name, item, _pack in parse_items(cfg.get("market_items", "")):
            try:
                r = robust_price(fetch(item, server, self.get), mode)
            except Exception as e:                 # ağ / site hatası: son bilinen fiyat kalır
                errs.append("%s: %s" % (item, str(e)[:80]))
                continue
            if r is None:
                errs.append("%s: pazarda yeterli ilan yok" % item)
                continue
            new[name.lower()] = {"name": name, "item": item, "price": r[0], "n": r[1], "out": r[2], "t": time.time()}
        with self.lock:
            for k, v in new.items():
                self.data[k] = v
            self.data["_t"] = time.time()
            self.data["_err"] = "; ".join(errs)
            self.data["_cfg"] = [cfg.get("market_server", ""), cfg.get("market_items", ""), cfg.get("market_mode", "")]
            snap = json.loads(json.dumps(self.data))
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass
        return snap

    def refresh_async(self, cfg, done=None):
        if self.busy:
            return False
        self.busy = True

        def job():
            try:
                snap = self.refresh(cfg)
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
        if d.get("_err"):
            L.append("Son deneme: %s" % d["_err"])
        return L
