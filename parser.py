# -*- coding: utf-8 -*-
"""
Wczytywanie danych BDOT10k (GML/XML) z folderu albo archiwum ZIP – wyłącznie lokalnie.

* strumieniowy odczyt (iterparse) – pamięć rośnie tylko o gotowe obiekty,
* kolejność osi z srsName (URN/URI EPSG:2180 => X = północ), z opcją wymuszenia 'xy' / 'yx',
* geometrie: Point, MultiPoint, LineString, Curve (odcinki i łuki), MultiCurve,
  Polygon, Surface, MultiSurface – wielokąty z dziurami zachowują przynależność dziur,
* obiekty historyczne (koniecWersjiObiektu) są domyślnie pomijane,
* opcjonalne wczytanie tylko wybranego obszaru (bbox) – np. miejscowość + promień,
* cache na dysku (pickle) obok danych, w katalogu .bdot_cache_viewer.
"""
import hashlib
import os
import pickle
import re
import zipfile
import xml.etree.ElementTree as ET

import geometry as geo
from models import Feature, LayerInfo

CACHE_DIR = '.bdot_cache_viewer'
CACHE_VERSION = 2
CLASS_RE = re.compile(r'OT_([A-Z]{4}_[APL])', re.I)          # np. OT_BUBD_A w nazwie pliku
FEATURE_TAG_RE = re.compile(r'^OT_[A-Z]{4}_[APL]$')          # element obiektu w XML
POINT_TYPES = {'Point', 'MultiPoint'}
LINE_TYPES = {'LineString', 'Curve', 'MultiCurve', 'CompositeCurve', 'OrientableCurve', 'MultiLineString'}
POLY_TYPES = {'Polygon', 'Surface', 'MultiSurface', 'CompositeSurface', 'MultiPolygon', 'PolyhedralSurface'}
GEOM_TYPES = POINT_TYPES | LINE_TYPES | POLY_TYPES
PL_CRS_CODES = ('2180', '2176', '2177', '2178', '2179')
KIND_BY_SUFFIX = {'A': 'polygon', 'L': 'line', 'P': 'point'}
NIL = '{http://www.w3.org/2001/XMLSchema-instance}nil'


def _local(tag):
    return tag.rsplit('}', 1)[-1] if '}' in tag else tag


