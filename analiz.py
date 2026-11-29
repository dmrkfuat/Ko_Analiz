"""4.6: Geçmiş kayıtlarından slot karşılaştırması, drop şansı, gün / hafta özetleri.
Arayüzden bağımsız, saf fonksiyonlar (test edilebilir). Bir oturum kaydı itemdb.session_from_* biçimindedir."""
import os, datetime, collections

import core
import metinler

DAYS = metinler.DAYS


# ------------------------------------------------------------------ 4.8: Geçmiş / Analiz ortak filtre
PERIODS = (("1", "Bugün"), ("7", "Son 7 gün"), ("30", "Son 30 gün"), ("all", "Tümü"))
ALL_SPOTS = "Tüm spotlar"


def period_start(period, now=None):
    """'1' = bugün 00:00, '7' / '30' = son N gün, 'all' = 0."""
    now = now or datetime.datetime.now().timestamp()
    if period == "all":
        return 0
    if period == "1":
        return datetime.datetime.combine(datetime.date.fromtimestamp(now), datetime.time()).timestamp()
    return now - int(period) * 86400


def spot_of(s):
    return s.get("spot") or "(adsız)"


def filter_sessions(sessions, period="all", spot=ALL_SPOTS, query="", now=None):
    """Geçmiş ve Analiz sekmelerinin ortak filtresi: dönem, spot, eşya / mob / spot araması."""
    lim = period_start(period, now)
    q = (query or "").casefold()
    out = []
    for s in sessions:
        if s.get("start", 0) < lim:
            continue
        if spot and spot != ALL_SPOTS and spot_of(s) != spot:
            continue
        if q and q not in (s.get("mob") or "").casefold() and q not in (s.get("spot") or "").casefold() and not any(
                q in lab.casefold() for d in (s.get("items") or {}).values() for lab in d):
            continue
        out.append(s)
    return out


def only_party(sessions, party):
    """Oturum kopyaları: eşyalar ve saatlik eşyalar yalnız 'Parti üyeleri' ayarındakiler + oturumun ana karakteri
    (bozuk okunan adlar 'yvemos', 'RES' analizde görünmez). party boşsa dokunulmaz."""
    party = {n.casefold() for n in party or ()}
    if not party:
        return list(sessions)
    out = []
    for s in sessions:
        ok = party | {str(s.get("main", "")).casefold()}
        s2 = dict(s)
        s2["items"] = {k: v for k, v in (s.get("items") or {}).items() if k.casefold() in ok}
        s2["hours"] = [dict(h, items={k: v for k, v in (h.get("items") or {}).items() if k.casefold() in ok})
                       for h in (s.get("hours") or [])]
        out.append(s2)
    return out


def who_names(sessions, party, main_name=""):
    """Analiz 'Kişi' listesindeki diğer karakterler: ayardaki parti üyeleri (yoksa en az 3 eşyası olan, rakamsız adlar)."""
    mains = {str(s.get("main", "")).casefold() for s in sessions} | {str(main_name or "").casefold()}
    if party:
        good = [n for n in party if n.casefold() not in mains]
    else:
        names = collections.Counter()
        for s in sessions:
            for k, d in (s.get("items") or {}).items():
                names[k] += sum(d.values())
        good = [n for n, c in names.items() if c >= 3 and not any(ch.isdigit() for ch in n)]
    return sorted(good, key=str.casefold)


# ------------------------------------------------------------------ 4.8: Geçmiş sekmesi satırı ve ayrıntısı
EVENT_SHORT = (("dead", "ölüm"), ("dc", "DC"), ("can", "can"), ("degerli", "değerli"))


