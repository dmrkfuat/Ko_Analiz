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


def fetch(item, server, get=_http_get, kind="sell", match=None):
    """İlanlar: [(satıcı, fiyat, sunucu kanalı)] (adı 'match' (yoksa item) ile tam tutan, sunucusu 'server' ile başlayan).
    kind='sell': satış ilanları (pazarda satılan), 'buy': alış ilanları (alıcıların verdiği fiyat)."""
    want = (match or item).strip().lower()
    q = urllib.parse.urlencode({"query": item, "minPrice": "", "maxPrice": "", "server": server.upper(), "grade": "",
                                "type": kind, "priceshort": "asc", "stats": ""})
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
        if name.strip().lower() == want and price > 0 and srv.upper().startswith(server.upper()):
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

    def due(self, cfg, now=None, items=None):
        if not cfg.get("market_enabled"):
            return False
        now = now or time.time()
        hours = max(1, int(cfg.get("market_hours", 6) or 6))
        names = {k.lower() for k, _, _ in parse_items(cfg.get("market_items", ""))}
        with self.lock:
            last = self.data.get("_t") or 0
            have = {k for k in self.data if not k.startswith("_")}
            same = self.data.get("_cfg") == [cfg.get("market_server", ""), cfg.get("market_items", ""), cfg.get("market_mode", "")]
            if items is not None and cfg.get("market_items_auto", True):
                same = same and sorted(i.lower() for i in items) == sorted((self.data.get("_esya") or {}).keys())
        if not same or not names <= have:
            return now - last >= 60            # ayar değişti / eksik eşya: hemen (en fazla dakikada bir)
        return now - last >= hours * 3600

    def refresh(self, cfg, items=None):
        """Ayardaki eşyaları pazardan çeker (bloklar; arka planda çağır). items: 4.6.9 değerli eşya adları
        (en düşük satış / en yüksek alış). Dönüş: yeni veri."""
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
        esya = {}
        if items and cfg.get("market_items_auto", True):
            for name in items:
                try:
                    s_l, b_l = fetch(name, server, self.get, "sell"), fetch(name, server, self.get, "buy")
                    var = ""
                    if not s_l and not b_l:
                        # 4.6.9: silahlar pazarda artısıyla satılıyor ('Raptor (+1)'); drop genelde +1
                        p1 = name + " (+1)"
                        s_l = fetch(name, server, self.get, "sell", match=p1)
                        b_l = fetch(name, server, self.get, "buy", match=p1)
                        var = "+1" if (s_l or b_l) else ""
                    r = best_prices(s_l, b_l)
                except Exception as e:
                    errs.append("%s: %s" % (name, str(e)[:80]))
                    continue
                esya[name.lower()] = {"name": name, "sell": r[0], "buy": r[1], "ns": r[2], "nb": r[3], "var": var,
                                      "t": time.time()}
        with self.lock:
            for k, v in new.items():
                self.data[k] = v
            if items is not None and cfg.get("market_items_auto", True):
                old = self.data.get("_esya") or {}
                self.data["_esya"] = {k: esya.get(k) or old.get(k) or {"name": n, "sell": None, "buy": None, "ns": 0,
                                                                      "nb": 0, "t": time.time()}
                                      for k, n in ((i.lower(), i) for i in items)}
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
                if not v.get("sell") and not v.get("buy"):
                    L.append("%s: pazarda yok (listedeki fiyat kalır)" % v["name"])
                    continue
                L.append("%s%s: satış en düşük %s (%d) · alış en yüksek %s (%d) → %s" % (
                    v["name"], " (+1)" if v.get("var") == "+1" else "", fmt(v["sell"]) if v.get("sell") else "—", v.get("ns", 0),
                    fmt(v["buy"]) if v.get("buy") else "—", v.get("nb", 0), fmt(p) if p else "—"))
        if d.get("_err"):
            L.append("Son deneme: %s" % d["_err"])
        return L
