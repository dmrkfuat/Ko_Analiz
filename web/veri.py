# -*- coding: utf-8 -*-
"""Web arayüzünün verisi: takipçinin anlık görüntüsünden ve uygulamanın durumundan tarayıcıya giden sözlükler.

Tk'siz, saf işlevler. Sunucunun iş parçacığından çağrılır ve YALNIZ okur: takipçi anlık görüntüsünü kendi kilidi
altında kopyalayıp verir (Tracker.snapshot); uygulamanın sözlükleri okunurken arayüz iş parçacığı onları değiştirirse
(çok seyrek: eşya düzenleme, takip bitişi) okuma bir-iki kez yeniden denenir. Hiçbir işlev arayüz nesnesine (Tk)
dokunmaz, hiçbir şeyi değiştirmez; komutlar ayrı yoldan gider (App.web_komut -> arayüz iş parçacığı).

Sayılar ham gider (coin, saniye, epoch); biçimleme sayfada yapılır. Gizli hiçbir şey gitmez: ayarın yalnız sayfanın
gösterdiği birkaç alanı (spot, hedef, GB fiyatı) gönderilir; token / anahtar alanları hiç okunmaz."""
import os, time

import analiz
import core

N_DROP = 250          # akışa giden son drop sayısı
N_OLAY = 300          # akışa giden son olay sayısı
N_GECMIS = 500        # geçmiş listesindeki en çok oturum


def dene(fn, default=None, n=3):
    """Başka iş parçacığının değiştirdiği bir sözlüğü / listeyi okurken çıkan 'boyutu değişti' hatasında yeniden dene."""
    for _ in range(n):
        try:
            return fn()
        except RuntimeError:
            time.sleep(0.005)
    return default


def esya_turu(db, label, unknown=()):
    """'unknown' (listede yok) | 'valuable' | 'noearn' (kazanca dahil değil) | 'normal'."""
    if label in unknown:
        return "unknown"
    if db.valuable(label):
        return "valuable"
    if db.noearn(label):
        return "noearn"
    return "normal"


def _seviye(db, label):
    """(asıl eşya ya da '', + seviyesi ya da None): '' = listede olmayan eşya (seviye işaretlenemez)."""
    base, lv = db.resolve(label)
    if base not in db.items:
        return "", None
    return base, (db.base_grade(base) if lv is None else lv)


def kisiler(s, db):
    """Kişi başına droplar: [{ad, ben, coin, deger, adet, esya: [{ad, adet, birim, tur, asil, sv}]}] (sen en üstte)."""
    main, prices, unknown = s["main"], s.get("prices") or {}, s.get("unknown") or ()
    mcoin = s.get("coins_member") or {}
    names = list(s["items"])
    if main not in names:
        names.insert(0, main)
    out = []
    for who in sorted(names, key=lambda n: (n != main, n.lower())):
        ctr = s["items"].get(who) or {}
        rows = []
        for label, c in ctr.items():
            base, lv = _seviye(db, label)
            rows.append({"ad": label, "adet": int(c), "birim": int(prices.get(label, 0) or 0),
                         "tur": esya_turu(db, label, unknown), "asil": base, "sv": lv})
        rows.sort(key=lambda r: (-r["adet"] * r["birim"], -r["adet"], r["ad"].lower()))
        out.append({"ad": who, "ben": who == main, "coin": int(s["coins"] if who == main else mcoin.get(who, 0) or 0),
                    "deger": int((s.get("value") or {}).get(who, 0) or 0), "adet": int(sum(ctr.values())), "esya": rows})
    return out


def droplar(s, db, n=N_DROP):
    """Son droplar, en yenisi başta: [[zaman, kim, etiket, birim değer, tür, asıl eşya, + seviyesi]]."""
    prices, unknown = s.get("prices") or {}, s.get("unknown") or ()
    out = []
    for t, who, label in reversed((s.get("drops") or [])[-n:]):
        base, lv = _seviye(db, label)
        out.append([t, who, label, int(prices.get(label, 0) or 0), esya_turu(db, label, unknown), base, lv])
    return out


def ortak(s):
    """Ortak loot kartı (ana ekrandaki kartla aynı durumlar): soru / açık / kapalı, kişiler, payın özeti."""
    lo, o = s.get("loot") or {}, s.get("ortak") or {}
    sen = lo.get("sen")
    out = {"soru": bool(lo.get("ask")), "acik": bool(lo.get("on")), "karar": bool(lo.get("karar")),
           "parti": bool(lo.get("party")), "slot": lo.get("slot") or "", "kisiler": list(lo.get("kisiler") or []),
           "sen": sen, "n": int(o.get("n") or 0), "pay": 0, "net": 0, "satirlar": list(o.get("lines") or [])}
    if o.get("n"):
        me = (o.get("kisiler") or {}).get(sen) or {}
        out["pay"], out["net"] = int(me.get("pay", 0) or 0), int(me.get("net", 0) or 0)
    return out


