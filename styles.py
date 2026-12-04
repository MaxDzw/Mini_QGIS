# -*- coding: utf-8 -*-
"""
Styl mapy z lokalnego pliku styles.json (bez QGIS, bez GitHuba).

Wszystkie klucze poza Z_ORDER i kluczami „wielkimi literami” to kody klas, np. "BUBD_A":
    "attr"     – nazwa atrybutu, wg którego wybierana jest reguła ("klasaDrogi")
    "default"  – styl domyślny klasy
    "rules"    – {wartość_atrybutu: styl}; styl z reguły UZUPEŁNIA/nadpisuje „default”
    "z"                – dodatkowa kolejność rysowania wewnątrz kategorii (liczba, domyślnie 0)
    "min_denominator"  – warstwa widoczna dopiero od skali 1:N (N = 1000 -> tylko przy dużych przybliżeniach)
    "max_denominator"  – warstwa znika, gdy skala jest drobniejsza niż 1:N (np. 40000)
    "label"            – {"attr": "nazwa", "size": 9, "color": "#000", "bold": false,
                          "max_denominator": 25000}
Pola stylu: fill, outline, width_mm, dash, stipple, double, decoration, dec_spacing,
            shape, color, size_mm, hide  (patrz renderer.py). "hide": true – obiektów z tą regułą nie rysujemy.
Klucze globalne: Z_ORDER (kategorie od spodu), CATEGORY_COLORS, CATEGORY_NAMES, NO_FILL_CATEGORIES, SYMBOLS.

SYMBOLS – własne znaki punktowe rysowane z prymitywów; użycie: "shape": "nazwa_symbolu" w regule punktu.
    "nazwa": [ {"type": "polygon", "pts": [[x, y], ...], "holes": [[[x, y], ...]], "fill": "$color", "outline": "black", "width": 1},
               {"type": "line",    "pts": [[x, y], ...], "color": "black", "width": 2},
               {"type": "circle",  "c": [x, y], "r": 0.5, "fill": "", "outline": "black", "width": 1} ]
    Grubość: "width" w pikselach albo "width_u" w jednostkach znaku (skaluje się razem ze znakiem; min. 1 px).
    Układ współrzędnych symbolu: (0, 0) = punkt obiektu, 1 = połowa rozmiaru znaku (size_mm), oś y skierowana W GÓRĘ.
    "$color" = kolor reguły ("color") albo kolor wybrany w panelu warstw; "" = brak wypełnienia / obrysu.
Brakujące klucze mają rozsądne wartości domyślne – stary styles.json działa bez zmian.
"""
import json

DEFAULT_CATEGORY_COLORS = {
    'BU': '#e68a8a', 'PT': '#d9f0d3', 'SW': '#33aaff', 'SK': '#555555', 'SU': '#d95f02',
    'TC': '#238b45', 'KU': '#df65b0', 'AD': '#7b3294', 'OI': '#e7298a', 'RT': '#a6761d',
}
DEFAULT_CATEGORY_NAMES = {
    'PT': 'Pokrycie terenu', 'BU': 'Budynki, budowle, urządzenia', 'SK': 'Sieć komunikacyjna',
    'SW': 'Sieć wodna', 'SU': 'Sieć uzbrojenia terenu', 'TC': 'Tereny chronione',
    'AD': 'Jednostki podziału terytorialnego', 'KU': 'Kompleksy użytkowania terenu',
    'OI': 'Inne obiekty', 'RT': 'Rzeźba terenu',
}
DEFAULT_NO_FILL = ('AD', 'TC', 'KU')
FALLBACK_COLOR = '#888888'


