# -*- coding: utf-8 -*-
"""
Jednorazowa konwersja znaków punktowych GUGiK -> symbols_gugik.json (w pełni lokalnie).

Narzędzie czyta LOKALNĄ kopię repozytorium BDOT10k_GML_SHP (layer_specs.py + BDOT10k_QML + BDOT10k_SVG)
TYLKO DO ODCZYTU – niczego w nim nie zmienia i nie łączy się z siecią. Wynik trafia do pliku w formacie
styles.json, który program wczytuje automatycznie jako „nakładkę” na styles.json.

    python import_gugik_symbols.py  C:\\sciezka\\do\\BDOT10k_GML_SHP          (folder repozytorium)
    python import_gugik_symbols.py  C:\\Pobrane\\BDOT10k_GML_SHP-master.zip      (albo prosto plik ZIP z GitHuba)
    python import_gugik_symbols.py  --pobierz                                    (pobierz z GitHuba automatycznie – internet!)
    python import_gugik_symbols.py  C:\\sciezka\\do\\BDOT10k_GML_SHP  --out symbols_gugik.json  --klasy OIPR_P,OIKM_P

Zakres: klasy punktowe (…_P) ze stylami QML typu singleSymbol / categorizedSymbol oparte na zwykłym polu
(np. "rodzaj"), warstwy znaczników SvgMarker i SimpleMarker (także kilka warstw w jednym znaku, kąt,
przesunięcie, punkt zaczepienia). Linie, wypełnienia, wzory i etykiety NIE są konwertowane (zostają
style z styles.json). Wszystko, co pominięto, trafia do raportu.

UWAGA – licencja: repozytorium GUGiK jest na licencji GPL-3.0. Wygenerowany plik zawiera znaki pochodzące
z tego repozytorium; jeśli program będzie rozpowszechniany razem z nim, obowiązują warunki GPL-3.0.
"""
import argparse
import ast
import base64
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import svg_symbols as sv

REPO_URL = 'https://github.com/GlownyUrzadGeodezjiIKartografii/BDOT10k_GML_SHP'
# „HEAD” = domyślna gałąź repozytorium; gałęzie master / main jako zapas (nie mam jak sprawdzić, która jest domyślna)
ZIP_URLS = (REPO_URL + '/archive/HEAD.zip', REPO_URL + '/archive/refs/heads/master.zip', REPO_URL + '/archive/refs/heads/main.zip')
MAX_DOWNLOAD = 300 * 1024 * 1024          # twardy limit rozmiaru pobierania
REFERENCE_SCALE = 10000.0                 # style wtyczki są przygotowane dla skali 1:10 000
LICENCE_NOTE = ('Znaki wygenerowane z repozytorium GUGiK BDOT10k_GML_SHP '
                '(https://github.com/GlownyUrzadGeodezjiIKartografii/BDOT10k_GML_SHP), licencja GPL-3.0.')
DEFAULT_SIZE_MM = 2.0
PLAIN_FIELD = re.compile(r'^\s*"?([A-Za-z_][\w]*)"?\s*$')


