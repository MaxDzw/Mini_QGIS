# -*- coding: utf-8 -*-
"""
MapRenderer – rysowanie mapy na tkinter.Canvas (albo SvgCanvas).

* kolejność: kategoria (Z_ORDER) -> "z" warstwy -> poligony < linie < punkty -> kod klasy,
* widoczność warstw zależna od skali (min_denominator / max_denominator w styles.json),
* pomijanie obiektów mniejszych niż piksel, uproszczenie geometrii (LOD) do ~1 piksela,
* przycinanie do okna (unika błędów Tk przy ogromnych współrzędnych ekranowych),
* wielokąty z dziurami rysowane poprawnie (mostki), a nie „zamalowywaniem” dziur,
* grubości linii w milimetrach (niezależne od skali, zależne od DPI ekranu),
* etykiety (halo, obrót wzdłuż linii, unikanie nakładania).
"""
import math

import geometry as geo

KIND_RANK = {'polygon': 0, 'line': 1, 'point': 2}
HIGHLIGHT = '#ff00ff'
MEASURE_COLOR = '#d00000'


class MapRenderer:
    CLIP_MARGIN = 150            # px poza oknem, do których przycinamy geometrię
    MAX_LABELS = 500

    def __init__(self, canvas, styles):
        self.canvas = canvas
        self.styles = styles
        self.drawn_count = 0
        self.skipped_count = 0       # obiekty mniejsze niż piksel
        self.hidden_layers = 0       # warstwy ukryte przez zakres skali

    # ------------------------------------------------------------------
    # Kolejność i widoczność warstw
    # ------------------------------------------------------------------
    def layer_order(self, layers):
        """Warstwy od spodu do wierzchu."""
        st = self.styles
        return sorted(layers.values(),
                      key=lambda l: (st.category_rank(l.category), st.layer_z(l.code), KIND_RANK[l.kind], l.code))

    def active_layers(self, layers, view):
        den = view.denominator()
        return {c for c, l in layers.items() if l.visible and self.styles.in_scale(c, den)}

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------
    @staticmethod
    def _screen(pts, v):
        cx, cy, s, hw, hh = v.cx, v.cy, v.scale, v.w / 2.0, v.h / 2.0
        return [((x - cx) * s + hw, hh - (y - cy) * s) for x, y in pts]

    @staticmethod
    def _flat(pts):
        out = []
        for x, y in pts:
            out.append(x)
            out.append(y)
        return out

    def _clip_rect(self, v):
        m = self.CLIP_MARGIN
        return (-m, -m, v.w + m, v.h + m)

    @staticmethod
    def _screen_bbox(bbox, v):
        x0, y1 = v.to_screen(bbox[0], bbox[1])
        x1, y0 = v.to_screen(bbox[2], bbox[3])
        return x0, y0, x1, y1

    # ------------------------------------------------------------------
    # Rysowanie mapy
    # ------------------------------------------------------------------
    def render(self, grid, layers, view, show_labels=True):
        cv = self.canvas
        cv.delete('all')
        self.drawn_count = self.skipped_count = 0
        active = self.active_layers(layers, view)
        self.hidden_layers = sum(1 for l in layers.values() if l.visible and l.code not in active)
        by_layer = {}
        for f in grid.query(view.extent(), active):
            by_layer.setdefault(f.layer, []).append(f)
        tol = 1.0 / view.scale
        rect = self._clip_rect(view)
        for layer in self.layer_order(layers):
            for f in by_layer.get(layer.code, ()):
                self._draw_feature(f, layer, view, tol, rect)
        if show_labels:
            self._draw_labels(by_layer, layers, view)
        return by_layer

    def _draw_feature(self, f, layer, v, tol, rect):
        if f.kind == 'point':
            rule = self.styles.rule(f.layer, f.attrs, f.category, f.kind)
            if rule.get('hide'):
                return
            self._draw_points(f, layer, rule, v)
            self.drawn_count += 1
            return
        sx0, sy0, sx1, sy1 = self._screen_bbox(f.bbox, v)
        fw, fh = sx1 - sx0, sy1 - sy0
        if fw < 0.8 and fh < 0.8:
            self.skipped_count += 1
            return
        rule = self.styles.rule(f.layer, f.attrs, f.category, f.kind)
        if rule.get('hide'):
            return
        clip = sx0 < rect[0] or sy0 < rect[1] or sx1 > rect[2] or sy1 > rect[3]
        if f.kind == 'polygon':
            self._draw_polygon(f, layer, rule, v, tol, clip, rect, min(fw, fh))
        else:
            self._draw_line(f, layer, rule, v, tol, clip, rect)
        self.drawn_count += 1

    # ---- wielokąty ------------------------------------------------------
    def _draw_polygon(self, f, layer, rule, v, tol, clip, rect, min_dim):
        cv = self.canvas
        fill = rule.get('fill', self.styles.base_color(f.category))
        outline = rule.get('outline', 'black')
        if layer.user_color:
            if fill:
                fill = layer.user_color
            else:
                outline = layer.user_color
        if min_dim < 4:
            outline = ''                                   # drobiazg: sam kolor, bez obrysu
        if not fill and not outline:
            return
        width = max(1, layer.width)
        dash = rule.get('dash') if outline else None
        stipple = rule.get('stipple') if fill else None
        for rings in f.lod_parts(tol):
            outer = self._screen(rings[0], v)
            holes = [self._screen(h, v) for h in rings[1:]]
            if clip:
                outer = geo.clip_ring(outer, rect)
                holes = [h for h in (geo.clip_ring(h, rect) for h in holes) if len(h) >= 3]
            if len(outer) < 3:
                continue
            if not holes:
                kw = {'fill': fill, 'outline': outline, 'width': width, 'tags': 'map'}
                if dash:
                    kw['dash'] = dash
                if stipple:
                    kw['stipple'] = stipple
                cv.create_polygon(self._flat(outer), **kw)
                continue
            if fill:
                try:
                    ring = geo.bridge_holes(outer, holes)
                except (ValueError, IndexError, ZeroDivisionError):
                    ring = outer
                kw = {'fill': fill, 'outline': '', 'tags': 'map'}
                if stipple:
                    kw['stipple'] = stipple
                cv.create_polygon(self._flat(ring), **kw)
            if outline:                                    # obrysy osobno – bez widocznego „szwu” mostka
                kw = {'fill': outline, 'width': width, 'tags': 'map'}
                if dash:
                    kw['dash'] = dash
                for r in [outer] + holes:
                    cv.create_line(self._flat(r + [r[0]]), **kw)

    # ---- linie ----------------------------------------------------------
    def _draw_line(self, f, layer, rule, v, tol, clip, rect):
        cv = self.canvas
        w_px = max(1.0, v.mm_to_px(rule.get('width_mm', 0.4)) * layer.width)
        fill = rule.get('fill', '')
        outline = layer.user_color or rule.get('outline', self.styles.base_color(f.category))
        dash = rule.get('dash')
        double = bool(rule.get('double')) and bool(fill)
        deco = rule.get('decoration')
        for pl in f.lod_parts(tol):
            pts = self._screen(pl, v)
            pieces = geo.clip_polyline(pts, rect) if clip else [pts]
            for pc in pieces:
                if len(pc) < 2:
                    continue
                flat = self._flat(pc)
                if double:
                    cv.create_line(flat, fill=outline, width=w_px + 2, capstyle='round', joinstyle='round', tags='map')
                    cv.create_line(flat, fill=fill, width=w_px, capstyle='round', joinstyle='round', tags='map')
                else:
                    kw = {'fill': outline, 'width': w_px, 'tags': 'map'}
                    if dash:
                        kw['dash'] = dash
                    cv.create_line(flat, **kw)
                if deco == 'tick' and v.scale > 0.3:
                    self._ticks(pc, rule.get('dec_spacing', 20), outline)

    def _ticks(self, pts, spacing, color):
        if geo.polyline_length(pts) / max(1.0, spacing) > 2000:
            return
        acc = 0.0
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            seg = math.hypot(x2 - x1, y2 - y1)
            if seg == 0.0:
                continue
            ux, uy = (x2 - x1) / seg, (y2 - y1) / seg
            d = spacing - acc
            while d <= seg:
                px, py = x1 + ux * d, y1 + uy * d
                self.canvas.create_line([px - uy * 4, py + ux * 4, px + uy * 4, py - ux * 4],
                                        fill=color, width=1, tags='map')
                d += spacing
            acc = seg - (d - spacing)

    # ---- punkty ---------------------------------------------------------
    def _draw_points(self, f, layer, rule, v):
        cv = self.canvas
        shape = rule.get('shape', 'circle')
        color = layer.user_color or rule.get('color', self.styles.base_color(f.category))
        r = max(3.0, v.mm_to_px(rule.get('size_mm', 1.6)) * layer.width) / 2.0
        for x, y in f.parts:
            sx, sy = v.to_screen(x, y)
            if sx < -r or sy < -r or sx > v.w + r or sy > v.h + r:
                continue
            symbol = self.styles.symbols.get(shape)
            if symbol:
                self._draw_symbol(symbol, sx, sy, r, color)
            elif shape == 'cross':
                cv.create_line([sx, sy - r, sx, sy + r], fill=color, width=2, tags='map')
                cv.create_line([sx - r * 0.6, sy - r * 0.2, sx + r * 0.6, sy - r * 0.2], fill=color, width=2, tags='map')
            elif shape == 'triangle':
                cv.create_polygon([sx, sy - r, sx - r, sy + r, sx + r, sy + r], fill=color, outline='black', tags='map')
            elif shape == 'square':
                cv.create_rectangle([sx - r, sy - r, sx + r, sy + r], fill=color, outline='black', tags='map')
            elif shape == 'tree':
                cv.create_line([sx, sy, sx, sy + r], fill='brown', width=2, tags='map')
                cv.create_oval([sx - r, sy - r * 1.5, sx + r, sy + r * 0.5], fill=color, outline='darkgreen', tags='map')
            else:
                cv.create_oval([sx - r, sy - r, sx + r, sy + r], fill=color, outline='black', tags='map')

    def _draw_symbol(self, spec, sx, sy, r, color):
        """Znak punktowy zdefiniowany w styles.json (SYMBOLS) – patrz opis formatu w styles.py.
        Uszkodzone prymitywy są pomijane, reszta znaku jest rysowana."""
        cv = self.canvas

        def pt(p):
            return sx + float(p[0]) * r, sy - float(p[1]) * r            # oś y symbolu skierowana w górę

        def col(c, default):
            if c is None:
                return default
            return color if c == '$color' else c

        def width(prim):
            if 'width_u' in prim:                                           # grubość w jednostkach znaku (skaluje się ze znakiem)
                return max(1.0, float(prim['width_u']) * r)
            return float(prim.get('width', 1))

        for prim in spec:
            try:
                kind = prim['type']
                w = width(prim)
                if kind == 'polygon':
                    pts = [pt(p) for p in prim['pts']]
                    if len(pts) < 3:
                        continue
                    fill = col(prim.get('fill'), color)
                    outline = col(prim.get('outline'), 'black')
                    holes = [[pt(p) for p in h] for h in prim.get('holes', ()) if len(h) >= 3]
                    if not holes:
                        cv.create_polygon(self._flat(pts), fill=fill, outline=outline, width=w, tags='map')
                        continue
                    if fill:                                                # dziury: mostki, jak w wielokątach mapy
                        try:
                            merged = geo.bridge_holes(pts, holes)
                        except (ValueError, IndexError, ZeroDivisionError):
                            merged = pts
                        cv.create_polygon(self._flat(merged), fill=fill, outline='', tags='map')
                    if outline:
                        for ring in [pts] + holes:
                            cv.create_line(self._flat(ring + [ring[0]]), fill=outline, width=w, tags='map')
                elif kind == 'line':
                    pts = [pt(p) for p in prim['pts']]
                    if len(pts) >= 2:
                        cv.create_line(self._flat(pts), fill=col(prim.get('color'), color), width=w,
                                       capstyle='round', joinstyle='round', tags='map')
                elif kind == 'circle':
                    cx, cy = pt(prim['c'])
                    rr = float(prim['r']) * r
                    cv.create_oval([cx - rr, cy - rr, cx + rr, cy + rr], fill=col(prim.get('fill'), color),
                                   outline=col(prim.get('outline'), 'black'), width=w, tags='map')
            except (KeyError, TypeError, ValueError, IndexError, AttributeError):
                continue

    # ------------------------------------------------------------------
    # Etykiety
    # ------------------------------------------------------------------
    def _draw_labels(self, by_layer, layers, v):
        cv = self.canvas
        den = v.denominator()
        placed = []
        n = 0
        for layer in reversed(self.layer_order(layers)):         # górne warstwy mają pierwszeństwo
            spec = self.styles.label_spec(layer.code)
            feats = by_layer.get(layer.code)
            if not spec or not feats:
                continue
            if spec.get('min_denominator') is not None and den < spec['min_denominator']:
                continue
            if spec.get('max_denominator') is not None and den > spec['max_denominator']:
                continue
            size = max(6, int(round(spec['size'])))
            size_px = size * v.dpi / 72.0
            font = ('Arial', size, 'bold') if spec.get('bold') else ('Arial', size)
            for f in feats:
                text = f.attrs.get(spec['attr'])
                if not text:
                    continue
                x, y, ang = f.label_point()
                sx, sy = v.to_screen(x, y)
                if not (0 <= sx <= v.w and 0 <= sy <= v.h):
                    continue
                deg = 0.0
                if f.kind == 'line':
                    deg = math.degrees(ang)
                    if deg > 90:
                        deg -= 180
                    elif deg < -90:
                        deg += 180
                tw, th = 0.6 * size_px * len(text), 1.3 * size_px
                a = math.radians(deg)
                hw = (abs(math.cos(a)) * tw + abs(math.sin(a)) * th) / 2.0 + 2
                hh = (abs(math.sin(a)) * tw + abs(math.cos(a)) * th) / 2.0 + 2
                box = (sx - hw, sy - hh, sx + hw, sy + hh)
                if any(not (box[2] < p[0] or p[2] < box[0] or box[3] < p[1] or p[3] < box[1]) for p in placed):
                    continue
                placed.append(box)
                kw = {'font': font, 'tags': 'map'}
                if abs(deg) > 0.5:
                    kw['angle'] = deg
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):          # halo
                    cv.create_text(sx + dx, sy + dy, text=text, fill='white', **kw)
                cv.create_text(sx, sy, text=text, fill=spec['color'], **kw)
                n += 1
                if n >= self.MAX_LABELS:
                    return

    # ------------------------------------------------------------------
    # Nakładki (zaznaczenie, pomiar, podziałka) – znacznik 'overlay'
    # ------------------------------------------------------------------
    def draw_highlight(self, f, v):
        cv = self.canvas
        rect = self._clip_rect(v)
        if f.kind == 'point':
            for x, y in f.parts:
                sx, sy = v.to_screen(x, y)
                cv.create_oval([sx - 9, sy - 9, sx + 9, sy + 9], fill='', outline=HIGHLIGHT, width=3, tags='overlay')
            return
        lines = []
        if f.kind == 'line':
            lines = f.parts
        else:
            for rings in f.parts:
                lines.extend(r + [r[0]] for r in rings)
        for pl in lines:
            for pc in geo.clip_polyline(self._screen(pl, v), rect):
                cv.create_line(self._flat(pc), fill=HIGHLIGHT, width=3, capstyle='round', joinstyle='round', tags='overlay')

    def draw_measure(self, pts, closed, v):
        if not pts:
            return
        cv = self.canvas
        sp = self._screen(pts, v)
        if len(sp) >= 3 and closed:
            cv.create_polygon(self._flat(sp), fill='', outline=MEASURE_COLOR, width=2, dash=(6, 3), tags='overlay')
        elif len(sp) >= 2:
            cv.create_line(self._flat(sp), fill=MEASURE_COLOR, width=2, tags='overlay')
        for x, y in sp:
            cv.create_rectangle([x - 3, y - 3, x + 3, y + 3], fill='white', outline=MEASURE_COLOR, width=2, tags='overlay')

    def draw_scale_bar(self, v):
        cv = self.canvas
        ground = 140.0 / v.scale
        mag = 10 ** math.floor(math.log10(ground))
        nice = mag
        for m in (5, 2, 1):
            if m * mag <= ground:
                nice = m * mag
                break
        px = nice * v.scale
        x0, y0 = 18, v.h - 22
        cv.create_rectangle([x0 - 8, y0 - 22, x0 + px + 8, y0 + 10], fill='white', outline='', tags='overlay')
        cv.create_line([x0, y0, x0 + px, y0], fill='black', width=2, tags='overlay')
        cv.create_line([x0, y0 - 5, x0, y0 + 5], fill='black', width=2, tags='overlay')
        cv.create_line([x0 + px, y0 - 5, x0 + px, y0 + 5], fill='black', width=2, tags='overlay')
        label = f'{nice / 1000:g} km' if nice >= 1000 else f'{nice:g} m'
        cv.create_text(x0 + px / 2, y0 - 11, text=label, fill='black', font=('Arial', 9), tags='overlay')
