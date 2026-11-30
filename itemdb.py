# -*- coding: utf-8 -*-
"""Eşya listesi (fiyat, değerli, takma adlar) ve oturum geçmişi; ikisi de JSON dosyasında."""
import os, re, json, time, copy, collections, datetime


def _atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def parse_price(s):
    """'50000', '50.000', '50k', '1.5m', '1m 350k' -> int. Geçersizse ValueError."""
    t = (s or "").strip().lower().replace(" ", "")
    if not t:
        return 0
    total, found = 0.0, False
    for num, suf in re.findall(r"(\d+(?:[.,]\d+)*)([kmb]?)", t):
        found = True
        if suf:
            n = float(num.replace(".", "").replace(",", ".")) if num.count(",") == 1 and "." not in num \
                else float(num.replace(",", "")) if num.count(".") == 1 and "," not in num \
                else float(re.sub(r"[.,]", "", num))
            total += n * {"k": 1e3, "m": 1e6, "b": 1e9}[suf]
        else:
            total += float(re.sub(r"[.,]", "", num))
    if not found or re.sub(r"(\d+(?:[.,]\d+)*)([kmb]?)", "", t):
        raise ValueError("Fiyat anlaşılamadı: %s" % s)
    return int(round(total))


class ItemDB(object):
    """{ad: {"price": int, "valuable": bool, "junk": bool, "aliases": [OCR yazımları], "noearn": bool}}
    junk (değersiz): sayılmaz, drop listesine ve rapora girmez.
    noearn (4.8, kazanca dahil değil): drop listesinde görünür ama tahmini kazanca / rapora değer katmaz.
    Yalnız yerel tercihtir: ortak listeye (fiyat PR'ı) gönderilmez, sunucu eşitlemesi ezmez."""

    def __init__(self, path=None):
        self.path = path
        self.items = collections.OrderedDict()

    @classmethod
    def load(cls, path, seed_names=()):
        db = cls(path)
        data = None
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            pass
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            for it in data["items"]:
                if isinstance(it, dict) and it.get("name"):
                    db.set(it["name"], it.get("price", 0), it.get("valuable", False), it.get("aliases", []),
                           junk=it.get("junk", False), noearn=bool(it.get("noearn", False)))
        else:                                   # ilk açılış: yerleşik liste + eski items.txt
            for n in seed_names:
                db.set(n, 0, False)
            if path:
                try:
                    db.save()
                except OSError:
                    pass
        return db

    def save(self):
        if self.path:
            _atomic_write(self.path, {"items": [dict(name=n, **v) for n, v in self.items.items()]})

    def copy(self):
        return copy.deepcopy(self)

    def set(self, name, price=0, valuable=False, aliases=None, old_name=None, junk=False, noearn=None):
        """noearn=None: önceki değer korunur (sunucu eşitlemesi, ad değişikliği)."""
        name = re.sub(r"\s+", " ", str(name)).strip()
        if not name:
            raise ValueError("Eşya adı boş olamaz")
        prev = self.items.pop(old_name, None) if old_name and old_name != name else self.items.get(name)
        al = list(aliases if aliases is not None else (prev or {}).get("aliases", []))
        try:
            price = int(price)
        except (TypeError, ValueError):
            price = 0
        if noearn is None:
            noearn = bool((prev or {}).get("noearn", False))
        self.items[name] = {"price": max(0, price), "valuable": bool(valuable) and not junk, "junk": bool(junk),
                            "aliases": [a for a in al if a and a != name]}
        if noearn:
            self.items[name]["noearn"] = True          # yalnız işaretliyken yazılır (dosya sade kalsın)
        return name

    def noearn(self, name):
        """4.8: kazanca dahil değil mi (Eşyalar sekmesindeki düğme)."""
        return bool(self.items.get(name, {}).get("noearn", False))

    def set_noearn(self, name, on):
        if name in self.items:
            if on:
                self.items[name]["noearn"] = True
            else:
                self.items[name].pop("noearn", None)

    def delete(self, name):
        self.items.pop(name, None)

    def add_alias(self, name, alias):
        if name in self.items and alias and alias != name and alias not in self.items[name]["aliases"]:
            self.items[name]["aliases"].append(alias)

    def price(self, name):
        return self.items.get(name, {}).get("price", 0)

    def valuable(self, name):
        return self.items.get(name, {}).get("valuable", False)

    def junk(self, name):
        return self.items.get(name, {}).get("junk", False)

    def vocab(self):
        """[(eşleşecek_yazım, asıl_ad)] — ad ve takma adları"""
        out = []
        for n, v in self.items.items():
            out.append((n, n))
            out += [(a, n) for a in v.get("aliases", [])]
        return out


