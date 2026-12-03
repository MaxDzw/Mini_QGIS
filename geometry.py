# -*- coding: utf-8 -*-
"""
Geometria obliczeniowa – czysty Python (bez numpy / shapely).

Konwencja: punkt = krotka (x, y) = (wschód, północ) w metrach (PL-1992),
pierścień wielokąta = lista punktów BEZ powtórzonego punktu zamykającego,
ramka (bbox) = (xmin, ymin, xmax, ymax).
"""
import math


# ---------------------------------------------------------------------------
# Ramki (bbox)
# ---------------------------------------------------------------------------
def bbox_of(pts):
    """Ramka otaczająca ciąg punktów."""
    it = iter(pts)
    x0, y0 = next(it)
    x1, y1 = x0, y0
    for x, y in it:
        if x < x0:
            x0 = x
        elif x > x1:
            x1 = x
        if y < y0:
            y0 = y
        elif y > y1:
            y1 = y
    return (x0, y0, x1, y1)


def bbox_union(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def bbox_intersects(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def bbox_expand(b, d):
    return (b[0] - d, b[1] - d, b[2] + d, b[3] + d)


# ---------------------------------------------------------------------------
# Długości, pola, środki ciężkości
# ---------------------------------------------------------------------------
def polyline_length(pts):
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
               for i in range(len(pts) - 1))


def ring_perimeter(ring):
    if len(ring) < 2:
        return 0.0
    return polyline_length(ring) + math.hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1])


def signed_area(ring):
    """Pole ze znakiem (wzór Gaussa / „shoelace”); dodatnie = przeciwnie do ruchu wskazówek zegara.
    Liczone względem pierwszego wierzchołka – stabilne numerycznie dla dużych współrzędnych."""
    n = len(ring)
    if n < 3:
        return 0.0
    x0, y0 = ring[0]
    xp, yp = ring[-1][0] - x0, ring[-1][1] - y0
    s = 0.0
    for x, y in ring:
        x -= x0
        y -= y0
        s += xp * y - x * yp
        xp, yp = x, y
    return s / 2.0


def polygon_area(rings):
    """Pole wielokąta z dziurami: |pole zewnętrznego| − Σ |pola dziur|."""
    if not rings:
        return 0.0
    return abs(signed_area(rings[0])) - sum(abs(signed_area(h)) for h in rings[1:])


def ring_centroid(ring):
    a = signed_area(ring)
    if abs(a) < 1e-12:
        n = len(ring)
        return (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)
    x0, y0 = ring[0]
    cx = cy = 0.0
    xp, yp = ring[-1][0] - x0, ring[-1][1] - y0
    for x, y in ring:
        x -= x0
        y -= y0
        c = xp * y - x * yp
        cx += (xp + x) * c
        cy += (yp + y) * c
        xp, yp = x, y
    return (x0 + cx / (6.0 * a), y0 + cy / (6.0 * a))


def azimuth(p, q):
    """Azymut geodezyjny w stopniach (od północy, zgodnie z ruchem wskazówek zegara)."""
    return math.degrees(math.atan2(q[0] - p[0], q[1] - p[1])) % 360.0


# ---------------------------------------------------------------------------
# Położenie punktu względem figur
# ---------------------------------------------------------------------------
def point_in_ring(x, y, ring):
    """Test „promień w prawo” (reguła parzysty-nieparzysty)."""
    inside = False
    n = len(ring)
    xj, yj = ring[n - 1]
    for i in range(n):
        xi, yi = ring[i]
        if (yi > y) != (yj > y):
            if x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
        xj, yj = xi, yi
    return inside


def point_in_polygon(x, y, rings):
    """Wewnątrz zewnętrznego pierścienia i poza wszystkimi dziurami."""
    if not rings or not point_in_ring(x, y, rings[0]):
        return False
    for hole in rings[1:]:
        if point_in_ring(x, y, hole):
            return False
    return True


def dist_point_segment(px, py, x1, y1, x2, y2):
    """Odległość punktu od ODCINKA (rzut ograniczony do końców)."""
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 == 0.0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def dist_point_polyline(px, py, pts, closed=False):
    n = len(pts)
    if n == 0:
        return float('inf')
    if n == 1:
        return math.hypot(px - pts[0][0], py - pts[0][1])
    best = float('inf')
    last = n if closed else n - 1
    for i in range(last):
        a = pts[i]
        b = pts[(i + 1) % n]
        d = dist_point_segment(px, py, a[0], a[1], b[0], b[1])
        if d < best:
            best = d
    return best


