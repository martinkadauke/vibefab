# -*- coding: utf-8 -*-
"""Run a CAM job (runs on the compute server in cnc-py312 or on a PC with the same packages).

    python -I -m vibemill.cam.job analyse <modell.stl|3mf|obj> <ausgabe-ordner>
    python -I -m vibemill.cam.job rechnen <auftrag.json> <ausgabe-ordner>

analyse: metrics of the 6 orientations (size, undercut, overhang) + preview images + suggestion.
rechnen: .nc files, check (height-field mode, all files simulated in sequence), EINRICHTEN.md, einrichten.json,
         mappe.json (preset ready for vibemill), images, ergebnis.json. Same input = same bytes.
pruefen: a finished job folder (.nc + pruefung.json + soll.npz, e.g. from vibeFab) checked again with the vibemill checker,
         without trusting its own check → ergebnis.json {ok, fehler, hinweise, dateien}.
"""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

from .. import post_carvera
from . import bahnen, hoehenfeld, netz

WINKEL_ABSTAND = 8.0          # H05
X_MAX_MITTE = 285.0           # Travel: cutter center measured from Anchor1
Y_MAX_MITTE = 201.3
X_MIN_MITTE = -12.97
Y_MIN_MITTE = -10.7
AUFMASS = 0.3
QUALITAET = {                 # Zeilenabstand Schlichten, Rasterweite
    "schnell": {"zeile": 0.8, "res": 0.15},
    "normal": {"zeile": 0.4, "res": 0.1},
    "fein": {"zeile": 0.2, "res": 0.1},
}


class AuftragFehler(Exception):
    pass


def _schreiben(pfad, text):
    Path(pfad).write_text(text, encoding="utf-8", newline="\n")


def _json(pfad, daten):
    _schreiben(pfad, json.dumps(daten, ensure_ascii=False, indent=1, sort_keys=False))


# ------------------------------------------------------------------------------------------ analyse
def analyse(modell, aus):
    aus = Path(aus)
    aus.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tri = netz.lade(modell)
    vol = netz.volumen(tri)
    lagen = []
    for lage in hoehenfeld.LAGEN:
        t, dz = hoehenfeld.ausrichten(tri, lage)
        k, top = hoehenfeld.bewerten(t, vol)
        k.update({"lage": lage, "drehung_z": dz, "bild": "lage_%s.png" % lage.replace("+", "p").replace("-", "m")})
        hoehenfeld.schattiert(top, k["res"], aus / k["bild"], "%s oben" % lage)
        lagen.append(k)
    rang = sorted(lagen, key=lambda k: (round(k["hinterschnitt"], 3), round(k["ueberhang_anteil"], 3), k["H"],
                                         -k["flaeche_mm2"], hoehenfeld.LAGEN.index(k["lage"])))
    ext = tri.reshape(-1, 3)
    erg = {"modell": Path(modell).name, "dreiecke": int(len(tri)), "volumen_mm3": round(vol, 1),
           "masse_original": [round(float(np.ptp(ext[:, k])), 2) for k in range(3)],
           "lagen": lagen, "vorschlag": rang[0]["lage"], "sekunden": round(time.time() - t0, 1),
           "hinweise": []}
    if max(erg["masse_original"]) < 5:
        erg["hinweise"].append("Das Modell ist kleiner als 5 mm – war es vielleicht in Zoll oder Metern? "
                               "Maßstab prüfen.")
    if rang[0]["hinterschnitt"] > 0.02:
        erg["hinweise"].append("Auch in der besten Lage sind %.0f %% des Volumens Hinterschnitt (K04): von oben "
                               "nicht fräsbar, das Teil wird dort voll." % (rang[0]["hinterschnitt"] * 100))
    _json(aus / "analyse.json", erg)
    return erg


