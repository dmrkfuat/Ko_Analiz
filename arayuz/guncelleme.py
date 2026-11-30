# -*- coding: utf-8 -*-
"""Güncelleme: yeni sürümü denetleme, indirme (SHA256 doğrulamalı), bırakılan _yeni.exe'yi uygulama ve
takibi sürdürerek yeniden başlatma."""
import os, re, subprocess, threading, time, traceback

from tkinter import messagebox

import core
from ortam import FROZEN, APP_DIR, log_error


class GuncellemeBolumu(object):
    """App'in güncelleme metotları."""

    # ------------------------------------------------- 4.3: güncelleme bildirimi
    def _check_update(self):
        """Açılışta depodaki son sürüme bakar (arka planda; hata olursa sessiz)."""
        if not self.cfg.get("update_check", True):
            return
        token = (self.cfg.get("gh_token") or "").strip()

        def job():
            try:
                import json as _json
                import urllib.request as _ur
                rq = core.gh_request(core.RELEASES_API, token)
                with _ur.urlopen(rq, timeout=10) as r:
                    rel = _json.loads(r.read().decode("utf-8")) or {}
                tag = rel.get("tag_name", "")
            except Exception:
                return
            if core.version_tuple(tag) > core.version_tuple(core.VERSION):
                asset = next((a for a in rel.get("assets") or [] if a.get("name") == "KO_Takip.exe"), None)
                # 4.8: özel depoda tarayıcı adresi tokenla inmez: API adresi (application/octet-stream) kullanılır
                url = ((asset or {}).get("url") if token else (asset or {}).get("browser_download_url")) or ""
                m = re.search(r"sha-?256\W{0,3}([0-9a-fA-F]{64})", rel.get("body") or "", re.I)
                trusted = url.startswith(core.UPDATE_HOSTS) and m is not None

                def show():
                    new = not self._upd_release or self._upd_release[0] != tag.lstrip("vV")
                    if asset and FROZEN and trusted:      # 4.8: yalnız bizim depo + sürüm notundaki SHA256 ile
                        self._upd_release = (tag.lstrip("vV"), url, int(asset.get("size") or 0), m.group(1).lower())
                    self._update_label()
                    self.add_event("Yeni sürüm %s çıktı: %s" % (tag, core.RELEASES_URL), "info")
                    if new and self._upd_release and self.tg.ready():        # 4.8: telefondan kurulabilir
                        self.tg.send_text("⬆ KO Takip %s çıktı (kurulu: %s). Kurmak için /guncelle" % (tag, core.VERSION),
                                          silent=True, kind="surum")
                self.q.put(("ui", show, None))
        threading.Thread(target=job, daemon=True).start()

    # ------------------------------------------- 4.8: güncelle ve yeniden başlat
    def _check_staged(self):
        """Program klasörüne bırakılmış 'KO_Takip_<sürüm>_yeni.exe' var mı (yalnız exe olarak çalışırken)."""
        self._upd_staged = core.staged_update(APP_DIR) if FROZEN else None
        self._update_label()
        if self._upd_staged and os.environ.get("KO_TAKIP_TEST_GUNCELLE") and not getattr(self, "_upd_test_done", False):
            self._upd_test_done = True                   # yalnız otomatik test için: onaysız uygula
            self.after(1500, lambda: self._apply_update(*self._upd_staged))

    def _update_label(self):
        st, rel = getattr(self, "_upd_staged", None), self._upd_release
        if self._upd_busy:
            return
        if st:
            txt = "⟳  Yeni sürüm hazır (%s) — Güncelle ve yeniden başlat" % st[1]
        elif rel:
            txt = "⬆  Yeni sürüm %s çıktı — İndir, güncelle ve yeniden başlat" % rel[0]
        else:
            txt = ""
        if self.lbl_update.cget("text") != txt:
            self.lbl_update.config(text=txt)

    def _update_click(self):
        st, rel = getattr(self, "_upd_staged", None), self._upd_release
        if self._upd_busy:
            return
        if st:
            self._apply_update(st[0], st[1])
        elif rel:
            self._download_update(*rel)
        else:
            self._open_releases()

    def _download_update(self, ver, url, size, sha256, ask=True):
        """ask=False: onay pencereleri açılmaz (Telegram'dan /guncelle: komutu yazmak onaydır)."""
        if not url or (ask and not messagebox.askokcancel(
                "KO Takip", "KO Takip %s indirilsin mi? (~%d MB)\n\nİnince güncelleme için onay istenir." % (ver, size // 1048576 or 190))):
            return
        self._upd_busy = True
        part = os.path.join(APP_DIR, "KO_Takip_%s_yeni.exe.part" % ver)
        final = os.path.join(APP_DIR, "KO_Takip_%s_yeni.exe" % ver)

        def job():
            err = None
            try:
                import urllib.request as _ur, hashlib as _hl
                if not url.startswith(core.UPDATE_HOSTS):
                    raise IOError("beklenmeyen indirme adresi")
                tok = (self.cfg.get("gh_token") or "").strip() if url.startswith(core.GH_API) else ""
                rq = core.gh_request(url, tok, accept="application/octet-stream")
                got, last = 0, 0.0
                h = _hl.sha256()
                with _ur.urlopen(rq, timeout=30) as r, open(part, "wb") as f:
                    if not r.geturl().startswith(core.UPDATE_CDN):
                        raise IOError("indirme başka bir adrese yönlendirildi")
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                        h.update(b)
                        got += len(b)
                        if time.time() - last > 0.5:
                            last = time.time()
                            pct = " %%%d" % (100 * got // size) if size else ""
                            self.q.put(("ui", lambda t="⬇  İndiriliyor%s (%d MB)" % (pct, got // 1048576):
                                        self.lbl_update.config(text=t), None))
                if size and got != size:
                    raise IOError("eksik indi (%d / %d bayt)" % (got, size))
                if h.hexdigest() != sha256:
                    raise IOError("SHA256 tutmadı (dosya bozuk ya da değiştirilmiş): kurulmadı")
                os.replace(part, final)
            except Exception as e:
                err = str(e)
                try:
                    os.remove(part)
                except OSError:
                    pass

            def done():
                self._upd_busy = False
                if err:
                    log_error("güncelleme indirme", err)
                    self.lbl_update.config(text="⬆  İndirme başarısız — tekrar denemek için tıkla")
                    self.add_event("Güncelleme indirilemedi: %s" % err, "warn")
                    if not ask:
                        self.tg.send_text("Güncelleme indirilemedi: %s" % err)
                    return
                self._check_staged()
                if not ask:
                    self.tg.send_text("⟳ %s indi, kuruluyor: program yeniden açılacak." % ver)
                    self.after(3000, lambda: self._apply_update(final, ver, ask=False))
                    return
                self._apply_update(final, ver)              # indirilen (SHA256'sı doğrulanmış) dosya
            self.q.put(("ui", done, None))
        threading.Thread(target=job, daemon=True).start()

    def _apply_update(self, new_exe, new_ver, ask=True):
        resume = bool(self.worker)
        msg = ("KO Takip %s → %s\n\n%s"
               "Program kapanıp yeni sürümle açılacak%s. Bir önceki sürüm yedek olarak klasörde kalır.\n\nDevam?" % (
                   core.VERSION, new_ver,
                   "Süren takip bitirilmez: kaydedilip yeni sürümde kaldığı yerden devam eder (drop'lar, coin, "
                   "süre, saatlik özet).\n" if resume else "",
                   " ve takip kendiliğinden devam edecek" if resume else ""))
        if ask and not os.environ.get("KO_TAKIP_TEST_GUNCELLE") and not messagebox.askokcancel("KO Takip — güncelle", msg):
            return
        try:
            pids = [os.getpid()]
            try:
                pp = os.getppid()               # PyInstaller tek dosya: üst süreç exe'yi kilitler
                if pp and os.path.basename(_proc_exe(pp) or "").lower() == "ko_takip.exe":
                    pids.append(pp)
            except Exception:
                pass
            if self.worker:
                # 4.8: duraklatılmış takip yeni sürümde de duraklatılmış sürer (bitirme duraklatmayı kaldırır: önce bak)
                was_paused = bool(self.worker.tracker.paused)
                tr = self._finish_worker()
                # 4.8: takip bitirilmez (rapor / geçmiş / 'Takip bitti' yok): yeni sürüm kaldığı yerden sürdürür.
                # Kaydedilemezse eskisi gibi bitirilir (veri kaybolmasın).
                if tr and not self._save_resume(tr, paused=was_paused):
                    self._end_session(tr, show=False)
            import tempfile
            ps1 = os.path.join(tempfile.gettempdir(), "ko_takip_guncelle_%d.ps1" % os.getpid())
            text = core.update_script(APP_DIR, new_exe, core.VERSION, new_ver, pids, resume,
                                      os.path.join(APP_DIR, "Raporlar", "guncelleme_kaydi.txt"))
            with open(ps1, "w", encoding="utf-8-sig") as f:
                f.write(text)
            flags = 0x00000200 | 0x08000000     # NEW_PROCESS_GROUP | NO_WINDOW (DETACHED_PROCESS ile PowerShell açılmıyor)
            # PyInstaller tek dosya: yeniden açılan exe bu sürecin _PYI_* değişkenlerini devralırsa kapanmış eski
            # sürümün geçici klasörünü arar ve 'Error' penceresi verir -> temiz ortam
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS"))}
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                              "-File", ps1], creationflags=flags, close_fds=True, env=env)
        except Exception:
            log_error("güncelleme", traceback.format_exc())
            if ask:
                messagebox.showerror("KO Takip", "Güncelleme başlatılamadı (hata_kaydi.txt).")
            else:
                self.tg.send_text("Güncelleme başlatılamadı (ayrıntı: hata_kaydi.txt).")
            return
        self._quit_for_update()

    def _quit_for_update(self):
        try:
            self._price_pr(blocking=True)
        except Exception:
            log_error("fiyat PR (güncelleme)", traceback.format_exc())
        if self.tray:
            self.tray.stop()
        self.destroy()

    def _open_releases(self):
        try:
            import webbrowser
            webbrowser.open(core.RELEASES_URL)
        except Exception:
            pass


def _proc_exe(pid):
    """4.8: bir sürecin exe yolu (Windows); bulunamazsa None."""
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return buf.value
        finally:
            k.CloseHandle(h)
    except Exception:
        pass
    return None