# ---------------------------------------------------------------------------
# Drobne narzędzia
# ---------------------------------------------------------------------------
def to_mm(value, unit):
    """Rozmiar QGIS -> milimetry na papierze (jednostki mapy przeliczane dla skali 1:10 000)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    u = unit or 'MM'
    if u in ('MapUnit', 'RenderMetersInMapUnits'):
        return v * 1000.0 / REFERENCE_SCALE
    if u == 'Point':
        return v * 25.4 / 72.0
    if u == 'Pixel':
        return v * 0.264583
    if u == 'Inch':
        return v * 25.4
    return v


def qgis_color(text):
    """'204,100,21,255' (także z dopiskiem przestrzeni barw) albo '#rrggbb' -> '#rrggbb'; None gdy brak/przezroczysty."""
    if not text:
        return None
    t = text.strip()
    if t.startswith('#'):
        return t.lower() if re.fullmatch(r'#[0-9a-fA-F]{6}', t) else None
    parts = t.split(',')
    try:
        r, g, b = (int(float(p)) for p in parts[:3])
    except ValueError:
        return None
    alpha = 255
    if len(parts) > 3:
        try:
            alpha = int(float(parts[3]))
        except ValueError:
            pass
    if alpha == 0:
        return None
    return '#%02x%02x%02x' % tuple(max(0, min(255, c)) for c in (r, g, b))


def props(el):
    """Właściwości warstwy symbolu: <prop k v> (stary zapis) albo <Option name value>."""
    w = {p.get('k'): p.get('v') for p in el.findall('prop')}
    if not w:
        opt = el.find('Option')
        if opt is not None:
            for o in opt.findall('Option'):
                if o.get('name') and o.get('value') is not None:
                    w[o.get('name')] = o.get('value')
    return w


def data_defined(el):
    """Nazwy aktywnych właściwości sterowanych danymi (np. 'size', 'angle')."""
    names = set()
    dd = el.find('data_defined_properties')
    if dd is None:
        return names
    for o in dd.iter('Option'):
        if o.get('name') == 'properties':
            for p in o.findall('Option'):
                opts = {x.get('name'): x.get('value') for x in p.findall('Option')}
                if opts.get('active') == 'true':
                    names.add(p.get('name'))
            break
    return names


def _round(v):
    return round(v, 4)


# ---------------------------------------------------------------------------
# Kształty SimpleMarker (promień 1, środek w (0, 0), oś y w górę)
# ---------------------------------------------------------------------------
def _regular(n, rot=90.0):
    return [[_round(math.cos(math.radians(rot + k * 360.0 / n))), _round(math.sin(math.radians(rot + k * 360.0 / n)))]
            for k in range(n)]


def _star(n=5):
    out = []
    for k in range(2 * n):
        r = 1.0 if k % 2 == 0 else 0.4
        a = math.radians(90 + k * 180.0 / n)
        out.append([_round(r * math.cos(a)), _round(r * math.sin(a))])
    return out


SIMPLE_POLYGONS = {
    'square': [[-1, -1], [1, -1], [1, 1], [-1, 1]],
    'rectangle': [[-1, -1], [1, -1], [1, 1], [-1, 1]],
    'diamond': [[0, -1], [1, 0], [0, 1], [-1, 0]],
    'triangle': _regular(3), 'equilateral_triangle': _regular(3),
    'pentagon': _regular(5), 'hexagon': _regular(6, 0), 'octagon': _regular(8, 22.5), 'star': _star(),
    'semi_circle': [[_round(math.cos(math.radians(a))), _round(math.sin(math.radians(a)))] for a in range(0, 181, 10)],
    'cross_fill': [[-1, -.2], [-.2, -.2], [-.2, -1], [.2, -1], [.2, -.2], [1, -.2], [1, .2], [.2, .2], [.2, 1],
                   [-.2, 1], [-.2, .2], [-1, .2]],
}
SIMPLE_LINES = {
    'cross': [[[-1, 0], [1, 0]], [[0, -1], [0, 1]]],
    'cross2': [[[-.7, -.7], [.7, .7]], [[-.7, .7], [.7, -.7]]],
    'x': [[[-.7, -.7], [.7, .7]], [[-.7, .7], [.7, -.7]]],
    'line': [[[0, -1], [0, 1]]],
    'arrowhead': [[[-1, .7], [0, 0]], [[0, 0], [-1, -.7]]],
}


def simple_marker_prims(p, size_mm, token):
    name = p.get('name', 'circle')
    fill = '$color' if token else (qgis_color(p.get('color')) or '#000000')
    if not token and qgis_color(p.get('color')) is None:
        fill = ''
    outline = qgis_color(p.get('outline_color')) if p.get('outline_style', 'solid') != 'no' else None
    ow = to_mm(p.get('outline_width', 0), p.get('outline_width_unit'))
    width_u = _round(2.0 * ow / size_mm) if size_mm else 0.0
    note = None
    if name in SIMPLE_LINES:
        color = outline or (fill if fill else '#000000')
        w_u = width_u or 0.2
        return [{'type': 'line', 'pts': seg, 'color': color, 'width_u': w_u} for seg in SIMPLE_LINES[name]], note
    if name in SIMPLE_POLYGONS:
        prim = {'type': 'polygon', 'pts': SIMPLE_POLYGONS[name], 'fill': fill, 'outline': outline or ''}
    else:
        if name != 'circle':
            note = f'nieznany kształt SimpleMarker „{name}” – użyto koła'
        prim = {'type': 'circle', 'c': [0, 0], 'r': 1, 'fill': fill, 'outline': outline or ''}
    if outline:
        prim['width_u'] = width_u or 0.05
    return [prim], note


# ---------------------------------------------------------------------------
# Przekształcenia prymitywów znaku
# ---------------------------------------------------------------------------
def transform_prims(prims, k=1.0, angle_deg=0.0, dx=0.0, dy=0.0):
    """p' = Rot_zgodnie_z_ruchem_wskazówek(angle) · (k·p + (dx, dy)); szerokości skalowane przez k."""
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)

    def tp(p):
        x, y = p[0] * k + dx, p[1] * k + dy
        return [_round(x * ca + y * sa), _round(-x * sa + y * ca)]

    out = []
    for pr in prims:
        q = dict(pr)
        if pr['type'] in ('polygon', 'line'):
            q['pts'] = [tp(p) for p in pr['pts']]
            if pr.get('holes'):
                q['holes'] = [[tp(p) for p in h] for h in pr['holes']]
        elif pr['type'] == 'circle':
            c = tp(pr['c'])
            q['c'] = c
            q['r'] = _round(pr['r'] * k)
        if 'width_u' in q:
            q['width_u'] = _round(q['width_u'] * k)
        out.append(q)
    return out