# ------------------------------------------------------------------------------------------ rechnen
def _wz(d, rolle):
    pflicht = ("id", "name", "typ", "d", "l", "n", "f", "fz", "ap")
    fehlt = [k for k in pflicht if d.get(k) in (None, "")]
    if fehlt:
        raise AuftragFehler("Fräser für %s unvollständig (%s)" % (rolle, ", ".join(fehlt)))
    if d["typ"] != "flach":
        raise AuftragFehler("%s: nur Flachfräser (Kugelfräser haben noch keine Schnittwerte für Holz, W09)" % rolle)
    return dict(d)


def rechnen(auftrag_pfad, aus):
    t0 = time.time()
    auftrag_pfad = Path(auftrag_pfad)
    a = json.loads(auftrag_pfad.read_text(encoding="utf-8"))
    aus = Path(aus)
    aus.mkdir(parents=True, exist_ok=True)
    hinweise, fehler = [], []

    tri = netz.lade(auftrag_pfad.parent / a["netz"])
    tri, dz = hoehenfeld.ausrichten(tri, a.get("lage", "+Z"), a.get("drehung_z"), a.get("skala", 1.0))
    Lp, Bp, H = (float(tri[:, :, k].max()) for k in range(3))
    st = a["stock"]
    L, B, Tmin = float(st["L"]), float(st["B"]), float(st["T_min"])
    Tmax = float(st.get("T_max") or Tmin)
    q = QUALITAET[a.get("qualitaet", "normal")]
    modus = a.get("modus", "ausschneiden")
    halten = a.get("halten", "stege")
    w_r = _wz(a["werkzeuge"]["schruppen"], "Schruppen")
    w_s = _wz(a["werkzeuge"].get("schlichten") or a["werkzeuge"]["schruppen"], "Schlichten")
    w_f = _wz(a["werkzeuge"].get("freischneiden") or a["werkzeuge"]["schruppen"], "Freischneiden")
    D = max(w_r["d"], w_f["d"])
    kanal = (2 * D + 1.0) if H > 4 * D else (1.5 * D + 0.5)           # H15: hohe Teile, breiter Kanal

    if H > Tmin + 1e-6:
        raise AuftragFehler("Das Teil ist %.2f mm hoch, das Brett nur %.2f mm (dünnste Stelle) – dickeres Brett "
                            "oder andere Lage" % (H, Tmin))
    z_teil = -(Tmin - H) if modus == "ausschneiden" else 0.0         # Underside of part = underside of board (thinnest)
    rand_lu = WINKEL_ABSTAND + kanal + 1.0
    px = a.get("teil_lage", {}).get("x")
    py = a.get("teil_lage", {}).get("y")
    px = float(px) if px is not None else rand_lu
    py = float(py) if py is not None else rand_lu
    if px < rand_lu - 1e-6 or py < rand_lu - 1e-6:
        hinweise.append("Teil liegt näher als %.1f mm am L-Winkel (H05 + Kanal): auf %.1f/%.1f verschoben"
                        % (rand_lu, max(px, rand_lu), max(py, rand_lu)))
        px, py = max(px, rand_lu), max(py, rand_lu)
    brauch_L, brauch_B = px + Lp + kanal + 3.0, py + Bp + kanal + 3.0
    if L < brauch_L - 1e-6 or B < brauch_B - 1e-6:
        raise AuftragFehler("Das Brett ist zu klein: gebraucht mindestens %.1f × %.1f mm (Teil %.1f × %.1f, Kanal "
                            "%.1f, Abstand zum L-Winkel %.0f mm, H05)" % (brauch_L, brauch_B, Lp, Bp, kanal,
                                                                         WINKEL_ABSTAND))
    if px + Lp + kanal > X_MAX_MITTE + D / 2 or py + Bp + kanal > Y_MAX_MITTE + D / 2:
        raise AuftragFehler("Das Teil reicht über den Verfahrweg (Fräsermitte X ≤ %.0f, Y ≤ %.1f ab Anker 1, M10)"
                            % (X_MAX_MITTE, Y_MAX_MITTE))
    tri = tri + np.array([px, py, z_teil - 0.0 - H + H])        # Underside at z_teil - H … top at z_teil
    tri[:, :, 2] -= H

    res = q["res"]
    while (L + 2 * (D + 2)) * (B + 2 * (D + 2)) / (res * res) > 9_000_000:
        res = round(res + 0.05, 2)
    rand = D + 2.0
    nx, ny = int(math.ceil((L + 2 * rand) / res)), int(math.ceil((B + 2 * rand) / res))
    rs = bahnen.Raster(-rand, -rand, res, nx, ny)
    top, _ = hoehenfeld.rastern(tri, rs.gx0, rs.gy0, res, nx, ny)
    teil = ~np.isnan(top)
    if not teil.any():
        raise AuftragFehler("Das Modell ergibt kein Höhenfeld (leer?)")
    X, Y = np.meshgrid(rs.xs, rs.ys)
    brett = (X >= 0) & (X <= L) & (Y >= 0) & (Y <= B)
    S = np.where(brett, 0.0, bahnen.LUFT)
    R = S.copy()
    teil_polys = bahnen.maske_zu_polygonen(teil, rs, min_flaeche=1.0)
    kanal_m = np.zeros_like(teil)
    steg_m = np.zeros_like(teil)
    if modus == "ausschneiden":
        if halten == "haut":
            boden = -(Tmin - 0.5)                                    # H01, skin down to the thinnest spot (S03)
        else:
            boden = -(Tmax + 0.1)                                    # through, down to 0.1 mm below the thickest spot
        kanal_m = brett & ~teil & bahnen.scheibe_um(teil, kanal, res)
        S[kanal_m] = boden
        if halten == "stege":
            steg_top = -Tmin + 1.5
            for poly in teil_polys:
                ring = poly.buffer(kanal / 2.0).exterior
                n = int(min(8, max(3, round(ring.length / 70.0))))
                breite = 4.0 + D
                for k in range(n):
                    p = ring.interpolate(ring.length * (k + 0.5) / n)
                    p2 = ring.interpolate(ring.length * (k + 0.5) / n + 0.5)
                    tx, ty = p2.x - p.x, p2.y - p.y
                    tl = math.hypot(tx, ty) or 1.0
                    tx, ty = tx / tl, ty / tl
                    lang = np.abs((X - p.x) * tx + (Y - p.y) * ty) <= breite / 2.0
                    quer = np.abs((X - p.x) * -ty + (Y - p.y) * tx) <= kanal + 0.5
                    m = kanal_m & lang & quer
                    steg_m |= m
            S[steg_m] = steg_top
            kanal_m &= ~steg_m
        S[teil] = top[teil]
    else:
        boden = float(np.nanmin(top))
        S[teil & brett] = np.minimum(top[teil & brett], 0.0)
    # Cutter center: H05 distance to the angle, travel, and no further beside the board than necessary
    grenzen = ((X >= WINKEL_ABSTAND + w_r["d"] / 2) & (Y >= WINKEL_ABSTAND + w_r["d"] / 2)
               & (X <= min(X_MAX_MITTE, L + D)) & (Y <= min(Y_MAX_MITTE, B + D))
               & (X >= X_MIN_MITTE) & (Y >= Y_MIN_MITTE))
    tiefe = -float(np.min(np.where(brett, S, 0.0)))
    for rolle, w in (("Schruppen", w_r), ("Schlichten", w_s), ("Freischneiden", w_f)):
        if tiefe > w["l"] - 1.0 + 1e-6:
            raise AuftragFehler("%s: %s schneidet nur %.0f mm tief (Schneidenlänge − 1, W05), gebraucht %.1f mm"
                                % (rolle, w["name"], w["l"] - 1.0, tiefe))
    np.savez_compressed(aus / "soll.npz", S=S.astype(np.float32), gx0=rs.gx0, gy0=rs.gy0, res=res, teil=teil & brett,
                        kanal=kanal_m, steg=steg_m, boden=boden)

    # ---- Bahnen
    nummern = {}
    for w in (w_r, w_s, w_f):
        nummern.setdefault(w["id"], len(nummern) + 1)
    dateien = []                     # (Datei, Titel, Fräser, [(Abschnittstitel, Bahn)], Kennzahlen)
    b1, k1 = bahnen.schruppen(S, rs, w_r, grenzen, R, w_r["ap"], AUFMASS)
    dateien.append(("01_schruppen.nc", "Schruppen (Aufmaß %.1f mm)" % AUFMASS, w_r,
                    [("Schruppen", b1)], k1))
    bereich = brett & (bahnen.scheibe_um(teil, w_s["d"] / 2 + res, res) if modus == "ausschneiden" else brett)
    b2, k2 = bahnen.schlichten_raster(S, rs, w_s, grenzen, bereich, R, q["zeile"])
    bereich_w = brett & (teil if modus == "ausschneiden" else brett)
    b2w, k2w = bahnen.waende(S, rs, w_s, grenzen, bereich_w, R, min(1.0, float(w_s["ap"])))
    dateien.append(("02_schlichten.nc", "Schlichten, Zeilen längs X, Abstand %.2f mm, dann Wände" % q["zeile"], w_s,
                    [("Schlichten Zeilen", b2), ("Waende schlichten", b2w)], {"zeilen": k2, "waende": k2w}))
    if modus == "ausschneiden":
        b3, k3 = bahnen.freischneiden(S, rs, w_f, grenzen, teil_polys, R, w_f["ap"], boden, kanal=kanal)
        if not k3.get("alle_in_grenzen", True):
            fehler.append("Freischneiden: ein Teil der Kontur liegt außerhalb der erlaubten Fräsermitte (H05/M10)")
        dateien.append(("03_freischneiden.nc", "Freischneiden bis Z %.2f (%s)" % (
            boden, "Haltestege" if halten == "stege" else "Haut 0,5 mm"), w_f, [("Freischneiden", b3)], k3))
    for name, titel, w, teile_ab, k in dateien:
        ab = [{"typ": "fraesen", "titel": at, "werkzeug": nummern[w["id"]], "werkzeug_name": w["name"],
               "drehzahl": int(w["n"]), "vorschub": float(w["f"]), "eintauchen": float(w["fz"]),
               "sicher_z": bahnen.SICHER_Z + 2.0, "befehle": b.befehle} for at, b in teile_ab if b.befehle]
        if not ab:
            fehler.append("%s: keine Bahnen (nichts zu tun?)" % name)
            continue
        kopf = ["%s - %s" % (a.get("titel", "Auftrag"), titel),
                "erzeugt von der vibemill-App (vibemill.cam) - nicht von Hand aendern",
                "Brett %.1f x %.1f x %.2f..%.2f, Teil %.1f x %.1f x %.1f bei X%.1f Y%.1f"
                % (L, B, Tmin, Tmax, Lp, Bp, H, px, py)]
        _schreiben(aus / name, post_carvera.gcode(kopf, ab, sicher_z_ende=bahnen.SICHER_Z + 7.0))

    # ---- Check: all files in sequence on the same board
    nc_namen = [d[0] for d in dateien if (aus / d[0]).exists()]
    spec = {"datei": ", ".join(nc_namen), "rohteil": [0.0, L, 0.0, B, -Tmax, 0.0], "durch_z": boden - 0.05,
            "werkzeuge": {str(nummern[w["id"]]): {"typ": "flach", "d": w["d"], "n": int(w["n"]), "f": float(w["f"]),
                                                  "fz": float(w["fz"])} for w in (w_r, w_s, w_f)},
            "hoehenfeld": {"npz": "soll.npz"}}
    _json(aus / "pruefung.json", spec)
    pruef = pruefen(aus, nc_namen, spec)

    # ---- Probe point and setup sheets
    from ..app import bahn as zeitmodell
    infos = {n: zeitmodell.lesen(aus / n) for n in nc_namen}
    P = antaststelle(R, rs, brett, infos)
    if P is None:
        fehler.append("Keine ungefräste Antaststelle auf dem Brett gefunden (S02) – Brett größer wählen")
        P = (5.0, 5.0)
    bilder_zeichnen(aus, S, rs, L, B, px, py, Lp, Bp, P, teil_polys, kanal)
    einrichten, md = anleitung(a, aus, nc_namen, dateien, infos, nummern, P, (L, B, Tmin, Tmax), (Lp, Bp, H),
                               (px, py), modus, halten, boden, pruef, hinweise)
    _json(aus / "einrichten.json", einrichten)
    _schreiben(aus / "EINRICHTEN.md", md)
    mat = "%s %s × %s × %s mm" % (a.get("material", {}).get("name", "Holz"), _zahl(L), _zahl(B),
                                  _zahl(Tmin) if Tmin == Tmax else "%s–%s" % (_zahl(Tmin), _zahl(Tmax)))
    _json(aus / "mappe.json", {"name": a.get("name"), "titel": a.get("titel"), "material": mat,
                               "beschreibung": "Aus %s mit der vibemill-App gerechnet" % Path(a["netz"]).name,
                               "bits": {str(t): fid for fid, t in sorted(nummern.items(), key=lambda kv: kv[1])}})
    erg = {"ok": not fehler and pruef["ok"], "fehler": fehler + pruef["fehler"][:20], "hinweise": hinweise,
           "dateien": nc_namen, "pruefung": pruef, "antaststelle": P, "teil": [Lp, Bp, H], "lage_im_brett": [px, py],
           "boden": boden, "kanal": kanal, "drehung_z": dz, "res": res,
           "laufzeit_min": round(sum(i["dauer_s"] for i in infos.values()) / 60.0, 1),
           "kennzahlen": {d[0]: d[4] for d in dateien}, "sekunden": round(time.time() - t0, 1)}
    _json(aus / "ergebnis.json", erg)
    return erg