def session_row(s):
    """Geçmiş tablosu satırı: raporun yazdığı değerler (kazanç = senin tahmini kazancın, pot = masraf)."""
    dur = max(1, s.get("duration", 1))
    val = s.get("value_main", s.get("value_total", 0)) or 0
    pot = s.get("pot_cost", 0) or 0
    c = s.get("counts") or {}
    return {"dur": dur, "coins": s.get("coins", 0) or 0, "value": val, "pot": pot, "net": val - pot,
            "net_h": (val - pot) * 3600.0 / dur, "kills": s.get("kills", 0) or 0,
            "events": ", ".join("%d %s" % (c[k], v) for k, v in EVENT_SHORT if c.get(k))}


def rows_total(rows):
    """Seçili / listelenen satırların toplamı."""
    t = {"n": len(rows), "dur": 0, "coins": 0, "value": 0, "pot": 0, "net": 0, "kills": 0}
    for r in rows:
        for k in ("dur", "coins", "value", "pot", "net", "kills"):
            t[k] += r[k]
    t["net_h"] = t["net"] * 3600.0 / t["dur"] if t["dur"] else 0
    return t


def signed(v):
    """'+3M 169K' / '−354K' (eksi işareti ayrı: '~−354K' gibi çift işaret çıkmasın)."""
    return ("+" if v >= 0 else "−") + core.fmt_coin(abs(v))


def item_then_price(label, s):
    """Oturumun kendi kaydındaki birim fiyat: o günkü pazar fiyatı, yoksa o günkü liste fiyatı (bilinmiyorsa 0)."""
    return (s.get("item_market") or {}).get(label) or (s.get("prices") or {}).get(label, 0) or 0


# olay rengi (ayrıntı panelindeki çipler): kırmızı = tehlike, sarı = uyarı, altın = değerli drop
EVENT_TONE = {"dead": "neg", "can": "neg", "kendi_can": "neg", "oyun": "neg", "dc": "amber", "degerli": "gold"}


