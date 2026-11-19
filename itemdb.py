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
    """{ad: {"price": int, "valuable": bool, "junk": bool, "aliases": [OCR yazımları]}}
    junk (değersiz): sayılmaz, drop listesine ve rapora girmez."""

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
                           junk=it.get("junk", False))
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

    def set(self, name, price=0, valuable=False, aliases=None, old_name=None, junk=False):
        name = re.sub(r"\s+", " ", str(name)).strip()
        if not name:
            raise ValueError("Eşya adı boş olamaz")
        prev = self.items.pop(old_name, None) if old_name and old_name != name else self.items.get(name)
        al = list(aliases if aliases is not None else (prev or {}).get("aliases", []))
        try:
            price = int(price)
        except (TypeError, ValueError):
            price = 0
        self.items[name] = {"price": max(0, price), "valuable": bool(valuable) and not junk, "junk": bool(junk),
                            "aliases": [a for a in al if a and a != name]}
        return name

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


class History(object):
    """Oturum geçmişi (gecmis.json)."""

    def __init__(self, path):
        self.path = path
        self.sessions = []
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self.sessions = [s for s in data if isinstance(s, dict) and s.get("id")]
        except (OSError, ValueError):
            pass

    def save(self):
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
        self.save()

    def spots(self):
        seen = []
        for s in reversed(self.sessions):
            if s.get("spot") and s["spot"] not in seen:
                seen.append(s["spot"])
        return seen

    def by_spot(self):
        agg = collections.OrderedDict()
        for s in self.sessions:
            k = s.get("spot") or "(adsız)"
            a = agg.setdefault(k, {"n": 0, "sec": 0, "coins": 0, "value": 0, "dead": 0})
            a["n"] += 1
            a["sec"] += s.get("duration", 0)
            a["coins"] += s.get("coins", 0)
            a["value"] += s.get("value_main", s.get("value_total", 0))
            a["dead"] += s.get("counts", {}).get("dead", 0)
        return agg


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
        "value_total": s["value_total"], "value_main": s["value"].get(s["main"], s["coins"]),
        "items": {n: dict(c) for n, c in s["items"].items()},
        "counts": dict(counts), "report": report_base or "",
        "hours": s.get("hours") or [],
        "prices": {k: v for k, v in (s.get("prices") or {}).items()},
    }
