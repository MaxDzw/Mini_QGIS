# -*- coding: utf-8 -*-
"""
Testy bez okna (nie wymagają Tk, numpy ani internetu):   python -m unittest -v test_bdot
Dane testowe powstają w katalogu tymczasowym i są usuwane po testach.
"""
import math
import os
import random
import re
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

import geometry as geo
import contextlib
import hashlib
import io
import json

import import_gugik_symbols as gugik
import measure
import svg_symbols as svgs
from models import SpatialGrid
from parser import BdotParser, GmlReader
from renderer import MapRenderer
from styles import StyleBook, attribute_hints
from svg_canvas import SvgCanvas
from view import View

HERE = os.path.dirname(os.path.abspath(__file__))
NS = ('xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:xlink="http://www.w3.org/1999/xlink" '
      'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:ot="urn:gugik:specyfikacje:gmlas:bdot10k:1.0"')
URN = 'srsName="urn:ogc:def:crs:EPSG::2180"'
E0, N0 = 600000.0, 400000.0


def _ring(pts):
    return ' '.join(f'{n:.2f} {e:.2f}' for e, n in pts)                  # URN: północ wschód


def _poly(outer, holes=(), srs=URN):
    h = ''.join(f'<gml:interior><gml:LinearRing><gml:posList>{_ring(x)}</gml:posList></gml:LinearRing></gml:interior>' for x in holes)
    return (f'<gml:Polygon {srs}><gml:exterior><gml:LinearRing><gml:posList>{_ring(outer)}</gml:posList>'
            f'</gml:LinearRing></gml:exterior>{h}</gml:Polygon>')


def _sq(e, n, s):
    return [(e, n), (e + s, n), (e + s, n + s), (e, n + s), (e, n)]


def _feat(cls, geom, extra=''):
    return f'<gml:featureMember><ot:{cls}>{extra}<ot:geometria>{geom}</ot:geometria></ot:{cls}></gml:featureMember>'


def make_dataset(folder):
    def save(cls, items):
        with open(os.path.join(folder, f'PL.PZGiK.370.2607__OT_{cls}.xml'), 'w', encoding='utf-8') as fh:
            fh.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<gml:FeatureCollection {NS}>\n' + '\n'.join(items) + '\n</gml:FeatureCollection>\n')
    pt = lambda e, n: f'<gml:Point {URN}><gml:pos>{n} {e}</gml:pos></gml:Point>'
    save('ADMS_P', [_feat('OT_ADMS_P', pt(E0 + 500, N0 + 500), '<ot:nazwa>Testowo</ot:nazwa><ot:rodzaj>wieś</ot:rodzaj>'),
                    _feat('OT_ADMS_P', pt(E0 + 5000, N0 + 5000), '<ot:nazwa>Dalekowo</ot:nazwa><ot:rodzaj>wieś</ot:rodzaj>')])
    hole = [(E0 + 300, N0 + 300), (E0 + 300, N0 + 700), (E0 + 700, N0 + 700), (E0 + 700, N0 + 300), (E0 + 300, N0 + 300)]
    save('PTLZ_A', [_feat('OT_PTLZ_A', _poly(_sq(E0, N0, 1000), [hole]), '<ot:rodzaj>las</ot:rodzaj>'),
                    _feat('OT_PTLZ_A', _poly(_sq(E0 + 10, N0 + 10, 50)), '<ot:koniecWersjiObiektu>2020-01-01</ot:koniecWersjiObiektu>')])
    save('PTGN_A', [_feat('OT_PTGN_A', _poly(_sq(E0 + 330, N0 + 330, 60)))])        # w dziurze lasu, rysowany PRZED lasem
    save('PTWP_A', [_feat('OT_PTWP_A', _poly(_sq(E0 + 400, N0 + 400, 200)))])
    ms = (f'<gml:MultiSurface {URN}><gml:surfaceMember>{_poly(_sq(E0 + 100, N0 + 800, 60), srs="")}</gml:surfaceMember>'
          f'<gml:surfaceMember>{_poly(_sq(E0 + 200, N0 + 800, 100), [[(E0 + 230, N0 + 830), (E0 + 230, N0 + 870), (E0 + 270, N0 + 870), (E0 + 270, N0 + 830), (E0 + 230, N0 + 830)]], srs="")}'
          f'</gml:surfaceMember></gml:MultiSurface>')
    save('BUBD_A', [_feat('OT_BUBD_A', ms, '<ot:funkcjaOgolnaBudynku xlink:href="https://x.pl/c/BUBD#1110"/><ot:nazwa xsi:nil="true"/>'),
                    _feat('OT_BUBD_A', _poly(_sq(E0 + 20000, N0 + 20000, 30)))])
    cur = (f'<gml:Curve {URN}><gml:segments><gml:LineStringSegment><gml:posList>{_ring([(E0, N0 + 100), (E0 + 100, N0 + 100)])}</gml:posList></gml:LineStringSegment>'
           f'<gml:Arc><gml:posList>{_ring([(E0 + 100, N0 + 100), (E0 + 150, N0 + 150), (E0 + 100, N0 + 200)])}</gml:posList></gml:Arc></gml:segments></gml:Curve>')
    ls3 = f'<gml:LineString {URN}><gml:posList srsDimension="3">' + ' '.join(f'{n:.2f} {e:.2f} 100.0' for e, n in [(E0, N0 + 900), (E0 + 500, N0 + 920), (E0 + 900, N0 + 900)]) + '</gml:posList></gml:LineString>'
    save('SKDR_L', [_feat('OT_SKDR_L', cur, '<ot:klasaDrogi>G</ot:klasaDrogi>'), _feat('OT_SKDR_L', ls3, '<ot:klasaDrogi>GP</ot:klasaDrogi>')])
    mp = f'<gml:MultiPoint {URN}><gml:pointMember><gml:Point><gml:pos>{N0 + 10} {E0 + 10}</gml:pos></gml:Point></gml:pointMember><gml:pointMember><gml:Point><gml:pos>{N0 + 20} {E0 + 20}</gml:pos></gml:Point></gml:pointMember></gml:MultiPoint>'
    save('OIPR_P', [_feat('OT_OIPR_P', mp, '<ot:rodzaj>pomnik</ot:rodzaj>')])
    with open(os.path.join(folder, 'metadane.xml'), 'w') as fh:
        fh.write('<?xml version="1.0"?><meta><a>1</a></meta>')