def session_detail(s, price_fn, top=8):
    """Geçmiş sekmesindeki ayrıntı paneli. price_fn(ad, oturum) BUGÜNKÜ birim fiyatı verir (None = değersiz):
    değerli eşyalar ve kazanç bugünkü fiyatla hesaplanır, rapordaki / o günkü değer yanında yazılır.
    Dönüş: [(düzen, [(metin, etiket), …])] — düzen: 'txt' | 'kv' (ad ⇥ değer) | 'tbl' (ad ⇥ adet ⇥ değer) |
    'sub' (girintili alt satır). Etiketler arayüzde renge çevrilir: title, sub, sec_b/g/gold/r/a, k, v, me, pos,
    neg, gold, cyan, amber, m."""
    r = session_row(s)
    hrs = r["dur"] / 3600.0
    a = datetime.datetime.fromtimestamp(s.get("start", 0))
    b = datetime.datetime.fromtimestamp(s.get("end") or s.get("start", 0) + r["dur"])
    main = s.get("main")
    items = s.get("items") or {}
    L = []

    def add(kind, *segs):
        L.append((kind, [x for x in segs if x and x[0]]))

    def sec(title, tone):
        L.append(("txt", []))
        add("txt", (title, "sec_" + tone))    # büyük harfle verilir (Python upper() Türkçe i/İ bilmez)

    def tone(v):
        return "pos" if v >= 0 else "neg"

    add("txt", (s.get("spot") or "(adsız spot)", "title"))
    add("txt", ("%s – %s" % (a.strftime("%d.%m.%Y %H:%M"), b.strftime("%H:%M" if a.date() == b.date() else "%d.%m %H:%M")),
                "sub"), ("   ", ""), (core._hms(r["dur"]), "cyan"),
        (("   " + s["mob"]) if s.get("mob") and s["mob"] != s.get("spot") else "", "m"))

    # --- özet: kazanç bugünkü fiyatla (coin + senin eşyaların); rapordaki değer farklıysa yanında
    coin_ok_val = (s.get("coins", 0) or 0) + sum(c * (price_fn(l, s) or 0) for l, c in (items.get(main) or {}).items())
    val_now = coin_ok_val if items.get(main) else r["value"]
    # 4.8: ortak kasılan slotta değerli drop partideki kişilere pay edildi: kazancın payınla (o günkü değerle)
    ort = s.get("ortak") or None
    my_net = ((ort.get("kisiler") or {}).get(ort.get("sen")) or [0, 0, 0])[2] if ort else 0
    if ort and items.get(main):
        val_now += my_net
    net = val_now - r["pot"]
    sec("ÖZET", "b")
    if r["kills"]:
        add("kv", ("Mob", "k"), ("\t", ""), (core.fmt_int(r["kills"]), "v"),
            ("   saatte ~%d" % round(r["kills"] / hrs), "m"))
    add("kv", ("Coin", "k"), ("\t", ""), (core.fmt_coin(r["coins"]), "gold"),
        ("   saatte ~%s" % core.fmt_coin(r["coins"] / hrs), "m"))
    add("kv", ("Kazancın", "k"), ("\t", ""), (core.fmt_coin(val_now), "pos"),
        ("   saatte ~%s" % core.fmt_coin(val_now / hrs), "m"),
        ("   (raporda %s)" % core.fmt_coin(r["value"]) if abs(val_now - r["value"]) >= 1000 else "", "m"))
    if ort:
        mk = (ort.get("kisiler") or {}).get(ort.get("sen")) or [0, 0, 0]
        add("kv", ("Ortak drop", "k"), ("\t", ""), (signed(my_net), tone(my_net)),
            ("   payın %s · elinde %s (kazancına dahil)" % (core.fmt_coin(mk[0]), core.fmt_coin(mk[1])), "m"))
    if r["pot"]:
        add("kv", ("Pot", "k"), ("\t", ""), ("−" + core.fmt_coin(r["pot"]), "neg"))
    add("kv", ("Net", "k"), ("\t", ""), (signed(net), tone(net)), ("   saatte %s" % signed(net / hrs), tone(net)))
    if s.get("gold_net") is not None:
        add("kv", ("Altın net", "k"), ("\t", ""), (signed(s["gold_net"]), tone(s["gold_net"])))

    # --- kişi başı drop (bugünkü fiyatla)
    whos = []
    for who, d in items.items():
        n = sum(d.values())
        v = sum(c * (price_fn(l, s) or 0) for l, c in d.items())
        if n:
            whos.append((v, n, who))
    if whos:
        sec("DROP'LAR · KİŞİ BAŞI", "g")
        for v, n, who in sorted(whos, key=lambda x: (x[2] != main, -x[0], x[2].casefold())):
            add("tbl", (who + ("  (sen)" if who == main else ""), "me" if who == main else "v"), ("\t", ""),
                ("%d eşya" % n, "m"), ("\t", ""), ("~" + core.fmt_coin(v) if v else "—", "gold" if v else "m"))

    # --- en değerli droplar: bugünkü birim fiyat; o günkü fiyattan farklıysa ok ile
    best = collections.OrderedDict()
    for who, d in items.items():
        for l, c in d.items():
            p = price_fn(l, s) or 0
            if p:
                e = best.setdefault(l, [0, p, set()])
                e[0] += c
                e[2].add(who)
    best = sorted(best.items(), key=lambda x: -x[1][0] * x[1][1])[:top]
    if best:
        sec("EN DEĞERLİ DROPLAR · BUGÜNKÜ FİYAT", "gold")
        for l, (c, p, whos_) in best:
            add("tbl", (l, "gold"), ("\t", ""), ("×%d" % c, "v"), ("\t", ""), ("~" + core.fmt_coin(c * p), "gold"))
            then = item_then_price(l, s)
            diff = []
            if then and abs(then - p) >= max(1000, p * 0.02):
                diff = [("   o gün %s " % core.fmt_coin(then), "m"), ("▲" if p > then else "▼", "pos" if p > then else "neg")]
            add("sub", ("birim %s" % core.fmt_coin(p), "m"), *(diff + [
                ("   " + ", ".join(sorted(whos_, key=lambda x: (x != main, x.casefold()))), "cyan")]))

    # --- 4.8: ortak droplar: kişilere eşit pay ve hesaplaşma (o günkü değerle)
    if ort and ort.get("drops"):
        sen = ort.get("sen")
        sec("ORTAK DROPLAR · PAY", "p")
        for t, kim, esya, deger, pays, pay in ort["drops"]:
            add("tbl", ("%s → %s" % (kim, esya), "gold"), ("\t", ""), ("%d kişi" % len(pays), "m"), ("\t", ""),
                ("~" + core.fmt_coin(pay), "gold"))
            add("sub", (datetime.datetime.fromtimestamp(t).strftime("%H:%M"), "m"),
                ("   değer %s" % core.fmt_coin(deger), "m"))
        for kisi, (pay, elinde, knet) in (ort.get("kisiler") or {}).items():
            add("tbl", (kisi + ("  (sen)" if kisi == sen else ""), "me" if kisi == sen else "v"), ("\t", ""),
                ("payı " + core.fmt_coin(pay), "m"), ("\t", ""),
                ("alacak " + core.fmt_coin(knet) if knet > 0 else ("borç " + core.fmt_coin(-knet) if knet < 0 else "denk"),
                 "pos" if knet > 0 else ("neg" if knet < 0 else "m")))
        for a_, b_, m_ in ort.get("aktarim") or []:
            add("sub", ("%s → %s" % (a_ + (" (sen)" if a_ == sen else ""), b_ + (" (sen)" if b_ == sen else "")), "cyan"),
                ("   " + core.fmt_coin(m_), "gold"))

    # --- potlar (o oturumdaki fiyatla: masraf o gün yapıldı)
    used = [(k, n) for k, n in (s.get("pots_used") or {}).items() if n]
    if used:
        pr = {k.lower(): v for k, v in (s.get("pot_prices") or {}).items()}
        sec("POTLAR", "r")
        for k, n in sorted(used, key=lambda x: -x[1] * pr.get(x[0].lower(), 0)):
            cost = n * pr.get(k.lower(), 0)
            add("tbl", (k, "v"), ("\t", ""), ("×%d" % n, "m"), ("\t", ""), ("−" + core.fmt_coin(cost) if cost else "—",
                                                                         "neg" if cost else "m"))

    # --- olaylar: renkli çipler
    c = s.get("counts") or {}
    ev = [(k, v) for k, v in core.EVENT_KINDS.items() if c.get(k)]
    sec("OLAYLAR", "a")
    if ev:
        segs = []
        for i, (k, v) in enumerate(ev):
            segs += [(" · " if i else "", "m"), ("%d %s" % (c[k], v), EVENT_TONE.get(k, "amber"))]
        add("txt", *segs)
    else:
        add("txt", ("uyarı yok", "pos"))
    return L