def parse_items_json(data):
    """esyalar.json içeriği -> {ad: {"price", "valuable", "junk", "aliases"}} (bozuk kayıtlar atlanır)."""
    out = collections.OrderedDict()
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        for it in data["items"]:
            if isinstance(it, dict) and isinstance(it.get("name"), str) and it["name"].strip():
                try:
                    price = max(0, int(it.get("price", 0) or 0))
                except (TypeError, ValueError):
                    price = 0
                al = it.get("aliases") if isinstance(it.get("aliases"), list) else []
                out[re.sub(r"\s+", " ", it["name"]).strip()] = {
                    "price": price, "valuable": bool(it.get("valuable")), "junk": bool(it.get("junk")),
                    "aliases": [a for a in al if isinstance(a, str) and a]}
    return out


def merge_remote(db, remote, base=None):
    """4.4: Ortak (depodaki) eşya listesini yerel listeye katar. Üç yollu birleştirme:
    - yerelde olmayan eşya eklenir;
    - fiyat / değerli / değersiz: sunucuda son eşitlemeden (base) bu yana değiştiyse sunucudaki alınır,
      değişmediyse yereldeki kalır (kendi düzenlemen ezilmez). İlk eşitlemede (base yok) yalnızca yerelde
      fiyatı olmayan (0) eşyaya sunucudaki fiyat yazılır;
    - takma adlar (OCR yazımları) birleştirilir;
    - sunucudan silinen eşya yerelde kalır.
    remote, base: parse_items_json çıktısı. Dönüş: (eklenen adlar, güncellenen adlar)."""
    added, updated = [], []
    base = base or {}
    for name, r in remote.items():
        loc = db.items.get(name)
        if loc is None:
            db.set(name, r["price"], r["valuable"], r["aliases"], junk=r["junk"])
            added.append(name)
            continue
        b = base.get(name)
        new = dict(loc)
        for f in ("price", "valuable", "junk"):
            if r[f] == loc[f]:
                continue
            if b is not None:
                if r[f] != b[f]:                     # sunucuda değişmiş
                    new[f] = r[f]
            elif f == "price" and not loc["price"]:  # ilk eşitleme: yalnızca fiyatsızı doldur
                new[f] = r[f]
        al = list(loc["aliases"]) + [a for a in r["aliases"] if a not in loc["aliases"] and a != name]
        if new != loc or al != loc["aliases"]:
            db.set(name, new["price"], new["valuable"], al, junk=new["junk"])
            if new != loc:
                updated.append(name)
    return added, updated


