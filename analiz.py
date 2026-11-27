"""4.6: Geçmiş kayıtlarından slot karşılaştırması, drop şansı, gün / hafta özetleri.
Arayüzden bağımsız, saf fonksiyonlar (test edilebilir). Bir oturum kaydı itemdb.session_from_* biçimindedir."""
import os, datetime, collections

import core

DAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]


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


def summary_text(d, title, own=None, main=""):
    """Telegram'a gidecek gün / hafta özeti metni. 4.8: own = [(ad, own_period sonucu)] partide bulunmuş diğer
    hesaplar: senin bloğundan sonra her biri ve hesapların toplamı."""
    if not d["n"]:
        return "%s\nBu dönemde kayıtlı takip yok." % title
    hrs = d["sec"] / 3600.0
    own = [(n, o) for n, o in (own or []) if o["n"]]
    L = [title, "Süre: %s · %d oturum" % (core._hms(d["sec"]), d["n"])]
    if own:
        L.append("👤 %s" % (main or "Sen"))
    L.append("Coin: %s" % core.fmt_coin(d["coins"]))
    L.append("Tahmini kazanç: %s%s" % (core.fmt_coin(d["value"]),
                                        " (saatte ~%s)" % core.fmt_coin(d["value"] / hrs) if hrs >= 0.1 else ""))
    if d["pot"]:
        L.append("Pot masrafı: −%s → net %s%s" % (core.fmt_coin(d["pot"]), core.fmt_coin(d["net"]),
                                                  " (saatte ~%s)" % core.fmt_coin(d["net"] / hrs) if hrs >= 0.1 else ""))
        for k, (n, c) in sorted(d.get("pot_items", {}).items(), key=lambda x: -x[1][1]):    # 4.6.6: döküm
            L.append("• %s %d%s" % (k, n, " = %s (tanesi ~%s)" % (core.fmt_coin(c), core.fmt_coin(c / float(n)))
                                    if c else " (fiyatı yok)"))
    if d["kills"]:
        L.append("Kesilen mob: %d%s" % (d["kills"], " (saatte ~%d)" % round(d["kills"] / hrs) if hrs >= 0.1 else ""))
    L.append("Drop: %d" % d["drops"])
    if d["ks"]:
        L.append("KS / yabancı uyarısı: %d" % d["ks"])
    sl = [r for r in d["slots"] if r["sec"] >= 600]
    if sl:
        b = sl[0]
        L.append("En iyi slot: %s (saatte ~%s net%s)" % (b["slot"], core.fmt_coin(b["net_h"]),
                                                          ", en iyi saat %02d:00" % b["best_hour"][0] if b["best_hour"] else ""))
        if len(sl) > 1:
            L.append("Slotlar: " + " · ".join("%s ~%s/sa" % (r["slot"], core.fmt_coin(r["net_h"])) for r in sl[:4]))
    top = sorted(d["item_val"].items(), key=lambda x: -x[1])[:3]
    if top:
        L.append("En çok kazandıran: " + ", ".join("%s ×%d (%s)" % (l, d["items"][l], core.fmt_coin(v)) for l, v in top))
    if own:
        tot = d["value"]
        for n, o in own:
            tot += o["value"]
            L.append("👤 %s (%d takip)" % (n, o["n"]))
            L.append("Coin: %s%s · drop: %d" % (core.fmt_coin(o["coins"]), " (%d eski takipte coin payı kayıtlı değil)"
                                                 % o["nocoin"] if o["nocoin"] else "", o["drops"]))
            L.append("Tahmini kazanç: %s%s" % (core.fmt_coin(o["value"]), " (saatte ~%s)" % core.fmt_coin(o["value"] / hrs)
                                               if hrs >= 0.1 else ""))
        L.append("🧮 Hesapların toplamı: tahmini kazanç %s%s" % (
            core.fmt_coin(tot), " · masraf sonrası %s" % core.fmt_coin(tot - d["pot"]) if d["pot"] else ""))
    if len(d["days"]) > 1:
        L.append("")
        for day, (v, sec) in d["days"].items():
            L.append("%s %s: %s" % (DAYS[day.weekday()], day.strftime("%d.%m"),
                                    "%s · %s" % (core.fmt_coin(v), core._hms(sec)) if sec else "—"))
    return "\n".join(L)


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