class GeometryTests(unittest.TestCase):
    def test_area_centroid_azimuth(self):
        sq = [(0, 0), (4, 0), (4, 3), (0, 3)]
        self.assertAlmostEqual(geo.signed_area(sq), 12)
        self.assertLess(geo.signed_area(sq[::-1]), 0)
        self.assertAlmostEqual(geo.polygon_area([sq, [(1, 1), (2, 1), (2, 2), (1, 2)]]), 11)
        self.assertEqual(geo.ring_centroid(sq), (2.0, 1.5))
        self.assertAlmostEqual(geo.signed_area([(E0 + x, N0 + y) for x, y in sq]), 12, places=6)   # stabilność na dużych współrzędnych
        self.assertAlmostEqual(geo.azimuth((0, 0), (1, 0)), 90)
        self.assertAlmostEqual(geo.azimuth((0, 0), (-1, 0)), 270)

    def test_distance_point_segment_regression(self):
        # w oryginalnym kodzie brakowało **2 – dla punktu 4 m od odcinka zwracano 2.0
        self.assertAlmostEqual(geo.dist_point_segment(3, 4, 0, 0, 10, 0), 4.0)
        self.assertAlmostEqual(geo.dist_point_segment(-3, 4, 0, 0, 10, 0), 5.0)
        self.assertAlmostEqual(geo.dist_point_polyline(5, 1, [(0, 0), (10, 0), (10, 10)]), 1.0)

    def test_point_in_polygon_with_hole(self):
        ring, hole = [(0, 0), (10, 0), (10, 10), (0, 10)], [(3, 3), (3, 7), (7, 7), (7, 3)]
        self.assertTrue(geo.point_in_polygon(1, 1, [ring, hole]))
        self.assertFalse(geo.point_in_polygon(5, 5, [ring, hole]))
        self.assertFalse(geo.point_in_polygon(11, 5, [ring, hole]))

    def test_simplification_stays_within_tolerance(self):
        circle = [(100 * math.cos(a * math.pi / 180), 100 * math.sin(a * math.pi / 180)) for a in range(360)]
        s = geo.simplify_ring(circle, 1.0)
        self.assertTrue(8 < len(s) < 120)
        self.assertTrue(all(geo.dist_point_polyline(x, y, s, closed=True) <= 1.0 + 1e-9 for x, y in circle))
        self.assertEqual(geo.simplify_ring([(0, 0), (1e-3, 0), (0, 1e-3), (1e-3, 1e-3)], 5.0), [])

    def test_clipping(self):
        rect = (0, 0, 10, 10)
        for pl in geo.clip_polyline([(-5, 5), (5, 5), (5, 15), (15, 15), (15, 5), (5, 5)], rect):
            self.assertTrue(all(0 <= x <= 10 and 0 <= y <= 10 for x, y in pl))
        self.assertEqual(geo.clip_polyline([(-5, -5), (-1, -9)], rect), [])
        self.assertEqual(geo.clip_polyline([(1, 1), (2, 2), (3, 1)], rect), [[(1, 1), (2, 2), (3, 1)]])
        self.assertAlmostEqual(abs(geo.signed_area(geo.clip_ring([(-5, -5), (15, -5), (15, 15), (-5, 15)], rect))), 100)

    def test_arc(self):
        arc = geo.arc_through_3_points((10, 0), (10 * math.cos(math.pi / 4), 10 * math.sin(math.pi / 4)), (0, 10))
        self.assertTrue(all(abs(math.hypot(x, y) - 10) < 1e-6 for x, y in arc))
        self.assertEqual((arc[0], arc[-1]), ((10, 0), (0, 10)))
        self.assertEqual(geo.arc_through_3_points((0, 0), (1, 1), (2, 2)), [(0, 0), (1, 1), (2, 2)])

    def test_labels_points(self):
        u = [(0, 0), (10, 0), (10, 10), (7, 10), (7, 3), (3, 3), (3, 10), (0, 10)]            # wklęsły: środek ciężkości poza figurą
        self.assertFalse(geo.point_in_ring(*geo.ring_centroid(u), u))
        self.assertTrue(geo.point_in_ring(*geo.interior_point([u]), u))
        x, y, ang = geo.polyline_midpoint([(0, 0), (4, 0), (4, 10)])
        self.assertAlmostEqual(x, 4); self.assertAlmostEqual(y, 3); self.assertAlmostEqual(ang, math.pi / 2)

    def test_bridge_holes_matches_true_point_in_polygon(self):
        rnd = random.Random(7)
        def star(cx, cy, r0, r1, n):
            return [(cx + (r0 + (r1 - r0) * rnd.random()) * math.cos(2 * math.pi * i / n),
                     cy + (r0 + (r1 - r0) * rnd.random()) * math.sin(2 * math.pi * i / n)) for i in range(n)]
        checked = 0
        for _ in range(120):
            outer = star(0, 0, 60, 100, rnd.randint(8, 40))
            holes = []
            for hx, hy in [(-40, -10), (35, 20), (0, -45), (5, 40)][:rnd.randint(1, 4)]:
                h = star(hx, hy, 6, 14, rnd.randint(4, 10))
                if all(geo.point_in_ring(x, y, outer) for x, y in h) and all(
                        math.hypot(hx - c[0], hy - c[1]) > 32 for c in (geo.ring_centroid(g) for g in holes)):
                    holes.append(h)
            if not holes:
                continue
            merged = geo.bridge_holes(outer, holes)
            for _ in range(150):
                x, y = rnd.uniform(-110, 110), rnd.uniform(-110, 110)
                self.assertEqual(geo.point_in_polygon(x, y, [outer] + holes), geo.point_in_ring(x, y, merged))
                checked += 1
        self.assertGreater(checked, 5000)


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='bdot_test_')
        cls.data = os.path.join(cls.tmp, 'BDOT10k')
        os.makedirs(cls.data)
        make_dataset(cls.data)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def load(self, **kw):
        bbox = kw.pop('bbox', None)
        p = BdotParser(self.data, **kw)
        g, layers = SpatialGrid(), {}
        p.load(g, layers, bbox)
        return p, g, layers

    def test_scan_places_and_history(self):
        p, g, layers = self.load()
        self.assertEqual(p.class_codes(), ['ADMS_P', 'BUBD_A', 'OIPR_P', 'PTGN_A', 'PTLZ_A', 'PTWP_A', 'SKDR_L'])   # metadane.xml pominięty
        self.assertEqual([x[0] for x in p.places()], ['Dalekowo', 'Testowo'])
        self.assertEqual(p.stats['historical_skipped'], 1)
        self.assertEqual(len(g), 10)
        self.assertEqual((layers['BUBD_A'].kind, layers['SKDR_L'].kind, layers['OIPR_P'].kind), ('polygon', 'line', 'point'))
        self.assertEqual(len(self.load(only_current=False)[1]), 11)

    def test_geometry_types(self):
        _, g, _ = self.load()
        by = {}
        for f in g.features.values():
            by.setdefault(f.layer, []).append(f)
        forest = by['PTLZ_A'][0]
        self.assertEqual(forest.bbox, (E0, N0, E0 + 1000, N0 + 1000))                    # x = wschód, y = północ
        self.assertAlmostEqual(forest.area(), 1000 * 1000 - 400 * 400)
        self.assertTrue(forest.contains_point(E0 + 100, N0 + 100, 1))
        self.assertFalse(forest.contains_point(E0 + 500, N0 + 500, 1))                   # w dziurze
        b = by['BUBD_A'][0]                                                              # MultiSurface: dziura należy do 2. wielokąta
        self.assertEqual([len(r) for r in b.parts], [1, 2])
        self.assertAlmostEqual(b.area(), 60 * 60 + 100 * 100 - 40 * 40)
        self.assertEqual(b.attrs['funkcjaOgolnaBudynku'], '1110')
        self.assertNotIn('nazwa', b.attrs)                                               # xsi:nil
        road = [f for f in by['SKDR_L'] if f.attrs['klasaDrogi'] == 'G'][0]
        self.assertAlmostEqual(road.length(), 100 + math.pi * 50, delta=0.5)             # odcinek + półokrąg
        gp = [f for f in by['SKDR_L'] if f.attrs['klasaDrogi'] == 'GP'][0]
        self.assertEqual(gp.parts[0][0], (E0, N0 + 900))
        self.assertEqual(len(by['OIPR_P'][0].parts), 2)                                  # MultiPoint

    def test_axis_order_rules(self):
        def read(srs, axis='auto'):
            xml = (f'<c xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:ot="u"><gml:featureMember><ot:OT_ADMS_P><ot:geometria>'
                   f'<gml:Point {srs}><gml:pos>400000 600000</gml:pos></gml:Point></ot:geometria></ot:OT_ADMS_P></gml:featureMember></c>')
            import io
            return GmlReader(axis).read(io.BytesIO(xml.encode()))[0].parts[0]
        self.assertEqual(read('srsName="urn:ogc:def:crs:EPSG::2180"'), (600000.0, 400000.0))
        self.assertEqual(read('srsName="EPSG:2180"'), (400000.0, 600000.0))
        self.assertEqual(read('srsName="urn:ogc:def:crs:EPSG::2180"', 'xy'), (400000.0, 600000.0))
        self.assertEqual(read('srsName="EPSG:2180"', 'yx'), (600000.0, 400000.0))

    def test_bbox_filter_zip_cache_and_errors(self):
        p, g, _ = self.load(bbox=(E0 - 1500 + 500, N0 - 1500 + 500, E0 + 2500, N0 + 2500))
        self.assertGreaterEqual(p.stats['outside_skipped'], 2)
        self.assertEqual(p.place_bbox('Testowo', 100), (E0 + 400, N0 + 400, E0 + 600, N0 + 600))
        self.assertIsNone(p.place_bbox('Nie ma', 100))
        self.assertEqual(p.place_bbox('testowo', 100), p.place_bbox('Testowo', 100))        # bez rozróżniania wielkości liter
        self.assertEqual([x[0] for x in p.find_places('owo')], ['Dalekowo', 'Testowo'])    # podpowiedzi po fragmencie
        self.assertIsNone(p.place_bbox('owo', 100))                                        # fragment NIE wybiera obszaru
        zp = os.path.join(self.tmp, 'paczka.zip')
        with zipfile.ZipFile(zp, 'w') as z:
            for fn in os.listdir(self.data):
                z.write(os.path.join(self.data, fn), f'PL.PZGiK.370.2607/BDOT10k/{fn}')
        pz = BdotParser(zp)
        gz = SpatialGrid()
        pz.load(gz, {})
        self.assertEqual(len(gz), 10)
        cache = os.path.join(self.data, '.bdot_cache_viewer')
        self.assertTrue(os.path.isdir(cache))
        self.assertEqual(len(BdotParser(self.data).class_codes()), 7)                    # katalog cache nie jest danymi
        for fn in os.listdir(cache):                                                     # uszkodzony cache -> wczytanie od nowa
            with open(os.path.join(cache, fn), 'wb') as fh:
                fh.write(b'garbage')
        self.assertEqual(len(self.load()[1]), 10)
        broken = os.path.join(self.data, 'PL.X__OT_PTTR_A.xml')
        with open(broken, 'w') as fh:
            fh.write('<broken')
        try:
            p4, g4, _ = self.load()
            self.assertEqual(len(p4.errors), 1)
            self.assertEqual(len(g4), 10)
        finally:
            os.remove(broken)
        with self.assertRaises(FileNotFoundError):
            BdotParser(os.path.join(self.tmp, 'nie_ma'))


