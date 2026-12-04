# -*- coding: utf-8 -*-
"""
BDOT10k GIS Viewer – lokalna przeglądarka danych BDOT10k (GML/XML, folder lub ZIP).

Działa w pełni lokalnie: tylko biblioteka standardowa Pythona (tkinter), styl z pliku styles.json.

Uruchomienie:
    python main_interface.py                                  okno programu
    python main_interface.py DANE [--miejscowosc N --promien M]   od razu wczytaj obszar
    python main_interface.py DANE --lista                     klasy i miejscowości (bez okna)
    python main_interface.py DANE --miejscowosc N --svg mapa.svg --skala 5000   eksport bez okna

Znaki GUGiK (opcjonalnie): jeśli obok programu leży symbols_gugik.json (wygenerowany przez
import_gugik_symbols.py z lokalnej kopii repozytorium), klasy punktowe dostają oficjalne znaki; pole
„Znaki GUGiK” na pasku narzędzi przełącza je z powrotem na styl z styles.json.

Narzędzia: Przesuń (lub środkowy przycisk myszy), Powiększ (ramka / klik; prawy = oddal),
Identyfikuj, Odległość, Powierzchnia. Kółko myszy – zoom pod kursorem. Klawisze (na mapie):
+ / − zoom, Home cała mapa, Alt+← / Alt+→ historia widoku, Esc czyści zaznaczenie i pomiar.
"""
import argparse
import json
import os
import sys
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

import geometry as geo
import measure
from models import SpatialGrid
from parser import BdotParser
from renderer import MEASURE_COLOR, MapRenderer
from styles import StyleBook, describe_point_styles
from svg_canvas import SvgCanvas
from view import View

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STYLES_PATH = os.path.join(SCRIPT_DIR, 'styles.json')
SETTINGS_PATH = os.path.join(SCRIPT_DIR, 'ustawienia.json')
GUGIK_PATH = os.path.join(SCRIPT_DIR, 'symbols_gugik.json')
DEFAULT_RADIUS = 1500
BACKGROUND = '#f5f5f5'
TOOLS = (('pan', 'Przesuń'), ('zoom', 'Powiększ'), ('identify', 'Identyfikuj'),
         ('length', 'Odległość'), ('area', 'Powierzchnia'))
CURSORS = {'pan': 'fleur', 'zoom': 'tcross', 'identify': 'question_arrow', 'length': 'crosshair', 'area': 'crosshair'}