# ------------------------------------------------------------------ 4.8: Analiz sekmesi özeti ve gün / hafta
def overview(sessions, who, price_fn, last=20):
    """Analiz özeti: toplamlar, oturum başına kazanç / saat (son 'last'), en çok kazandıran eşyalar, günün saati."""
    d = {"n": len(sessions), "sec": 0, "coins": 0, "value": 0, "pot": 0, "items": {}, "per_ses": [],
         "hod": [[0.0, 0.0] for _ in range(24)], "with_hours": 0}
    for s in sorted(sessions, key=lambda x: x.get("start", 0)):
        coin, val, _n, pot = session_value(s, who, price_fn)
        for g in items_for(s, who)[0]:
            for label, c in g.items():
                p = price_fn(label, s)
                if p is None:
                    continue
                it = d["items"].setdefault(label, [0, 0])
                it[0] += c
                it[1] += c * p
        dur = max(60, s.get("duration", 0))
        d["sec"] += dur
        d["coins"] += coin
        d["value"] += coin + val
        d["pot"] += pot
        d["per_ses"].append((s.get("start", 0), (coin + val) * 3600.0 / dur))
        hours = s.get("hours") or []
        if hours:
            d["with_hours"] += 1
            _g, coin_ok = items_for(s, who)
            span = max(1.0, s.get("end", s["start"]) - s["start"])
            for i, h in enumerate(hours):
                cover = max(0.05, min(1.0, (span - i * 3600) / 3600.0))
                hv = h.get("coin", 0) if coin_ok else 0
                for k, dd in (h.get("items") or {}).items():
                    if _hour_matches(k, who, s):
                        for label, c in dd.items():
                            p = price_fn(label, s)
                            if p:
                                hv += c * p
                hh = datetime.datetime.fromtimestamp(s["start"] + i * 3600).hour
                d["hod"][hh][0] += hv
                d["hod"][hh][1] += cover
    d["per_ses"] = d["per_ses"][-last:]
    d["net"] = d["value"] - d["pot"]
    return d