class ViewStyleMeasureTests(unittest.TestCase):
    def test_view(self):
        v = View(1000, 600, 96)
        v.fit((E0, N0, E0 + 1000, N0 + 500))
        self.assertEqual(v.to_screen(v.cx, v.cy), (500.0, 300.0))
        self.assertGreater(v.to_screen(E0, N0)[1], v.to_screen(E0, N0 + 500)[1])         # północ u góry
        p0 = v.to_world(700, 150)
        v.zoom_at(700, 150, 2.0)
        p1 = v.to_world(700, 150)
        self.assertAlmostEqual(p0[0], p1[0]); self.assertAlmostEqual(p0[1], p1[1])
        v.set_denominator(10000)
        self.assertAlmostEqual(v.denominator(), 10000, places=4)
        self.assertAlmostEqual(View(10, 10, 96).mm_to_px(25.4), 96)
        h = View(); h.cx = 1; h.remember(); h.cx = 2; h.remember(); h.cx = 3
        self.assertTrue(h.back() and h.cx == 2 and h.back() and h.cx == 1 and not h.back())
        self.assertTrue(h.forward() and h.cx == 2)
        h.fit((5, 5, 5, 5))                                                              # zdegenerowana ramka nie wywala programu

    def test_styles_backward_compatible(self):
        s = StyleBook.load(os.path.join(HERE, 'styles.json'))
        self.assertIsNone(s.error)
        self.assertEqual(s.rule('SKDR_L', {'klasaDrogi': 'S'}, 'SK', 'line')['fill'], '#ff5555')
        r = s.rule('SKDR_L', {'klasaDrogi': 'I'}, 'SK', 'line')                          # reguła uzupełnia „default”
        self.assertEqual((r['fill'], r['dash'], r['double']), ('', (4, 4), True))
        self.assertEqual(s.rule('SKDR_L', {'klasaDrogi': 'zz'}, 'SK', 'line')['fill'], '#ffffff')
        self.assertEqual(s.rule('KUXX_A', {}, 'KU', 'polygon'), {'fill': '', 'outline': '#df65b0'})   # nieznana klasa: sam obrys
        self.assertEqual(s.rule('PTXX_A', {}, 'PT', 'polygon')['fill'], '#d9f0d3')
        self.assertFalse(s.in_scale('BUBD_A', 100000))
        self.assertTrue(s.in_scale('BUBD_A', 5000))
        self.assertIsNotNone(s.label_spec('ADMS_P'))
        broken = StyleBook.load(os.path.join(HERE, 'nie_ma.json'))
        self.assertTrue(broken.error)
        self.assertEqual(broken.rule('X_A', {}, 'BU', 'polygon')['fill'], '#e68a8a')

    def test_attribute_hints_and_real_oipr_values(self):
        from models import Feature
        feats = [Feature(i, 'X_P', 'XX', 'point', [(0, 0)], (0, 0, 0, 0),
                         {'Klasa': 'OT_X_P', 'lokalnyId': str(i), 'rodzaj': v, 'nazwa': 'n', 'jeden': 'x'})
                 for i, v in enumerate(['a', 'a', 'b'])]
        self.assertEqual(attribute_hints(feats), [('rodzaj', [('a', 2), ('b', 1)])])      # bez id-ków, nazw i stałych
        book = StyleBook.load(os.path.join(HERE, 'styles.json'))
        for value, shape in (('drzewo lub grupa drzew', 'tree'), ('mały las', 'tree'), ('kępa krzewów lub kosodrzewiny', 'circle')):
            self.assertEqual(book.rule('OIPR_P', {'rodzaj': value}, 'OI', 'point')['shape'], shape)
        self.assertEqual(book.rule('OIPR_P', {'rodzaj': 'kapliczka'}, 'OI', 'point')['shape'], 'cross')   # stare reguły zostały

    def test_measure(self):
        self.assertEqual(measure.describe([(0, 0)], 'length'), measure.HINT)
        t = measure.describe([(0, 0), (0, 100), (100, 100)], 'length')
        self.assertIn('200.00 m', t); self.assertIn('azymut 90.0°', t)
        t = measure.describe([(0, 0), (0, 100), (100, 100), (100, 0)], 'area', True)
        self.assertIn('10 000.0 m² (1.0000 ha)', t); self.assertIn('400.00 m', t)


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='bdot_test_')
        os.makedirs(os.path.join(cls.tmp, 'd'))
        make_dataset(os.path.join(cls.tmp, 'd'))
        cls.styles = StyleBook.load(os.path.join(HERE, 'styles.json'))
        cls.grid, cls.layers = SpatialGrid(), {}
        BdotParser(os.path.join(cls.tmp, 'd')).load(cls.grid, cls.layers)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def draw(self, view, styles=None, labels=True):
        cv = SvgCanvas(view.w, view.h, view.dpi)
        r = MapRenderer(cv, styles or self.styles)
        r.render(self.grid, self.layers, view, labels)
        r.draw_scale_bar(view)
        return cv.to_string(), r

    def village_view(self):
        v = View(1100, 800, 96)
        v.fit((E0 - 20, N0 - 20, E0 + 1020, N0 + 1000), 0.02)
        return v

    def test_holes_are_real_holes(self):
        svg, _ = self.draw(self.village_view())
        ET.fromstring(svg.encode('utf-8'))                                               # poprawny XML
        forest = [l for l in svg.split('\n') if 'fill="#2ca25f"' in l]
        self.assertEqual(len(forest), 1)                                                 # jeden wielokąt z „mostkiem”
        self.assertIn('stroke="none"', forest[0])                                        # bez widocznego szwu
        self.assertEqual(len(re.findall(r'<polyline[^>]*stroke="#186539"', svg)), 2)     # obrys zewnętrzny + obrys dziury
        self.assertIsNone(re.search(r'<polygon[^>]*fill="#f5f5f5"', svg))                # brak „zamalowywania” dziur kolorem tła
        self.assertLess(svg.index('fill="#e8e4d8"'), svg.index('fill="#2ca25f"'))        # PTGN (pod lasem) narysowany wcześniej

    def test_clipping_keeps_coordinates_bounded(self):
        v = View(900, 600, 96)
        v.cx, v.cy = E0 + 120, N0 + 150
        v.set_denominator(150)
        svg, r = self.draw(v)
        nums = [float(x) for pts in re.findall(r'points="([^"]+)"', svg) for x in re.split(r'[ ,]', pts)]
        self.assertTrue(nums)
        self.assertLessEqual(max(abs(n) for n in nums), 900 + r.CLIP_MARGIN + 1)

    def test_scale_range_labels_colors_visibility(self):
        v = self.village_view()
        far = View(1100, 800, 96)
        far.cx, far.cy = E0 + 500, N0 + 500
        far.set_denominator(200000)
        _, r = self.draw(far)
        self.assertEqual(r.hidden_layers, 2)                                             # BUBD_A i OIPR_P poza zakresem skali
        svg, _ = self.draw(v)
        self.assertIn('>Testowo</text>', svg)                                            # etykieta miejscowości
        self.assertNotIn('>Testowo</text>', self.draw(v, labels=False)[0])
        self.layers['BUBD_A'].user_color = '#00ff00'
        self.assertIn('fill="#00ff00"', self.draw(v)[0])
        self.layers['BUBD_A'].user_color = None
        self.layers['PTLZ_A'].visible = False
        self.assertNotIn('#2ca25f', self.draw(v)[0])
        self.layers['PTLZ_A'].visible = True
        self.layers['SKDR_L'].width = 3
        thick = max(float(m) for m in re.findall(r'stroke="#ffffff" stroke-width="([\d.]+)"', self.draw(v)[0]))
        self.layers['SKDR_L'].width = 1
        thin = max(float(m) for m in re.findall(r'stroke="#ffffff" stroke-width="([\d.]+)"', self.draw(v)[0]))
        self.assertAlmostEqual(thick / thin, 3, places=3)                                # kontrolka grubości działa

    def test_custom_symbols_from_json(self):
        data = dict(self.styles.data)
        data['SYMBOLS'] = {'testsym': [
            {'type': 'polygon', 'pts': [[-1, -1], [1, -1], [0, 1]], 'fill': '$color', 'outline': 'black'},
            {'type': 'circle', 'c': [0, 0], 'r': 0.5, 'fill': '#123456', 'outline': ''},
            {'type': 'line', 'pts': [[0, 0], [0, 2]], 'color': '#abcdef', 'width': 3},
            {'type': 'polygon', 'pts': [[0, 0]]},                   # uszkodzone prymitywy są pomijane
            {'nope': 1},
            {'type': 'circle', 'c': [0], 'r': 'x'},
        ]}
        data['OIPR_P'] = {**data['OIPR_P'], 'rules': {'pomnik': {'shape': 'testsym', 'color': '#ff4444', 'size_mm': 4}}}
        styles = StyleBook(data)
        v = self.village_view()
        svg, _ = self.draw(v, styles)
        self.assertRegex(svg, r'<polygon[^>]*fill="#ff4444"')                         # $color = kolor reguły
        self.assertIn('<ellipse', svg)
        self.assertIn('fill="#123456"', svg)
        line = re.search(r'<polyline points="([\d.,\- ]+)"[^>]*stroke="#abcdef"', svg)
        y0, y1 = (float(p.split(',')[1]) for p in line.group(1).split())
        self.assertLess(y1, y0)                                                        # oś y symbolu skierowana w górę
        self.layers['OIPR_P'].user_color = '#00ff00'                                   # kolor z panelu warstw nadpisuje $color
        try:
            self.assertRegex(self.draw(v, styles)[0], r'<polygon[^>]*fill="#00ff00"')
        finally:
            self.layers['OIPR_P'].user_color = None
        data['OIPR_P']['rules']['pomnik']['shape'] = 'nie_ma_takiego'                  # nieznana nazwa -> zwykłe koło
        self.assertIn('<ellipse', self.draw(v, StyleBook(data))[0])
        self.assertEqual(StyleBook({'SYMBOLS': 'zle'}).symbols, {})                    # błędny typ nie psuje stylu


