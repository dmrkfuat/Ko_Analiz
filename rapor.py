# -*- coding: utf-8 -*-
"""Biçimleme (coin, sayı, süre) ve oturum raporu: txt / html / csv, drop oranları, masraf, tur ve slot satırları.
Telegram metinleri bunları kullanır (metinler.py)."""
import os, re, time, datetime, html, collections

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


def fmt_tl(v):
    """TL tutarı: 1.234 / 99,50 / 0,75 (100 TL ve üstü kuruşsuz)."""
    v = float(v or 0)
    if abs(v) >= 100:
        return ("−" if v < 0 else "") + fmt_int(abs(round(v)))
    t = ("%.2f" % abs(v)).replace(".", ",")
    return ("−" if v < 0 and t != "0,00" else "") + t


def tl_text(rate, coins, pre="≈ "):
    """Coin tutarının TL karşılığı ('≈ 1.234 ₺'). rate: 1 coin kaç TL (core.tl_rate / anlık görüntüdeki 'tl_rate');
    GB fiyatı girilmemişse (rate yok) boş metin."""
    if not rate:
        return ""
    return "%s%s ₺" % (pre, fmt_tl(float(coins or 0) * rate))


def goal_text(s):
    """Oturum hedefi satırı: 'hedef 20M · %62 · ~1 sa 12 dk kaldı' / 'hedef 20M ✓'. Hedef yoksa boş metin."""
    goal = int(s.get("goal") or 0)
    if goal <= 0:
        return ""
    val = int(s.get("value_me") or 0)
    if val >= goal:
        return "hedef %s ✓" % fmt_coin(goal)
    t = "hedef %s · %%%d" % (fmt_coin(goal), int(100.0 * val / goal))
    act = int(s.get("active_sec") or 0)
    if act >= 300 and val > 0:
        t += " · ~%s kaldı" % fmt_eta((goal - val) * act / float(val))
    return t