def period_rows(sessions, who, price_fn, kind="day"):
    """Gün ya da hafta (pazartesi–pazar) başına toplamlar, yeniden eskiye; yalnız oturum olan dönemler."""
    keys = collections.OrderedDict()
    for s in sessions:
        day = datetime.date.fromtimestamp(s.get("start", 0))
        k = day if kind == "day" else day - datetime.timedelta(days=day.weekday())
        keys[k] = True
    out = []
    for k in sorted(keys, reverse=True):
        t0, t1 = day_bounds(k) if kind == "day" else week_bounds(k)
        d = period_summary(sessions, t0, t1, who, price_fn)
        if kind == "day":
            label = "%s %s" % (k.strftime("%d.%m"), DAYS[k.weekday()])
        else:
            label = "%s – %s" % (k.strftime("%d.%m"), (k + datetime.timedelta(days=6)).strftime("%d.%m"))
        hrs = d["sec"] / 3600.0
        out.append({"label": label, "start": t0, "n": d["n"], "sec": d["sec"], "kills": d["kills"], "value": d["value"],
                    "pot": d["pot"], "net": d["net"], "net_h": d["net"] / hrs if hrs else 0})
    return out


def items_for(s, who):
    """Seçilen kişi için oturumdaki eşya sözlükleri ve coin'in sayılıp sayılmayacağı.
    who: 'Ben' | 'Tüm parti' | karakter adı."""
    items = s.get("items") or {}
    if who == "Ben":
        return [items.get(s.get("main"), {})], True
    if who == "Tüm parti":
        return list(items.values()), True
    return ([v for k, v in items.items() if k.casefold() == who.casefold()],
            who.casefold() == str(s.get("main", "")).casefold())


def _hour_matches(k, who, s):
    return who == "Tüm parti" or (who == "Ben" and k == s.get("main")) or k.casefold() == who.casefold()


def session_value(s, who, price_fn):
    """(coin, eşya değeri, eşya adedi, pot masrafı) — price_fn(ad, oturum) -> fiyat | None (değersiz)."""
    groups, coin_ok = items_for(s, who)
    coin = s.get("coins", 0) if coin_ok else 0
    val = n = 0
    for d in groups:
        for label, c in d.items():
            p = price_fn(label, s)
            if p is None:
                continue
            n += c
            val += c * (p or 0)
    pot = s.get("pot_cost", 0) if coin_ok else 0
    return coin, val, n, pot