class SymbolStore:
    """Nazwane znaki bez duplikatów (ta sama treść = ta sama nazwa)."""

    def __init__(self):
        self.symbols = {}
        self._by_content = {}

    def add(self, base, prims):
        key = json.dumps(prims, sort_keys=True)
        if key in self._by_content:
            return self._by_content[key]
        name = re.sub(r'[^\w.-]+', '_', base).strip('_') or 'znak'
        cand, n = name, 2
        while cand in self.symbols:
            cand = f'{name}_{n}'
            n += 1
        self.symbols[cand] = prims
        self._by_content[key] = cand
        return cand


# ---------------------------------------------------------------------------
# QML
# ---------------------------------------------------------------------------
def parse_qml(path):
    root = ET.parse(path).getroot()
    rv = root.find('renderer-v2')
    while rv is not None and rv.get('type') in ('pointCluster', 'pointDisplacement', 'invertedPolygonRenderer'):
        inner = rv.find('renderer-v2')
        if inner is None:
            break
        rv = inner
    q = {'scale_on': root.get('hasScaleBasedVisibilityFlag') == '1',
         'min_scale': float(root.get('minScale') or 0), 'max_scale': float(root.get('maxScale') or 0),
         'type': rv.get('type') if rv is not None else None, 'attr': (rv.get('attr') or '') if rv is not None else '',
         'symbols': {}, 'categories': [], 'expression_fields': [f.get('name') for f in root.iter('field') if f.get('expression')]}
    if rv is None:
        return q
    syms = rv.find('symbols')
    for s in (syms.findall('symbol') if syms is not None else []):
        layers = []
        for L in s.findall('layer'):
            layers.append({'class': L.get('class'), 'pass': int(L.get('pass') or 0), 'enabled': L.get('enabled', '1') != '0',
                           'p': props(L), 'dd': data_defined(L)})
        q['symbols'][s.get('name')] = {'type': s.get('type'), 'layers': layers}
    cats = rv.find('categories')
    for c in (cats if cats is not None else []):
        values = [c.get('value')]
        lst = c.find("Option[@type='List']")
        if lst is not None:
            values = [o.get('value') for o in lst.findall('Option')]
        q['categories'].append({'values': [v if v is not None else '' for v in values], 'symbol': c.get('symbol'),
                                'label': c.get('label') or c.get('value') or '', 'render': c.get('render', 'true') != 'false'})
    return q


