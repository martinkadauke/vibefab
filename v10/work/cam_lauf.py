"""vibeFab: the milling plan of one part, computed with vibemill's own CAM and checked by vibemill's own checker (werkstatt_cam.py sends it here).
Often the AI does not get it exactly right, and a person with experience can improve it.

Runs on the compute server (environment cam-py312) in a job folder with vibemill's code and data beside it (vm/, a copy of the read-only mount):
    python3 cam_lauf.py plan.json aus schau|voll
  schau   coarse and quick: paths, minutes, and where a human should look. No file for the mill
  voll    vibemill's own grid, its checker over all files one after the other, and the job folder as vibemill's CAM leaves it
vibemill's cam/job.py is one fixed order of steps with its numbers inside. Here the same functions run step by step with the plan's numbers; with vibemill's
own order and numbers the G-code comes out as vibemill's, line for line (WIE_VIBEMILL, the test). No G-code is written here, vibemill is not patched, and the
checker is given the limits of the bit catalogue, never those of the plan: a plan that is too fast fails there even if everything before it passed.

What the proposal does otherwise than vibemill: the thin bit goes round all walls level by
level BEFORE the rows, so that no row ever drops into a hole the thick bit could not clear; the rows end at the part's edge instead of diving down the channel;
and a repair is only offered after it has been tried out here (abhilfen), or taken at once when it is the proposal itself that needs it.

One job out of several with a pour of resin between them (plan['folge'], werkstatt_einlage) knows how low the field lies already and where resin stands (vorher); only the last one cuts out.

Letters and broken edges are in cam_zier.py. A board that is turned over is two plans to this file: the side below (von_unten) mills what is hollow there, a bit beyond the part's edge; the side above
(wenden) knows where nothing is left under it (hohl), leaves the skin thicker there and cuts the part out. test_cam_wenden.py lays what both leave over each other.

A thing that is there already (brett.selbst, e.g. a bamboo lid that stays as it is) is its own board: nothing is cut out, and only what the design makes anew inside its top is
milled. Where it is clamped stands in the design too (spannt: how it is turned there, where its corner lies from anchor 1, what stands beside it). gravuren: the design's laser parts that lie on this one."""
import copy
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import time
import types
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.environ.get('VIBEMILL_CODE') or 'vm')
os.environ['VIBEMILL_APP_DATEN'] = os.path.abspath('vmdaten')
os.environ.setdefault('HOME', os.getcwd())          # (vibemill asks for a home folder when it is loaded; a bare job has none)
sys.modules.setdefault('markdown', types.SimpleNamespace(markdown=lambda t, *a, **k: t))          # (vibemill turns its guide into HTML with it; nobody reads that here)
import numpy as np
import shapely
from scipy import ndimage, signal
from shapely.geometry import Point
from shapely.geometry.polygon import orient

import cam_lagen
import cam_metall as MT
import cam_nut
import kontur
from cam_schrift import enthaelt
from cam_plan import ARTEN, MDF_MAX, ZIER, PlanFehler, duenn, flach, fund, grenzen, komma, kurz, rang, tief as spitz_tief, wende, zum
from vibemill import fraeser as FR
from vibemill import opferplatte, post_carvera, verfahrweg
from vibemill.app import bahn, hoehenkarte, rechnen
from vibemill.cam import bahnen, hoehenfeld, job, netz
from vibemill.pruefer import Pruefer

WIE = bool(os.environ.get('WIE_VIBEMILL'))          # (set only by the test that compares the files with vibemill's own, line for line)
LUFT = bahnen.LUFT
ZEILE_LASER = .1
VIEL_AB, SEHR_AB = 1.8, 4.0          # load: 1 = a full slot at the catalogue's depth. A hint from 1.8, a warning from 4; never a lock: that stays with vibemill's checker
KLEIN, SCHNELL_WEG = 200.0, 5.0          # (mm², minutes) a disc in a wide hole that is smaller, or cleared faster than that, is not left standing


SUCHEN = ('Platz suchen', [dict(was='lage', auto=1)])


def erkennung(w):
    """how to know a bit, from vibemill's catalogue, without the internal notes in brackets (dates, rule numbers)"""
    return re.sub(r'\s*\([^()]*(?:Angabe|\d\d\.\d\d\.|\b[A-Z]\d\d\b)[^()]*\)', '', str(w.get('erkennung') or '')).strip()


def _stange(lesen=bahn.lesen):
    """vibemill guesses the block of a job on the 4th axis from the first cuts of each side (a handle out of a bar of 27 x 27 mm stood in the picture 15 mm wide). Our own files say in their head what the bar is"""
    def mit(pfad):
        e = lesen(pfad)
        r = e.get('rohling_dreh')
        m = next((m for k in e.get('kopf') or [] for m in [re.match(r'(Rundstange|Stange) ([\d.]+) x ([\d.]+) x [\d.]+ mm', str(k).strip())] if m), None) if r else None
        if m:
            r.update(halb_y=float(m[2]) / 2, halb_z=float(m[3]) / 2, rund=m[1] == 'Rundstange')
        return e
    return mit


bahn.lesen = _stange()


def rundum(alt=bahnen._abtasten):
    """vibemill's lap along the walls (bahnen.waende) runs on the border between the last free cell and the wall, and read its height from the cell a point falls into. On the left
    and in front that is the free one; on the right and at the back it is the wall, and there the bit passed over the top of the wood without touching it (fixed in vibemill since). An older vibemill is recognized by a small square pocket: then the free cell counts here"""
    r, CL = bahnen.Raster(0.0, 0.0, 1.0, 5, 5), np.zeros((5, 5))
    CL[1:4, 1:4] = -1.0
    if alt(bahnen.maske_zu_polygonen(CL < 0, r)[0].exterior, CL, r)[1].max() < -.5:
        return alt

    def abtasten(ring, CL, raster, schritt=0.05):
        pts, cl, ij = alt(ring, CL, raster, schritt)
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                cl = np.minimum(cl, CL[np.clip(ij[:, 1] + dj, 0, raster.ny - 1), np.clip(ij[:, 0] + di, 0, raster.nx - 1)])
        return pts, cl, ij
    return abtasten


def verbinder(alt=bahnen._verbinder):
    """from the end of one row to the start of the next. vibemill climbs over whatever stands beside the path and then runs the next row from up there: a slope along the whole row instead of a
    floor, as soon as a row begins right at a wall (reported; its own rows begin outside the part, where nothing stands). Here: straight across at depth when the bit fits all the
    way, which is judged as in its lap along the walls (the reserve of 0.6 cells covers the half cell beside a point); else vibemill's way over the top, and then down to where the row begins"""
    def verbinde(a, b, CL, raster, erlaubt):
        z, n = max(a[2], b[2]), max(2, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / (raster.res * .5))))
        zellen = [raster.zelle(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]
        if all(erlaubt[j, i] and CL[j, i] <= z + 1e-6 for i, j in zellen):
            v = ([(a[0], a[1], z)] if a[2] < z - 1e-6 else []) + [(b[0], b[1], z)]          # (up first, then across: a line that climbs on the way passes under what stands in the middle)
        else:
            v = alt(a, b, CL, raster, erlaubt)
        return v + [tuple(b)] if v and v[-1][2] > b[2] + 1e-6 else v
    return verbinde


def zuegig(p, tol=0.004):
    """vibemill's _vereinfachen, the same points, only faster: where the path runs dead straight nothing has to be tried. (A long outline took it most of the time of a quick look)"""
    n = len(p)
    if n <= 2:
        return p
    d = np.diff(p, axis=0)
    l = np.linalg.norm(d, axis=1)
    e = d / np.where(l > 0, l, 1.0)[:, None]
    knick = np.ones(n, bool)
    knick[1:-1] = (np.abs(e[1:] - e[:-1]).max(axis=1) > 1e-9) | (l[1:] == 0) | (l[:-1] == 0)
    wo = np.nonzero(knick)[0]
    naechster = wo[np.searchsorted(wo, np.arange(n))]
    keep, a, k = [0], 0, 2
    while k < n:
        if k <= naechster[a + 1]:
            k = int(naechster[a + 1]) + 1
            continue
        g = p[k] - p[a]
        L = np.linalg.norm(g)
        if L >= 1e-12:
            seg = p[a:k + 1]
            t = np.clip(((seg - p[a]) @ g) / (L * L), 0, 1)
            if np.linalg.norm(seg - (p[a] + t[:, None] * g), axis=1).max() > tol:
                keep.append(k - 1)
                a = k - 1
        k += 1
    keep.append(n - 1)
    return p[keep]


def rastern(tri, x0, y0, res, nx, ny, alt=hoehenfeld.rastern, fuellen=hoehenfeld._loecher_fuellen):
    """vibemill's height field, cell for cell, only faster: it looks at a big triangle in a square of up to 4096 cells, here it is the triangle's own box. (On a plain part that was half of the
    whole computation)"""
    gross = np.maximum(np.ptp(tri[:, :, 0], axis=1), np.ptp(tri[:, :, 1], axis=1)) > 40 * res
    hoehenfeld._loecher_fuellen = lambda h: h          # (the gaps are closed at the end, over both)
    try:
        top, bot = alt(tri[~gross], x0, y0, res, nx, ny)
    finally:
        hoehenfeld._loecher_fuellen = fuellen
    for a, b, c in tri[gross]:
        f2 = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        xs, ys = sorted((a[0], b[0], c[0])), sorted((a[1], b[1], c[1]))
        i0, j0 = (max(int(math.ceil((v[0] - o) / res - .5)), 0) for v, o in ((xs, x0), (ys, y0)))
        i1, j1 = (min(int(math.floor((v[2] - o) / res - .5)), m - 1) for v, o, m in ((xs, x0, nx), (ys, y0, ny)))
        if abs(f2) <= 1e-14 or i1 < i0 or j1 < j0:
            continue
        px, py = x0 + (np.arange(i0, i1 + 1) + .5) * res, (y0 + (np.arange(j0, j1 + 1) + .5) * res)[:, None]
        e_c = ((b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0])) / f2
        e_a = ((c[0] - b[0]) * (py - b[1]) - (c[1] - b[1]) * (px - b[0])) / f2
        e_b = 1.0 - e_c - e_a
        z = np.where((e_a >= -1e-9) & (e_b >= -1e-9) & (e_c >= -1e-9), e_a * a[2] + e_b * b[2] + e_c * c[2], np.nan)
        wo = np.s_[j0:j1 + 1, i0:i1 + 1]
        top[wo], bot[wo] = np.fmax(top[wo], z), np.fmin(bot[wo], z)
    return fuellen(top), fuellen(bot)


bahnen._vereinfachen = zuegig
hoehenfeld.rastern, ALT_RASTERN = rastern, hoehenfeld.rastern
if not WIE:
    bahnen._abtasten, bahnen._verbinder = rundum(), verbinder()


class Rampe(bahnen.Bahn):
    """into metal a bit never goes straight down: its middle does not cut, it presses. Where vibemill's paths plunge, this one waits for the lap that comes and sinks along the last piece of it, three degrees steep, to
    arrive where the lap begins; the lap itself then takes the wedge away. Round a lap that is shorter it goes in a spiral, along a row forth and back. hoch: how much may stand over a path of this step at most"""
    hoch_soll = None
    raeumt = False          # (clearing: a place where nothing but a lap as small as a pinhead fits is left to the laps along the walls, they go in there in a spiral)

    def __init__(self, *a):
        super().__init__(*a)
        self.tauch, self.winzig = None, False

    def _g(self, cmd, x=None, y=None, z=None, f=None):
        if cmd == 'G1' and x is None and y is None and z is not None and self.pos and None not in self.pos and z < self.pos[2] - 1e-6 and self.wz.get('typ', 'flach') in ('flach', 'kugel'):
            self.senkrecht()
            oben = round(min(self.pos[2], z + (self.hoch_soll or 1.15 * self.wz['ap'] + .02)), 4)
            if oben < self.pos[2] - 1e-6:          # (so far it is air)
                super()._g('G1', z=oben, f=f)
            self.tauch, self.winzig = z, False
            return
        if cmd == 'G0' and self.winzig and self.raeumt:
            self.tauch = None
        self.winzig = False
        self.senkrecht()
        if cmd == 'G1' and z is not None and f and self.pos and None not in self.pos and z < self.pos[2] - 1e-6:          # (steeply down it goes no faster than straight down)
            runter, weit = self.pos[2] - z, math.hypot((self.pos[0] if x is None else x) - self.pos[0], (self.pos[1] if y is None else y) - self.pos[1])
            if runter > weit:
                f = min(f, max(self.fz, round(self.fz * math.hypot(runter, weit) / runter)))
        super()._g(cmd, x, y, z, f)

    def senkrecht(self):
        """no lap has come after all: down as vibemill does it"""
        if self.tauch is not None:
            z, self.tauch = self.tauch, None
            if self.pos[2] > z + 1e-6:
                super()._g('G1', z=z, f=self.fz)

    def linie(self, punkte, f=None):
        punkte = [tuple(float(v) for v in q) for q in punkte]
        if self.tauch is None or not punkte:
            return super().linie(punkte, f)
        z, self.tauch = self.tauch, None
        P = np.array([(self.pos[0], self.pos[1], z), *punkte])
        l = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(P[:, :2], axis=0).T))])
        L, hoch, schnell = float(l[-1]), self.pos[2] - z, f or self.f
        if hoch < 1e-4:
            self.tauch = z
            self.senkrecht()
            return super().linie(punkte, f)
        if L < .3:          # (a lap as small as a pinhead is no way in. The next one lies round it: down along that)
            super()._g('G1', x=P[-1, 0], y=P[-1, 1], z=None, f=schnell)
            self.tauch, self.winzig = z, True
            return
        zu = math.dist(P[0, :2], P[-1, :2]) < 1e-3
        # (in a hole hardly wider than the bit a round is a few tenths long: there a third of the depth it may take, each time round)
        lang, sanft = hoch / (max(MT.STEIL, self.wz['ap'] / 3 / L) if zu and L < 3 else MT.STEIL), .6 * schnell
        ort = lambda s: np.column_stack([np.interp(s, l, P[:, 0]), np.interp(s, l, P[:, 1])])
        hoehe = lambda s: np.max([np.interp(np.clip(s + d, 0, L), l, P[:, 2]) for d in (-.06, 0.0, .06)], axis=0)          # (beside a tab the higher of both)

        def stellen(a, b):
            """every corner of the lap between two places, and no two further apart than half a millimetre"""
            return np.unique(np.round(np.concatenate([[a, b], l[(l > a) & (l < b)], np.linspace(a, b, max(2, int((b - a) / .5) + 1))]), 5))

        def fahre(s, hoehen, tempo):
            for q in bahnen._vereinfachen(np.column_stack([ort(s), hoehen]))[1:]:
                super(Rampe, self)._g('G1', x=q[0], y=q[1], z=q[2], f=tempo)
        if zu and L <= lang:          # round and round
            n = min(60, int(math.ceil(lang / L)))
            s = stellen(0.0, L)
            for k in range(n):
                rest = (n - k) * L - s
                fahre(s, np.maximum(hoehe(s), z + np.minimum(hoch, rest * hoch / (n * L))), sanft)
        elif zu:          # back along the end of the lap, over what is cleared already, and down on the way forth again
            s = stellen(L - lang, L)
            fahre(s[::-1], hoehe(s[::-1]) + hoch, schnell)
            fahre(s, np.maximum(hoehe(s), z + np.minimum(hoch, (L - s) * MT.STEIL)), sanft)
        else:
            weit = min(L, lang)
            s = stellen(0.0, weit)
            fahre(s, np.maximum(hoehe(s), z + hoch * (1 - s / weit)), sanft)
            fahre(s[::-1], hoehe(s[::-1]), schnell)
        super().linie(punkte, f)


BAHN = bahnen.Bahn
import cam_kugel          # noqa: E402  (after vibemill's functions have been exchanged above: all three take them from the same modules)
import cam_mass          # noqa: E402
import cam_zier          # noqa: E402


