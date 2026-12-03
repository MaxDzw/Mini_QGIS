# -*- coding: utf-8 -*-
"""Opisy wyników pomiarów (bez Tk – można testować osobno)."""
import math

import geometry as geo

HINT = 'Kliknij kolejne punkty (prawy przycisk / dwuklik kończy, Backspace cofa punkt, Esc czyści).'


def format_length(d):
    return f'{d / 1000:.3f} km' if d >= 1000 else f'{d:.2f} m'


def format_area(a):
    return f'{a:,.1f} m² ({a / 10000:.4f} ha)'.replace(',', ' ')


def describe(pts, mode, finished=False):
    """Tekst wyniku: długość łamanej + ostatni odcinek i azymut ('length') albo pole i obwód ('area')."""
    if len(pts) < 2:
        return HINT
    if mode == 'length':
        total = geo.polyline_length(pts)
        last = math.hypot(pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
        txt = (f'Długość: {format_length(total)}   '
               f'(ostatni odcinek: {format_length(last)}, azymut {geo.azimuth(pts[-2], pts[-1]):.1f}°)')
    else:
        if len(pts) < 3:
            return f'Długość boku: {format_length(geo.polyline_length(pts))}'
        txt = f'Pole: {format_area(abs(geo.signed_area(pts)))}   Obwód: {format_length(geo.ring_perimeter(pts))}'
    return txt + ('   [zakończono – kliknij, aby zacząć nowy]' if finished else '')