def _zahl(v):
    return ("%.2f" % v).rstrip("0").rstrip(".").replace(".", ",")


def pruefen(aus, nc_namen, spec):
    from ..pruefer import Pruefer
    alt = Path.cwd()
    import os
    os.chdir(aus)
    try:
        p = Pruefer(spec)
        je_datei = {}
        for n in nc_namen:
            vor = len(p.fehler)
            p.lauf(n)
            je_datei[n] = ["%s: %s" % (n, f) for f in p.fehler[vor:]]
            p.fehler[vor:] = je_datei[n]
        p.vergleich_hoehenfeld()
        p.bild("pruefung.png")
        zeilen = ["Dateien: %s" % ", ".join(nc_namen),
                  "Laufzeit (Prüfer, ohne Wechsel): %.1f min" % p.zeit_min]
        zeilen += ["  %s: %s" % (k, v) for k, v in p.bericht_vergleich.items()]
        zeilen += ["HINWEIS %s" % h for h in p.hinweise[:10]]
        zeilen += ["FEHLER %s" % f for f in p.fehler[:60]]
        zeilen.append("ERGEBNIS: %s" % ("OK" if not p.fehler else "FEHLER %d" % len(p.fehler)))
        _schreiben("pruefung.txt", "\n".join(zeilen) + "\n")
        return {"ok": not p.fehler, "fehler": p.fehler[:60], "hinweise": p.hinweise[:10],
                "vergleich": {k: (v if isinstance(v, (int, float, str)) else str(v))
                              for k, v in p.bericht_vergleich.items()},
                "ergebnis": "OK" if not p.fehler else "FEHLER %d" % len(p.fehler)}
    finally:
        os.chdir(alt)