class History(object):
    """Oturum geçmişi (gecmis.json)."""

    def __init__(self, path):
        self.path = path
        self.sessions = self._read()
        self._deleted = set()            # 4.8: bu pencerede silinen kayıtlar (diskten geri gelmesin)

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [s for s in data if isinstance(s, dict) and s.get("id")]
        except (OSError, ValueError):
            pass
        return []

    def save(self):
        """4.8: dosyadaki kayıtlarla birleştirerek yazar. Aynı anda açık başka bir KO Takip penceresi (ya da
        güncellemede kapanmamış eski sürüm) bu arada oturum eklediyse o kayıt silinmez; bu pencerenin eklediği /
        değiştirdiği kayıt önceliklidir, bu pencerede silinen geri gelmez. 29.11'de ikinci pencerenin yazdığı 9 saatlik
        oturum, ilk pencere kendi listesini yazınca kaybolacaktı."""
        mine = {s["id"] for s in self.sessions}
        extra = [s for s in self._read() if s["id"] not in mine and s["id"] not in self._deleted]
        if extra:
            self.sessions = sorted(self.sessions + extra, key=lambda s: s.get("start") or 0)
        _atomic_write(self.path, self.sessions)

    def add(self, s):
        self.sessions.append(s)
        self.save()

    def get(self, sid):
        for s in self.sessions:
            if s["id"] == sid:
                return s
        return None

    def rename(self, sid, spot):
        s = self.get(sid)
        if s:
            s["spot"] = spot.strip()
            self.save()

    def delete(self, sid):
        self.sessions = [s for s in self.sessions if s["id"] != sid]
        self._deleted.add(sid)
        self.save()

    def spots(self):
        seen = []
        for s in reversed(self.sessions):
            if s.get("spot") and s["spot"] not in seen:
                seen.append(s["spot"])
        return seen

    def by_spot(self):
        return spot_stats(self.sessions)


def spot_stats(sessions):
    """Spot başına toplamlar (Geçmiş > Spot karşılaştırması); 4.8: filtrelenmiş oturumlarla da çağrılır."""
    agg = collections.OrderedDict()
    for s in sessions:
        k = s.get("spot") or "(adsız)"
        a = agg.setdefault(k, {"n": 0, "sec": 0, "coins": 0, "value": 0, "dead": 0})
        a["n"] += 1
        a["sec"] += s.get("duration", 0)
        a["coins"] += s.get("coins", 0)
        a["value"] += s.get("value_main", s.get("value_total", 0))
        a["dead"] += s.get("counts", {}).get("dead", 0)
    return agg


def session_from_slot(s, g, hours, report_base):
    """4.4: Slot değişen oturumda bir slotun geçmiş kaydı (analiz slot bazlı olsun)."""
    counts = collections.Counter()
    day = datetime.datetime.fromtimestamp(g["start"]).date()
    for e in s["events"]:
        if len(e) > 3 and e[3] in ("alarm", "valuable"):
            try:
                t = datetime.datetime.combine(day, datetime.datetime.strptime(e[0], "%H:%M:%S").time()).timestamp()
            except ValueError:
                continue
            if t < g["start"]:
                t += 86400                       # gece yarısını geçen oturum
            if g["start"] <= t < g["end"]:
                counts[e[1]] += 1
    return {
        "id": datetime.datetime.fromtimestamp(g["start"]).strftime("%Y%m%d_%H%M%S"),
        "spot": g["name"], "start": g["start"], "end": g["end"], "duration": max(1, int(g["sec"])),
        "main": s["main"], "coins": g["coins"], "gold_net": None,
        "kills": g["kills"], "mob": s.get("mob", ""),
        "value_total": g["value_total"], "value_main": g["value_main"] + _ortak_fark(s, g["start"], g["end"]),
        "items": g["items"], "counts": dict(counts), "report": report_base or "",
        "hours": hours, "prices": {k: v for k, v in (s.get("prices") or {}).items()},
        "slot_pos": [g.get("zone"), g.get("x"), g.get("y")],
        "pot_cost": g.get("pot_cost", 0),
        "pots_used": dict(g.get("pots_used") or {}), "pot_prices": dict(s.get("pot_prices") or {}),   # 4.6.6
        "item_market": dict(s.get("item_market") or {}),                                              # 4.6.9
        "member_coins": dict(g.get("member_coins") or {}),                                            # 4.8
        "ortak": _ortak_kayit(s, g["start"], g["end"]),                                               # 4.8
    }


def _ortak_recs(s, t0=None, t1=None):
    o = s.get("ortak") or {}
    return [d for d in o.get("recs") or [] if (t0 is None or d["t"] >= t0) and (t1 is None or d["t"] < t1)]


def _ortak_fark(s, t0, t1):
    """4.8: ortak dropların [t0, t1) aralığında senin kazancına etkisi (slot bazlı geçmiş kaydı)."""
    return sum(dv for t, dv in (s.get("ortak") or {}).get("fark_me") or [] if t0 <= t < t1)


