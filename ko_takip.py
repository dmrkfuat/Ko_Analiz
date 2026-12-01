# -*- coding: utf-8 -*-
"""KO Takip - Knight Online ekran takip uygulaması.
Sadece ekrana bakar (OCR); oyuna dokunmaz, telefon araması yapmaz.

Giriş noktası (python ko_takip.py ya da KO_Takip.exe). Kod bölümlere ayrılmıştır:
  ortam.py     uygulama klasörü, dosya yolları, hata kaydı
  okuma.py     okuma döngüsü (Worker) ve tek kare yakalama
  tracker.py   sayaçlar ve uyarı mantığı (Tracker; parçaları takip/ klasöründe)
  metinler.py  Telegram ve özet metinleri
  arayuz/      ana pencere (App): her sekme ve her iş (oturum, Telegram, güncelleme ...) ayrı dosyada
Bu dosya eski adları da verir (ko_takip.App, ko_takip.Worker, ko_takip.HISTORY_PATH ...)."""
import os, sys, json, time, threading, queue, datetime, traceback, re, collections, subprocess

import ortam
import uyum
from ortam import (FROZEN, APP_DIR, CFG_PATH, REPORT_DIR, SHOT_DIR, ERR_LOG, ITEMS_PATH, HISTORY_PATH, STATUS_PATH,
                   RESUME_PATH, MARKET_PATH, CAPTURE_DIAG_PATH, log_error, save_cfg_file, open_path, set_autostart)

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, simpledialog

try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)   # ekran ölçeklendirmesinde gerçek piksel koordinatları
except Exception:
    pass

try:
    import cv2
    from PIL import Image, ImageTk
    import core
    import capture
    import tracker
    import itemdb
    import tray as traymod
    import ui
    import ko_telegram as tgmod
    import ko_fiyat_pr
    import ko_piyasa
    import analiz
    import metinler                      # Telegram / özet metinleri
    import okuma                         # okuma döngüsü (Worker), tek kare yakalama
    from okuma import Worker, grab_game, write_capture_diag
    import mini                          # 4.8: mini bilgi ekranı
    import arayuz
    from arayuz import App
    from arayuz.ortak import (REGION_HELP, REGION_STEPS, BG, FG, PANEL, MUTED, DIM, GOOD, BAD, WARN, GOLD, GREEN, AMBER,
                              BLUE, PURPLE, EVENT_COLORS, MAX_EVENTS, CAPTURE_MODES, KIND_LABELS, _ago_txt)
except Exception:                                    # pragma: no cover - kurulum eksikse
    _tb = traceback.format_exc()
    log_error("başlangıç", _tb)
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror("KO Takip", "Gerekli paketler yüklenemedi:\n\n%s\n\nKur_ve_Baslat.bat'ı tekrar çalıştır."
                         % _tb.strip().splitlines()[-1])
    sys.exit(1)

# ------------------------------------------------------------------ eski adlar
# ko_takip.X = ... (testler yolları, time, grab_game ... böyle değiştirir) eskiden bu dosyada olan kodun taşındığı
# modüllere de yazılır (yalnız onlara: core / tracker gibi kendi adları olan modüllere değil). Bkz. uyum.py.
uyum.eski_adlari_yansit(__name__, [ortam, metinler, okuma] + arayuz.MODULLER)

# bölünmeden önce bu dosyada tanımlı olan / buradan kullanılan adlar (ko_takip.X ile okunabilsin)
__all__ = ["App", "Worker", "grab_game", "write_capture_diag", "main", "log_error", "save_cfg_file", "open_path",
           "set_autostart", "FROZEN", "APP_DIR", "CFG_PATH", "REPORT_DIR", "SHOT_DIR", "ERR_LOG", "ITEMS_PATH",
           "HISTORY_PATH", "STATUS_PATH", "RESUME_PATH", "MARKET_PATH", "CAPTURE_DIAG_PATH", "REGION_HELP",
           "REGION_STEPS", "BG", "FG", "PANEL", "MUTED", "DIM", "GOOD", "BAD", "WARN", "GOLD", "GREEN", "AMBER", "BLUE",
           "PURPLE", "EVENT_COLORS", "MAX_EVENTS", "CAPTURE_MODES", "KIND_LABELS", "_ago_txt",
           "os", "sys", "json", "time", "threading", "queue", "datetime", "traceback", "re", "collections",
           "subprocess",
           "tk", "tkfont", "ttk", "messagebox", "simpledialog", "cv2", "Image", "ImageTk", "core", "capture", "tracker",
           "itemdb", "traymod", "ui", "tgmod", "ko_fiyat_pr", "ko_piyasa", "analiz", "metinler", "okuma", "mini"]


_crash_file = None


def crash_log():
    """4.8 (birleştirme, Engin'in başlatıcısından): ani kapanmaların izi. Yerel (C) kütüphane çökmesinde Python hata
    veremez, program iz bırakmadan kapanır; faulthandler o anda bütün iş parçacıklarının nerede olduğunu
    cokme_kaydi.txt'ye yazar. Yakalanmayan iş parçacığı hataları da hata_kaydi.txt'ye düşer (eskiden hiç görünmüyordu)."""
    global _crash_file
    try:
        import faulthandler
        path = os.path.join(ortam.APP_DIR, "cokme_kaydi.txt")
        try:
            if os.path.getsize(path) > 300 * 1024:           # dosya büyümesin: son 60 KB kalır
                with open(path, "rb") as f:
                    f.seek(-60 * 1024, 2)
                    tail = f.read()
                with open(path, "wb") as f:
                    f.write(tail)
        except OSError:
            pass
        _crash_file = open(path, "a", encoding="utf-8")
        _crash_file.write("\n=== %s · KO Takip v%s açıldı (pid %d) — aşağısı boşsa çökme olmadı ===\n"
                          % (time.strftime("%d.%m.%Y %H:%M:%S"), core.VERSION, os.getpid()))
        _crash_file.flush()
        faulthandler.enable(file=_crash_file, all_threads=True)
    except Exception:
        pass

    def hook(args):
        if args.exc_type is SystemExit:
            return                                  # iş parçacığının olağan çıkışı (varsayılan davranış gibi)
        try:
            log_error("iş parçacığı (%s)" % getattr(args.thread, "name", "?"),
                      "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        except Exception:
            pass
    threading.excepthook = hook


def main():
    # 4.8: aynı klasörden tek pencere; güncellemeden sonra açılan sürüm eski sürümün kapanmasını bekler (2 dk),
    # yine de kapanmazsa güncelleme yarıda kalmasın diye açılır
    upd = "--guncellendi" in sys.argv
    if not ortam.tek_pencere(wait=120 if upd else 0) and not upd:
        ortam.zaten_acik()
        return
    crash_log()
    try:
        App(start_hidden="--tepside" in sys.argv, resume="--devam" in sys.argv,
            updated="--guncellendi" in sys.argv, web="--web" in sys.argv).mainloop()
    except Exception:
        tb = traceback.format_exc()
        log_error("ana", tb)
        try:
            messagebox.showerror("KO Takip", "Beklenmeyen hata:\n%s\n\nAyrıntı: hata_kaydi.txt" % tb.strip().splitlines()[-1])
        except Exception:
            pass


if __name__ == "__main__":
    main()