def slot_table(sessions, who, price_fn):
    """Slot (spot) başına saatlik ortalamalar. Satırlar net kazanç / saate göre büyükten küçüğe.
    best_hour: o slotta en çok kazandıran günün saati (en az 1 saatlik veri varsa) -> (saat, kazanç/sa)."""
    agg = collections.OrderedDict()
    for s in sorted(sessions, key=lambda x: x.get("start", 0)):
        name = s.get("spot") or "(adsız)"
        a = agg.setdefault(name, {"slot": name, "sessions": 0, "sec": 0.0, "kills": 0, "coins": 0, "value": 0,
                                  "drops": 0, "pot": 0, "ks": 0, "mobs": collections.Counter(),
                                  "hod": [[0.0, 0.0] for _ in range(24)], "last": 0})
        coin, val, n, pot = session_value(s, who, price_fn)
        dur = max(60, s.get("duration", 0))
        a["sessions"] += 1
        a["sec"] += dur
        a["kills"] += s.get("kills", 0) or 0
        a["coins"] += coin
        a["value"] += coin + val
        a["drops"] += n
        a["pot"] += pot
        a["ks"] += (s.get("counts") or {}).get("yabanci", 0)
        a["last"] = max(a["last"], s.get("start", 0))
        if s.get("mob"):
            a["mobs"][s["mob"]] += s.get("kills", 0) or 1
        _, coin_ok = items_for(s, who)
        hours = s.get("hours") or []
        span = max(1.0, s.get("end", s.get("start", 0)) - s.get("start", 0))
        for i, h in enumerate(hours):
            cover = max(0.05, min(1.0, (span - i * 3600) / 3600.0))
            hv = h.get("coin", 0) if coin_ok else 0
            for k, d in (h.get("items") or {}).items():
                if _hour_matches(k, who, s):
                    for label, c in d.items():
                        p = price_fn(label, s)
                        if p:
                            hv += c * p
            hh = datetime.datetime.fromtimestamp(s["start"] + i * 3600).hour
            a["hod"][hh][0] += hv
            a["hod"][hh][1] += cover
    rows = []
    for a in agg.values():
        hrs = a["sec"] / 3600.0
        best = None
        for hh, (v, cov) in enumerate(a["hod"]):
            if cov >= 1.0 and (best is None or v / cov > best[1]):
                best = (hh, v / cov)
        rows.append({"slot": a["slot"], "sessions": a["sessions"], "sec": int(a["sec"]),
                     "kills_h": a["kills"] / hrs, "coin_h": a["coins"] / hrs, "drops_h": a["drops"] / hrs,
                     "value_h": a["value"] / hrs, "net_h": (a["value"] - a["pot"]) / hrs, "pot_h": a["pot"] / hrs,
                     "ks_h": a["ks"] / hrs, "ks": a["ks"], "value": a["value"], "pot": a["pot"],
                     "mob": a["mobs"].most_common(1)[0][0] if a["mobs"] else "", "best_hour": best, "last": a["last"]})
    rows.sort(key=lambda r: -r["net_h"])
    return rows


def drop_table(sessions, who, price_fn):
    """Mob başına drop şansı: {mob: {"kills", "sec", "items": [(ad, adet, fiyat)]}} (fiyatı yüksek olan önce).
    Mob sayısı senin kestiklerin (parti üyelerinin kestikleri okunamıyor)."""
    out = {}
    for s in sessions:
        kills = s.get("kills", 0) or 0
        mob = s.get("mob") or ""
        if kills <= 0 or not mob:
            continue
        m = out.setdefault(mob, {"kills": 0, "sec": 0.0, "ctr": collections.Counter(), "price": {}})
        m["kills"] += kills
        m["sec"] += max(60, s.get("duration", 0))
        groups, _ = items_for(s, who)
        for d in groups:
            for label, c in d.items():
                p = price_fn(label, s)
                if p is None:
                    continue
                m["ctr"][label] += c
                m["price"][label] = p or 0
    for mob, m in out.items():
        m["items"] = sorted(((l, n, m["price"][l]) for l, n in m["ctr"].items()), key=lambda x: (-x[2], -x[1]))
        del m["ctr"], m["price"]
    return out


def rare_interval(table, mob, min_value, valuable_fn=None, min_count=5):
    """Bu mobda değerli drop (fiyatı >= min_value ya da 'değerli' işaretli) ortalama kaç sn'de bir düşüyor.
    Yeterli veri yoksa None."""
    m = table.get(mob)
    if not m:
        return None
    n = sum(c for l, c, p in m["items"] if (min_value and p >= min_value) or (valuable_fn and valuable_fn(l)))
    if n < min_count:
        return None
    return m["sec"] / float(n)


