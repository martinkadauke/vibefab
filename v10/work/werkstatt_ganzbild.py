"""vibeFab: a photo of the finished whole for a project that was designed outside vibeFab. Each board had its picture, but the whole had none,
although its model lay in the project's folder all along.

The newest FreeCAD model in Projects/<name> is read as it is shown there: what is visible, in its colours, assembled. Blender photographs it like vibeFab's own projects (werkstatt_render). Made by itself whenever the model is
newer than the photo; nothing is written into the project.   bilder(name) -> addresses · bild(name, n) -> (type, bytes) · waechter()"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import quote

import werkstatt_ablage as ABLAGE
import werkstatt_vibemill as V
from werkstatt_merker import Merker

DATEN = ABLAGE.werkstatt('ganzbild')
LESART = '5'          # how a FreeCAD file is read (2: a folder hides nothing, meshes too, the names as read. 4: where a body stands, only the thing itself, bodies of a house of any size. 5: what the folder says it is made of)
FASSUNG = '4'          # (2: the common light, blender_licht.py. 3: grain also on small things)
NICHT = re.compile(r'probe|test|lehre|spann|werkzeug|alt\b|backup', re.I)
_merk = {}

# which bodies of a FreeCAD file belong to the thing. One rule for both that ask: LESEN below, in the CAD environment, and koerper()
SICHT = r'''
import re
def sichtbare(doc, gui):
    """doc: Document.xml, gui: GuiDocument.xml or None, both as elements -> f(name of an object): does it belong? What is switched off does not: a tool, the solid something was cut from. But a whole folder that is switched
    off is only out of the way for the moment (24 Dec 2026: he had last looked at the cellar of his house, storeys and roof were folders switched off, and 149 of 200 bodies were missing in the picture and in the project).
    Folders with trial pieces, sections and copies for the printer stay out"""
    an = {}
    for v in gui.iter("ViewProvider") if gui is not None else ():
        for p in v.iter("Property"):
            if p.get("name") == "Visibility" and p.find("Bool") is not None: an[v.get("name")] = p.find("Bool").get("value") == "true"
    typ = {o.get("name"): o.get("type") or "" for o in doc.find("Objects").iter("Object")}
    eltern, ordner, label = {}, {}, {}
    for o in doc.find("ObjectData").iter("Object"):
        n = o.get("name")
        for p in o.iter("Property"):
            if p.get("name") == "Label" and p.find("String") is not None: label[n] = p.find("String").get("value") or ""
            if p.get("name") == "Group":          # (App::Part and Body hide what is in them; a folder does not: of a saw of six bodies nothing had been left)
                ziel = eltern if typ.get(n) in ("App::Part", "PartDesign::Body") else ordner if typ.get(n) == "App::DocumentObjectGroup" else None
                if ziel is not None:
                    for l in p.iter("Link"): ziel[l.get("value")] = n
    nicht = re.compile(r"probe|test|lehre|schnitt|spann|werkzeug|hilfs|referenz|variante|druck|export|platte_?\d|backup|(?:^|[ ._-])alt(?:$|[ ._-])", re.I)
    def weg(n, tief=0):          # (is it, or what it lies in, a folder switched off?)
        g = ordner.get(n)
        if not g or tief > 8: return False
        namen, q = [], g
        while q and len(namen) < 9: namen.append(label.get(q, q)); q = ordner.get(q)
        if any(nicht.search(x) for x in namen): return False
        return not an.get(g, True) or weg(g, tief + 1)
    def zeigt(n, tief=0):
        return (an.get(n, True) or weg(n)) and (tief > 8 or n not in eltern or zeigt(eltern[n], tief + 1))
    # one file, several views of the same thing side by side: put together, laid out for the printer, cut open, in three thicknesses to compare. The project is the thing put together; the other views stay out as long as something is left
    ganz = re.compile(r"einbau|eingebaut|montage|zusammen|gebrauchslage|geschlossen", re.I)
    neben = re.compile(r"druck(?:platte|lage|bett|position|ausrichtung|pause)|bett ?(?:fl|x\d|a\d|p\d)|variante|vergleich|explosion|schnitt|coupon|probe|lehre|testring|einzeln", re.I)
    def oben(n):
        g, tief = ordner.get(n) or eltern.get(n), 0
        while g and tief < 9 and (ordner.get(g) or eltern.get(g)): g, tief = ordner.get(g) or eltern.get(g), tief + 1
        return g
    def neb(g):          # ("1 Master + Stem + Lehre" is no gauge: what comes first is what it is)
        t = label.get(g, g).split(" + ")[0] if g else ""
        return bool(neben.search(t)) and not ganz.search(t)
    koerper = {o.get("name") for o in doc.find("ObjectData").iter("Object") for p in o.iter("Property") if p.get("name") in ("Shape", "Mesh") and typ.get(o.get("name")) not in ("App::Part", "PartDesign::Body", "App::DocumentObjectGroup")}
    sieht = [oben(n) for n in koerper if zeigt(n)]
    aus = {g for g in sieht if neb(g)}
    if all(g in aus for g in sieht): aus = set()
    def da(n, tief=0): return zeigt(n) and oben(n) not in aus
    def wo(n):          # (the folders it lies in, from the inside out: "1 Zahnräder (Messing, CNC)")
        l, g = [], ordner.get(n) or eltern.get(n)
        while g and len(l) < 9: l.append(label.get(g, g)); g = ordner.get(g) or eltern.get(g)
        return " / ".join(l)
    da.ordner = wo
    da.daneben = lambda n: bool(aus) and zeigt(n) and oben(n) in aus
    da.geholt = lambda n: not an.get(n, True) and da(n)
    # where a body stands: a mesh is stored without its own place, a shape with it; the place of the assembly (App::Part) it lies in is stored in neither. Without it a part once stood 109 mm away from where it belongs.
    lage = {}
    for o in doc.find("ObjectData").iter("Object"):
        for p in o.iter("Property"):
            q = p.find("PropertyPlacement")
            if p.get("name") == "Placement" and q is not None:
                x, y, z, w = (float(q.get(k) or 0) for k in ("Q0", "Q1", "Q2", "Q3")); s = x * x + y * y + z * z + w * w or 1
                m = [[1 - 2 * (y * y + z * z) / s, 2 * (x * y - z * w) / s, 2 * (x * z + y * w) / s, float(q.get("Px") or 0)], [2 * (x * y + z * w) / s, 1 - 2 * (x * x + z * z) / s, 2 * (y * z - x * w) / s, float(q.get("Py") or 0)],
                     [2 * (x * z - y * w) / s, 2 * (y * z + x * w) / s, 1 - 2 * (x * x + y * y) / s, float(q.get("Pz") or 0)]]
                if any(abs(m[i][k] - (i == k)) > 1e-6 for i in range(3) for k in range(4)): lage[o.get("name")] = m
    def mal(a, b): return [[sum(a[i][q] * b[q][k] for q in range(3)) + (a[i][3] if k == 3 else 0) for k in range(4)] for i in range(3)]
    def ort(n, netz=False):          # -> 3 rows of 4, or None where nothing is to be moved
        m = lage.get(n) if netz else None
        g, tief = eltern.get(n), 0
        while g and tief < 9:
            if typ.get(g) == "App::Part" and g in lage: m = mal(lage[g], m) if m else lage[g]
            g, tief = eltern.get(g), tief + 1
        return m
    da.ort = ort
    return da
'''

LESEN = SICHT + r'''
import io, json, re, struct, sys, zipfile, tempfile, os
import xml.etree.ElementTree as ET
from OCP.BRep import BRep_Builder
from OCP.BRepTools import BRepTools
from OCP.TopoDS import TopoDS_Shape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.StlAPI import StlAPI_Writer
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.gp import gp_Trsf
from OCP.TopLoc import TopLoc_Location
quelle, ziel = sys.argv[1:3]
z = zipfile.ZipFile(quelle); da = set(z.namelist()); gui = {}
if "GuiDocument.xml" in da:
    for v in ET.fromstring(z.read("GuiDocument.xml")).iter("ViewProvider"):
        d = {}
        for p in v.iter("Property"):
            if p.get("name") == "ShapeColor" and p.find("PropertyColor") is not None: d["farbe"] = int(p.find("PropertyColor").get("value"))
            if p.get("name") == "ShapeAppearance" and p.find("MaterialList") is not None: d["liste"] = p.find("MaterialList").get("file")
        gui[v.get("name")] = d
doc = ET.fromstring(z.read("Document.xml")); out = []
sichtbar = sichtbare(doc, ET.fromstring(z.read("GuiDocument.xml")) if "GuiDocument.xml" in da else None)
label = {}          # (what he reads in FreeCAD: "Front Messing", where the file says Teil004)
for o in doc.find("ObjectData").iter("Object"):
    for p in o.iter("Property"):
        if p.get("name") == "Label" and p.find("String") is not None: label[o.get("name")] = p.find("String").get("value")
formen = {}
for o in doc.find("ObjectData").iter("Object"):
    for p in o.iter("Property"):
        q = p.find("Part")
        if p.get("name") == "Shape" and q is not None and q.get("file") in da: formen[o.get("name")] = q.get("file")
for i, (n, f) in enumerate(formen.items()):
    if not sichtbar(n): continue
    with tempfile.NamedTemporaryFile(suffix=".brp", delete=False) as t: t.write(z.read(f))
    s = TopoDS_Shape(); BRepTools.Read_s(s, t.name, BRep_Builder()); os.unlink(t.name)
    if s.IsNull(): continue
    b = Bnd_Box(); BRepBndLib.Add_s(s, b)
    if b.IsVoid(): continue
    m = sichtbar.ort(n)
    if m:
        q = gp_Trsf(); q.SetValues(*(v for r in m for v in r)); s = s.Moved(TopLoc_Location(q)); b = Bnd_Box(); BRepBndLib.Add_s(s, b)
    BRepMesh_IncrementalMesh(s, .15, False, .35, True)
    fn = "teil_%03d.stl" % i; w = StlAPI_Writer(); w.ASCIIMode = False
    if not w.Write(s, os.path.join(ziel, fn)) or os.path.getsize(os.path.join(ziel, fn)) < 200: continue
    c = gui.get(n, {}).get("farbe"); rgb = [(c >> k & 255) / 255 for k in (24, 16, 8)] if c is not None else None
    if rgb is None and gui.get(n, {}).get("liste") in da:
        r = z.read(gui[n]["liste"]); rgb = [r[k] / 255 for k in (11, 10, 9)] if len(r) >= 12 else None
    out.append(dict(file=fn, name=label.get(n) or n, farbe=rgb, ordner=sichtbar.ordner(n), box=list(b.Get())))
# bodies that are meshes: FreeCAD's own file (magic, version, 256 bytes of words, how many corners and faces, the corners, the faces with their neighbours)
import numpy as np
for i, o in enumerate(doc.find("ObjectData").iter("Object")):
    n = o.get("name")
    for p in o.iter("Property"):
        q = p.find("Mesh")
        if p.get("name") != "Mesh" or q is None or q.get("file") not in da or not sichtbar(n): continue
        b = z.read(q.get("file")); e = "<" if struct.unpack_from("<I", b)[0] == 0xA0B0C0D0 else ">"; np_, nf = struct.unpack_from(e + "II", b, 264)
        v = np.frombuffer(b, e + "f4", np_ * 3, 272).reshape(-1, 3).astype("<f4"); f = np.frombuffer(b, e + "u4", nf * 6, 272 + np_ * 12).reshape(-1, 6)[:, :3].astype(np.int64)
        if not nf: continue
        m = sichtbar.ort(n, True)
        if m: m = np.array(m); v = (v.astype(float) @ m[:, :3].T + m[:, 3]).astype("<f4")
        a = np.zeros(nf, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])); a["v"] = v[f]; fn = "netz_%03d.stl" % i
        open(os.path.join(ziel, fn), "wb").write(b"\0" * 80 + struct.pack("<I", nf) + a.tobytes())
        c = gui.get(n, {}).get("farbe"); l = gui.get(n, {}).get("liste"); rgb = [(c >> k & 255) / 255 for k in (24, 16, 8)] if c is not None else None
        if rgb is None and l in da:
            r = z.read(l); rgb = [r[k] / 255 for k in (11, 10, 9)] if len(r) >= 12 else None
        out.append(dict(file=fn, name=label.get(n) or n, farbe=rgb, ordner=sichtbar.ordner(n), box=[float(x) for x in (*v[f].reshape(-1, 3).min(0), *v[f].reshape(-1, 3).max(0))]))
# things drawn far from each other move together for the picture: an empty band across the whole drawing, wider than half of what lies beside it, becomes a small gap (24 Dec 2026: three small things of a keycap, half a metre
# between them, were three dots). Up and down everything stays, and for the workbench (third word) all of it does
def ruecken(out):
    for a in (0, 1):
        voll = []
        for lo, hi in sorted((t["box"][a], t["box"][a + 3]) for t in out):
            if voll and lo <= voll[-1][1]: voll[-1][1] = max(voll[-1][1], hi)
            else: voll.append([lo, hi])
        gross, weg, schub = max((hi - lo for lo, hi in voll), default=0), 0, []
        for i, (lo, hi) in enumerate(voll):
            if i and lo - voll[i - 1][1] > .6 * gross: weg += lo - voll[i - 1][1] - .25 * gross
            schub.append((lo, weg))
        for t in out:
            d = [w for lo, w in schub if lo <= t["box"][a]][-1]
            if d: t.setdefault("schub", [0, 0])[a] = d
    for t in out:
        if "schub" not in t: continue
        p = os.path.join(ziel, t["file"]); b = open(p, "rb").read(); a = np.frombuffer(b[84:], np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])).copy()
        a["v"][:, :, 0] -= t["schub"][0]; a["v"][:, :, 1] -= t["schub"][1]; open(p, "wb").write(b[:84] + a.tobytes())
        for k in (0, 1): t["box"][k] -= t["schub"][k]; t["box"][k + 3] -= t["schub"][k]
if sys.argv[3:] != ["original"]: ruecken(out)
json.dump(out, open(os.path.join(ziel, "teile.json"), "w"))
'''


def modell(name, werkbank=True):
    """the original model of the whole, the thing as it was meant before a job was made of it, not what was on the mill. THE place that knows which one that is, for its picture, the title of its film and the shape in the UI: Projects/<project>/modell/modell.json (modell_form.py), else the newest FreeCAD file near the top of the folder: first one that calls itself a view of the whole, then one beside the drawings, then one that lies with its
    print files (many sessions left it there, so some projects had no shape for that reason); never one for the mill, a gauge or a trial, nor one in which nothing is to be seen (formen() finds that
    out, it stays known)"""
    wurzel = V.NAS / 'Projects' / name
    if werkbank:          # (built on there: from then on that is the project. Otherwise the picture kept showing the old drawing after the model changed)
        import werkstatt_uebernehmen
        w = werkstatt_uebernehmen.werkbankmodell(name)
        if w:
            return w
    w = _wahl().get(name)
    if w and _an(name, w).is_file():          # (the user has said which one it is)
        return _an(name, w)
    if (wurzel / 'modell' / 'modell.json').is_file():
        return wurzel / 'modell' / 'modell.json'
    worte = [w for w in re.split(r'[^a-zäöüß]+', name.lower()) if len(w) > 4 and w != 'carvera']
    l = _kandidaten(name)
    l = [f for f in l if wurzel in f.parents] or l          # (a device of a system: what lies in its own folder, else what the system's folder has of it)
    l = [(bool(GANZ.search(f.stem)), not PROBE.search(f.stem), any(w in f.stem.lower() for w in worte), 'druck' not in _lage(name, f).split('/'), f.stat().st_mtime, f) for f in l]          # (named like the
    # project: of a set of Halloween things the pumpkins, not the winch of the spider)
    # the whole, not an addition to it: what shows less than half of what the fullest one shows is a part (the newest file of a holder once had only four pieces for the printer in it, while the holder itself lay in the one before)
    voll = max((koerper(x[5]) for x in l), default=0)
    return max((x for x in l if voll < 6 or koerper(x[5]) * 2 >= voll), key=lambda x: x[:5], default=(None,))[-1]


ROH = ('.3mf', '.stl', '.step', '.stp')
STUECK = re.compile(r'viertel|sechstel|achtel|drittel|h(?:a|ä|ae)lfte|halb|\bvor\b|vor_|quarter|half|part\d|_teil|teil\d|links|rechts|left|right|stl_alt|kopie|copy', re.I)


def ablagemodell(name):
    """a project of which nobody has drawn the whole and nothing was ever printed here, but whose model lies loose in the owner's own folders: the file that shows it best. No gauge and no piece of it, named as the finished one, named
    like the project, then the newest. (Such projects used to have no picture at all: only what was printed or drawn in FreeCAD was looked at)"""
    import werkstatt_projekt as WP
    try:
        l = [(d, t) for d, _, b, t in WP._dateien(name) if d.lower().endswith(ROH) and not d.lower().endswith('.gcode.3mf') and 80 < b < 120 << 20]
    except (LookupError, OSError):
        return None
    worte = [w for w in re.split(r'[^a-zäöüß]+', name.lower()) if len(w) > 4 and w != 'druck']
    leer = _leere()
    wert = lambda x: (not PROBE.search(x[2]), not STUECK.search(x[2]), bool(re.search(r'fertig|final', x[2], re.I) or GANZ.search(x[2])), any(w in x[2].lower() for w in worte), x[1])
    k = sorted(((V.NAS / WP._weg(name, d), t, os.path.basename(d).rsplit('.', 1)[0]) for d, t in l), key=wert, reverse=True)
    return next((f for f, t, _ in k if f.is_file() and leer.get(str(f)) != f.stat().st_mtime), None)


def bestes(name):
    """what this project's picture is made of: the model of the whole, else a loose one"""
    return modell(name) or ablagemodell(name)


