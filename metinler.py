# -*- coding: utf-8 -*-
"""Telegram ve özet metinleri: /durum, saatlik özet, bitiş özeti, gün / hafta özeti, değerli eşyalar.

Hepsi arayüzden bağımsız düz işlevlerdir: girdi Tracker.snapshot() sözlüğü (s) ve ayarlar (cfg), çıktı metin.
'Diğer hesaplarım' (ör. NaughtyHunter) blokları da burada üretilir. Rapor dosyalarının (txt / html / csv) ve
pot masrafı satırlarının metni core.py'dedir; buradaki işlevler onları kullanır."""
import time, datetime

import core

DAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]


# ------------------------------------------------------------------ 4.8: diğer hesaplarım
def own_names(cfg):
    """'Diğer hesaplarım' ayarındaki adlar (virgülle ayrılmış), ayardaki sırayla."""
    return [x.strip() for x in str(cfg.get("own_chars", "") or "").split(",") if x.strip()]


def own_chars(cfg, s):
    """4.8: 'Diğer hesaplarım' ayarındaki adlardan bu takipte görünenler (kendin hariç), ayardaki sırayla.
    Partide olup olmadığına çağıran bakar."""
    want = own_names(cfg)
    names = list((s.get("value") or {}).keys()) + [n for n in s["items"] if n not in (s.get("value") or {})]
    out = []
    for w in want:
        n = next((n for n in names if n.casefold() == w.casefold()), None)
        if n and n != s["main"] and n not in out:
            out.append(n)
    return out


def own_now(s, n):
    """4.8: diğer hesabın bu takipteki toplamı: coin payı, drop, tahmini kazanç (coin + eşya değeri)."""
    return {"coins": (s.get("coins_member") or {}).get(n, 0), "drops": sum(s["items"].get(n, {}).values()),
            "value": (s.get("value") or {}).get(n, 0)}


def own_block(cfg, s):
    """4.8: bu takipte partide bulunmuş (coin payı ya da drop'u olan) diğer hesaplar: [(ad, coin, drop, kazanç)]."""
    rows = []
    for n in own_chars(cfg, s):
        o = own_now(s, n)
        if o["coins"] or o["drops"]:
            rows.append((n, o["coins"], o["drops"], o["value"]))
    return rows


def own_lines(rows, my_value, my_cost):
    """4.8: rows: [(ad, coin, drop, kazanç)] -> '👤 Ad' blokları ve hesapların toplamı."""
    L, tot = [], my_value
    for n, c, d, v in rows:
        tot += v
        L.append("👤 %s" % n)
        L.append("Coin: +%s · drop: %d" % (core.fmt_coin(c), d))
        L.append("Tahmini kazanç: +%s" % core.fmt_coin(v))
    L.append("🧮 Hesapların toplamı: tahmini kazanç +%s%s" % (
        core.fmt_coin(tot), " · masraf sonrası %s" % core.fmt_coin(tot - my_cost) if my_cost else ""))
    return L


# ------------------------------------------------------------------ ortak satırlar
def drops_total(s, main_only=False):
    return sum(sum(c.values()) for who, c in s["items"].items() if not main_only or who == s["main"])


def pots_text(s):
    """'1920 MP 323 · 720 HP 8 · 480 MP 155' (okunmamış pot '?')."""
    p = s.get("pots") or {}
    if not any(v is not None for v in p.values()):
        return ""
    return "  ·  ".join("%s %s" % (k, v if v is not None else "?") for k, v in p.items())