# ===========================================================================
# Ustawienia użytkownika (ostatnio użyty folder, miejscowość…) – lokalny JSON
# ===========================================================================
def load_settings():
    try:
        with open(SETTINGS_PATH, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        with open(SETTINGS_PATH, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass                                   # katalog tylko do odczytu – ustawienia są opcjonalne


# ===========================================================================
# Okna pomocnicze
# ===========================================================================
class ProgressWindow(tk.Toplevel):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.label = tk.Label(self, text='', width=48, anchor='w', padx=12, pady=8)
        self.label.pack()
        self.bar = ttk.Progressbar(self, length=360, mode='determinate', maximum=100)
        self.bar.pack(padx=12, pady=(0, 12))
        self.update_idletasks()

    def set(self, text, fraction):
        self.label.config(text=text)
        self.bar['value'] = max(0.0, min(1.0, fraction)) * 100
        self.update()


class AreaDialog(tk.Toplevel):
    """Wybór obszaru: miejscowość + promień albo cały zbiór. Wynik w self.result (None = anulowano)."""

    def __init__(self, parent, places, last_name='', radius=DEFAULT_RADIUS):
        super().__init__(parent)
        self.title('Wybór obszaru')
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self.places = places
        self.display = [f'{n} ({k})' if k else n for n, k, _, _ in places]
        start = next((d for d, p in zip(self.display, places) if p[0] == last_name), '')

        tk.Label(self, text='Miejscowość (wpisz fragment, aby przefiltrować):', anchor='w').pack(fill=tk.X, padx=12, pady=(12, 2))
        self.v_place = tk.StringVar(value=start)
        self.combo = ttk.Combobox(self, textvariable=self.v_place, values=self.display, width=44)
        self.combo.pack(padx=12)
        self.combo.bind('<KeyRelease>', self._filter)

        row = tk.Frame(self)
        row.pack(fill=tk.X, padx=12, pady=8)
        tk.Label(row, text='Promień [m]:').pack(side=tk.LEFT)
        self.v_radius = tk.StringVar(value=str(int(radius)))
        tk.Spinbox(row, from_=100, to=50000, increment=100, textvariable=self.v_radius, width=8).pack(side=tk.LEFT, padx=6)

        self.v_whole = tk.BooleanVar(value=not places)
        tk.Checkbutton(self, text='Cały obszar danych (przy dużych danych może być wolno)',
                       variable=self.v_whole, command=self._toggle).pack(anchor='w', padx=12)
        if not places:
            tk.Label(self, text='Brak OT_ADMS_P – nie ma listy miejscowości.', fg='#a00000').pack(anchor='w', padx=12)

        btns = tk.Frame(self)
        btns.pack(fill=tk.X, padx=12, pady=12)
        ttk.Button(btns, text='Wczytaj', command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(btns, text='Anuluj', command=self.destroy).pack(side=tk.RIGHT, padx=6)
        self.bind('<Return>', lambda e: self._ok())
        self.bind('<Escape>', lambda e: self.destroy())
        self._toggle()
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass                                   # brak „grab” nie jest krytyczny – okno i tak jest modalne dzięki wait_window
        self.combo.focus_set()

    def _toggle(self):
        self.combo.config(state='disabled' if self.v_whole.get() else 'normal')

    def _filter(self, _event=None):
        txt = self.v_place.get().casefold()
        vals = [d for d in self.display if txt in d.casefold()]
        self.combo['values'] = vals or self.display

    def _ok(self):
        try:
            radius = max(50.0, float(self.v_radius.get().replace(',', '.')))
        except ValueError:
            messagebox.showwarning('Promień', 'Podaj promień w metrach (liczba).', parent=self)
            return
        if self.v_whole.get():
            self.result = {'whole': True, 'name': '', 'radius': radius}
            self.destroy()
            return
        txt = self.v_place.get().strip()
        exact = [p for d, p in zip(self.display, self.places) if d == txt]
        hits = exact or [p for d, p in zip(self.display, self.places) if txt.casefold() in d.casefold()]
        if len(hits) != 1:
            messagebox.showwarning('Miejscowość', 'Wybierz dokładnie jedną miejscowość z listy.', parent=self)
            return
        name, kind, x, y = hits[0]
        self.result = {'whole': False, 'name': name, 'kind': kind, 'x': x, 'y': y, 'radius': radius}
        self.destroy()


# ===========================================================================
# Główne okno
# ===========================================================================
class BDOTViewer(tk.Tk):
    def __init__(self, source=None, place=None, radius=None, whole=False, axis='auto'):
        super().__init__()
        self.title('BDOT10k GIS Viewer')
        self.geometry('1400x860')
        self.settings = load_settings()
        self.has_gugik = os.path.isfile(GUGIK_PATH)
        self.v_gugik = tk.BooleanVar(value=bool(self.settings.get('gugik', True)))
        self.styles = self._load_styles()

        self.view = View()
        self.grid_index = SpatialGrid()
        self.layers = {}
        self.layer_vars = {}
        self.source = None                       # {'path', 'choice'} – do ponownego wczytania
        self.selected = None
        self.hits = []
        self.measure_pts = []
        self.measure_done = False
        self.tool = 'pan'
        self._press = None
        self._last = (0, 0)
        self._dragged = False
        self._middle = False
        self._rubber = None
        self._draw_job = None
        self._last_zoom_t = 0.0
        self._bulk = False
        self._fit_pending = None

        self.v_axis = tk.StringVar(value=axis)
        self._build_ui()
        self.renderer = MapRenderer(self.canvas, self.styles)
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        if source:
            self.after(250, lambda: self.open_source(source, place=place, radius=radius, whole=whole))

    def _load_styles(self):
        overlay = GUGIK_PATH if self.has_gugik and self.v_gugik.get() else None
        styles = StyleBook.load(STYLES_PATH, overlay)
        if styles.error:
            messagebox.showwarning('Style', f'Nie można wczytać części stylu – użyję domyślnych wartości.\n{styles.error}')
        return styles

    def on_gugik_toggled(self):
        self.styles = self._load_styles()
        self.renderer.styles = self.styles
        if len(self.grid_index):
            self.build_layers_ui()
        self.settings['gugik'] = bool(self.v_gugik.get())
        save_settings(self.settings)
        self.schedule_draw()

    # ------------------------------------------------------------------
    # Budowa interfejsu
    # ------------------------------------------------------------------
    def _build_ui(self):
        bar = '#dddddd'
        tb = tk.Frame(self, bg=bar)
        tb.pack(side=tk.TOP, fill=tk.X)

        def button(text, cmd):
            b = tk.Button(tb, text=text, command=cmd)
            b.pack(side=tk.LEFT, padx=2, pady=4)
            return b

        button('Wczytaj folder…', self.load_dir)
        button('Wczytaj ZIP…', self.load_zip)
        button('Zmień obszar…', self.change_area)
        tk.Frame(tb, width=10, bg=bar).pack(side=tk.LEFT)
        self.v_tool = tk.StringVar(value='pan')
        for key, label in TOOLS:
            tk.Radiobutton(tb, text=label, value=key, variable=self.v_tool, indicatoron=False, padx=8, pady=3,
                           command=self.on_tool_changed, bg=bar, selectcolor='#b8d4f0').pack(side=tk.LEFT, padx=1)
        tk.Frame(tb, width=10, bg=bar).pack(side=tk.LEFT)
        self.btn_back = button('◀', self.view_back)
        self.btn_fwd = button('▶', self.view_forward)
        button('Cała mapa', self.fit_all)
        tk.Label(tb, text='Skala 1:', bg=bar).pack(side=tk.LEFT, padx=(10, 0))
        self.v_scale = tk.StringVar()
        entry = tk.Entry(tb, textvariable=self.v_scale, width=9)
        entry.pack(side=tk.LEFT)
        entry.bind('<Return>', self.on_scale_entered)
        self.v_labels = tk.BooleanVar(value=True)
        tk.Checkbutton(tb, text='Etykiety', variable=self.v_labels, command=self.schedule_draw, bg=bar).pack(side=tk.LEFT, padx=8)
        if self.has_gugik:
            tk.Checkbutton(tb, text='Znaki GUGiK', variable=self.v_gugik, command=self.on_gugik_toggled,
                           bg=bar).pack(side=tk.LEFT, padx=(0, 8))
        tk.Label(tb, text='Osie:', bg=bar).pack(side=tk.LEFT)
        cb = ttk.Combobox(tb, values=('auto', 'xy', 'yx'), textvariable=self.v_axis, width=5, state='readonly')
        cb.pack(side=tk.LEFT, padx=(2, 8))
        cb.bind('<<ComboboxSelected>>', self.on_axis_changed)
        button('Eksport SVG…', self.export_svg)

        status = tk.Frame(self, bd=1, relief=tk.SUNKEN)
        status.pack(side=tk.BOTTOM, fill=tk.X)
        self.v_info = tk.StringVar(value='Gotowy. Wczytaj dane (folder GML/XML albo ZIP).')
        self.v_coord = tk.StringVar()
        tk.Label(status, textvariable=self.v_info, anchor='w').pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(status, textvariable=self.v_coord, anchor='e').pack(side=tk.RIGHT)

        body = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        # --- lewy panel: warstwy
        left = tk.Frame(body, width=290, bg='white', bd=1, relief=tk.SUNKEN)
        left.pack_propagate(False)
        body.add(left, weight=0)
        tk.Label(left, text='Warstwy (prawy przycisk = przybliż)', bg='white', fg='#555555').pack(fill=tk.X, pady=(4, 0))
        self.layer_canvas = tk.Canvas(left, bg='white', highlightthickness=0)
        sb = ttk.Scrollbar(left, orient='vertical', command=self.layer_canvas.yview)
        self.layer_frame = tk.Frame(self.layer_canvas, bg='white')
        self.layer_frame.bind('<Configure>', lambda e: self.layer_canvas.configure(scrollregion=self.layer_canvas.bbox('all')))
        self.layer_canvas.create_window((0, 0), window=self.layer_frame, anchor='nw')
        self.layer_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.layer_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.layer_canvas.bind('<MouseWheel>', lambda e: self.layer_canvas.yview_scroll(-1 if e.delta > 0 else 1, 'units'))

        # --- środek: mapa
        mid = tk.Frame(body)
        body.add(mid, weight=1)
        self.canvas = tk.Canvas(mid, bg=BACKGROUND, highlightthickness=0, cursor=CURSORS['pan'])
        self.canvas.pack(fill=tk.BOTH, expand=True)
        c = self.canvas
        c.bind('<Configure>', self.on_resize)
        c.bind('<Enter>', lambda e: c.focus_set())
        c.bind('<ButtonPress-1>', lambda e: self.on_press(e, False))
        c.bind('<B1-Motion>', self.on_drag)
        c.bind('<ButtonRelease-1>', self.on_release)
        c.bind('<Double-Button-1>', self.on_double)
        c.bind('<ButtonPress-2>', lambda e: self.on_press(e, True))
        c.bind('<B2-Motion>', self.on_drag)
        c.bind('<ButtonRelease-2>', self.on_release)
        c.bind('<ButtonPress-3>', self.on_right)
        c.bind('<Motion>', self.on_motion)
        c.bind('<MouseWheel>', self.on_wheel)
        c.bind('<Button-4>', self.on_wheel)              # Linux
        c.bind('<Button-5>', self.on_wheel)
        for k in ('<plus>', '<KP_Add>', '<equal>'):
            c.bind(k, lambda e: self.zoom_center(1.5))
        for k in ('<minus>', '<KP_Subtract>'):
            c.bind(k, lambda e: self.zoom_center(1 / 1.5))
        c.bind('<Home>', lambda e: self.fit_all())
        c.bind('<Escape>', lambda e: self.clear_overlays())
        c.bind('<BackSpace>', lambda e: self.undo_measure_point())
        c.bind('<Alt-Left>', lambda e: self.view_back())
        c.bind('<Alt-Right>', lambda e: self.view_forward())

        # --- prawy panel: identyfikacja i pomiar
        right = tk.Frame(body, width=330, bg='white', bd=1, relief=tk.SUNKEN)
        right.pack_propagate(False)
        body.add(right, weight=0)
        tk.Label(right, text='Identyfikacja', font=('Arial', 11, 'bold'), bg='white').pack(pady=(6, 2))
        self.lb_hits = tk.Listbox(right, height=6, exportselection=False)
        self.lb_hits.pack(fill=tk.X, padx=6)
        self.lb_hits.bind('<<ListboxSelect>>', self.on_hit_selected)
        self.lb_hits.bind('<Double-Button-1>', self.zoom_to_selected)
        frame = tk.Frame(right, bg='white')
        frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.tree = ttk.Treeview(frame, columns=('k', 'v'), show='headings')
        self.tree.heading('k', text='Atrybut')
        self.tree.heading('v', text='Wartość')
        self.tree.column('k', width=120, anchor='w')
        self.tree.column('v', width=170, anchor='w')
        tsb = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        tsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(right, text='Pomiar', font=('Arial', 11, 'bold'), bg='white').pack()
        self.v_measure = tk.StringVar(value='Wybierz narzędzie „Odległość” lub „Powierzchnia”.')
        tk.Label(right, textvariable=self.v_measure, bg='white', wraplength=310, justify='left').pack(fill=tk.X, padx=6, pady=(0, 8))

    # ------------------------------------------------------------------
    # Wczytywanie danych
    # ------------------------------------------------------------------
    def load_dir(self):
        path = filedialog.askdirectory(title='Folder z plikami GML/XML BDOT10k',
                                       initialdir=self.settings.get('last_dir') or None)
        if path:
            self.open_source(path)

    def load_zip(self):
        path = filedialog.askopenfilename(title='Archiwum ZIP z danymi BDOT10k', filetypes=[('Archiwa ZIP', '*.zip')],
                                          initialdir=self.settings.get('last_dir') or None)
        if path:
            self.open_source(path)

    def change_area(self):
        if self.source:
            self.open_source(self.source['path'])
        else:
            self.load_dir()

    def on_axis_changed(self, _event=None):
        if self.source:
            self.open_source(self.source['path'], choice=self.source['choice'])

    def open_source(self, path, place=None, radius=None, whole=False, choice=None):
        """Skanuje źródło, pyta o obszar (chyba że podano) i wczytuje dane do siatki."""
        prog = ProgressWindow(self, 'Wczytywanie danych…')
        try:
            prog.set('Przeglądanie plików…', 0.0)
            parser = BdotParser(path, axis_order=self.v_axis.get())
            if not parser.sources:
                raise ValueError('Nie znaleziono plików OT_*.xml / *.gml BDOT10k w podanej lokalizacji.')
            prog.set('Odczyt listy miejscowości…', 0.05)
            places = parser.places()
        except Exception as e:                      # noqa: BLE001 – pokazujemy użytkownikowi każdy błąd odczytu
            prog.destroy()
            messagebox.showerror('Błąd', str(e))
            return
        prog.destroy()

        if choice is not None and not choice['whole']:
            # Ponowne wczytanie (np. po zmianie osi): współrzędne miejscowości mogły się zmienić – szukamy jej na nowo.
            hit = (next((p for p in places if (p[0], p[1]) == (choice['name'], choice.get('kind', ''))), None)
                   or next((p for p in places if p[0] == choice['name']), None))
            choice = {**choice, 'x': hit[2], 'y': hit[3]} if hit else None
        if choice is None:
            choice = self._resolve_area(places, place, radius, whole)
            if choice is None:
                return

        bbox = None
        if not choice['whole']:
            r = choice['radius']
            bbox = (choice['x'] - r, choice['y'] - r, choice['x'] + r, choice['y'] + r)
        grid, layers = SpatialGrid(), {}
        prog = ProgressWindow(self, 'Wczytywanie danych…')
        try:
            count = parser.load(grid, layers, bbox, progress=prog.set)
        except Exception as e:                      # noqa: BLE001
            prog.destroy()
            messagebox.showerror('Błąd wczytywania', str(e))
            return
        prog.destroy()
        if count == 0:
            messagebox.showwarning('Brak obiektów', 'W wybranym obszarze nie ma żadnych obiektów.')
            return

        self.grid_index, self.layers = grid, layers
        self.source = {'path': path, 'choice': choice}
        self.selected, self.hits = None, []
        self.measure_pts, self.measure_done = [], False
        self.view.clear_history()
        self.build_layers_ui()
        self.clear_identify()
        self._fit_pending = bbox if bbox else grid.global_bbox()
        self.draw()
        st = parser.stats
        self.v_info.set(f'Wczytano {count} obiektów ({choice["name"] or "cały obszar"}); '
                        f'pominięto historycznych: {st["historical_skipped"]}, poza obszarem: {st["outside_skipped"]}.')
        self.settings.update(last_dir=os.path.dirname(path) if os.path.isfile(path) else path,
                             place=choice['name'] or self.settings.get('place', ''), radius=choice['radius'],
                             axis=self.v_axis.get())
        save_settings(self.settings)
        if parser.errors:
            messagebox.showwarning('Uszkodzone pliki', 'Pominięto pliki, których nie udało się odczytać:\n\n' +
                                   '\n'.join(parser.errors[:10]))

    def _resolve_area(self, places, place, radius, whole):
        """Obszar z argumentów (tryb nieinteraktywny) albo z okna dialogowego."""
        r = float(radius or self.settings.get('radius') or DEFAULT_RADIUS)
        if whole:
            return {'whole': True, 'name': '', 'radius': r}
        if place:
            hit = next((p for p in places if p[0] == place), None)
            if hit is None:
                messagebox.showwarning('Miejscowość', f'Nie znaleziono miejscowości „{place}”.')
                return None
            return {'whole': False, 'name': hit[0], 'kind': hit[1], 'x': hit[2], 'y': hit[3], 'radius': r}
        dlg = AreaDialog(self, places, self.settings.get('place', ''), r)
        self.wait_window(dlg)
        return dlg.result

    # ------------------------------------------------------------------
    # Panel warstw
    # ------------------------------------------------------------------
    def build_layers_ui(self):
        for w in self.layer_frame.winfo_children():
            w.destroy()
        self.layer_vars = {}
        groups = {}
        for layer in reversed(self.renderer.layer_order(self.layers)):       # górne warstwy na górze listy
            groups.setdefault(layer.category, []).append(layer)
        for cat, lays in groups.items():
            box = tk.LabelFrame(self.layer_frame, text=f'{cat} – {self.styles.category_name(cat)}', bg='white')
            box.pack(fill=tk.X, padx=4, pady=3)
            v_all = tk.BooleanVar(value=all(l.visible for l in lays))
            tk.Checkbutton(box, text='wszystkie', variable=v_all, bg='white', anchor='w',
                           command=lambda ls=lays, v=v_all: self._toggle_group(ls, v)).pack(fill=tk.X)
            for layer in lays:
                self._layer_row(box, layer)

    def _layer_row(self, parent, layer):
        row = tk.Frame(parent, bg='white')
        row.pack(fill=tk.X)
        vis = tk.BooleanVar(value=layer.visible)
        wid = tk.IntVar(value=layer.width)
        self.layer_vars[layer.code] = vis
        vis.trace_add('write', lambda *a, l=layer, v=vis: self._on_visible(l, v))
        wid.trace_add('write', lambda *a, l=layer, v=wid: self._on_width(l, v))
        cb = tk.Checkbutton(row, text=f'{layer.code}  ({layer.count})', variable=vis, bg='white', anchor='w')
        cb.pack(side=tk.LEFT)
        color = layer.user_color or self.styles.preview_color(layer.code, layer.category, layer.kind)
        btn = tk.Button(row, bg=color, width=2, relief=tk.FLAT)
        btn.config(command=lambda l=layer, b=btn: self.change_color(l, b))
        btn.pack(side=tk.RIGHT, padx=2)
        tk.Spinbox(row, from_=1, to=10, textvariable=wid, width=2).pack(side=tk.RIGHT, padx=2)
        for w in (row, cb):
            w.bind('<Button-3>', lambda e, l=layer: self.zoom_to_layer(l))

    def _on_visible(self, layer, var):
        try:
            layer.visible = bool(var.get())
        except tk.TclError:
            return
        if not self._bulk:
            self.schedule_draw()

    def _on_width(self, layer, var):
        try:
            layer.width = max(1, min(10, int(var.get())))
        except (tk.TclError, ValueError):
            return
        self.schedule_draw()

    def _toggle_group(self, layers, var):
        self._bulk = True
        for l in layers:
            self.layer_vars[l.code].set(var.get())
        self._bulk = False
        self.schedule_draw()

    def change_color(self, layer, btn):
        color = colorchooser.askcolor(color=layer.user_color or btn.cget('bg'))[1]
        if color:
            layer.user_color = color
            btn.config(bg=color)
            self.schedule_draw()

    def zoom_to_layer(self, layer):
        if layer.bbox:
            self.view.remember()
            self.view.fit(layer.bbox)
            self.draw()

    # ------------------------------------------------------------------
    # Rysowanie
    # ------------------------------------------------------------------
    def on_resize(self, event):
        self.view.resize(event.width, event.height, self.canvas.winfo_fpixels('1i'))
        self.schedule_draw(120)

    def schedule_draw(self, delay=15):
        if self._draw_job is None:
            self._draw_job = self.after(delay, self.draw)

    def draw(self):
        self._draw_job = None
        self.update_idletasks()
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w < 20 or h < 20:
            return
        self.view.resize(w, h, self.canvas.winfo_fpixels('1i'))
        if self._fit_pending is not None:
            self.view.fit(self._fit_pending)
            self._fit_pending = None
        t0 = time.time()
        self.renderer.render(self.grid_index, self.layers, self.view, self.v_labels.get())
        self._draw_overlays()
        dt = time.time() - t0
        if len(self.grid_index):
            hidden = f', ukryte warstwy (skala): {self.renderer.hidden_layers}' if self.renderer.hidden_layers else ''
            self.v_info.set(f'Renderowanie: {dt:.2f} s | obiekty: {self.renderer.drawn_count} '
                            f'(pominięte < 1 px: {self.renderer.skipped_count}){hidden}')
        self.v_scale.set(f'{self.view.denominator():.0f}')
        self.btn_back.config(state=tk.NORMAL if self.view.can_back() else tk.DISABLED)
        self.btn_fwd.config(state=tk.NORMAL if self.view.can_forward() else tk.DISABLED)

    def _draw_overlays(self):
        if self.selected is not None:
            self.renderer.draw_highlight(self.selected, self.view)
        if self.measure_pts:
            self.renderer.draw_measure(self.measure_pts, self.tool == 'area', self.view)
        self.renderer.draw_scale_bar(self.view)

    def redraw_overlays(self):
        self.canvas.delete('overlay')
        self.canvas.delete('rubber')
        self._draw_overlays()

    # ------------------------------------------------------------------
    # Widok
    # ------------------------------------------------------------------
    def fit_all(self):
        if not len(self.grid_index):
            return
        self.view.remember()
        self.view.fit(self.grid_index.global_bbox())
        self.draw()

    def view_back(self):
        if self.view.back():
            self.draw()

    def view_forward(self):
        if self.view.forward():
            self.draw()

    def zoom_center(self, factor):
        self.view.remember()
        self.view.zoom_at(self.view.w / 2.0, self.view.h / 2.0, factor)
        self.draw()

    def on_scale_entered(self, _event=None):
        try:
            n = float(self.v_scale.get().replace(' ', '').replace(',', '.'))
        except ValueError:
            return
        if n >= 1:
            self.view.remember()
            self.view.set_denominator(n)
            self.draw()

    def on_wheel(self, event):
        up = (event.num == 4) if getattr(event, 'num', None) in (4, 5) else getattr(event, 'delta', 0) > 0
        now = time.time()
        if now - self._last_zoom_t > 0.8:
            self.view.remember()
        self._last_zoom_t = now
        self.view.zoom_at(event.x, event.y, 1.4 if up else 1 / 1.4)
        self.schedule_draw(30)
        self.on_motion(event)

    # ------------------------------------------------------------------
    # Mysz i narzędzia
    # ------------------------------------------------------------------
    def on_tool_changed(self):
        self.tool = self.v_tool.get()
        self.canvas.config(cursor=CURSORS.get(self.tool, 'arrow'))
        if self.tool in ('length', 'area'):
            self.measure_pts, self.measure_done = [], False
            self.v_measure.set(measure.HINT)
        self.redraw_overlays()

    def on_press(self, event, middle):
        self._press = (event.x, event.y)
        self._last = (event.x, event.y)
        self._dragged = False
        self._middle = middle
        self._rubber = None

    def on_drag(self, event):
        if self._press is None:
            return
        if not self._dragged and abs(event.x - self._press[0]) + abs(event.y - self._press[1]) > 3:
            self._dragged = True
        if self._middle or self.tool == 'pan':
            self.canvas.move('all', event.x - self._last[0], event.y - self._last[1])
        elif self.tool == 'zoom' and self._dragged:
            self.canvas.delete('rubber')
            self._rubber = self.canvas.create_rectangle(self._press[0], self._press[1], event.x, event.y,
                                                        outline='#0050c0', dash=(4, 2), width=2, tags='rubber')
        self._last = (event.x, event.y)
        self.on_motion(event)

    def on_release(self, event):
        if self._press is None:
            return
        px, py = self._press
        self._press = None
        self.canvas.delete('rubber')
        if self._middle or self.tool == 'pan':
            if self._dragged:
                self.view.remember()
                self.view.pan_pixels(event.x - px, event.y - py)
                self.draw()
            return
        if self.tool == 'zoom':
            if self._dragged and abs(event.x - px) > 6 and abs(event.y - py) > 6:
                x0, y1 = self.view.to_world(min(px, event.x), min(py, event.y))
                x1, y0 = self.view.to_world(max(px, event.x), max(py, event.y))
                self.view.remember()
                self.view.fit((x0, y0, x1, y1), 0.0)
                self.draw()
            elif not self._dragged:
                self.view.remember()
                self.view.zoom_at(event.x, event.y, 2.0)
                self.draw()
            return
        if self._dragged:
            return
        if self.tool == 'identify':
            self.identify_at(event.x, event.y)
        elif self.tool in ('length', 'area'):
            self.add_measure_point(event.x, event.y)

    def on_right(self, event):
        if self.tool == 'zoom':
            self.view.remember()
            self.view.zoom_at(event.x, event.y, 0.5)
            self.draw()
        elif self.tool in ('length', 'area'):
            self.finish_measure()

    def on_double(self, event):
        if self.tool in ('length', 'area'):
            self.finish_measure()

    def on_motion(self, event):
        wx, wy = self.view.to_world(event.x, event.y)
        self.v_coord.set(f'PL-1992  X (północ): {wy:.2f}   Y (wschód): {wx:.2f}   |   1 : {self.view.denominator():.0f}')
        if self.tool in ('length', 'area') and self.measure_pts and not self.measure_done and self._press is None:
            self.canvas.delete('rubber')
            lx, ly = self.view.to_screen(*self.measure_pts[-1])
            self.canvas.create_line(lx, ly, event.x, event.y, fill=MEASURE_COLOR, dash=(3, 3), tags='rubber')
            tmp = self.measure_pts + [(wx, wy)]
            self.v_measure.set(measure.describe(tmp, self.tool))

    # ---- pomiar -----------------------------------------------------------
    def add_measure_point(self, sx, sy):
        if self.measure_done:
            self.measure_pts, self.measure_done = [], False
        p = self.view.to_world(sx, sy)
        if self.measure_pts:
            ox, oy = self.view.to_screen(*self.measure_pts[-1])
            if abs(ox - sx) < 3 and abs(oy - sy) < 3:               # drugi klik dwuklika
                return
        self.measure_pts.append(p)
        self.v_measure.set(measure.describe(self.measure_pts, self.tool))
        self.redraw_overlays()

    def finish_measure(self):
        if len(self.measure_pts) >= 2:
            self.measure_done = True
            self.v_measure.set(measure.describe(self.measure_pts, self.tool, True))
            self.v_info.set(self.v_measure.get())
        self.redraw_overlays()

    def undo_measure_point(self):
        if self.measure_pts and not self.measure_done:
            self.measure_pts.pop()
            self.v_measure.set(measure.describe(self.measure_pts, self.tool))
            self.redraw_overlays()

    def clear_overlays(self):
        self.measure_pts, self.measure_done = [], False
        self.selected = None
        self.lb_hits.selection_clear(0, tk.END)
        self.v_measure.set(measure.HINT if self.tool in ('length', 'area') else '')
        self.redraw_overlays()

    # ---- identyfikacja ----------------------------------------------------
    def identify_at(self, sx, sy):
        if not len(self.grid_index):
            return
        x, y = self.view.to_world(sx, sy)
        tol = 6.0 / self.view.scale
        active = self.renderer.active_layers(self.layers, self.view)
        cands = self.grid_index.query((x - tol, y - tol, x + tol, y + tol), active)
        rank = {l.code: i for i, l in enumerate(self.renderer.layer_order(self.layers))}
        hits = [f for f in cands if f.contains_point(x, y, tol)]
        hits.sort(key=lambda f: -rank[f.layer])                      # najpierw obiekt rysowany na wierzchu
        self.hits = hits
        self.lb_hits.delete(0, tk.END)
        for f in hits:
            self.lb_hits.insert(tk.END, f'{f.layer}  #{f.id}')
        if hits:
            self.lb_hits.selection_set(0)
            self.show_feature(hits[0])
        else:
            self.clear_identify()
            self.redraw_overlays()

    def clear_identify(self):
        self.selected = None
        self.hits = []
        self.lb_hits.delete(0, tk.END)
        for i in self.tree.get_children():
            self.tree.delete(i)

    def on_hit_selected(self, _event=None):
        sel = self.lb_hits.curselection()
        if sel and sel[0] < len(self.hits):
            self.show_feature(self.hits[sel[0]])

    def show_feature(self, f):
        self.selected = f
        for i in self.tree.get_children():
            self.tree.delete(i)
        rows = [('Warstwa', f.layer)] + list(f.attrs.items())
        if f.kind == 'polygon':
            rows += [('[pole]', measure.format_area(f.area())), ('[obwód]', measure.format_length(f.perimeter()))]
        elif f.kind == 'line':
            rows.append(('[długość]', measure.format_length(f.length())))
        else:
            rows.append(('[X, Y]', f'{f.parts[0][1]:.2f}, {f.parts[0][0]:.2f}'))
        why = self.styles.explain(f.layer, f.attrs, f.category, f.kind)
        rows.append(('[styl]', f'{why["draws"]}; {why["source"]}; {why["how"]}'))
        for k, v in rows:
            self.tree.insert('', 'end', values=(k, v))
        self.redraw_overlays()

    def zoom_to_selected(self, _event=None):
        if self.selected is not None:
            self.view.remember()
            self.view.fit(geo.bbox_expand(self.selected.bbox, 25.0))
            self.draw()

    # ------------------------------------------------------------------
    # Eksport
    # ------------------------------------------------------------------
    def export_svg(self):
        if not len(self.grid_index):
            messagebox.showinfo('Eksport', 'Najpierw wczytaj dane.')
            return
        path = filedialog.asksaveasfilename(title='Zapisz mapę jako SVG', defaultextension='.svg',
                                            filetypes=[('SVG', '*.svg')], initialfile='mapa.svg')
        if not path:
            return
        v = self.view
        svg = SvgCanvas(v.w, v.h, v.dpi, BACKGROUND)
        r = MapRenderer(svg, self.styles)
        r.render(self.grid_index, self.layers, v, self.v_labels.get())
        if self.selected is not None:
            r.draw_highlight(self.selected, v)
        if self.measure_pts:
            r.draw_measure(self.measure_pts, self.tool == 'area', v)
        r.draw_scale_bar(v)
        try:
            svg.save(path)
        except OSError as e:
            messagebox.showerror('Eksport', str(e))
            return
        self.v_info.set(f'Zapisano {path}')

    def on_close(self):
        save_settings(self.settings)
        self.destroy()


# ===========================================================================
# Tryb bez okna (CLI)
# ===========================================================================
def emit(lines, path=None):
    """Wypisuje linie na ekran i (opcjonalnie) zapisuje je w pliku UTF-8 – bez problemów z kodowaniem konsoli."""
    text = '\n'.join(lines)
    print(text)
    if path:
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
        print(f'(zapisano także do {path})', file=sys.stderr)


def run_cli(args):
    parser = BdotParser(args.dane, axis_order=args.osie, only_current=not args.wszystkie_wersje)
    if args.lista:
        lines = ['Klasy obiektów: ' + ', '.join(parser.class_codes())]
        lines += [f'  {name:<36} {kind:<24} {x:12.1f} {y:12.1f}' for name, kind, x, y in parser.places()]
        emit(lines, args.wynik)
        return 0
    bbox = None
    if args.miejscowosc and not args.caly_obszar:
        bbox = parser.place_bbox(args.miejscowosc, args.promien)
        if bbox is None:
            print(f'Nie znaleziono miejscowości: {args.miejscowosc}', file=sys.stderr)
            similar = parser.find_places(args.miejscowosc)
            if similar:
                print('Czy chodziło o: ' + ', '.join(f'{n} ({k})' if k else n for n, k, _, _ in similar[:10]), file=sys.stderr)
            else:
                names = [p[0] for p in parser.places()]
                if names:
                    print('Przykładowe miejscowości w tych danych: ' + ', '.join(names[:10]) + (' …' if len(names) > 10 else ''), file=sys.stderr)
                else:
                    print('W tych danych nie ma pliku OT_ADMS_P z miejscowościami – pomiń --miejscowosc.', file=sys.stderr)
            print(f'Pełna lista:  python main_interface.py "{args.dane}" --lista   (nazwy ze spacjami podawaj w cudzysłowie)', file=sys.stderr)
            return 2
    grid, layers = SpatialGrid(), {}
    n = parser.load(grid, layers, bbox, progress=lambda t, f: print(f'  {t}', file=sys.stderr))
    if n == 0:
        print('Brak obiektów w wybranym obszarze.', file=sys.stderr)
        return 2
    overlay = GUGIK_PATH if os.path.isfile(GUGIK_PATH) and not args.bez_znakow_gugik else None
    styles = StyleBook.load(STYLES_PATH, overlay)
    if args.diagnostyka:
        lines = [f'styles.json:        {"OK" if not styles.error else "BŁĄD: " + styles.error}',
                 f'symbols_gugik.json: {"jest (" + str(len(styles.overlaid)) + " klas, " + str(len(styles.symbols)) + " znaków)" if overlay else "BRAK obok programu: " + GUGIK_PATH}',
                 '']
        emit(lines + describe_point_styles(grid, layers, styles), args.wynik)
        return 0
    if not args.svg:
        return 0
    w, h = (int(s) for s in args.rozmiar.lower().split('x'))
    view = View(w, h, 96.0)
    view.fit(bbox if bbox else grid.global_bbox())
    if args.skala:
        view.set_denominator(args.skala)
    svg = SvgCanvas(w, h, view.dpi, BACKGROUND)
    r = MapRenderer(svg, styles)
    r.render(grid, layers, view, True)
    r.draw_scale_bar(view)
    svg.save(args.svg)
    print(f'Zapisano {args.svg} ({n} obiektów, skala 1:{view.denominator():.0f}, '
          f'narysowano {r.drawn_count}, pominięto < 1 px: {r.skipped_count})')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description='BDOT10k GIS Viewer – lokalna przeglądarka danych BDOT10k.')
    ap.add_argument('dane', nargs='?', help='folder z plikami GML/XML albo archiwum ZIP')
    ap.add_argument('--miejscowosc', help='nazwa miejscowości (OT_ADMS_P) – wczytaj tylko jej okolice')
    ap.add_argument('--promien', type=float, default=DEFAULT_RADIUS, help='promień obszaru w metrach (domyślnie 1500)')
    ap.add_argument('--caly-obszar', action='store_true', help='wczytaj cały zbiór danych')
    ap.add_argument('--osie', choices=('auto', 'xy', 'yx'), default='auto', help='kolejność osi współrzędnych')
    ap.add_argument('--wszystkie-wersje', action='store_true', help='nie pomijaj obiektów historycznych')
    ap.add_argument('--bez-znakow-gugik', action='store_true', help='dla --svg: ignoruj symbols_gugik.json')
    ap.add_argument('--diagnostyka', action='store_true', help='pokaż, jaki styl dostaje każda klasa punktowa i dlaczego (bez okna)')
    ap.add_argument('--wynik', metavar='PLIK', help='dla --lista / --diagnostyka: zapisz wynik także do pliku UTF-8')
    ap.add_argument('--lista', action='store_true', help='wypisz klasy i miejscowości (bez okna)')
    ap.add_argument('--svg', metavar='PLIK', help='zapisz mapę do pliku SVG (bez okna)')
    ap.add_argument('--skala', type=float, help='mianownik skali dla --svg (np. 5000)')
    ap.add_argument('--rozmiar', default='1600x1100', help='rozmiar rysunku SVG w pikselach, np. 1600x1100')
    args = ap.parse_args(argv)
    if args.lista or args.svg or args.diagnostyka:
        if not args.dane:
            ap.error('podaj folder lub plik ZIP z danymi')
        return run_cli(args)
    app = BDOTViewer(args.dane, args.miejscowosc, args.promien, args.caly_obszar, args.osie)
    app.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