def oturum(s, db):
    """Süren takibin sayfaya giden hâli (s: Tracker.snapshot(), db: takipçinin eşya listesi)."""
    act = max(1, int(s.get("active_sec") or 0))
    val, st = int(s.get("value_me") or 0), s.get("state") or {}
    k = int(s.get("kills") or 0)
    g = s.get("my_genie")
    if g is None or g.get("running") is None:
        genie = {"durum": "bilinmiyor", "dk": 0, "uyari": False}
    elif g["running"]:
        genie = {"durum": "acik", "dk": 0, "uyari": False}
    else:
        genie = {"durum": "kapali", "dk": int((time.time() - (g.get("stopped") or time.time())) // 60),
                 "uyari": bool(g.get("alarmed"))}
    inv, wt, me = s.get("inv") or {}, s.get("weight"), s.get("self") or {}
    ie, we, pe, pu = s.get("inv_eta"), s.get("weight_eta"), s.get("pots_eta") or {}, s.get("pots_used") or {}
    tn = s.get("tur_now") or {}
    d = s.get("dbg") or {}
    return {
        "ana": s["main"], "sure": act, "basladi": s.get("started"), "duraklatildi": bool(s.get("paused")),
        "kazanc": val, "kazanc_parti": int(s.get("value_total") or 0),
        "coin": int(s.get("coins") or 0), "coin_parti": int(s.get("coins_party") or s.get("coins") or 0),
        "saatlik": val * 3600.0 / act if act >= 120 else 0,
        "coin_saatlik": int(s.get("coins") or 0) * 3600.0 / act if act >= 120 else 0,
        "net": int(s.get("net_me") if s.get("net_me") is not None else val), "pot_masraf": int(s.get("pot_cost") or 0),
        "altin": {"bas": s.get("gold_start"), "simdi": s.get("gold_now"), "net": s.get("gold_net")},
        "mob": {"n": k, "saatlik": int(round(k * 3600.0 / act)) if act >= 300 and k else 0, "ad": s.get("mob") or "",
                "vurus": int(s.get("kills_hit") or 0), "drop": int(s.get("kills_drop") or 0)},
        "hedef": {"v": int(s.get("goal") or 0), "tamam": bool(s.get("goal_hit")), "metin": core.goal_text(s)},
        "tl": s.get("tl_rate"),
        "durum": {a: bool(b) for a, b in st.items()}, "aktif": list(s.get("active") or []),
        "parti": {"simdi": s.get("party_now"), "ref": s.get("ref") or 0, "solo": bool(s.get("solo")),
                  "kaynak": s.get("party_src") or "",
                  "adlar": list(s.get("party_names") or []), "takilan": dict(s.get("takilan") or {})},
        "genie": genie,
        "envanter": {"dolu": inv.get("used"), "toplam": inv.get("total"), "gorunur": bool(inv.get("visible")),
                     "okundu": bool(inv.get("seen")), "kalan_sn": ie[1] if ie and ie[1] and ie[1] > 0 else None},
        "agirlik": {"simdi": wt[0], "en_cok": wt[1], "kalan_sn": we[1] if we and we[1] and we[1] > 0 else None}
        if wt and wt[1] else None,
        "can": list(me["hp"]) if me.get("hp") else None, "mana": list(me["mp"]) if me.get("mp") else None,
        "potlar": [{"ad": n, "adet": c, "kalan_sn": (pe.get(n) or (0, None))[1], "harcanan": int(pu.get(n) or 0)}
                   for n, c in (s.get("pots") or {}).items()],
        "kisiler": kisiler(s, db), "droplar": droplar(s, db),
        "coinler": [[t, int(c)] for t, c in (s.get("coin_recent") or [])][-40:],
        "saatler": [int(v) for v in (s.get("hourly") or [])],
        "son30": {"drop": int(s.get("drops_30") or 0), "coin": int(s.get("coins_30") or 0),
                  "deger": int(s.get("value_30") or 0)},
        "ortak": ortak(s),
        "sorular": [{"tur": q.get("kind"), "ad": q.get("name"), "kim": q.get("who") or ""}
                    for q in (s.get("esya_soru") or [])],
        "tur": {"n": int(s.get("tur_n") or 1), "bas": s.get("tur_start"), "geri": bool(s.get("tur_undo")),
                "drop": int(tn.get("drops") or 0), "deger": int(tn.get("value") or 0), "biten": len(s.get("turs") or [])},
        "slot": s.get("slot") or "", "konum": list(s["pos"]) if s.get("pos") else None,
        "satis": {a: int(b) for a, b in (s.get("satis") or {}).items()},
        "yakin": {"adlar": list(s.get("nearby") or []), "yabanci": list(s.get("strangers") or [])},
        "okuma": {"kaynak": d.get("source") or "-", "ms": d.get("ms") or 0, "uyari": d.get("warn") or "",
                  "hata": d.get("errors") or 0},
    }


def uyari(app):
    """Uyarı şeridi: son uyarı / değerli drop ({saat, metin, tur, kapandi, suruyor}) ya da None."""
    a = app.alarm
    if not a:
        return None
    try:
        on = bool(app._alarm_condition())
    except Exception:
        on = False
    return {"saat": a.get("time"), "t": a.get("t"), "metin": a.get("text"), "tur": a.get("kind"),
            "kapandi": bool(a.get("acked")), "suruyor": on}


def olaylar(app, n=N_OLAY):
    """Canlı olaylar (ana ekrandaki listeyle aynı kaynak), en yenisi başta: [[zaman, metin, tür]]."""
    log = getattr(app, "_ev_log", None)
    if not log:
        return []
    rows = dene(lambda: list(log), []) or []
    return [list(r) for r in reversed(rows[-n:])]


def durum(app):
    """Sayfanın saniyede bir çektiği durum. Takip yokken 'oturum' None'dır."""
    cfg, w = app.cfg, app.worker
    out = {"surum": core.VERSION, "simdi": time.time(), "calisiyor": w is not None, "sessiz": bool(getattr(app, "muted", False)),
           "spot": cfg.get("spot", "") or "", "tl": core.tl_rate(cfg), "gb_tl": str(cfg.get("gb_tl") or ""),
           "gb_coin": int(cfg.get("gb_coin") or 0), "hedef": int(cfg.get("goal") or 0),
           "uyari": uyari(app), "devam": getattr(app, "_rs_data", None), "olaylar": olaylar(app),
           "oturum": None, "saat": 0, "son_rapor": getattr(app, "_web_son_rapor", None)}
    if w is not None:
        tr = w.tracker
        snap = tr.snapshot()
        out["oturum"] = oturum(snap, tr.itemdb)
        out["saat"] = int(tr.active_seconds())
        bench = getattr(app, "spot_bench", None)        # 4.8 (birleştirme): spot ortalamasına göre
        out["kiyas"] = bench(snap) if bench else None
    return out


def esyalar(app):
    """Eşyalar sayfası: liste (fiyat, tür, kazanca dahil, + seviye fiyatları, düşen seviye) ve pazarın son fiyatları."""
    db, cfg = app.itemdb, app.cfg
    info = app.market.info() if getattr(app, "market", None) is not None else {}
    es = info.get("_esya") or {}

    def pazar(m):
        if not m or not (m.get("sell") or m.get("buy")):
            return None
        return {"s": m.get("sell"), "a": m.get("buy"), "elle": bool(m.get("elle")), "ek": m.get("var") or "", "t": m.get("t")}

    def build():
        rows = []
        for n in sorted(list(db.items), key=str.lower):
            v = db.items.get(n)
            if v is None:
                continue
            lv = db.levels(n)
            rows.append({"ad": n, "fiyat": int(v.get("price") or 0),
                         "tur": "valuable" if v.get("valuable") else ("junk" if v.get("junk") else "normal"),
                         "haric": bool(v.get("noearn")), "seviye": {str(k): p for k, p in lv.items()},
                         "dusen": db.base_grade(n), "yazim": len(v.get("aliases") or []), "pazar": pazar(es.get(n.lower())),
                         "pazar_sv": {str(k): pazar(es.get(("%s (+%d)" % (n, k)).lower())) for k in lv}})
        return rows

    return {"esyalar": dene(build, []) or [],
            "pazar": {"acik": bool(cfg.get("market_enabled") and (cfg.get("market_server") or "").strip()),
                      "sunucu": (cfg.get("market_server") or "").strip(), "t": info.get("_t"),
                      "kip": cfg.get("market_item_mode", "satis"), "mesgul": bool(getattr(app.market, "busy", False))
                      if getattr(app, "market", None) is not None else False, "hata": info.get("_err") or ""}}


def _rapor_var(app, s):
    try:
        return bool(app._report_path(s.get("report")))
    except Exception:
        return False


def gecmis(app, n=N_GECMIS):
    """Geçmiş sayfası: oturumlar (en yenisi başta) ve bugünkü GB fiyatıyla TL oranı."""
    ses = dene(lambda: list(app.history.sessions), []) or []
    rows = []
    for s in reversed(ses[-n:]):
        r = analiz.session_row(s)
        rows.append({"id": s.get("id"), "spot": s.get("spot") or "", "bas": s.get("start"), "bit": s.get("end"),
                     "sure": r["dur"], "coin": r["coins"], "kazanc": r["value"], "pot": r["pot"], "net": r["net"],
                     "mob": r["kills"], "mob_ad": s.get("mob") or "", "olay": r["events"], "ana": s.get("main") or "",
                     "rapor": _rapor_var(app, s), "tl": s.get("tl_rate"),
                     "drop": sum(sum(c.values()) for c in (s.get("items") or {}).values())})
    return {"oturumlar": rows, "tl": core.tl_rate(app.cfg), "toplam": len(ses)}


def oturum_ayrinti(app, sid):
    """Geçmişteki bir oturumun ayrıntısı (masaüstündeki ayrıntı paneliyle aynı içerik): [{d: düzen, p: [[metin, etiket]]}]."""
    s = dene(lambda: app.history.get(sid))
    if not s:
        return None
    rows = [{"d": kind, "p": [[t, tag] for t, tag in segs]} for kind, segs in analiz.session_detail(s, app._cur_price)]
    return {"id": s.get("id"), "satirlar": rows, "rapor": _rapor_var(app, s),
            "rapor_ad": os.path.basename(s.get("report") or "")}