def extra_lines(s):
    """Mob, kendi can/mana, ağırlık, pot, son kazanç satırları (Telegram /durum ve özetler)."""
    L = []
    act = max(1, s.get("active_sec", 0))
    if s.get("kills"):
        L.append("Kesilen mob: %d%s%s%s" % (s["kills"], " (saatte ~%d)" % round(s["kills"] * 3600.0 / act) if act >= 300 else "",
                                           " · %s" % s["mob"] if s.get("mob") else "", core.kills_drop_note(s)))
    me = s.get("self") or {}
    if me.get("hp"):
        hp = me["hp"]
        t = "Canın: %%%d (%d/%d)" % (100.0 * hp[0] / hp[1], hp[0], hp[1])
        if me.get("mp"):
            t += " · mana %%%d" % (100.0 * me["mp"][0] / me["mp"][1])
        L.append(t)
    if s.get("weight"):
        we = s.get("weight_eta")
        L.append("Ağırlık: %%%d (%s/%s)%s" % (100.0 * s["weight"][0] / s["weight"][1], s["weight"][0], s["weight"][1],
                                             " · ~%s içinde dolar" % core.fmt_eta(we[1]) if we and we[1] > 0 else ""))
    ie = s.get("inv_eta")
    if ie and ie[1] > 0:
        L.append("Envanter: ~%s içinde dolar" % core.fmt_eta(ie[1]))
    p = s.get("pots") or {}
    if any(v is not None for v in p.values()):
        L.append("Potlar:")
        pe = s.get("pots_eta") or {}
        pu = s.get("pots_used") or {}
        L += ["   %s: %s%s%s" % (k, v if v is not None else "?",
                                 " (~%s yeter)" % core.fmt_eta(pe[k][1]) if pe.get(k) else "",
                                 " · %d harcandı" % pu[k] if pu.get(k) else "") for k, v in p.items()]
    if s.get("last_gain"):
        ago = int(time.time() - s["last_gain"])
        L.append("Son kazanç: %s önce" % ("%d dk" % (ago // 60) if ago >= 60 else "%d sn" % ago))
    return L


# ------------------------------------------------------------------ Telegram: /durum, bitiş, saatlik özet
def status_text(cfg, s):
    """Telegram /durum yanıtı (takip sürerken; s = Tracker.snapshot())."""
    st = s["state"]
    L = ["KO Takip · %s%s" % (core._hms(s.get("active_sec", 0)), " · DURAKLATILDI" if s.get("paused") else "")]
    if cfg.get("spot"):
        L.append("Spot: %s%s" % (cfg["spot"], " (%s %d, %d)" % s["pos"] if s.get("pos") else ""))
    L.append("Bağlantı: %s" % ("OYUN KAPALI" if st.get("game") else "OYUN DONDU ❌" if st.get("frozen") else
                              ("KOPTU ❌" if st["dc"] else "bağlı ✅")))
    L.append("Karakter: %s%s" % (s["main"], " — ÖLDÜ ❌" if st["dead"] else " ✅"))
    if s.get("solo"):
        L.append("Parti: solo")
    elif s["party_now"] is not None:
        L.append("Parti: %d%s kişi%s%s" % (s["party_now"], "/%d" % s["ref"] if s["ref"] else "",
                                           " (panelden)" if s.get("party_src") == "panel" else "",
                                           " ⚠" if st["party_low"] else ""))
        if s.get("takilan"):                                                        # 4.8
            L.append("⚠ Takılmış olabilir: " + ", ".join("%s (%d dk drop yok)" % (n, m) for n, m in s["takilan"].items()))
    inv = s.get("inv") or {}
    if inv.get("visible"):
        L.append("Envanter: %d / %d dolu%s" % (inv["used"], inv["total"], " ⚠" if st.get("inv") else ""))
    g = s.get("my_genie")
    if g and g.get("running") is not None:
        L.append("Genie: %s" % ("açık" if g["running"] else "KAPALI ⚠"))
    net = s.get("gold_net")
    L.append("Coin: %s%s" % (core.fmt_coin(s["coins"]), " · altın net %s%s" % ("+" if net >= 0 else "−", core.fmt_coin(abs(net)))
                              if net is not None else ""))
    if s.get("gold_start") is not None:          # 4.8: takibe devamda şimdiki altın ilk okumaya dek bilinmez
        L.append("Altın: başlangıç %s → şimdi %s" % (core.fmt_int(s["gold_start"]), core.fmt_int(s["gold_now"])
                                                       if s.get("gold_now") is not None else "okunmadı (envanteri aç)"))
    act = max(1, s.get("active_sec", 0))
    L.append("Tahmini kazancın: %s%s%s" % (core.fmt_coin(s["value_me"]),
                                            " (saatte ~%s)" % core.fmt_coin(s["value_me"] * 3600.0 / act) if act >= 300 else "",
                                            " · " + core.tl_text(s.get("tl_rate"), s["value_me"]) if s.get("tl_rate") else ""))
    if s.get("goal"):                              # 4.8: oturum hedefi
        L.append("🎯 Oturum %s" % core.goal_text(s))
    rows = own_block(cfg, s)                       # 4.8: partide bulunmuş diğer hesaplar (bu takipte)
    for n, c, d, v in rows:
        L.append("👤 %s: coin %s · drop %d · tahmini %s" % (n, core.fmt_coin(c), d, core.fmt_coin(v)))
    if rows:
        L.append("🧮 Hesapların toplamı: tahmini %s" % core.fmt_coin(s["value_me"] + sum(r[3] for r in rows)))
    tn = s.get("tur_now") or {}
    if s.get("turs"):                                          # 4.7
        L.append("Bu tur (%d): %d dk · %d drop · tahmini %s" % (s.get("tur_n", 1), (time.time() - tn.get("start", time.time())) // 60,
                                                             tn.get("drops", 0), core.fmt_coin(tn.get("value", 0))))
    cl = core.cost_lines(s.get("pots_used"), s.get("pot_prices"), s["value_me"], act, s.get("pot_cost") or None)
    if cl:                                          # 4.6.6: masraf dökümü
        L += cl
    else:
        pl = core.pot_line(s, act)
        if pl:
            L.append(pl)
    L += extra_lines(s)
    if s.get("nearby"):
        L.append("Yakında: %d kişi%s" % (len(s["nearby"]), " · yabancı: " + ", ".join(s["strangers"])
                                         if s.get("strangers") else ""))
    if s["active"]:
        L.append("AKTİF UYARI: " + ", ".join(s["active"]))
    return "\n".join(L)


def session_text(cfg, s):
    """Oturumun tamamı: süre, altın net, coin, kazanç, mob, drop, uyarılar."""
    act = max(1, s.get("active_sec", 0))
    L = ["Süre: %s%s" % (core._hms(act), " · %s" % cfg["spot"] if cfg.get("spot") else "")]
    rows = own_block(cfg, s)                       # 4.8: partide bulunmuş diğer hesaplar
    if rows:
        L.append("👤 %s" % s["main"])
    net = s.get("gold_net")
    if net is not None:
        L.append("Altın: %s → %s" % (core.fmt_int(s["gold_start"]), core.fmt_int(s["gold_now"])))
        L.append("Altın net: %s%s (saatte ~%s)" % ("+" if net >= 0 else "−", core.fmt_coin(abs(net)),
                                                   core.fmt_coin(abs(net) * 3600.0 / act)))
    L.append("Coin: %s · tahmini kazancın %s%s" % (core.fmt_coin(s["coins"]), core.fmt_coin(s["value_me"]),
                                                   " (%s)" % core.tl_text(s.get("tl_rate"), s["value_me"])
                                                   if s.get("tl_rate") else ""))
    if s.get("goal"):                               # 4.8: oturum hedefi
        L.append("🎯 Oturum %s" % core.goal_text(s))
    cl = core.cost_lines(s.get("pots_used"), s.get("pot_prices"), s["value_me"], act, s.get("pot_cost") or None)
    if cl:                                          # 4.6.6: masraf dökümü
        L += cl
    else:
        pl = core.pot_line(s, act)
        if pl:
            L.append(pl)
    if s.get("kills"):
        L.append("Kesilen mob: %d%s%s" % (s["kills"], " · %s" % s["mob"] if s.get("mob") else "", core.kills_drop_note(s)))
    L.append("Drop: senin %d · parti %d" % (drops_total(s, True), drops_total(s)))
    if rows:
        L += own_lines(rows, s["value_me"], s.get("pot_cost") or 0)
    o = s.get("ortak")
    if o and o.get("n"):                              # 4.8: ortak loot hesaplaşması
        import ortak_drop
        me = (o.get("kisiler") or {}).get(o.get("sen")) or {}
        L.append("🤝 Ortak değerli drop: %d · payın %s · elinde %s" % (
            o["n"], core.fmt_coin(me.get("pay", 0)), core.fmt_coin(me.get("elinde", 0))))
        L += ["   " + x for x in ortak_drop.aktarim_satirlari(o.get("aktarim") or [], o.get("sen"), core.fmt_coin)]
    _ev, summary = core._event_summary(s)
    L.append("Uyarılar: %s" % summary)
    return "\n".join(L)


def summary_text(cfg, s, base, started_at):
    """Son özetten bu yana olanlar (saatlik özet ve /ozet). 4.8: 'Diğer hesaplarım' varsa her biri ayrı blokta
    (coin payı, drop, tahmini kazanç) ve hesapların toplamı. base: önceki özetin tabanı (None: takibin başı).
    Dönüş: (metin, yeni taban)."""
    now = time.time()
    own = own_chars(cfg, s)
    cur = {"t": now, "coins": s["coins"], "gold": s.get("gold_net"), "kills": s.get("kills", 0),
           "drops": drops_total(s, True), "pdrops": drops_total(s), "alarms": sum(
               1 for e in s["events"] if len(e) > 3 and e[3] == "alarm"),
           "value": s.get("value_me", 0), "cost": s.get("pot_cost", 0) or 0, "used": dict(s.get("pots_used") or {}),
           "own": {n: own_now(s, n) for n in own}}
    b = base or {"t": started_at or now, "coins": 0, "gold": 0 if cur["gold"] is not None else None,
                           "kills": 0, "drops": 0, "pdrops": 0, "alarms": 0, "value": 0, "cost": 0, "used": {}}
    mins = max(1, int(round((now - b["t"]) / 60.0)))
    L = ["📊 Son %s özeti%s" % ("%d dk" % mins if mins < 120 else "%.1f saat" % (mins / 60.0),
                                " · " + cfg["spot"] if cfg.get("spot") else "")]
    # 4.8: yalnız partide olan diğer hesaplar: şu an partide görünüyor ya da bu aralıkta coin / drop aldı
    party = set(s.get("party_names") or [])
    rows = []
    for n in own:
        c, o = cur["own"][n], (b.get("own") or {}).get(n) or {"coins": 0, "drops": 0, "value": 0}
        dc, dd, dvn = c["coins"] - o["coins"], c["drops"] - o["drops"], c["value"] - o["value"]
        if n in party or dc or dd:
            rows.append((n, dc, dd, dvn))
    if rows:
        L.append("👤 %s" % s["main"])
    if cur["gold"] is not None and b["gold"] is not None:
        d = cur["gold"] - b["gold"]
        L.append("Altın net: %s%s" % ("+" if d >= 0 else "−", core.fmt_coin(abs(d))))
    L.append("Coin: +%s · mob: %d" % (core.fmt_coin(cur["coins"] - b["coins"]), cur["kills"] - b["kills"]))
    L.append("Drop: senin %d · parti %d" % (cur["drops"] - b["drops"], cur["pdrops"] - b["pdrops"]))
    # 4.6.6: bu aralıktaki kazanç, masraf dökümü ve net
    dv = cur["value"] - b.get("value", 0)
    L.append("Tahmini kazanç: +%s%s" % (core.fmt_coin(dv), " (%s)" % core.tl_text(s.get("tl_rate"), dv)
                                        if s.get("tl_rate") else ""))
    if s.get("goal"):                               # 4.8: oturum hedefi
        L.append("🎯 Oturum %s" % core.goal_text(s))
    du = {k: n - (b.get("used") or {}).get(k, 0) for k, n in cur["used"].items()}
    L += core.cost_lines(du, s.get("pot_prices"), dv, (now - b["t"]), (cur["cost"] - b.get("cost", 0)) or None)
    if rows:
        L += own_lines(rows, dv, cur["cost"] - b.get("cost", 0))
    na = cur["alarms"] - b["alarms"]
    L.append("Yeni uyarı: %s" % ("%d" % na if na else "yok"))
    if s["active"]:
        L.append("⚠ Şu an süren: %s" % ", ".join(s["active"]))
    L.append("Toplam süre: %s" % core._hms(s.get("active_sec", 0)))
    return "\n".join(L), cur


# ------------------------------------------------------------------ 4.8: değerli eşyalar · canlı
def valuable_lines(s, rates_fn, itemdb, market, limit=8):
    """Değerli işaretli eşyalar: bu oturum, son drop'tan beri kaç mob, geçmişe göre kaç mobda bir, değeri.
    rates_fn(mob) -> {ad: (mob, adet)}: geçmişteki düşme oranı; market: ko_piyasa.Market ya da None."""
    live = (s or {}).get("valuable_live") or {}
    if not live:
        return ["Değerli işaretli eşya yok (Eşyalar sekmesinde 'Değerli' işaretle)."]
    mob = s.get("mob") or ""
    rates = rates_fn(mob)
    info = market.info() if market else {}
    esya = info.get("_esya") or {}
    now = time.time()
    rows = []
    for name, d in live.items():
        kills, n = rates.get(name, (0, 0))
        price = (s.get("item_market") or {}).get(name) or itemdb.price(name)
        m = esya.get(name.lower()) or {}
        src = ""
        if (s.get("item_market") or {}).get(name) and m.get("t"):
            src = " (%s · %s)" % ("elle" if m.get("elle") else "pazar",
                                  datetime.datetime.fromtimestamp(m["t"]).strftime("%d.%m %H:%M"))
        head = "💎 %s%s" % (name, " — %s%s" % (core.fmt_coin(price), src) if price else "")
        if d["n"]:
            who = ", ".join("%s%s" % (k, " ×%d" % v if v > 1 else "") for k, v in d["who"].items())
            ago = int((now - d["last_t"]) // 60)
            l2 = "   bu oturum %d (%s) · son: %s, %d dk önce · o zamandan beri %d mob" % (
                d["n"], who, d["last_who"], ago, d["kills_since"])
        else:
            l2 = "   bu oturum yok · %d mobdur düşmedi" % d["kills_since"]
        if n:
            every = kills / float(n)
            l3 = "   geçmiş%s: %d kez / %d mob → her ~%d mobda 1 · şu an %%%d yolunda" % (
                " (%s)" % mob if mob else "", n, kills, round(every), min(999, round(100.0 * d["kills_since"] / every)))
        elif kills:
            l3 = "   geçmiş%s: %d mobda hiç düşmedi" % (" (%s)" % mob if mob else "", kills)
        else:
            l3 = ""
        rows.append(((0 if d["n"] else 1 if n else 2), -(d["last_t"] or 0), (kills / float(n)) if n else 1e12,
                     [head, l2] + ([l3] if l3 else [])))
    rows.sort(key=lambda r: r[:3])
    out = []
    shown = [r for r in rows if r[0] < 2][:limit]
    for r in shown:
        out += r[3]
    rest = len(rows) - len(shown)
    if rest:
        out.append("+%d değerli eşya bu oturumda düşmedi, geçmişte de bu mobda görülmedi" % rest)
    b = market.blocked() if market else None
    if b:
        out.append("Not: pazar fiyat servisi şu an cevap vermiyor (%s); fiyatlar son başarılı "
                   "çekimden. Seyrek denenir: sonraki deneme ~%s." % (
                       b.get("why", "engel"), datetime.datetime.fromtimestamp(b["next"]).strftime("%d.%m %H:%M")))
    return out


# ------------------------------------------------------------------ gün / hafta özeti
def period_title(kind, day):
    """kind='gun': o günün başlığı; 'hafta': day'den başlayan 7 günün başlığı."""
    if kind == "gun":
        return "📅 Günlük özet · %s %s" % (day.strftime("%d.%m.%Y"), DAYS[day.weekday()])
    end = day + datetime.timedelta(days=6)
    return "📈 Haftalık özet · %s – %s" % (day.strftime("%d.%m"), end.strftime("%d.%m.%Y"))


def period_text(d, title, own=None, main=""):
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