# --------------------------------------------------------------- rapor
EVENT_KINDS = {"dead": "ölüm", "dc": "bağlantı kopması", "parti": "parti uyarısı", "oyun": "oyun kapanması",
               "donma": "oyun donması",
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
    now_t = s.get("tur_now") or {}
    for i, t in enumerate(turs + [now_t], 1):
        if not t:
            continue
        a = datetime.datetime.fromtimestamp(t["start"]).strftime("%H:%M")
        # 4.8: takip bittiyse son tur takibin bitişinde biter ('sürüyor' yalnız takip sürerken)
        end = t.get("end") or (s.get("ended") if t is now_t else None)
        b = datetime.datetime.fromtimestamp(end).strftime("%H:%M") if end else "sürüyor"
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


def report_cards(s):
    """4.8: rapor kartları. Üyelerin ortak coin'i karttan çıkar, raporda bir kez 'Parti coin'i' bölümünde yazılır;
    yalnız coin'i olan (eşyası olmayan) üyenin kartı olmaz.
    Dönüş: [(ad, eşya, değer, satırlar, üyenin coin'i)], [(coin, [ad, ...])] (coin büyükten küçüğe)."""
    cards, groups = [], collections.OrderedDict()
    for n, total, value, rows in report_rows(s):
        coin = 0
        if n != s["main"]:
            coin = sum(v for label, _val, _unk, v in rows if label == "Coin")
            rows = [r for r in rows if r[0] != "Coin"]
            if coin:
                groups.setdefault(coin, []).append(n)
            if not rows:
                continue
        cards.append((n, total, value, rows, coin))
    return cards, sorted(groups.items(), key=lambda x: -x[0])


PARTY_COIN_NOTE = "partide ortak: her üye katıldığından beri senin aldığın kadar alır"


def party_coin_lines(groups):
    """4.8: 'Parti coin'i (...):' ve her tutar için bir satır: '   193K      NaughtyHunter, SilentBoss'
    (tutar ile adlar arasında en az 2 boşluk: geçmişten devamda takip/devam.py report_extras okur)."""
    if not groups:
        return []
    return ["Parti coin'i (%s):" % PARTY_COIN_NOTE] + ["   %-8s  %s" % (fmt_coin(c), ", ".join(names))
                                                       for c, names in groups]


RATE_MIN = 3                    # 4.8: drop oranı en az bu kadar düşen eşyaya yazılır (1-2 drop'tan oran çıkmaz)


def drop_totals(s):
    """Parti genelinde her eşyanın toplam adedi."""
    tot = collections.Counter()
    for ctr in s.get("items", {}).values():
        tot.update(ctr)
    return tot


def rate_cell(rates, tot, label):
    """4.8: Drop'lar sekmesinin ORAN hücresi: en az RATE_MIN kez düşene 'her ~N mobda 1', 1-2 kez düşene
    'partide N kez' (oran parti geneli; tek drop'tan 'her ~1008 mobda 1' yanıltıcıydı)."""
    if label not in rates:
        return ""
    c = tot.get(label, 0)
    return rate_text(rates[label]) if c >= RATE_MIN else "partide %d kez" % c


def rate_rows(s, min_count=RATE_MIN):
    """4.8: raporda drop oranı yalnız en az 3 kez düşen eşyalara yazılır (1-2 drop'tan oran çıkmaz).
    Dönüş: [(eşya, N)] (sık düşen önce), [(eşya, adet)] az düşenler."""
    dr = drop_rates(s)
    if not dr:
        return [], []
    tot = drop_totals(s)
    often = sorted(((l, n) for l, n in dr.items() if tot[l] >= min_count), key=lambda x: x[1])
    rare = sorted(((l, tot[l]) for l in dr if tot[l] < min_count), key=lambda x: (-x[1], x[0].casefold()))
    return often, rare


def rare_text(rare):
    return "Az düşenler (1–2 kez, oran hesaplanmadı): " + ", ".join("%s ×%d" % x for x in rare)


def _wrap(text, width=110, indent="   ", more="      "):
    """Satırı virgüllerden böler (eşya adlarının ortasından bölmez)."""
    out, cur = [], indent
    for i, w in enumerate(text.split(", ")):
        w = w + ("," if i < text.count(", ") else "")
        if len(cur) + len(w) + 1 > width and cur.strip():
            out.append(cur.rstrip())
            cur = more
        cur += ("" if cur in (indent, more) else " ") + w
    if cur.strip():
        out.append(cur.rstrip())
    return out


def _duration(s):
    if "active_sec" in s:                      # duraklatılan süre hariç
        return max(0, int(s["active_sec"]))
    return max(0, int((s["ended"] or time.time()) - s["started"]))


def _hms(sec):
    return "%02d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)


_JOIN_RE = re.compile(r"Partiye katıldı: ([^—·]+)")
_LEFT_RE = re.compile(r"Partiden ayrıldı: ([^—·]+)")


def _party_digest(grp, s):
    """4.8: uyarı olmayan parti bildirimleri (katıldı / ayrıldı / referans / solo) raporda tek satır:
    '21:27–21:34  Parti değişiklikleri: 6 katılma, 3 ayrılma, 1 kez solo (13 bildirim) · son durum 7 kişi'.
    'Parti okuması eski hâline döndü' bir önceki katılma / ayrılmayı geri alır (okuma hatası, sayılmaz)."""
    joins = leaves = solo = fixed = 0
    last = (0, 0)
    for e in grp:
        t = str(e[2])
        if t.startswith("Parti okuması eski hâline döndü"):
            joins, leaves, last = joins - last[0], leaves - last[1], (0, 0)
            fixed += 1
            continue
        m = _JOIN_RE.search(t)
        j = len([x for x in m.group(1).split(",") if x.strip()]) if m else 0
        m = _LEFT_RE.search(t)
        l = len([x for x in m.group(1).split(",") if x.strip()]) if m else 0
        if j or l:
            joins, leaves, last = joins + j, leaves + l, (j, l)
        solo += t.startswith("Partisiz")
    bits = [b for n, b in ((joins, "%d katılma" % joins), (leaves, "%d ayrılma" % leaves),
                           (solo, "%d kez solo" % solo), (fixed, "%d okuma hatası geri alındı" % fixed)) if n]
    size = s.get("party_size") or 1
    a, b = str(grp[0][0])[:5], str(grp[-1][0])[:5]
    text = "Parti değişiklikleri: %s(%d bildirim) · son durum %s" % (
        ", ".join(bits) + " " if bits else "", len(grp), "%d kişi" % size if size > 1 else "solo")
    return [a if a == b else "%s–%s" % (a, b), "parti", text, "info", None]


def _event_summary(s):
    """Rapordaki olaylar ve özet ('2 parti uyarısı, 1 oyun kapanması'). 4.8: uyarı olmayan parti bildirimleri
    tek özet satırında (ilk bildirimin yerinde); parti uyarıları ve 'Partide yeni ad' ayrı kalır."""
    alarm = lambda e: len(e) > 3 and e[3] in ("alarm", "valuable")
    ev, grp = [], []
    for e in s["events"]:
        if alarm(e) or e[1] == "oyun" or (e[1] == "parti" and str(e[2]).startswith("Partide yeni ad")):
            ev.append(e)
        elif e[1] == "parti":
            if not grp:
                ev.append(None)                     # özet satırının yeri
            grp.append(e)
    if grp:
        ev[ev.index(None)] = grp[0] if len(grp) == 1 else _party_digest(grp, s)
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
        if s.get("ortak"):
            v += " (ortak droplarda payınla)"                 # 4.8: ortak loot
        v += "   · parti toplamı: %s" % fmt_coin(s["value_total"])
        if s.get("party_size", 1) > 1:
            v += " (%d kişi, coin ortak)" % s["party_size"]
        lines.append(v)
        if s.get("tl_rate"):                                 # 4.8: TL karşılığı (1 GB'nin TL fiyatından)
            lines.append("TL karşılığı: %s%s  (1 GB = %s ₺)" % (
                tl_text(s["tl_rate"], me), " · saatte %s" % tl_text(s["tl_rate"], me * 3600.0 / dur) if dur >= 300 else "",
                fmt_tl(s["tl_rate"] * 100000000)))
        if s.get("goal"):                                    # 4.8: oturum hedefi
            lines.append("Oturum hedefi: %s — %s" % (fmt_coin(s["goal"]), "ulaşıldı" if me >= s["goal"] else
                                                      "ulaşılamadı (%%%d)" % int(100.0 * me / s["goal"])))
    if s.get("satis"):                                       # 4.8: gerçek satış fiyatları
        lines.append("Satış fiyatıyla: " + ", ".join("%s %s" % (k, fmt_coin(v)) for k, v in sorted(s["satis"].items())))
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
    cards, groups = report_cards(s)
    for n, total, value, rows, coin in cards:
        head = n + ("   (%d eşya)" % total if total else "")
        if value and value != s["coins"]:
            head += "   ~%s" % fmt_coin(value) + (" (%s coin dahil)" % fmt_coin(coin) if coin else "")
        lines.append(head)
        if not rows:
            lines.append("   (drop yok)")
        for label, val, unk, v in rows:
            if label == "Coin":
                extra = "%d satır" % s["coin_lines"]
                if fmt_coin(s["coins"]) != str(s["coins"]):
                    extra = "%s · %s" % (fmt_int(s["coins"]), extra)
                if dur >= 300:
                    extra += " · saatte ~%s" % fmt_coin(s["coins"] * 3600.0 / dur)
                lines.append("   %s Coin   (%s)" % (val, extra))
            else:
                lines.append("   %s %s%s%s" % (val, label, " ?" if unk else "", "   ~%s" % fmt_coin(v) if v else ""))
        lines.append("")
        if n == s["main"] and groups:               # 4.8: ortak coin bir kez, senin kartının altında
            lines += party_coin_lines(groups)
            lines.append("")
    if s.get("ortak"):                               # 4.8: ortak loot payları ve hesaplaşma
        lines += s["ortak"]["lines"]
        lines.append("")
    ev, summary = _event_summary(s)
    often, rare = rate_rows(s)
    if often or rare:
        lines.append("Drop oranları (parti geneli, %d mob):" % s["kills"])
        lines += ["   %-28s %s" % (label, rate_text(n)) for label, n in often]
        if rare:
            lines += _wrap(rare_text(rare))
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
        parts.append("<div class='big'>Tahmini kazancın: %s%s%s <small>(parti toplamı %s)</small></div>" % (
            fmt_coin(me), " · saatte ~%s" % fmt_coin(me * 3600.0 / dur) if dur >= 300 else "",
            " · " + e(tl_text(s.get("tl_rate"), me)) if s.get("tl_rate") else "", fmt_coin(s["value_total"])))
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
    cards, groups = report_cards(s)
    for n, total, value, rows, coin in cards:
        parts.append("<div class='card'><h2>%s%s</h2><table>" % (
            e(n), "<small>~%s%s</small>" % (fmt_coin(value), " · %s coin dahil" % fmt_coin(coin) if coin else "")
            if value else ""))
        if not rows:
            parts.append("<tr><td class='note'>drop yok</td></tr>")
        for label, val, unk, v in rows:
            title = " title='%s'" % fmt_int(s["coins"]) if label == "Coin" else ""
            parts.append("<tr><td class='n'%s>%s</td><td%s>%s%s</td><td class='v'>%s</td></tr>" % (
                title, e(val), " class='unk'" if unk else "", e(label), " ?" if unk else "",
                fmt_coin(v) if v and label != "Coin" else ""))
        parts.append("</table></div>")
        if n == s["main"] and groups:               # 4.8: ortak coin bir kez, senin kartının yanında
            parts.append("<div class='card'><h2>Parti coin'i</h2><table>%s</table><div class='note'>%s</div></div>" % (
                "".join("<tr><td class='n'>%s</td><td>%s</td></tr>" % (fmt_coin(c), e(", ".join(names)))
                        for c, names in groups), e(PARTY_COIN_NOTE[0].upper() + PARTY_COIN_NOTE[1:] + ".")))
    if s.get("ortak"):                               # 4.8: ortak loot payları ve hesaplaşma
        L = s["ortak"]["lines"]
        parts.append("<div class='card'><h2>Ortak değerli droplar</h2><pre style='margin:0;font-size:13px'>%s</pre>"
                     "</div>" % e("\n".join(x[3:] if x.startswith("   ") else x for x in L[1:])))
    parts.append("</div>")
    ev, summary = _event_summary(s)
    items = []
    shots = []
    for x in ev:
        items.append("<li>%s &nbsp; %s</li>" % (e(x[0]), e(x[2])))
        if len(x) > 4 and x[4]:
            rel = os.path.relpath(x[4], base_dir).replace("\\", "/") if base_dir else x[4]
            shots.append("<a href='%s'><img src='%s'>%s %s</a>" % (e(rel), e(rel), e(x[0]), e(x[2])))
    often, rare = rate_rows(s)
    if often or rare:
        parts.append("<div class='ev'><b>Drop oranları</b> (parti geneli, %d mob)<table>%s</table>%s</div>" % (
            s["kills"], "".join("<tr><td>%s</td><td class='v'>%s</td></tr>" % (e(l), e(rate_text(n))) for l, n in often),
            "<div class='note'>%s</div>" % e(rare_text(rare)) if rare else ""))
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
