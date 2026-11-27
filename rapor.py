# -*- coding: utf-8 -*-
"""Biçimleme (coin, sayı, süre) ve oturum raporu: txt / html / csv, drop oranları, masraf, tur ve slot satırları.
Telegram metinleri bunları kullanır (metinler.py)."""
import os, time, datetime, html, collections

from ayar import VERSION


def fmt_eta(sec):
    """Saniye -> '25 dk', '3 sa 10 dk'."""
    sec = int(max(0, sec))
    h, m = divmod(sec // 60, 60)
    if h >= 48:
        return "%d gün" % (h // 24)
    return ("%d sa %02d dk" % (h, m)) if h else "%d dk" % max(1, m)


def fmt_coin(n):
    n = int(n)
    if n < 0:                                    # 4.6: net kazanç eksi olabilir (pot masrafı > kazanç)
        return "−" + fmt_coin(-n)
    m, r = divmod(n, 1000000)
    k = r // 1000
    if m:
        return "%dM %dK" % (m, k) if k else "%dM" % m
    if n >= 10000:
        return "%dK" % (n // 1000)
    return str(n)


def fmt_int(n):
    return format(int(n), ",").replace(",", ".")


# --------------------------------------------------------------- rapor
EVENT_KINDS = {"dead": "ölüm", "dc": "bağlantı kopması", "parti": "parti uyarısı", "oyun": "oyun kapanması",
               "genie": "Genie uyarısı", "envanter": "envanter dolu", "can": "düşük can", "degerli": "değerli drop",
               "takilma": "kazanç yok (takılma)", "kendi_can": "kendi canın düşük", "mana": "mana az",
               "agirlik": "ağırlık dolu", "pot": "pot azaldı", "yabanci": "yabancı oyuncu"}


def drop_rates(s, min_kills=20):
    """4.3: Parti genelinde her eşya için 'her ~N mobda 1' (N). Mob sayısı azsa boş."""
    k = s.get("kills") or 0
    if k < min_kills:
        return {}
    tot = collections.Counter()
    for ctr in s.get("items", {}).values():
        tot.update(ctr)
    return {label: k / float(c) for label, c in tot.items() if c}


def rate_text(n):
    return "her ~%d mobda 1" % round(n) if n >= 1.5 else ("her mobda ~%.1f" % (1.0 / n) if n > 0 else "")


def kills_drop_note(s):
    """4.8: mobların hepsi / bir kısmı coin gelmediği için vuruşlardan (' · vuruşlardan') ya da eşyalardan
    (' · drop'lardan tahmin') sayıldıysa."""
    k = s.get("kills") or 0
    out = ""
    for key, word in (("kills_hit", "vuruşlardan"), ("kills_drop", "drop'lardan tahmin")):
        n = s.get(key) or 0
        if n:
            out += " · %s" % word if n >= k else " · %s: %s" % (word, fmt_int(n))
    return out


def kills_line(s, dur):
    """'Kesilen mob (tahmini): 412 · saatte ~290 · Uruk Tron' (veri yoksa None)."""
    k = s.get("kills") or 0
    if not k:
        return None
    t = "Kesilen mob (tahmini): %s" % fmt_int(k)
    if dur >= 300:
        t += " · saatte ~%d" % round(k * 3600.0 / dur)
    if s.get("mob"):
        t += " · %s" % s["mob"]
    return t + kills_drop_note(s)


def cost_lines(used, prices, value, dur, cost=None, title="💸 Masraf"):
    """4.6.6: Telegram için masraf dökümü (tane fiyatıyla):
    '• Genie 2 × 421K = 842K' ... 'Toplam masraf: −1M 237K' · 'Net kazanç: 12M (saatte ~3M)'.
    used: {pot adı: adet}, prices: {küçük harf ad: tane fiyatı}. Harcanan yoksa []."""
    used = [(k, n) for k, n in (used or {}).items() if n]
    if not used:
        return []
    prices = {k.lower(): v for k, v in (prices or {}).items()}
    L, tot = [title + ":"], 0
    for k, n in used:
        p = prices.get(k.lower(), 0)
        if p:
            tot += n * p
            L.append("• %s %d × %s = %s" % (k, n, fmt_coin(p), fmt_coin(n * p)))
        else:
            L.append("• %s %d (fiyatı yok, düşülmedi)" % (k, n))
    cost = tot if cost is None else cost
    if not cost:
        return L
    net = value - cost
    L.append("Toplam masraf: −%s" % fmt_coin(cost))
    L.append("Net kazanç: %s%s" % (fmt_coin(net), " (saatte ~%s)" % fmt_coin(net * 3600.0 / dur) if dur >= 300 else ""))
    return L


def pot_line(s, dur):
    """4.6: 'Pot masrafı: −120K (1920 MP ×60, 720 HP ×20) → net kazancın 2,1M (saatte ~700K)'.
    4.6.1: fiyat yazılmadıysa yalnızca adet: 'Harcanan pot: 1920 MP ×60, 720 HP ×20'."""
    cost = s.get("pot_cost") or 0
    used = ", ".join("%s ×%d" % (k, n) for k, n in (s.get("pots_used") or {}).items() if n)
    if not cost:
        return ("Harcanan pot: %s (fiyat yazılmadığı için kazançtan düşülmedi)" % used) if used else ""
    net = s.get("net_me", s.get("value_me", 0) - cost)
    t = "Pot masrafı: −%s%s → net kazancın %s" % (fmt_coin(cost), " (%s)" % used if used else "", fmt_coin(net))
    if dur >= 300:
        t += " (saatte ~%s)" % fmt_coin(net * 3600.0 / dur)
    return t


def tur_lines(s):
    """4.7: raporun 'Turlar' bölümü: her turda süre, senin drop'ların, tahmini değer, satıştaki altın artışı."""
    turs = list(s.get("turs") or [])
    if not turs:
        return []
    L = ["Turlar (town / satış arası):"]
    for i, t in enumerate(turs + [s.get("tur_now") or {}], 1):
        if not t:
            continue
        a = datetime.datetime.fromtimestamp(t["start"]).strftime("%H:%M")
        b = datetime.datetime.fromtimestamp(t["end"]).strftime("%H:%M") if t.get("end") else "sürüyor"
        L.append("  Tur %d  %s–%s  %d drop · tahmini %s%s%s" % (
            i, a, b, t.get("drops", 0), fmt_coin(t.get("value", 0)),
            " · satışta altın +%s" % fmt_coin(t["sold"]) if t.get("sold") else "",
            " (%s)" % t["reason"] if t.get("reason") and t.get("end") else ""))
    return L


def slot_lines(s):
    """Raporun 'Slotlar' bölümü (birden çok slot kesildiyse)."""
    segs = s.get("slots") or []
    if len(segs) < 2:
        return []
    out = ["Slotlar:"]
    for g in segs:
        h = max(1, g["sec"]) / 3600.0
        out.append("  %-18s %s–%s  %s · %d mob (saatte ~%d) · kazancın %s (saatte ~%s)" % (
            g["name"], datetime.datetime.fromtimestamp(g["start"]).strftime("%H:%M"),
            datetime.datetime.fromtimestamp(g["end"]).strftime("%H:%M"), _hms(g["sec"]), g["kills"], g["kills"] / h,
            fmt_coin(g["value_main"]), fmt_coin(g["value_main"] / h)) +
                   (" · pot −%s" % fmt_coin(g["pot_cost"]) if g.get("pot_cost") else ""))
    return out


def report_rows(s):
    """[(karakter, toplam_eşya, değer, [(etiket, adet_metni, bilinmeyen_mi, değer)])] — ana karakter en üstte."""
    names = list(s["items"].keys())
    if s["main"] not in names:
        names.insert(0, s["main"])
    prices = s.get("prices", {})
    out = []
    for n in sorted(names, key=lambda x: (x != s["main"], x.lower())):
        rows = []
        if n == s["main"] and s["coins"]:
            rows.append(("Coin", fmt_coin(s["coins"]), False, s["coins"]))
        elif n in (s.get("party_members") or []) and s.get("coins_shared"):
            # 4.5: partide coin ortak: senin aldığın kadarını o da alır · 4.8: partiye katıldığı andan itibaren
            c = (s.get("coins_member") or {}).get(n, s["coins_shared"])
            if c:
                rows.append(("Coin", fmt_coin(c), False, c))
        ctr = s["items"].get(n, collections.Counter())
        for item, c in sorted(ctr.items(), key=lambda x: (-x[1], x[0])):
            rows.append((item, str(c), item in s["unknown"], c * prices.get(item, 0)))
        out.append((n, sum(ctr.values()), s.get("value", {}).get(n, 0), rows))
    return out


def _duration(s):
    if "active_sec" in s:                       # duraklatılan süre hariç
        return max(0, int(s["active_sec"]))
    return max(0, int((s["ended"] or time.time()) - s["started"]))


def _hms(sec):
    return "%02d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)


def _event_summary(s):
    ev = [e for e in s["events"] if (len(e) > 3 and e[3] in ("alarm", "valuable")) or e[1] in ("parti", "oyun")]
    c = collections.Counter(e[1] for e in s["events"] if len(e) > 3 and e[3] in ("alarm", "valuable"))
    parts = ["%d %s" % (c[k], v) for k, v in EVENT_KINDS.items() if c[k]]
    return ev, (", ".join(parts) if parts else "uyarı yok")


def _notes(s):
    notes = ["Coin = yerden toplanan (brüt). 'Altın net' ise envanterdeki bakiyenin değişimi: Genie'nin pot alımı,"
             " tamir, ışınlanma gibi harcamalar düşülmüş hâlidir. Coin sadece kendi karakterin için görünür."]
    if s.get("kills"):
        notes.append("Kesilen mob tahminidir: her 'Picked up X Coins' satırı bir mob sayılır (okunamayan coin satırları"
                     " dahil); coin bırakmayan moblar ve kaçan satırlar sayılmaz.")
    if s.get("kills_hit"):
        notes.append("Coin gelmeyen moblarda mob senin vuruşlarından sayıldı ('X received N damage'): hedef başka moba"
                     " geçince, loot gelince ya da mobun (önceki öldürmelerden öğrenilen) canı dolunca bir mob.")
    if s.get("kills_drop"):
        notes.append("Coin gelmeyen moblarda (ör. seviyene göre çok düşük mob) mob sayısı senin aldığın eşyalardan"
                     " tahmin edildi: aynı anda gelen eşyalar tek mob sayılır, hiçbir şey düşürmeyen moblar sayılamaz."
                     " Bu yüzden drop oranları olduğundan sık görünür.")
    if s.get("value_total"):
        notes.append("Tahmini kazanç = coin + (eşya adedi × Eşyalar sekmesindeki fiyat).")
    if s["coin_bad"]:
        notes.append("%d coin satırının miktarı okunamadı; toplam coin biraz eksik olabilir." % s["coin_bad"])
    if s["gaps"]:
        notes.append("%d karede mesaj kutusu hizalanamadı; birkaç drop kaçmış olabilir." % s["gaps"])
    if s["unknown"]:
        notes.append("'?' işaretli eşya adları OCR tahminidir; Drop'lar sekmesinde seçip listeye ekleyebilirsin.")
    if s.get("junk_hidden"):
        notes.append("%d değersiz eşya listelenmedi (Eşyalar sekmesinde 'Değersiz' işaretli)." % s["junk_hidden"])
    return notes


def build_report(t):
    s = t.snapshot() if hasattr(t, "snapshot") else t
    dur = _duration(s)
    fmt = "%d.%m.%Y %H:%M:%S"
    lines = ["KO Takip Raporu (v%s)" % VERSION]
    if s.get("spot"):
        lines.append("Spot      : %s" % s["spot"])
    lines += ["Başlangıç : %s" % datetime.datetime.fromtimestamp(s["started"]).strftime(fmt),
              "Bitiş     : %s" % datetime.datetime.fromtimestamp(s["ended"] or time.time()).strftime(fmt),
              "Süre      : %s" % _hms(dur)]
    if s.get("gold_net") is not None:
        lines.append("Altın      : %s → %s  (net %s%s, harcamalar dahil)" % (
            fmt_int(s["gold_start"]), fmt_int(s["gold_now"]), "+" if s["gold_net"] >= 0 else "-", fmt_int(abs(s["gold_net"]))))
    if s.get("value_total"):
        me = s.get("value_me", s["value_total"])
        v = "Tahmini kazancın: %s" % fmt_coin(me)
        if dur >= 300:
            v += "  (saatte ~%s)" % fmt_coin(me * 3600.0 / dur)
        v += "   · parti toplamı: %s" % fmt_coin(s["value_total"])
        if s.get("party_size", 1) > 1:
            v += " (%d kişi, coin ortak)" % s["party_size"]
        lines.append(v)
    pl = pot_line(s, dur)
    if pl:
        lines.append(pl)
    kl = kills_line(s, dur)
    if kl:
        lines.append(kl)
    sl = slot_lines(s)
    if sl:
        lines.append("")
        lines += sl
    tl = tur_lines(s)
    if tl:
        lines.append("")
        lines += tl
    lines.append("")
    for n, total, value, rows in report_rows(s):
        head = n + ("   (%d eşya)" % total if total else "")
        if value and value != s["coins"]:
            head += "   ~%s" % fmt_coin(value)
        lines.append(head)
        if not rows:
            lines.append("   (drop yok)")
        for label, val, unk, v in rows:
            if label == "Coin" and n != s["main"]:
                lines.append("   %s Coin   (partide ortak: katıldığından beri senin aldığın kadar)" % val)
            elif label == "Coin":
                extra = "%d satır" % s["coin_lines"]
                if fmt_coin(s["coins"]) != str(s["coins"]):
                    extra = "%s · %s" % (fmt_int(s["coins"]), extra)
                if dur >= 300:
                    extra += " · saatte ~%s" % fmt_coin(s["coins"] * 3600.0 / dur)
                lines.append("   %s Coin   (%s)" % (val, extra))
            else:
                lines.append("   %s %s%s%s" % (val, label, " ?" if unk else "", "   ~%s" % fmt_coin(v) if v else ""))
        lines.append("")
    ev, summary = _event_summary(s)
    dr = drop_rates(s)
    if dr:
        lines.append("Drop oranları (parti geneli, %d mob):" % s["kills"])
        lines += ["   %-28s %s" % (label, rate_text(n)) for label, n in sorted(dr.items(), key=lambda x: x[1])]
        lines.append("")
    lines.append("Olaylar: " + summary)
    lines += ["   %s  %s%s" % (e[0], e[2], "  [görüntü]" if len(e) > 4 and e[4] else "") for e in ev] or ["   (olay yok)"]
    lines.append("")
    lines.append("Notlar:")
    lines += [" - " + x for x in _notes(s)]
    return "\n".join(lines)


def build_html(t, base_dir=None):
    s = t.snapshot() if hasattr(t, "snapshot") else t
    e = html.escape
    dur = _duration(s)
    fmt = "%d.%m.%Y %H:%M"
    parts = ["<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'><title>KO Takip Raporu</title><style>",
             "body{font-family:Segoe UI,Arial,sans-serif;background:#14171c;color:#e6e6e6;margin:0;padding:24px}",
             "h1{font-size:20px;margin:0 0 4px}.meta{color:#9aa4b2;margin-bottom:18px}.big{font-size:18px;color:#ffd166;margin-bottom:14px}",
             ".grid{display:flex;flex-wrap:wrap;gap:14px}.card{background:#1d2128;border-radius:8px;padding:12px 16px;min-width:260px}",
             ".card h2{font-size:15px;margin:0 0 8px;color:#7fb2ff}.card h2 small{color:#ffd166;font-weight:normal;margin-left:6px}",
             "table{border-collapse:collapse;width:100%}td{padding:3px 6px;border-bottom:1px solid #2a2f38}",
             "td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}td.v{color:#9aa4b2;text-align:right}",
             ".unk{color:#ffb020}.ev{margin-top:20px}.ev li{margin:4px 0}.note{color:#9aa4b2;font-size:13px}",
             ".shots{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px}.shots a{color:#9aa4b2;font-size:12px;text-decoration:none}",
             ".shots img{display:block;width:320px;border-radius:6px;border:1px solid #2a2f38}",
             "</style></head><body>"]
    title = "KO Takip Raporu" + (" · " + e(s["spot"]) if s.get("spot") else "")
    parts.append("<h1>%s</h1><div class='meta'>%s – %s · süre %s</div>" % (
        title, e(datetime.datetime.fromtimestamp(s["started"]).strftime(fmt)),
        e(datetime.datetime.fromtimestamp(s["ended"] or time.time()).strftime(fmt)), _hms(dur)))
    if s.get("value_total"):
        me = s.get("value_me", s["value_total"])
        parts.append("<div class='big'>Tahmini kazancın: %s%s <small>(parti toplamı %s)</small></div>" % (
            fmt_coin(me), " · saatte ~%s" % fmt_coin(me * 3600.0 / dur) if dur >= 300 else "", fmt_coin(s["value_total"])))
    pl = pot_line(s, dur)
    if pl:
        parts.append("<div class='meta'>%s</div>" % e(pl))
    kl = kills_line(s, dur)
    if kl:
        parts.append("<div class='meta'>%s</div>" % e(kl))
    sl = slot_lines(s)
    if sl:
        parts.append("<div class='meta'>%s</div>" % "<br>".join(e(x) for x in sl))
    parts.append("<div class='grid'>")
    for n, total, value, rows in report_rows(s):
        parts.append("<div class='card'><h2>%s%s</h2><table>" % (
            e(n), "<small>~%s</small>" % fmt_coin(value) if value else ""))
        if not rows:
            parts.append("<tr><td class='note'>drop yok</td></tr>")
        for label, val, unk, v in rows:
            title = " title='%s'" % fmt_int(s["coins"]) if label == "Coin" else ""
            parts.append("<tr><td class='n'%s>%s</td><td%s>%s%s</td><td class='v'>%s</td></tr>" % (
                title, e(val), " class='unk'" if unk else "", e(label), " ?" if unk else "",
                fmt_coin(v) if v and label != "Coin" else ""))
        parts.append("</table></div>")
    parts.append("</div>")
    ev, summary = _event_summary(s)
    items = []
    shots = []
    for x in ev:
        items.append("<li>%s &nbsp; %s</li>" % (e(x[0]), e(x[2])))
        if len(x) > 4 and x[4]:
            rel = os.path.relpath(x[4], base_dir).replace("\\", "/") if base_dir else x[4]
            shots.append("<a href='%s'><img src='%s'>%s %s</a>" % (e(rel), e(rel), e(x[0]), e(x[2])))
    dr = drop_rates(s)
    if dr:
        parts.append("<div class='ev'><b>Drop oranları</b> (parti geneli, %d mob)<table>%s</table></div>" % (
            s["kills"], "".join("<tr><td>%s</td><td class='v'>%s</td></tr>" % (e(l), e(rate_text(n)))
                                for l, n in sorted(dr.items(), key=lambda x: x[1]))))
    parts.append("<div class='ev'><b>Olaylar:</b> %s<ul>%s</ul></div>" % (e(summary), "".join(items) or "<li>olay yok</li>"))
    if shots:
        parts.append("<div class='shots'>%s</div>" % "".join(shots))
    parts.append("<div class='note'>%s</div></body></html>" % "<br>".join(e(x) for x in _notes(s)))
    return "".join(parts)


def build_csv(t):
    s = t.snapshot() if hasattr(t, "snapshot") else t
    prices = s.get("prices", {})
    rows = ["karakter;kalem;adet;birim_fiyat;deger"]
    rows.append("%s;Coin;%d;1;%d" % (s["main"], s["coins"], s["coins"]))
    for n, ctr in s["items"].items():
        for item, k in sorted(ctr.items(), key=lambda x: -x[1]):
            p = prices.get(item, 0)
            rows.append("%s;%s;%d;%d;%d" % (n.replace(";", ","), item.replace(";", ","), k, p, p * k))
    return "\n".join(rows)
