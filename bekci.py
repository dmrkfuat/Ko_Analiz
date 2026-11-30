# -*- coding: utf-8 -*-
"""Kilitlenme bekçisi (4.8 birleştirme; Engin'in programındaki motor bekçisinden).

Arayüz döngüsü ya da takip (okuma) döngüsü uzun süre ilerlemezse bütün iş parçacıklarının o an nerede beklediği
hata_kaydi.txt'ye yazılır ve haber verilir. Takılan programda pencere 'yanıt vermiyor'da kalır, neden dışarıdan
görülemez; bu kayıt nedeni gösterir. Bilgisayar uykudan dönünce (bekçinin kendi turları da durmuşsa) geçen süre
takılma sayılmaz."""
import sys, threading, time, traceback

STALL_SEC = 45          # bir döngü bu kadar süre ilerlemezse takılmış sayılır
CHECK_SEC = 10          # denetim aralığı


def thread_dump():
    """Bütün iş parçacıklarının o anki çağrı yığını (metin)."""
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        out.append("--- iş parçacığı %s (%s)" % (names.get(ident, "?"), ident))
        out.append("".join(traceback.format_stack(frame)).rstrip())
    return "\n".join(out)


class Bekci(threading.Thread):
    """beats: () -> {ad: son ilerleme zamanı ya da None (o döngü şu an izlenmiyor)}
    on_stall(ad, kaç sn, döküm): takılma ilk fark edildiğinde bir kez
    on_ok(ad, kaç sn sürdü): takılan döngü yeniden ilerleyince"""

    def __init__(self, beats, on_stall, on_ok=None, stall=STALL_SEC, check=CHECK_SEC):
        super().__init__(name="bekci", daemon=True)
        self.beats, self.on_stall, self.on_ok = beats, on_stall, on_ok
        self.stall, self.check = stall, check
        self.stop_ev = threading.Event()
        self._last = None           # önceki denetimin zamanı
        self._grace = 0.0           # bu ana kadar takılma sayılmaz (uykudan dönüş)
        self._told = {}             # ad -> takılmanın fark edildiği an

    def step(self, now=None):
        """Bir denetim turu. Dönüş: bu turda takıldığı bildirilen [(ad, kaç sn)]."""
        now = time.time() if now is None else now
        if self._last is not None and now - self._last > self.check * 3:
            self._grace = now + self.stall          # bekçinin kendisi de durmuş: bilgisayar uyudu / süreç askıdaydı
        self._last = now
        try:
            beats = dict(self.beats() or {})
        except Exception:
            return []
        out = []
        for name, t in beats.items():
            late = (now - t) if t else 0.0
            if t is None or late < self.stall:
                since = self._told.pop(name, None)
                if since is not None and t is not None and self.on_ok:
                    self._call(self.on_ok, name, now - since)
                continue
            if now < self._grace or name in self._told:
                continue
            self._told[name] = now
            out.append((name, late))
        if out:
            try:
                dump = thread_dump()
            except Exception:
                dump = "(iş parçacığı dökümü alınamadı)"
            for name, late in out:
                self._call(self.on_stall, name, late, dump)
        return out

    @staticmethod
    def _call(fn, *a):
        try:
            fn(*a)
        except Exception:
            pass

    def run(self):
        while not self.stop_ev.wait(self.check):
            self.step()

    def stop(self):
        self.stop_ev.set()