# ===========================================================================
# Znaki z SVG i import GUGiK (na sztucznym, minimalnym „repozytorium” w katalogu tymczasowym)
# ===========================================================================
SVGNS = 'xmlns="http://www.w3.org/2000/svg"'


def _mk(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)


def _opt(**kw):
    return '<Option type="Map">' + ''.join(f'<Option name="{k}" value="{v}" type="QString"/>' for k, v in kw.items()) + '</Option>'


def _svg_layer(name, size, color, **kw):
    return f'<layer class="SvgMarker" pass="0" enabled="1">{_opt(name=name, size=size, size_unit="MM", color=color, outline_color="0,0,0,255", **kw)}</layer>'


def _marker(n, *layers):
    return f'<symbol name="{n}" type="marker" alpha="1">' + ''.join(layers) + '</symbol>'


def make_fake_repo(root):
    r = os.path.join(root, 'BDOT10k_GML_SHP')
    _mk(os.path.join(r, 'BDOT10k_SVG', 'kapliczka.svg'),
        f'<svg {SVGNS} viewBox="0 0 20 20"><rect x="4" y="9" width="12" height="9" fill="param(fill) #000000" stroke="param(outline) #000000"/>'
        '<path d="M10 3 V0 M8.5 1.5 H11.5" stroke="#000" stroke-width="1" fill="none"/></svg>')
    _mk(os.path.join(r, 'BDOT10k_SVG', 'pomnik.svg'),
        f'<svg {SVGNS} viewBox="0 0 10 10"><path d="M1 9 A4 4 0 0 1 9 9 Z" fill="param(fill) #ff0000"/></svg>')
    _mk(os.path.join(r, 'BDOT10k_SVG', 'studnia.svg'),
        f'<svg {SVGNS} viewBox="0 0 10 10"><path fill="param(fill) #0000ff" d="M0 0H10V10H0Z M3 3V7H7V3Z"/></svg>')
    cat = ('<qgis hasScaleBasedVisibilityFlag="1" minScale="100000" maxScale="0"><renderer-v2 type="categorizedSymbol" attr="rodzaj"><categories>'
           '<category value="kapliczka" symbol="0" render="true"/><category value="pomnik" symbol="1" render="true"/>'
           '<category value="krzyz" symbol="2" render="false"/><category value="" symbol="3" render="true"/>'
           '<category value="" symbol="4" render="true"><Option type="List"><Option value="studnia"/><Option value="zdroj"/></Option></category>'
           '</categories><symbols>' + _marker('0', _svg_layer('kapliczka.svg', 5, '232,176,74,255'))
           + _marker('1', _svg_layer('pomnik.svg', 4, '255,40,40,255,rgb:1,0.1,0.1,1'))
           + _marker('2', _svg_layer('pomnik.svg', 1, '0,0,0,255'))
           + _marker('3', '<layer class="SimpleMarker" pass="0" enabled="1">' + _opt(name='circle', size='2', size_unit='MM', color='200,0,200,255', outline_color='0,0,0,255', outline_width='0.2') + '</layer>')
           + _marker('4', _svg_layer('studnia.svg', 3, '10,10,200,255')) + '</symbols></renderer-v2></qgis>')
    nodef = ('<qgis><renderer-v2 type="categorizedSymbol" attr="rodzaj"><categories><category value="a" symbol="0" render="true"/></categories><symbols>'
             + _marker('0', '<layer class="SimpleMarker" pass="0" enabled="1">' + _opt(name='triangle', size='3', size_unit='MM', color='10,200,10,255', outline_color='0,0,0,255') + '</layer>')
             + '</symbols></renderer-v2></qgis>')
    expr = ('<qgis><renderer-v2 type="categorizedSymbol" attr="if(&quot;a&quot; = 1, 1, 2)"><categories><category value="1" symbol="0" render="true"/></categories>'
            '<symbols>' + _marker('0', '<layer class="SimpleMarker" pass="0" enabled="1">' + _opt(name='circle', size='2') + '</layer>') + '</symbols></renderer-v2></qgis>')
    for name, text in (('oipr', cat), ('oizz', nodef), ('oiyy', expr), ('adms', '<qgis><renderer-v2 type="singleSymbol"><symbols/></renderer-v2></qgis>')):
        _mk(os.path.join(r, 'BDOT10k_QML', name + '.qml'), text)
    _mk(os.path.join(r, 'layer_specs.py'), "LAYER_SPECS = (\n"
        "  {'name': 'a', 'source': 'OT_OIPR_P', 'style': 'oipr.qml', 'xml_filter_current': 'koniecWersjiObiektu is null'},\n"
        "  {'name': 'e', 'source': 'OT_OIPR_P', 'style': 'oipr.qml', 'target': 'labels'},\n"
        "  {'name': 'b', 'source': 'OT_OIZZ_P', 'style': 'oizz.qml'},\n"
        "  {'name': 'c', 'source': 'OT_OIYY_P', 'style': 'oiyy.qml'},\n"
        "  {'name': 'd1', 'source': 'OT_ADMS_P', 'style': 'adms.qml', 'filter': 'x'},\n"
        "  {'name': 'd2', 'source': 'OT_ADMS_P', 'style': 'adms.qml'},\n"
        "  {'name': 'l', 'source': 'OT_SKDR_L', 'style': 'oipr.qml'},\n)\n")
    return r