def antaststelle(R, rs, brett, infos):
    """S02/S07: spot on UNMILLED board (3 mm clearance to every cut, 4 mm from the edge), as far lower left as possible.
    Preferably inside the path rectangle of all files."""
    from scipy import ndimage
    gefraest = brett & (R < -0.001)
    abstand = ndimage.distance_transform_edt(~gefraest) * rs.res
    X, Y = np.meshgrid(rs.xs, rs.ys)
    L = float(X[brett].max())
    B = float(Y[brett].max())
    frei = brett & (abstand >= 3.0) & (X >= 4) & (Y >= 4) & (X <= L - 4) & (Y <= B - 4)
    if not frei.any():
        return None
    innen = np.ones_like(frei)
    for i in infos.values():
        mn, mx = i["g1_min"], i["g1_max"]
        if mn[0] is None:
            continue
        innen &= (X >= mn[0]) & (X <= mx[0]) & (Y >= mn[1]) & (Y <= mx[1])
    kand = frei & innen if (frei & innen).any() else frei
    score = np.where(kand, X + Y, np.inf)
    j, i = np.unravel_index(np.argmin(score), score.shape)
    return (round(float(X[j, i])), round(float(Y[j, i]))) if abs(X[j, i] - round(X[j, i])) < 0.5 else \
        (round(float(X[j, i]), 1), round(float(Y[j, i]), 1))


