# -*- coding: utf-8 -*-
"""vibemill counter-check [P01]: deliberately builds broken copies of a GOOD file and requires the checker to report one finding for each.

General for any vibemill file (parts mode), not for a specific project. Each case carries the rule ID it proves. regeln.py requires a case with its marker here for every rule with gegenprobe = true.
[P07] Strict:
  - Mandatory cases (gegenprobe = true in the rule set) whose pattern does not match count as NOT FOUND.
  - Only genuine non-applicability (e.g. only one tool in the file) may be skipped.
  - A broken copy that is byte-identical to the original counts as NOT FOUND.
Usage (FreeCAD Python, needs numpy):  python -I gegenprobe.py <gut.nc> <vorgabe.json> <arbeitsordner>
Last line: GEGENPROBE: n/m gefunden.
"""
import json
import os
import re
import subprocess
import sys
import tomllib

HIER = os.path.dirname(os.path.abspath(__file__))
PRUEFER = os.path.join(HIER, "pruefer.py")
REGELN = os.path.join(os.path.dirname(HIER), "regeln", "regeln.toml")


def pflicht_ids():
    with open(REGELN, "rb") as f:
        return sorted(r["id"] for r in tomllib.load(f)["regel"] if r.get("gegenprobe"))


def faelle(z, spec):
    """-> (cases, pattern_missing, not_applicable). cases: (rule, name, expected, lines)."""
    out, muster_fehlt, nicht_anwendbar = [], [], []
    wechsel = [i for i, l in enumerate(z) if re.fullmatch(r"T\d+ M6", l)]
    m3 = [i for i, l in enumerate(z) if l.startswith("M3 S")]

    def fall(regel, name, erwartet, f):
        k = list(z)
        if f(k) is False:
            muster_fehlt.append((regel, name))
            return
        out.append((regel, name, erwartet, k))

    def ersetze_erste(k, muster, neu, ab=0, bis=None):
        for i in range(ab, bis if bis is not None else len(k)):
            if re.search(muster, k[i]):
                k[i] = re.sub(muster, neu, k[i], count=1)
                return True
        return False

    def ersetze_alle(k, muster, neu, ab=0, bis=None):
        n = 0
        for i in range(ab, bis if bis is not None else len(k)):
            if re.search(muster, k[i]):
                k[i] = re.sub(muster, neu, k[i])
                n += 1
        return n > 0

    if not wechsel or not m3:
        muster_fehlt.append(("S01", "keine Werkzeugwechsel 'T<n> M6' / kein M3 gefunden"))
        return out, muster_fehlt, nicht_anwendbar
    erst, bis = wechsel[0], (wechsel[1] if len(wechsel) >= 2 else len(z))
    # [S01] alte Schreibweise -> Makera Studio liest die Datei als leer
    fall("S01", "M6 vor T", "[S01]", lambda k: k.__setitem__(erst, "M6 " + k[erst].split()[0]))
    if len(wechsel) >= 2:
        i2, t1 = wechsel[1], z[erst].split()[0]
        # before the change there is "M493.2 T-1" (the mill always asks, [M13]): look for M5 before it
        m5 = i2 - 2 if z[i2 - 1] == "M493.2 T-1" else i2 - 1
        # [M01] M5 removed before the second change (spindle still running)
        fall("M01", "M5 vor M6 fehlt", "[M01]", lambda k: (k.pop(m5), None)[1] if k[m5] == "M5" else False)
        # [M02] second change to the active tool, without "M493.2 T-1" before it -> no prompt, no length measurement
        def gleich(k):
            k[i2] = t1 + " M6"
            if k[i2 - 1] == "M493.2 T-1":
                k.pop(i2 - 1)
        fall("M02", "gleiches Werkzeug zweimal", "[M02]", gleich)
    else:
        nicht_anwendbar.append(("M01", "nur ein Werkzeug in der Datei"))
        nicht_anwendbar.append(("M02", "nur ein Werkzeug in der Datei"))
    # [M03] F on a rapid move
    fall("M03", "F auf G0", "[M03]", lambda k: ersetze_erste(k, r"^(G0 Z[-\d.]+)$", r"\1 F3000", erst))
    # [M04] a cutting move in the material as a rapid move
    fall("M04", "Eilgang im Material", "[M04]",
         lambda k: ersetze_erste(k, r"^G1 (X[-\d.]+ Y[-\d.]+ Z-[\d.]+) F\d+$", r"G0 \1", m3[0]))
    # [P08] Error-type catalog (comparison with a commercial CAM): speed, feed, stopped spindle, plunging, G4, axis
    # [M07] Speed above the table / feed above the tool value
    fall("M07", "Drehzahl 14000", "[M07] Drehzahl", lambda k: ersetze_erste(k, r"^M3 S\d+$", "M3 S14000", erst))
    fall("M07", "Vorschub F9000", "[M07] Vorschub",
         lambda k: ersetze_erste(k, r"^(G1 X[-\d.]+ Y[-\d.]+ Z-[\d.]+) F\d+$", r"\1 F9000", m3[0]))
    # [M21] Cutting with the spindle stopped (first M3 missing) / plunging at full feed
    fall("M21", "Spindel steht", "[M21] Schnitt bei stehender",
         lambda k: (k.__setitem__(m3[0], "(M3 entfernt)"), None)[1])
    fall("M21", "Eintauchen F1000", "[M21] Eintauchen",
         lambda k: ersetze_erste(k, r"^(G1 X[-\d.]+ Y[-\d.]+ Z-[\d.]+) F300$", r"\1 F1000", m3[0]))
    # [M15] G4 P in Millisekunden gedacht
    fall("M15", "G4 P2000", "[M15]", lambda k: ersetze_erste(k, r"^G4 P[\d.]+$", "G4 P2000"))
    # [M17] Move with the A axis
    fall("M17", "A-Achse", "[M17]", lambda k: ersetze_erste(k, r"^(G1 X[-\d.]+ Y[-\d.]+ Z-[\d.]+)( F\d+)$",
                                                            r"\1 A10.000\2", m3[0]))
    tief = "Z%.3f" % spec["durch_z"]
    # [H01] Cutout 0.6 mm deeper: through the skin into the bed
    fall("H01", "durch die Haut", "[H01]",
         lambda k: ersetze_alle(k, re.escape(tief) + r"\b", "Z%.3f" % (spec["durch_z"] - 0.6)))
    # [H01] Cutout 1 mm too shallow: parts are not held by the skin but by 1.5 mm of wood
    fall("H01", "Ausschnitt zu flach", "nicht bis Z",
         lambda k: ersetze_alle(k, re.escape(tief) + r"\b", "Z%.3f" % (spec["durch_z"] + 1.0)))
    # [P03] Bahnen des ersten Werkzeugs 1 mm versetzt -> schneidet in die Teile
    fall("P03", "Bahn 1 mm versetzt", "[P03]",
         lambda k: [k.__setitem__(i, re.sub(r"X(-?\d+\.\d+)", lambda m: "X%.3f" % (float(m.group(1)) + 1.0), k[i]))
                    for i in range(erst, bis)])
    return out, muster_fehlt, nicht_anwendbar


