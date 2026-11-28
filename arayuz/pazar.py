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
        return sorted(n for n, v in self.itemdb.items.items() if v.get("valuable"))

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
        if w and time.time() <= self._market_apply_until:
            # 4.7.3: Başlat'ta istenen güncel veri geldi: bu takip onunla hesaplansın
            w.tracker.market_prices = self.market.prices(self.cfg) if self.cfg.get("market_enabled") else {}
            w.tracker.market_item_prices = self._market_items_now()
            self._market_apply_until = 0
            self.last_version = -1
        if w and self.cfg.get("market_enabled") and not w.tracker.market_prices:
            w.tracker.market_prices = self.market.prices(self.cfg)     # takip pazar fiyatı yokken başladıysa
            self.last_version = -1
        if w:
            # 4.7.5: takip sürerken değerli listesine yeni eşya eklendiyse onun pazar fiyatı da süren takibe girer;
            # takipte zaten olan eşyaların fiyatı değişmez (takip başında sabitlenir)
            cur = dict(w.tracker.market_item_prices or {})
            new = {k: v for k, v in self._market_items_now().items() if k not in cur}
            if new:
                cur.update(new)
                w.tracker.market_item_prices = cur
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

        def job():
            try:
                import urllib.request as _ur
                rq = _ur.Request(core.ITEMS_URL, headers={"User-Agent": "KO-Takip/%s" % core.VERSION})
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