def item_rate(sessions, label, mob=None):
    """4.8: geçmiş oturumlarda (mob verilirse yalnız o mobdakiler) bu eşya parti genelinde kaç kez düştü ve o
    oturumlarda kaç mob kesildi: (mob, adet)."""
    kills = n = 0
    for s in sessions:
        if mob and (s.get("mob") or "") != mob:
            continue
        k = int(s.get("kills") or 0)
        if not k:
            continue
        kills += k
        n += sum(int((d or {}).get(label, 0)) for d in (s.get("items") or {}).values())
    return kills, n


def is_rare(label, price, min_value, valuable_fn=None):
    return bool((min_value and (price or 0) >= min_value) or (valuable_fn and valuable_fn(label)))


# ------------------------------------------------------------------ gün / hafta özeti
def period_summary(sessions, t0, t1, who, price_fn):
    """[t0, t1) arasında BAŞLAYAN oturumların toplamı."""
    ses = [s for s in sessions if t0 <= s.get("start", 0) < t1]
    d = {"n": len(ses), "sec": 0, "coins": 0, "value": 0, "pot": 0, "kills": 0, "drops": 0, "ks": 0,
         "items": collections.Counter(), "item_val": {}, "days": collections.OrderedDict(),
         "pot_items": collections.OrderedDict()}          # 4.6.6: pot adı -> [adet, masraf]
    day = datetime.date.fromtimestamp(t0)
    while datetime.datetime.combine(day, datetime.time()).timestamp() < t1:
        d["days"][day] = [0, 0]
        day += datetime.timedelta(days=1)
    for s in ses:
        coin, val, n, pot = session_value(s, who, price_fn)
        dur = max(60, s.get("duration", 0))
        d["sec"] += dur
        d["coins"] += coin
        d["value"] += coin + val
        d["pot"] += pot
        d["kills"] += s.get("kills", 0) or 0
        d["drops"] += n
        d["ks"] += (s.get("counts") or {}).get("yabanci", 0)
        if pot:                                   # 4.6.6: masrafı düşülen oturumların pot dökümü
            pr = {k.lower(): v for k, v in (s.get("pot_prices") or {}).items()}
            for k, n in (s.get("pots_used") or {}).items():
                if n:
                    e = d["pot_items"].setdefault(k, [0, 0])
                    e[0] += n
                    e[1] += n * pr.get(k.lower(), 0)
        dd = d["days"].setdefault(datetime.date.fromtimestamp(s["start"]), [0, 0])
        dd[0] += coin + val - pot
        dd[1] += dur
        for g in items_for(s, who)[0]:
            for label, c in g.items():
                p = price_fn(label, s)
                if p:
                    d["items"][label] += c
                    d["item_val"][label] = d["item_val"].get(label, 0) + c * p
    d["net"] = d["value"] - d["pot"]
    d["slots"] = slot_table(ses, who, price_fn) if ses else []
    return d


def own_period(sessions, t0, t1, name, price_fn):
    """4.8: diğer hesabın (ör. NaughtyHunter) [t0, t1) arasında başlayan ve partide bulunduğu takiplerdeki toplamı.
    Coin payı geçmiş kaydına 4.8'den beri yazılıyor ('member_coins'); daha eski kayıtlarda yalnız drop ve eşya değeri
    vardır (nocoin = coin payı kayıtlı olmayan takip sayısı)."""
    key = name.casefold()
    d = {"n": 0, "coins": 0, "drops": 0, "value": 0, "nocoin": 0}
    for s in sessions:
        if not (t0 <= s.get("start", 0) < t1):
            continue
        mc = {k.casefold(): v for k, v in (s.get("member_coins") or {}).items()}
        in_items = any(k.casefold() == key for k in (s.get("items") or {}))
        if not (in_items or mc.get(key)):
            continue
        _c, val, n, _p = session_value(s, name, price_fn)
        coin = mc.get(key, 0)
        d["n"] += 1
        d["coins"] += coin
        d["drops"] += n
        d["value"] += coin + val
        if "member_coins" not in s:
            d["nocoin"] += 1
    return d


