# -*- coding: utf-8 -*-
"""
Model danych: obiekt BDOT10k (Feature), opis warstwy (LayerInfo) i indeks przestrzenny (SpatialGrid).

Geometria obiektu (Feature.parts) zależy od Feature.kind:
    'point'   -> [(x, y), ...]
    'line'    -> [[(x, y), ...], ...]                     (lista łamanych)
    'polygon' -> [[pierścień_zewn, dziura, dziura...], ...]  (lista wielokątów z dziurami)
Współrzędne: x = wschód, y = północ [m]. Ramka bbox = (xmin, ymin, xmax, ymax).
"""
import math
from dataclasses import dataclass

import geometry as geo


class Feature:
    __slots__ = ('id', 'layer', 'category', 'kind', 'parts', 'bbox', 'attrs', '_lod')

    def __init__(self, f_id, layer, category, kind, parts, bbox, attrs):
        self.id = f_id
        self.layer = layer
        self.category = category
        self.kind = kind
        self.parts = parts
        self.bbox = bbox
        self.attrs = attrs
        self._lod = None

    # Pamięć podręczna uproszczeń (_lod) nie trafia do cache na dysku.
    def __getstate__(self):
        return (self.id, self.layer, self.category, self.kind, self.parts, self.bbox, self.attrs)

    def __setstate__(self, st):
        (self.id, self.layer, self.category, self.kind, self.parts, self.bbox, self.attrs) = st
        self._lod = None

    # ------------------------------------------------------------------
    # Poziomy szczegółowości (LOD): uproszczenie Douglasa–Peuckera do ~1 piksela
    # ------------------------------------------------------------------
    def lod_parts(self, tol):
        """Geometria uproszczona z tolerancją `tol` [m]; wyniki trzymane w cache co potęgę dwójki."""
        if self.kind == 'point' or tol < 0.3:
            return self.parts
        bucket = int(math.floor(math.log2(tol)))
        if self._lod is None:
            self._lod = {}
        res = self._lod.get(bucket)
        if res is None:
            t = 2.0 ** bucket
            if self.kind == 'line':
                res = [geo.douglas_peucker(pl, t) for pl in self.parts]
            else:
                res = []
                for rings in self.parts:
                    outer = geo.simplify_ring(rings[0], t)
                    if len(outer) < 3:
                        continue
                    kept = [outer]
                    for h in rings[1:]:
                        if abs(geo.signed_area(h)) > t * t * 2:        # dziury mniejsze niż ~piksel pomijamy
                            hs = geo.simplify_ring(h, t)
                            if len(hs) >= 3:
                                kept.append(hs)
                    res.append(kept)
            self._lod[bucket] = res
        return res

    # ------------------------------------------------------------------
    # Pomiary i zapytania
    # ------------------------------------------------------------------
    def area(self):
        return sum(geo.polygon_area(r) for r in self.parts) if self.kind == 'polygon' else 0.0

    def perimeter(self):
        if self.kind != 'polygon':
            return 0.0
        return sum(geo.ring_perimeter(ring) for rings in self.parts for ring in rings)

    def length(self):
        return sum(geo.polyline_length(pl) for pl in self.parts) if self.kind == 'line' else 0.0

    def contains_point(self, x, y, tol):
        """Trafienie kliknięciem: punkt w wielokącie (z dziurami) / blisko linii / blisko punktu."""
        if self.kind == 'polygon':
            return any(geo.point_in_polygon(x, y, rings) for rings in self.parts)
        if self.kind == 'line':
            return any(geo.dist_point_polyline(x, y, pl) <= tol for pl in self.parts)
        return any(math.hypot(p[0] - x, p[1] - y) <= tol for p in self.parts)

    def label_point(self):
        """(x, y, kąt_rad) do etykiety: wnętrze wielokąta / środek linii / punkt."""
        if self.kind == 'point':
            return self.parts[0][0], self.parts[0][1], 0.0
        if self.kind == 'line':
            best = max(self.parts, key=geo.polyline_length)
            return geo.polyline_midpoint(best)
        biggest = max(self.parts, key=lambda r: abs(geo.signed_area(r[0])))
        x, y = geo.interior_point(biggest)
        return x, y, 0.0


@dataclass
class LayerInfo:
    """Stan warstwy widoczny w interfejsie (zwykłe dane – bez zmiennych Tk)."""
    code: str                    # np. 'BUBD_A'
    category: str                # np. 'BU'
    kind: str                    # 'polygon' | 'line' | 'point'
    visible: bool = True
    width: int = 1               # mnożnik grubości (kontrolka w panelu warstw)
    user_color: str = None       # kolor wybrany przez użytkownika (nadpisuje styl z JSON)
    count: int = 0
    bbox: tuple = None


class SpatialGrid:
    """Siatka jednorodna: komórka -> lista id obiektów. Zapytanie zwraca obiekty w stałej kolejności."""

    def __init__(self, cell_size=1000.0):
        self.cell_size = float(cell_size)
        self.cells = {}
        self.features = {}
        self._bbox = None

    def add_feature(self, f):
        self.features[f.id] = f
        cs = self.cell_size
        x0, y0, x1, y1 = f.bbox
        self._bbox = geo.bbox_union(self._bbox, f.bbox)
        cells = self.cells
        for col in range(int(x0 // cs), int(x1 // cs) + 1):
            for row in range(int(y0 // cs), int(y1 // cs) + 1):
                cells.setdefault((col, row), []).append(f.id)

    def query(self, bbox, active_layers=None):
        """Obiekty, których ramka przecina `bbox`, z warstw `active_layers` (None = wszystkie)."""
        cs = self.cell_size
        x0, y0, x1, y1 = bbox
        seen = set()
        feats = self.features
        cells = self.cells
        for col in range(int(x0 // cs), int(x1 // cs) + 1):
            for row in range(int(y0 // cs), int(y1 // cs) + 1):
                for fid in cells.get((col, row), ()):
                    if fid in seen:
                        continue
                    f = feats[fid]
                    if active_layers is not None and f.layer not in active_layers:
                        continue
                    b = f.bbox
                    if b[2] < x0 or b[0] > x1 or b[3] < y0 or b[1] > y1:
                        continue
                    seen.add(fid)
        return [feats[i] for i in sorted(seen)]

    def global_bbox(self):
        return self._bbox if self._bbox is not None else (0.0, 0.0, 100.0, 100.0)

    def __len__(self):
        return len(self.features)
