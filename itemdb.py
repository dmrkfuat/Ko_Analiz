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


# 4.8 (birleştirme): + SEVİYESİ. Oyunun mesajında eşyanın + seviyesi yazmaz ('Picked up Raptor'): drop, eşyanın
# VARSAYILAN seviyesinde sayılır ve 'price' o seviyenin fiyatıdır (silah / zırhta +1, takılarda +0). Kullanıcı bir dropu
# başka bir seviyeyle işaretlerse o drop 'Ad (+N)' etiketiyle sayılır (Tracker.set_grade). Bu etiket listede ayrı bir
# eşya DEĞİLDİR: türü (değerli / değersiz / kazanca dahil) asıl eşyanınkidir, fiyatı "lv" içindeki seviye fiyatıdır.
# Pazardaki yazım: 'Raptor (+7)'; takılarda boşluksuz 'Kekuri Ring(+1)'; +0'ın eki yoktur ('Kekuri Ring').
GRADE_RE = re.compile(r"^(.*?)\s*\(\+\s*(\d{1,2})\s*\)$")
MAX_GRADE = 15


def split_grade(label):
    """'Raptor (+7)' / 'Kekuri Ring(+1)' -> ('Raptor', 7). '+' eki yoksa (ad, None)."""
    s = re.sub(r"\s+", " ", str(label or "")).strip()
    if not s.endswith(")"):
        return s, None
    m = GRADE_RE.match(s)
    if m and m.group(1).strip() and int(m.group(2)) <= MAX_GRADE:
        return m.group(1).strip(), int(m.group(2))
    return s, None


def grade_label(base, level, bg=1):
    """Bir eşyanın + seviyeli etiketi. Varsayılan seviyenin (bg) eki yazılmaz ('Raptor'); diğerleri 'Raptor (+7)'."""
    return base if level is None or int(level) == int(bg) else "%s (+%d)" % (base, int(level))


def parse_levels(text):
    """'5=27m, 7=120m' / '+5 27m; +7 120m' -> {5: 27000000, 7: 120000000}. Okunamayan parça ValueError."""
    out = {}
    for part in re.split(r"[,;\n]", text or ""):
        p = part.strip()
        if not p:
            continue
        m = re.match(r"^\+?\s*(\d{1,2})\s*(?:=|:|\s|$)\s*(.*)$", p)
        if not m or int(m.group(1)) > MAX_GRADE:
            raise ValueError("Seviye fiyatı anlaşılamadı: %s (ör. 5=27m, 7=120m)" % p)
        t = m.group(2).strip()
        out[int(m.group(1))] = 0 if t in ("", "?", "-", "—") else parse_price(t)      # fiyatsız: '7' / '7=?'
    return out