def _ortak_kayit(s, t0=None, t1=None):
    """4.8: geçmiş kaydına ortak drop payları ve hesaplaşma (yoksa None)."""
    import ortak_drop
    return ortak_drop.kayit(_ortak_recs(s, t0, t1), (s.get("ortak") or {}).get("sen"))


def merge_short_slots(segs, min_sec):
    """4.8: takip içindeki slot parçalarından min_sec'ten kısa olanı komşusuna katar (önce öncekine, yoksa
    sonrakine): geçmişte 15 dk'dan kısa kayıt kalmaz, toplam coin / eşya / kazanç kaybolmaz. Ad uzun olanın adıdır."""
    out = [dict(g) for g in segs or []]
    if not min_sec:
        return out

    def merge(a, b):
        keep = a if a.get("sec", 0) >= b.get("sec", 0) else b
        m = dict(keep)
        m["start"], m["end"] = min(a["start"], b["start"]), max(a["end"], b["end"])
        for k in ("sec", "kills", "coins", "pot_cost", "value_main", "value_total"):
            m[k] = (a.get(k) or 0) + (b.get(k) or 0)
        pu = collections.Counter(a.get("pots_used") or {})
        pu.update(b.get("pots_used") or {})
        m["pots_used"] = dict(pu)
        mc = collections.Counter(a.get("member_coins") or {})            # 4.8
        mc.update(b.get("member_coins") or {})
        m["member_coins"] = dict(mc)
        items = {}
        for src in (a.get("items") or {}, b.get("items") or {}):
            for who, ctr in src.items():
                d = items.setdefault(who, collections.Counter())
                d.update(ctr)
        m["items"] = {w: dict(c) for w, c in items.items()}
        return m

    changed = True
    while changed and len(out) > 1:
        changed = False
        for i, g in enumerate(out):
            if g.get("sec", 0) < min_sec:
                j = i - 1 if i > 0 else i + 1
                lo, hi = min(i, j), max(i, j)
                out[lo:hi + 1] = [merge(out[lo], out[hi])]
                changed = True
                break
    return out


def session_from_snapshot(s, spot, report_base):
    """Durdurulan takipten geçmiş kaydı."""
    dur = max(1, int(s.get("active_sec") or ((s["ended"] or time.time()) - s["started"])))
    counts = collections.Counter()
    for e in s["events"]:
        if len(e) > 3 and (e[3] in ("alarm", "valuable")):
            counts[e[1]] += 1
    return {
        "id": datetime.datetime.fromtimestamp(s["started"]).strftime("%Y%m%d_%H%M%S"),
        "spot": (spot or "").strip(),
        "start": s["started"], "end": s["ended"] or time.time(), "duration": dur,
        "main": s["main"], "coins": s["coins"], "gold_net": s.get("gold_net"),
        "kills": s.get("kills", 0), "mob": s.get("mob", ""),
        # 4.8: kazancın = value_me (ortak kasılan slotlarda değerli dropların senin payınla)
        "value_total": s["value_total"], "value_main": s.get("value_me", s["value"].get(s["main"], s["coins"])),
        "items": {n: dict(c) for n, c in s["items"].items()},
        "counts": dict(counts), "report": report_base or "",
        "hours": s.get("hours") or [],
        "prices": {k: v for k, v in (s.get("prices") or {}).items()},
        "pot_cost": s.get("pot_cost", 0), "pots_used": dict(s.get("pots_used") or {}),
        "pot_prices": dict(s.get("pot_prices") or {}),
        "item_market": dict(s.get("item_market") or {}),
        # 4.8: parti üyelerinin coin payı (katıldığından beri) — gün / hafta özetinde 'Diğer hesaplarım' için
        "member_coins": {n: c for n, c in (s.get("coins_member") or {}).items() if c},
        "ortak": _ortak_kayit(s),                                                                     # 4.8
        "satis": dict(s.get("satis") or {}),                          # 4.8: gerçek satış fiyatları (tanesi)
    }
