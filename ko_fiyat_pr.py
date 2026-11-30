# -*- coding: utf-8 -*-
"""KO Takip 4.5 — fiyat değişikliklerini depoya Değişiklik İsteği (PR) olarak gönderme.

Takip bitince / program kapanırken: yerel esyalar.json'da son eşitlemeden (esyalar_sunucu.json) bu yana
DEĞİŞEN eşyalar bulunur, depodaki güncel listenin üstüne yalnızca bunlar yazılır ve 'fiyat-<kullanıcı>' dalına
gönderilir. O dal için açık PR yoksa açılır, varsa aynı PR güncellenir. Birleştirmeyi depo sahibi yapar.
4.8: depo GitHub'a taşındı (dmrkfuat/Ko_Analiz): GitHub API kullanılır (git gerekmez). Token: GitHub > Settings >
Developer settings > Fine-grained tokens, yalnız bu depo, 'Contents' ve 'Pull requests' okuma-yazma (Ayarlar > Sistem >
GitHub token). (Eskiden git.uxidee.com / Forgejo.)
"""
import base64, json, re, urllib.error, urllib.parse, urllib.request

import itemdb

API = "https://api.github.com"
OWNER, REPO, BASE, PATH = "dmrkfuat", "Ko_Analiz", "main", "esyalar.json"


class PRError(Exception):
    pass