# ---------------------------------------------------------------------------
# Uproszczenie (Douglas–Peucker)
# ---------------------------------------------------------------------------
def douglas_peucker(pts, tol):
    """Uproszczenie łamanej otwartej; wersja iteracyjna (bez limitu rekursji)."""
    n = len(pts)
    if n < 3:
        return list(pts)
    keep = [False] * n
    keep[0] = keep[n - 1] = True
    tol2 = tol * tol
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ax, ay = pts[a]
        dx, dy = pts[b][0] - ax, pts[b][1] - ay
        d2 = dx * dx + dy * dy
        best, idx = -1.0, -1
        for i in range(a + 1, b):
            px, py = pts[i]
            if d2 == 0.0:
                dist2 = (px - ax) ** 2 + (py - ay) ** 2
            else:
                c = dx * (py - ay) - dy * (px - ax)
                dist2 = c * c / d2          # kwadrat odległości od PROSTEJ
            if dist2 > best:
                best, idx = dist2, i
        if best > tol2:
            keep[idx] = True
            stack.append((a, idx))
            stack.append((idx, b))
    return [p for p, k in zip(pts, keep) if k]


def simplify_ring(ring, tol):
    """Uproszczenie pierścienia zamkniętego: dzielimy go w najdalszym od startu wierzchołku.
    Zwraca [] gdy pierścień zdegenerował się poniżej 3 punktów."""
    n = len(ring)
    if n <= 3:
        return list(ring)
    x0, y0 = ring[0]
    f = max(range(1, n), key=lambda i: (ring[i][0] - x0) ** 2 + (ring[i][1] - y0) ** 2)
    a = douglas_peucker(ring[:f + 1], tol)
    b = douglas_peucker(ring[f:] + [ring[0]], tol)
    out = a[:-1] + b[:-1]
    return out if len(out) >= 3 else []


# ---------------------------------------------------------------------------
# Przycinanie do prostokąta
# ---------------------------------------------------------------------------
def _liang_barsky(x0, y0, x1, y1, xmin, ymin, xmax, ymax):
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - xmin), (dx, xmax - x0), (-dy, y0 - ymin), (dy, ymax - y0)):
        if p == 0.0:
            if q < 0.0:
                return None
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    a = (x0, y0) if t0 == 0.0 else (x0 + t0 * dx, y0 + t0 * dy)
    b = (x1, y1) if t1 == 1.0 else (x0 + t1 * dx, y0 + t1 * dy)
    return a, b


def clip_polyline(pts, rect):
    """Przycięcie łamanej do prostokąta (Liang–Barsky); wynik: lista łamanych."""
    xmin, ymin, xmax, ymax = rect
    out, cur = [], []
    for i in range(len(pts) - 1):
        seg = _liang_barsky(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], xmin, ymin, xmax, ymax)
        if seg is None:
            if len(cur) >= 2:
                out.append(cur)
            cur = []
            continue
        a, b = seg
        if cur and cur[-1] == a:
            cur.append(b)
        else:
            if len(cur) >= 2:
                out.append(cur)
            cur = [a, b]
    if len(cur) >= 2:
        out.append(cur)
    return out


def _clip_half(pts, axis, bound, keep_ge):
    out = []
    if not pts:
        return out
    prev = pts[-1]
    prev_in = prev[axis] >= bound if keep_ge else prev[axis] <= bound
    for cur in pts:
        cur_in = cur[axis] >= bound if keep_ge else cur[axis] <= bound
        if cur_in != prev_in:
            t = (bound - prev[axis]) / (cur[axis] - prev[axis])
            if axis == 0:
                out.append((bound, prev[1] + t * (cur[1] - prev[1])))
            else:
                out.append((prev[0] + t * (cur[0] - prev[0]), bound))
        if cur_in:
            out.append(cur)
        prev, prev_in = cur, cur_in
    return out


def clip_ring(ring, rect):
    """Przycięcie pierścienia do prostokąta (Sutherland–Hodgman)."""
    xmin, ymin, xmax, ymax = rect
    out = ring
    for axis, bound, ge in ((0, xmin, True), (0, xmax, False), (1, ymin, True), (1, ymax, False)):
        out = _clip_half(out, axis, bound, ge)
        if not out:
            return []
    return out


# ---------------------------------------------------------------------------
# Wielokąt z dziurami -> jeden pierścień (do rysowania na Canvas Tk)
# ---------------------------------------------------------------------------
def orient(ring, ccw=True):
    """Zwraca pierścień o zadanej orientacji (kopia, gdy trzeba odwrócić)."""
    return ring if (signed_area(ring) > 0) == ccw else ring[::-1]


def _in_triangle(p, a, b, c):
    def cross(o, u, v):
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])
    d1, d2, d3 = cross(a, b, p), cross(b, c, p), cross(c, a, p)
    neg = d1 < 0 or d2 < 0 or d3 < 0
    pos = d1 > 0 or d2 > 0 or d3 > 0
    return not (neg and pos)


