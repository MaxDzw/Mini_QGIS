# -*- coding: utf-8 -*-
"""
Widok mapy: środek (cx, cy) w metrach + skala [piksel/metr], rozmiar okna i DPI.
Niezależny od Tk – można go testować i używać do eksportu.
"""
import math

MIN_SCALE, MAX_SCALE = 1e-4, 500.0       # piksel/metr (≈ 1:38 mln … 1:8)
MAX_HISTORY = 100


class View:
    def __init__(self, width=800, height=600, dpi=96.0):
        self.w, self.h, self.dpi = width, height, dpi
        self.cx = self.cy = 0.0
        self.scale = 1.0
        self._back, self._forward = [], []

    # ---- przeliczenia ---------------------------------------------------------
    def resize(self, w, h, dpi=None):
        self.w, self.h = max(1, int(w)), max(1, int(h))
        if dpi:
            self.dpi = float(dpi)

    def to_screen(self, x, y):
        return (x - self.cx) * self.scale + self.w / 2.0, self.h / 2.0 - (y - self.cy) * self.scale

    def to_world(self, sx, sy):
        return self.cx + (sx - self.w / 2.0) / self.scale, self.cy - (sy - self.h / 2.0) / self.scale

    def extent(self):
        x0, y1 = self.to_world(0, 0)
        x1, y0 = self.to_world(self.w, self.h)
        return (x0, y0, x1, y1)

    def mm_to_px(self, mm):
        return mm * self.dpi / 25.4

    # ---- skala 1:N ------------------------------------------------------------
    def denominator(self):
        """Mianownik skali mapy (1:N) dla bieżącego DPI ekranu."""
        return (self.dpi / 0.0254) / self.scale

    def set_denominator(self, n):
        self.scale = self._clamp((self.dpi / 0.0254) / max(1.0, float(n)))

    @staticmethod
    def _clamp(s):
        return max(MIN_SCALE, min(MAX_SCALE, s))

    # ---- zmiany widoku --------------------------------------------------------
    def pan_pixels(self, dx, dy):
        """Przesunięcie zawartości mapy o (dx, dy) pikseli ekranu."""
        self.cx -= dx / self.scale
        self.cy += dy / self.scale

    def zoom_at(self, sx, sy, factor):
        """Zmiana skali z zachowaniem punktu pod kursorem."""
        wx, wy = self.to_world(sx, sy)
        self.scale = self._clamp(self.scale * factor)
        self.cx = wx - (sx - self.w / 2.0) / self.scale
        self.cy = wy + (sy - self.h / 2.0) / self.scale

    def fit(self, bbox, margin=0.04):
        x0, y0, x1, y1 = bbox
        bw, bh = x1 - x0, y1 - y0
        self.cx, self.cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        if bw <= 0 and bh <= 0:
            self.scale = 1.0
            return
        sw = self.w / bw if bw > 0 else float('inf')
        sh = self.h / bh if bh > 0 else float('inf')
        self.scale = self._clamp(min(sw, sh) * (1.0 - margin))

    # ---- historia (wstecz / naprzód) -----------------------------------------
    def state(self):
        return (self.cx, self.cy, self.scale)

    def remember(self):
        """Zapamiętaj bieżący widok PRZED jego zmianą."""
        st = self.state()
        if not self._back or self._back[-1] != st:
            self._back.append(st)
            del self._back[:-MAX_HISTORY]
        self._forward.clear()

    def back(self):
        if not self._back:
            return False
        self._forward.append(self.state())
        self.cx, self.cy, self.scale = self._back.pop()
        return True

    def forward(self):
        if not self._forward:
            return False
        self._back.append(self.state())
        self.cx, self.cy, self.scale = self._forward.pop()
        return True

    def clear_history(self):
        self._back.clear()
        self._forward.clear()

    def can_back(self):
        return bool(self._back)

    def can_forward(self):
        return bool(self._forward)
