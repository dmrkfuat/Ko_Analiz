# -*- coding: utf-8 -*-
"""Pazar fiyatları (4.8: Pazar Fiyat API) ve ortak eşya listesinin (esyalar.json) depodan eşitlenmesi."""
import json, os, threading, time

import tkinter as tk

import core
import itemdb
from ortam import APP_DIR


class PazarBolumu(object):
    """App'in pazar fiyatı ve eşya listesi eşitleme metotları."""

    def _valuable_names(self):
        """Pazardan fiyatı sorulan adlar: Değerli eşyalar ve onların kullanılan + seviyeleri ('Raptor (+7)')."""
        return sorted(n for n, v in self.itemdb.items.items() if v.get("valuable")) + \
            self.itemdb.level_labels(valuable=True)

    def _learn_base_grades(self):
        """4.8: eşyanın düştüğü + seviyesi pazardan öğrenilir: düz adıyla ilanı olan eşya +0'dır (takılar, seviyesiz
        eşyalar), yalnız '(+1)' ekiyle bulunan +1 (silah / zırh). Bellekte tutulur, esyalar.json'a yazılmaz (pazar
        turu eşya dosyasını değiştirmez); kullanıcının Eşyalar'daki seçimi önceliklidir. Değişen olduysa True."""
        es = self.market.info().get("_esya") or {}
        changed = False
        for n in list(self.itemdb.items):
            m = es.get(n.lower())
            if not m or m.get("elle") or not (m.get("sell") or m.get("buy")):
                continue
            changed = self.itemdb.learn_base_grade(n, 1 if m.get("var") == "+1" else 0) or changed
        return changed

    def _market_items_now(self):
        """4.6.9: değerli eşyaların pazardan drop değeri (ayar kapalıysa / sunucu yoksa boş: listedeki fiyat)."""
        if not (self.cfg.get("market_enabled") and self.cfg.get("market_items_auto", True)
                and (self.cfg.get("market_server") or "").strip()):
            return {}
        return self.market.item_prices(self.cfg, self._valuable_names())

    def _market_tick(self):
        """4.6.4: pazar fiyatlarını arka planda yenile (ayar değişince hemen, sonra birkaç saatte bir)."""
        items = self._valuable_names()
        if not (self.cfg.get("market_server") or "").strip() or not self.cfg.get("market_enabled"):
            return
        if not self._market_force and not self.market.due(self.cfg, items=items):
            return
        if self.market.refresh_async(dict(self.cfg), done=lambda snap: self.q.put(("ui", self._market_done, None)),
                                     items=items):
            self._market_force = False

    def _market_done(self):
        w = self.worker
        if self._learn_base_grades() and w:                      # 4.8: düşen + seviyesi (takılar +0)
            w.tracker.update_itemdb(self.itemdb.copy())
        if w:
            # 4.8: pazardan yeni veri her geldiğinde SÜREN takip de en son fiyatlarla hesaplanır (pot masrafı, değerli
            # drop değeri). Eskiden takip başındaki fiyat sabitlenir, yalnız Başlat'tan sonraki 2 dk içinde gelen veri
            # uygulanırdı; Pazar Fiyat API'sinin ilk turu ~3 dk sürünce takip eski önbellek fiyatlarıyla kalıyordu.
            # Pazarda o an fiyatı olmayan eşyanın son bilinen fiyatı kalır; Telegram'dan elle yazılan fiyat pazar
            # önbelleğinde durduğu için korunur.
            if self.cfg.get("market_enabled"):
                mp = self.market.prices(self.cfg)
                if mp:
                    w.tracker.market_prices = mp
            cur = dict(w.tracker.market_item_prices or {})
            cur.update(self._market_items_now())
            w.tracker.market_item_prices = cur
            self._market_apply_until = 0
            self.last_version = -1
        if self.lbl_market is not None:
            try:
                self.lbl_market.config(text=self._market_label())
            except tk.TclError:
                pass
        try:
            self._fill_items()                                   # 4.8: Eşyalar'daki pazar sütunu
        except tk.TclError:
            pass

    def _market_label(self):
        if not (self.cfg.get("market_server") or "").strip():
            return "sunucu yazılmadı"
        return "\n".join(self.market.text(core.fmt_coin, self.cfg)) or "—"

    # ------------------------------------------------- 4.4: ortak eşya listesi
    ITEMS_BASE = os.path.join(APP_DIR, "esyalar_sunucu.json")   # son eşitlemedeki sunucu listesi (birleştirme tabanı)

    def _sync_items(self):
        """Açılışta depodaki esyalar.json'u indirir ve yerel listeye katar (arka planda; hata olursa sessiz)."""
        if not self.cfg.get("items_sync", True):
            return

        token = (self.cfg.get("gh_token") or "").strip()

        def job():
            try:
                import urllib.request as _ur
                # 4.8: GitHub (özel depo: token ile API'den ham dosya; tokensız herkese açık ham adres)
                rq = core.gh_request(core.ITEMS_API, token, accept="application/vnd.github.raw") if token else \
                    core.gh_request(core.ITEMS_RAW, accept="*/*")
                with _ur.urlopen(rq, timeout=15) as r:
                    data = json.loads(r.read().decode("utf-8-sig"))
                remote = itemdb.parse_items_json(data)
            except Exception:
                return
            if remote:
                self.q.put(("ui", lambda: self._apply_items(data, remote), None))
        threading.Thread(target=job, daemon=True).start()

    def _apply_items(self, data, remote):
        base = None
        try:
            with open(self.ITEMS_BASE, encoding="utf-8") as f:
                base = itemdb.parse_items_json(json.load(f))
        except (OSError, ValueError):
            pass
        before = json.dumps(self.itemdb.items, sort_keys=True)
        added, updated = itemdb.merge_remote(self.itemdb, remote, base)
        if json.dumps(self.itemdb.items, sort_keys=True) != before:
            self._items_changed()
        try:
            with open(self.ITEMS_BASE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        if added or updated:
            parts = []
            if added:
                parts.append("%d yeni eşya (%s%s)" % (len(added), ", ".join(added[:5]), "…" if len(added) > 5 else ""))
            if updated:
                parts.append("%d eşya güncellendi (%s%s)" % (len(updated), ", ".join(updated[:5]),
                                                             "…" if len(updated) > 5 else ""))
            self.add_event("Ortak eşya listesinden: " + " · ".join(parts), "info")