def main():
    gut, vorgabe, ordner = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(ordner, exist_ok=True)
    # [M03] post_carvera now writes modal output ("X68.65 Z-8.732"). The patterns below look for full lines ("G1 X.. Y.. Z-.. F.."): write them out in full first, with the same meaning and line count.
    sys.path.insert(0, os.path.dirname(HIER))
    from vibemill.post_carvera import ausschreiben
    z = ausschreiben(open(gut, encoding="ascii").read()).split("\n")
    spec = json.load(open(vorgabe, encoding="utf-8"))
    liste, muster_fehlt, nicht_anwendbar = faelle(z, spec)
    gefunden, gesamt = 0, len(liste) + len(muster_fehlt)
    for regel, name, erwartet, k in liste:
        if k == z:
            print("[%s] %-24s NICHT GEFUNDEN   Kopie ist gleich dem Original (Fall baut nichts ein)" % (regel, name))
            continue
        p = os.path.join(ordner, "%s_%s.nc" % (regel, re.sub(r"\W+", "_", name)))
        open(p, "w", encoding="ascii", newline="\n").write("\n".join(k))
        r = subprocess.run([sys.executable, "-I", PRUEFER, p, vorgabe, p + ".png"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        fehler = [l for l in r.stdout.splitlines() if l.startswith("FEHLER")]
        ok = any(erwartet in l for l in fehler) and "ERGEBNIS: FEHLER" in r.stdout
        gefunden += ok
        zeile = next((l for l in fehler if erwartet in l), (r.stdout + r.stderr).strip().splitlines()[-1:] or ["-"])
        print("[%s] %-24s %s   %s" % (regel, name, "GEFUNDEN" if ok else "NICHT GEFUNDEN", str(zeile)[:110]))
    for regel, name in muster_fehlt:
        print("[%s] %-24s NICHT GEFUNDEN   Muster greift nicht in dieser Datei" % (regel, name))
    gedeckt = {r for r, *_ in liste} | {r for r, _ in nicht_anwendbar}
    for pid in pflicht_ids():
        if pid not in gedeckt:
            gesamt += 1
            print("[%s] %-24s NICHT GEFUNDEN   Pflichtfall fehlt in gegenprobe.py" % (pid, "-"))
    for regel, grund in nicht_anwendbar:
        print("NICHT ANWENDBAR [%s] %s" % (regel, grund))
    print("GEGENPROBE: %d/%d gefunden" % (gefunden, gesamt))


if __name__ == "__main__":
    main()