def bilder_zeichnen(aus, S, rs, L, B, px, py, Lp, Bp, P, teil_polys, kanal):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    brett = S > bahnen.LUFT / 2
    h = np.where(brett, S, np.nan)
    ls = LightSource(azdeg=315, altdeg=40)
    hh = np.nan_to_num(h, nan=np.nanmin(h) - 1)
    rgb = ls.shade(hh, cmap=plt.cm.copper, vert_exag=2, blend_mode="soft")
    rgb[~brett] = [1, 1, 1, 1]
    fig, ax = plt.subplots(figsize=(9, 9 * (B + 30) / (L + 30)), dpi=100)
    ax.imshow(rgb, origin="lower", extent=[rs.gx0, rs.gx0 + rs.nx * rs.res, rs.gy0, rs.gy0 + rs.ny * rs.res])
    ax.plot([0, L, L, 0, 0], [0, 0, B, B, 0], "-", color="#333", lw=1)
    ax.plot([-6, -6, L * 0.4], [B * 0.6, -6, -6], "-", color="#2a6fd6", lw=6, solid_capstyle="butt")
    ax.text(-4, -10, "L-Winkel / Anker 1", color="#2a6fd6", fontsize=9, va="top")
    ax.plot([P[0]], [P[1]], "o", ms=12, mfc="#e3342f", mec="white", mew=2)
    ax.annotate("Antaststelle X %s / Y %s" % (_zahl(P[0]), _zahl(P[1])), (P[0], P[1]), xytext=(12, 10),
                textcoords="offset points", color="#e3342f", fontsize=10, weight="bold")
    for poly in teil_polys:
        xx, yy = poly.exterior.xy
        ax.plot(xx, yy, "-", color="cyan", lw=0.8)
    ax.set_xlim(-14, L + 8)
    ax.set_ylim(-14, B + 8)
    ax.set_aspect("equal")
    ax.set_title("Aufspannen: Brett %s × %s mm, Teil bei X %s / Y %s" % (_zahl(L), _zahl(B), _zahl(px), _zahl(py)))
    fig.tight_layout()
    fig.savefig(Path(aus) / "aufspannung.png")
    plt.close(fig)