# ===========================================================================
# Czytnik GML
# ===========================================================================
class GmlReader:
    def __init__(self, axis_order='auto'):
        self.axis_order = axis_order
        self.file_srs = None

    def _swap(self, srs):
        if self.axis_order == 'xy':
            return False
        if self.axis_order == 'yx':
            return True
        srs = srs or self.file_srs or ''
        low = srs.lower()
        # URN / URI EPSG => kolejność osi wg definicji EPSG (dla 2180: X = północ, Y = wschód)
        return ('urn:ogc:def:crs' in low or 'opengis.net/def/crs' in low) and any(c in srs for c in PL_CRS_CODES)

    # ---- współrzędne -------------------------------------------------------
    def _coords(self, e, swap):
        if not e.text or not e.text.strip():
            return []
        try:
            vals = [float(v) for v in e.text.split()]
        except ValueError:
            return []
        dim = 2
        d = e.get('srsDimension') or e.get('dimension')
        if d and d.isdigit() and int(d) in (2, 3):
            dim = int(d)
        elif len(vals) % 2 and len(vals) % 3 == 0:
            dim = 3
        vals = vals[:len(vals) // dim * dim]
        a, b = vals[0::dim], vals[1::dim]
        return list(zip(b, a)) if swap else list(zip(a, b))

    def _pos_children(self, el, swap):
        pts = []
        for e in el:
            if _local(e.tag) in ('pos', 'posList'):
                pts.extend(self._coords(e, swap))
        return pts

    # ---- linie --------------------------------------------------------------
    def _curve_points(self, c, swap):
        if _local(c.tag) == 'LineString':
            return self._pos_children(c, swap)
        pts = []
        for e in c.iter():
            lt = _local(e.tag)
            if lt == 'LineStringSegment':
                seg = self._pos_children(e, swap)
            elif lt in ('Arc', 'ArcString'):
                raw = self._pos_children(e, swap)
                seg = []
                for i in range(0, len(raw) - 2, 2):
                    seg.extend(geo.arc_through_3_points(raw[i], raw[i + 1], raw[i + 2]))
            else:
                continue
            if pts and seg and pts[-1] == seg[0]:
                seg = seg[1:]
            pts.extend(seg)
        return pts

    def _lines(self, el, swap):
        if _local(el.tag) in ('Curve', 'LineString'):
            curves = [el]
        else:
            curves = [e for e in el.iter() if e is not el and _local(e.tag) in ('Curve', 'LineString')] or [el]
        out = []
        for c in curves:
            pts = self._curve_points(c, swap)
            if len(pts) >= 2:
                out.append(pts)
        return out

    # ---- wielokąty ----------------------------------------------------------
    @staticmethod
    def _close_free(ring):
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring = ring[:-1]
        return ring

    def _ring(self, holder, swap):
        for e in holder.iter():
            lt = _local(e.tag)
            if lt == 'LinearRing':
                return self._close_free(self._pos_children(e, swap))
            if lt == 'Ring':
                pts = []
                for c in e.iter():
                    if _local(c.tag) in ('Curve', 'LineString'):
                        seg = self._curve_points(c, swap)
                        if pts and seg and pts[-1] == seg[0]:
                            seg = seg[1:]
                        pts.extend(seg)
                return self._close_free(pts)
        return []

    def _polygons(self, el, swap):
        if _local(el.tag) in ('Polygon', 'PolygonPatch'):
            pols = [el]
        else:
            pols = [e for e in el.iter() if _local(e.tag) in ('Polygon', 'PolygonPatch')]
        out = []
        for p in pols:
            outer, holes = None, []
            for ch in p:
                lt = _local(ch.tag)
                if lt == 'exterior':
                    outer = self._ring(ch, swap)
                elif lt == 'interior':
                    h = self._ring(ch, swap)
                    if len(h) >= 3:
                        holes.append(h)
            if outer and len(outer) >= 3:
                out.append([outer] + holes)
        return out

    # ---- obiekt -------------------------------------------------------------
    def _geometry(self, el, srs_above=None):
        swap = self._swap(el.get('srsName') or srs_above)
        typ = _local(el.tag)
        if typ in POINT_TYPES:
            pts = []
            for e in el.iter():
                if _local(e.tag) in ('pos', 'posList'):
                    pts.extend(self._coords(e, swap))
            return ('point', pts) if pts else None
        if typ in LINE_TYPES:
            lines = self._lines(el, swap)
            return ('line', lines) if lines else None
        pols = self._polygons(el, swap)
        return ('polygon', pols) if pols else None

    def _attr(self, e, attrs):
        lt = _local(e.tag)
        if lt.startswith('geometri'):
            return
        kids = list(e)
        if kids:
            for k in kids:
                self._attr(k, attrs)
            return
        if e.get(NIL) in ('true', '1'):
            return
        val = (e.text or '').strip()
        if not val:
            for k, v in e.attrib.items():
                if k.endswith('href'):
                    val = re.split(r'[:#/]', v)[-1]
                    break
        if val:
            old = attrs.get(lt)
            if old is None:
                attrs[lt] = val
            elif val not in old.split('; '):
                attrs[lt] = old + '; ' + val

    def feature(self, el):
        code = _local(el.tag)[3:].upper()
        geom_el = None
        for e in el.iter():
            if _local(e.tag) in GEOM_TYPES:
                geom_el = e
                break
        if geom_el is None:
            return None
        g = self._geometry(geom_el)
        if g is None:
            return None
        kind, parts = g
        attrs = {'Klasa': _local(el.tag)}
        for ch in el:
            self._attr(ch, attrs)
        if kind == 'point':
            bbox = geo.bbox_of(parts)
        elif kind == 'line':
            bbox = geo.bbox_of(p for pl in parts for p in pl)
        else:
            bbox = geo.bbox_of(p for rings in parts for p in rings[0])
        return Feature(0, code, code[:2], kind, parts, bbox, attrs)

    def read(self, src):
        """Wczytuje obiekty z pliku/strumienia GML. Zwraca listę Feature (id = 0 – nadaje je loader)."""
        out = []
        root = None
        n_members = 0
        for ev, el in ET.iterparse(src, events=('start', 'end')):
            if ev == 'start':
                if root is None:
                    root = el
                continue
            if self.file_srs is None:
                s = el.get('srsName')
                if s:
                    self.file_srs = s
            lt = _local(el.tag)
            if FEATURE_TAG_RE.match(lt):
                f = self.feature(el)
                if f is not None:
                    out.append(f)
                el.clear()
            elif lt in ('featureMember', 'member'):
                el.clear()
                n_members += 1
                if n_members % 500 == 0 and root is not None:
                    root.clear()
        return out


# ===========================================================================
# Źródło danych: folder / ZIP + cache + wczytanie do siatki
# ===========================================================================
class BdotParser:
    def __init__(self, path, axis_order='auto', use_cache=True, only_current=True):
        self.path = os.path.abspath(path)
        self.axis_order = axis_order
        self.use_cache = use_cache
        self.only_current = only_current
        self.is_zip = os.path.isfile(self.path) and zipfile.is_zipfile(self.path)
        if not (self.is_zip or os.path.isdir(self.path)):
            raise FileNotFoundError(f'Nie znaleziono folderu ani archiwum ZIP: {path}')
        self.sources = self._scan()                 # kod klasy -> [źródło, ...]
        self.errors = []                            # komunikaty o uszkodzonych plikach
        self.stats = {}
        self._mem = {}

    # ---- skanowanie ---------------------------------------------------------
    def _scan(self):
        found = {}
        if self.is_zip:
            with zipfile.ZipFile(self.path) as zf:
                for name in zf.namelist():
                    base = name.replace('\\', '/').split('/')[-1]
                    if base.lower().endswith(('.xml', '.gml')):
                        m = CLASS_RE.search(base)
                        if m:
                            found.setdefault(m.group(1).upper(), []).append(name)
        else:
            for root, dirs, files in os.walk(self.path):
                dirs[:] = sorted(d for d in dirs if not d.startswith('.bdot_cache'))
                for fn in sorted(files):
                    if fn.lower().endswith(('.xml', '.gml')):
                        m = CLASS_RE.search(fn)
                        if m:
                            found.setdefault(m.group(1).upper(), []).append(os.path.join(root, fn))
        return found

    def class_codes(self):
        return sorted(self.sources)

    # ---- cache --------------------------------------------------------------
    def _cache_path(self, src):
        base = os.path.dirname(self.path) if self.is_zip else self.path
        try:
            if self.is_zip:
                with zipfile.ZipFile(self.path) as zf:
                    info = zf.getinfo(src)
                sig = (info.file_size, info.date_time, os.path.getmtime(self.path))
            else:
                st = os.stat(src)
                sig = (st.st_size, st.st_mtime)
        except OSError:
            return None
        key = f'{CACHE_VERSION}|{src}|{sig}|{self.axis_order}'
        h = hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]
        name = os.path.splitext(os.path.basename(src))[0]
        return os.path.join(base, CACHE_DIR, f'{name}_{h}.pkl')

    def _open(self, src):
        if self.is_zip:
            return zipfile.ZipFile(self.path).open(src)
        return open(src, 'rb')

    def _features(self, src):
        """Wszystkie obiekty pliku (z cache, jeśli jest)."""
        cp = self._cache_path(src) if self.use_cache else None
        if cp and os.path.isfile(cp):
            try:
                with open(cp, 'rb') as fh:
                    return pickle.load(fh)
            except Exception:
                pass                                   # uszkodzony cache – wczytamy od nowa
        reader = GmlReader(self.axis_order)
        with self._open(src) as fh:
            feats = reader.read(fh)
        if cp:
            try:
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                tmp = cp + '.tmp'
                with open(tmp, 'wb') as fh:
                    pickle.dump(feats, fh, protocol=pickle.HIGHEST_PROTOCOL)
                os.replace(tmp, cp)
            except OSError:
                pass                                   # np. dysk tylko do odczytu – cache jest opcjonalny
        return feats

    def _class_features(self, code):
        if code not in self._mem:
            feats = []
            for src in self.sources.get(code, []):
                try:
                    feats.extend(self._features(src))
                except (ET.ParseError, OSError, zipfile.BadZipFile) as e:
                    self.errors.append(f'{os.path.basename(src)}: {e}')
            self._mem[code] = feats
        return self._mem[code]

    # ---- miejscowości -------------------------------------------------------
    def places(self):
        """[(nazwa, rodzaj, x, y)] z OT_ADMS_P, posortowane alfabetycznie."""
        out = []
        for f in self._class_features('ADMS_P'):
            name = f.attrs.get('nazwa')
            if name and f.kind == 'point':
                x, y = f.parts[0]
                out.append((name, f.attrs.get('rodzaj', ''), x, y))
        out.sort(key=lambda p: p[0].casefold())
        return out

    def find_places(self, query):
        """Miejscowości pasujące do zapytania: dokładna nazwa, a gdy brak – bez rozróżniania wielkości liter,
        a gdy i tak brak – nazwy zawierające podany fragment."""
        q = query.strip().casefold()
        places = self.places()
        return ([p for p in places if p[0] == query]
                or [p for p in places if p[0].casefold() == q]
                or [p for p in places if q and q in p[0].casefold()])

    def place_bbox(self, name, radius):
        """Kwadrat o połowie boku `radius` [m] wokół miejscowości (None, gdy brak).
        Nazwę dopasowujemy dokładnie lub bez rozróżniania wielkości liter (nie po fragmencie)."""
        q = name.strip().casefold()
        for n, _, x, y in self.find_places(name):
            if n.casefold() == q:
                return (x - radius, y - radius, x + radius, y + radius)
        return None

    # ---- wczytanie do siatki ------------------------------------------------
    def load(self, grid, layers, bbox=None, progress=None):
        """Wczytuje obiekty do `grid` i opisy warstw do `layers`; zwraca liczbę wczytanych obiektów."""
        codes = self.class_codes()
        next_id = len(grid)
        old = outside = 0
        for i, code in enumerate(codes):
            if progress:
                progress(f'Wczytywanie {code}', i / max(1, len(codes)))
            for f in self._class_features(code):
                if self.only_current and f.attrs.get('koniecWersjiObiektu'):
                    old += 1
                    continue
                if bbox is not None and not geo.bbox_intersects(f.bbox, bbox):
                    outside += 1
                    continue
                f.id = next_id
                next_id += 1
                grid.add_feature(f)
                lay = layers.get(f.layer)
                if lay is None:
                    lay = layers[f.layer] = LayerInfo(f.layer, f.category, KIND_BY_SUFFIX[f.layer[-1]])
                lay.count += 1
                lay.bbox = geo.bbox_union(lay.bbox, f.bbox)
        if progress:
            progress('Gotowe', 1.0)
        self.stats = {'loaded': next_id, 'historical_skipped': old, 'outside_skipped': outside}
        return next_id