def kommt(name):
    """is its picture still to come?"""
    f = bestes(name)
    return bool(f) and not _bilder(name) and _merk.get(name) != zeit(f)


def _lage(name, f):
    """where a version lies, seen from the folder of its project; '/…' in the folder of the system it belongs to"""
    w = V.NAS / 'Projects'
    return f.relative_to(w / name).as_posix() if w / name in f.parents else '/' + f.relative_to(w).as_posix()


def _an(name, datei):
    return V.NAS / 'Projects' / (datei[1:] if datei.startswith('/') else name + '/' + datei)


def _kandidaten(name):
    """the FreeCAD files of this project that show something"""
    l, leer, s = [], _leere(), ABLAGE.system(name)
    for ordner, muster in [(o, m) for o in (name, *([s] if s else [])) for m in ('*.FCStd', '*/*.FCStd', '*/*/*.FCStd')]:
        wurzel = V.NAS / 'Projects' / ordner
        for f in wurzel.glob(muster):
            teile = f.relative_to(wurzel).parts
            if ABLAGE.geraet(ordner, '/'.join(teile)) != name:          # (in the folder of a system lie the things of its devices)
                continue
            if not any(t.startswith(('.', '_')) or t in ('fraesen', 'cnc') or NICHT.search(t) for t in teile) and not CAM.search(f.stem):
                if leer.get(str(f)) != f.stat().st_mtime:
                    l.append(f)
    return l