# ---------------------------------------------------------------------------
# Konwersja jednego znaku (symbol QGIS = kilka warstw znaczników)
# ---------------------------------------------------------------------------
class Converter:
    def __init__(self, svg_dir):
        self.svg_dir = svg_dir
        self.store = SymbolStore()
        self.svg_cache = {}

    def _svg_root(self, name):
        if name in self.svg_cache:
            return self.svg_cache[name]
        root, label = None, None
        try:
            if name.startswith('base64:'):
                root = ET.fromstring(base64.b64decode(name[7:]))
                label = 'emb_' + hashlib.sha1(name.encode()).hexdigest()[:8]
            else:
                path = os.path.join(self.svg_dir, os.path.basename(name.replace('\\', '/')))
                if not os.path.isfile(path) and os.path.isfile(name):
                    path = name
                root = ET.parse(path).getroot()
                label = os.path.splitext(os.path.basename(path))[0]
        except (ET.ParseError, OSError, ValueError):
            root = None
        self.svg_cache[name] = (root, label)
        return root, label

    def symbol_to_rule(self, code, sym, notes):
        """-> (reguła {'shape','color','size_mm'} | None)."""
        layers = [l for l in sorted(sym['layers'], key=lambda l: l['pass']) if l['enabled']]
        usable = [l for l in layers if l['class'] in ('SvgMarker', 'SimpleMarker')]
        for l in layers:
            if l['class'] not in ('SvgMarker', 'SimpleMarker'):
                notes.append(f'warstwa „{l["class"]}” pominięta')
        if not usable:
            return None
        for l in usable:
            for d in sorted(l['dd'] & {'size', 'angle', 'name', 'offset', 'color', 'fillColor'}):
                notes.append(f'właściwość sterowana danymi „{d}” zignorowana (użyto wartości stałej)')
        sizes = [to_mm(l['p'].get('size'), l['p'].get('size_unit')) or DEFAULT_SIZE_MM for l in usable]
        p0 = usable[0]['p']
        simple = (len(usable) == 1 and not float(p0.get('angle') or 0)
                  and not any(self._offset(p0)) and not any(self._anchor(p0)))
        ref = max(sizes)
        first_color = qgis_color(usable[0]['p'].get('color')) or '#000000'
        all_prims, base = [], None
        for l, size in zip(usable, sizes):
            p = l['p']
            outline = qgis_color(p.get('outline_color')) or '#000000'
            fill = qgis_color(p.get('color'))
            if l['class'] == 'SvgMarker':
                root, label = self._svg_root(p.get('name') or '')
                if root is None:
                    notes.append(f'brak lub uszkodzony plik SVG „{os.path.basename(p.get("name") or "")[:60]}”')
                    continue
                info = {}
                prims = sv.svg_to_primitives(root, outline_color=outline, fill_color=None if simple else fill, info=info)
                if info.get('skipped'):
                    notes.append(f'SVG „{label}”: pominięto elementy {sorted(info["skipped"])}')
                base = base or label
            else:
                prims, note = simple_marker_prims(p, size, simple)
                if note:
                    notes.append(note)
                base = base or 'prosty_' + (p.get('name') or 'circle')
            if not prims:
                continue
            k = size / ref
            ox, oy = self._offset(p)
            ax, ay = self._anchor(p)
            half = ref / 2.0
            dx = (ox / half if half else 0.0) + ax * k
            dy = (-oy / half if half else 0.0) + ay * k          # offset w QGIS: y dodatnie = w dół
            all_prims += transform_prims(prims, k, float(p.get('angle') or 0), dx, dy)
        if not all_prims:
            return None
        if simple and len(usable) == 1:
            name = self.store.add(base, all_prims)
        else:
            name = self.store.add(f'{code}_{base}', all_prims)
        return {'shape': name, 'color': first_color, 'size_mm': _round(ref)}

    @staticmethod
    def _offset(p):
        try:
            ox, oy = (float(v) for v in (p.get('offset') or '0,0').split(',')[:2])
        except ValueError:
            return 0.0, 0.0
        return to_mm(ox, p.get('offset_unit')), to_mm(oy, p.get('offset_unit'))

    @staticmethod
    def _anchor(p):
        """Punkt zaczepienia znaku: Left/Top = 0, Center = 1, Right/Bottom = 2 -> przesunięcie środka (jedn. połowy rozmiaru)."""
        try:
            h = int(float(p.get('horizontal_anchor_point', 1)))
            v = int(float(p.get('vertical_anchor_point', 1)))
        except ValueError:
            return 0.0, 0.0
        return {0: 1.0, 1: 0.0, 2: -1.0}.get(h, 0.0), {0: -1.0, 1: 0.0, 2: 1.0}.get(v, 0.0)