def bridge_holes(outer, holes):
    """Wtapia dziury w pierścień zewnętrzny przez „mostki” (algorytm Eberly’ego).

    Wynik to jeden pierścień, który dowolna reguła wypełnienia (parzysty-nieparzysty
    lub nonzero) wypełnia dokładnie jak wielokąt z dziurami – dzięki temu Canvas Tk
    rysuje dziury naprawdę przezroczyste, a nie „zamalowane” kolorem tła."""
    ring = list(orient(outer, True))
    hs = [orient(h, False) for h in holes if len(h) >= 3]
    hs.sort(key=lambda h: -max(p[0] for p in h))        # od prawej do lewej
    for h in hs:
        mi = max(range(len(h)), key=lambda i: h[i][0])
        m = h[mi]
        n = len(ring)
        best_x, best_i = None, -1
        for i in range(n):
            a, b = ring[i], ring[(i + 1) % n]
            if (a[1] <= m[1] < b[1]) or (b[1] <= m[1] < a[1]):
                x = a[0] + (m[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                if x >= m[0] and (best_x is None or x < best_x):
                    best_x, best_i = x, i
        if best_i < 0:
            continue                                     # dziura poza obrysem – pomijamy
        a, b = ring[best_i], ring[(best_i + 1) % n]
        j = best_i if a[0] > b[0] else (best_i + 1) % n
        p = ring[j]
        i_pt = (best_x, m[1])
        if p[1] != m[1] or p[0] != best_x:
            best_tan, best_d = None, None
            for k, v in enumerate(ring):
                if k == j or not _in_triangle(v, m, i_pt, p):
                    continue
                dx = v[0] - m[0]
                if dx <= 0:
                    continue
                tan = abs(v[1] - m[1]) / dx
                d = dx * dx + (v[1] - m[1]) ** 2
                if best_tan is None or tan < best_tan or (tan == best_tan and d < best_d):
                    best_tan, best_d, j = tan, d, k
        ring = ring[:j + 1] + h[mi:] + h[:mi + 1] + [ring[j]] + ring[j + 1:]
    return ring


# ---------------------------------------------------------------------------
# Pozostałe
# ---------------------------------------------------------------------------
def interior_point(rings):
    """Punkt leżący WEWNĄTRZ wielokąta (z dziurami) – do etykiet.
    Poziome linie skanujące; wybieramy środek najszerszego odcinka wnętrza."""
    x0, y0, x1, y1 = bbox_of(rings[0])
    best, best_w = None, -1.0
    for k in range(1, 8):
        y = y0 + (y1 - y0) * k / 8.0
        xs = []
        for ring in rings:
            n = len(ring)
            xj, yj = ring[n - 1]
            for i in range(n):
                xi, yi = ring[i]
                if (yi > y) != (yj > y):
                    xs.append((xj - xi) * (y - yi) / (yj - yi) + xi)
                xj, yj = xi, yi
        xs.sort()
        for a in range(0, len(xs) - 1, 2):
            w = xs[a + 1] - xs[a]
            if w > best_w:
                best_w, best = w, ((xs[a] + xs[a + 1]) / 2.0, y)
    if best is not None:
        return best
    c = ring_centroid(rings[0])
    return c


def polyline_midpoint(pts):
    """Punkt w połowie długości łamanej + kierunek odcinka (radiany, osie świata)."""
    total = polyline_length(pts)
    if total == 0.0 or len(pts) < 2:
        return pts[0][0], pts[0][1], 0.0
    half, acc = total / 2.0, 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if acc + seg >= half and seg > 0:
            t = (half - acc) / seg
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]),
                    math.atan2(b[1] - a[1], b[0] - a[0]))
        acc += seg
    a, b = pts[-2], pts[-1]
    return b[0], b[1], math.atan2(b[1] - a[1], b[0] - a[0])


def arc_through_3_points(p1, p2, p3, step_deg=4.0):
    """Łuk koła przechodzący przez trzy punkty (GML: gml:Arc) -> łamana."""
    ax, ay = p1
    bx, by = p2
    cx, cy = p3
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [p1, p2, p3]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a1, a2, a3 = (math.atan2(p[1] - uy, p[0] - ux) for p in (p1, p2, p3))
    ccw = ((bx - ax) * (cy - by) - (by - ay) * (cx - bx)) > 0
    tau = 2.0 * math.pi
    if ccw:
        while a2 < a1:
            a2 += tau
        while a3 < a2:
            a3 += tau
    else:
        while a2 > a1:
            a2 -= tau
        while a3 > a2:
            a3 -= tau
    n = max(2, int(abs(a3 - a1) / math.radians(step_deg)) + 1)
    pts = [(ux + r * math.cos(a1 + (a3 - a1) * i / n), uy + r * math.sin(a1 + (a3 - a1) * i / n))
           for i in range(n + 1)]
    pts[0], pts[-1] = p1, p3
    return pts