def price_text(p):
    """parse_price'ın birebir geri okuduğu en kısa yazım: 27000000 -> '27m', 1350000 -> '1m 350k', 1234 -> '1234'."""
    p = int(p or 0)
    if p and p % 1000000 == 0:
        return "%dm" % (p // 1000000)
    if p and p % 1000 == 0:
        return "%dk" % (p // 1000) if p < 1000000 else "%dm %dk" % (p // 1000000, p % 1000000 // 1000)
    return str(p)


def levels_text(levels):
    """{5: 27000000, 7: 0} -> '5=27m, 7' (parse_levels geri okur; fiyatı girilmemiş seviye yalnız numarasıyla)."""
    return ", ".join(("%d=%s" % (k, price_text(p))) if p else "%d" % k for k, p in sorted((levels or {}).items()))


class ItemDB(object):
    """{ad: {"price": int, "valuable": bool, "junk": bool, "aliases": [OCR yazımları], "noearn": bool,
           "lv": {"7": fiyat}, "bg": 0}}
    junk (değersiz): sayılmaz, drop listesine ve rapora girmez.
    noearn (4.8, kazanca dahil değil): drop listesinde görünür ama tahmini kazanca / rapora değer katmaz.
    lv (4.8): + seviyesi fiyatları {seviye: fiyat}; 0 = o seviye kullanılıyor ama fiyatı girilmedi (pazardan sorulur,
    bulunana dek varsayılan seviyenin fiyatı sayılır). bg (4.8): eşyanın düştüğü (varsayılan) seviye, 0 / 1; yalnız
    kullanıcı pazardan öğrenilenden / varsayılandan FARKLI seçtiyse yazılır. Pazardan öğrenilen değer dosyaya
    yazılmaz, bellekte durur (auto_bg): pazar turu esyalar.json'u değiştirmez.
    noearn / lv / bg yalnız yerel tercihtir: ortak listeye (fiyat PR'ı) gönderilmez, sunucu eşitlemesi ezmez."""

    EXTRA = ("lv", "bg")            # set() eşyayı yeniden yazarken korunan ek alanlar

    def __init__(self, path=None):
        self.path = path
        self.items = collections.OrderedDict()
        self.auto_bg = {}           # 4.8: pazardan öğrenilen düşen seviye {ad: 0 | 1} (kaydedilmez)

    @classmethod
    def load(cls, path, seed_names=()):
        db = cls(path)
        data = None
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, TypeError):     # TypeError: yol verilmedi (path=None): yerleşik adlarla başlanır
            pass
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            for it in data["items"]:
                if isinstance(it, dict) and it.get("name"):
                    # 4.8 (birleştirme): Engin'in ko_analiz eşya dosyası da okunur: 'track' (kazanç dışı) = bizde 'noearn'
                    nm = db.set(it["name"], it.get("price", 0), it.get("valuable", False), it.get("aliases", []),
                                junk=it.get("junk", False), noearn=bool(it.get("noearn", it.get("track", False))))
                    if it.get("bg") in (0, 1) and not isinstance(it.get("bg"), bool):   # 4.8: + seviyesi alanları
                        db.items[nm]["bg"] = int(it["bg"])
                    if isinstance(it.get("lv"), dict):
                        db.set_levels(nm, it["lv"])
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
        for k in self.EXTRA:                           # 4.8: + seviyesi alanları düzenlemede / ad değişiminde kalır
            if prev and k in prev:
                self.items[name][k] = prev[k]
        return name

    # ---------------------------------------------------- 4.8: + seviyesi
    def resolve(self, label):
        """Etiket -> (listedeki asıl ad, + seviyesi | None). 'Raptor (+7)' listede kendi adıyla yoksa 'Raptor'un 7.
        seviyesidir; listede olmayan / eki olmayan etiket olduğu gibi döner."""
        if label in self.items or not str(label or "").endswith(")"):
            return label, None
        base, lv = split_grade(label)
        if lv is not None and base in self.items:
            return base, lv
        return label, None

    def _base(self, label):
        return self.items.get(self.resolve(label)[0]) or {}

    def base_grade(self, name):
        """Eşyanın düştüğü (işaretlenmemiş dropun sayıldığı) + seviyesi: 0 (takılar, seviyesiz eşyalar) ya da 1.
        Kullanıcının seçimi; yoksa pazardan öğrenilen; o da yoksa 1."""
        bg = (self.items.get(name) or {}).get("bg")
        return bg if bg in (0, 1) else self.auto_bg.get(name, 1)

    def _drop_base_level(self, name):
        """Düşen seviye 'price' alanıdır: seviye fiyatlarında o seviyenin ayrı kaydı kalmaz."""
        v = self.items[name]
        lv = v.get("lv")
        if lv:
            lv.pop(str(self.base_grade(name)), None)
            if not lv:
                del v["lv"]

    def set_base_grade(self, name, bg):
        """Kullanıcı düşen seviyeyi seçti (0 / 1). Pazardan öğrenilenle / varsayılanla aynıysa dosyaya yazılmaz.
        Değiştiyse True."""
        v = self.items.get(name)
        if v is None or bg not in (0, 1) or self.base_grade(name) == bg:
            return False
        if bg == self.auto_bg.get(name, 1):
            v.pop("bg", None)
        else:
            v["bg"] = bg
        self._drop_base_level(name)
        return True

    def learn_base_grade(self, name, bg):
        """Pazardan öğrenilen düşen seviye (düz adıyla ilanı olan eşya 0, yalnız '(+1)' ile bulunan 1). Dosyaya
        yazılmaz; kullanıcının seçimi varsa o geçerli kalır. Geçerli değer değiştiyse True."""
        if name not in self.items or bg not in (0, 1):
            return False
        old = self.base_grade(name)
        self.auto_bg[name] = bg
        if self.base_grade(name) == old:
            return False
        self._drop_base_level(name)
        return True

    def levels(self, name):
        """{seviye: fiyat} (fiyat 0: kullanılıyor ama fiyatı girilmedi), seviye sırasıyla."""
        lv = (self.items.get(name) or {}).get("lv") or {}
        return collections.OrderedDict((int(k), int(lv[k] or 0)) for k in sorted(lv, key=int))

    def set_levels(self, name, levels):
        """Seviye fiyatlarının tamamını yazar: {seviye: fiyat}. Varsayılan seviye 'price' alanıdır (buraya yazılmaz)."""
        v = self.items.get(name)
        if v is None:
            return
        out, bg = {}, self.base_grade(name)
        for k, p in (levels or {}).items() if isinstance(levels, dict) else ():
            try:
                k, p = int(k), max(0, int(p or 0))
            except (TypeError, ValueError):
                continue
            if 0 <= k <= MAX_GRADE and k != bg:
                out[str(k)] = p
        if out:
            v["lv"] = out
        else:
            v.pop("lv", None)

    def want_level(self, name, level):
        """Bir dropa işaretlenen seviye: fiyatı girilmemişse 0 ile kaydedilir (pazardan sorulsun, Eşyalar'da görünsün).
        Yeni kayıt eklendiyse True."""
        v = self.items.get(name)
        if v is None or level is None or not 0 <= int(level) <= MAX_GRADE or int(level) == self.base_grade(name):
            return False
        lv = v.setdefault("lv", {})
        if str(int(level)) in lv:
            return False
        lv[str(int(level))] = 0
        return True

    def level_price(self, label):
        """'Ad (+N)' için GİRİLMİŞ seviye fiyatı; yoksa (ya da N varsayılan seviyeyse) None: o zaman 'price' sayılır."""
        base, lv = self.resolve(label)
        if lv is None:
            return None
        p = ((self.items.get(base) or {}).get("lv") or {}).get(str(lv))
        return int(p) if p else None

    def level_labels(self, valuable=False):
        """Kullanılan seviye etiketleri ['Raptor (+7)', ...]; valuable: yalnız Değerli eşyalarınkiler (pazar sorgusu)."""
        out = []
        for n in sorted(self.items, key=str.lower):
            v = self.items[n]
            if valuable and not v.get("valuable"):
                continue
            out += ["%s (+%d)" % (n, k) for k in self.levels(n)]
        return out

    def noearn(self, name):
        """4.8: kazanca dahil değil mi (Eşyalar sekmesindeki düğme). 'Ad (+N)' için asıl eşyanınki."""
        return bool(self._base(name).get("noearn", False))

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
        """Birim fiyat. 'Ad (+N)' için girilmiş seviye fiyatı; girilmemişse varsayılan seviyenin fiyatı."""
        v = self.items.get(name)
        if v is not None:
            return v.get("price", 0)
        p = self.level_price(name)
        return p if p is not None else self._base(name).get("price", 0)

    def valuable(self, name):
        return self._base(name).get("valuable", False)

    def junk(self, name):
        return self._base(name).get("junk", False)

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


def seed_from_bundle(path, bundle_dir, base_path=None):
    """4.8: exe'ye gömülü ortak eşya listesiyle ilk kurulum. Yerel esyalar.json yoksa ve bundle_dir'de bir tane varsa
    oraya yazılır; aynı liste eşitleme tabanı (esyalar_sunucu.json) olarak da yazılır ki ilk eşitleme üç yollu olsun
    (derlemeden sonra depoda değişen fiyat / işaretler de gelir). Eskiden yalnız exe ile açan 11 yerleşik adla
    başlıyor, ilk eşitleme de onların değerli / değersiz işaretini almıyordu (ör. Kekuri Ring değerli gelmiyordu).
    Var olan dosyalara dokunulmaz; gömülü liste bozuksa eski yol (yerleşik adlar) işler. True = liste yazıldı."""
    if not path or not bundle_dir or os.path.exists(path):
        return False
    src = os.path.join(bundle_dir, "esyalar.json")
    try:
        if os.path.abspath(src) == os.path.abspath(path) or not os.path.isfile(src):
            return False
        with open(src, encoding="utf-8-sig") as f:
            data = json.load(f)
        if not parse_items_json(data):
            return False
        _atomic_write(path, data)
        if base_path and not os.path.exists(base_path):
            _atomic_write(base_path, data)
        return True
    except (OSError, ValueError):
        return False


def _session_compat(s):
    """4.8 (birleştirme): Engin'in ko_analiz geçmiş kaydı (gecmis.json) da okunur: kesilen mob 'mobs' -> 'kills', pot
    masrafı 'cost_coin' -> 'pot_cost'. Bizim kayıtlarda bu alanlar zaten var: dokunulmaz."""
    if "kills" not in s and isinstance(s.get("mobs"), (int, float)) and not isinstance(s.get("mobs"), bool):
        s["kills"] = int(s["mobs"])
    if "pot_cost" not in s and isinstance(s.get("cost_coin"), (int, float)) and not isinstance(s.get("cost_coin"), bool):
        s["pot_cost"] = int(s["cost_coin"])
    return s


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
                return [_session_compat(s) for s in data if isinstance(s, dict) and s.get("id")]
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
        # 4.8: kayıt numarası oturumun başladığı saniyedir ve tekildir (dosyayla birleştirme de buna dayanır). Aynı
        # numaralı kayıt varsa yenisi onun yerine geçer: çift numara Geçmiş tablosunu çizerken hata verdiriyordu.
        self.sessions = [x for x in self.sessions if x.get("id") != s.get("id")]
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

    def spot_avg(self, spot, min_sec=600):
        """4.8 (birleştirme): bu spotun geçmiş ortalaması: (kazanç / saat, oturum sayısı). En az min_sec süren
        oturumlar sayılır (birkaç dakikalık denemeler ortalamayı bozmasın)."""
        key = (spot or "").strip().casefold()
        val = sec = n = 0
        for s in self.sessions:
            if key and (s.get("spot") or "").strip().casefold() == key and (s.get("duration") or 0) >= min_sec:
                val += s.get("value_main", s.get("value_total", 0)) or 0
                sec += s["duration"]
                n += 1
        return (val * 3600.0 / sec if sec else 0.0), n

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
        "tl_rate": s.get("tl_rate"),                                  # 4.8: o günkü TL karşılığı (1 coin kaç TL)
    }