def _wahl():
    try:
        return json.loads((DATEN / 'wahl.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def modelle(name):
    """every version of the model there is, the newest first: [{datei, name, t, teile, bild, an}]. Which of them is the whole no rule can always know: the app proposes one, the user takes another with a tap"""
    wurzel, an, out = V.NAS / 'Projects' / name, modell(name), {}
    l = _kandidaten(name)
    if (wurzel / 'modell' / 'modell.json').is_file():
        l.append(wurzel / 'modell' / 'modell.json')
    for f in sorted(l, key=lambda f: (f != an, -f.stat().st_mtime)):
        s = f.stat()
        k = (f.name, s.st_size)          # (the same file in two folders is one version)
        if k in out:
            continue
        d = _lage(name, f)
        nr = re.search(r'(?:^|[-_ /])(v\d+(?:[.-]\d+)*[a-z]?)(?=$|[-_ /.])', d.rsplit('.', 1)[0], re.I)
        wort = re.sub(r'\s+', ' ', re.sub(r'(?:^|[-_ ])v\d+(?:[._-]\d+)*[a-z]?(?=$|[-_ ])', ' ', f.stem, flags=re.I).replace('_', ' ').replace('-', ' ')).strip()
        out[k] = dict(datei=d, name='Original' if f.name == 'modell.json' else ' '.join(x for x in (nr[1] if nr else '', wort[:1].upper() + wort[1:]) if x), t=round(s.st_mtime),
                      teile=koerper(f) if f.suffix.lower() == '.fcstd' else 0, bild=bool(_bild_zu(f)), an=f == an)
    if an and wurzel not in an.parents:
        out['werkbank'] = dict(datei='werkbank', name='Werkbank', t=round(an.stat().st_mtime), teile=len(json.loads(an.read_text(encoding='utf-8'))['teile']), bild=False, an=True)
    return sorted(out.values(), key=lambda x: (-x['t'], not x['an']))


def _bild_zu(f):
    """a drawing of this version, made beside it"""
    if f.name == 'modell.json':
        return None
    for o in (f.parent / 'bilder', f.parent / 'render'):
        try:
            l = sorted(q for q in o.iterdir() if q.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp') and not NICHT.search(q.stem))
        except OSError:
            continue
        if l:
            return l[0]
    return None


def modellbild(name, datei):
    f = next((f for f in _kandidaten(name) if _lage(name, f) == datei), None)
    q = f and _bild_zu(f)
    if not q:
        raise LookupError('Davon gibt es kein Bild.')
    return q


def waehle(name, datei):
    """this version is the project from now on -> its file"""
    wurzel = V.NAS / 'Projects' / name
    f = next((_an(name, x['datei']) for x in modelle(name) if x['datei'] == datei), None)
    if not f:
        raise LookupError('Diese Fassung gibt es nicht mehr.')
    DATEN.mkdir(parents=True, exist_ok=True)
    t = DATEN / 'wahl.tmp'
    t.write_text(json.dumps(dict(_wahl(), **{name: datei}), ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(t, DATEN / 'wahl.json')
    return f


_regel = {}
exec(SICHT, _regel)          # (its own text, no input: the same words run in the CAD environment)
_sichtbare = _regel['sichtbare']
_koerper = {}          # {(file, when): how many}


def koerper(f):
    """how many bodies are to be seen in a FreeCAD file (out of its table of contents, a few milliseconds; LESEN reads the shapes themselves by the same rules)"""
    k = (str(f), f.stat().st_mtime_ns)
    if k not in _koerper:
        n = geholt = versetzt = daneben = gesagt = 0
        try:
            with zipfile.ZipFile(f) as z:
                da, doc = set(z.namelist()), ET.fromstring(z.read('Document.xml'))
                sicht = _sichtbare(doc, ET.fromstring(z.read('GuiDocument.xml')) if 'GuiDocument.xml' in da else None)
                mit = [o.get('name') for o in doc.find('ObjectData').iter('Object')
                       if any(q is not None and q.get('file') in da for p in o.iter('Property') if p.get('name') in ('Shape', 'Mesh') for q in (p.find('Part'), p.find('Mesh')))]
                n, geholt, daneben = sum(sicht(o) for o in mit), sum(sicht.geholt(o) for o in mit), sum(sicht.daneben(o) for o in mit)
                netz = {o.get('name') for o in doc.find('ObjectData').iter('Object') for p in o.iter('Property') if p.get('name') == 'Mesh' and p.find('Mesh') is not None}
                versetzt = sum(sicht(o) and bool(sicht.ort(o, o in netz)) for o in mit)
                gesagt = sum(sicht(o) and bool(_im_ordner(sicht.ordner(o))) for o in mit)
        except (OSError, KeyError, ValueError, AttributeError, ET.ParseError, zipfile.BadZipFile):
            n = geholt = versetzt = daneben = gesagt = 0
        _koerper[k] = (n, geholt, versetzt, daneben, gesagt)
    return _koerper[k][0]


def zeit(f):
    """which state of the model a picture or a project was made of: when it was written; one more where storeys that are switched off count today, two more where a body stands elsewhere than it was read before, four more where views beside the thing itself are left out, eight where its folder says what it is made of (what was made without that is made anew, everything else stays)"""
    t = f.stat().st_mtime_ns
    if f.suffix.lower() != '.fcstd' or not koerper(f):
        return t
    _, geholt, versetzt, daneben, gesagt = _koerper[(str(f), t)]
    return t + bool(geholt) + 2 * bool(versetzt) + 4 * bool(daneben) + 8 * bool(gesagt)


GANZ, CAM, PROBE = re.compile(r'ansicht|gesamt|zusammenbau|assembly|komplett', re.I), re.compile(r'(?:^|[_-])cam(?:[_-]|$)', re.I), re.compile(r'lehre|probe|test|bausatz|platzhalter', re.I)


def _leere():
    """{file: when it was written} of the FreeCAD files that show nothing"""
    try:
        return json.loads((DATEN / ('leer%s.json' % LESART)).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _ort(name):
    return DATEN / hashlib.sha1(name.encode()).hexdigest()[:16]


def _stand(name):
    try:
        return json.loads((_ort(name) / 'stand.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


_gefragt = set()          # projects whose page was open since the start
neu = threading.Event()          # a model has changed: looked at once


def bilder(name):
    _gefragt.add(name)
    return _bilder(name)


def deck(pid):
    """a project designed here is photographed with every design that rests (werkstatt_render.deckbild) -> (folder, the names of its photos, their mark)"""
    import werkstatt_render as R
    o = ABLAGE.projekt(pid, 'renders', R.DECK)
    try:
        f = o / 'stand.json'
        s = json.loads(f.read_text(encoding='utf-8'))
        return o, s.get('images') or [], '%s-%d' % (s.get('v'), f.stat().st_mtime)
    except (OSError, ValueError):
        return o, [], ''


def _bilder(name):
    import werkstatt_uebernehmen
    p = werkstatt_uebernehmen.eigen(name)
    _, l, v = deck(p) if p else (None, [], '')
    if l:
        return ['/werkstatt/bild?was=ganz&p=%s&n=%d&v=%s' % (quote(name, safe=''), i, v) for i in range(len(l))]
    s = _stand(name)
    if s.get('modell') and s['modell'] != str(bestes(name)):          # (the user has taken another version: its photo is still to come. What was built on the workbench is the same thing a bit further: the last photo stays until then)
        f = bestes(name)
        if not f or V.NAS in f.parents:
            return []
    return ['/werkstatt/bild?was=ganz&p=%s&n=%d&v=%s' % (quote(name, safe=''), i, s.get('t')) for i in range(len(s.get('bilder') or []))]


def bild(name, n):
    import werkstatt_uebernehmen
    p = werkstatt_uebernehmen.eigen(name)
    o, l, _ = deck(p) if p else (None, [], '')
    s = _stand(name)
    try:
        if l:
            return 'image/png', (o / l[int(n)]).read_bytes()
        f = _ort(name) / s['bilder'][int(n)]
        return 'image/jpeg', f.read_bytes()
    except (KeyError, IndexError, ValueError, OSError) as e:
        raise LookupError('Dieses Bild gibt es nicht.') from e


def _linear(c):
    return [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in c]


LOSE = re.compile(r'(?:^|[^a-zäöüß])(?:sand|kies|splitt)(?:$|[^a-zäöüß])', re.I)          # (what is filled in: filler such as sand must not get the grain of a board, nor the container)


ORDNER = [(r'messing|brass', 'brass'), (r'(?:^|[^a-zäöüß])alu(?:minium)?(?:$|[^a-zäöüß])|stahl', 'metal'), (r'holz(?!schraub)|walnuss|nussbaum|(?:^|[^a-zäöüß])(?:eiche|buche|birke)(?:n|nholz)?(?:$|[^a-zäöüß])|massaranduba', 'wood'),
          (r'druckteil|gedruckt|petg|(?:^|[^a-zäöüß])(?:pla|asa|tpu)(?:$|[^a-zäöüß])|harz|silikon', 'plastic')]          # (brass wheels must not get the grain of oak when they lie in a folder like "Zahnräder (Messing, CNC)")


def _im_ordner(wort):
    return next((k for m, k in ORDNER if re.search(m, wort or '', re.I)), '')


def _wie_die_anderen(teile):
    """in one drawing one colour is one material: the knobs of the planetarium have the colour of its brass wheels, and only the wheels' folder says brass. (Only brass and wood: grey is anything) -> was anything changed?"""
    sagt, neu = {}, False
    for t in teile:
        k = _im_ordner(t.get('ordner'))
        if t.get('farbe') and k:
            sagt.setdefault(tuple(round(v, 3) for v in t['farbe']), {})[k] = t['ordner']
    for t in teile:
        l = sagt.get(tuple(round(v, 3) for v in t['farbe'])) if t.get('farbe') and not _im_ordner(t.get('ordner')) else None
        if l and len(l) == 1 and next(iter(l)) in ('brass', 'wood'):
            t['ordner'], neu = next(iter(l.values())), True
    return neu


def _stoff(t):
    """how it looks: what is engraved is burnt dark, warm browns are wood, the rest keeps its colour"""
    c = t.get('farbe')
    if t.get('stoff'):          # (its modell.json says what it is made of)
        k = dict(alu='metal', messing='brass', holz='wood', sand='sand').get(t['stoff'], 'plastic')
        return dict(kind=k, colour=None if k == 'metal' else _linear(c))
    if re.search(r'gravur|raster|laser|schrift', t['name'], re.I):
        return dict(kind='plastic', colour=[.018, .011, .007])
    if re.search(r'schraube|mutter|scheibe|stift|niet', t['name'].split(',')[0], re.I) and not re.search(r'druck', t['name'], re.I):
        return dict(kind='metal', colour=None)
    if LOSE.search(t['name']):
        return dict(kind='sand', colour=_linear(c) if c else [.69, .53, .26])
    k = _im_ordner(t['name']) or _im_ordner(t.get('ordner'))          # ("Messing (v3.10, Carvera)": a brass front panel)
    if k:
        return dict(kind=k, colour=None if k == 'metal' else _linear(c) if c else None if k == 'brass' else [.5, .5, .5])
    gold = c and c[0] > .7 and c[0] - c[2] > .7 * c[0]          # (no wood is that yellow: a golden part like this is printed)
    if c and not gold and c[0] > c[1] > c[2] and .12 < c[0] - c[2] < .65 and c[0] > .4 and not re.search(r'druck|petg|pla\b|d(?:ae|ä)mmung|putz|mauer|ziegel|stein|topf|beton|terrakotta|keramik', t['name'], re.I):
        return dict(kind='wood', colour=_linear(c))
    return dict(kind='plastic', colour=_linear(c) if c else [.5, .5, .5])


def formen(f, work, original=False):
    """the model's bodies as STL files and teile.json in that folder, as they are to be seen; original: each exactly where it was drawn"""
    import cad_history as cad
    import werkstatt_render as R
    lose = f.suffix.lower() in ROH
    was = ['-B', str(R.Path(__file__).with_name('ablage_form.py' if lose else 'modell_form.py'))] if lose or f.name == 'modell.json' else ['-I', '-c', LESEN]
    r = subprocess.run([cad.cad_python(), *was, str(f), str(work), *(['original'] if original and f.name != 'modell.json' and not lose else [])], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError((r.stderr or '')[-400:])
    if (lose or f.suffix.lower() == '.fcstd') and not json.loads((work / 'teile.json').read_text(encoding='utf-8')):
        DATEN.mkdir(parents=True, exist_ok=True)
        (DATEN / ('leer%s.json' % LESART)).write_text(json.dumps(dict(_leere(), **{str(f): f.stat().st_mtime})), encoding='utf-8')
        raise LookupError('In %s ist nichts zu sehen.' % f.name)
    if f.suffix.lower() == '.fcstd':
        teile = json.loads((work / 'teile.json').read_text(encoding='utf-8'))
        if _wie_die_anderen(teile):
            (work / 'teile.json').write_text(json.dumps(teile), encoding='utf-8')


def aufnahmen(teile):
    """the pictures of the whole, in their order: from every side, and taken apart when it is of several parts"""
    import werkstatt_render as R
    return R.rundum(len(teile))


def machen(name, f=None):
    """-> the names of the pictures it made"""
    import cad_history as cad
    import werkstatt_render as R
    import werkstatt_schaubild as S
    f = f or bestes(name)
    work = ABLAGE.arbeit('ganzbild')
    try:
        formen(f, work)
        teile = json.loads((work / 'teile.json').read_text(encoding='utf-8'))
        if not teile:
            raise RuntimeError('nichts zu sehen')
        style = R.style_of('schräg')
        cfg = dict(parts=[dict(file=t['file'], name=t['name'], **_stoff(t)) for t in teile], shots=aufnahmen(teile), background=style['background'], light=style['light'], samples=style['samples'], views=R.VIEWS,
                   threads=int(os.environ.get('VIBE_RENDER_THREADS', '12')))
        (work / 'scene.json').write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
        (work / 'szene.py').write_text(R.SCENE, encoding='utf-8')
        S.beilegen(work)
        etikett = [x for k, v in (('projekt', name[:60]), ('titel', name.replace('_', ' ')[:70]), ('job', 'Ganzes Projekt'), ('zweck', 'render'), ('quelle', 'vibefab')) for x in ('--etikett', '%s=%s' % (k, v))]
        if not S.blender(work, 'szene.py', lambda karte: ['scene.json'], etikett, V.NAS not in f.parents):          # (what was just built on the workbench comes first)
            if not os.path.isfile(R.BLENDER):
                raise RuntimeError('kein Blender')
            S._leise_hier([R.BLENDER, '-b', '--factory-startup', '-noaudio', '--python', str(work / 'szene.py'), '--', str(work / 'scene.json')], timeout=1800, cwd=work)
        roh = json.loads((work / 'bilder' / 'ergebnis.json').read_text(encoding='utf-8')).get('bilder') or []
        neu, ziel = _ort(name).with_name('.' + _ort(name).name), _ort(name)
        shutil.rmtree(neu, ignore_errors=True)
        neu.mkdir(parents=True)
        subprocess.run([cad.cad_python(), '-I', '-c', "import sys\nfrom PIL import Image\nfor q in sys.argv[2:]: Image.open(q).convert('RGB').save(sys.argv[1]+'/'+q.rsplit('/',1)[-1][:-4]+'.jpg','JPEG',quality=88)", str(neu), *[str(work / 'bilder' / b) for b in roh]],
                       check=True, capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
        fertig = [b[:-4] + '.jpg' for b in roh]
        (neu / 'stand.json').write_text(json.dumps(dict(bilder=fertig, t=round(time.time()), modell=str(f), zeit=zeit(f), fassung=FASSUNG)), encoding='utf-8')
        shutil.rmtree(ziel, ignore_errors=True)
        neu.rename(ziel)
        import werkstatt_drei          # (and the shape for the finger with it: werkstatt_drei._ganz)
        werkstatt_drei.stand(dict(ganz=[name]))
        return fertig
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _hat_anderes(name):
    """has it a picture of another kind: a job at the mill, a print?"""
    import werkstatt_projekte as PJ
    try:
        return bool(PJ.quelle(name)['bilder'])
    except (LookupError, OSError, KeyError, ValueError):
        return True


_anderes = Merker(_hat_anderes, 1800)


def offen():
    """[(name, model)] of the projects whose whole has no photo yet, or one of an older model"""
    import werkstatt_projektfilm as PF
    out = []
    import werkstatt_projekte as PJ
    import werkstatt_uebernehmen as U
    import werkstatt_bambu as BA
    ohne = [BA.VOR + k for k, q in BA.gruppen().items() if not BA._bilder(q)]          # (nothing of them was printed here)
    for name in dict.fromkeys([*(n for n in PF._sammeln() if not n.startswith('druck:')), *PJ.ordner(), *ohne]):          # (also one that is only a model yet)
        try:
            if U.eigen(name):          # (werkstatt_render.deckbild does it)
                continue
            f = modell(name) or (ablagemodell(name) if name in ohne or not _anderes(name) else None)
            s = _stand(name)
            if f and (s.get('zeit') != zeit(f) or s.get('fassung') != FASSUNG) and _merk.get(name) != zeit(f):
                out.append((name, f))
        except OSError:
            continue
    return sorted(out, key=lambda x: (x[0] not in _gefragt, -x[1].stat().st_mtime))          # (what is being looked at comes first, then what was worked on last)


def waechter():
    import werkstatt_schaubild as S

    def runde():
        time.sleep(45)
        while True:
            try:
                for name, f in offen()[:1]:
                    _merk[name] = zeit(f)          # (one try per model: what cannot be read stays without)
                    try:
                        print('ganzbild: %s aus %s: %s' % (name, f.name, machen(name, f)), flush=True)
                    except S.Spaeter:
                        _merk.pop(name, None)
                        raise
            except Exception as e:
                print('ganzbild: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
            neu.wait(12 if offen() else 90)
            neu.clear()
    threading.Thread(target=runde, name='ganzbild', daemon=True).start()