# Telegram'a gidecek gün / hafta özeti metni metinler.py'de (eski ad)
summary_text = metinler.period_text


def day_bounds(day):
    t0 = datetime.datetime.combine(day, datetime.time()).timestamp()
    return t0, t0 + 86400


def week_bounds(monday):
    t0 = datetime.datetime.combine(monday, datetime.time()).timestamp()
    t1 = datetime.datetime.combine(monday + datetime.timedelta(days=7), datetime.time()).timestamp()
    return t0, t1


def due_reports(now, daily_last, weekly_last, hhmm="00:00"):
    """Gönderilmesi gereken özetler: ('gun', tarih) / ('hafta', pazartesi). Program o saatte kapalıysa açılınca
    bir önceki gün / hafta gönderilir (en fazla bir kez)."""
    try:
        h, m = [int(x) for x in hhmm.split(":")]
    except ValueError:
        h, m = 0, 0
    cut = datetime.datetime.combine(now.date(), datetime.time(h % 24, m % 60))
    # saat geldiyse dün biter (00:00 -> dün), gelmediyse önceki gün
    day = now.date() - datetime.timedelta(days=1 if now >= cut else 2)
    out = []
    if daily_last != day.isoformat():
        out.append(("gun", day))
    sunday = day - datetime.timedelta(days=(day.weekday() + 1) % 7)       # son biten hafta (pzt–paz)
    monday = sunday - datetime.timedelta(days=6)
    if weekly_last != monday.isoformat():
        out.append(("hafta", monday))
    return out


def _font(size, bold=False):
    from PIL import ImageFont
    fd = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in (("segoeuib.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(os.path.join(fd, name), size)
        except OSError:
            continue
    return ImageFont.load_default()


def week_chart(path, d, title):
    """Günlük net kazanç sütunları (PNG). Başarılıysa yol, olmazsa None."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    W, H = 900, 460
    img = Image.new("RGB", (W, H), (21, 25, 33))
    dr = ImageDraw.Draw(img)
    dr.text((28, 18), title, fill=(232, 236, 242), font=_font(24, True))
    sub = "Toplam net %s · %s · %d oturum" % (core.fmt_coin(d["net"]), core._hms(d["sec"]), d["n"])
    dr.text((28, 54), sub, fill=(150, 160, 175), font=_font(16))
    days = list(d["days"].items())
    mx = max([v for _, (v, _s) in days] + [1])
    x0, y0, y1 = 40, 110, H - 70
    bw = (W - 2 * x0) / float(max(1, len(days)))
    best = max(days, key=lambda x: x[1][0])[0] if days else None
    for i, (day, (v, sec)) in enumerate(days):
        cx = x0 + bw * i + bw / 2
        hgt = (y1 - y0) * max(0, v) / mx
        col = (231, 182, 64) if day == best and v > 0 else (66, 133, 244)
        if hgt > 0:
            dr.rounded_rectangle([cx - bw * 0.32, y1 - hgt, cx + bw * 0.32, y1], radius=6, fill=col)
        lab = core.fmt_coin(v) if sec else "—"
        f = _font(15, True)
        tw = dr.textlength(lab, font=f)
        dr.text((cx - tw / 2, y1 - hgt - 24), lab, fill=(232, 236, 242), font=f)
        for j, t in enumerate((DAYS[day.weekday()], day.strftime("%d.%m"),
                               ("%.1f sa" % (sec / 3600.0)) if sec else "")):
            f = _font(15, j == 0)
            tw = dr.textlength(t, font=f)
            dr.text((cx - tw / 2, y1 + 8 + j * 18), t, fill=(200, 206, 216) if j == 0 else (130, 140, 155), font=f)
    dr.line([x0, y1, W - x0, y1], fill=(60, 68, 82), width=1)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        img.save(path)
        return path
    except OSError:
        return None