def schreib(pfad, d):
    Path(pfad).write_text(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')


# ---------------------------------------------------------------- the bits, and the plan's numbers held against them
def fraeser(profil):
    """the flat ones as vibemill's own app takes them, the pointed ones, and the thin flat ones with values worked out here (duenn: used only where nothing else fits)"""
    if MT.gruppe(profil) != 'holz':
        return {i: dict(w, **({'tief': spitz_tief(w)} if w['typ'] not in ('flach', 'kugel') else {})) for i, w in MT.alle(FR.verfuegbar(), profil).items()}
    hart = profil == 'tropenholz'
    fein = {t['id']: dict({k: t.get(k) or '' for k in ('id', 'name', 'typ', 'd', 'l', 'dose', 'etikett', 'erkennung')}, anzahl=t['bestand']['anzahl'], zustand=t['bestand'].get('zustand', ''), **dict(v, **({'f': round(.8 * v['f']), 'ap': round(.7 * v['ap'], 2)} if hart else {})))
            for t in FR.verfuegbar() for v in [duenn(t)] if v}
    return dict({w['id']: rechnen.werkzeug_fuer(w['id'], profil) for w in rechnen.werkzeuge()}, **cam_zier.spitze(profil), **fein, **({} if WIE else MT.kugel_holz(FR.verfuegbar(), profil)))


def streng(ops, wz):
    """the last look at the plan before anything is computed; werkstatt_cam has bent every number into its limits already, so this only ever speaks up when that failed"""
    for o in ops:
        if o['art'] in ZIER:          # (their feeds are worked out from the catalogue here, there is no number to exceed it)
            continue
        w = zum(o['art'], wz).get(o['werkzeug'])
        if not w:
            raise PlanFehler('Der Fräser für „%s“ ist nicht im Bestand.' % ARTEN[o['art']])
        if o['ap'] > w['ap'] + 1e-9 or o['f'] > w['f'] + 1e-9 or o['fz'] > w['fz'] + 1e-9 or o['n'] != w['n'] or min(o['ap'], o['f'], o['fz'], o['ae']) <= 0:
            raise PlanFehler('„%s“ liegt über den Werten aus dem Fräserkatalog.' % ARTEN[o['art']])
    r = [rang(o) for o in ops]
    if r != sorted(r) or sum(o['art'] == 'freischneiden' for o in ops) > 1:
        raise PlanFehler('Freischneiden kommt einmal und zuletzt.')


# ---------------------------------------------------------------- the board: what is really there
def form(m, X, Y, L, B):
    """the cells a mark of the board covers (werkstatt_werkstueck's words)"""
    a, x, y, d = m['art'], m.get('x') or 0, m.get('y') or 0, m.get('d') or 0
    if a == 'kontur':          # (what an earlier order has cut out of it, exactly: werkstatt_rest)
        from matplotlib.path import Path as Linie
        P = np.array(kontur.punkte(m['zug'], .05), dtype=float)
        z, (x0, y0), (x1, y1) = np.zeros(X.shape, bool), P.min(0), P.max(0)
        nah = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
        z[nah] = Linie(P).contains_points(np.column_stack([X[nah], Y[nah]]))
        return z
    if a == 'feld':          # (areas with holes, as an earlier job has left them: Lauf.vorher)
        z = np.zeros(X.shape, bool)
        for q in m['pol']:
            q = shapely.Polygon(q[0], q[1:])
            (x0, y0, x1, y1) = q.bounds
            nah = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
            z[nah] |= enthaelt(q, X[nah], Y[nah])
        return z
    if a in ('ecke_rund', 'ecke_schraeg'):
        e, r = m.get('ecke') or 'vl', d or m.get('l') or 0
        u, v = (L - X if e[1] == 'r' else X), (B - Y if e[0] == 'h' else Y)
        return (u < r) & (v < r) & (np.hypot(u - r, v - r) > r) if a == 'ecke_rund' else u + v < r
    if a == 'langloch':
        w, h = math.radians(m.get('winkel') or 0), max(0, ((m.get('l') or d) - d) / 2)
        s = np.clip((X - x) * math.cos(w) + (Y - y) * math.sin(w), -h, h)
        return np.hypot(X - x - s * math.cos(w), Y - y - s * math.sin(w)) <= d / 2
    if a in ('ausschnitt', 'nut'):
        return (X >= x) & (X <= x + (m.get('l') or 0)) & (Y >= y) & (Y <= y + (m.get('b') or 0))
    if a in ('riss', 'ast', 'fleck') and (m.get('l') or m.get('b')):
        return np.hypot((X - x) / max(m.get('l') or d or 2, 1), (Y - y) / max(m.get('b') or d or 2, 1)) <= .5
    return np.hypot(X - x, Y - y) <= max(d, 2) / 2


def holz(brett, X, Y):
    """-> (height of the wood from above, cells that lack wood somewhere below, cells with a knot or a crack)"""
    L, B, T = brett['L'], brett['B'], brett['T_min']
    h = np.where((X >= 0) & (X <= L) & (Y >= 0) & (Y <= B), 0.0, LUFT)
    if len(brett.get('umriss') or []) > 2:
        from matplotlib.path import Path as Linie
        h[~Linie(np.array(brett['umriss'], dtype=float)).contains_points(np.column_stack([X.ravel(), Y.ravel()])).reshape(X.shape)] = LUFT
    unten, acht = np.zeros(X.shape, bool), np.zeros(X.shape, bool)
    for m in brett.get('fehlt') or []:
        z, t = form(m, X, Y, L, B), m.get('tiefe') or 0
        if m['art'] in ('riss', 'ast', 'fleck'):
            acht |= z
        elif t <= 0 or t >= T:
            h[z] = LUFT
        elif m.get('seite') == 'unten':
            unten |= z
        else:
            h[z] = np.minimum(h[z], -t)
    return h, unten, acht


# ---------------------------------------------------------------- the proposal: today's constants, chosen for this part and this board
def seiten(tri):
    """vibemill's order of the six sides: least undercut, least overhang, flattest. (Up to a hundredth of undercut is only the grid at round corners: a plate of 100 × 60 × 10 with round corners was to stand on
    its edge, 60 mm high, because it had .46 % of it there and .51 % lying down)"""
    vol = netz.volumen(tri)
    out = []
    for s in hoehenfeld.LAGEN:
        t, _ = hoehenfeld.ausrichten(tri, s)
        L, B = float(t[:, :, 0].max()), float(t[:, :, 1].max())
        k, _ = hoehenfeld.bewerten(t, vol, max(.25, math.sqrt(L * B / 20000)))
        out.append(dict(seite=s, unter=k['hinterschnitt'], ueber=k['ueberhang_anteil'], L=k['L'], B=k['B'], H=k['H'], flaeche=k['flaeche_mm2']))
    return sorted(out, key=lambda k: (round(k['unter'], 2) if WIE else round(max(0, k['unter'] - .012), 2), round(k['ueber'], 3), k['H'], -k['flaeche'], hoehenfeld.LAGEN.index(k['seite'])))


UNEBEN = .3          # mm a spoil board that nobody has measured lies higher or lower here and there (the first measured one: .35)
HAUT_FREI = 1.2          # mm of wood that stay between the part and the board where the side below is hollow: nothing holds the usual half millimetre up there


def kanalbreite(D, H):
    return 2 * D + 1.0 if H > 4 * D else 1.5 * D + 0.5          # (H15, as in vibemill's job.py)


def weit(w):
    """how far apart rows may lie on level surfaces"""
    return round(.4 * w['d'], 1)


def schritt(art, w, prof='holz', **mehr):
    s = dict(id='', art=art, name=ARTEN[art], werkzeug=w['id'], ap=w['ap'], ae=round(.4 * w['d'], 2), f=w['f'], fz=w['fz'], n=w['n'], an=True)
    g = MT.gruppe(prof)
    if art == 'schruppen':
        s['aufmass'] = job.AUFMASS
    if art == 'schlichten':
        s.update(ae=job.QUALITAET['normal']['zeile'], richtung='x')
    if art == 'waende':
        s['ap'] = min(1.0, w['ap'])
    if g != 'holz':
        s.update({'schruppen': dict(aufmass=MT.START[g]['aufmass']), 'schlichten': dict(ae=round(MT.START[g]['zeile'] * w['d'], 2), richtung='x')}.get(art, {}))
    if art == 'rundungen':
        s['ae'] = .4 if g in ('holz', 'kunststoff') else .3
    if art == 'kerben':
        s['ap'] = round(.5 * w['ap'], 3)
    s.update(mehr)
    return s


def groesstes(frei):
    """the biggest rectangle of free cells"""
    hoch, best = np.zeros(frei.shape[1] + 1, int), 0
    for z in frei:
        hoch[:-1] = np.where(z, hoch[:-1] + 1, 0)
        stapel = []
        for i, h in enumerate(hoch):
            a = i
            while stapel and stapel[-1][1] >= h:
                a, g = stapel.pop()
                best = max(best, g * (i - a))
            stapel.append((a, h))
    return best


def platz(tri, b, rand, bis_x, bis_y, kanal=0.0):
    """where on the board: vibemill's corner by the L-angle, or, when wood is missing there, the place where the part finds wood everywhere and the board keeps the biggest piece that is still good for something else
    (e.g. a board with a hole and a part that had gone wrong in it; as little waste as possible) -> (x, y, is there one)"""
    if not b.get('fehlt') and not b.get('umriss'):
        return rand, rand, True
    Lp, Bp = float(tri[:, :, 0].max()), float(tri[:, :, 1].max())
    top, _ = hoehenfeld.rastern(tri, 0.0, 0.0, 1.0, int(math.ceil(Lp)), int(math.ceil(Bp)))
    X, Y = np.meshgrid(np.arange(int(b['L'])) + .5, np.arange(int(b['B'])) + .5)
    h, unten, acht = holz(b, X, Y)
    teil = np.pad(~np.isnan(top), 1)
    weg = (h < -.05) | unten          # (a hole's edge is no place for the part's edge: 3 mm away from it, also over a corner. A board laid down once more never lies quite as it did)
    leer = (ndimage.distance_transform_edt(~weg) <= 3.0) if weg.any() and not WIE else ndimage.binary_dilation(weg, iterations=2)
    schlecht = signal.fftconvolve(leer + .02 * acht, teil[::-1, ::-1].astype(float), mode='valid')          # (cells of the part without wood, for every place; a knot counts a little)
    ys, xs = np.mgrid[0:schlecht.shape[0], 0:schlecht.shape[1]] + 1.0
    ok = (xs >= rand) & (xs <= bis_x) & (ys >= rand) & (ys <= bis_y)
    if not ok.any():
        return rand, rand, False
    k = np.where(ok, np.round(schlecht, 1) * 1000 + xs + ys, np.inf)
    j, i = np.unravel_index(np.argmin(k), k.shape)
    gut = ok & (schlecht < schlecht[j, i] + .05)
    if schlecht[j, i] < 1 and gut.sum() > 1:
        # every place is as good for the part: the nearest to each corner of the free field and the ones beside what is missing already; of those the one that leaves the board the biggest piece
        n, holz_da, wahl = 3, (h > -.05)[::3, ::3], {(j, i)}
        for u, v in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            for w in (.02, 1, 50):          # (first along the length, both alike, first across)
                q = np.where(gut, u * xs * w + v * ys, np.inf)
                wahl.add(tuple(int(a) for a in np.unravel_index(np.argmin(q), q.shape)))
        rest = {}
        for a, c in wahl:
            x, y, m = xs[a, c], ys[a, c], holz_da.copy()
            m[max(0, int((y - kanal) / n)):int(math.ceil((y + Bp + kanal) / n)), max(0, int((x - kanal) / n)):int(math.ceil((x + Lp + kanal) / n))] = False
            rest[a, c] = groesstes(m)
        meist = max(rest.values())
        j, i = min((p for p in rest if rest[p] >= .97 * meist), key=lambda p: k[p])
    return float(xs[j, i]), float(ys[j, i]), bool(schlecht[j, i] < 1)


GEGEN = {'+Z': '-Z', '-Z': '+Z', '+X': '-X', '-X': '+X', '+Y': '-Y', '-Y': '+Y'}


def enge_unten(top, H):
    """how wide the narrowest hollow of a side is that is worth a thick bit: the widest circle in each, and of those the smallest"""
    nah = ndimage.distance_transform_edt(np.isnan(top), return_distances=False, return_indices=True)          # (over holes and over the part's edge the bit goes on as deep as beside them)
    m = np.pad(top[tuple(nah)] < H - .05, 6, mode='edge')
    marken, n = ndimage.label(np.pad(m, 1))
    d = ndimage.distance_transform_edt(marken > 0)
    return 2 * float(min((d[marken == k].max() for k in range(1, n + 1)), default=1))


def offen_hinten(tri):
    """is there something hollow under the part that is open to the back? (tri: as it lies on the board, its underside at 0)"""
    _, bot = hoehenfeld.rastern(tri, 0.0, 0.0, 1.0, int(math.ceil(tri[:, :, 0].max())), int(math.ceil(tri[:, :, 1].max())))
    voll = ndimage.binary_fill_holes(~np.isnan(bot))
    rand = voll & ~np.vstack([voll[2:], np.zeros((2, voll.shape[1]), bool)])          # (the last two cells before the outline, looking to the back)
    return bool((np.nan_to_num(bot)[rand] > .05).sum() > 2)


def gewendet(b):
    """a board turned over its long edge: what was behind is in front, left stays left, and what was open above is open below (its marks turn with it)"""
    if not b.get('fehlt') and not b.get('umriss'):
        return b
    ecke, fehlt = {'vl': 'hl', 'hl': 'vl', 'vr': 'hr', 'hr': 'vr'}, []
    for m in b.get('fehlt') or []:
        m = dict(m, seite='oben' if m.get('seite') == 'unten' else 'unten')
        if m['art'] in ('ecke_rund', 'ecke_schraeg'):
            m['ecke'] = ecke[m.get('ecke') or 'vl']
        elif m['art'] == 'kontur':
            m['zug'] = kontur.spiegeln(m['zug'], b['B'])
        elif m['art'] in ('ausschnitt', 'nut'):
            m['y'] = b['B'] - (m.get('y') or 0) - (m.get('b') or 0)
        else:
            m.update(y=b['B'] - (m.get('y') or 0), winkel=-(m.get('winkel') or 0))
        fehlt.append(m)
    return dict(b, fehlt=fehlt, umriss=[[x, b['B'] - y] for x, y in b.get('umriss') or []])


# ---------------------------------------------------------------- a thing that is there already: it is its own board
def wie_eingespannt(plan, s=None):
    """the side up and the turn as the design has clamped it, out of its rotation there (part -> the mill's axes)"""
    s, lage = s or plan.get('spannt') or {}, plan.setdefault('lage', {})
    if not s.get('r'):
        return
    for seite, D in hoehenfeld._DREHUNG.items():
        M = np.array(s['r'], dtype=float) @ D.T
        if abs(M[2, 2] - 1) < 1e-3:
            plan['seite'], lage['drehung'] = seite, round(math.degrees(math.atan2(M[1, 0], M[0, 0])) % 360, 4)
            return
    raise PlanFehler('So schräg, wie das Teil im Entwurf eingespannt ist, kann die Fräse es nicht bearbeiten.')


def neu_daran(top, voll, H, res):
    """the cells of a finished thing (top: from above, 0 at its underside) that are lower than its top and shut in by it: pockets, steps, holes. What is low and open to the outside is its own round or broken
    edge and was like that before"""
    tief = np.where(np.isnan(top), 0.0, top) < H - .04
    marken, n = ndimage.label(np.pad(tief | ~voll, 1, constant_values=True), structure=np.ones((3, 3)))
    neu = (tief & (marken != marken[0, 0])[1:-1, 1:-1])
    return ndimage.binary_opening(neu, np.ones((2, 2))) & voll if neu.any() else neu


def vorschlag_selbst(plan, tri, wz):
    """the thickest bit that gets into every corner of what is new, and with it: clear, walls, floors. A bit nobody has values for is taken only when no other gets in"""
    t, _ = hoehenfeld.ausrichten(tri, plan['seite'], plan['lage'].get('drehung'))
    Lp, Bp, H = (float(t[:, :, k].max()) for k in range(3))
    b = plan['brett']
    b.update(L=round(Lp, 3), B=round(Bp, 3), T_min=round(H, 3), T_max=round(H, 3), umriss=[], fehlt=[])
    res = max(.1, math.sqrt(Lp * Bp / 2_000_000))
    rs = bahnen.Raster(0.0, 0.0, res, int(math.ceil(Lp / res)), int(math.ceil(Bp / res)))
    top, _ = hoehenfeld.rastern(t, 0.0, 0.0, res, rs.nx, rs.ny)
    voll = ndimage.binary_fill_holes(~np.isnan(top))
    neu = neu_daran(top, voll, H, res)
    b['umriss'] = [[round(x, 2), round(y, 2)] for q in bahnen.maske_zu_polygonen(voll, rs)[:1] for x, y in q.buffer(.3).simplify(.05).exterior.coords[:-1]]
    if plan.get('operationen'):
        return plan
    plan['operationen'] = []
    if neu.any():
        S = np.where(neu, np.nan_to_num(top) - H, 0.0)
        tief = -float(S.min())
        reicht = sorted((w for w in wz.values() if w['l'] - 1 >= tief - .02), key=lambda w: (-w['d'], bool(w.get('geschaetzt')), w.get('schneiden') or 1, w['l']))
        if not reicht:
            raise PlanFehler('Es geht %s mm tief, so tief kommt keiner Deiner Fräser.' % komma(tief, 1))

        def bleibt(w):          # (mm² that this bit cannot get into; a corner as round as the bit itself is no rest)
            r = max(.3 * res, w['d'] / 2 - .06)
            m = (-bahnen.cl_flach(-bahnen.cl_flach(S, r, res), r, res) - S > .05) & neu
            return float(ndimage.binary_opening(m, np.ones((2, 2))).sum()) * res * res
        rest = [(w, bleibt(w)) for w in reicht]
        genug = max(.4, .0008 * float(neu.sum()) * res * res)
        fein = next((w for w, q in rest if q <= genug), None) or min(rest, key=lambda p: (round(p[1], 1), -p[0]['d']))[0]
        flaeche = float(neu.sum()) * res * res
        # a thicker one before it where that saves a quarter of an hour: with the same shank, so the collet stays, and only where it leaves the thin one little
        lang = flaeche * tief / (.4 * fein['d'] * fein['ap'] * fein['f'])
        grob = next((w for w, q in rest if w['d'] > 1.8 * fein['d'] and (w['d'] < 3.3 or flaeche > 9000) and q < .25 * flaeche), None) if lang > 15 else None
        r = grob or fein
        # level by level as the floors lie: with depths of its own it would leave the thin bit twice as much as it may take (a thin bit breaks at once then)
        z, n = np.unique(np.round(-S[neu], 2), return_counts=True)
        boeden = [float(v) for v, m in zip(z, n) if m > .01 * neu.sum() and v > .05]
        ap = next((a for a in (round(boeden[0] / k, 3) for k in range(1, 12)) if a <= r['ap'] + 1e-6 and all(abs(v / a - round(v / a)) * a < .06 for v in boeden)), min(r['ap'], .5)) if boeden else r['ap']
        prof = plan['material']['profil']
        plan['operationen'] = [schritt('schruppen', r, prof, ap=ap, aufmass=.15 if fein['d'] < 2 else .3 if MT.gruppe(prof) == 'holz' else MT.START[MT.gruppe(prof)]['aufmass']), schritt('waende', fein, prof, ap=min(fein['ap'], 1.0)), schritt('schlichten', fein, prof)]
    for g in plan.get('gravuren') or []:
        plan['operationen'].append(gravurschritt(g, plan['material']['profil']))
    if not plan['operationen']:
        raise PlanFehler('An diesem Teil gibt es von oben nichts zu fräsen und nichts zu lasern.')
    for i, o in enumerate(plan['operationen']):
        o['id'] = o.get('id') or 's%d' % (i + 1)
    return plan


def vorschlag_guss(plan, tri, wz):
    """a job before the last of a piece with poured inlays: the field flat with the thickest bit, and into the pockets the thickest one that gets into every corner"""
    if plan.get('operationen'):
        return plan
    t, prof = hoehenfeld.ausrichten(tri, plan['seite'])[0], plan['material']['profil']
    Lp, Bp, H = (float(t[:, :, k].max()) for k in range(3))
    res = max(.1, math.sqrt(Lp * Bp / 2_000_000))
    top, _ = hoehenfeld.rastern(t, 0.0, 0.0, res, int(math.ceil(Lp / res)), int(math.ceil(Bp / res)))
    tasche = np.nan_to_num(top, nan=H) < H - .04
    S = np.where(tasche, top - H, 0.0)
    tief = -float(S.min())          # (from the field: before anything goes into a pocket the board is cleared down to there)
    reicht = sorted((w for w in wz.values() if w['l'] - 1 >= tief - .02), key=lambda w: (-w['d'], bool(w.get('geschaetzt')), w.get('schneiden') or 1, w['l']))
    if not reicht:
        raise PlanFehler('Es geht %s mm tief, so tief kommt keiner Deiner Fräser.' % komma(tief, 1))
    grob = next((w for w in reicht if not w.get('geschaetzt')), reicht[0])
    # (no finish: the field is milled off again in the next job, and floors and walls of a pocket disappear under the resin. So the clearing goes to size at once)
    plan['operationen'] = [schritt('schruppen', grob, prof, aufmass=0.0)]

    def bleibt(w):
        r = max(.3 * res, w['d'] / 2 - .06)
        return float(ndimage.binary_opening((-bahnen.cl_flach(-bahnen.cl_flach(S, r, res), r, res) - S > .05) & tasche, np.ones((2, 2))).sum()) * res * res
    if tasche.any():
        rest, genug = [(w, bleibt(w)) for w in reicht if w['d'] <= grob['d']], max(.4, .0008 * float(tasche.sum()) * res * res)
        fein = next((w for w, q in rest if q <= genug), None) or min(rest, key=lambda p: (round(p[1], 1), -p[0]['d']))[0]
        zuvor = next(q for w, q in rest if w is grob)
        for w, q in rest:          # (each thinner one only where the one before did not get in, and only when it brings something: the thin one is slow)
            if w is fein and q < zuvor or fein['d'] * 1.4 < w['d'] < grob['d'] * .8 and not w.get('geschaetzt') and zuvor - q > 120:
                plan['operationen'].append(schritt('ecken', w, prof, ap=min(w['ap'], 1.0)))
                zuvor = q
    for i, o in enumerate(plan['operationen']):
        o['id'] = o.get('id') or 's%d' % (i + 1)
    return plan


def gravurschritt(g, prof='holz'):
    """a laser part of the design as a step of the part it lies on: its shape, its place, burnt as it is drawn (on metal cut)"""
    return dict(id='', art='beschriften', name=str(g.get('name') or 'Gravur')[:60], an=True, wie='laser' if MT.gruppe(prof) == 'holz' else 'fraesen', text='', gravur=g['teil'], schrift='schlicht', hoehe=None, x=None, y=None, wo='', drehung=None, werkzeug='', tempo='vorsichtig', tiefe=None, rahmen=0)


def vorschlag(plan, tri, wz, spitz=None):
    """fills in what the plan leaves open: side, board, bits, steps. Never changes what is set"""
    if (plan.get('brett') or {}).get('selbst'):
        return vorschlag_selbst(plan, tri, wz)
    if plan.get('folge') and not plan['folge']['letzte']:
        return vorschlag_guss(plan, tri, wz)
    dick = float((plan.get('folge') or {}).get('dick') or 0)          # (the board of the first of several jobs is thicker than what comes out of it)
    wz = {i: w for i, w in wz.items() if not w.get('geschaetzt')}
    prof = plan['material']['profil']
    metall, anders = MT.gruppe(prof) in ('alu', 'messing'), MT.gruppe(prof) != 'holz'
    if not wz:
        raise PlanFehler('Für %s ist kein Fräser im Bestand.' % MT.NAMEN.get(prof, 'Holz') + (' Nimm einen, auf dessen Dose „for Metal“ steht.' if MT.gruppe(prof) in ('alu', 'messing') else ''))
    if not plan.get('seite'):
        plan['seite'] = plan['seiten'][0]['seite']
    t, _ = hoehenfeld.ausrichten(tri, plan['seite'])
    Lp, Bp, H = (float(t[:, :, k].max()) for k in range(3))
    tief = H
    if plan.get('von_unten'):
        top, _ = hoehenfeld.rastern(t, 0.0, 0.0, 1.0, int(math.ceil(Lp)), int(math.ceil(Bp)))
        tief = H - float(np.nanmin(top)) if not np.isnan(top).all() else 0
        if tief < .05 and not plan.get('operationen'):          # (a level underside is a place for a dedication: a first word stands there, in the way that works on this wood today)
            wende(plan, dict(was='neu', art='beschriften', text=str(plan.get('name') or 'Für Dich').replace('_', ' ')), spitz)
            if not (plan.get('laser') or {}).get('s'):
                wende(plan, dict(was='feld', op='neu', feld='wie', text='fraesen'), spitz)
            plan.pop('_neu', None)
    reicht = sorted((w for w in wz.values() if w['l'] - 1 >= tief + .1), key=lambda w: (-w['d'], *((-w['ap'] * w['f'],) if metall else ('metall' in w['id'],)), w['l']))
    if not reicht:
        lang = max(w['l'] - 1 for w in wz.values())
        raise PlanFehler((('Unten geht es %s mm tief, so tief kommt keiner Deiner Fräser.' if plan.get('von_unten') else 'Das Teil ist %s mm hoch, so tief kommt keiner Deiner Fräser.') if not anders else
                          ('Unten geht es %s mm tief, Deine Fräser' if plan.get('von_unten') else 'Das Teil ist %s mm hoch, Deine Fräser') + ' für %s kommen %s mm tief.' % (MT.NAMEN[MT.gruppe(prof)], komma(lang, 0))) % komma(tief, 1))
    rechts, quer = ((plan.get('folge') or {}).get('platz') or (0, 0))          # (room for the towers beside the part, and how wide the board has to be for them)
    braucht = lambda w: (Lp + kanalbreite(w['d'], H) + 9 + max(kanalbreite(w['d'], H) + 3, rechts), max(Bp + 2 * kanalbreite(w['d'], H) + 12, quer))

    def geht(b, w):
        """0: this bit's channel does not fit on that board · 1: it fits, but the part would lie on a hole · 2: fine"""
        k, best = kanalbreite(w['d'], H), 0
        if plan.get('lagen'):          # (the design has laid it there)
            return 2
        for g in ((plan.get('lage') or {}).get('drehung'), 90) if (plan.get('lage') or {}).get('drehung') is None else (plan['lage']['drehung'],):
            q, _ = hoehenfeld.ausrichten(tri, plan['seite'], g)
            l, c = float(q[:, :, 0].max()), float(q[:, :, 1].max())
            if b['L'] >= l + k + 9 + max(k + 3, rechts) - 1e-6 and b['B'] >= max(c + 2 * k + 12, quer) - 1e-6:
                best = max(best, 2 if platz(q, b, job.WINKEL_ABSTAND + k + 1, b['L'] - l - max(k + 3, rechts), b['B'] - c - k - 3)[2] else 1)
        return best
    grob, eng = None, plan.get('brett') or {}
    if eng.get('entwurf') and not any(geht(eng, w) for w in reicht):          # (the board the design names is too small: it is said which one it takes)
        dick, plan['zu_klein'] = max(dick, eng['T_min']), [eng['L'], eng['B']]
        plan['brett'] = None
    if not plan.get('brett'):          # the thinnest board that is thick enough, the thickest bit, the smallest board
        kand = sorted(((round(b['T_min'] - H, 1), -w['d'], b['L'] * b['B'], i, b, w) for i, b in enumerate(plan.get('bretter') or []) for w in reicht if b['T_min'] >= max(H, dick) - .01), key=lambda k: k[:4])
        _, _, _, _, plan['brett'], grob = next((k for k in kand if geht(k[4], k[5]) == 2), (0, 0, 0, 0, None, None))
        if not grob:
            grob = next((w for w in reicht if w['d'] < 5 or min(Lp, Bp) > 60), reicht[-1])
            l, c = braucht(grob)
            hoch = lambda v: 5 * math.ceil(v / 5)
            plan['brett'] = dict(id='', name='', L=float(hoch(l)), B=float(hoch(c)), T_min=round(max(H, dick), 2) if not dick else float(math.ceil(max(H, dick) - .05)), T_max=round(max(H, dick), 2) if not dick else float(math.ceil(max(H, dick) - .05)), fehlt=[], umriss=[], geraten=True)
            plan['kein_brett'] = True
    if not plan.get('operationen'):
        if plan.get('von_unten'):          # (as thick a bit as gets into the narrowest hollow with some room to spare)
            grob = next((w for w in reicht if w['d'] <= enge_unten(top, H) / 1.35), min(reicht, key=lambda w: (w['d'], 'metall' in w['id'], w['l'])))
        elif not grob:
            wie = [(w, geht(plan['brett'], w)) for w in reicht]
            grob = next((w for w, g in wie if g == 2), None) or next((w for w, g in wie if g), reicht[-1])
        # (in metal the thin bit is no finer finish, only a slower one that breaks sooner: it comes in where a corner needs it, see enge)
        fein = grob if metall else next((q for q in reicht if q['d'] < grob['d'] - .01), grob)
        cut = schritt('freischneiden', grob, prof, halten='haut' if plan.get('unterlage') != 'platte' and not anders else 'stege', haut=.5 if not anders else MT.START[MT.gruppe(prof)]['haut'], stege=None)
        flaechen, waende = schritt('schlichten', fein, prof), schritt('waende', fein, prof)
        plan['operationen'] = [schritt('schruppen', grob, prof), *((flaechen, waende) if WIE else (waende, flaechen)), *([] if plan.get('von_unten') else [*(gravurschritt(g, prof) for g in plan.get('gravuren') or []), cut])]
    for i, o in enumerate(plan['operationen']):
        o['id'] = o.get('id') or 's%d' % (i + 1)
    return plan


# ---------------------------------------------------------------- what the wood looks like while the bit runs (for the load, the rest, the picture)
class Abtrag:
    """a height field, the bit stamped along its real path (from the finished G-code). Coarse on purpose: it says how much stands in the bit's way, the checker says whether
    the result is right"""

    def __init__(self, brett, xs, ys, fein=0):
        self.res = max(.3, math.sqrt(brett['L'] * brett['B'] / 90000)) if not fein else max(fein, math.sqrt(brett['L'] * brett['B'] / 1.5e6))          # (fein: in metal a strip of three tenths along a wall is a full cut)
        self.x0, self.y0 = min(xs) - 8, min(ys) - 8
        self.nx, self.ny = (int(math.ceil((max(v) + 8 - o) / self.res)) + 1 for v, o in ((xs, self.x0), (ys, self.y0)))
        X, Y = np.meshgrid(self.x0 + (np.arange(self.nx) + .5) * self.res, self.y0 + (np.arange(self.ny) + .5) * self.res)
        self.h = holz(brett, X, Y)[0].astype(np.float32).ravel()

    def fahre(self, info, w):
        """-> per segment how full the bit was (1 = a slot as wide as the bit and as deep as the catalogue allows), how deep it went in, and where in the segment that was. Measured
        over 2 mm of path: a single short piece says nothing, and a thin wall of wood along the bit's side is no slot"""
        r, res, h, spitz, ball = w['d'] / 2, self.res, self.h, w.get('typ', 'flach') not in ('flach', 'laser', 'kugel'), w.get('typ') == 'kugel'
        n = int(r / res) + 1
        jj, ii = np.mgrid[-n:n + 1, -n:n + 1]
        # (stamped every so often on coarse cells its rim comes out jagged: on the next level it seemed to cut off the teeth, .3 mm wide and as deep as all levels together. So it clears three quarters of a cell
        # beyond its edge, and only what stands within the edge counts as load. In metal, a fifth of a millimetre at a time, those teeth weighed more than the cut itself)
        m = np.hypot(ii, jj) * res <= r + (0 if spitz else .75 * res)
        kern = np.hypot(ii, jj)[m] * res <= r
        off = (jj[m] * self.nx + ii[m]).astype(np.int64)
        unter = cam_zier.SCH.kegel(np.maximum(np.hypot(ii, jj)[m] * res - res / 2, 0), w['winkel'], w['spitze']).astype(np.float32) if spitz else cam_kugel.form(np.maximum(np.hypot(ii, jj)[m] * res - res / 2, 0), r).astype(np.float32) if ball else np.float32(0)          # (its edge rises from the tip; half a cell to the good)
        x, y, z, art = (np.asarray(info[k], dtype=np.float64) for k in ('_x', '_y', '_z', '_art'))
        last, tief = np.zeros(len(art)), np.zeros(len(art))
        ort = np.column_stack([x[1:], y[1:], z[1:]])
        menge, strecke, wer, hoch, wo = [], [], [], [], []
        lang = np.hypot(np.diff(x), np.diff(y))
        weg = lang[art == 1].sum()
        schritt_mm = max(min(1.0, w['d'] / 4), weg / 90000)
        voll, scheibe = w['voll'] if w.get('voll') else (w['spitze'] + w['ap'] * math.tan(math.radians(w['winkel'] / 2))) * w['ap'] if spitz else cam_kugel.querschnitt(w) if ball else w['d'] * w['ap'], math.pi * r * r * w['ap']
        fl = res * res
        for s in np.nonzero(art == 1)[0]:
            k = max(1, int(math.ceil(lang[s] / schritt_mm)))
            for q in range(1, k + 1):
                t = q / k
                px, py, pz = x[s] + (x[s + 1] - x[s]) * t, y[s] + (y[s + 1] - y[s]) * t, z[s] + (z[s + 1] - z[s]) * t
                c = int((py - self.y0) / res) * self.nx + int((px - self.x0) / res) + off
                hh = h[c]
                unten = np.float32(pz) + unter
                d = hh - unten
                d[hh < -900] = 0          # (air beside the board and in its holes)
                np.maximum(d, 0, out=d)
                if d.any():
                    h[c] = np.where(d > 0, unten, hh)
                    d = d * kern
                g = float(d.sum()) * fl
                if lang[s] > 1e-3:
                    menge.append(g)
                    strecke.append(lang[s] / k)
                    wer.append(s)
                    hoch.append(float(d.max()))
                    wo.append((px, py, pz))
                elif g:          # (straight down: the mean depth under the bit)
                    last[s], tief[s] = g / scheibe, float(d.max())
        if menge:
            V, W, wer, hoch = np.cumsum([0.0] + menge), np.cumsum([0.0] + strecke), np.array(wer), np.array(hoch)
            i = np.arange(len(wer))
            seit = np.maximum.accumulate(np.where(np.diff(wer, prepend=-9) > 1, i, 0))          # (after a plunge or a rapid it starts anew: small laps on six levels are not one long cut)
            ab = np.maximum(np.minimum(np.searchsorted(W, W[1:] - 2.0, side='right') - 1, i).clip(0), seit)
            voller = (V[1:] - V[ab]) / np.maximum(W[1:] - W[ab], 2.0) / voll
            np.maximum.at(last, wer, voller)
            np.maximum.at(tief, wer, ndimage.maximum_filter1d(hoch, 3))
            auf = np.argsort(voller, kind='stable')          # (the fullest place of a segment is written last)
            ort[wer[auf]] = np.array(wo)[auf]
            voll_bei = np.full(len(art), -1)
            voll_bei[wer[auf]] = auf
            for s in np.nonzero((last > VIEL_AB) & (voll_bei >= 0))[0]:          # (the 2 mm end where it is already easy again: the deepest bite within them is the place to show)
                k = voll_bei[s]
                q = ab[k] + int(np.argmax(menge[ab[k]:k + 1]))
                ort[s], tief[s] = wo[q], max(tief[s], hoch[q])
        return last, tief, ort


# ---------------------------------------------------------------- findings, in plain words (cam_plan.fund)
DEUTSCH = ((r'zu tief gefraest: \d+ Zellen, max ([\d.]+)', 'Hier geht es {0} mm zu tief ins Teil.'), (r'\[H01\]', 'Hier geht es zu tief nach unten.'),
           (r'Material stehen geblieben: \d+ Zellen, max ([\d.]+)', 'Hier bleiben {0} mm Holz stehen.'), (r'Kanal nicht bis|nicht durchgeschnitten|Kontur nicht bis', 'Hier ist es nicht bis unten frei.'),
           (r'Eilgang nur ([\d.-]+)', 'Hier fährt er schnell und zu dicht übers Holz.'), (r'Vorschub F|Drehzahl S', 'Schneller, als der Fräser darf.'), (r'Eintauchen F', 'Hier taucht er zu schnell ein.'),
           (r'Treppen an Schrägen bis ([\d.]+)', 'Schrägen bekommen Stufen bis {0} mm. Danach schleifen.'), (r'^\d+ Zellen Rest', 'An wenigen Stellen bleibt ein Hauch Holz stehen.'))


def deutsch(text, stufe, op='', z=None):
    m = re.search(r'X(-?[\d.]+) Y(-?[\d.]+)', text)
    for muster, satz in DEUTSCH:
        t = re.search(muster, text)
        if t:
            satz = satz.format(*[komma(float(g), 1 if float(g) >= .1 else 2) for g in t.groups()])
            break
    else:
        satz = 'Der Prüfer lehnt das ab.' if stufe == 'stopp' else 'Der Prüfer hat einen Hinweis.'
    return fund(stufe, satz, [(float(m[1]), float(m[2]), z)] if m else (), op=op, roh=text)


def flecken(maske, wert, rs, hoechstens, mindestens=1):
    """the connected spots of a mask, the weightiest first: [(x, y, area mm², highest value)]"""
    marken, n = ndimage.label(maske, structure=np.ones((3, 3)))
    if not n:
        return []
    idx = np.arange(1, n + 1)
    zahl, hoch, ort = ndimage.sum_labels(maske, marken, idx), ndimage.maximum(wert, marken, idx), ndimage.maximum_position(wert, marken, idx)
    out = [(float(rs.xs[o[1]]), float(rs.ys[o[0]]), float(z) * rs.res ** 2, float(w)) for z, w, o in zip(zahl, hoch, ort) if z >= mindestens]
    return sorted(out, key=lambda f: -f[2] * f[3])[:hoechstens]


# ---------------------------------------------------------------- the whole way from the plan to paths
class Lauf(cam_zier.Zier, cam_kugel.Kugel, cam_mass.Mass, cam_lagen.Lagen, cam_nut.Nut):
    genau_an = not WIE
    def __init__(self, plan, voll):
        self.plan, self.voll, self.funde = plan, voll, []
        self.wz, self.gruppe = fraeser(plan['material']['profil']), MT.gruppe(plan['material']['profil'])
        bahnen.Bahn = Rampe if self.gruppe in ('alu', 'messing') else BAHN
        self.tri = netz.lade('teil.stl')
        self.neu, self.selbst = not plan.get('operationen'), bool((plan.get('brett') or {}).get('selbst'))
        if self.selbst:
            wie_eingespannt(plan)
        self.lagen_ein(wie_eingespannt)
        if not plan.get('seiten'):
            plan['seiten'] = seiten(self.tri)
        vorschlag(plan, self.tri, flach(self.wz), self.wz)
        self.zier = {}
        self.ops = [o for o in plan['operationen'] if o.get('an', True)]
        if not self.ops:
            raise PlanFehler('Es ist kein Schritt eingeschaltet.')
        streng(self.ops, self.wz)
        self.cut = next((o for o in self.ops if o['art'] == 'freischneiden'), None)
        self.geometrie()
        spitz = self.neu and not WIE and self.lohnt_kerben()
        if spitz:          # (a groove or a countersink that slopes as the 90° bit does)
            n = next((i for i, o in enumerate(plan['operationen']) if rang(o) > 1), len(plan['operationen']))
            plan['operationen'].insert(n, dict(schritt('kerben', spitz, plan['material']['profil']), id='k1'))
            self.ops = [o for o in plan['operationen'] if o.get('an', True)]
        if self.neu and not WIE and self.lohnt_kugel():          # (what slopes gets the ball bit at once: with a flat one it would have to be sanded)
            k = max(cam_kugel.kugeln(self.wz).values(), key=lambda w: (w['d'], w['l']))
            n = next((i for i, o in enumerate(plan['operationen']) if rang(o) > 1), len(plan['operationen']))
            plan['operationen'].insert(n, dict(schritt('rundungen', k, plan['material']['profil']), id='r1'))
            self.ops = [o for o in plan['operationen'] if o.get('an', True)]
        self.ball = any(o['art'] == 'rundungen' for o in self.ops)
        self.zier_legen()
        self.durch()
        plan['operationen'].sort(key=rang)          # (letters on the raw board come first: only now it is known that they lie there)
        self.ops.sort(key=rang)
        if self.neu and not WIE:
            for o in self.ops:
                if o['art'] == 'schlichten' and (self.ball or self.alles_eben()):          # (the rows of the flat bit only have the level faces left then)
                    o['ae'] = weit(self.wz[o['werkzeug']])

    def w(self, o):
        """the bit of a step as vibemill's functions want it: its own data, the plan's feeds and depth"""
        return dict(self.wz[o['werkzeug']], **{k: o[k] for k in ('ap', 'f', 'fz', 'n')})

    # ---- part and board on one grid (vibemill's job.rechnen, with the plan's tabs, place and turn)
    def geometrie(self):
        p, b, cut, unten = self.plan, self.plan['brett'], self.cut, bool(self.plan.get('von_unten'))
        self.folie = False          # (over a hollow edge below something stays between the part and the board)
        self.gebohrt = []          # (narrow holes the fine grid has let the bit into)
        self.frei_m = None          # (what of a wide hole goes to dust although no channel would touch it)
        L, B, Tmin, Tmax = (float(b[k]) for k in ('L', 'B', 'T_min', 'T_max'))
        self.holz_da = gewendet(b) if unten else b
        if unten:          # (the plan holds the place as the side above has it; here the board lies turned over)
            p['lage'] = self.gegenlage(p.setdefault('lage_oben', dict(p['lage'])), p['seite'], B)
        lage = p.setdefault('lage', {})
        tri, dz = hoehenfeld.ausrichten(self.tri, p['seite'], lage.get('drehung'))
        Lp, Bp, H = (float(tri[:, :, k].max()) for k in range(3))
        if self.selbst:          # (it is its own board, and it lies as the design has clamped it)
            L, B, Tmin, Tmax, dz = Lp, Bp, H, H, float(lage.get('drehung') or dz)
        guss = p.get('folge') or {}
        offen = bool(guss) and not guss['letzte']          # (not the last of several jobs: nothing is cut out, and it lies where the last one has settled)
        if guss and Tmin < guss['dick'] - .11:
            raise PlanFehler('Das Brett muss mindestens %s mm dick sein, es wird nach jedem Guss ein Stück dünner.' % komma(guss['dick'], 1))
        if H > Tmin + 1e-6:
            raise PlanFehler('Das Teil ist %s mm hoch, das Brett nur %s mm.' % (komma(H, 1), komma(Tmin, 1)))
        bits = [self.wz[o['werkzeug']] for o in self.ops if o['art'] not in (*ZIER, 'kerben')] or [min(flach(self.wz).values(), key=lambda w: w['d'])]
        rollen = [self.wz[o['werkzeug']] for o in self.ops if o['art'] in ('schruppen', 'freischneiden')] or bits[:1]
        D, dmax = max(w['d'] for w in rollen), max(w['d'] for w in bits)
        kanal = kanalbreite(D, H) if cut else 0.0
        rand = job.WINKEL_ABSTAND + kanalbreite(D, H) + 1.0
        hinten = kanal + 3          # (behind it a strip of board is enough; but that strip lies at the angle when the side below is up: is something hollow open there, the bit needs its way over the edge)
        if p.get('wenden') and offen_hinten(tri):
            hinten = rand
        self.offen = offen
        fest = bool(self.selbst or self.lagen or offen)          # (it lies as the design has it)
        if fest:
            rand = hinten = 0.0
        rechts, quer = guss.get('platz') or (0, 0)
        rechts = max(kanal + 3, rechts)
        passt = lambda l, c: fest or rand + l + rechts <= L + 1e-6 and max(rand + c + hinten, quer) <= B + 1e-6
        if lage.get('drehung') is None and not passt(Lp, Bp) and passt(Bp, Lp):          # (fits only the other way round)
            tri, dz = hoehenfeld.ausrichten(self.tri, p['seite'], 90 - dz)
            Lp, Bp = (float(tri[:, :, k].max()) for k in range(2))
        if p.get('wenden') and b.get('geraten') and rand + Bp + hinten > B:          # (the board is only what would be needed: then it is as wide as turning it takes)
            B = b['B'] = float(5 * math.ceil((rand + Bp + hinten) / 5))
        frei_x, frei_y = (0.0, 0.0) if self.selbst else (L - Lp, B - Bp) if self.lagen or offen else (L - Lp - rechts, B - Bp - hinten)
        if not unten and (frei_x < rand - 1e-6 or frei_y < rand - 1e-6 or not fest and quer > B + 1e-6):          # (from below it lies where the side above has put it)
            raise PlanFehler('%s: Es braucht mindestens %s × %s mm.' % ('Zum Wenden ist das Brett zu klein' if p.get('wenden') else 'Das Brett ist zu klein', komma(rand + Lp + rechts, 0), komma(max(rand + Bp + hinten, quer), 0)))
        if not fest:
            frei_x, frei_y = min(frei_x, job.X_MAX_MITTE + D / 2 - Lp - kanal), min(frei_y, job.Y_MAX_MITTE + D / 2 - Bp - kanal)
        if not unten and (frei_x < rand - 1e-6 or frei_y < rand - 1e-6):
            raise PlanFehler('Das Teil ist zu groß für die Fräse.')
        px, py = (0.0, 0.0) if self.selbst else (lage.get('x'), lage.get('y'))
        if px is None or py is None:
            px, py, geht = platz(tri, b, rand, frei_x, frei_y, kanal)
            if not geht and not WIE and not unten and lage.get('drehung') is None and passt(Bp, Lp):          # (no room this way: across the grain it may fit beside the hole)
                t2, dz2 = hoehenfeld.ausrichten(self.tri, p['seite'], (dz + 90) % 360)
                L2, B2 = (float(t2[:, :, q].max()) for q in range(2))
                fx, fy = min(L - L2 - rechts, job.X_MAX_MITTE + D / 2 - L2 - kanal), min(B - B2 - hinten, job.Y_MAX_MITTE + D / 2 - B2 - kanal)
                x2, y2, geht = platz(t2, b, rand, fx, fy, kanal)
                if geht:
                    tri, dz, Lp, Bp, frei_x, frei_y, px, py = t2, dz2, L2, B2, fx, fy, x2, y2
        if not unten:
            px, py = min(max(float(px), rand), frei_x), min(max(float(py), rand), frei_y)
        z_teil = -(Tmin - H) if cut or p.get('wenden') or guss else 0.0          # (cut out, or milled from below too: then its underside is the board's)
        tri = tri + np.array([px, py, z_teil])
        tri[:, :, 2] -= H
        dreh = hoehenfeld._rz(dz) @ hoehenfeld._DREHUNG[p['seite']]
        self.zum_brett = lambda q, ecke=(self.tri.reshape(-1, 3) @ dreh.T).min(0), nach=np.array([px, py, z_teil - H]): np.asarray(q, dtype=float).reshape(-1, 3) @ dreh.T - ecke + nach          # (a point of the part's own frame -> the board)
        self.zum_teil = lambda q, ecke=(self.tri.reshape(-1, 3) @ dreh.T).min(0), nach=np.array([px, py, z_teil - H]): (np.asarray(q, dtype=float).reshape(-1, 3) + ecke - nach) @ dreh          # (and back: for whoever draws the part)

        res = max(job.QUALITAET['normal']['res'], 0 if self.voll else .25)
        while (L + 2 * (D + 2)) * (B + 2 * (D + 2)) / (res * res) > 9_000_000:
            res = round(res + .05, 2)
        r = D + 2.0
        rs = bahnen.Raster(-r, -r, res, int(math.ceil((L + 2 * r) / res)), int(math.ceil((B + 2 * r) / res)))
        top, _ = hoehenfeld.rastern(tri, rs.gx0, rs.gy0, res, rs.nx, rs.ny)
        teil = ~np.isnan(top)
        if not teil.any():
            raise PlanFehler('Das Teil hat von dieser Seite keine Fläche.')
        X, Y = np.meshgrid(rs.xs, rs.ys)
        brett = (X >= 0) & (X <= L) & (Y >= 0) & (Y <= B)
        S = np.where(brett, 0.0, LUFT)
        polys = bahnen.maske_zu_polygonen(teil, rs, min_flaeche=1.0)
        kanal_m, steg_m, stege = np.zeros_like(teil), np.zeros_like(teil), []
        self.zu_brett, self.zu_teil = self.abbildung(dz, px, py)
        self.leer = self.hohl(tri, rs, teil, H) if p.get('wenden') and not unten else None          # (what the side below has taken away already, from the board's underside upwards)
        if cut:
            platte = p.get('unterlage') == 'platte'
            boden = -(Tmin - cut.get('haut', .5)) if cut['halten'] == 'haut' else -(Tmax + .1) if platte else -Tmin          # (the black bed is never cut into: right through only on a spoil board)
            kanal_m = brett & ~teil & bahnen.scheibe_um(teil, kanal, res)
            scheiben = []
            if not WIE and cut['halten'] == 'stege':
                weg, scheiben = self.scheiben(brett & ndimage.binary_fill_holes(teil) & ~teil & ~kanal_m, rs, res, -boden)
                kanal_m |= weg
                self.frei_m = weg
            S[kanal_m] = boden
            if self.leer is not None:          # (over a hollow the skin has nothing under it: it is left thicker there; a hole goes clean through into the hollow)
                aussen = ~ndimage.binary_fill_holes(teil)
                ueber = kanal_m & (self.leer > .05)
                self.folie = bool((ueber & aussen).any())
                S[ueber] = np.minimum(np.where(aussen, np.maximum(boden, -Tmin + self.leer + (HAUT_FREI if self.gruppe in ('holz', 'kunststoff') else MT.START[self.gruppe]['haut'] + .1)), np.maximum(boden, -Tmin + self.leer - .3)), 0)[ueber]
            loch = np.zeros_like(teil) if WIE else ndimage.binary_fill_holes(teil) & ~teil
            for q in self.stege(polys, kanal, D, scheiben):
                lang = np.abs((X - q['x']) * q['tx'] + (Y - q['y']) * q['ty']) <= q['breite'] / 2.0
                quer = np.abs((X - q['x']) * -q['ty'] + (Y - q['y']) * q['tx']) <= kanal + .5
                m = kanal_m & lang & quer & (loch if q['innen'] else ~loch)          # (a tab beside the part never stands in a hole that happens to lie close behind the edge)
                auf = -Tmin + (self.leer[m] if self.leer is not None else 0) + q['hoehe']
                S[m] = np.maximum(S[m], auf) if (steg_m & m).any() else np.minimum(auf, 0)
                steg_m |= m
                stege.append(q)
            kanal_m &= ~steg_m
            S[teil] = top[teil]
        elif self.selbst:          # (what is new lies inside its top; everything else stays as it is)
            self.flaeche_m = ndimage.binary_fill_holes(teil)
            S[neu_daran(top + H, self.flaeche_m, H, res)] = np.minimum(np.nan_to_num(top, nan=-H), 0.0)[neu_daran(top + H, self.flaeche_m, H, res)]
            boden = float(S[brett].min())
        else:
            boden = float(np.nanmin(top))
            S[teil & brett] = np.minimum(top[teil & brett], 0.0)
            if unten:          # (over the part's edge, as far as the cut-out from above will reach, and over holes it goes on as deep as beside them: no rest is left standing, and the holes come from above)
                d_oben = max([self.wz[i]['d'] for i in p.get('oben') or [] if i in self.wz] or [D])
                nah = ndimage.distance_transform_edt(~teil, return_distances=False, return_indices=True)
                weiter = brett & ~teil & (ndimage.binary_fill_holes(teil) | bahnen.scheibe_um(teil, kanalbreite(d_oben, H) + .5, res))
                S[weiter] = np.minimum(top[tuple(nah)], 0.0)[weiter]
        g = job.WINKEL_ABSTAND + dmax / 2
        self.versatz = [float((p.get('spannt') or {}).get(k) or 0) for k in ('x', 'y')] if self.selbst else [0.0, 0.0]          # (where its corner lies from anchor 1)
        self.grenzen = self.flaeche_m & (X + self.versatz[0] >= job.X_MIN_MITTE) & (Y + self.versatz[1] >= job.Y_MIN_MITTE) & (X + self.versatz[0] <= job.X_MAX_MITTE) & (Y + self.versatz[1] <= job.Y_MAX_MITTE) if self.selbst else None if self.lagen else ((X >= g) & (Y >= g) & (X <= min(job.X_MAX_MITTE, L + D)) & (Y <= min(job.Y_MAX_MITTE, B + D)) & (X >= job.X_MIN_MITTE) & (Y >= job.Y_MIN_MITTE))
        if self.lagen:
            self.grenzen, self.versatz = self.lagen_masken(X, Y, L, B, D, dmax, S < -.05, kanal_m, teil, res)
        tiefe = self.reicht(-float(np.min(np.where(brett, S, 0.0))), Tmin - H if offen else 0)
        self.__dict__.update(L=L, B=B, Tmin=Tmin, Tmax=Tmax, Lp=Lp, Bp=Bp, H=H, px=px, py=py, dz=dz, D=D, kanal=kanal, rand=rand, hinten=hinten, frei=(frei_x, frei_y), rs=rs, res=res, X=X, Y=Y, S=S, top=top, teil=teil,
                             brett=brett, polys=polys, kanal_m=kanal_m, steg_m=steg_m, stege_da=stege, boden=boden, tiefe=tiefe, R=np.where(brett, 0.0, LUFT))
        if offen:          # (whole thousandths: clearing goes to a height with four digits, and a floor a hair above that was never reached, e.g. a field at 19.5333)
            S[:] = np.round(S, 3)
        self.tuerme(guss, S, top, teil, X, Y)
        self.vorher(guss.get('vorher'))
        self.innen, self.SZ, self.SF, self.t3 = teil, S, S.copy(), tri          # (SF: the part with its letters and broken edges; the flat bits know nothing of them)
        if cut and not WIE:
            # the rows see the channel outside the part as high as the part's edge beside it: else each one dives down the whole channel at its end, deep along the wall, slowly and for nothing
            # (the cut-out comes there anyway, level by level)
            self.innen = ndimage.binary_fill_holes(teil)
            nah = ndimage.distance_transform_edt(~teil, return_distances=False, return_indices=True)
            self.SZ = np.where(brett & ~self.innen, np.maximum(S, S[tuple(nah)]), S)
        lage.update(x=round(px, 2), y=round(py, 2), drehung=round(dz % 360, 2))
        if cut and cut['halten'] == 'stege' or stege:
            cut['stege'] = [dict(zip(('x', 'y'), (round(v, 2) for v in self.zu_teil(q['x'], q['y']))), breite=round(q['breite'], 1), hoehe=round(q['hoehe'], 2)) for q in stege]

    def tuerme(self, guss, S, top, teil, X, Y):
        """three small towers in the waste, found again with the 3D probe every time the board is laid down anew: the first job mills a ring round each, their tops stay the board's own"""
        self.ringe = []
        t = guss.get('tuerme')
        if not t:
            return
        for x, y in t['orte']:
            d = np.hypot(X - x, Y - y)
            ring = (d <= t['ring'] / 2) & (d > t['d'] / 2)
            if guss['nr'] == 1:
                S[ring] = -t['tief']
                teil |= d <= t['ring'] / 2
                top[d <= t['ring'] / 2] = S[d <= t['ring'] / 2]
            else:
                self.ringe.append(dict(art='feld', seite='oben', tiefe=t['tief'], pol=[[[[round(x + q * math.cos(a * math.pi / 24), 3), round(y + q * math.sin(a * math.pi / 24), 3)] for a in range(48)] for q in (t['ring'] / 2, t['d'] / 2)]]))

    def vorher(self, v):
        """what the job before has left: the field lies lower already, and where it was poured the resin stands a little proud"""
        self.marken = []
        if not v:
            return
        hin = lambda l: [[[[round(float(a), 3), round(float(b), 3)] for a, b, _ in self.zum_brett([[x, y, 0.0] for x, y in r])] for r in q] for q in l]
        self.marken = [dict(art='feld', seite='oben', tiefe=round(self.Tmin - v['hoch'] - auf, 3), pol=hin(l)) for l, auf in ((v['feld'], .1), (v['nass'], v['ueber'])) if l and self.Tmin - v['hoch'] - auf > .02]
        self.marken += self.ringe
        self.holz_da = dict(self.holz_da, fehlt=[*(self.holz_da.get('fehlt') or []), *self.marken])
        self.R = np.minimum(self.R, holz(dict(L=self.L, B=self.B, T_min=self.Tmin, fehlt=self.marken), self.X, self.Y)[0])

    def boeden(self):
        """the heights that are worth a floor of their own, from the top down"""
        z, n = np.unique(self.S[self.teil & self.brett], return_counts=True)
        gross = [float(v) for v, m in zip(z, n) if m * self.res ** 2 > 4]
        out = []
        for v in sorted(gross, reverse=True):
            if not out or out[-1] - v > .04:
                out.append(v)
        return [*out[:-1], float(self.S[self.teil & self.brett].min())] if out else [float(self.S[self.brett].min())]

    def reicht(self, tiefe, ab=0):
        """are the bits long enough for the deepest place? ab: so much the whole field lies lower than the board's raw top"""
        for o in self.ops:
            w = None if o['art'] in (*ZIER, 'rundungen', 'kerben') else self.wz[o['werkzeug']]          # (the ball only goes where it can: cam_kugel)
            if w and tiefe - ab > w['l'] - 1.0 + 1e-6:
                raise PlanFehler('%s: Der %s-mm-Fräser reicht nur %s mm tief, gebraucht werden %s mm.' % (o['name'], komma(w['d'], 1), komma(w['l'] - 1, 1), komma(tiefe - ab, 1)))
        return tiefe - ab

    def durch(self):
        """right through on the spoil board: as deep as it takes to come free everywhere, and no deeper. The height is touched off at one spot, and the MDF is not flat: where it lies lower than there a
        skin would stay. So that spot is settled here already, and the floor of the cut after the measured map. Not measured: a few tenths, as uneven as such a board usually is"""
        self.P = self.mdf = None
        if WIE or not self.cut or self.cut['halten'] == 'haut' or self.plan.get('unterlage') != 'platte' or not self.kanal_m.any():
            return
        aussen, m = self.kanal - self.D / 2, self.plan.get('mdf') or {}
        self.P = self.antasten(self.R, {'': dict(g1_min=(self.px - aussen, self.py - aussen), g1_max=(self.px + self.Lp + aussen, self.py + self.Bp + aussen))})
        unter, hoch = .1 + UNEBEN, UNEBEN
        if m.get('punkte') and self.P:
            H, k = hoehenkarte.hoehe_fn(m), np.zeros_like(self.kanal_m)
            n = max(1, int(2 / self.res))
            k[::n, ::n] = True
            hier, (vx, vy) = self.kanal_m & self.zone if self.lagen else self.kanal_m, (self.lage_da['x'], self.lage_da['y']) if self.lagen else (0, 0)          # (the map counts from anchor 1)
            k = hier & k if (hier & k).any() else hier
            u = np.array([H(x + vx, y + vy) for x, y in zip(self.X[k], self.Y[k])]) - H(self.P[0] + vx, self.P[1] + vy)
            unter, hoch = .1 + max(0.0, -float(u.min())), float(u.max())
        neu = -(self.Tmax + round(unter, 2))
        for F in (self.S, self.SZ, self.SF):          # (one and the same array twice, sometimes: what is changed is not found again)
            F[F == self.boden] = neu
        self.boden, self.tiefe = neu, self.reicht(-float(np.min(np.where(self.brett, self.S, 0.0))))
        self.mdf = dict(unter=round(unter, 2), bis=round(max(0.0, unter + self.Tmax - self.Tmin + hoch), 2), karte=bool(m.get('punkte')))

    def antasten(self, R, infos):
        """where the height is touched off: on wood that is there and that nothing cuts"""
        h, _, acht = holz(self.holz_da, self.X, self.Y)
        weg = ~self.flaeche_m | (np.nan_to_num(self.top, nan=-9.0) < -.02) | (self.S < -.001) if self.selbst else self.teil          # (a thing that is there is probed on its own level top)
        R = np.where(self.kanal_m | self.steg_m | weg | (self.brett & (h < -.001)) | acht | (~self.tastbar() if self.lagen else False), -1.0, R)
        brand, nah = [q.centroid for z in self.zier.values() for q in z.get('brand', [])], []
        if self.P:          # (the cut has been reckoned from this spot: it stays there)
            nah.append((self.P, (5, 8)))
        if brand:          # (a thin board is never quite flat: what the laser is to be sharp on is probed beside it, exactly where the writing goes)
            nah.append(((np.mean([q.x for q in brand]), np.mean([q.y for q in brand])), range(20, 200, 6)))
        for (x, y), weiten in nah:
            weg = np.hypot(self.X - x, self.Y - y)
            P = next((q for q in (job.antaststelle(np.where(weg > um, -1.0, R), self.rs, self.brett, infos) for um in weiten) if q), None)
            if P:
                return P
        return job.antaststelle(R, self.rs, self.brett, infos)

    def gegenlage(self, lage, seite, B):
        """where the part lies when the board is turned over its long edge: what was behind comes to the front, left stays left"""
        tri, dz = hoehenfeld.ausrichten(self.tri, GEGEN[seite], lage.get('drehung'))
        r = hoehenfeld._rx(180) @ hoehenfeld._rz(dz) @ hoehenfeld._DREHUNG[GEGEN[seite]] @ hoehenfeld._DREHUNG[seite].T
        return dict(x=float(lage['x']), y=B - float(lage['y']) - float(tri[:, :, 1].max()), drehung=round(math.degrees(math.atan2(r[1, 0], r[0, 0])) % 360, 6))

    def hohl(self, tri, rs, teil, H):
        """how high over the board's underside the part begins: nothing where it lies on, more where the side below was milled. Beside the part and in its holes as high as next to them (geometrie, unten)"""
        _, bot = hoehenfeld.rastern(tri, rs.gx0, rs.gy0, rs.res, rs.nx, rs.ny)
        leer = np.maximum(np.nan_to_num(bot + self.plan['brett']['T_min'], nan=0.0), 0)
        nah = ndimage.distance_transform_edt(~teil, return_distances=False, return_indices=True)
        return np.where(teil, leer, leer[tuple(nah)])

    def abbildung(self, dz, px, py):
        """part frame (this side up, not turned, lowest corner at 0) <-> board"""
        t, _ = hoehenfeld.ausrichten(self.tri, self.plan['seite'], 0)
        xy = t.reshape(-1, 3)[:, :2]
        c, s = math.cos(math.radians(dz)), math.sin(math.radians(dz))
        mx, my = float((xy[:, 0] * c - xy[:, 1] * s).min()), float((xy[:, 0] * s + xy[:, 1] * c).min())
        hin = lambda x, y: (x * c - y * s - mx + px, x * s + y * c - my + py)
        her = lambda x, y: ((x - px + mx) * c + (y - py + my) * s, -(x - px + mx) * s + (y - py + my) * c)
        return hin, her

    def scheiben(self, m, rs, res, tief):
        """In a wide hole the channel leaves a disc that hangs on nothing: loose already while the next steps run past it. What is quickly cleared goes to dust with the hole -> (its cells, a place in each disc that stays
        and wants tabs of its own)"""
        weg, bleibt = np.zeros_like(m), []
        w = self.wz[next((o for o in self.ops if o['art'] == 'schruppen'), self.cut)['werkzeug']]
        l, n = ndimage.label(m)
        for k, e in enumerate(ndimage.find_objects(l), 1):
            q = l[e] == k
            mm2 = float(q.sum()) * res * res
            if mm2 < KLEIN or mm2 * tief / (.4 * w['d'] * w['ap'] * w['f'] * .6) < SCHNELL_WEG:
                weg[e] |= q
            else:
                j, i = np.unravel_index(int(np.argmax(ndimage.distance_transform_edt(np.pad(q, 1)))), (q.shape[0] + 2, q.shape[1] + 2))
                bleibt.append((float(rs.xs[e[1].start + i - 1]), float(rs.ys[e[0].start + j - 1])))
        return weg, bleibt

    def stege(self, polys, kanal, D, scheiben=()):
        """the tabs on the middle line of the channel; without a list of the owner's, vibemill's own spacing"""
        soll, out = self.cut.get('stege'), []
        ringe = [q.buffer(kanal / 2.0).exterior for q in polys]
        # (round a disc in a wide hole: the middle line of the channel in there)
        innen = [r for s in map(Point, scheiben) for q in polys for h in q.interiors if shapely.Polygon(h).covers(s) for p in bahnen._polys(shapely.Polygon(h).buffer(-kanal / 2.0)) if p.covers(s) for r in [p.exterior]]
        if self.cut['halten'] == 'haut' and not soll:
            return []
        if soll is None:
            # thick hard wood tears a small tab: a third of its height, at most 7.5 mm high and long (e.g. for 21.6 mm of Massaranduba)
            dick = 0.0 if WIE else float(self.plan['brett']['T_min'])
            # (as long as it says is what stays standing: the bit keeps out of all of it. vibemill adds the bit's width, which cut through twice as much)
            hoch, lang = (1.5, 6.0) if dick < 10 else (round(min(7.5, .35 * dick), 1), round(min(7.5, max(6.0, .35 * dick)), 1))
            if self.gruppe != 'holz':          # (a millimetre of metal holds more than seven of wood, and has to be sawn off and filed)
                hoch, lang = MT.START[self.gruppe]['steg']
                hoch = round(max(.25, min(hoch, .4 * dick)), 2)
            orte = [(ring, ring.length * (k + .5) / n, 4.0 + D if WIE else lang, hoch) for ring in ringe for n in [int(min(8, max(3 if WIE or ring.length > (12 if self.gruppe == 'holz' else 18) * lang else 2, round(ring.length / 70.0))))] for k in range(n)]          # (round a very small part three would touch each other)
            if not WIE:
                orte = [self.gerade(q, D, len(orte)) for q in orte]
            if not WIE and (self.holz_da.get('fehlt') or self.holz_da.get('umriss')):
                orte = self.wo_holz_ist(orte, kanal)
            orte += [self.gerade((ring, ring.length * (k + .5) / n, lang, hoch), D, n) for ring in innen for n in [2 if ring.length < 60 else int(min(6, max(3, round(ring.length / 70.0))))] for k in range(n)]
        else:
            orte = []
            for s in soll:
                q = Point(*self.zu_brett(s['x'], s['y']))
                ring = min(ringe + innen, key=lambda r: r.distance(q))
                orte.append((ring, ring.project(q), float(s['breite']), float(s['hoehe'])))
        for ring, d, breite, hoehe in orte:
            a, b = ring.interpolate(d), ring.interpolate(d + .5)
            if a.distance(b) < 1e-9:
                b = ring.interpolate(.5)
            tl = math.hypot(b.x - a.x, b.y - a.y) or 1.0
            out.append(dict(x=a.x, y=a.y, tx=(b.x - a.x) / tl, ty=(b.y - a.y) / tl, breite=breite, hoehe=hoehe, innen=any(ring is r for r in innen)))
        return out

    def gerade(self, ort, D, zahl):
        """a tab stands where the outline runs straight, never in a corner: the bit would not get behind it there, and no saw either. It moves a third of the way to the next one at most"""
        ring, d, breite, hoehe = ort
        L = ring.length
        n = max(24, int(L))
        p = shapely.get_coordinates(shapely.line_interpolate_point(ring, np.arange(n) * L / n))
        t = np.arctan2(*(np.roll(p, -1, axis=0) - p).T[::-1])
        knick = np.abs((t - np.roll(t, 1) + math.pi) % (2 * math.pi) - math.pi)
        k = max(1, int(math.ceil((breite / 2 + D / 2 + 1) * n / L)))
        dreht = np.convolve(np.concatenate([knick[-k:], knick, knick[:k]]), np.ones(2 * k + 1), 'valid')
        weit = np.abs((np.arange(n) * L / n - d + L / 2) % L - L / 2)
        kosten = np.where(weit <= max(1.0, .35 * L / max(1, zahl)), 20 * dreht + weit, np.inf)
        return ring, float(np.argmin(kosten)) * L / n, breite, hoehe

    def wo_holz_ist(self, orte, kanal):
        """a tab holds nothing where the board has a hole beside the part: each one moves along the outline to the nearest place with wood on the other side of the channel"""
        out = []
        for ring, d, breite, hoehe in orte:
            s = np.arange(0, ring.length, 2.0)
            p, q = (np.array([ring.interpolate(float(v) % ring.length).coords[0] for v in s + w]) for w in (0.0, .5))
            t = (q - p) / np.maximum(1e-9, np.hypot(*(q - p).T))[:, None]
            aussen = shapely.Polygon(ring)
            gut = np.ones(len(s), bool)
            for weg in (kanal / 2 + 2, kanal / 2 + 5):
                r = p + np.column_stack([t[:, 1], -t[:, 0]]) * weg
                innen = enthaelt(aussen, r[:, 0], r[:, 1])
                r[innen] = (p - np.column_stack([t[:, 1], -t[:, 0]]) * weg)[innen]
                h, unten, _ = holz(self.holz_da, r[:, 0], r[:, 1])
                gut &= (h > -.05) & ~unten
            halb = int(math.ceil(breite / 4))          # (the whole length of the tab wants wood behind it)
            breit = np.array([gut[(np.arange(i - halb, i + halb + 1)) % len(gut)].all() for i in range(len(gut))]) if len(gut) else gut
            da = [v for r2, v, *_ in out if r2 is ring]
            weit = lambda a, b: min(abs(a - b), ring.length - abs(a - b))
            wahl = [v for v, ok in zip(s, breit) if ok and all(weit(v, w) > 1.5 * breite for w in da)]
            if wahl:
                out.append((ring, float(min(wahl, key=lambda v: weit(v, d))), breite, hoehe))
            elif not breit.any():          # (no wood anywhere round it: the check says that it holds on nothing)
                out.append((ring, d, breite, hoehe))
        return out

    # ---- the steps, each with vibemill's own path functions
    def bahnen(self):
        rs, S, R, res, G = self.rs, self.S, self.R, self.res, self.grenzen
        rest, wand = R.copy(), R.copy()          # what stands at best after the steps so far (for the corners) · the same without the rows, which leave a strip along a wall
        grob_rest = job.AUFMASS + 1.0
        fertig = False
        for i, o in enumerate(self.ops):
            melde('Wege: ' + o['name'], (.05 + .15 * i / len(self.ops)) if self.voll else (.1 + .4 * i / len(self.ops)))
            if o['art'] in ZIER:
                z = self.zier.get(o['id'])
                if z and o['art'] == 'beschriften' and o['wie'] == 'laser':
                    z['elemente'] = self.brenne(o)
                    o['_teile'], o['_titel'] = [('Beschriften', None)] if z['elemente'] else [], 'Beschriften mit dem Laser'
                else:
                    o['_teile'] = self.schneide(o) if o['art'] == 'beschriften' else self.kanten(o, np.minimum(rest, wand))
                    o['_titel'] = o['name']
                continue
            w, a, teile = self.w(o), o['art'], []
            r = w['d'] / 2
            um = self.brett & (bahnen.scheibe_um(self.teil, r + res, res) if self.cut else self.brett)
            if a == 'schruppen' and self.offen:          # (one floor after the other, the field first: each to its own height, for nothing goes over them again)
                teile = [('Schruppen', bahnen.schruppen(np.maximum(S, z), rs, w, G, R, w['ap'], o['aufmass'], ueberlapp=round(o['ae'] / w['d'], 3))[0]) for z in self.boeden()]
                titel, grob_rest = 'Feld eben, Taschen ausräumen', o['aufmass'] + .3
                for _, b in teile:
                    self.gefraest(b, w, wand)
                rest = np.minimum(rest, wand)
            elif a == 'schruppen':
                Rampe.raeumt = True
                # (in a wide hole that is cleared altogether nobody comes after it: there it goes to the very bottom, and a little into what the cut-out will widen)
                b, _ = bahnen.schruppen(np.where(bahnen.scheibe_um(self.frei_m, .8, res) & (S <= self.boden + 1e-6), S - o['aufmass'] - .01, S) if self.frei_m is not None and self.frei_m.any() else S, rs, w, G, R, w['ap'], o['aufmass'], ueberlapp=round(o['ae'] / w['d'], 4))
                Rampe.raeumt = False
                teile, titel = [('Schruppen', b)], 'Schruppen (Aufmaß %.1f mm)' % o['aufmass']
                if not WIE:
                    self.gefraest(b, w, wand)
                    rest = np.minimum(rest, wand)
                grob_rest = o['aufmass'] + w['ap'] + .05
            elif a == 'schlichten':
                if not WIE:
                    um = self.zu_tun(w, um, wand)
                if self.ball:          # (what slopes is the ball's)
                    CL = bahnen.cl_flach(self.SZ, r + .6 * res, res)
                    um = um & ndimage.binary_dilation(ndimage.maximum_filter(CL, 3) - ndimage.minimum_filter(CL, 3) < .012, np.ones((3, 3)))
                Rampe.hoch_soll = self.nach_grob() + .12          # (so much the clearing may have left)
                b, _ = bahnen.schlichten_raster(self.SZ, rs, w, G, um, R, o['ae'], o.get('richtung') or 'x')
                teile, titel = [('Schlichten Zeilen', b)], 'Schlichten, Zeilen längs %s, Abstand %.2f mm' % ((o.get('richtung') or 'x').upper(), o['ae'])
                if o['ae'] > .8:          # wide rows leave a strip along a wall across them: one lap along the edge of every flat floor
                    teile += [('Raender', q) for q in self.raender(w, um, R)]
                elif not WIE:          # (and a floor narrower than the rows are apart could lie between two of them)
                    schmal = um & ~bahnen.scheibe_um(ndimage.distance_transform_edt(um) * res > o['ae'] / 2, o['ae'] / 2 + res, res)
                    teile += [('Raender', q) for q in self.raender(w, schmal, R)] if schmal.any() else []
                Rampe.hoch_soll = None
                rest, fertig = np.minimum(rest, self.bestens(w, um)), True
            elif a == 'waende':
                wo = self.brett & (self.teil if WIE else self.innen | self.winkel(w)) if self.cut else self.brett
                b = bahnen.waende(S, rs, w, G, wo, R, o['ap'])[0] if WIE else self.runden(w, o['ap'], wo, wand, grob_rest)
                teile, titel, rest = [('Waende schlichten', b)], 'Wände', np.minimum(rest, wand)
            elif a == 'rundungen':
                steht = np.minimum(rest, wand)
                Rampe.hoch_soll = min(1.6, self.nach_grob() + .12)
                teile, titel = self.rundungen(o, w, steht), 'Rundungen und Schraegen, Bahnabstand %.2f mm' % o['ae']
                Rampe.hoch_soll = None
                rest, wand = np.minimum(rest, steht), np.minimum(wand, steht)
            elif a == 'kerben':
                steht = np.minimum(rest, wand)
                teile, titel = self.kerben(o, w, steht), 'Schraege Nuten und Senkungen, je Bahn %.2f mm' % o['ap']
                rest, wand = np.minimum(rest, steht), np.minimum(wand, steht)
            elif a == 'ecken':
                teile, titel = self.ecken(o, w, rest, wand, .15 if fertig else grob_rest, i), 'Ecken nacharbeiten mit %s mm' % komma(w['d'], 1)
                rest = np.minimum(rest, wand if self.offen else self.bestens(w, um))          # (offen: what it has really taken. A slit hardly wider than the bit has no room for a lap, the next thinner one has)
            else:
                b, k = self.ausschneiden(w, w['ap']) if self.genau_moeglich() else bahnen.freischneiden(S, rs, w, G, self.polys, R, w['ap'], self.boden, kanal=self.kanal)
                teile = [('Freischneiden', b)]
                titel = 'Freischneiden bis Z %.2f (%s)' % (self.boden, 'Haltestege' if o['halten'] == 'stege' else 'Haut 0,5 mm' if o.get('haut', .5) == .5 else 'Haut %s mm' % komma(o['haut']))
                if not k.get('alle_in_grenzen', True) and not self.lagen:
                    self.funde.append(fund('stopp', 'Ein Stück vom Rand liegt außerhalb der Fräse. Schieb das Teil weiter in die Mitte.', op=o['id'], wege=[SUCHEN], kenn='rand'))
            o['_teile'], o['_titel'] = [(t, b) for t, b in teile if any('X' in q and 'Y' in q for _, q in b.befehle)], titel          # (a lap that has shrunk to a point is no lap; vibemill's writer refuses it)
            if not o['_teile'] and not self.neu and not self.nr:
                self.funde.append(fund('hinweis', 'Für „%s“ gibt es hier nichts zu tun.' % o['name'], op=o['id'], kenn='leer:' + o['id']))
        if self.neu:          # (a part without pockets needs no lap along walls: the proposal has no idle step)
            self.ops = [o for o in self.ops if o['_teile']]
            self.plan['operationen'] = list(self.ops)
        self.steht = np.minimum(rest, wand)

    def zu_tun(self, w, um, steht):
        """where the bit has something to take when it runs its rows. (Over the board's own surface they would run for minutes, graze its high spots and make nothing better)"""
        noetig = ndimage.binary_dilation(self.da(steht, self.bestens(w, um, self.SZ)), np.ones((3, 3))) & self.brett          # (with the rim of what is left)
        return um & (bahnen.cl_flach(self.SZ, w['d'] / 2 + .6 * self.res, self.res) < bahnen.cl_flach(np.where(noetig, steht, LUFT), w['d'] / 2, self.res) - .02)

    def da(self, steht, soll):
        """where wood still has to go. (a line of single cells along a wall is the grid, not wood; two cells side by side are a strip that really stands)"""
        return ndimage.binary_opening((steht - soll > .02) & self.brett, np.ones((2, 2)))

    def gefraest(self, b, w, h):
        """the wood after a clearing path, from the path itself, into h. (vibemill keeps a map of its own, R; it takes a hole too small to be given a lap for cleared, and that is where the
        finishing rows then dropped in)"""
        c = max(self.res, .25)
        rs, n = self.rs, (int(math.ceil(self.rs.ny * self.res / c)), int(math.ceil(self.rs.nx * self.res / c)))
        je, pos = {}, [None, None, None]
        for cmd, p in b.befehle:
            neu = [p.get(k, v) for k, v in zip('XYZ', pos)]
            if cmd == 'G1' and None not in pos and abs(neu[2] - pos[2]) < 1e-6:
                je.setdefault(neu[2], []).append((*pos[:2], *neu[:2]))
            pos = neu
        j, i = (np.minimum((np.arange(m) * self.res / c + 1e-9).astype(int), k - 1) for m, k in ((rs.ny, n[0]), (rs.nx, n[1])))
        unten = np.zeros(n)
        for z in sorted(je, reverse=True):
            s = np.array(je[z])
            k = np.maximum(1, np.ceil(np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]) / (c / 2)).astype(int))
            t, q = (np.concatenate([np.arange(m) for m in k]) + .5) / np.repeat(k, k), np.repeat(s, k, axis=0)
            m = np.ones(n, bool)
            m[tuple(np.clip(((q[:, a] + (q[:, a + 2] - q[:, a]) * t - o) / c).astype(int), 0, g - 1) for a, o, g in ((1, rs.gy0, n[0]), (0, rs.gx0, n[1])))] = False
            unten[ndimage.distance_transform_edt(m) * c <= w['d'] / 2 + c / 4] = z
        np.minimum(h, unten[np.ix_(j, i)], out=h)

    def bestens(self, w, wo, S=None):
        """the surface this bit leaves when it does all it can inside `wo`"""
        r, res = w['d'] / 2, self.res
        CL = bahnen.cl_flach(self.S if S is None else S, r + .6 * res, res)
        return -bahnen.cl_flach(np.where(wo & self.grenzen, -CL, LUFT), r, res)

    def raender(self, w, um, R):
        r, res = w['d'] / 2, self.res
        CL = np.round(bahnen.cl_flach(self.SZ, r + .6 * res, res), 3)
        eben = ndimage.maximum_filter(CL, 3) - ndimage.minimum_filter(CL, 3) < .002
        werte, zahl = np.unique(CL[um & self.grenzen & eben], return_counts=True)
        out = []
        for z, n in zip(werte, zahl):
            if len(out) < 40 and n * res * res > (.5 if WIE else .1) and z < -.05:
                b, _ = bahnen.waende(self.SZ, self.rs, w, self.grenzen, um & (np.abs(CL - z) < .004), R, 1000.0)
                out.append(b)
        return out

    def alles_eben(self):
        """is every surface of the part level? Then rows far apart leave it exactly as smooth as close ones, in a third of the time"""
        spanne = ndimage.maximum_filter(self.S, 3) - ndimage.minimum_filter(self.S, 3)
        t = self.teil & self.brett
        return float((t & (spanne < .04 * self.res)).sum()) > .995 * max(1, float((t & (spanne < max(.3, 4 * self.res))).sum()))          # (what is steeper is a wall)

    def winkel(self, w):
        """nooks in the outline the cut-out's bit does not get into: the thin bit clears them with the walls (the rows do not come there)"""
        S = np.where(self.kanal_m, self.boden, self.S) if self.leer is not None else self.S          # (a step in the channel's floor, over a hollow below, is no nook)
        eng = self.kanal_m & (self.bestens(self.wz[self.cut['werkzeug']], self.brett, S) - S > .3)
        eng = ndimage.binary_opening(eng, iterations=max(1, int(round(.2 / self.res))))
        return bahnen.scheibe_um(eng, w['d'] / 2 + .4, self.res) if eng.any() else eng

    def runden(self, w, ap, wo, steht, boden):
        """Along every wall inside `wo`, one depth at a time and only where wood still stands: round the pocket, then round what lies deeper in it, down to the last hole. Where a lap leaves a
        core because no bit has been in there yet, laps further in; where a hole has no room for a lap, straight down in its middle. After it no row has to take more than the floor.
        (vibemill's own lap, bahnen.waende, goes over everything on every level, in air too, and enters a hole in a pocket's floor at whatever depth it finds there.)
        steht: the wood as it is, changed here. boden: so much may be left on a floor for the rows"""
        r, res, rs, ok = w['d'] / 2, self.res, self.rs, wo & self.grenzen
        CL = bahnen.cl_flach(self.S, r + .6 * res, res)
        b, tief = bahnen.Bahn(w, rs, self.R), float(np.min(np.where(ok, CL, np.inf)))
        ebenen = list(dict.fromkeys([float(z) for z in np.round(np.arange(-ap, tief - 1e-9, -ap), 4)] + [round(tief, 4)])) if tief < -.05 else []
        fein, s = self.bestens(w, wo), .4 * w['d']
        genau = self.genau_moeglich()
        if genau:          # (what else than the part's own walls keeps the bit off: tabs, the board, the end of the travel)
            CLo, CLw, gemerkt = bahnen.cl_flach(np.where(self.teil, LUFT, self.S), r + .6 * res, res), ndimage.minimum_filter(CL, 3), {}

        def auf_mass(q, z):
            if not genau:
                return [q.simplify(.01, preserve_topology=True)]
            m = (CLo <= z + 1e-6) & ok
            k = int(m.sum())
            if k not in gemerkt:
                gemerkt[k] = shapely.union_all(bahnen.maske_zu_polygonen(m, rs) or [shapely.Polygon()])
            return self.genau(q, z, r, gemerkt[k])

        def fenster(ring):
            x0, y0, x1, y1 = ring.bounds
            (i0, j0), (i1, j1) = rs.zelle(x0 - r - res, y0 - r - res), rs.zelle(x1 + r + res, y1 + r + res)
            return np.s_[j0:j1 + 1, i0:i1 + 1]

        def band(ring):          # the cells this lap sweeps, in their window
            f = fenster(ring)
            X, Y = np.meshgrid(rs.xs[f[1]], rs.ys[f[0]])
            return f, enthaelt(ring.buffer(r, quad_segs=8), X, Y)

        def runde(ring, f, m, z):          # down to z in steps of ap, from the wood that stands in its way
            h = steht[f][m & (self.S[f] <= z + .02)]          # (only what is to go: a lap right along the wall has cells of the wall itself under it, and those stand for ever)
            oben = float(h.max()) if h.size else z
            if oben <= z + .02:
                return
            n = max(1, int(math.ceil((oben - z) / ap - .05)))
            for k in range(1, n + 1):
                zz = z if k == n else round(oben - (oben - z) * k / n, 4)
                L = ring.length
                p = shapely.get_coordinates(shapely.line_interpolate_point(ring, np.linspace(0, L, max(8, int(math.ceil(L / .1))), endpoint=False)))
                i, j = (np.clip(((p[:, q] - o) / res).astype(int), 0, g - 1) for q, o, g in ((0, rs.gx0, rs.nx), (1, rs.gy0, rs.ny)))
                hoch = np.min([(CLw if genau else CL)[np.clip(j + dj, 0, rs.ny - 1), np.clip(i + di, 0, rs.nx - 1)] for dj in (-1, 0, 1) for di in (-1, 0, 1)], axis=0)
                if (hoch <= zz + 1e-6).all():          # (level all the way: the ring as it is, from the point next to the bit)
                    pfad = [(x, y, zz) for x, y in bahnen._ring_punkte(ring, b.pos[:2] if b.pos and b.pos[0] is not None else None)]
                else:          # (it climbs over a tab or along a slope)
                    pts, cl, _ = bahnen._abtasten(ring, CLw if genau else CL, rs)
                    pfad = [tuple(q) for q in bahnen._vereinfachen(bahnen._treppe(np.column_stack([pts, np.maximum(zz, cl)])))]
                b.anfahren(*pfad[0])
                b.linie(pfad[1:])
            steht[f] = np.where(m, np.minimum(steht[f], np.maximum(z, self.S[f])), steht[f])

        def ringe(q):
            q = orient(q, 1.0)
            return [g for g in (q.exterior, *q.interiors) if g.length >= 1.0]
        reihe, vorher, zahl = [], [], -1          # every level's regions, each knowing the one it lies in; a region that does not change is the same object
        # a floor between two levels gets a lap at its own height: else a thin ledge stays along its walls where no row comes close enough
        flach = np.round(np.where(ok & (ndimage.maximum_filter(CL, 3) - ndimage.minimum_filter(CL, 3) < .002), CL, 0.0), 3)
        werte, wie_viel = np.unique(flach[flach < -.05], return_counts=True)
        boeden = [float(v) for v, m in sorted(zip(werte, wie_viel), key=lambda p: -p[1])[:40] if m * res * res > .1 and min(abs(v - z) for z in ebenen) > .02]
        for z in sorted([*ebenen, *boeden], reverse=True):
            reg = (CL <= z + 1e-6) & ok
            if z in boeden:
                for q in bahnen.maske_zu_polygonen(reg, rs):
                    if (np.abs(flach[fenster(q.exterior)] - z) < .004).any():
                        for q in auf_mass(q, z):
                            p = q.representative_point()
                            (next((v['kinder'] for v in vorher if v['q'].covers(p)), reihe)).append(dict(q=q, kinder=[], z=[z], ringe=[(g, *band(g)) for g in ringe(q)], boden=True))
                continue
            n = int(reg.sum())
            if n != zahl:
                neu = [dict(q=q.simplify(.01, preserve_topology=True), roh=q, kinder=[], z=[]) for q in bahnen.maske_zu_polygonen(reg, rs)]
                for k in neu:
                    p = k['q'].representative_point()
                    (next((v['kinder'] for v in vorher if v['q'].covers(p)), reihe)).append(k)
                vorher, zahl = neu, n
            for k in vorher:
                k['z'].append(z)

        def ringeln(k):
            """the laps of a region, to size at its deepest level: on the first one its walls are only as high as one depth, and a step as low as that keeps the reserve"""
            if 'roh' in k:
                k['ringe'] = [(g, *band(g)) for q in auf_mass(k['roh'], k['z'][-1]) for g in ringe(q)]
            for q in k['kinder']:
                ringeln(q)
        for k in reihe:
            ringeln(k)

        def gehe(k):
            for z in k['z']:
                for g, f, m in k['ringe']:
                    runde(g, f, m, z)
                x0, y0, x1, y1 = k['q'].bounds
                (i0, j0), (i1, j1) = rs.zelle(x0, y0), rs.zelle(x1, y1)
                f = np.s_[j0:j1 + 1, i0:i1 + 1]
                kern = (CL[f] <= z + 1e-6) & ok[f] & (steht[f] > z + .02) & (steht[f] - fein[f] > boden)
                if z == k['z'][-1]:          # (what goes deeper here is cleared with its own laps, from the top)
                    kern &= fein[f] > z - .02
                if not kern.any():
                    continue
                kern = (ndimage.distance_transform_edt(~kern) * res <= r / 2) & (CL[f] <= z + 1e-6) & ok[f]
                for q in bahnen.maske_zu_polygonen(kern, bahnen.Raster(rs.gx0 + i0 * res, rs.gy0 + j0 * res, res, kern.shape[1], kern.shape[0])):
                    t, innen = 0, [q.simplify(.02, preserve_topology=True)]
                    while innen and t < 400:
                        for g in [g for p in innen for g in ringe(p)]:
                            runde(g, *band(g), z)
                        t += 1
                        innen = bahnen._polys(q.buffer(-t * s, quad_segs=8).simplify(.02, preserve_topology=True))
            for q in sorted(k['kinder'], key=lambda q: (not q.get('boden'), round(q['q'].bounds[1] / 20), q['q'].bounds[0])):
                gehe(q)
        for k in sorted(reihe, key=lambda q: (round(q['q'].bounds[1] / 20), q['q'].bounds[0])):
            gehe(k)
        self.stiche(b, w, ap, ok, steht)
        if b.befehle:
            b.hoch()
        return b

    def stiche(self, b, w, ap, ok, steht):
        """holes hardly wider than the bit (a 3.4 mm hole for an M3 screw): straight down in the middle with the plunging feed, one depth at a time, each time once round as far as the hole allows, and up
        again every bit's width for the chips"""
        r, res, rs = w['d'] / 2, self.res, self.rs
        # (a hole of 3.4 mm fits the bit of 3.175 or not, just as its middle happens to lie on the grid: with the fine one at hand every hole that might do is looked at, and the fine one decides)
        weit_, eng = bahnen.cl_flach(self.S, r + .6 * res, res), bahnen.cl_flach(self.S, r - .12 if self.genau_moeglich() else r + .06, res)
        tief, loecher, zahl = float(np.min(np.where(ok, eng, np.inf))), {}, -1
        for z in dict.fromkeys([float(v) for v in np.round(np.arange(-ap, tief - 1e-9, -ap), 4)] + [round(tief, 4)]) if tief < -.05 else ():
            da = (eng <= z + 1e-6) & ok
            n = int(da.sum())
            if n == zahl:
                continue
            zahl, (marken, _) = n, ndimage.label(da, structure=np.ones((3, 3)))
            for k, (sj, si) in enumerate(ndimage.find_objects(marken), 1):
                if max(sj.stop - sj.start, si.stop - si.start) * res > 1.4:
                    continue
                m = marken[sj, si] == k
                if any(q.simplify(.01).exterior.length >= 1.0 for q in bahnen.maske_zu_polygonen(m & (weit_[sj, si] <= z + 1e-6), bahnen.Raster(0.0, 0.0, res, m.shape[1], m.shape[0]))):
                    continue          # (a lap has been round there)
                jj, ii = np.nonzero(m)
                x, y, boden = float(rs.xs[si.start] + ii.mean() * res), float(rs.ys[sj.start] + jj.mean() * res), float(eng[sj, si][m].min())
                ort = next((p for p in loecher if math.dist(p, (x, y)) < .5), (x, y))
                loecher[ort] = min(boden, loecher.get(ort, 0.0))
        for (x, y), boden in sorted(loecher.items(), key=lambda p: (round(p[0][1] / 20), p[0][0])):
            i, j = rs.zelle(x, y)
            q = int(r / res)
            f = np.s_[max(j - q, 0):j + q + 1, max(i - q, 0):i + q + 1]
            oben = float(np.minimum(steht[f], 0.0).max())
            if oben - boden < .1:
                continue
            # (in metal it is drilling with a bit that is no drill: small bites, slowly, and up for the chips after every millimetre)
            metall = self.gruppe in ('alu', 'messing')
            n, frei, x, y = max(1, int(math.ceil((oben - boden) / (min(ap, .2) if metall else ap) - .05))), oben, round(x, 4), round(y, 4)
            b.fz = w['fz'] * (.5 if metall else 1)
            q += int(2 / res)
            g = np.s_[max(j - q, 0):j + q + 1, max(i - q, 0):i + q + 1]
            X, Y = np.meshgrid(rs.xs[g[1]], rs.ys[g[0]])
            wand = np.hypot(X - x, Y - y)[self.S[g] > boden + .05]
            um = float(wand.min()) - res / 2 - r - .03 if wand.size else 0.0
            genau = self.loch(x, y, boden, r) if self.genau_moeglich() else None
            if genau:
                x, y, um = round(genau[0], 4), round(genau[1], 4), genau[2]
                if um < .01:
                    continue
                self.gebohrt.append((x, y, r + um))
            elif self.genau_moeglich() and not (bahnen.cl_flach(self.S[g], r + .06, res)[j - max(j - q, 0), i - max(i - q, 0)] <= boden + .05):          # (no round hole: then only where it fits on the coarse grid too)
                continue
            for k in range(1, n + 1):
                z = round(oben - (oben - boden) * k / n, 4)
                if frei - z > (1.0 if metall else w['d']) + 1e-6:
                    b.hoch(bahnen.EILGANG_Z)
                    frei = z
                b.anfahren(x, y, z)
                if (.02 if genau else .04) < um < r:
                    b.linie([(x + um * math.cos(a * math.pi / 10), y + um * math.sin(a * math.pi / 10), z) for a in range(21)] + [(x, y, z)])          # (corners of 18°: it need not stop at them)
            steht[f] = np.minimum(steht[f], np.maximum(boden, self.S[f]))
        b.hoch()          # (before the feed goes back: the last bite may still be waiting)
        b.fz = w['fz']

    def ecken(self, o, w, rest, wand, grenze, i):
        """only where the bits before could not get in: down level by level to the last bit of it, and, when no step after this one does the floors, those too"""
        r, res, S = w['d'] / 2, self.res, self.S
        fein = self.bestens(w, self.brett)
        offen = (rest - fein > grenze) & (self.teil | self.kanal_m) & self.brett
        offen = ndimage.binary_opening(offen, iterations=max(1, int(round(.2 / res))))
        if not offen.any():
            return []
        nah = bahnen.scheibe_um(offen, r + .4, res) & self.brett
        spaeter = any(q['art'] == 'schlichten' and self.wz[q['werkzeug']]['d'] <= w['d'] + .01 for q in self.ops[i + 1:])
        hier = bahnen.scheibe_um(offen, .6, res)
        steht = np.where(hier, np.maximum(rest, np.minimum(wand, 0)), np.minimum(rest, 0))
        out = [('Ecken', self.runden(w, w['ap'], nah & (self.innen | self.kanal_m), steht, grenze if spaeter else .1))]
        wand[hier] = np.minimum(wand, steht)[hier]          # (elsewhere the strips along the walls still stand)
        if not spaeter and not self.offen:
            z, _ = bahnen.schlichten_raster(S, self.rs, w, self.grenzen, nah, self.R, min(.4, r / 2))
            out.append(('Ecken Zeilen', z))
        return out

    # ---- files: one per step; rows and walls of the same bit share one, as vibemill does it
    def bit(self, o):
        """the bit a step really runs with (a pointed one may have been picked here); the laser has none"""
        return (self.zier.get(o['id']) or {}).get('w') if o['art'] in ZIER else self.wz[o['werkzeug']]

    def dateien(self, aus):
        for f in aus.glob('*.nc'):          # (a pass before this one, on the coarse grid, may have had another step or another name: what it left here no checker has seen)
            f.unlink()
        nummern, fest = {}, (self.plan.get('folge') or {}).get('nummern') or {}          # (fest: the same bit has the same number in all jobs of a piece with inlays, for they are one order)
        for o in self.ops:
            if o['_teile'] and self.bit(o):
                w = self.bit(o)['id']
                nummern.setdefault(w, fest.get(w) or max([len(nummern), *fest.values(), *nummern.values()]) + 1)
        gruppen = []
        for o in self.ops:
            if not o['_teile']:
                continue
            v = gruppen[-1] if gruppen else None
            if o['art'] in ZIER:          # (all that is lasered on one height is one file: the module goes in once)
                wer = (self.bit(o) or {}).get('id') or 'laser'
                if v and v['art'] == o['art'] and v['werkzeug'] == wer and (wer != 'laser' or self.zier[o['id']]['z'] == self.zier[v['ops'][0]['id']]['z']):
                    v['ops'].append(o)
                else:
                    gruppen.append(dict(art=o['art'], werkzeug=wer, ops=[o], titel=o['_titel']))
                continue
            if v and {o['art'], v['art']} == {'waende', 'schlichten'} and v['werkzeug'] == o['werkzeug'] and len(v['ops']) == 1:
                v['ops'].append(o)
                v['titel'] += ', dann Wände' if o['art'] == 'waende' else ', dann ' + o['_titel']
                v['art'] = 'schlichten'
            else:
                gruppen.append(dict(art=o['art'], werkzeug=o['werkzeug'], ops=[o], titel=o['_titel']))
        namen, out = {}, []
        for i, g in enumerate(gruppen):
            stamm = {'beschriften': 'beschriften_laser' if g['werkzeug'] == 'laser' else 'beschriften', 'fase': 'kanten_brechen'}.get(g['art'], g['art'])
            if stamm in namen and g['art'] not in ZIER:
                stamm += '_%smm' % ('%g' % round(self.wz[g['werkzeug']]['d'])).replace('.', '')
            while stamm in namen:
                stamm += '_2'
            namen[stamm] = 1
            name, w = '%02d_%s.nc' % (i + 1, stamm), self.bit(g['ops'][0]) or dict(id='laser', name='Lasermodul 5 W', typ='laser', d=ZEILE_LASER, l=0, ap=1)
            if g['werkzeug'] == 'laser':
                out.append(self.laser(aus, name, g, w))
                continue
            ab = [{'typ': 'fraesen', 'titel': t, 'werkzeug': nummern[g['werkzeug']], 'werkzeug_name': w['name'], 'drehzahl': int(w['n'] if o['art'] in ZIER else o['n']), 'vorschub': float((w if o['art'] in ZIER else o)['f']), 'eintauchen': float((w if o['art'] in ZIER else o)['fz']),
                   'sicher_z': bahnen.SICHER_Z + 2.0, 'befehle': b.befehle} for o in g['ops'] for t, b in o['_teile']]
            kopf = ['%s - %s' % (self.plan.get('name') or 'Teil', g['titel']), 'geplant in vibeFab, gerechnet mit vibemill.cam - nicht von Hand aendern',
                    'Brett %.1f x %.1f x %.2f..%.2f, Teil %.1f x %.1f x %.1f bei X%.1f Y%.1f' % (self.L, self.B, self.Tmin, self.Tmax, self.Lp, self.Bp, self.H, self.px, self.py)]
            text = post_carvera.gcode(kopf, ab, sicher_z_ende=bahnen.SICHER_Z + 7.0)
            schreib(aus / name, text)
            anf = [ln for ln, z in enumerate(text.splitlines(), 1) if z.startswith('(=== ')][:len(ab)]
            zu = [o['id'] for o in g['ops'] for _ in o['_teile']]
            info, von = self.wem(aus / name, anf, zu)
            out.append(dict(datei=name, titel=g['titel'], werkzeug=g['werkzeug'], T=nummern[g['werkzeug']], info=info, ops=von, art=g['art'], w=dict(w, voll=cam_nut.last(w)) if g['art'] == 'kerben' else w, ab=ab))
        if not out:
            raise PlanFehler(next((f['text'] for f in self.funde if f['stufe'] == 'stopp'), 'Bei diesem Plan gibt es nichts zu fräsen.'))
        self.nummern = nummern
        return out

    def wem(self, datei, anf, zu):
        """vibemill's reading of a file, and which of its moves belong to which step (anf: the lines their sections begin at) -> (info, {op: [from, to]})"""
        info = bahn.lesen(datei)
        zeilen, von = np.asarray(info['_zeile']), {}
        for k, (ln, oid) in enumerate(zip(anf, zu)):
            bis = anf[k + 1] if k + 1 < len(anf) else 1 << 30
            s = np.nonzero((zeilen >= ln) & (zeilen < bis))[0]
            if s.size:
                v = von.setdefault(oid, [int(s[0]), int(s[-1]) + 1])
                v[1] = int(s[-1]) + 1
        return info, von

    def laser(self, aus, name, g, w):
        """the laser's file, from vibemill's own generator, looked through by vibemill's own laser checker at once"""
        z = self.zier[g['ops'][0]['id']]
        kopf = ['%s - %s' % (self.plan.get('name') or 'Teil', g['titel']), 'geplant in vibeFab, geschrieben von vibemill/app/handlaser.py - nicht von Hand aendern',
                'Brett %.1f x %.1f x %.2f..%.2f, Fokus Z%.2f' % (self.L, self.B, self.Tmin, self.Tmax, z['z']), 'Leistung %g, F%g, Zeilen %g mm: %s' % (z['laser']['s'], z['laser']['f'], z['laser']['zeile'], (self.plan.get('laser') or {}).get('quelle') or '')]
        text, wo, soll, _ = self.laserdatei(kopf, g['ops'])
        schreib(aus / name, text)
        r = cam_zier.handlaser.pruefen(text, soll)
        if not r['ok']:
            self.funde.append(fund('stopp', 'vibemill lehnt die Laserdatei ab.', op=g['ops'][0]['id'], roh='; '.join(r['fehler'][:4]), kenn='laser_datei'))
        elif self.voll:          # (a checker counts only when it finds mistakes that were built in on purpose: vibemill's rule P01)
            fehlt = [n for n, da in cam_zier.handlaser.gegenprobe(text, soll) if not da]
            if fehlt:
                self.funde.append(fund('stopp', 'Der Laserprüfer hat bei der Gegenprobe etwas übersehen.', op=g['ops'][0]['id'], roh=', '.join(fehlt), kenn='laser_probe'))
        info, von = self.wem(aus / name, [ln for ln, _ in wo], [i for _, i in wo])
        if von:          # (the way to the first letter belongs to it)
            von[g['ops'][0]['id']][0] = 0
        return dict(datei=name, titel=g['titel'], werkzeug='laser', T=0, info=info, ops=von, art=g['art'], w=w, ab=[])

    # ---- where a human should look
    def pruefe(self, dateien, abtrag):
        S, rs, teil, res = self.S, self.rs, self.teil, self.res
        nach = {o['id']: o for o in self.ops}
        h, unten, acht = holz(self.holz_da, self.X, self.Y)
        F = self.funde
        b = self.plan['brett']
        if self.selbst or self.nr:
            self.nachbarn(dateien)
        if (self.plan.get('kein_brett') or b.get('geraten')) and not self.plan.get('von_unten'):          # (said as long as no real board has been chosen, by the exact pass too)
            eng = self.plan.get('zu_klein')
            F.append(fund('hinweis', ('Das Brett aus dem Entwurf (%s × %s mm) ist zu klein. Du brauchst mindestens' % tuple(komma(v, 0) for v in eng) if eng else 'Dafür liegt kein passendes Brett im Bestand. Du brauchst etwa') + ' %s × %s × %s mm.' % (komma(b['L'], 0), komma(b['B'], 0), komma(b['T_min'], 1)), kenn='kein_brett'))
        fehlt = teil & ((h < S - .05) | unten)
        wo = lambda m: [(x, y, 0) for x, y, _, _ in flecken(m, m.astype(float), rs, 6, 3)]
        leer = self.steg_m & (h < S - .05)
        lose = [k for k, q in enumerate(self.stege_da) if leer[tuple(rs.zelle(q['x'], q['y'])[::-1])]] if leer.any() else []
        for stufe, text, orte, wege, kenn in (('warnung', 'Im Brett fehlt hier schon Holz. Schieb das Teil daneben.', wo(fehlt), [SUCHEN], 'fehlt'), ('hinweis', 'Hier hat das Brett einen Ast oder Riss.', wo(teil & acht), [SUCHEN], 'ast'),
                                              ('warnung', 'Dieser Steg hat kein Holz unter sich.', wo(leer), [('Steg weg', [dict(was='steg_weg', nr=k) for k in lose[::-1]]), SUCHEN] if lose else [SUCHEN], 'steg_leer')):
            if orte:
                F.append(fund(stufe, text, orte, wege=wege, kenn=kenn))
        if self.cut and (not self.lagen or self.letzte):
            self.halt(h)
        unter, beste = next((s['unter'] for s in self.plan['seiten'] if s['seite'] == self.plan['seite']), 0), self.plan['seiten'][0]
        if self.selbst:          # (only what is new counts, and that is seen from above)
            pass
        elif self.plan.get('von_unten') or self.plan.get('wenden'):
            rest = 0 if self.plan.get('von_unten') else self.verdeckt()
            if rest > .02:
                F.append(fund('hinweis', 'Auch von unten sind %d %% vom Teil nicht zu erreichen. Dort bleibt es voll.' % round(rest * 100), kenn='unter_beide'))
        elif beste['unter'] < unter - .01 and beste['seite'] != self.plan['seite']:
            F.append(fund('warnung', 'Von dieser Seite sind %d %% vom Teil nicht zu erreichen, von der anderen %s.' % (round(unter * 100), '%d %%' % round(beste['unter'] * 100) if beste['unter'] >= .005 else 'alles'),
                          wege=[('Andere Seite nach oben', [dict(was='seite', text=beste['seite'])])], kenn='seite'))
        elif unter > .02:          # (from the best side there is: nothing to repair, only to know. A bent sheet out of the full is no part any more)
            F.append(fund('warnung' if unter > .35 else 'hinweis', 'Von oben sind %d %% vom Teil nicht zu erreichen. Dort bleibt es voll.%s' % (round(unter * 100), ' Fräsen ist dafür der falsche Weg.' if unter > .35 else ''), kenn='unter', wege=[('Unterseite mitfräsen', [dict(was='wenden', zahl=1)])] if self.verdeckt() < unter - .01 else []))
        platte = (opferplatte.eingetragen() or {}) if self.plan.get('unterlage') == 'platte' else {}
        if self.gruppe in ('alu', 'messing') and self.cut and self.plan.get('unterlage') != 'platte':
            F.append(fund('hinweis', 'Leg eine Opferplatte darunter, dann wird es unten ganz durch. So bleibt eine dünne Folie.', op=self.cut['id'], wege=[('Mit Opferplatte', [dict(was='unterlage', text='platte')])], kenn='metall_bett'))
        if self.mdf and self.mdf['bis'] > MDF_MAX + .005:
            F.append(fund('stopp', 'Das ginge bis %s mm in die Opferplatte, erlaubt sind %s.' % (komma(self.mdf['bis'], 1), komma(MDF_MAX, 1)), op=self.cut['id'], wege=[SUCHEN, ('Haut stehen lassen', [dict(was='halten', text='haut')])], kenn='mdf'))
        elif self.mdf and not self.mdf['karte']:
            F.append(fund('hinweis', 'Die Opferplatte ist nicht vermessen. Unten kann eine dünne Haut bleiben.', op=self.cut['id'], kenn='mdf_karte'))
        for d in dateien:
            i = d['info']
            for t in verfahrweg.pruefen(i, self.versatz) if self.nr or not self.lagen else []:
                k = 0 if t.startswith('X') else 1
                v = np.asarray(i['_x' if not k else '_y'])
                s = int(np.argmax(v) if 'höchstens' in t else np.argmin(v))
                F.append(fund('stopp', 'Hier kommt die Fräse nicht mehr hin.', [(i['_x'][s], i['_y'][s], 0)], op=next(iter(d['ops'])), wege=[SUCHEN], roh=t, kenn='weg'))
            for t in opferplatte.tiefe_pruefen(i['g1_min'][2], self.Tmin, platte)[0]:
                F.append(fund('stopp', 'Das ginge unten durchs Brett bis ins Bett.', op=next(iter(d['ops'])), wege=[('Haut stehen lassen', [dict(was='halten', text='haut')])], roh=t, kenn='bett'))
            self.last(d, abtrag, nach)
        self.enge(nach, h)
        self.rest(abtrag)
        self.tipps(dateien, nach)

    def nachbarn(self, dateien):
        """what the design has standing beside it (its holder, screw heads): the bit, its shank and the nut above it must pass. Only what reaches higher than the bit goes there matters"""
        lang = 20.0          # (mm from the tip up to the nut that is certainly free: vibemill's shortest)
        for q in (self.lage_da if self.nr else self.plan.get('spannt') or {}).get('neben') or []:
            x0, y0, x1, y1 = q['box']
            for d in dateien:
                i, r = d['info'], 3.2 if d['werkzeug'] != 'laser' else 25.0
                x, y, z = (np.asarray(i[k][1:], dtype=float) for k in ('_x', '_y', '_z'))
                nah = np.hypot(np.maximum(np.maximum(x0 - x, x - x1), 0), np.maximum(np.maximum(y0 - y, y - y1), 0))
                unten = z + (5.0 if d['werkzeug'] == 'laser' else 0.0)          # (the laser's housing hangs 5 mm above its focus)
                m = ((nah < r) & (unten < q['hoch'] + .5)) | ((nah < 12) & (z + lang < q['hoch'] + 1) if d['werkzeug'] != 'laser' else False)
                if m.any():
                    k = int(np.argmax(m))
                    self.funde.append(fund('stopp', '%s stößt an: %s steht höher.' % ('Der Laser' if d['werkzeug'] == 'laser' else 'Der Fräser', q['name']), [(x[k], y[k], z[k])], op=next(iter(d['ops'])), kenn='neben:' + q['name']))

    def verdeckt(self):
        """how much of the part (as a share of it) stays full although it is milled from above and from below"""
        leer = self.leer if self.leer is not None else self.hohl(self.t3, self.rs, self.teil, self.H)
        voll = float(((self.top + self.Tmin) - leer)[self.teil].sum()) * self.res ** 2
        ist = abs(netz.volumen(self.tri))
        return max(0.0, voll / ist - 1) if ist else 0.0

    def halt(self, h):
        """does the part still hang on something when the cut-out is done? The skin, or tabs that reach the rest of the board"""
        if self.cut['halten'] == 'haut':
            return
        tief = np.where(self.brett & (h > -900), self.S, LUFT) > self.boden + .3
        marken, n = ndimage.label(tief)
        rahmen = set(np.unique(marken[self.brett & ~ndimage.binary_fill_holes(self.teil) & ~self.kanal_m & ~self.steg_m]).tolist()) - {0}          # (the board round it; what lies in its holes is no board any more)
        for k in range(1, n + 1):
            m = marken == k
            if k in rahmen and (m & self.teil).any() or m.sum() * self.res ** 2 < 20:
                continue
            j, i = ndimage.center_of_mass(m)
            ort = [(self.rs.xs[int(i)], self.rs.ys[int(j)], 0)]
            if (m & self.teil).any():
                self.funde.append(fund('stopp', 'Das Teil hängt an keinem Steg.', ort, op=self.cut['id'], wege=[('Haut stehen lassen', [dict(was='halten', text='haut')])], kenn='haelt_nicht'))
            elif k not in rahmen:
                self.funde.append(fund('warnung', 'Dieses Stück liegt lose, sobald der Kanal durch ist.', ort, op=self.cut['id'], wege=[('Haut stehen lassen', [dict(was='halten', text='haut')])], kenn='lose'))

    # ---- what could help. Each is tried out before it is offered (abhilfen), so these only have to be good guesses, the cheapest first
    def dazu(self, art, werkzeug='', vor=''):
        """a step that is switched off comes back, else a new one"""
        aus = next((o for o in self.plan['operationen'] if o['art'] == art and not o.get('an', True)), None)
        return dict(was='an', op=aus['id'], zahl=1) if aus else dict(was='neu', art=art, werkzeug=werkzeug, vor=vor)

    def waende_zuerst(self):
        """the lap along the walls before the rows: it goes down level by level, and what it cleared no row has to"""
        alle = self.plan['operationen']
        rein, wand = [o['id'] for o in alle], next((o for o in alle if o['art'] == 'waende'), None)
        zeile = next((o for o in alle if o['art'] == 'schlichten'), None)
        if not zeile:
            return [self.dazu('waende')]
        if not wand:
            return [dict(was='neu', art='waende', werkzeug=zeile['werkzeug'], vor=zeile['id'])]
        rein.remove(wand['id'])
        rein.insert(rein.index(zeile['id']), wand['id'])
        return ([] if wand.get('an', True) else [dict(was='an', op=wand['id'], zahl=1)]) + ([] if rein == [o['id'] for o in alle] else [dict(was='ordnung', ops=rein)])

    def wege(self, o):
        """for a step that has too much to do at once"""
        aktiv = self.ops
        if o['art'] in ('rundungen', 'kerben'):
            return [('Wände zuerst fräsen', self.waende_zuerst())] if self.waende_zuerst() else []
        grob = [('Schruppen davor', [self.dazu('schruppen', max((w for w in flach(self.wz).values() if w['l'] - 1 >= self.tiefe), key=lambda w: w['d'])['id'])])] if not any(q['art'] == 'schruppen' for q in aktiv) else []
        if o['art'] in ('schruppen', 'freischneiden'):
            return grob
        erster = next(q['id'] for q in aktiv if q['art'] in ('ecken', 'schlichten', 'waende'))
        wand, ecke = self.waende_zuerst(), [dict(was='neu', art='ecken', werkzeug=o['werkzeug'], vor=erster)]
        out = [('Wände zuerst fräsen', wand)] if wand else []
        out += [('Ecken vorher freimachen', ecke)] + ([('Ecken vorher freimachen', wand + ecke)] if wand else [])
        return grob + ([(t, grob[0][1] + e) for t, e in out[:1]] if grob else []) + out

    def last(self, d, abtrag, nach):
        """too much at once: where a human with experience would slow down or put a step in between"""
        d['last'], d['tief'], ort = abtrag.fahre(d['info'], d['w'])
        if d['art'] in ZIER:          # (they take a groove of a millimetre, level by level; nothing to slow down)
            return
        for oid, (a, b) in d['ops'].items():
            l, t = d['last'][a:b], d['tief'][a:b]
            viel = np.nonzero(l > VIEL_AB)[0]
            for x, y, r in self.gebohrt:          # (in a hole hardly wider than itself the bit goes down in a spiral, never deeper than it may; the cells are too coarse to see that)
                viel = viel[np.hypot(*(np.asarray(ort)[a + viel, :2] - (x, y)).T) > r] if viel.size else viel
            if not viel.size:
                continue
            orte, o = {}, nach[oid]
            for s in viel[np.argsort(-l[viel])][:6000]:
                orte.setdefault((int(ort[a + s][0] // 15), int(ort[a + s][1] // 15)), tuple(ort[a + s]))
            s = viel[np.argmax(l[viel])]
            # (wood forgives a deep bite, the bit only groans. In metal it breaks at once: that plan does not go to the mill)
            erlaubt, tief_ = self.wz[o['werkzeug']]['ap'], float(t[viel].max())
            self.funde.append(fund('stopp' if l[s] > SEHR_AB and self.gruppe in ('alu', 'messing') else 'warnung' if l[s] > SEHR_AB else 'hinweis', '%s: Hier geht der Fräser %s mm tief auf einmal hinein. Erlaubt %s %s mm.' % (
                o['name'], komma(tief_, 1), 'ist' if erlaubt == 1 else 'sind', komma(erlaubt, 1)) if o['art'] not in ('rundungen', 'kerben') and round(tief_, 1) > round(erlaubt, 1) else '%s: Hier nimmt der Fräser zu viel auf einmal.' % o['name'], list(orte.values())[:8], op=oid, wege=self.wege(o), kenn='last:' + oid))

    def enge(self, nach, h):
        """corners that stay round and gaps that stay shut, because the thinnest bit is too thick for them"""
        # (a part without a floor to finish, a toothed wheel, has only its outline: then the bit that goes round it is the finest there is)
        fein = next((l for l in ([self.wz[o['werkzeug']] for o in self.ops if o['art'] in arten] for arten in ((('schlichten', 'ecken'),) if WIE else (('schlichten', 'ecken'), ('waende',), ('schruppen', 'freischneiden')))) if l), [])
        self.zu = np.zeros_like(self.S)
        if not fein:
            return
        S, res, wo = self.S, self.res, (self.teil | self.kanal_m) & (h > -900) & (self.zone if self.lagen else True)
        def bleibt(d):          # (a little more than its radius: vibemill keeps that much from every wall)
            r = d / 2 + .3 * res
            m = bahnen.scheibe_um(self.steg_m, r + 1, res)
            zu = -bahnen.cl_flach(-bahnen.cl_flach(S, r, res), r, res)
            return np.where(wo & ~m, zu - S, 0.0)
        d = min(w['d'] for w in fein)
        rest = self.zu = bleibt(d)
        if any(o['art'] == 'kerben' for o in self.ops):          # (what the pointed bit has got into is not too narrow)
            rest = self.zu = np.where(self.steht - S < .12, 0.0, rest)
        ecke = .2146 * (d / 2) ** 2
        orte = [f for f in flecken(rest > .3, rest, self.rs, 400, 2) if f[2] > max(.4 * ecke, 6 * res * res)]          # (less than six cells is the grid, not a corner)
        orte = [f for f in orte if not any(math.dist(f[:2], q[:2]) < q[2] + .2 for q in self.gebohrt)]
        if not orte:
            return
        duenner = sorted((w for w in flach(self.wz).values() if w['d'] < d - .2 and w['l'] - 1 >= self.tiefe), key=lambda w: -w['d'])
        wege = [('Ecken mit %s mm' % komma(w['d'], 1), [dict(was='neu', art='ecken', werkzeug=w['id'], vor='')]) for w in duenner]
        fertig = not duenner and any(o['art'] == 'ecken' and self.wz[o['werkzeug']]['d'] <= d + .01 for o in self.ops)          # (the thinnest bit has been in every corner: rounder than that is how it is)
        stellen = lambda l: [(x, y, self.S[self.rs.zelle(x, y)[::-1]]) for x, y, _, _ in l[:12]]
        eng, rund = [f for f in orte if f[2] > 6 * ecke], [f for f in orte if f[2] <= 6 * ecke]
        if eng:
            passt = ''
            if not duenner:          # (none of the available bits gets in there: which one would?)
                q = next((q for q in (2.0, 1.5, 1.0, .8) if q < d - .2 and all(self.kaeme_hinein(q, x, y) for x, y, _, _ in eng[:3])), None)
                tief_da = math.ceil(max(-float(S[tuple(self.rs.zelle(x, y)[::-1])]) for x, y, _, _ in eng) + 1)          # (as deep as it is there, not as the whole part is)
                # (a thin bit cuts four to six times its width deep, there are no longer ones)
                passt = '' if not q else ' Mit einem %s-mm-Fräser, der %s mm tief schneidet, ginge es.' % (komma(q, 1), komma(tief_da, 0)) if tief_da <= 6 * q else ' So dünne Fräser gibt es nicht so lang: Mach es dort breiter oder flacher.'
            self.funde.append(fund('warnung', '%s für den %s-mm-Fräser. Dort bleibt Holz stehen.%s' % ('Eine Stelle ist zu eng' if len(eng) == 1 else '%d Stellen sind zu eng' % len(eng), komma(d, 1), passt), stellen(eng), wege=wege, kenn='eng'))
        if rund and not fertig:
            self.funde.append(fund('hinweis', '%s rund wie der %s-mm-Fräser.' % ('Eine Ecke bleibt' if len(rund) == 1 else '%d Ecken bleiben' % len(rund), komma(d, 1)), stellen(rund), wege=[] if eng else wege, kenn='rund'))

    def kaeme_hinein(self, d, x, y):
        """would a bit this thick get into the narrow place here? Looked at on a grid of its own: what would have to be bought is not to depend on how coarse the plan's grid is"""
        c, um = .08, 4.0
        top, _ = hoehenfeld.rastern(self.t3, x - um, y - um, c, int(2 * um / c), int(2 * um / c))
        S = np.where(np.isnan(top), self.boden, top)
        r = d / 2 + .3 * c
        zu = -bahnen.cl_flach(-bahnen.cl_flach(S, r, c), r, c) - S
        rand = int(math.ceil(d / c)) + 1          # (at the window's edge the grid ends, not the gap)
        l, n = ndimage.label(zu[rand:-rand, rand:-rand] > .3)
        return not n or float(np.bincount(l.ravel())[1:].max()) * c * c <= max(6 * .2146 * (d / 2) ** 2, .1)

    def nach_grob(self, alle=True):
        """so much a roughing leaves for the bit after it: on the walls its allowance, on a floor up to one depth more"""
        return max([o['aufmass'] + (o['ap'] if alle else 0) for o in self.ops if o['art'] == 'schruppen'] or [0.0])

    def rest(self, abtrag):
        """wood that one of the available bits could have taken and no step did: a step is missing or switched off"""
        a, rs = abtrag, self.rs
        darf = .4 + self.nach_grob(alle=not any(o['art'] == 'schlichten' for o in self.ops))
        n = 2 * int(math.ceil(.5 * a.res / self.res)) + 1
        am_teil = self.kanal_m & bahnen.scheibe_um(self.teil, 1.5, self.res)          # (what stays in the channel away from the part, in a corner behind a tab, holds nothing and is thrown away with the board)
        soll = ndimage.maximum_filter(np.where((self.teil | am_teil) & (self.zone if self.lagen else True), self.S + self.zu, 1.0), n)          # (beside a wall and in what is too narrow anyway nothing is missing)
        i, j = (np.clip(((o + (np.arange(m) + .5) * a.res - g) / self.res).astype(int), 0, k - 1) for o, m, g, k in ((a.x0, a.nx, rs.gx0, rs.nx), (a.y0, a.ny, rs.gy0, rs.ny)))
        ziel = soll[np.ix_(j, i)]
        ueber = np.where(ziel > .5, 0.0, a.h.reshape(a.ny, a.nx) - ziel)
        da = ndimage.binary_opening(ueber > darf, structure=np.ones((2, 2)))
        f = [(x, y, z, v) for x, y, z, v in flecken(da, ueber, bahnen.Raster(a.x0, a.y0, a.res, a.nx, a.ny), 8, 3) if z > 1.0]
        if not f:
            return
        fein = next((o['werkzeug'] for o in self.ops if o['art'] in ('schlichten', 'waende', 'ecken')), '')
        wand, ecke = self.waende_zuerst(), [dict(was='neu', art='ecken', werkzeug=fein, vor='')]
        self.funde.append(fund('warnung', 'Hier bleiben %s mm Holz stehen.' % komma(max(q[3] for q in f), 1), [(x, y, float(self.S[tuple(rs.zelle(x, y)[::-1])])) for x, y, _, _ in f],
                               wege=([('Wände dazu', wand)] if wand else []) + [('Ecken dazu', ecke)] + ([('Wände und Ecken dazu', wand + ecke)] if wand else []), kenn='rest'))

    def tipps(self, dateien, nach):
        """what saves the most time without costing anything"""
        if self.nr or self.offen:          # (said of the whole part already; under resin nothing is finished)
            return
        s = next((o for o in self.ops if o['art'] == 'schlichten'), None)
        if not self.ball and not self.neu and self.lohnt_kugel():
            m = self.schraegen()[0]
            j, i = np.nonzero(m)
            self.funde.append(fund('hinweis', 'Rundungen und Schrägen bekommen Stufen. Mit dem Kugelfräser werden sie glatt.', [(float(self.rs.xs[i[len(i) // 2]]), float(self.rs.ys[j[len(j) // 2]]), 0)], wege=[('Glatt fräsen', [self.dazu('rundungen')])], kenn='stufen'))
        if not s:
            offen = self.da(self.steht, self.S) & self.teil          # (a part cut out of a board of its own thickness has no surface to finish)
            if offen.sum() * self.res ** 2 > 2:
                self.funde.append(fund('hinweis', 'Ohne Schlichten bleiben bis zu %s mm Holz stehen.' % komma(max(.1, float((self.steht - self.S)[offen].max())), 1),
                                       wege=[('Schlichten dazu', [self.dazu('schlichten')])], kenn='ohne_fein'))
            return
        neu = weit(self.wz[s['werkzeug']])
        if s['ae'] < .6 * neu and self.alles_eben():
            d = next((d for d in dateien if s['id'] in d['ops']), None)
            a, b = d['ops'][s['id']] if d else (0, 0)
            spart = (d['info']['_t'][b] - d['info']['_t'][a]) / 60 * (1 - s['ae'] / neu) if d else 0
            if spart > 2:
                name, feld, vor = '%s mm nehmen' % komma(neu, 1), dict(was='feld', op=s['id'], feld='ae', zahl=neu), self.waende_zuerst()          # (with rows that wide the walls have to be cleared before them)
                self.funde.append(fund('tipp', 'Alle Flächen sind eben. Mit %s mm Bahnabstand geht es etwa %d min schneller.' % (komma(neu, 1), round(spart)), op=s['id'],
                                       wege=[(name, [feld])] + ([(name, [*vor, feld])] if vor else []), kenn='eben'))


# ---------------------------------------------------------------- vibemill's checker, and the folder its hand-over reads
class MitKugel(Pruefer):
    """vibemill's checker knows flat and pointed bits; a ball is one more shape to it, everything else is its own"""

    def form(self, w, d):
        if w['typ'] != 'kugel':
            return super().form(w, d)
        r = w['d'] / 2
        return np.where(d <= r, r - np.sqrt(np.maximum(r * r - np.minimum(d, r) ** 2, 0)), np.inf)


def checker(l, dateien, aus):
    soll = lambda wo: np.savez_compressed(aus / 'soll.npz', S=l.SF.astype(np.float32), gx0=l.rs.gx0, gy0=l.rs.gy0, res=l.res, teil=l.teil & l.brett & wo, kanal=l.kanal_m & wo, steg=l.steg_m & wo, boden=l.boden)
    soll(l.zone if l.lagen else True)
    namen = [d['datei'] for d in dateien]
    # the board as far as any path can touch it (whole millimetres, so its cells are the same as on the whole board): a small part on a big board is checked in a quarter of the time, by the same cells
    um = max([l.wz[i]['d'] for i in l.nummern] or [3]) / 2 + 3
    x0, x1, y0, y1 = (f(*(z(d['info'][k]) for d in dateien for z in (min, max))) for k, f in (('_x', min), ('_x', max), ('_y', min), ('_y', max)))
    x0, x1, y0, y1 = min(x0, l.px), max(x1, l.px + l.Lp), min(y0, l.py), max(y1, l.py + l.Bp)          # (and the whole part, also where nothing is milled: what lies beyond the piece looked at counts as air)
    x0, x1, y0, y1 = max(0.0, math.floor(x0 - um)), min(l.L, math.ceil(x1 + um)), max(0.0, math.floor(y0 - um)), min(l.B, math.ceil(y1 + um))
    if os.environ.get('GANZES_BRETT'):          # (the test that compares both)
        x0, x1, y0, y1 = 0.0, l.L, 0.0, l.B
    werkzeug = lambda w: {'typ': w.get('typ') or 'flach', **({} if w.get('typ', 'flach') in ('flach', 'kugel') else {'winkel': w['winkel'], 'spitze': w['spitze']})}
    # (the limits come from the catalogue, not from the plan)
    spec = {'datei': ', '.join(namen), 'rohteil': [float(x0), float(x1), float(y0), float(y1), -l.Tmax, 0.0], 'durch_z': min(l.boden, float(l.SF[l.brett].min())) - .05,
            'werkzeuge': {str(t): dict(dict(werkzeug(l.wz[i]), **({'typ': 'v'} if l.wz[i].get('typ', 'flach') not in ('flach', 'kugel') else {})),
                                       d=l.wz[i]['d'], n=int(l.wz[i]['n']), f=float(l.wz[i]['f']), fz=float(l.wz[i]['fz'])) for i, t in l.nummern.items()} or {'99': dict(typ='flach', d=1.0, n=10000, f=1000.0, fz=300.0)}, 'hoehenfeld': {'npz': 'soll.npz'}}          # (only burnt: its comparison still wants a bit; no file calls this one)
    schreib(aus / 'pruefung.json', spec)
    alt = Path.cwd()
    os.chdir(aus)
    try:
        p, je, ganz = MitKugel(spec), [], sum(len(d['info']['_x']) for d in dateien)
        if l.marken:          # (it sees the board as the job before has left it)
            p.h = np.minimum(p.h, holz(dict(L=l.L, B=l.B, T_min=l.Tmin, fehlt=l.marken), p.X, p.Y)[0]).astype(p.h.dtype)
        for d in dateien:
            melde('Prüft ' + next(o['name'] for o in l.ops if o['id'] in d['ops']), .3 + .4 * sum(len(q['info']['_x']) for q in dateien[:dateien.index(d)]) / ganz)
            vor = len(p.fehler)
            p.lauf(d['datei'])
            je += [(d, f) for f in p.fehler[vor:]]
        vor = len(p.fehler)
        melde('Vergleicht mit dem Teil', .72)
        if l.nr:          # (what the other positions mill stands there still: but nowhere may this one have gone too deep. Before the comparison that counts, whose file stays in the folder)
            for wo in (~l.zone, l.zone):
                os.chdir(alt)
                soll(wo)
                os.chdir(aus)
                if wo is not l.zone:
                    p.vergleich_hoehenfeld()
                    p.fehler[vor:] = [f for f in p.fehler[vor:] if 'zu tief' in f]
                    p.bericht_vergleich.clear()
        p.vergleich_hoehenfeld()
        je += [(None, f) for f in p.fehler[vor:]]
        p.bild('pruefung.png')
    finally:
        os.chdir(alt)
    eigen = []          # (letters and edges: what vibemill's checker does not look at)
    zusatz = l.zier_pruefen(p, eigen) if l.zier else []
    pruef = {'ok': not p.fehler, 'fehler': ['%s: %s' % (d['datei'], f) if d else f for d, f in je[:60]], 'hinweise': p.hinweise[:10],
             'vergleich': {k: v if isinstance(v, (int, float, str)) else str(v) for k, v in p.bericht_vergleich.items()}, 'ergebnis': 'OK' if not p.fehler else 'FEHLER %d' % len(p.fehler), 'zier': zusatz}
    if eigen:
        pruef.update(ok=False, fehler=pruef['fehler'] + [f['roh'] or f['text'] for f in eigen])
        l.funde += eigen
    schreib(aus / 'pruefung.txt', '\n'.join(['Dateien: ' + ', '.join(namen), 'Laufzeit (Prüfer, ohne Wechsel): %.1f min' % p.zeit_min] + ['  %s: %s' % kv for kv in pruef['vergleich'].items()]
                                            + ['  ' + z for z in zusatz] + ['HINWEIS ' + h for h in pruef['hinweise']] + ['FEHLER ' + f for f in pruef['fehler']] + ['ERGEBNIS: ' + pruef['ergebnis']]) + '\n')
    for d, f in je:
        ln = re.match(r'Z(\d+):', f)
        op, z = '', None
        if d and ln:
            zl = np.asarray(d['info']['_zeile'])
            s = min(int(np.searchsorted(zl, int(ln[1]))), len(zl) - 1)
            op, z = next((o for o, (a, b) in d['ops'].items() if a <= s < b), ''), d['info']['_z'][s + 1]
            if 'X' not in f:
                f += ' bei X%.2f Y%.2f' % (d['info']['_x'][s + 1], d['info']['_y'][s + 1])
        n = deutsch(f, 'stopp', op, z)
        if 'zu tief gefraest' in f and n['orte'] and l.steg_m[tuple(l.rs.zelle(*n['orte'][0][:2])[::-1])]:
            n['text'] = n['text'].replace('ins Teil', 'in einen Haltesteg')
        alt = next((q for q in l.funde if q.get('roh') and q['stufe'] == 'stopp' and q['op'] == op and q['text'][:22] == n['text'][:22]), None)
        if not alt:
            l.funde.append(n)
        elif len(alt['orte']) < 12 and all(math.dist(q[:2], o[:2]) > 8 for q in alt['orte'] for o in n['orte']):
            alt['orte'] += n['orte']
    l.funde += [deutsch(h, 'hinweis') for h in p.hinweise if 'Zellen Rest' not in h][:4]
    return pruef


DANACH = {'kerben': 'Die schrägen Nuten und Senkungen sind fertig.', 'rundungen': 'Die Rundungen sind glatt; feine Zeilenspuren sind normal.', 'schruppen': 'Das Teil ist grob da, mit Treppen an Schrägen.', 'ecken': 'Die engen Ecken sind frei.', 'schlichten': 'Die Oberfläche ist fertig; feine Zeilenspuren sind normal.', 'waende': 'Die Wände sind glatt.',
          'beschriften': 'Die Schrift ist drin. Späne mit einem weichen Pinsel herausbürsten.', 'fase': 'Die Kanten sind gebrochen.'}


def laserblatt(l, d, nr, P):
    """the laser's page of the guide and of vibemill's sheet: what the user does by hand when the module comes in and goes out (as in the finished laser jobs)"""
    i, z = d['info'], l.zier[next(iter(d['ops']))]['laser']
    ox, oy = round(P[0] - i['g1_min'][0], 1), round(P[1] - i['g1_min'][1], 1)
    minuten, wert = round(i['dauer_s'] / 60, 1), l.plan.get('laser') or {}
    danach = 'Kabel abziehen, erst an der Spindel, dann am Modul. Erst dann die Brille ab. Brett liegen lassen.'
    blatt = {'stock': [l.L, l.B, l.Tmin], 'origin': 'Anchor 1, X 0 / Y 0', 'z_probe': 'Antaststelle X %s / Y %s ab Brettecke, nah an der Schrift' % (job._zahl(P[0]), job._zahl(P[1])), 'z_probe_versatz': [ox, oy], 'antaststelle': list(P),
             'leveling': 'aus (S08)', 'winkel': 'bleibt dran, der Laser schwebt 5 mm über dem Holz', 'werkzeug': 'Laser', 'laufzeit_min': minuten, 'laser_min': minuten, 'danach': danach, 'aufspannung': 'A', 'quelle': 'vibeFab'}
    return blatt, ['### %d. %s' % (nr, d['datei']), '', '- **Nur Laser, kein Fräser.** Staubhaube ab, Späne absaugen (Staub fängt Feuer), lüften, Tiere raus.', '- Set Stock: %s × %s × %s mm, Set Origin: Anchor 1, X 0 / Y 0 (S04), Auto Leveling aus (S08)' % tuple(job._zahl(v) for v in (l.L, l.B, l.Tmin)),
                   '- Antasten mit dem Taster bei X %s / Y %s ab Brettecke. Danach verlangt die Fräse den Laser.' % (job._zahl(P[0]), job._zahl(P[1])),
                   '- **Laserschutzbrille auf.** Erst das Kabel stecken (Modul, dann die 3-polige Buchse oben rechts an der Spindel), dann das Modul bis zum Anschlag einschieben, gelbes Schild nach vorn.',
                   '- Leistung %s %%, %s mm/min (%s)' % (komma(z['s'] * 100, 1), komma(z['f'], 0), wert.get('quelle') or 'gemessen'), '- Laufzeit etwa %s min. **Dabeibleiben.** Rauch und kurzes Glimmen sind normal, eine Flamme nicht: Not-Aus.' % job._zahl(minuten), '- Danach: %s' % danach, '']


def wendebild(l, aus):
    """how the board is turned, for the guide: over its long edge, so that what was behind lies in front at the angle, and left stays left"""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch, Rectangle
    fig, bilder = plt.subplots(1, 2, figsize=(11, 11 * (l.B + 46) / (2 * (l.L + 40)) + .5), dpi=100)
    for k, (ax, titel) in enumerate(zip(bilder, ('Bisher: Unterseite oben', 'Jetzt: Oberseite oben'))):
        dreh = (lambda y: y) if k else (lambda y: l.B - y)
        ax.add_patch(Rectangle((0, 0), l.L, l.B, fc='#d9b98a', ec='#6b5636', lw=1.5))
        ax.plot([-6, -6, l.L * .4], [l.B * .6, -6, -6], color='#2a6fd6', lw=7, solid_capstyle='butt')
        for q in l.polys:
            x, y = (np.array(v) for v in q.exterior.xy)
            ax.plot(x, dreh(y), color='#5a4326', lw=1.6)
        ax.contour(l.rs.xs, dreh(l.rs.ys), (l.leer * l.teil > .05).astype(float), levels=[.5], colors='#5a4326', linewidths=1.2, linestyles='--' if k else '-')
        kante = 0 if k else l.B
        ax.plot([0, l.L], [kante, kante], color='#d2453e', lw=6, solid_capstyle='butt')
        ax.text(l.L / 2, kante + (3 if not k else -14), 'diese Kante' if not k else 'diese Kante liegt jetzt vorn am Winkel', color='#d2453e', ha='center', va='bottom' if not k else 'top', fontsize=12)
        ax.set_title(titel, fontsize=14)
        ax.set_xlim(-12, l.L + 28)
        ax.set_ylim(-26, l.B + 20)
        ax.set_aspect('equal')
        ax.axis('off')
    bilder[0].add_patch(FancyArrowPatch((l.L + 8, l.B), (l.L + 8, 0), connectionstyle='arc3,rad=-.45', arrowstyle='-|>', mutation_scale=22, lw=3, color='#d2453e'))
    fig.tight_layout(pad=.6)
    fig.savefig(aus / 'wenden.png')
    plt.close(fig)


def wendetext(l):
    """the lines of the guide about the two sides. The board is held by the angle at anchor 1 both times; its own width is what puts one side over the other, so it is measured like its thickness"""
    breite = '- **Brettbreite messen** (von vorn nach hinten, mit dem Messschieber): %s bis %s mm, sonst STOPP und in vibeFab die echte Breite eintragen. Davon hängt ab, ob beide Seiten übereinander liegen.' % (komma(l.B - .2, 1), komma(l.B + .2, 1))
    if l.plan.get('von_unten'):
        return ['- **Auftrag 1 von 2: die Unterseite.** Sie liegt jetzt oben. Danach wird das Brett gewendet, und der zweite Auftrag fräst die Oberseite und schneidet das Teil aus.', breite,
                '- Das linke Brettende muss gerade sein und im rechten Winkel zur Vorderkante stehen: Es liegt beide Male am Winkel an.']
    auf = float((l.teil & (l.leer < .05)).sum()) / max(1, int(l.teil.sum()))
    return ['- **Auftrag 2 von 2: die Oberseite.** Erst wenn die Unterseite fertig ist.', '- **Brett wenden:** hinten an der langen Kante anfassen und nach vorn umlegen. Links bleibt links, und was hinten war, liegt jetzt vorn am Winkel.', '', '![Wenden](wenden.png)', '', breite,
            '- Altes Klebeband und Späne ab, dann neues Klebeband auf alles, was aufliegt (nicht in die Taschen).'] + (
        ['- Das Teil liegt nur auf %d %% seiner Fläche auf. Leg Reststücke in die Taschen, genau so dick wie die Taschen tief sind, dann federt dort nichts.' % round(auf * 100)] if auf < .6 else [])


def eingespannt(l, e, alle, je, P):
    """sheets and guide of a thing that is there already: it lies where the design has clamped it, so its zero is not at the angle but at its own corner, so far from anchor 1 -> the guide up to its last section"""
    p, s, (vx, vy), zahl = l.plan, l.plan.get('spannt') or {}, l.versatz, job._zahl
    halter = s.get('halter') or 'der Aufspannung aus dem Entwurf'
    wo = 'Anker 1, Versatz X %.2f / Y %.2f (Ecke vorne links um das Teil, so wie es im Entwurf auf %s liegt)' % (vx, vy, s.get('platte') or 'dem Bett')
    notiz = lambda k: ['- ' + t for t in (s.get('notizen') or {}).get(k) or []]
    md = ['# %s · vorhandenes Teil' % p['name'].replace('_', ' '), '', '## Werkstück', '', '- %s, etwa %s × %s mm, %s mm hoch. **Es ist schon da:** Nichts wird ausgeschnitten, gefräst wird nur, was neu ist%s.' % (
        p['material'].get('name') or 'Holz', zahl(round(l.L, 1)), zahl(round(l.B, 1)), zahl(round(l.H, 1)), ' (bis %s mm tief)' % komma(-l.boden, 1) if l.boden < -.05 else ''), *notiz('teil'), '', '## Aufspannen', '',
        '- %s liegt in %s auf %s, genau so wie im Entwurf.' % ('Das Teil', halter, s.get('platte') or 'dem Bett'), *notiz('halter'), '- **Kein Anschlagen und kein Messen:** Der Nullpunkt kommt aus dem Entwurf, %s mm rechts und %s mm hinter Anker 1.' % (zahl(round(vx, 2)), zahl(round(vy, 2))),
        '- Antaststelle: **X %s / Y %s ab dieser Ecke**, auf der Oberfläche vom Teil (S02). Sie bleibt für alle Dateien dieselbe.' % (zahl(P[0]), zahl(P[1])), '', '![Aufspannen](aufspannung.png)', '', '## Fräser', '']
    for i, t in sorted(l.nummern.items(), key=lambda kv: kv[1]):
        w = l.wz[i]
        md.append('- **T%d %s** – %s%s' % (t, w['name'], '%s Dose. ' % w['dose'].upper() if w.get('dose') else '', erkennung(w)))
        if w.get('geschaetzt'):
            md.append('  Für Holz gibt es für ihn keine Herstellerwerte. Gerechnet ist vorsichtig: %d mm/min, %s mm je Bahn. **Beim ersten Eintauchen dabeibleiben.**' % (w['f'], komma(w['ap'], 1)))
    if any(d['werkzeug'] == 'laser' for d in alle):
        md.append('- **Laser** – Lasermodul 5 W mit dem kurzen Kabel und der Schutzbrille')
    for d in alle:
        b = e['dateien'][d['datei']]
        b.update(origin=wo, winkel='ab: Das Teil sitzt in %s' % halter, halten=halter, stock=[round(l.L, 2), round(l.B, 2), round(l.Tmin, 2)])
        je[d['datei']] = je[d['datei']].replace('Set Origin: Anchor 1, X 0 / Y 0 (S04)', 'Nullpunkt: ' + wo).replace('ab Brettecke', 'ab der Ecke vom Teil')
        if d is not alle[-1]:
            b['danach'] = (b.get('danach') or '') + ' Das Teil bleibt eingespannt.'
            je[d['datei']] = re.sub(r'(?m)^- Danach:.*$', lambda _: '- Danach: ' + b['danach'], je[d['datei']])
    e['stock'] = [round(l.L, 2), round(l.B, 2), round(l.Tmin, 2)]
    e['checkliste'] = ['%s ist mit Schrauben auf %s fest' % (halter[:1].upper() + halter[1:], s.get('platte') or 'dem Bett'), 'Das Teil sitzt fest, nichts federt', 'L-Winkel ist ab', 'Brille auf, Staubhaube zu, Sauger an']
    return '\n'.join(md) + '\n\n## Dateien\n\n' + ''.join(je[d['datei']] for d in alle)


def ordner(l, dateien, aus, pruef):
    """what `vibemill bereit` wants beside the files: guide, setup sheets, bits, pictures; vibemill's own writer, with the plan's words where it only knows its three files"""
    p, w = l.plan, l.wz
    infos = {d['datei']: d['info'] for d in dateien}
    P = l.antasten(l.R, infos)
    if P is None:
        l.funde.append(fund('stopp', 'Auf dem Brett ist kein Platz zum Antasten. Nimm ein größeres.'))
        P = (5.0, 5.0)
    if pruef is None:
        return P
    a = {'name': p['name'], 'titel': p['name'], 'netz': 'teil.stl', 'material': p['material']}
    job.bilder_zeichnen(aus, l.S, l.rs, l.L, l.B, l.px, l.py, l.Lp, l.Bp, P, l.polys, l.kanal)
    alle, dateien = dateien, [d for d in dateien if d['werkzeug'] != 'laser']          # (vibemill's writer knows bits; the laser's pages are put between its own)
    e, md = job.anleitung(a, aus, [d['datei'] for d in dateien], [(d['datei'], d['titel'], d['w'], [], {}) for d in dateien], infos, l.nummern, P,
                          (l.L, l.B, l.Tmin, l.Tmax), (l.Lp, l.Bp, l.H), (l.px, l.py), 'ausschneiden' if l.cut else 'relief', l.cut['halten'] if l.cut else 'haut', l.boden, pruef, [])
    platte = (opferplatte.eingetragen() or {}).get('name') if p.get('unterlage') == 'platte' else None
    for d in dateien:
        b = e['dateien'][d['datei']]
        b.update(unterlage=platte or 'Bett', quelle='vibeFab')
        if d['art'] in DANACH:
            b['danach'] = DANACH[d['art']]
        elif l.cut and l.cut['halten'] == 'haut':
            b['danach'] = 'Das Teil hängt nur noch an %s mm Haut – herausdrücken, Reste mit Cutter und Schleifpapier.' % komma(l.cut.get('haut', .5)) if l.gruppe == 'holz' else 'Das Teil hängt nur noch an einer dünnen Folie: Trenn sie mit dem Cutter durch und brich die Kante mit einer feinen Feile.'
        else:
            b['danach'] = 'Das Teil hängt nur noch an den Haltestegen – mit Cutter oder Feinsäge lösen, dann schleifen.' if l.gruppe == 'holz' else ('Das Teil hängt nur noch an den Haltestegen: Säg sie mit einer feinen Metallsäge durch und feil die Stellen glatt.' + (' Rundum hängt dazu eine Folie, dünner als ein halber Millimeter: Trenn sie mit dem Cutter.' if l.folie else '')) if l.gruppe != 'kunststoff' else 'Das Teil hängt nur noch an den Haltestegen: Säg sie durch und zieh die Stellen mit einem Messer glatt.'
    teile = re.split(r'(?m)^(?=### \d+\. |## Prüfung)', md)
    kopf, je, rest = teile[0], {re.match(r'### \d+\. (\S+)', q)[1]: q for q in teile if q.startswith('### ')}, ''.join(q for q in teile[1:] if not q.startswith('### '))
    for nr, d in enumerate(alle, 1):
        if d['werkzeug'] == 'laser':
            e['dateien'][d['datei']], seite = laserblatt(l, d, nr, P)
            e['dateien'][d['datei']]['unterlage'] = platte or 'Bett'
            je[d['datei']] = '\n'.join(seite) + '\n'
        else:
            je[d['datei']] = re.sub(r'(?m)^- Danach:.*$', lambda _: '- Danach: ' + e['dateien'][d['datei']]['danach'], re.sub(r'^### \d+\.', '### %d.' % nr, je[d['datei']]))
    e['dateien'] = {d['datei']: e['dateien'][d['datei']] for d in alle}
    if p.get('von_unten'):
        d, um = alle[-1]['datei'], ' Dann das Brett wenden (hintere Kante nach vorn, links bleibt links) und mit dem Auftrag für die Oberseite weitermachen.'
        e['dateien'][d]['danach'] = e['dateien'][d]['danach'].replace(' Brett liegen lassen.', '') + um
        je[d] = re.sub(r'(?m)^- Danach:.*$', lambda _: '- Danach: ' + e['dateien'][d]['danach'], je[d])
    g = p.get('folge') or {}
    if g.get('danach'):
        d = alle[-1]['datei']
        e['dateien'][d]['danach'] = g['danach']
        je[d] = re.sub(r'(?m)^- Danach:.*$', lambda _: '- Danach: ' + g['danach'], je[d])
    if g.get('vorab'):
        kopf = kopf.replace('## Aufspannen\n\n', '## Aufspannen\n\n' + '\n'.join('- %s.' % q for q in g['vorab']) + '\n', 1)
        e['checkliste'] = [*g['vorab'], *(e.get('checkliste') or [])]
    if len(alle) > len(dateien):
        kopf = kopf.replace('\n## Dateien\n', '- **Laser** – Lasermodul 5 W mit dem kurzen Kabel und der Schutzbrille\n\n## Dateien\n')
    if not platte:          # (vibemill's sheet always speaks of the sacrificial board; the standard here is the black bed)
        kopf = kopf.replace(', MDF-Opferplatte drunter (H06)', ', direkt aufs schwarze Bett')
        e['checkliste'] = [c.replace('MDF-Opferplatte liegt drunter (H06), ', 'Schwarzes Bett, keine Opferplatte. ') for c in e.get('checkliste') or []]
    if l.selbst:
        md = eingespannt(l, e, alle, je, P)
    elif p.get('von_unten') or p.get('wenden'):
        if p.get('wenden'):
            wendebild(l, aus)
        kopf = kopf.replace('## Aufspannen\n\n', '## Aufspannen\n\n' + '\n'.join(wendetext(l)) + '\n', 1)
        e['checkliste'] = ['Brettbreite gemessen: %s bis %s mm' % (komma(l.B - .2, 1), komma(l.B + .2, 1))] + (['Brett gewendet: Die hintere Kante liegt jetzt vorn am Winkel, links ist links geblieben'] if p.get('wenden') else []) + (e.get('checkliste') or [])
    elif l.nr:
        kopf = re.sub(r'(?m)^- .*L-Winkel.*\n', '', kopf)          # (it does not lie at the angle)
        kopf = kopf.replace('## Aufspannen\n\n', '## Aufspannen\n\n' + '\n'.join(l.lagentext(e, je, alle, P)) + '\n- Vollflächig auf frisches Doppelklebeband, Opferplatte drunter, dazu die Schrauben und Klemmen aus dem Entwurf.\n', 1)
    if not l.selbst:
        md = kopf + ''.join(je[d['datei']] for d in alle)
    md += rest
    if l.gruppe != 'holz':
        md, e = metallblatt(l, md, e)
    md = md.replace('(vibemill-App)', '(vibeFab)').replace('Gerechnet von der vibemill-App ohne KI:', 'In vibeFab geplant, gerechnet und geprüft mit vibemill:')
    if not WIE:          # (what vibemill's writer says for Makera Studio, vibeFab sets by itself out of the sheet; and the numbers of vibemill's rules mean nothing to the user)
        md = re.sub(r'(?m)^- (?:Makera: File Storage|Set Stock:|Set Origin:|Auto Z Probe:|Auto Leveling:).*\n', '', md)
        for a, b in ((r' ?\((?:[A-Z]\d\d(?:, ?)?)+\)', ''), (r'(?m)^(# .*?) · aus \S+ \(vibeFab\)', r'\1'), (r'(?m)^- (?:Zellen im Teil|zu tief|Rest \(|max zu tief|max Rest|Kanal nicht bis|Steg-Zellen).*\n', ''),
                     (r'geprüft mit vibemill: gleiche Eingabe gibt gleiche Dateien\. Alle Werte unten gelten', 'geprüft. Die Werte gelten'), (r'Alle Dateien nacheinander simuliert und gegen das Modell verglichen \(Höhenfeld, Prüfer\)', 'Alle Jobs nacheinander durchgespielt und mit dem Teil verglichen')):
            md = re.sub(a, b, md)
        md = re.sub(r'Laufzeit etwa ([\d,.]+) min \(vibemill-Zeitmodell\)', lambda m: 'Laufzeit etwa %d min' % max(1, round(float(m[1].replace('.', '').replace(',', '.')))), md)
        md = re.sub(r'\b(GELB|GRÜN|ROT|BLAU) Dose\b', lambda m: m[1].lower() + 'e Dose', md)          # (how to know the bit stands behind it in the catalogue's own words: not a letter of that is touched)
        md = md.replace(', Etikett „“', '')
        e['checkliste'] = [re.sub(r' ?\((?:[A-Z]\d\d(?:, ?)?)+\)', '', c) for c in e.get('checkliste') or []]
    if pruef.get('zier'):
        md = md.replace('\n![Simulation]', '\n'.join('- %s' % z for z in pruef['zier']) + '\n\n![Simulation]')
    schreib(aus / 'einrichten.json', e)
    schreib(aus / 'EINRICHTEN.md', md)
    dick = job._zahl(l.Tmin) if l.Tmin == l.Tmax else '%s–%s' % (job._zahl(l.Tmin), job._zahl(l.Tmax))
    schreib(aus / 'mappe.json', {'name': p['name'], 'titel': p['name'], 'material': '%s %s × %s × %s mm' % (p['material'].get('name') or 'Holz', job._zahl(l.L), job._zahl(l.B), dick),
                                 'beschreibung': 'In vibeFab geplant und geprüft', 'bits': {str(t): i for i, t in sorted(l.nummern.items(), key=lambda kv: kv[1])}})
    return P


def metallblatt(l, md, e):
    """what is different by hand when it is metal or plastic: how it is held, what the chips do, and the words"""
    name, metall = MT.NAMEN[l.gruppe], l.gruppe != 'kunststoff'
    oel = {'alu': '- **Aluminium klebt am Fräser.** Schau nach jeder Datei auf die Schneide. Siehst Du eine blanke Kugel an der Schneide, drück Pause und tausch den Fräser.',
           'messing': '- Messing läuft trocken. Die Späne sind feine Nadeln: Saug sie ab, wisch sie nie mit der Hand weg.'}.get(l.gruppe, '- Kunststoff schmilzt, wenn die Späne liegen bleiben: Lass den Sauger laufen.')
    halt = ['- **Fett ab:** Wisch die Unterseite mit Spiritus ab, sonst hält das Klebeband nicht. Lass ihn ganz abtrocknen, bevor der Sauger läuft. Nimm frisches Band und drück das Werkstück überall fest.', '- **Nichts sprühen, nichts ölen:** Es kriecht unter das Klebeband, und Spiritus kann sich im Sauger entzünden.'] if metall else []
    md = md.replace('## Fräser\n', '\n'.join(halt + [oel]) + '\n\n## Fräser\n', 1)
    md = md.replace('- Brille, Staubhaube zu, Sauger an.', '- **Schutzbrille auf**, Staubhaube zu, Sauger an. Die Kanten sind nach dem Fräsen scharf.')
    liste = [MT.worte(c, l.plan['material']['profil']).replace('Brille auf', 'Schutzbrille auf') for c in e.get('checkliste') or []] + (['Unterseite entfettet, Klebeband frisch'] if metall else [])

    def um(x):
        return {k: um(v) for k, v in x.items()} if isinstance(x, dict) else [um(v) for v in x] if isinstance(x, list) else MT.worte(x, l.plan['material']['profil'])
    return MT.worte(md, l.plan['material']['profil']), dict(um(e), checkliste=liste)


# ---------------------------------------------------------------- the picture for the page
def raster(L, B):
    """the page's grid over a board -> (cell size, cells to the right, cells to the back)"""
    res = round(max(.25, math.sqrt(L * B / 200000)), 3)
    return res, int(math.ceil(L / res - 1e-9)), int(math.ceil(B / res - 1e-9))


def verpacke(ziel, L, B, T, ops, punkte, dt, art, last, h, S, maske, fein=None):
    """'VC1\\n' · uint32 length of the JSON · JSON · int16 x[n] y[n] z[n] (1/100 mm) · uint16 dt[n] (1/20 s since the point before) · int16 wood[m] target[m] (1/100 mm, -32768: no wood)
    · uint8 kind[n] (0 rapid, 1 cut, 2 laser, 255 a new start) · uint8 load[n] (50 = the catalogue's full slot) · uint8 mask[m] (1 part, 2 channel, 4 tab, 8 knot) and, when there are letters,
    a second, finer piece of the board where they lie (fein: x0, y0, nx, ny, res in the JSON): a pad to an even byte, int16 wood target, uint8 mask; gzip"""
    res, nx, ny = raster(L, B)
    hund = lambda v: np.where(v < -300, -32768, np.clip(np.round(v * 100), -32767, 32767)).astype('<i2')
    kopf = json.dumps(dict(dict(n=len(punkte[0]), ops=ops, nx=nx, ny=ny, res=res, L=L, B=B, T=T), **({'fein': fein['wo']} if fein else {})), separators=(',', ':')).encode()
    kopf += b' ' * (-len(kopf) % 4)
    with gzip.open(ziel, 'wb', compresslevel=5) as f:
        f.write(b'VC1\n' + struct.pack('<I', len(kopf)) + kopf)
        for v in punkte:
            f.write(np.clip(np.round(v * 100), -32767, 32767).astype('<i2').tobytes())
        f.write(dt.astype('<u2').tobytes())
        f.write(hund(h).tobytes())
        f.write(hund(S).tobytes())
        for v in (art, last, maske):
            f.write(v.astype('u1').tobytes())
        if fein:
            f.write(b'\0' * ((len(art) + len(last) + maske.size) % 2) + hund(fein['h']).tobytes() + hund(fein['S']).tobytes() + fein['maske'].astype('u1').tobytes())


def lupe(l):
    """the piece of the board the letters lie on, in cells small enough to see them"""
    b = [q.bounds for z in l.zier.values() for q in [*z.get('flaechen', []), *(cam_zier.LineString(p) for p in [*z.get('linien', []), *z.get('rahmen', [])])]]
    if not b:
        return None
    x0, y0, x1, y1 = (f(v) for f, v in ((max, (0, min(q[0] for q in b) - 2)), (max, (0, min(q[1] for q in b) - 2)), (min, (l.L, max(q[2] for q in b) + 2)), (min, (l.B, max(q[3] for q in b) + 2))))
    grob = raster(l.L, l.B)[0]
    res = round(max(.08, math.sqrt(max(1, (x1 - x0) * (y1 - y0)) / 380000)), 3)
    if res > .75 * grob:
        return None
    nx, ny = int((x1 - x0) / res), int((y1 - y0) / res)
    X, Y = np.meshgrid(x0 + (np.arange(nx) + .5) * res, y0 + (np.arange(ny) + .5) * res)
    h, _, acht = holz(l.holz_da, X, Y)
    i, j = (np.clip(((v - o) / l.res).astype(int), 0, m - 1) for v, o, m in ((X, l.rs.gx0, l.rs.nx), (Y, l.rs.gy0, l.rs.ny)))
    S = np.minimum(l.SF[j, i], 0)
    return dict(wo=dict(x0=round(x0, 3), y0=round(y0, 3), nx=nx, ny=ny, res=res), h=h, S=np.where(h < -900, h, S), maske=l.teil[j, i] * 1 + l.kanal_m[j, i] * 2 + l.steg_m[j, i] * 4 + acht * 8)


def packe(l, dateien, ziel):
    xs, ys, zs, dt, art, last, ops, n = [], [], [], [], [], [], [], 0
    for d in dateien:
        i = d['info']
        x, y, z, t = (np.asarray(i[k], dtype=np.float64) for k in ('_x', '_y', '_z', '_t'))
        k = np.asarray(i['_art'])
        a = np.concatenate([[255], np.where(k == 0, 0, np.where(k == 2, 2, 1))])
        v = np.concatenate([[0], np.minimum(255, np.round(d['last'] * 50))])
        z[0] = z[1] if len(z) > 1 else z[0]
        tick = np.round((t - t[0]) * 20).astype(np.int64)
        for oid, (von, bis) in d['ops'].items():
            ops.append(dict(id=oid, von=n + von + (1 if von else 0), bis=n + bis + 1))
        xs.append(x); ys.append(y); zs.append(z); art.append(a); last.append(v)
        dt.append(np.concatenate([[0], np.minimum(65535, np.diff(tick))]))
        n += len(x)
    res, nx, ny = raster(l.L, l.B)
    X, Y = np.meshgrid((np.arange(nx) + .5) * res, (np.arange(ny) + .5) * res)
    h, _, acht = holz(l.holz_da, np.minimum(X, l.L), np.minimum(Y, l.B))
    ii, jj = (np.clip(((v - o) / l.res).astype(int), 0, m - 1) for v, o, m in ((X, l.rs.gx0, l.rs.nx), (Y, l.rs.gy0, l.rs.ny)))
    S = np.minimum(l.SF[jj, ii], 0)
    k = np.concatenate
    verpacke(ziel, l.L, l.B, l.Tmin, ops, [k(xs), k(ys), k(zs)], k(dt), k(art), k(last), h, np.where(h < -900, h, S), l.teil[jj, ii] * 1 + l.kanal_m[jj, ii] * 2 + l.steg_m[jj, ii] * 4 + acht * 8, lupe(l))
    return n


def schriften(l):
    """what became of the words, for the page: how big, where on the part, on which height; it draws them there itself and lets the user move them"""
    out = {}
    for oid, z in l.zier.items():
        if z['op']['art'] != 'beschriften':
            continue
        out[oid] = dict({k: z[k] for k in ('text', 'x', 'y', 'hoehe', 'drehung', 'z', 'roh')}, box=[round(v, 2) for v in z['box']], linie=[[[round(v, 2) for v in l.zu_teil(*q)] for q in r[::max(1, len(r) // 240)]] for r in z.get('rahmen', [])], daneben=bool(z.get('daneben')),
                        bit=(z.get('w') or {}).get('id') or '', tiefe=round(-min([q[2] for p in z.get('wege', []) for q in p] or [0]), 2), laser=z.get('laser'))
    return out


def ergebnis(l, dateien, P, pruef, t0):
    ops = {}
    for d in dateien:
        i = d['info']
        for oid, (a, b) in d['ops'].items():
            art = np.asarray(i['_art'][a:b])
            z = np.asarray(i['_z'][a + 1:b + 1])
            schnitt = art != 0 if d['werkzeug'] == 'laser' else art == 1
            wid, w = d['werkzeug'], d['w']
            ops[oid] = dict(datei=d['datei'], werkzeug=wid, d=w['d'], **({'form': {k: w[k] for k in ('typ', 'd', 'winkel', 'spitze')}} if w.get('winkel') else {'form': dict(typ='kugel', d=w['d'])} if w.get('typ') == 'kugel' else {}), minuten=round((i['_t'][b] - i['_t'][a]) / 60, 1), tiefe=max(0, round(float(-z[schnitt].min()), 2)) if schnitt.any() else 0,
                            last=round(float(d['last'][a:b].max()), 2) if b > a else 0)
    l.funde.sort(key=lambda f: ERNST[f['stufe']])
    for f in l.funde:
        f.pop('_wege', None)
        f['text'] = MT.worte(f['text'], l.plan['material']['profil'])
        if f['orte']:
            f['im_teil'] = [[round(float(v), 1) for v in q] for q in l.zum_teil(f['orte'][:6])]
    for o in l.plan['operationen']:
        for k in ('_teile', '_titel'):
            o.pop(k, None)
    p = l.plan
    for k in ('bretter', 'kein_brett', 'gravuren'):
        p.pop(k, None)
    if l.lagen:
        p['lagen_n'] = len(l.lagen['l'])
    ring = lambda r: [[round(v, 2) for v in l.zu_teil(*q)] for q in list(r.coords)[:-1]]
    umriss = []
    for q in l.polys:
        g = q.simplify(max(.05, l.res / 2), preserve_topology=True)
        umriss += [dict(aussen=True, p=ring(g.exterior))] + [dict(aussen=False, p=ring(r)) for r in g.interiors]
    stopp = [f for f in l.funde if f['stufe'] == 'stopp']
    return dict(ok=not stopp and (pruef is None or pruef['ok']), geprueft=pruef is not None, plan=p, operationen=ops, funde=l.funde[:40],
                minuten=round(sum(d['info']['dauer_s'] for d in dateien) / 60, 1), dateien=[dict(datei=d['datei'], titel=d['titel'], werkzeug=d['werkzeug'], minuten=round(d['info']['dauer_s'] / 60, 1)) for d in dateien],
                teil=[round(v, 2) for v in (l.Lp, l.Bp, l.H)], umriss=umriss, schrift=schriften(l), **({'aufliegen': round(float((l.teil & (l.leer < .05)).sum()) / max(1, int(l.teil.sum())), 2)} if l.leer is not None else {}), kanal=l.kanal, boden=round(l.boden, 2), mdf=l.mdf, tiefe=round(l.tiefe, 2), rand=round(l.rand, 2), hinten=round(l.hinten, 2), frei=[round(v, 2) for v in l.frei], weit=[job.X_MAX_MITTE + l.D / 2, job.Y_MAX_MITTE + l.D / 2],
                stege=[dict(x=round(q['x'], 2), y=round(q['y'], 2), tx=round(q['tx'], 4), ty=round(q['ty'], 4), breite=q['breite'], hoehe=q['hoehe'], **({'innen': True} if q.get('innen') else {})) for q in l.stege_da],
                **({'lagen': dict(nr=l.nr, n=len(l.lagen['l']), naht=l.lagen_grenze(), achse='xy'[l.naht_achse], ecke=[round(v, 2) for v in (l.versatz if l.nr else (l.lage_da['x'], l.lage_da['y']))])} if l.lagen else {}), antasten=list(P), pruefung=pruef, res=l.res, sekunden=round(time.time() - t0, 1))


STILL = []


def melde(was, anteil):
    """what it is doing right now, one line each: the page reads them while it runs"""
    if not STILL:
        print(json.dumps({'schritt': was, 'anteil': round(anteil, 2)}, ensure_ascii=False), flush=True)


# ---------------------------------------------------------------- one whole pass, and the repairs tried out with it
def durchlauf(plan, voll, aus):
    """the plan with everything that follows from it: paths, files, the wood after them, findings"""
    l = Lauf(plan, voll)
    l.bahnen()
    dateien = l.dateien(aus)
    melde('Material abtragen', .2 if voll else .5)
    k = lambda n: [v for d in dateien for v in (min(d['info'][n]), max(d['info'][n]))]
    abtrag = Abtrag(l.holz_da, k('_x') + [0, l.L], k('_y') + [0, l.B], (.1 if voll else .2) if l.gruppe in ('alu', 'messing') else 0)
    l.pruefe(dateien, abtrag)
    return l, dateien


def rein(plan):
    """the plan without what a pass has hung onto it"""
    return json.loads(json.dumps(dict({k: v for k, v in plan.items() if k != 'bretter'}, operationen=[{k: v for k, v in o.items() if k[0] != '_'} for o in plan['operationen']])))


def probiere(l, edits, kenn, aus):
    """the pass after these edits, when this finding is gone by then and nothing worse has come up instead; else None"""
    plan, da = rein(l.plan), {f['kenn'] for f in l.funde}
    STILL.append(1)
    try:
        for e in edits:
            wende(plan, e, l.wz)
        grenzen(plan, l.wz)
        (aus / 'probe').mkdir(exist_ok=True)
        q = durchlauf(plan, False, aus / 'probe')
    except FEHLER + (ValueError, StopIteration):
        return None
    finally:
        STILL.pop()
        shutil.rmtree(aus / 'probe', ignore_errors=True)
    schlimm = lambda f: f['stufe'] in ('stopp', 'warnung') or f['kenn'].startswith('last:')
    return None if any(f['kenn'] == kenn or (f['kenn'] not in da and schlimm(f)) for f in q[0].funde) else q


def abhilfen(l, dateien, aus, runden, bis):
    """rule: a warning is dealt with while building, never handed to the human; and a button that does not help is worse than none. So each repair is computed before it is offered, and the
    proposal (runden > 0) takes it at once: at most this many times, and what is still there then really needs a human. bis: no new try after this moment -> (the plan as it stays, its files)"""
    proben = 9
    while True:
        gut = None
        for f in sorted(l.funde, key=lambda f: ERNST[f['stufe']]):
            for text, edits in f.pop('_wege', ()):
                if proben <= 0 or time.time() > bis or not edits:
                    break
                proben -= 1
                melde('Verbessert den Vorschlag' if runden else 'Sucht eine Abhilfe', min(.92, .92 - .04 * proben))
                q = probiere(l, edits, f['kenn'], aus)
                if q:
                    f['tun'] = dict(text=text, edits=edits)
                    gut = q if runden and (f['stufe'] in ('stopp', 'warnung') or f['kenn'].startswith('last:')) else None
                    break
            if gut:
                break
        if not gut:
            l.funde = [f for f in l.funde if f['stufe'] != 'tipp' or f.get('tun')]          # (a tip that cannot be tapped is of no use)
            return l, dateien
        (l, dateien), runden = gut, runden - 1


ERNST = {'stopp': 0, 'warnung': 1, 'hinweis': 2, 'tipp': 3}
FEHLER = (PlanFehler, job.AuftragFehler, netz.NetzFehler, post_carvera.PostFehler)


def lasertest(plan, aus):
    """how strong must the laser be on this wood? vibemill's own test strip (two rows of 16 fields, 4 to 80 %, slow and fast), as a job of its own on a scrap: written and looked through by vibemill's
    laser code, then by its checker like every job"""
    H, t0 = cam_zier.handlaser, time.time()
    holz_, T = plan['holz'], float(plan.get('T') or 10)
    melde('Schreibt den Teststreifen', .1)
    text, soll, minuten = H.teststreifen_gcode(holz_)
    r, probe = H.pruefen(text, soll), H.gegenprobe(text, soll)
    name, (L, B) = '01_lasertest.nc', H.TEST_ROHLING
    schreib(aus / name, text)
    info = bahn.lesen(aus / name)
    nx, ny = int(L), int(B)
    leer = np.zeros((ny, nx), bool)
    np.savez_compressed(aus / 'soll.npz', S=np.zeros((ny, nx), np.float32), gx0=0.0, gy0=0.0, res=1.0, teil=leer, kanal=leer, steg=leer, boden=0.0)
    spec = {'datei': name, 'rohteil': [0.0, L, 0.0, B, -T, 0.0], 'durch_z': -.05, 'werkzeuge': {}, 'hoehenfeld': {'npz': 'soll.npz'}}
    schreib(aus / 'pruefung.json', spec)
    melde('Prüft den Teststreifen', .5)
    alt = Path.cwd()
    os.chdir(aus)
    try:
        p = Pruefer(spec)
        p.lauf(name)
        p.vergleich_hoehenfeld()
        p.bild('streifen.png')
    finally:
        os.chdir(alt)
    fehler = r['fehler'] + p.fehler + ['Gegenprobe: ' + n for n, da in probe if not da] + verfahrweg.pruefen(info)
    P = [round(info['g1_min'][0] + 5, 1), round(info['g1_min'][1] + 5, 1)]
    danach = 'Kabel abziehen, erst an der Spindel, dann am Modul. Erst dann die Brille ab. Streifen ansehen und in vibeFab das Feld antippen, das Dir gefällt.'
    schreib(aus / 'einrichten.json', {'stock': [L, B, T], 'dateien': {name: {'stock': [L, B, T], 'origin': 'Anchor 1, X 0 / Y 0', 'z_probe': 'X %s / Y %s ab Streifenecke' % tuple(job._zahl(v) for v in P), 'z_probe_versatz': [5.0, 5.0], 'antaststelle': P, 'leveling': 'aus (S08)',
                                     'winkel': 'bleibt dran, der Laser schwebt 5 mm über dem Holz', 'werkzeug': 'Laser', 'laufzeit_min': round(info['dauer_s'] / 60, 1), 'laser_min': round(minuten, 1), 'danach': danach, 'aufspannung': 'A', 'ergebnis': 'einzeln', 'quelle': 'vibeFab'}},
                                     'checkliste': ['Reststück %s, mindestens %g × %g mm, Ecke im L-Winkel, Doppelklebeband' % (holz_, L, B), 'Staubhaube ab, Laserschutzbrille auf, lüften'], 'antaststelle': P})
    schreib(aus / 'EINRICHTEN.md', '\n'.join(['# Lasertest · %s' % holz_, '', 'Wie stark muss der Laser auf %s brennen? Zwei Reihen mit je 16 Feldern, von links nach rechts immer kräftiger (4 bis 80 %%): hinten langsam (1000 mm/min, ein Punkt links), vorn schnell (2000 mm/min, zwei Punkte). Unter Feld 4, 8, 12 und 16 sitzt eine Zählmarke.' % holz_, '',
        '![Teststreifen](streifen.png)', '', '## Reststück', '', '- %s, mindestens **%g × %g mm**, dieselbe Oberfläche wie später das Teil (geschliffen oder gehobelt).' % (holz_, L, B), '- L-Winkel an Anker 1, Ecke hineinschieben, Doppelklebeband.', '',
        '## 1. ' + name, '', '- Set Stock: %g × %g × %s mm, Set Origin: Anchor 1, X 0 / Y 0 (S04), Auto Leveling aus (S08)' % (L, B, job._zahl(T)), '- Antasten mit dem Taster bei X %s / Y %s ab Streifenecke. Danach verlangt die Fräse den Laser.' % tuple(job._zahl(v) for v in P),
        '- **Laserschutzbrille auf.** Erst das Kabel stecken, dann das Modul bis zum Anschlag einschieben, gelbes Schild nach vorn.', '- Etwa %d min. **Dabeibleiben.** Eine Flamme, die stehen bleibt: Not-Aus.' % max(1, round(info['dauer_s'] / 60)), '- Danach: ' + danach, '',
        '## Prüfung', '', '- vibemills Laserprüfer: %s, Gegenprobe %d von %d eingebauten Fehlern gefunden' % ('OK' if r['ok'] else 'FEHLER', sum(1 for _, da in probe if da), len(probe)), '']))
    schreib(aus / 'mappe.json', {'name': 'Lasertest', 'titel': 'Lasertest ' + holz_, 'material': '%s, Reststück %g × %g × %s mm' % (holz_, L, B, job._zahl(T)), 'beschreibung': 'Zeigt, wie stark der Laser auf diesem Holz brennen muss', 'bits': {}})
    schreib(aus / 'pruefung.txt', '\n'.join(['Dateien: ' + name, 'Laser: %s' % ('OK' if r['ok'] else 'FEHLER')] + ['FEHLER ' + f for f in fehler] + ['ERGEBNIS: ' + ('OK' if not fehler else 'FEHLER %d' % len(fehler))]) + '\n')
    return dict(ok=not fehler, geprueft=True, fehler='; '.join(fehler[:3]) if fehler else None, holz=holz_, minuten=round(info['dauer_s'] / 60, 1), felder=H.teststreifen_layout(), sekunden=round(time.time() - t0, 1))


def summen(aus):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(aus.glob('*.nc'))}


def main(plan_datei, aus, art):
    t0, aus = time.time(), Path(aus)
    aus.mkdir(parents=True, exist_ok=True)
    if art == 'lasertest':
        e = lasertest(json.loads(Path(plan_datei).read_text(encoding='utf-8')), aus)
        schreib(aus / 'ergebnis.json', dict(e, summen=summen(aus)))
        return
    voll = art == 'voll'
    melde('Teil ansehen', .02)
    try:
        plan = json.loads(Path(plan_datei).read_text(encoding='utf-8'))
        neu = not plan.get('operationen')
        l, dateien = durchlauf(plan, voll and not neu, aus)
        if not WIE:
            l, dateien = abhilfen(l, dateien, aus, 2 if neu else 0, t0 + (600 if voll else 60))
        if voll and neu:          # (the proposal is found on the coarse grid; what counts is computed on the fine one)
            l, dateien = durchlauf(rein(l.plan), True, aus)
        n = packe(l, dateien, aus / 'bahn.vc1')
        pruef = checker(l, dateien, aus) if voll else None
        melde('Bild malen', .95)
        P = ordner(l, dateien, aus, pruef)
        if voll and {f.name for f in aus.glob('*.nc')} != {d['datei'] for d in dateien}:
            raise PlanFehler('Im Ordner liegen andere Dateien als im Plan. Rechne ihn noch einmal.')
        e = ergebnis(l, dateien, P, pruef, t0)
        e['punkte'] = n
        if not voll:          # (what a quick look computed is no file for a mill)
            for f in aus.glob('*.nc'):
                f.unlink()
    except FEHLER as ex:
        e = dict(ok=False, geprueft=False, fehler=MT.worte(str(ex), (json.loads(Path(plan_datei).read_text(encoding='utf-8')).get('material') or {}).get('profil')), funde=[], sekunden=round(time.time() - t0, 1))
    if e.get('ok') and e.get('geprueft'):          # (the checker has been over exactly these files: werkstatt_abschluss.geprueft)
        e['summen'] = summen(aus)
    schreib(aus / 'ergebnis.json', e)
    print(json.dumps({k: e.get(k) for k in ('ok', 'geprueft', 'fehler', 'minuten', 'punkte', 'sekunden')}, ensure_ascii=False))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 'schau')
