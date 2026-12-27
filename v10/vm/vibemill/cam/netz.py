# -*- coding: utf-8 -*-
"""Load 3D meshes: STL (binary/ASCII), 3MF (also Bambu/Prusa with components in sub-files), OBJ.

Result is always: triangles as a numpy array (n, 3, 3) in millimeters. STEP is read by step_netz.py in FreeCAD.
"""
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

KERN = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
PROD = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}"
EINHEIT = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}


class NetzFehler(Exception):
    pass


def lade(pfad):
    p = Path(pfad)
    ext = p.suffix.lower()
    if ext == ".stl":
        tri = _stl(p.read_bytes())
    elif ext == ".3mf":
        tri = _3mf(p)
    elif ext == ".obj":
        tri = _obj(p.read_text(encoding="utf-8", errors="replace"))
    else:
        raise NetzFehler("Dateityp %s kenne ich nicht (STL, 3MF, OBJ; STEP über FreeCAD)" % ext)
    tri = np.asarray(tri, dtype=np.float64).reshape(-1, 3, 3)
    if not len(tri):
        raise NetzFehler("Das Modell enthält keine Dreiecke")
    if not np.isfinite(tri).all():
        raise NetzFehler("Das Modell enthält ungültige Koordinaten")
    return tri


def _stl(b):
    if len(b) >= 84:
        n = struct.unpack("<I", b[80:84])[0]
        if 84 + 50 * n == len(b):
            dt = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
            return np.frombuffer(b, dtype=dt, count=n, offset=84)["v"].astype(np.float64)
    text = b.decode("ascii", "replace")
    werte = re.findall(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", text)
    if not werte:
        raise NetzFehler("STL weder binär noch ASCII lesbar")
    return np.array(werte, dtype=np.float64).reshape(-1, 3, 3)


def _matrix(text):
    if not text:
        return np.eye(4)
    w = [float(v) for v in text.split()]
    m = np.eye(4)
    m[:3, :3] = np.array(w[:9]).reshape(3, 3)        # Zeilen: x' = x*m00 + y*m10 + z*m20 + m30
    m[3, :3] = w[9:12]
    return m


def _anwenden(tri, m):
    p = np.concatenate([tri.reshape(-1, 3), np.ones((tri.size // 3, 1))], axis=1) @ m
    return p[:, :3].reshape(-1, 3, 3)


def _3mf(pfad):
    with zipfile.ZipFile(pfad) as z:
        namen = {n.lower(): n for n in z.namelist()}
        wurzel_name = next((namen[n] for n in namen if n.endswith("3d/3dmodel.model")), None)
        if wurzel_name is None:
            raise NetzFehler("3MF ohne 3D/3dmodel.model")
        dokumente = {}

        def dok(name):
            key = name.lstrip("/").lower()
            if key not in dokumente:
                if key not in namen:
                    raise NetzFehler("3MF verweist auf fehlende Datei %s" % name)
                dokumente[key] = ET.fromstring(z.read(namen[key]))
            return dokumente[key]

        wurzel = dok(wurzel_name)
        faktor = EINHEIT.get(wurzel.get("unit", "millimeter"), 1.0)

        def objekt(datei, oid, m, tiefe=0):
            if tiefe > 16:
                raise NetzFehler("3MF: Komponenten zu tief verschachtelt")
            d = dok(datei)
            for o in d.iter(KERN + "object"):
                if o.get("id") != oid:
                    continue
                out = []
                mesh = o.find(KERN + "mesh")
                if mesh is not None:
                    v = np.array([[float(e.get("x")), float(e.get("y")), float(e.get("z"))]
                                  for e in mesh.find(KERN + "vertices").iter(KERN + "vertex")], dtype=np.float64)
                    f = np.array([[int(e.get("v1")), int(e.get("v2")), int(e.get("v3"))]
                                  for e in mesh.find(KERN + "triangles").iter(KERN + "triangle")], dtype=np.int64)
                    if len(f):
                        out.append(_anwenden(v[f], m))
                comps = o.find(KERN + "components")
                if comps is not None:
                    for c in comps.iter(KERN + "component"):
                        ziel = c.get(PROD + "path") or datei
                        out += objekt(ziel, c.get("objectid"), _matrix(c.get("transform")) @ m, tiefe + 1)
                return out
            raise NetzFehler("3MF: Objekt %s fehlt in %s" % (oid, datei))

        teile = []
        build = wurzel.find(KERN + "build")
        items = list(build.iter(KERN + "item")) if build is not None else []
        if not items:
            raise NetzFehler("3MF ohne Bauteile (build)")
        for it in items:
            teile += objekt(it.get(PROD + "path") or wurzel_name, it.get("objectid"), _matrix(it.get("transform")))
        if not teile:
            raise NetzFehler("3MF ohne Dreiecke")
        return np.concatenate(teile) * faktor


def _obj(text):
    v, tri = [], []
    for z in text.splitlines():
        t = z.split()
        if not t:
            continue
        if t[0] == "v" and len(t) >= 4:
            v.append([float(t[1]), float(t[2]), float(t[3])])
        elif t[0] == "f" and len(t) >= 4:
            idx = [int(s.split("/")[0]) for s in t[1:]]
            idx = [i - 1 if i > 0 else len(v) + i for i in idx]
            for k in range(1, len(idx) - 1):
                tri.append([idx[0], idx[k], idx[k + 1]])
    if not tri:
        raise NetzFehler("OBJ ohne Flächen")
    return np.array(v, dtype=np.float64)[np.array(tri)]


def volumen(tri):
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    return float(abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0)
