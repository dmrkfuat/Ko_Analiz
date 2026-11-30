# -*- coding: utf-8 -*-
"""Sistem tepsisi simgesi (pystray). pystray yoksa ya da çalışmazsa sessizce devre dışı kalır."""
from PIL import Image, ImageDraw, ImageFont

try:
    import pystray
except Exception:  # pragma: no cover
    pystray = None


def make_icon_image(size=64):
    gold, dark = (214, 170, 60, 255), (24, 31, 46, 255)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([1, 1, size - 2, size - 2], radius=size // 5, fill=dark, outline=gold,
                        width=max(2, size // 20))
    font = None
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "segoeuib.ttf"):
        try:
            font = ImageFont.truetype(name, int(size * 0.44))
            break
        except Exception:
            pass
    if font is None:
        font = ImageFont.load_default()
    box = d.textbbox((0, 0), "KO", font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), "KO", fill=gold, font=font)
    return img


class Tray(object):
    """Menü: Göster, Başlat, Durdur ve Rapor, Çıkış. Geri çağrılar tepsi iş parçacığından gelir;
    arayüzde çalıştırmak çağıranın işi (kuyruk üzerinden)."""

    def __init__(self, on_show, on_start, on_stop, on_quit, is_running, on_pause=None, is_paused=lambda: False,
                 on_mini=None, is_mini=lambda: False, on_web=None):
        self.icon = None
        if pystray is None:
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem("Göster", lambda icon, item: on_show(), default=True),
                pystray.MenuItem("Başlat", lambda icon, item: on_start(), enabled=lambda item: not is_running()),
                pystray.MenuItem(lambda item: "Devam et" if is_paused() else "Duraklat",
                                 lambda icon, item: on_pause and on_pause(), enabled=lambda item: is_running()),
                pystray.MenuItem("Durdur ve Rapor", lambda icon, item: on_stop(), enabled=lambda item: is_running()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Mini ekran", lambda icon, item: on_mini and on_mini(),       # 4.8
                                 checked=lambda item: is_mini(), visible=on_mini is not None),
                pystray.MenuItem("Web arayüzü", lambda icon, item: on_web and on_web(),        # 4.8 (birleştirme)
                                 visible=on_web is not None),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Çıkış", lambda icon, item: on_quit()))
            self.icon = pystray.Icon("ko_takip", make_icon_image(64), "KO Takip", menu)
            self.icon.run_detached()
        except Exception:
            self.icon = None

    @property
    def ok(self):
        return self.icon is not None

    def notify(self, text, title="KO Takip"):
        if self.icon:
            try:
                self.icon.notify(text[:250], title)
            except Exception:
                pass

    def set_title(self, text):
        if self.icon:
            try:
                self.icon.title = text[:120]
            except Exception:
                pass

    def stop(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None