def anleitung(a, aus, nc_namen, dateien, infos, nummern, P, brett, teil, lage, modus, halten, boden, pruef, hinweise):
    L, B, Tmin, Tmax = brett
    Lp, Bp, H = teil
    titel = a.get("titel", "Auftrag")
    werkzeug_je = {d[0]: d[2] for d in dateien}
    blaetter = {}
    md = ["# %s · aus %s (vibemill-App)" % (titel, Path(a["netz"]).name), "",
          "Gerechnet von der vibemill-App ohne KI: gleiche Eingabe gibt gleiche Dateien. Alle Werte unten gelten nur "
          "für diese Fassung.", "",
          "## Material und Maße", "",
          "- Material: %s" % a.get("material", {}).get("name", "Holz"),
          "- Brett: %s × %s mm, Dicke %s mm. **Messfenster:** Dicke an der Antaststelle messen; liegt sie außerhalb "
          "%s–%s mm: STOPP, neu rechnen lassen (H10)." % (_zahl(L), _zahl(B), _zahl(Tmin) if Tmin == Tmax else
                                                           "%s–%s" % (_zahl(Tmin), _zahl(Tmax)),
                                                           _zahl(Tmin - 0.2), _zahl(Tmax + 0.2)),
          "- Teil: %s × %s × %s mm, liegt bei X %s / Y %s ab Brettecke" % (_zahl(Lp), _zahl(Bp), _zahl(H),
                                                                       _zahl(lage[0]), _zahl(lage[1])),
          "", "## Aufspannen", "",
          "- L-Winkel an Anker 1, Brett in die Ecke schieben, vollflächig auf Doppelklebeband (H03), MDF-Opferplatte "
          "drunter (H06).",
          "- Antaststelle: **X %s / Y %s ab Brettecke**, auf ungefrästem Brett (S02). Sie bleibt für alle Dateien "
          "dieselbe." % (_zahl(P[0]), _zahl(P[1])),
          "- Kein Fräsweg kommt näher als 8 mm an den L-Winkel (H05); er bleibt dran.",
          "", "![Aufspannen](aufspannung.png)", "", "## Fräser", ""]
    for fid, t in sorted(nummern.items(), key=lambda kv: kv[1]):
        w = next(d[2] for d in dateien if d[2]["id"] == fid)
        md.append("- **T%d %s** – %s Dose, Etikett „%s“. %s" % (t, w["name"], (w.get("dose") or "?").upper(),
                                                                 w.get("etikett", ""), w.get("erkennung", "")))
    md += ["", "## Dateien", ""]
    for nr, n in enumerate(nc_namen, 1):
        info = infos[n]
        w = werkzeug_je[n]
        t = nummern[w["id"]]
        mn = info["g1_min"]
        ox, oy = round(P[0] - mn[0], 1), round(P[1] - mn[1], 1)
        aussen = ox < 0 or oy < 0
        danach = {"01_schruppen.nc": "Das Teil ist grob da, mit %.1f mm Aufmaß und Treppen an Schrägen." % AUFMASS,
                  "02_schlichten.nc": "Die Oberfläche ist fertig; feine Zeilenspuren sind normal.",
                  "03_freischneiden.nc": ("Das Teil hängt nur noch an %s." % (
                      "den Haltestegen – nach dem Lauf mit Cutter oder Feinsäge lösen, dann schleifen"
                      if halten == "stege" else "0,5 mm Haut – herausdrücken, Reste mit Cutter und Schleifpapier"))}.get(n, "")
        blatt = {
            "stock": [L, B, Tmin], "origin": "Anchor 1, X 0 / Y 0",
            "z_probe": "Relative to Path Origin: X %s / Y %s → Antaststelle X %s / Y %s ab Brettecke%s"
                       % (_zahl(ox), _zahl(oy), _zahl(P[0]), _zahl(P[1]),
                          " (roter Punkt liegt diesmal links/unten AUSSERHALB des grünen Rechtecks, auf dem "
                          "ungefrästen Rand – so gewollt)" if aussen else ""),
            "z_probe_versatz": [ox, oy], "antaststelle": list(P),
            "leveling": "aus (S08)", "winkel": "bleibt dran (alle Bahnen ≥ 8 mm entfernt)",
            "werkzeug": t, "laufzeit_min": round(info["dauer_s"] / 60.0, 1), "danach": danach,
            "aufspannung": "A", "quelle": "vibemill-App",
        }
        blaetter[n] = blatt
        md += ["### %d. %s" % (nr, n), "",
               "- Makera: File Storage → gcodes → %s → %s → Select" % (a.get("name", ""), n),
               "- Set Stock: %s × %s × %s mm" % (_zahl(L), _zahl(B), _zahl(Tmin)),
               "- Set Origin: Anchor 1, X 0 / Y 0 (S04)",
               "- Auto Z Probe: %s" % blatt["z_probe"],
               "- Auto Leveling: aus (S08)",
               "- Fräser: **T%d %s**, %s Dose" % (t, w["name"], (w.get("dose") or "?").upper()),
               "- Laufzeit etwa %s min (vibemill-Zeitmodell)" % _zahl(blatt["laufzeit_min"]),
               "- Danach: %s" % danach, ""]
    md += ["## Prüfung", "",
           "Alle Dateien nacheinander simuliert und gegen das Modell verglichen (Höhenfeld, Prüfer): **%s**."
           % pruef["ergebnis"], ""]
    md += ["- %s: %s" % (k, v) for k, v in pruef["vergleich"].items()]
    md += ["", "![Simulation](pruefung.png)", ""]
    if hinweise:
        md += ["## Hinweise", ""] + ["- %s" % h for h in hinweise] + [""]
    md += ["## Sicherheit", "", "- Brille, Staubhaube zu, Sauger an. Beim Laufen nicht in die Maschine greifen.", ""]
    from ..app.mappen import CHECKLISTE
    return {"stock": [L, B, Tmin], "dateien": blaetter, "antaststelle": list(P), "checkliste": CHECKLISTE,
            "modus": modus, "halten": halten}, "\n".join(md)