class StyleBook:
    def __init__(self, data=None):
        self.data = data or {}
        self.error = None
        self.overlaid = []                    # klasy nadpisane z pliku overlay
        self.z_order = list(self.data.get('Z_ORDER', []))
        self.category_colors = {**DEFAULT_CATEGORY_COLORS, **self.data.get('CATEGORY_COLORS', {})}
        self.category_names = {**DEFAULT_CATEGORY_NAMES, **self.data.get('CATEGORY_NAMES', {})}
        self.no_fill = tuple(self.data.get('NO_FILL_CATEGORIES', DEFAULT_NO_FILL))
        self.symbols = self.data.get('SYMBOLS') if isinstance(self.data.get('SYMBOLS'), dict) else {}
        self._rules = {}

    @staticmethod
    def _read(path):
        try:
            with open(path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError('oczekiwano obiektu JSON')
            return data, None
        except (OSError, ValueError) as e:
            return None, f'{path}: {e}'

    @classmethod
    def load(cls, path, overlay=None):
        """Wczytuje styles.json; przy błędzie zwraca pusty zestaw z uzupełnionym polem `error`.

        overlay – opcjonalny plik w tym samym formacie (np. symbols_gugik.json z import_gugik_symbols.py):
        jego SYMBOLS są DODAWANE do bazowych, a wpisy klas zastępują wpisy z pliku bazowego.
        Pozostałe klasy i ustawienia globalne zostają z pliku bazowego."""
        data, err = cls._read(path)
        errors = [err] if err else []
        data = data or {}
        overlaid = []
        if overlay:
            extra, err = cls._read(overlay)
            if err:
                errors.append(err)
            else:
                symbols = {**(data.get('SYMBOLS') or {}), **(extra.get('SYMBOLS') or {})}
                for key, val in extra.items():
                    if key != 'SYMBOLS' and not key.startswith('_'):
                        data[key] = val
                        overlaid.append(key)
                data['SYMBOLS'] = symbols
        book = cls(data)
        book.error = '\n'.join(errors) or None
        book.overlaid = sorted(overlaid)
        return book

    # ---- kolejność ----------------------------------------------------------
    def category_rank(self, cat):
        return self.z_order.index(cat) if cat in self.z_order else -1

    def layer_z(self, code):
        e = self.data.get(code)
        return e.get('z', 0) if isinstance(e, dict) else 0

    def category_name(self, cat):
        return self.category_names.get(cat, cat)

    def base_color(self, cat):
        return self.category_colors.get(cat, FALLBACK_COLOR)

    # ---- widoczność zależna od skali ---------------------------------------
    def in_scale(self, code, denominator):
        e = self.data.get(code)
        if not isinstance(e, dict):
            return True
        lo, hi = e.get('min_denominator'), e.get('max_denominator')
        if lo is not None and denominator < lo:
            return False
        if hi is not None and denominator > hi:
            return False
        return True

    # ---- reguła stylu -------------------------------------------------------
    def _generic(self, cat, kind):
        col = self.base_color(cat)
        if kind == 'polygon':
            if cat in self.no_fill:                         # granice, tereny chronione, kompleksy: sam obrys
                return {'fill': '', 'outline': col}
            return {'fill': col, 'outline': '#555555'}
        if kind == 'line':
            return {'outline': col, 'width_mm': 0.4}
        return {'color': col, 'shape': 'circle', 'size_mm': 1.6}

    def rule(self, code, attrs, category, kind):
        """Styl obiektu: default + reguła dla wartości atrybutu (wynik w pamięci podręcznej)."""
        entry = self.data.get(code)
        entry = entry if isinstance(entry, dict) else None
        ak = entry.get('attr') if entry else None
        val = attrs.get(ak, '') if ak else ''
        key = (code, val)
        r = self._rules.get(key)
        if r is None:
            if entry is None:
                r = self._generic(category, kind)
            else:
                r = dict(entry.get('default', {}))
                matched = entry.get('rules', {}).get(val)
                if matched is not None:
                    r.pop('hide', None)                  # „hide” z domyślnego stylu nie może ukryć obiektu z własną regułą
                    r.update(matched)
            if kind == 'polygon' and category in self.no_fill and 'fill' not in r:
                r['fill'] = ''
            if r.get('dash'):
                r['dash'] = tuple(int(d) for d in r['dash'])
            else:
                r.pop('dash', None)
            self._rules[key] = r
        return r

    def explain(self, code, attrs, category, kind):
        """Skąd pochodzi styl obiektu: {'source', 'how', 'rule', 'draws'} – do diagnostyki („dlaczego kropka?”)."""
        entry = self.data.get(code)
        entry = entry if isinstance(entry, dict) else None
        if entry is None:
            source, how = 'ogólny styl kategorii (klasa nie ma wpisu w stylach)', 'brak wpisu klasy'
        else:
            source = 'GUGiK (symbols_gugik.json)' if code in self.overlaid else 'styles.json'
            ak = entry.get('attr')
            val = attrs.get(ak) if ak else None
            if ak and val in entry.get('rules', {}):
                how = f'reguła {ak}={val!r}'
            elif ak:
                how = f'styl domyślny: wartość {ak}={val!r} nie ma własnej reguły'
            else:
                how = 'jeden styl dla całej klasy'
        rule = self.rule(code, attrs, category, kind)
        shape = rule.get('shape', 'circle')
        if rule.get('hide'):
            draws = 'UKRYTY (hide)'
        elif kind != 'point':
            draws = 'linia/wielokąt wg stylu'
        elif shape in self.symbols:
            draws = f'znak „{shape}” z SYMBOLS'
        else:
            draws = f'kształt wbudowany „{shape}”' + (' (zwykła kropka)' if shape == 'circle' else '')
        return {'source': source, 'how': how, 'rule': rule, 'draws': draws}

    def preview_color(self, code, category, kind):
        """Kolor pokazywany na przycisku warstwy w panelu."""
        r = self.rule(code, {}, category, kind)
        if kind == 'polygon':
            cands = (r.get('fill'), r.get('outline'))
        elif kind == 'line':
            cands = (r.get('outline'), r.get('fill'))
        else:
            cands = (r.get('color'),)
        for c in cands:
            if c:
                return c
        return self.base_color(category)

    def label_spec(self, code):
        e = self.data.get(code)
        lab = e.get('label') if isinstance(e, dict) else None
        if not isinstance(lab, dict) or not lab.get('attr'):
            return None
        spec = {'size': 9, 'color': '#000000', 'bold': False}
        spec.update(lab)
        return spec


_HINT_IGNORED = {'Klasa', 'lokalnyId', 'przestrzenNazw', 'wersjaId', 'poczatekWersjiObiektu', 'koniecWersjiObiektu',
                 'startObiekt', 'koniecObiekt', 'idIIP', 'nazwa', 'x_kod'}


def attribute_hints(feats, max_attrs=4, max_values=6):
    """Atrybuty o niewielu wartościach (nadają się na reguły stylu): [(nazwa, [(wartość, liczba), ...])]."""
    counts = {}
    for f in feats:
        for k, v in f.attrs.items():
            counts.setdefault(k, {})
            counts[k][v] = counts[k].get(v, 0) + 1
    hints = []
    for k in sorted(counts):
        c = counts[k]
        if k in _HINT_IGNORED or k.lower().endswith('id') or not 2 <= len(c) <= 12 or any(len(v) > 40 for v in c):
            continue
        hints.append((k, sorted(c.items(), key=lambda kv: -kv[1])[:max_values]))
    return hints[:max_attrs]


def describe_point_styles(grid, layers, styles, dpi=96.0, max_values=12):
    """Raport tekstowy: dla każdej klasy punktowej – skąd styl i jakie wartości atrybutu dostają jaki znak."""
    lines = []
    point_layers = sorted(c for c, l in layers.items() if l.kind == 'point')
    if not point_layers:
        return ['W wczytanych danych nie ma klas punktowych (…_P).']
    for code in point_layers:
        feats = [f for f in grid.features.values() if f.layer == code]
        entry = styles.data.get(code)
        entry = entry if isinstance(entry, dict) else None
        ak = entry.get('attr') if entry else None
        info = styles.explain(code, feats[0].attrs, feats[0].category, 'point')
        lines.append(f'{code}  ({len(feats)} obiektów)  styl: {info["source"]}' + (f'; atrybut reguł: {ak}' if ak else ''))
        groups = {}
        for f in feats:
            groups.setdefault(f.attrs.get(ak) if ak else None, []).append(f)
        for val, fl in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:max_values]:
            e = styles.explain(code, fl[0].attrs, fl[0].category, 'point')
            size = e['rule'].get('size_mm', 1.6)
            label = f'{ak}={val!r}' if ak else '(wszystkie)'
            lines.append(f'    {label:<34} x{len(fl):<5} -> {e["draws"]}, {size:g} mm = {size * dpi / 25.4:.0f} px   [{e["how"]}]')
        if len(groups) > max_values:
            lines.append(f'    … oraz {len(groups) - max_values} innych wartości')
        if not ak:                                              # klasa bez reguł po atrybucie – pokaż, po czym można je zrobić
            for name, vals in attribute_hints(feats):
                lines.append(f'    atrybut {name}: ' + ', '.join(f'{v!r} x{n}' for v, n in vals))
    return lines