# ---------------------------------------------------------------------------
# Całe repozytorium
# ---------------------------------------------------------------------------
class DownloadError(Exception):
    pass


def download_zip(urls, dest, max_bytes=MAX_DOWNLOAD, timeout=60):
    """Pobiera pierwszy działający URL z listy do pliku `dest` i sprawdza, że to ZIP. -> (url, rozmiar w bajtach).
    Pobrane pliki nigdy nie są wykonywane – layer_specs.py czytamy przez ast.literal_eval."""
    errors = []
    for url in urls:
        if urllib.parse.urlparse(url).scheme not in ('https', 'http', 'file'):
            errors.append(f'{url}: dozwolone tylko adresy https / http / file')
            continue
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'bdot-viewer-import/1.0'})
            size = 0
            with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, 'wb') as out:
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        limit = f'{max_bytes / 1048576:g} MB' if max_bytes >= 1048576 else f'{max_bytes} B'
                        raise DownloadError(f'plik większy niż {limit} – przerwano')
                    out.write(chunk)
            if not zipfile.is_zipfile(dest):
                raise DownloadError('pobrany plik nie jest archiwum ZIP')
            return url, size
        except urllib.error.HTTPError as e:                       # przed URLError (HTTPError jest jego podklasą)
            errors.append(f'{url}: HTTP {e.code} {e.reason}')
        except (urllib.error.URLError, OSError, DownloadError, ValueError) as e:
            errors.append(f'{url}: {getattr(e, "reason", e)}')
    raise DownloadError('Nie udało się pobrać repozytorium:\n  ' + '\n  '.join(errors) +
                        f'\nPobierz ZIP ręcznie ze strony {REPO_URL} (Code -> Download ZIP) i podaj jego ścieżkę.')


def find_repo(path, max_depth=4):
    """Folder repozytorium (zawiera layer_specs.py i BDOT10k_QML): podany folder albo któryś z jego podfolderów."""
    if not os.path.isdir(path):
        return None
    base = path.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        if root.count(os.sep) - base >= max_depth:
            dirs[:] = []
        if 'layer_specs.py' in files and os.path.isdir(os.path.join(root, 'BDOT10k_QML')):
            return root
    return None


def looks_like_data(path):
    """Czy folder wygląda na DANE BDOT10k (pliki OT_*.xml / *.gml), a nie na repozytorium znaków?"""
    if not os.path.isdir(path):
        return False
    base = path.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(path):
        if root.count(os.sep) - base >= 2:
            dirs[:] = []
        if any(f.startswith('PL.') and f.lower().endswith(('.xml', '.gml')) or re.search(r'OT_[A-Z]{4}_[APL]', f) for f in files):
            return True
    return False


def not_found_message(path):
    if looks_like_data(path):
        return (f'To jest folder z DANYMI BDOT10k (pliki OT_*.xml): {path}\n'
                'Importer potrzebuje REPOZYTORIUM znaków z GitHuba – folderu z plikiem layer_specs.py oraz podfolderami '
                f'BDOT10k_QML i BDOT10k_SVG – albo pobranego stamtąd pliku ZIP (Code -> Download ZIP) – {REPO_URL}')
    return (f'Nie znaleziono layer_specs.py + BDOT10k_QML w: {path}\n'
            'Wskaż folder repozytorium BDOT10k_GML_SHP (lub nadrzędny) albo plik ZIP pobrany z GitHuba (Code -> Download ZIP),\n'
            f'albo użyj opcji --pobierz.  Repozytorium: {REPO_URL}')


def read_specs(path):
    """LAYER_SPECS z layer_specs.py – ast.literal_eval, bez wykonywania kodu."""
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == 'LAYER_SPECS' for t in node.targets):
            return list(ast.literal_eval(node.value))
    raise ValueError('Brak LAYER_SPECS w ' + path)