def pruefen_ordner(eingabe, aus):
    """Check a finished job folder: every .nc must be listed in pruefung.json ("datei"), all run in sequence on the
    same board through the checker (as in rechnen), compared with soll.npz. Unchecked files = error."""
    import shutil
    e, a = Path(eingabe), Path(aus)
    a.mkdir(parents=True, exist_ok=True)
    try:
        spec = json.loads((e / "pruefung.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise AuftragFehler("pruefung.json fehlt oder ist kaputt: %s" % ex)
    if not isinstance(spec, dict) or not spec.get("hoehenfeld") or not spec.get("rohteil"):
        raise AuftragFehler("pruefung.json ohne „rohteil“ und „hoehenfeld“: so prüft vibemill hier nicht")
    namen = [n.strip() for n in str(spec.get("datei") or "").split(",") if n.strip()]
    alle = sorted(f.name for f in e.glob("*.nc"))
    if not namen:
        raise AuftragFehler("pruefung.json nennt keine Datei („datei“)")
    fehlt = [n for n in namen if n not in alle]
    if fehlt:
        raise AuftragFehler("pruefung.json nennt %s, die Datei fehlt im Ordner" % ", ".join(fehlt))
    ungeprueft = [n for n in alle if n not in namen]
    if ungeprueft:
        raise AuftragFehler("%s steht nicht in pruefung.json – ungeprüft geht nichts an die Fräse" % ", ".join(ungeprueft))
    for f in [e / n for n in namen] + list(e.glob("*.npz")):
        shutil.copy2(f, a / f.name)
    pr = pruefen(a, namen, spec)
    erg = {"ok": bool(pr["ok"]), "fehler": pr["fehler"], "hinweise": pr["hinweise"], "dateien": namen,
           "vergleich": pr.get("vergleich", {})}
    _json(a / "ergebnis.json", erg)
    return erg


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("analyse", "rechnen", "platine", "pruefen"):
        print(__doc__)
        sys.exit(2)
    from . import gerber, platine
    try:
        if sys.argv[1] == "platine":                 # Gerber + drill file, cam/platine.py
            erg = platine.rechnen(sys.argv[2], sys.argv[3])
        elif sys.argv[1] == "pruefen":               # finished job folder from vibeFab
            erg = pruefen_ordner(sys.argv[2], sys.argv[3])
        else:
            erg = analyse(sys.argv[2], sys.argv[3]) if sys.argv[1] == "analyse" else rechnen(sys.argv[2], sys.argv[3])
    except (AuftragFehler, netz.NetzFehler, post_carvera.PostFehler, gerber.GerberFehler, platine.PlatinenFehler) as ex:
        Path(sys.argv[3]).mkdir(parents=True, exist_ok=True)
        _json(Path(sys.argv[3]) / "ergebnis.json", {"ok": False, "fehler": [str(ex)]})
        print("FEHLER:", ex)
        sys.exit(3)
    print(json.dumps({k: erg[k] for k in erg if k in ("ok", "fehler", "vorschlag", "dateien", "laufzeit_min")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