def _http(method, url, token, data=None, timeout=20):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    rq = urllib.request.Request(url, data=body, method=method, headers={
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json", "User-Agent": "KO-Takip"})
    rq.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(rq, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as e:
        return e.code, None


# ------------------------------------------------------------- hesaplama (ağsız)
def local_changes(local, base):
    """Son eşitlemeden bu yana yerelde eklenen / değişen eşyalar: {ad: kayıt}. Silinenler gönderilmez.
    local, base: parse_items_json çıktısı. Yalnızca takma ad (OCR yazımı) eklenmesi değişiklik sayılmaz."""
    out = {}
    for name, it in local.items():
        b = base.get(name)
        if b is None or any(it[f] != b[f] for f in ("price", "valuable", "junk")):
            # 4.7.3: değerli eşyanın fiyatını silmek (-> 0, fiyatı pazardan gelsin diye) ortak listeye gönderilmez:
            # pazar sunucusu yazılı olmayanlar için o eşya değersiz olurdu
            if (b is not None and it.get("valuable") and not it.get("price") and b.get("price")
                    and it["valuable"] == b["valuable"] and it["junk"] == b["junk"]):
                continue
            out[name] = it
    return out


def build_content(remote_data, changes):
    """Depodaki esyalar.json'un üstüne yalnızca değişiklikleri yazar (başkasının eklediği korunur).
    Dönüş: (metin, gerçekten değişen ad listesi)."""
    remote = itemdb.parse_items_json(remote_data)
    changed = []
    for name, it in changes.items():
        r = remote.get(name)
        if r is not None and all(r[f] == it[f] for f in ("price", "valuable", "junk")):
            continue                                  # depoda zaten aynı (ör. önceki PR birleştirilmiş)
        al = list(r["aliases"]) if r else []
        al += [a for a in it.get("aliases", []) if a not in al and a != name]
        remote[name] = {"price": it["price"], "valuable": it["valuable"], "junk": it["junk"], "aliases": al}
        changed.append(name)
    text = json.dumps({"items": [dict(name=n, **v) for n, v in remote.items()]}, ensure_ascii=False, indent=1)
    return text, changed


def describe(changes, remote_data):
    remote = itemdb.parse_items_json(remote_data)
    L = []
    for n in sorted(changes):
        it, r = changes[n], remote.get(n)
        tag = "değersiz" if it["junk"] else ("★ değerli, " if it["valuable"] else "") + "{:,}".format(it["price"]).replace(",", ".")
        L.append("- %s: %s%s" % (n, tag, "" if r is None else " (önce: %s)" % (
            "değersiz" if r["junk"] else "{:,}".format(r["price"]).replace(",", "."))))
    return "\n".join(L)


# ------------------------------------------------------------------ gönderim
def send(token, local_data, base_data, http=None, api=API, who=""):
    """Değişiklikleri gönderir. Dönüş: {"status": "yok" | "ayni" | "acildi" | "guncellendi", "pr": no, "url", "items"}.
    Hata: PRError (Türkçe açıklamalı)."""
    if not token:
        raise PRError("Token yok (Ayarlar > Sistem > GitHub token)")
    http = http or _http
    changes = local_changes(itemdb.parse_items_json(local_data), itemdb.parse_items_json(base_data or {}))
    if not changes:
        return {"status": "yok", "items": []}
    repo = "%s/repos/%s/%s" % (api, OWNER, REPO)
    # token depo üzerinden doğrulanır (yalnız bu depoya yetkili token kullanıcı bilgisini okuyamayabilir); dal / başlık
    # için karakter adı (who) kullanılır
    st, rp = http("GET", repo, token)
    if st in (401, 403) or (st == 200 and not rp):
        raise PRError("Token geçersiz ya da süresi dolmuş (HTTP %s)" % st)
    if st != 200:
        raise PRError("Depoya ulaşılamadı (HTTP %s)" % st)
    if not (rp.get("permissions") or {}).get("push"):
        raise PRError("Bu token'la depoya yazma iznin yok (depo sahibinden yetki iste)")
    login = who
    if not login:
        st, me = http("GET", api + "/user", token)
        login = (me or {}).get("login") if st == 200 else ""
    login = login or "kullanici"
    me = {"login": login}
    branch = "fiyat-" + (re.sub(r"[^a-z0-9-]+", "-", login.lower()).strip("-") or "kullanici")
    st, cur = http("GET", "%s/contents/%s?ref=%s" % (repo, PATH, BASE), token)
    if st != 200 or not cur:
        raise PRError("Depodaki eşya listesi okunamadı (HTTP %s)" % st)
    remote_data = json.loads(base64.b64decode(cur["content"]).decode("utf-8-sig"))
    text, names = build_content(remote_data, changes)
    if not names:
        return {"status": "ayni", "items": []}          # depoda zaten hepsi var
    # açık PR var mı?
    st, pulls = http("GET", "%s/pulls?state=open&per_page=50" % repo, token)
    pr = next((p for p in (pulls or []) if (p.get("head") or {}).get("ref") == branch), None)
    if pr is None:
        # açık PR yok: dalı main'den baştan oluştur (eski, birleştirilmiş dal varsa silinir)
        http("DELETE", "%s/git/refs/heads/%s" % (repo, urllib.parse.quote(branch)), token)
        st, ref = http("GET", "%s/git/ref/heads/%s" % (repo, BASE), token)
        sha = ((ref or {}).get("object") or {}).get("sha") if st == 200 else None
        st, _ = http("POST", "%s/git/refs" % repo, token, {"ref": "refs/heads/" + branch, "sha": sha}) if sha else (st, None)
        if st not in (200, 201):
            raise PRError("Depoda dal açılamadı (HTTP %s) — depoya yazma iznin olmayabilir" % st)
    st, onb = http("GET", "%s/contents/%s?ref=%s" % (repo, PATH, urllib.parse.quote(branch)), token)
    if st != 200 or not onb:
        raise PRError("Daldaki eşya listesi okunamadı (HTTP %s)" % st)
    old = base64.b64decode(onb["content"]).decode("utf-8-sig")
    if old.strip() != text.strip():
        msg = "Eşya fiyatları: %s" % ", ".join(names[:6]) + (" …" if len(names) > 6 else "")
        st, _ = http("PUT", "%s/contents/%s" % (repo, PATH), token, {
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"), "sha": onb["sha"],
            "branch": branch, "message": msg})
        if st not in (200, 201):
            raise PRError("Eşya listesi gönderilemedi (HTTP %s)" % st)
    body = ("KO Takip'in otomatik gönderdiği fiyat değişiklikleri (%s):\n\n%s\n\n"
            "Depodaki güncel listenin üstüne yalnızca bu eşyalar yazıldı." % (me.get("login"), describe(
                {n: changes[n] for n in names}, remote_data)))
    if pr is None:
        st, pr = http("POST", "%s/pulls" % repo, token, {
            "head": branch, "base": BASE, "title": "Eşya fiyatları (%s)" % me.get("login"), "body": body})
        if st not in (200, 201) or not pr:
            raise PRError("Değişiklik İsteği açılamadı (HTTP %s)" % st)
        status = "acildi"
    else:
        http("PATCH", "%s/pulls/%d" % (repo, pr["number"]), token, {"body": body})
        status = "guncellendi"
    return {"status": status, "pr": pr.get("number"), "url": pr.get("html_url"), "items": names}