def convert_repo(folder, only=None):
    """-> (dane {SYMBOLS, KLASA: wpis...}, raport [linie], statystyki)."""
    if os.path.isfile(folder) and zipfile.is_zipfile(folder):
        tmp = tempfile.mkdtemp(prefix='gugik_zip_')
        try:
            with zipfile.ZipFile(folder) as zf:                       # tylko potrzebne pliki; zipfile czyści ścieżki typu ../
                for name in zf.namelist():
                    low = name.replace('\\', '/')
                    if low.endswith('/layer_specs.py') or low == 'layer_specs.py' or '/BDOT10k_QML/' in low or '/BDOT10k_SVG/' in low:
                        zf.extract(name, tmp)
            return convert_repo(tmp, only)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    repo = find_repo(folder)
    if repo is None:
        raise FileNotFoundError(not_found_message(folder))
    specs = read_specs(os.path.join(repo, 'layer_specs.py'))
    conv = Converter(os.path.join(repo, 'BDOT10k_SVG'))
    data, report = {}, []
    by_code = {}
    for sp in specs:
        src = sp.get('source', '')
        if src.startswith('OT_') and src.endswith('_P') and sp.get('target') != 'labels':
            by_code.setdefault(src[3:], []).append(sp)
    stats = {'classes': 0, 'skipped': 0}
    for code in sorted(by_code):
        if only and code not in only:
            continue
        lst = by_code[code]
        notes = []
        if len(lst) > 1 or any(k != 'xml_filter_current' and 'filter' in k and sp.get(k) for sp in lst for k in sp):
            report.append(f'POMINIĘTO {code}: kilka specyfikacji / filtry po atrybutach (nieobsługiwane) – zostaje styl z styles.json')
            stats['skipped'] += 1
            continue
        qml_path = os.path.join(repo, 'BDOT10k_QML', lst[0].get('style', ''))
        try:
            q = parse_qml(qml_path)
        except (ET.ParseError, OSError) as e:
            report.append(f'POMINIĘTO {code}: nie można wczytać {lst[0].get("style")}: {e}')
            stats['skipped'] += 1
            continue
        entry = {}
        if q['type'] == 'singleSymbol':
            sym = next(iter(q['symbols'].values()), None)
            rule = conv.symbol_to_rule(code, sym, notes) if sym else None
            if rule is None:
                report.append(f'POMINIĘTO {code}: brak obsługiwanych warstw znaczników')
                stats['skipped'] += 1
                continue
            entry['default'] = rule
        elif q['type'] == 'categorizedSymbol':
            m = PLAIN_FIELD.match(q['attr'])
            if not m or q['attr'].strip().lower() in q['expression_fields']:
                report.append(f'POMINIĘTO {code}: atrybut „{q["attr"]}” to wyrażenie – nieobsługiwane')
                stats['skipped'] += 1
                continue
            entry['attr'] = m.group(1)
            rules, default, cache = {}, None, {}
            for cat in q['categories']:
                sym = q['symbols'].get(cat['symbol'])
                if not cat['render']:
                    rule = {'hide': True}
                elif sym is None:
                    continue
                else:
                    if cat['symbol'] not in cache:
                        cache[cat['symbol']] = conv.symbol_to_rule(code, sym, notes)
                    rule = cache[cat['symbol']]
                    if rule is None:
                        notes.append(f'kategoria „{cat["label"]}”: brak obsługiwanych warstw – ukryta')
                        rule = {'hide': True}
                for v in cat['values']:
                    if v == '':
                        default = rule
                    else:
                        rules[v] = rule
            entry['default'] = default or {'hide': True}          # QGIS nie rysuje wartości spoza kategorii
            entry['rules'] = rules
            if not rules and default is None:
                report.append(f'POMINIĘTO {code}: brak kategorii')
                stats['skipped'] += 1
                continue
        else:
            report.append(f'POMINIĘTO {code}: renderer „{q["type"]}” nieobsługiwany')
            stats['skipped'] += 1
            continue
        if q['scale_on']:
            if q['min_scale']:
                entry['max_denominator'] = int(q['min_scale'])
            if q['max_scale']:
                entry['min_denominator'] = int(q['max_scale'])
        data[code] = entry
        stats['classes'] += 1
        uniq = sorted(set(notes))
        report.append(f'OK {code}: {len(entry.get("rules", {})) or 1} reguł' + (f'  | uwagi: {"; ".join(uniq)}' if uniq else ''))
    out = {'_info': LICENCE_NOTE, 'SYMBOLS': conv.store.symbols}
    out.update(data)
    stats['symbols'] = len(conv.store.symbols)
    return out, report, stats