def snapshot(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            with open(p, 'rb') as fh:
                out[p] = hashlib.sha1(fh.read()).hexdigest()
    return out


class SvgSymbolTests(unittest.TestCase):
    def test_arcs_are_exact(self):
        # (argumenty łuku, poprawny środek) – dla każdej kombinacji flag środek wynika ze specyfikacji SVG
        for args, c in (((10, 0, 10, 10, 0, 0, 1, 0, 10), (0, 0)), ((-10, 0, 10, 10, 0, 1, 1, 10, 0), (0, 0)),
                        ((10, 0, 10, 10, 0, 0, 0, 0, 10), (10, 10))):
            pts = svgs.arc_points(*args)
            self.assertLess(max(abs(math.hypot(x - c[0], y - c[1]) - 10) for x, y in pts), 1e-9)
            self.assertEqual(pts[-1], (args[7], args[8]))

    def test_path_parsing(self):
        a = svgs.parse_path('M 0 0 L 10 0 L 10 10 L 0 10 Z')
        self.assertEqual(a, svgs.parse_path('m0 0 l10 0 l0 10 l-10 0 z'))
        self.assertEqual(a, svgs.parse_path('M0,0 H10 V10 H0 z'))
        self.assertEqual(svgs.parse_path('M0 0 10 0 10 10')[0][0], [(0, 0), (10, 0), (10, 10)])        # niejawne L po M
        self.assertEqual(len(svgs.parse_path('M0 0 L5 0 L5 5 Z M20 20 L25 20 L25 25 Z')), 2)
        self.assertEqual(svgs.parse_path('M0 0 L 10 garbage 5'), [])                                      # uszkodzone dane: bez wyjątku
        self.assertEqual(svgs.parse_path(None), [])
        circle = svgs.parse_path('M-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0 z')[0][0]
        self.assertLess(max(abs(math.hypot(x, y) - 5) for x, y in circle), 1e-9)

    def test_symbols(self):
        one = lambda body, vb='0 0 10 10', **kw: svgs.svg_to_primitives(f'<svg {SVGNS} viewBox="{vb}">{body}</svg>', **kw)
        p = one('<rect x="0" y="0" width="10" height="20" fill="#f00"/>', '0 0 10 20')[0]['pts']
        self.assertEqual((min(q[0] for q in p), max(q[0] for q in p), min(q[1] for q in p), max(q[1] for q in p)), (-0.5, 0.5, -1.0, 1.0))
        tl = one('<rect width="1" height="1"/>')[0]['pts']
        self.assertEqual((min(q[0] for q in tl), max(q[1] for q in tl)), (-1.0, 1.0))                  # lewy górny róg SVG => (-1, +1): oś y w górę
        donut = one('<path d="M0 0H10V10H0Z M3 3V7H7V3Z"/>')
        self.assertEqual((len(donut), len(donut[0]['holes'])), (1, 1))
        nested = one('<path d="M0 0H10V10H0Z M2 2V8H8V2Z M4 4V6H6V4Z"/>')                           # wyspa w dziurze = osobny wielokąt
        self.assertEqual((len(nested), len(nested[0]['holes'])), (2, 1))
        q = one('<circle cx="5" cy="5" r="5" fill="param(fill) #123456" stroke="param(outline) #654321" stroke-width="0.5"/>')[0]
        self.assertEqual((q['fill'], q['outline']), ('$color', '#000000'))
        self.assertAlmostEqual(q['width_u'], 0.1)
        baked = one('<circle cx="5" cy="5" r="5" fill="param(fill) #123456"/>', fill_color='#ff8800', outline_color='#abcdef')[0]
        self.assertEqual(baked['fill'], '#ff8800')
        scaled = one('<g transform="scale(2)"><line x1="0" y1="0" x2="1" y2="0" stroke="#000" stroke-width="1"/></g>')[0]
        self.assertAlmostEqual(scaled['width_u'], 0.4)                                                  # grubość skaluje się z transformacją
        self.assertEqual(one('<rect width="5" height="5" fill="#f00" fill-opacity="0"/>'), [])


class ImporterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='bdot_test_')
        cls.repo = make_fake_repo(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_conversion_and_read_only(self):
        before = snapshot(self.tmp)
        data, report, stats = gugik.convert_repo(self.tmp)                               # rodzic folderu repozytorium też jest akceptowany
        self.assertEqual(snapshot(self.tmp), before)                                     # repozytorium nietknięte
        text = '\n'.join(report)
        self.assertEqual(sorted(k for k in data if k not in ('_info', 'SYMBOLS')), ['OIPR_P', 'OIZZ_P'])
        self.assertRegex(text, r'POMINIĘTO ADMS_P.*filtry')                              # kilka specyfikacji – odmowa zamiast zgadywania
        self.assertRegex(text, r'POMINIĘTO OIYY_P.*wyrażenie')
        self.assertIn('GPL-3.0', data['_info'])
        oi = data['OIPR_P']
        self.assertEqual((oi['attr'], oi['max_denominator']), ('rodzaj', 100000))
        self.assertEqual(oi['rules']['kapliczka'], {'shape': 'kapliczka', 'color': '#e8b04a', 'size_mm': 5.0})
        self.assertEqual(oi['rules']['pomnik']['color'], '#ff2828')                      # kolor z dopiskiem przestrzeni barw
        self.assertEqual(oi['rules']['krzyz'], {'hide': True})
        self.assertEqual(oi['rules']['studnia'], oi['rules']['zdroj'])                   # kategoria wielowartościowa
        self.assertEqual(data['OIZZ_P']['default'], {'hide': True})                      # brak kategorii „pozostałe” => nie rysuj
        sym = data['SYMBOLS']
        self.assertTrue(any(p.get('fill') == '$color' for p in sym['kapliczka']))
        self.assertTrue(sym['studnia'][0].get('holes'))
        self.assertGreater(len(sym['pomnik'][0]['pts']), 10)                             # łuk spłaszczony do łamanej

    def test_overlay_and_hide_semantics(self):
        data, _, _ = gugik.convert_repo(self.repo)
        out = os.path.join(self.tmp, 'symbols_test.json')
        gugik.write_json(out, data)
        with open(out, encoding='utf-8') as fh:
            self.assertEqual(json.load(fh), data)                                        # zapis i odczyt bez strat
        book = StyleBook.load(os.path.join(HERE, 'styles.json'), overlay=out)
        self.assertIsNone(book.error)
        self.assertEqual(book.overlaid, ['OIPR_P', 'OIZZ_P'])
        self.assertIn('dom_z_krzyzem', book.symbols)                                     # własne znaki obok zaimportowanych
        self.assertEqual(book.rule('OIPR_P', {'rodzaj': 'kapliczka'}, 'OI', 'point')['shape'], 'kapliczka')
        self.assertTrue(book.rule('OIPR_P', {'rodzaj': 'krzyz'}, 'OI', 'point')['hide'])
        self.assertEqual(book.rule('SKDR_L', {'klasaDrogi': 'S'}, 'SK', 'line')['fill'], '#ff5555')   # linie bez zmian
        listed = book.rule('OIZZ_P', {'rodzaj': 'a'}, 'OI', 'point')
        self.assertFalse(listed.get('hide'))                                             # „hide” z default nie może przecieknąć do reguły
        self.assertEqual(listed['shape'], 'prosty_triangle')
        self.assertTrue(book.rule('OIZZ_P', {'rodzaj': 'zzz'}, 'OI', 'point')['hide'])
        self.assertTrue(book.rule('OIZZ_P', {}, 'OI', 'point')['hide'])
        missing = StyleBook.load(os.path.join(HERE, 'styles.json'), overlay=os.path.join(self.tmp, 'nie_ma.json'))
        self.assertTrue(missing.error)                                                   # brak nakładki nie jest fatalny
        self.assertEqual(missing.rule('SKDR_L', {'klasaDrogi': 'S'}, 'SK', 'line')['fill'], '#ff5555')

    def test_helpers_and_cli(self):
        self.assertIsNone(gugik.qgis_color('1,2,3,0'))
        self.assertEqual(gugik.qgis_color('#A0b0C0'), '#a0b0c0')
        self.assertAlmostEqual(gugik.to_mm(10, 'MapUnit'), 1.0)                          # 10 m na mapie 1:10 000 = 1 mm
        self.assertAlmostEqual(gugik.to_mm(72, 'Point'), 25.4)
        out = os.path.join(self.tmp, 'cli.json')
        none = os.path.join(self.tmp, 'none.json')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(gugik.main([self.tmp, '--out', out]), 0)
            self.assertEqual(gugik.main([os.path.join(self.tmp, 'brak')]), 2)
            self.assertEqual(gugik.main([self.tmp, '--klasy', 'ZZZZ_P', '--out', none]), 1)
        self.assertTrue(os.path.getsize(out) > 300)
        self.assertFalse(os.path.exists(none))

    def test_style_diagnostics(self):
        from models import Feature, LayerInfo
        from styles import describe_point_styles
        data, _, _ = gugik.convert_repo(self.repo)
        out = os.path.join(self.tmp, 'diag.json')
        gugik.write_json(out, data)
        grid, layers = SpatialGrid(), {}
        for i, (code, attrs) in enumerate([('OIPR_P', {'rodzaj': 'kapliczka'}), ('OIPR_P', {'rodzaj': 'krzyz'}), ('OIPR_P', {'rodzaj': 'KOD_999'}),
                                           ('OIKM_P', {'rodzaj': 'x'})]):
            grid.add_feature(Feature(i, code, 'OI', 'point', [(E0, N0)], (E0, N0, E0, N0), attrs))
            layers.setdefault(code, LayerInfo(code, 'OI', 'point'))
        base = StyleBook.load(os.path.join(HERE, 'styles.json'))
        text = '\n'.join(describe_point_styles(grid, layers, base))
        self.assertIn('OIKM_P  (1 obiektów)  styl: ogólny styl kategorii', text)             # klasa bez wpisu => kropka
        self.assertIn('zwykła kropka', text)
        merged = StyleBook.load(os.path.join(HERE, 'styles.json'), overlay=out)
        text = '\n'.join(describe_point_styles(grid, layers, merged))
        self.assertIn('znak „kapliczka” z SYMBOLS', text)
        self.assertIn('UKRYTY (hide)', text)
        self.assertIn("rodzaj='KOD_999'", text)
        self.assertIn('nie ma własnej reguły', text)                                         # wartość spoza kategorii QML
        info = merged.explain('OIPR_P', {'rodzaj': 'kapliczka'}, 'OI', 'point')
        self.assertEqual((info['source'], info['how']), ('GUGiK (symbols_gugik.json)', "reguła rodzaj='kapliczka'"))
        self.assertEqual(describe_point_styles(grid, {}, merged), ['W wczytanych danych nie ma klas punktowych (…_P).'])

    def test_zip_nested_folder_wrong_folder_and_report(self):
        with tempfile.TemporaryDirectory(prefix='bdot_zip_') as tmp:
            zp = os.path.join(tmp, 'BDOT10k_GML_SHP-master.zip')                      # układ jak „Download ZIP” z GitHuba
            with zipfile.ZipFile(zp, 'w') as z:
                for d, _, files in os.walk(self.repo):
                    for f in files:
                        p = os.path.join(d, f)
                        z.write(p, 'BDOT10k_GML_SHP-master/' + os.path.relpath(p, self.repo).replace(os.sep, '/'))
                z.writestr('BDOT10k_GML_SHP-master/README.md', 'nic')
            with open(zp, 'rb') as fh:
                zip_hash = hashlib.sha1(fh.read()).hexdigest()
            from_zip, _, _ = gugik.convert_repo(zp)
            from_dir, _, _ = gugik.convert_repo(self.repo)
            self.assertEqual(from_zip, from_dir)                                        # ZIP daje ten sam wynik co folder
            with open(zp, 'rb') as fh:
                self.assertEqual(hashlib.sha1(fh.read()).hexdigest(), zip_hash)         # ZIP nietknięty
            deep = os.path.join(tmp, 'a', 'b', 'BDOT10k_GML_SHP-master')
            shutil.copytree(self.repo, deep)
            self.assertEqual(gugik.find_repo(os.path.join(tmp, 'a')), deep)             # repozytorium w podfolderze
            data = os.path.join(tmp, 'PL.PZGiK.330.1408', 'BDOT10k')
            os.makedirs(data)
            with open(os.path.join(data, 'PL.PZGiK.330.1408__OT_BUBD_A.xml'), 'w') as fh:
                fh.write('<x/>')
            with self.assertRaises(FileNotFoundError) as cm:
                gugik.convert_repo(data)                                                # folder z DANYMI zamiast repozytorium
            self.assertIn('DANYMI', str(cm.exception))
            self.assertIn('Download ZIP', str(cm.exception))
            empty = os.path.join(tmp, 'pusty')
            os.makedirs(empty)
            with self.assertRaises(FileNotFoundError) as cm:
                gugik.convert_repo(empty)
            self.assertNotIn('DANYMI', str(cm.exception))
            rep = os.path.join(tmp, 'raport.txt')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(gugik.main([zp, '--out', os.path.join(tmp, 'o.json'), '--raport', rep]), 0)
            with open(rep, encoding='utf-8') as fh:
                text = fh.read()
            self.assertIn('OK OIPR_P', text)
            self.assertIn('POMINIĘTO ADMS_P', text)                                     # polskie znaki zapisane poprawnie

    def test_opt_in_download(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory(prefix='bdot_dl_') as tmp:
            zp = os.path.join(tmp, 'repo.zip')
            with zipfile.ZipFile(zp, 'w') as z:
                for d, _, files in os.walk(self.repo):
                    for f in files:
                        p = os.path.join(d, f)
                        z.write(p, 'BDOT10k_GML_SHP-master/' + os.path.relpath(p, self.repo).replace(os.sep, '/'))
            uri = Path(zp).as_uri()
            dest = os.path.join(tmp, 'got.zip')
            used, size = gugik.download_zip(['file:///nie/ma/takiego.zip', uri], dest)      # pierwszy adres zawodzi, drugi działa
            self.assertEqual((used, size), (uri, os.path.getsize(zp)))
            with self.assertRaises(gugik.DownloadError) as cm:                               # błąd zawiera adres do ręcznego pobrania
                gugik.download_zip(['file:///nie/ma/takiego.zip'], dest)
            self.assertIn(gugik.REPO_URL, str(cm.exception))
            txt = os.path.join(tmp, 'x.txt')
            with open(txt, 'w') as fh:
                fh.write('to nie jest zip')
            with self.assertRaisesRegex(gugik.DownloadError, 'nie jest archiwum ZIP'):
                gugik.download_zip([Path(txt).as_uri()], dest)
            with self.assertRaisesRegex(gugik.DownloadError, 'większy niż'):
                gugik.download_zip([uri], dest, max_bytes=100)                               # twardy limit rozmiaru
            with self.assertRaisesRegex(gugik.DownloadError, 'dozwolone tylko'):
                gugik.download_zip(['ftp://example.com/x.zip'], dest)
            before = set(os.listdir(tempfile.gettempdir()))
            out = os.path.join(tmp, 'dl.json')
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(gugik.main(['--pobierz', uri, '--out', out]), 0)            # niestandardowy adres
                old = gugik.ZIP_URLS
                gugik.ZIP_URLS = ('file:///nie/ma.zip', uri)                                  # --pobierz bez adresu: lista GitHuba (podmieniona)
                try:
                    self.assertEqual(gugik.main(['--pobierz', '--out', out]), 0)
                finally:
                    gugik.ZIP_URLS = old
                self.assertEqual(gugik.main(['--pobierz', 'file:///nie/ma.zip', '--out', out]), 3)
                for bad in ([], [self.repo, '--pobierz']):                                    # trzeba wybrać dokładnie jedno źródło
                    with self.assertRaises(SystemExit):
                        gugik.main(bad)
            self.assertEqual(set(os.listdir(tempfile.gettempdir())) - before - {os.path.basename(tmp)}, set())   # brak śmieci w TEMP
            with open(out, encoding='utf-8') as fh:
                self.assertIn('OIPR_P', json.load(fh))

    def test_symbol_rendering_holes_and_scaling_stroke(self):
        sym = {'ring': [{'type': 'polygon', 'pts': [[-1, -1], [1, -1], [1, 1], [-1, 1]], 'holes': [[[-.5, -.5], [.5, -.5], [.5, .5], [-.5, .5]]],
                         'fill': '$color', 'outline': '#112233', 'width_u': 0.2}]}
        data = dict(StyleBook.load(os.path.join(HERE, 'styles.json')).data)
        data['SYMBOLS'] = sym
        data['OIPR_P'] = {'default': {'shape': 'ring', 'color': '#ff0000', 'size_mm': 6}}
        from models import Feature, LayerInfo
        grid, layers = SpatialGrid(), {'OIPR_P': LayerInfo('OIPR_P', 'OI', 'point')}
        grid.add_feature(Feature(0, 'OIPR_P', 'OI', 'point', [(E0, N0)], (E0, N0, E0, N0), {}))

        def widths(size_mm):
            data['OIPR_P']['default']['size_mm'] = size_mm
            v = View(400, 300, 96)
            v.cx, v.cy = E0, N0
            v.set_denominator(1000)
            cv = SvgCanvas(v.w, v.h)
            MapRenderer(cv, StyleBook(data)).render(grid, layers, v, False)
            svg = cv.to_string()
            self.assertRegex(svg, r'<polygon[^>]*fill="#ff0000"[^>]*stroke="none"')       # wypełnienie z mostkiem, bez obrysu
            lines = re.findall(r'<polyline[^>]*stroke="#112233" stroke-width="([\d.]+)"', svg)
            self.assertEqual(len(lines), 2)                                              # obrys zewnętrzny + obrys dziury
            return float(lines[0])
        self.assertAlmostEqual(widths(24) / widths(12), 2.0, places=2)                   # grubość skaluje się z rozmiarem znaku


if __name__ == '__main__':
    unittest.main(verbosity=2)
