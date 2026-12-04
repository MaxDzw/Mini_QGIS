# -*- coding: utf-8 -*-
"""
Zamiana znaku SVG na prymitywy znaku punktowego (format SYMBOLS z styles.json). Czysty Python.

Obsługa (jak w znakach QGIS / GUGiK): <path> (M L H V C S Q T A Z, także zapis względny), <polyline>,
<polygon>, <rect>, <circle>, <ellipse>, <line>, grupy <g>, <use>, atrybut transform
(matrix/translate/scale/rotate/skewX/skewY), style fill / stroke / stroke-width / opacity oraz
znaczniki QGIS  param(fill) / param(outline).

Wynik: lista prymitywów we współrzędnych znaku: środek viewBox = (0, 0), dłuższy bok = 2
(czyli 1 = połowa rozmiaru znaku), oś y w górę:
    {"type": "polygon", "pts": [...], "holes": [[...]], "fill": "$color", "outline": "#000000", "width_u": 0.04}
    {"type": "line",    "pts": [...], "color": "#000000", "width_u": 0.04}
Dziury wielokątów wynikają z zagnieżdżenia ścieżek (reguła parzysty-nieparzysty).
"""
import math
import re
import xml.etree.ElementTree as ET

import geometry as geo

FILL_TOKEN = '$color'
_NUM = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')
_PARAM = re.compile(r'^param\(([\w-]+)\)\s*(.*)$')
_SKIP = {'metadata', 'defs', 'namedview', 'title', 'desc', 'text', 'style', 'clipPath', 'mask',
         'linearGradient', 'radialGradient', 'pattern', 'filter', 'marker', 'symbol'}
_NAMED = {'black': '#000000', 'white': '#ffffff', 'red': '#ff0000', 'green': '#008000', 'blue': '#0000ff',
          'yellow': '#ffff00', 'gray': '#808080', 'grey': '#808080', 'orange': '#ffa500', 'brown': '#a52a2a',
          'purple': '#800080', 'cyan': '#00ffff', 'magenta': '#ff00ff', 'lime': '#00ff00', 'navy': '#000080',
          'maroon': '#800000', 'olive': '#808000', 'teal': '#008080', 'silver': '#c0c0c0', 'pink': '#ffc0cb'}


def _local(tag):
    return tag.rsplit('}', 1)[-1]


# ---------------------------------------------------------------------------
# Przekształcenia afiniczne (a, b, c, d, e, f):  x' = a x + c y + e,  y' = b x + d y + f
# ---------------------------------------------------------------------------
IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(m, n):
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def mat_apply(m, x, y):
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def parse_transform(text):
    m = IDENT
    for name, args in re.findall(r'(\w+)\s*\(([^)]*)\)', text or ''):
        a = [float(v) for v in _NUM.findall(args)]
        t = IDENT
        if name == 'matrix' and len(a) == 6:
            t = tuple(a)
        elif name == 'translate' and a:
            t = (1, 0, 0, 1, a[0], a[1] if len(a) > 1 else 0.0)
        elif name == 'scale' and a:
            t = (a[0], 0, 0, a[1] if len(a) > 1 else a[0], 0, 0)
        elif name == 'rotate' and a:
            r = math.radians(a[0])
            t = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)
            if len(a) == 3:
                t = mat_mul(mat_mul((1, 0, 0, 1, a[1], a[2]), t), (1, 0, 0, 1, -a[1], -a[2]))
        elif name == 'skewX' and a:
            t = (1, 0, math.tan(math.radians(a[0])), 1, 0, 0)
        elif name == 'skewY' and a:
            t = (1, math.tan(math.radians(a[0])), 0, 1, 0, 0)
        m = mat_mul(m, t)
    return m


