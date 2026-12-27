# -*- coding: utf-8 -*-
"""STEP → STL in FreeCAD (freecadcmd). Runs locally via pfade.freecad_skript (VIBEMILL_ARGS/VIBEMILL_AUS) or on
the compute server (environment freecad-1.1.3) with fixed paths: eingabe/modell.step → eingabe/modell.stl.

Fixed mesh fineness (0.01 mm chord error, 0.1 rad), so the same STEP always gives the same mesh.
"""
import json
import os

import FreeCAD  # noqa: F401
import MeshPart
import Part

if os.environ.get("VIBEMILL_ARGS"):
    args = json.loads(os.environ["VIBEMILL_ARGS"])
    aus_json = os.environ["VIBEMILL_AUS"]
else:
    args = {"step": "eingabe/modell.step", "stl": "eingabe/modell.stl"}
    aus_json = "eingabe/step_netz.json"
try:
    form = Part.read(args["step"])
    netz = MeshPart.meshFromShape(Shape=form, LinearDeflection=0.01, AngularDeflection=0.1, Relative=False)
    netz.write(args["stl"])
    erg = {"ok": True, "dreiecke": int(netz.CountFacets), "volumen": float(form.Volume),
           "fehler": "" if form.isValid() else "STEP-Form ist laut FreeCAD nicht gültig"}
except Exception as ex:  # noqa: BLE001
    erg = {"ok": False, "fehler": "STEP nicht lesbar: %s" % ex}
with open(aus_json, "w", encoding="utf-8") as f:
    json.dump(erg, f)
os._exit(0)