def write_json(path, data):
    """Jeden klucz najwyższego poziomu na linię (czytelny diff), prymitywy zwarte."""
    parts = [json.dumps(k, ensure_ascii=False) + ':' + json.dumps(v, ensure_ascii=False, separators=(',', ':'))
             for k, v in data.items() if k != 'SYMBOLS']
    sym = data.get('SYMBOLS', {})
    sym_txt = '{\n' + ',\n'.join(' ' + json.dumps(k, ensure_ascii=False) + ':' + json.dumps(v, ensure_ascii=False, separators=(',', ':'))
                                 for k, v in sym.items()) + '\n}'
    parts.insert(1, '"SYMBOLS":' + sym_txt)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write('{\n' + ',\n'.join(parts) + '\n}\n')


def main(argv=None):
    ap = argparse.ArgumentParser(
        description='Konwersja znaków punktowych GUGiK do symbols_gugik.json (tylko odczyt źródła; sieć tylko z --pobierz). '
                    f'Repozytorium: {REPO_URL}')
    ap.add_argument('repo', nargs='?', help='folder repozytorium BDOT10k_GML_SHP (z layer_specs.py, BDOT10k_QML, BDOT10k_SVG) '
                                            'albo pobrany plik ZIP')
    ap.add_argument('--pobierz', nargs='?', const='GITHUB', metavar='URL',
                    help='pobierz repozytorium z GitHuba (albo z podanego adresu ZIP) zamiast wskazywać lokalną kopię; '
                         'jedyna opcja używająca internetu')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'symbols_gugik.json'))
    ap.add_argument('--klasy', help='tylko wskazane klasy, np. OIPR_P,OIKM_P')
    ap.add_argument('--raport', metavar='PLIK', help='zapisz też raport do pliku UTF-8 (omija problemy z kodowaniem konsoli)')
    args = ap.parse_args(argv)
    if bool(args.repo) == bool(args.pobierz):
        ap.error(f'podaj ALBO lokalny folder/ZIP repozytorium, ALBO --pobierz (repozytorium: {REPO_URL})')
    only = {c.strip().upper() for c in args.klasy.split(',')} if args.klasy else None
    tmp = None
    try:
        source = args.repo
        if args.pobierz:
            tmp = tempfile.mkdtemp(prefix='gugik_dl_')
            urls = ZIP_URLS if args.pobierz == 'GITHUB' else (args.pobierz,)
            print('Pobieranie repozytorium (jednorazowo, wymaga internetu)…', file=sys.stderr)
            used, size = download_zip(urls, os.path.join(tmp, 'repo.zip'))
            print(f'Pobrano {used}  ({size / 1048576:.1f} MB)', file=sys.stderr)
            source = os.path.join(tmp, 'repo.zip')
        data, report, stats = convert_repo(source, only)
    except DownloadError as e:
        print('Błąd:', e, file=sys.stderr)
        return 3
    except (FileNotFoundError, ValueError, OSError) as e:
        print('Błąd:', e, file=sys.stderr)
        return 2
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    for line in report:
        print(line)
    if args.raport:
        with open(args.raport, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(report) + '\n')
    if not stats['classes']:
        print('Nic nie przekonwertowano – plik nie został zapisany.', file=sys.stderr)
        return 1
    write_json(args.out, data)
    print(f'\nZapisano {args.out}: klas {stats["classes"]}, znaków {stats["symbols"]}, pominięto klas {stats["skipped"]}.')
    print(LICENCE_NOTE)
    return 0


if __name__ == '__main__':
    sys.exit(main())
