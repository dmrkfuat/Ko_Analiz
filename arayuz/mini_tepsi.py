# -*- coding: utf-8 -*-
"""Mini bilgi ekranı (oyunun üstündeki yazı katmanı), sistem tepsisi, sesi kapatma / hep üstte, uyarı sesi, görev
çubuğunu yanıp söndürme ve uyarı şeridi."""
import ctypes, datetime, threading, time, traceback

import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, simpledialog

import capture
import core
import itemdb
import mini
import tray as traymod
import ui
from arayuz.ortak import FG, PANEL, WARN, GOLD
from ortam import log_error, save_cfg_file


class MiniTepsiBolumu(object):
    """App'in mini ekran, tepsi ve uyarı metotları."""

    def toggle_mute(self):
        self.muted = not self.muted
        self.cfg["alarm_sound"] = not self.muted
        save_cfg_file(self.cfg)
        self._mute_label()

    def _mute_label(self):
        self.btn_mute.config(text="🔕 Ses kapalı" if self.muted else "🔔 Ses açık")

    # ---------------------------------------------------- 4.8: mini bilgi ekranı
    def toggle_mini(self, on=None, save=True):
        """Mini ekranı açar/kapatır; açık olup olmadığı ayara yazılır (program açılınca aynı hâlde gelir).
        4.8: pencere değil, oyunun solunda saydam yazılar (tıklamalar oyuna geçer)."""
        if on is None:
            on = self.mini is None
        if on and self.mini is None:
            try:
                self.mini = mini.MiniOverlay(self, pos=self.cfg.get("mini_xy", ""), size=self.cfg.get("mini_size", "normal"),
                                             area_fn=self._game_area, on_move=self._mini_moved,
                                             font=self.cfg.get("mini_font", "segoe"),
                                             spacing=self.cfg.get("mini_spacing", "normal"),
                                             outline=self.cfg.get("mini_outline", "kalin"),
                                             opacity=self.cfg.get("mini_opacity", 100))
            except Exception:
                log_error("mini ekran", traceback.format_exc())
                self.mini = None
                return
            self._mini_render(self.last_snap if self.worker else None)
            if save:
                self.add_event("Mini ekran açıldı (oyunun solunda). Yerini ya da yazı boyutunu değiştirmek için "
                               "'Mini ekran' düğmesine sağ tıkla.", "info")
        elif not on and self.mini is not None:
            try:
                self.mini.destroy()
            except Exception:
                pass
            self.mini = None
        self.btn_mini.set_kind("blue" if self.mini else "ghost")
        if save and bool(self.cfg.get("mini_open")) != (self.mini is not None):
            self.cfg["mini_open"] = self.mini is not None
            save_cfg_file(self.cfg)

    def _mini_menu(self, e):
        """'Mini ekran' düğmesine sağ tık: aç/kapat, yerini değiştir, varsayılan yer, yazı boyutu."""
        m = tk.Menu(self, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
        on = self.mini is not None
        m.add_command(label="Mini ekranı kapat" if on else "Mini ekranı aç", command=lambda: self.toggle_mini(not on))
        if on and self.mini.moving:
            m.add_command(label="Yeri kilitle", command=lambda: self.mini and self.mini.set_moving(False))
        else:
            m.add_command(label="Yerini değiştir (sürükle)",
                          command=lambda: (self.toggle_mini(True), self.mini and self.mini.set_moving(True)))
        m.add_command(label="Varsayılan yere al (solda)", command=self._mini_reset_pos,
                      state="normal" if self.cfg.get("mini_xy") else "disabled")
        m.add_separator()
        cur = self.cfg.get("mini_size", "normal")
        for k, name, _s in mini.SIZES:
            m.add_command(label=("● " if k == cur else "   ") + "Yazı: " + name, command=lambda k=k: self._mini_size(k))
        fsub = tk.Menu(m, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
        curf = self.cfg.get("mini_font", "segoe")
        if curf not in [k for k, _n, _f in mini.FONTS]:
            curf = "segoe"
        fams = set(tkfont.families(self))
        for k, name, fam in mini.FONTS:
            if fam in fams:                                                # her ad kendi yazı tipiyle görünür
                fsub.add_command(label=("● " if k == curf else "   ") + name, font=(fam, 10, "bold"),
                                 command=lambda k=k: self._mini_font(k))
        m.add_cascade(label="Yazı tipi", menu=fsub)
        for title, key, table, default in (("Satır aralığı", "mini_spacing", mini.SPACINGS, "normal"),
                                           ("Yazı kenarı", "mini_outline", mini.OUTLINES, "kalin"),
                                           ("Saydamlık", "mini_opacity", mini.OPACITIES, 100)):
            lsub = tk.Menu(m, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
            cur = self.cfg.get(key, default)
            if cur not in [k for k, _n, _v in table]:
                cur = default
            for k, name, _v in table:
                lsub.add_command(label=("● " if k == cur else "   ") + name,
                                 command=lambda key=key, k=k: self._mini_look(key, k))
            m.add_cascade(label=title, menu=lsub)
        m.add_separator()
        sub = tk.Menu(m, tearoff=0, bg=ui.PANEL2, fg=FG, activebackground="#1f3b63", activeforeground="white")
        hide = mini.parse_hide(self.cfg.get("mini_hide"))
        for k, name in mini.PARTS:
            sub.add_command(label=("   " if k in hide else "✓ ") + name, command=lambda k=k: self._mini_part(k))
        m.add_cascade(label="Satırlar", menu=sub)
        goal = int(self.cfg.get("mini_goal_hour") or 0)
        m.add_command(label="Saatlik hedefi değiştir… (şu an %s%s)" % (core.fmt_coin(goal or mini.GOAL_HOUR),
                                                                    "" if goal else ", varsayılan"),
                      command=self._mini_goal_ask)
        if goal:
            m.add_command(label="Varsayılan saatlik hedefe dön (%s)" % core.fmt_coin(mini.GOAL_HOUR),
                          command=lambda: self._mini_goal_set(0))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def _mini_moved(self, dx, dy):
        self.cfg["mini_xy"] = "" if dx is None else "%d,%d" % (dx, dy)
        save_cfg_file(self.cfg)

    def _mini_reset_pos(self):
        if self.mini is not None:
            self.mini.reset_pos()
        else:
            self._mini_moved(None, None)

    def _mini_size(self, size):
        self.cfg["mini_size"] = size
        save_cfg_file(self.cfg)
        if self.mini is not None:
            self.mini.set_size(size)

    def _mini_look(self, key, value):
        """Görünüm menüleri: mini_spacing / mini_outline / mini_opacity."""
        self.cfg[key] = value
        save_cfg_file(self.cfg)
        if self.mini is not None:
            self.mini.set_look(**{{"mini_spacing": "spacing", "mini_outline": "outline", "mini_opacity": "opacity"}[key]: value})

    def _mini_font(self, key):
        self.cfg["mini_font"] = key
        save_cfg_file(self.cfg)
        if self.mini is not None:
            self.mini.set_font(key)

    def _mini_part(self, key):
        """Satırlar menüsü: bir parçayı açar/kapatır (ayarda kapatılanlar tutulur)."""
        hide = mini.parse_hide(self.cfg.get("mini_hide"))
        hide ^= {key}
        self.cfg["mini_hide"] = ",".join(k for k, _n in mini.PARTS if k in hide)
        save_cfg_file(self.cfg)
        self._mini_render(self.last_snap if self.worker else None)

    def _mini_goal_ask(self):
        goal = int(self.cfg.get("mini_goal_hour") or 0) or mini.GOAL_HOUR
        while True:
            t = simpledialog.askstring("KO Takip – Saatlik hedef",
                                       "Her saatte ulaşmak istediğin kazanç (ör. 2m, 1.5m, 800k).\n"
                                       "Mini ekranda saatin yanında bu saatin yüzdesi ve saatin bitmesine kalan süre "
                                       "görünür; her saat sıfırdan başlar.\nBoş bırakırsan varsayılan %s olur."
                                       % core.fmt_coin(mini.GOAL_HOUR),
                                       initialvalue=core.fmt_coin(goal), parent=self)
            if t is None:
                return
            try:
                self._mini_goal_set(int(itemdb.parse_price(t)))
                return
            except ValueError:
                messagebox.showwarning("KO Takip", "'%s' okunamadı. Örnek: 2m, 1.5m, 800k" % t, parent=self)

    def _mini_goal_set(self, goal):
        self.cfg["mini_goal_hour"] = max(0, int(goal))
        save_cfg_file(self.cfg)
        self._mini_render(self.last_snap if self.worker else None)

    def _game_area(self):
        """4.8: mini ekranın yerleştiği alan: oyun penceresinin iç alanı (x, y, genişlik, yükseklik).
        Oyun simge durumundaysa 'gizli'; bulunamazsa None (ekran). Takip yokken pencere 5 sn'de bir aranır."""
        w = self.worker
        hwnd = getattr(getattr(w, "cap", None), "hwnd", None) if w else None
        if not hwnd:
            hwnd, t = self._game_win
            if time.time() - t >= 5.0:
                try:
                    hwnd = capture.find_game_window(self.cfg.get("game_process"), title=self.cfg.get("game_title", ""))[0]
                except Exception:
                    hwnd = None
                self._game_win = (hwnd, time.time())
        if not hwnd:
            return None
        try:
            if not capture.is_window(hwnd):
                self._game_win = (None, 0.0)
                return None
            if capture.is_iconic(hwnd):
                return "gizli"
            return capture.client_rect(hwnd)
        except Exception:
            return None

    def _mini_render(self, s):
        m = self.mini
        if m is None:
            return
        try:
            w = self.worker
            src = (s or {}).get("dbg", {}).get("source") if s else None
            ctx = {"running": w is not None, "paused": bool(w and w.tracker.paused),
                   "active_sec": w.tracker.active_seconds() if w and self.started_at else 0,
                   "alarm": self.alarm, "alarm_on": self._alarm_condition(), "alert_ttl": 300,
                   "inv_enabled": self.cfg.get("inv_enabled"), "weight_enabled": self.cfg.get("weight_enabled"),
                   "pots_enabled": self.cfg.get("pots_enabled"), "valuable": self.itemdb.valuable,
                   "gold_enabled": self.cfg.get("gold_enabled"), "genie_enabled": self.cfg.get("genie_enabled"),
                   "hide": mini.parse_hide(self.cfg.get("mini_hide")), "goal": int(self.cfg.get("mini_goal_hour") or 0),
                   "overlap": self._overlap_region(m.rect()) if src == "ekran" and m.winfo_ismapped() else None}
            m.render(mini.view(s if w else None, ctx), flash=self._flash)
        except tk.TclError:
            self.mini = None                 # pencere dışarıdan kapandı
        except Exception:
            log_error("mini ekran", traceback.format_exc())

    def toggle_topmost(self):
        self.cfg["topmost"] = bool(self.var_top.get())
        self.attributes("-topmost", self.cfg["topmost"])
        save_cfg_file(self.cfg)

    # ------------------------------------------------------------ tepsi
    def _setup_tray(self):
        want = bool(self.cfg.get("tray_enabled", True))
        if want and not self.tray:
            ui = lambda fn: (lambda: self.q.put(("ui", fn, None)))
            t = traymod.Tray(ui(self.show_from_tray), ui(self.start), ui(self.stop), ui(self._close),
                             lambda: self.worker is not None, ui(self.toggle_pause),
                             lambda: bool(self.worker and self.worker.tracker.paused),
                             on_mini=ui(self.toggle_mini), is_mini=lambda: self.mini is not None,
                             on_web=ui(self.web_ac))
            self.tray = t if t.ok else None
        elif not want and self.tray:
            self.tray.stop()
            self.tray = None

    def _on_unmap(self, e):
        if e.widget is self and self.tray and self.cfg.get("tray_enabled") and self.state() == "iconic":
            self.after(50, self.hide_to_tray)

    def hide_to_tray(self):
        if not self.tray:
            self.iconify()
            return
        self.withdraw()
        if not getattr(self, "_tray_hint", False):
            self._tray_hint = True
            self.tray.notify("KO Takip tepside çalışmaya devam ediyor. Açmak için simgeye çift tıkla.")

    def show_from_tray(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass

    # ---------------------------------------------------------- alarm
    def _raise_alarm(self, text, kind="alarm"):
        cur = self.alarm
        if kind == "valuable" and cur and not cur["acked"] and cur["kind"] == "alarm" and self._alarm_condition():
            self._beep(valuable=True)            # süren sorun uyarısını değerli drop ezmesin
        else:
            self.alarm = {"time": datetime.datetime.now().strftime("%H:%M"), "t": time.time(), "text": text, "kind": kind,
                          "acked": False}
            self.last_beep = 0.0 if kind == "alarm" else time.time()
            if kind == "valuable":
                self._beep(valuable=True)
            self._render_alarm()
        self._flash_taskbar()
        if self.tray and self.state() != "normal":
            self.tray.notify(text, "KO Takip – " + ("Değerli drop" if kind == "valuable" else "Uyarı"))

    def ack_alarm(self):
        if self.alarm:
            self.alarm["acked"] = True
            self._running_text = None
            self.set_banner("Takip çalışıyor…" if self.worker else "Hazır.")

    def _alarm_condition(self):
        w = self.worker
        return bool(w and not w.tracker.paused and w.tracker.active_alarms())

    def _render_alarm(self):
        a = self.alarm
        if not a or a["acked"]:
            return
        if a["kind"] == "valuable":
            self.set_banner("💎  %s  %s   — kapatmak için tıkla" % (a["time"], a["text"]), "#1b1b1b", GOLD)
        elif self._alarm_condition():
            self._flash = not self._flash
            self.set_banner("⚠  %s  %s   — kapatmak için tıkla" % (a["time"], a["text"]), "white",
                            "#b8433b" if self._flash else "#7a2a25")
            if not self.muted and time.time() - self.last_beep >= 30:      # sorun sürdükçe 30 sn'de bir
                self.last_beep = time.time()
                self._beep()
        else:
            self.set_banner("Son uyarı %s: %s (şu an normal) — kapatmak için tıkla" % (a["time"], a["text"]),
                            "#1b1b1b", WARN)

    def _running_banner(self, source, warn):
        if self.alarm and not self.alarm["acked"]:
            return
        if self.worker and self.worker.tracker.paused:
            text, fg, bg = "❚❚  Duraklatıldı — hiçbir şey okunmuyor, uyarı verilmiyor. 'Devam' ile sürdür.", "#1b1b1b", WARN
        elif warn:
            text, fg, bg = "⚠ " + warn, "#1b1b1b", WARN
        elif source == "pencere":
            text, fg, bg = "Takip çalışıyor · oyun penceresinden okunuyor (oyunu simge durumuna küçültme)", FG, PANEL
        elif source == "ekran":
            text, fg, bg = "Takip çalışıyor · ekrandan okunuyor (oyun görünür kalmalı, önüne pencere açma)", FG, PANEL
        else:
            text, fg, bg = "Takip çalışıyor…", FG, PANEL
        if text != self._running_text:
            self._running_text = text
            self.set_banner(text, fg, bg)

    def _beep(self, valuable=False):
        if self.muted:
            return
        notes = (880, 1175, 1568, 2093) if valuable else (1200, 900, 1200, 900)

        def run():
            try:
                import winsound
                for f in notes:
                    winsound.Beep(f, 140)
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()      # arayüzü dondurmasın

    def _flash_taskbar(self):
        try:
            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                            ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
            hwnd = int(self.wm_frame(), 16)
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        except Exception:
            pass