# ---------------------------------------------------------------------------
# Łuk eliptyczny SVG -> punkty (SVG 1.1, dodatek F.6.5)
# ---------------------------------------------------------------------------
def arc_points(x1, y1, rx, ry, phi_deg, large, sweep, x2, y2, step_deg=8.0):
    """Punkty łuku od (x1, y1) do (x2, y2), bez punktu początkowego."""
    if x1 == x2 and y1 == y2:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0.0 or ry == 0.0:
        return [(x2, y2)]
    phi = math.radians(phi_deg)
    c, s = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p, y1p = c * dx + s * dy, -s * dx + c * dy
    lam = x1p ** 2 / rx ** 2 + y1p ** 2 / ry ** 2
    if lam > 1.0:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = c * cxp - s * cyp + (x1 + x2) / 2.0
    cy = s * cxp + c * cyp + (y1 + y2) / 2.0

    def angle(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    t1 = angle(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2.0 * math.pi
    elif sweep and dt < 0:
        dt += 2.0 * math.pi
    n = max(2, int(math.ceil(abs(math.degrees(dt)) / step_deg)))
    pts = []
    for j in range(1, n + 1):
        t = t1 + dt * j / n
        pts.append((cx + rx * math.cos(t) * c - ry * math.sin(t) * s,
                    cy + rx * math.cos(t) * s + ry * math.sin(t) * c))
    pts[-1] = (x2, y2)
    return pts


def _cubic(p0, p1, p2, p3, n=14):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1.0 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _quad(p0, p1, p2, n=10):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1.0 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


# ---------------------------------------------------------------------------
# Atrybut d ścieżki -> podścieżki [(punkty, zamknięta)]
# ---------------------------------------------------------------------------
def parse_path(d):
    subs = []
    cur = None
    x = y = sx = sy = 0.0
    cmd = None
    last_ctrl = None
    last_cmd = None
    s = d or ''
    n = len(s)
    i = 0

    def skip():
        nonlocal i
        while i < n and s[i] in ' ,\t\r\n':
            i += 1

    def num():
        nonlocal i
        skip()
        m = _NUM.match(s, i)
        if not m:
            raise ValueError('liczba')
        i = m.end()
        return float(m.group())

    def flag():
        nonlocal i
        skip()
        if i >= n or s[i] not in '01':
            raise ValueError('flaga')
        i += 1
        return int(s[i - 1])

    while True:
        skip()
        if i >= n:
            break
        if s[i].isalpha():
            cmd = s[i]
            i += 1
            if cmd in 'Zz':
                if cur is not None:
                    cur[1] = True
                    x, y = sx, sy
                cur = None
                last_cmd, last_ctrl = 'Z', None
                continue
        elif cmd is None:
            break
        rel = cmd.islower()
        C = cmd.upper()
        try:
            if C != 'M' and cur is None:
                cur = [[(x, y)], False]
                subs.append(cur)
            if C == 'M':
                nx, ny = num(), num()
                if rel:
                    nx, ny = nx + x, ny + y
                x, y = sx, sy = nx, ny
                cur = [[(x, y)], False]
                subs.append(cur)
                cmd = 'l' if rel else 'L'
                last_ctrl = None
            elif C == 'L':
                nx, ny = num(), num()
                if rel:
                    nx, ny = nx + x, ny + y
                x, y = nx, ny
                cur[0].append((x, y))
                last_ctrl = None
            elif C == 'H':
                nx = num()
                x = x + nx if rel else nx
                cur[0].append((x, y))
                last_ctrl = None
            elif C == 'V':
                ny = num()
                y = y + ny if rel else ny
                cur[0].append((x, y))
                last_ctrl = None
            elif C in 'CS':
                if C == 'C':
                    x1, y1 = num(), num()
                    if rel:
                        x1, y1 = x1 + x, y1 + y
                elif last_cmd is not None and last_cmd.upper() in 'CS' and last_ctrl:
                    x1, y1 = 2 * x - last_ctrl[0], 2 * y - last_ctrl[1]
                else:
                    x1, y1 = x, y
                x2, y2, nx, ny = num(), num(), num(), num()
                if rel:
                    x2, y2, nx, ny = x2 + x, y2 + y, nx + x, ny + y
                cur[0].extend(_cubic((x, y), (x1, y1), (x2, y2), (nx, ny)))
                last_ctrl = (x2, y2)
                x, y = nx, ny
            elif C in 'QT':
                if C == 'Q':
                    x1, y1 = num(), num()
                    if rel:
                        x1, y1 = x1 + x, y1 + y
                elif last_cmd is not None and last_cmd.upper() in 'QT' and last_ctrl:
                    x1, y1 = 2 * x - last_ctrl[0], 2 * y - last_ctrl[1]
                else:
                    x1, y1 = x, y
                nx, ny = num(), num()
                if rel:
                    nx, ny = nx + x, ny + y
                cur[0].extend(_quad((x, y), (x1, y1), (nx, ny)))
                last_ctrl = (x1, y1)
                x, y = nx, ny
            elif C == 'A':
                rx, ry, rot = num(), num(), num()
                large, sweep = flag(), flag()
                nx, ny = num(), num()
                if rel:
                    nx, ny = nx + x, ny + y
                cur[0].extend(arc_points(x, y, rx, ry, rot, large, sweep, nx, ny))
                x, y = nx, ny
                last_ctrl = None
            else:
                i += 1
        except (ValueError, IndexError):
            break
        last_cmd = cmd
    return [(pts, closed) for pts, closed in subs if len(pts) >= 2]


# ---------------------------------------------------------------------------
# Style, kolory
# ---------------------------------------------------------------------------
def _style(el, parent):
    st = dict(parent)
    for k in ('fill', 'stroke', 'stroke-width', 'fill-opacity', 'stroke-opacity', 'opacity'):
        if el.get(k) is not None:
            st[k] = el.get(k).strip()
    if el.get('style'):
        for pair in el.get('style').split(';'):
            if ':' in pair:
                k, v = pair.split(':', 1)
                st[k.strip()] = v.strip()
    return st


def _color(value, params):
    """Kolor SVG -> '#rrggbb', token '$color' (param(fill)) albo None (brak)."""
    if value is None:
        return None
    v = value.strip()
    m = _PARAM.match(v)
    if m:
        name, fallback = m.group(1), m.group(2).strip()
        if name == 'fill':
            return params.get('fill', FILL_TOKEN)
        if name == 'outline':
            return params.get('outline', _color(fallback, params) or '#000000')
        v = fallback
    low = v.lower()
    if low in ('', 'none', 'transparent'):
        return None
    if low in _NAMED:
        return _NAMED[low]
    if re.fullmatch(r'#[0-9a-f]{6}', low):
        return low
    if re.fullmatch(r'#[0-9a-f]{3}', low):
        return '#' + ''.join(ch * 2 for ch in low[1:])
    m = re.fullmatch(r'rgb\(\s*([\d.]+%?)\s*,\s*([\d.]+%?)\s*,\s*([\d.]+%?)\s*\)', low)
    if m:
        ch = []
        for g in m.groups():
            ch.append(int(round(float(g[:-1]) * 2.55)) if g.endswith('%') else int(round(float(g))))
        return '#%02x%02x%02x' % tuple(max(0, min(255, c)) for c in ch)
    return None


def _width(value):
    if value is None:
        return 1.0
    v = value.strip()
    m = _PARAM.match(v)
    if m:
        v = m.group(2).strip() or '1'
    m = _NUM.match(v)
    return float(m.group()) if m else 1.0


def _f(el, name, default=0.0):
    v = el.get(name)
    if v is None:
        return default
    m = _NUM.match(v.strip())
    return float(m.group()) if m else default


# ---------------------------------------------------------------------------
# Przejście po drzewie SVG
# ---------------------------------------------------------------------------
def _shape_subpaths(el, tag):
    """Podścieżki elementu w jego własnych współrzędnych."""
    if tag == 'path':
        return parse_path(el.get('d') or '')
    if tag in ('polyline', 'polygon'):
        v = [float(t) for t in _NUM.findall(el.get('points') or '')]
        pts = list(zip(v[0::2], v[1::2]))
        return [(pts, tag == 'polygon')] if len(pts) >= 2 else []
    if tag == 'line':
        return [([(_f(el, 'x1'), _f(el, 'y1')), (_f(el, 'x2'), _f(el, 'y2'))], False)]
    if tag == 'rect':
        x, y, w, h = _f(el, 'x'), _f(el, 'y'), _f(el, 'width'), _f(el, 'height')
        return [([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)] if w > 0 and h > 0 else []
    if tag in ('circle', 'ellipse'):
        cx, cy = _f(el, 'cx'), _f(el, 'cy')
        rx = _f(el, 'r') if tag == 'circle' else _f(el, 'rx')
        ry = _f(el, 'r') if tag == 'circle' else _f(el, 'ry')
        if rx <= 0 or ry <= 0:
            return []
        k = 48
        return [([(cx + rx * math.cos(2 * math.pi * i / k), cy + ry * math.sin(2 * math.pi * i / k)) for i in range(k)], True)]
    return []


def _walk(el, m, style, params, ids, shapes, skipped, depth=0):
    tag = _local(el.tag)
    if tag in _SKIP or depth > 40:
        if tag in ('clipPath', 'mask', 'linearGradient', 'radialGradient', 'pattern', 'filter', 'text'):
            skipped.add(tag)
        return
    m = mat_mul(m, parse_transform(el.get('transform')))
    st = _style(el, style)
    if tag == 'use':
        href = el.get('{http://www.w3.org/1999/xlink}href') or el.get('href') or ''
        target = ids.get(href[1:]) if href.startswith('#') else None
        if target is not None:
            mu = mat_mul(m, (1, 0, 0, 1, _f(el, 'x'), _f(el, 'y')))
            _walk(target, mu, st, params, ids, shapes, skipped, depth + 1)
        else:
            skipped.add('use')
        return
    subs = _shape_subpaths(el, tag)
    if subs:
        opacity = _f_str(st.get('opacity'), 1.0)
        fill = _color(st.get('fill'), params) if tag != 'line' else None
        stroke = _color(st.get('stroke'), params)
        if opacity * _f_str(st.get('fill-opacity'), 1.0) < 0.05:
            fill = None
        if opacity * _f_str(st.get('stroke-opacity'), 1.0) < 0.05:
            stroke = None
        det = abs(m[0] * m[3] - m[1] * m[2])
        sw = _width(st.get('stroke-width')) * (math.sqrt(det) or 1.0)
        if fill is not None or stroke is not None:
            moved = [([mat_apply(m, x, y) for x, y in pts], closed) for pts, closed in subs]
            shapes.append((moved, fill, stroke, sw))
    for child in el:
        _walk(child, m, st, params, ids, shapes, skipped, depth + 1)


def _f_str(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Wielokąty z dziurami (parzysty-nieparzysty)
# ---------------------------------------------------------------------------
def group_rings(rings):
    """[(zewnętrzny, [dziury])] – ring leżący wewnątrz nieparzystej liczby innych jest dziurą."""
    info = []
    for r in rings:
        if len(r) >= 3:
            info.append({'ring': r, 'area': abs(geo.signed_area(r)), 'probe': geo.interior_point([r])})
    info.sort(key=lambda t: -t['area'])
    for i, t in enumerate(info):
        t['containers'] = [j for j in range(i) if geo.point_in_ring(t['probe'][0], t['probe'][1], info[j]['ring'])]
        t['depth'] = len(t['containers'])
    polys = {}
    for i, t in enumerate(info):
        if t['depth'] % 2 == 0:
            polys[i] = (t['ring'], [])
    for i, t in enumerate(info):
        if t['depth'] % 2 == 1:
            owners = [j for j in t['containers'] if j in polys]
            if owners:
                polys[max(owners)][1].append(t['ring'])        # najmniejszy (ostatni po sortowaniu) zewnętrzny
    return [polys[k] for k in sorted(polys)]


# ---------------------------------------------------------------------------
# Główna funkcja
# ---------------------------------------------------------------------------
def _r(v):
    return round(v, 4)


def _clean(pts):
    out = []
    for p in pts:
        q = (_r(p[0]), _r(p[1]))
        if not out or out[-1] != q:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def svg_to_primitives(source, outline_color='#000000', fill_color=None, info=None):
    """
    source: tekst/bytes SVG albo element ET. fill_color: None -> param(fill) zostaje tokenem '$color',
    inaczej wstawiany jest ten kolor. Zwraca listę prymitywów (patrz opis modułu).
    info (dict, opcjonalnie) dostaje klucz 'skipped' – nazwy pominiętych elementów.
    """
    root = ET.fromstring(source) if isinstance(source, (str, bytes)) else source
    params = {'outline': outline_color}
    if fill_color:
        params['fill'] = fill_color
    vb = root.get('viewBox')
    if vb:
        vx, vy, vw, vh = [float(v) for v in re.split(r'[\s,]+', vb.strip())]
    else:
        vw, vh = _f(root, 'width', 100.0) or 100.0, _f(root, 'height', 100.0) or 100.0
        vx = vy = 0.0
    ids = {e.get('id'): e for e in root.iter() if e.get('id')}
    shapes, skipped = [], set()
    _walk(root, IDENT, {'fill': '#000000'}, params, ids, shapes, skipped)
    unit = 2.0 / max(vw, vh)
    cx, cy = vx + vw / 2.0, vy + vh / 2.0

    def norm(pts):
        return [((x - cx) * unit, -(y - cy) * unit) for x, y in pts]

    prims = []
    for subs, fill, stroke, sw in shapes:
        width_u = _r(max(0.0, sw * unit))
        if fill is not None:
            rings = [_clean(norm(pts)) for pts, _closed in subs]
            for outer, holes in group_rings([r for r in rings if len(r) >= 3]):
                p = {'type': 'polygon', 'pts': [list(q) for q in outer], 'fill': fill, 'outline': stroke or ''}
                if holes:
                    p['holes'] = [[list(q) for q in h] for h in holes]
                if stroke:
                    p['width_u'] = width_u
                prims.append(p)
        elif stroke is not None:
            for pts, closed in subs:
                pl = _clean(norm(pts))
                if closed and len(pl) >= 3:
                    pl.append(pl[0])
                if len(pl) >= 2:
                    prims.append({'type': 'line', 'pts': [list(q) for q in pl], 'color': stroke, 'width_u': width_u})
    if info is not None:
        info.setdefault('skipped', set()).update(skipped)
    return prims
