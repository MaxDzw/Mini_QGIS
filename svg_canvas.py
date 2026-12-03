# -*- coding: utf-8 -*-
"""
Płótno SVG o tym samym interfejsie, co tkinter.Canvas (create_polygon / create_line / create_oval /
create_rectangle / create_text / delete). Dzięki temu MapRenderer rysuje identycznie na ekranie
i do pliku wektorowego – bez żadnych bibliotek zewnętrznych.
"""
from xml.sax.saxutils import escape, quoteattr

_STIPPLE_OPACITY = {'gray12': 0.125, 'gray25': 0.25, 'gray50': 0.5, 'gray75': 0.75}
_CAP = {'butt': 'butt', 'round': 'round', 'projecting': 'square'}
_ANCHOR_X = {'w': 'start', 'nw': 'start', 'sw': 'start', 'e': 'end', 'ne': 'end', 'se': 'end'}
_ANCHOR_Y = {'n': 'hanging', 'nw': 'hanging', 'ne': 'hanging', 's': 'baseline', 'sw': 'baseline', 'se': 'baseline'}


def _num(v):
    return ('%.2f' % v).rstrip('0').rstrip('.') or '0'


def _flat(args):
    out = []
    for a in args:
        if isinstance(a, (list, tuple)):
            out.extend(_flat(a))
        else:
            out.append(float(a))
    return out


def _col(c, default='none'):
    return default if c in ('', None) else c


class SvgCanvas:
    def __init__(self, width, height, dpi=96.0, background='#f5f5f5'):
        self.width, self.height, self.dpi = width, height, dpi
        self.background = background
        self._items = []                       # (id, tagi, fragment SVG)
        self._next = 1

    # ---- wspólne -------------------------------------------------------------
    def _add(self, tags, frag):
        tags = (tags,) if isinstance(tags, str) else tuple(tags or ())
        i = self._next
        self._next += 1
        self._items.append((i, tags, frag))
        return i

    def delete(self, *tags):
        if not tags or 'all' in tags:
            self._items = []
        else:
            ts = set(tags)
            self._items = [it for it in self._items if not (ts & set(it[1]))]

    def _stroke(self, color, width, dash=None, cap=None, join=None):
        if color in ('', None):
            return ' stroke="none"'
        s = f' stroke={quoteattr(color)} stroke-width="{_num(float(width))}"'
        if dash:
            s += ' stroke-dasharray="%s"' % ','.join(_num(float(d)) for d in dash)
        if cap:
            s += f' stroke-linecap="{_CAP.get(cap, "butt")}"'
        s += f' stroke-linejoin="{join if join in ("round", "bevel") else "miter"}"' if join else ''
        return s

    # ---- elementy ------------------------------------------------------------
    def create_polygon(self, *args, fill='black', outline='', width=1, dash=None, stipple=None, tags=None, **_):
        pts = _flat(args)
        pairs = ' '.join(f'{_num(pts[i])},{_num(pts[i + 1])}' for i in range(0, len(pts) - 1, 2))
        op = f' fill-opacity="{_STIPPLE_OPACITY.get(stipple, 0.5)}"' if stipple and fill else ''
        return self._add(tags, f'<polygon points="{pairs}" fill={quoteattr(_col(fill))}{op}'
                               f'{self._stroke(outline, width, dash, join="round")}/>')

    def create_line(self, *args, fill='black', width=1, dash=None, capstyle='butt', joinstyle='round', tags=None, **_):
        pts = _flat(args)
        pairs = ' '.join(f'{_num(pts[i])},{_num(pts[i + 1])}' for i in range(0, len(pts) - 1, 2))
        return self._add(tags, f'<polyline points="{pairs}" fill="none"'
                               f'{self._stroke(fill, width, dash, capstyle, joinstyle)}/>')

    def create_oval(self, *args, fill='', outline='black', width=1, tags=None, **_):
        x0, y0, x1, y1 = _flat(args)
        return self._add(tags, f'<ellipse cx="{_num((x0 + x1) / 2)}" cy="{_num((y0 + y1) / 2)}" '
                               f'rx="{_num(abs(x1 - x0) / 2)}" ry="{_num(abs(y1 - y0) / 2)}" '
                               f'fill={quoteattr(_col(fill))}{self._stroke(outline, width)}/>')

    def create_rectangle(self, *args, fill='', outline='black', width=1, dash=None, tags=None, **_):
        x0, y0, x1, y1 = _flat(args)
        return self._add(tags, f'<rect x="{_num(min(x0, x1))}" y="{_num(min(y0, y1))}" '
                               f'width="{_num(abs(x1 - x0))}" height="{_num(abs(y1 - y0))}" '
                               f'fill={quoteattr(_col(fill))}{self._stroke(outline, width, dash)}/>')

    def create_text(self, x, y, text='', fill='black', font=None, angle=0, anchor='center', tags=None, **_):
        family, size, weight = 'Arial', 9, 'normal'
        if isinstance(font, (tuple, list)) and font:
            family = font[0]
            size = font[1] if len(font) > 1 else size
            weight = 'bold' if 'bold' in font[2:] else 'normal'
        px = abs(float(size)) * self.dpi / 72.0
        rot = f' transform="rotate({_num(-float(angle))} {_num(x)} {_num(y)})"' if angle else ''
        return self._add(tags, f'<text x="{_num(x)}" y="{_num(y)}" font-family={quoteattr(str(family))} '
                               f'font-size="{_num(px)}" font-weight="{weight}" fill={quoteattr(_col(fill))} '
                               f'text-anchor="{_ANCHOR_X.get(anchor, "middle")}" '
                               f'dominant-baseline="{_ANCHOR_Y.get(anchor, "central")}"{rot}>{escape(str(text))}</text>')

    # ---- zapis ---------------------------------------------------------------
    def to_string(self):
        w, h = _num(self.width), _num(self.height)
        body = '\n'.join(frag for _, _, frag in self._items)
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
                f'<rect width="{w}" height="{h}" fill={quoteattr(self.background)}/>\n{body}\n</svg>\n')

    def save(self, path):
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(self.to_string())
