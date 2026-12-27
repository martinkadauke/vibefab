"""vibeFab: print on the owner's Bambu Lab printer, as a tool of the project agent.

The printed components go, each lying on its print face, to Bambu Studio in the slicer's environment, with Bambu's own profiles for the printer that is set up (werkstatt_drucker), on the left nozzle where it has two
(Direct Drive: faster, the AMS feeds it). The print file (.gcode.3mf) lands in the project's folder under druck/, with print time and weight. Nothing is sent to the printer and nothing is
started: the owner loads the filament and starts the print.

  list    the project's printed components (its process says 3D printing), their print face and size
  slice   {"components": [...], "filament": "PETG|PETG Matte|PLA|PLA Matte|TPU|PETG-CF|PA6-CF|PA-CF|PLA-CF", "layer": "0.20|0.16|0.12", "name": "..."}"""
import datetime
import json
import zipfile
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import cad_history as cad
import print_beds
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR
import werkstatt_vibemill as V

# (from outside these are still X.FILAMENTS, X.LAYERS, X.DUESEN, X.MACHINE: what the printer that is set up can do)
def __getattr__(was):
    f = {'FILAMENTS': DR.filamente, 'LAYERS': DR.lagen, 'DUESEN': DR.duesen, 'MACHINE': DR.maschine}.get(was)
    if not f:
        raise AttributeError(was)
    return f()


# what an old print file says about the shape of its walls, floors and skins, taken over word for word when it is cut for this printer; speeds and temperatures are this printer's own. With only a handful of settings the new file was often slightly different; with all of them it is the same print
WIE = ('layer_height initial_layer_print_height wall_generator detect_thin_wall top_shell_layers bottom_shell_layers top_shell_thickness bottom_shell_thickness top_surface_pattern bottom_surface_pattern internal_solid_infill_pattern '
       'ironing_type ironing_flow ironing_spacing spiral_mode top_one_wall_type only_one_wall_first_layer wall_sequence infill_direction reduce_crossing_wall minimum_sparse_infill_area seam_position bridge_angle slicing_mode '
       'support_style support_top_z_distance support_bottom_z_distance support_base_pattern support_interface_top_layers support_interface_bottom_layers support_object_xy_distance tree_support_branch_angle tree_support_branch_diameter '
       'brim_object_gap min_feature_size min_bead_width infill_combination precise_outer_wall elefant_foot_compensation line_width outer_wall_line_width inner_wall_line_width initial_layer_line_width sparse_infill_line_width '
       'top_surface_line_width infill_wall_overlap').split()
WIE += 'fuzzy_skin fuzzy_skin_thickness fuzzy_skin_point_distance ensure_vertical_shell_thickness detect_narrow_internal_solid_infill detect_floating_vertical_shell interface_shells sparse_infill_anchor sparse_infill_anchor_max top_area_threshold'.split()
WIE_FORM = 'xy_contour_compensation xy_hole_compensation'.split()          # (only with the model itself: a shape read from the paths has them in it already)
RK = os.environ.get('VIBE_RK', 'rk')

BESCHREIBUNG = (
    'Print on the owner\'s {name}: Bambu Studio slices with Bambu\'s own profiles for it, the print file lands in the '
    'project\'s folder. One JSON object: {"list": true}: the printed components, their print face and size. '
    '{"slice": {"components": ["<key>", ...], "filament": "{stoffe}", "layer": "{lagen}", '
    '"teil": "<one short German word: what is on the plate, e.g. Felge>", "zusatz": "<optional: v2, x4, Probe, 1v3>", '
    '"name": "<short project name, optional>"}}. The file is named NN-Teil-MAT[-Zusatz]_Projekt (the printer\'s screen shows '
    'only ~14 characters, so number, part and material come first); give each plate a distinct teil. The components (all of one filament) lie on their print face (manufacturing.print.face), '
    'Bambu arranges them on one plate{links}. Answers print time, weight and the file. Several filaments: one call each. '
    'You never start a print; tell the owner which filament to load and where the file is.')



def beschreibung():
    t = BESCHREIBUNG
    for k, v in dict(name=DR.name(), stoffe='|'.join(DR.filamente()), lagen='|'.join(sorted(DR.lagen(), reverse=True)), links=', left nozzle' if DR.zwei() else '').items():
        t = t.replace('{%s}' % k, v)
    return t


# ---------------------------------------------------------------- what runs in the slicer's environment (Python 3.10, standard library only)
SLICER = r'''import json, os, re, struct, subprocess, sys, uuid, zipfile
a = json.load(open("auftrag.json", encoding="utf-8"))
BBL = "/opt/bambu/resources/profiles/BBL"
index = {}
for root, _, files in os.walk(BBL):
    for f in files:
        if f.endswith(".json"):
            index.setdefault(f[:-5], os.path.join(root, f))
def load(name):
    return json.load(open(index[name], encoding="utf-8"))
def resolve(name, depth=0):
    d = load(name)
    base = resolve(d["inherits"], depth + 1) if d.get("inherits") else {}
    for inc in d.get("include", []):
        base.update({k: v for k, v in load(inc).items() if k not in ("name", "type", "from", "instantiation", "setting_id")})
    base.update({k: v for k, v in d.items() if k not in ("inherits", "include")})
    return base
def preset(name, kind, extra=None, nr=""):
    d = resolve(name)
    d.update({"from": "system", "is_custom_defined": "0", "name": name, "type": kind})
    for k, v in (extra or {}).items():
        old = d.get(k, "")
        d[k] = v if isinstance(v, list) else ([str(v)] * max(1, len(old)) if isinstance(old, list) else str(v))
    os.makedirs("presets", exist_ok=True)
    p = os.path.join("presets", re.sub(r"[^A-Za-z0-9.]+", "_", name) + str(nr) + ".json")
    json.dump(d, open(p, "w", encoding="utf-8"), indent=1)
    return p
STAEMME = {}
def fuer_duese(name):
    """the same filament's profile for the nozzle of this machine. Which printers a profile is for says the profile, not its name: for most filaments the one without a size stands for 0.6"""
    d, stamm = re.search(r"([\d.]+ nozzle)", a["machine"])[1], name.split(" @")[0]
    if not STAEMME:
        for n in sorted(index):
            STAEMME.setdefault(n.split(" @")[0], []).append(n)
    art = re.sub(r"^(?:Bambu|Generic) ", "", stamm)
    for s in dict.fromkeys((stamm, "Bambu " + art, "Generic " + art)):
        for n in sorted(STAEMME.get(s, ()), key=lambda n: not n.endswith(d)):          # (its own for this size first)
            if resolve(n).get("instantiation") == "true" and a["machine"] in resolve(n).get("compatible_printers", []):
                return n
    raise SystemExit("Kein Profil: %s mit %s" % (art, d))
m = preset(a["machine"], "machine")
# filaments: [{profil, farbe, duese}] (duese 1 = left, Direct Drive, fed by the AMS; 2 = right, Bowden, its own spool); ids: which one each part gets
fil = a.get("filamente") or [{"profil": a["filament"]}]
ids = a.get("ids") or [1] * len(a["stls"])
karte = [str(f.get("duese") or 1) for f in fil]
p = preset(a["process"], "process", dict(a.get("extra") or {}, **(dict(filament_map_mode="Manual", filament_map=karte) if a.get("koepfe", 2) > 1 else {})))          # (extra: infill, walls, supports, brim from the slicer page)
fs = [preset(f["profil"] if a["machine"].endswith(" 0.4 nozzle") else fuer_duese(f["profil"]), "filament", dict(f.get("extra") or {}, **({"filament_colour": [f["farbe"]]} if f.get("farbe") else {})), nr=i) for i, f in enumerate(fil)]
os.makedirs("aus", exist_ok=True)
def bambu(*args):
    return subprocess.run(["bambu-studio", *args], capture_output=True, text=True, errors="ignore")
grund = ["--load-settings", m + ";" + p, "--load-filaments", ";".join(fs), "--load-filament-ids", ",".join(map(str, ids)),
         "--curr-bed-type", a.get("bett") or "Textured PEI Plate", "--orient", "0", "--arrange", a.get("arrange", "1"), "--outputdir", "aus"] + (["--allow-mix-temp"] if a.get("gemischt") else [])
def stl(p):
    b = open(p, "rb").read()
    return [struct.unpack_from("<9f", b, 84 + 50 * i + 12) for i in range(struct.unpack_from("<I", b, 80)[0])]
def netz(nr, tri, ab):
    da, ecken, flaechen = {}, [], []
    for t in tri:
        f = []
        for k in (0, 3, 6):
            e = (round(t[k] - ab[0], 5), round(t[k + 1] - ab[1], 5), round(t[k + 2] - ab[2], 5))
            if e not in da:
                da[e] = len(ecken); ecken.append(e)
            f.append(da[e])
        if f[0] != f[1] and f[1] != f[2] and f[0] != f[2]:
            flaechen.append(f)
    return '<object id="%d" type="model">\n   <mesh>\n    <vertices>\n%s\n    </vertices>\n    <triangles>\n%s\n    </triangles>\n   </mesh>\n  </object>' % (
        nr, "\n".join('     <vertex x="%s" y="%s" z="%s"/>' % e for e in ecken), "\n".join('     <triangle v1="%d" v2="%d" v3="%d"/>' % tuple(f) for f in flaechen))
def farbkoerper(d):
    """an object of several colours: Bambu Studio takes one body per file, so the object goes in whole, and its body is replaced by its pieces, each with its own filament, exactly where they were. d: {name in the project: its bytes}"""
    haupt, conf = d["3D/3dmodel.model"].decode("utf-8"), d["Metadata/model_settings.config"].decode("utf-8")
    frei = 1 + max(int(x) for n in d if n.endswith(".model") for x in re.findall(r'<object\b[^>]*?\bid="(\d+)"', d[n].decode("utf-8")))
    for datei, stuecke in a["stuecke"].items():
        o = next(x for x in re.findall(r'<object id="\d+">.*?</object>', conf, re.S) if 'value="%s"' % datei in x or 'value="%s"' % datei[:-4] in x)
        oid, teil = re.match(r'<object id="(\d+)"', o)[1], re.search(r'<part id="(\d+)".*?</part>', o, re.S)
        block = re.search(r'<object\b[^>]*?\bid="%s"[^>]*>.*?</object>' % oid, haupt, re.S)[0]
        komp = re.search(r'<component\b[^>]*/>', block)[0]
        weg = re.search(r'p:path="([^"]+)"', komp)
        n = weg[1].lstrip("/") if weg else "3D/3dmodel.model"
        text = haupt if n == "3D/3dmodel.model" else d[n].decode("utf-8")
        alt = re.search(r'<object\b[^>]*?\bid="%s"[^>]*>.*?</object>' % teil[1], text, re.S)[0]
        innen = [min(float(x) for x in re.findall(r'<vertex [^>]*?\b%s="([^"]+)"' % k, alt)) for k in "xyz"]
        aussen = [min(t[k + i] for t in stl(datei) for i in (0, 3, 6)) for k in (0, 1, 2)]
        ab, neu, ks, ps = [p - q for p, q in zip(aussen, innen)], [], [], []
        for i, (stueck, fil) in enumerate(stuecke):
            tri = stl(stueck)
            neu.append(netz(frei, tri, ab))
            ks.append(re.sub(r'p:UUID="[^"]*"', 'p:UUID="%s"' % uuid.uuid4(), re.sub(r'objectid="\d+"', 'objectid="%d"' % frei, komp)))
            p = re.sub(r'<part id="\d+"', '<part id="%d"' % frei, teil[0])
            p = re.sub(r'\s*<metadata key="(?:extruder|source_file|source_object_id|source_volume_id)" value="[^"]*"/>', "", p)
            p = re.sub(r'(<metadata key="name" value=")[^"]*', lambda m: m[1] + "Farbe %d" % (i + 1), p, count=1)
            p = re.sub(r'(<part [^>]*>)', lambda m: m[1] + '\n      <metadata key="extruder" value="%d"/>' % fil, p, count=1)
            ps.append(re.sub(r'face_count="\d+"', 'face_count="%d"' % neu[-1].count("<triangle "), p))
            frei += 1
        text = text.replace(alt, "\n  ".join(neu))
        if n == "3D/3dmodel.model":
            haupt = text
        else:
            d[n] = text.encode("utf-8")
        haupt = haupt.replace(block, block.replace(komp, "\n    ".join(ks)))
        conf = conf.replace(o, o.replace(teil[0], "\n    ".join(ps)))
    d["3D/3dmodel.model"], d["Metadata/model_settings.config"] = haupt.encode("utf-8"), conf.encode("utf-8")
def zuordnen(quelle, ziel):
    """Bambu's command line picks the nozzle itself ('Auto For Flush'), whatever the settings say; in a project file it takes ours"""
    with zipfile.ZipFile(quelle) as zi, zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as zo:
        inhalt = {n: zi.read(n) for n in zi.namelist()}
        if a.get("stuecke"):
            farbkoerper(inhalt)
        for n, d in inhalt.items():
            if n.endswith(("filament_sequence.json", "slice_info.config", ".gcode", ".gcode.md5")):
                continue
            if n == "Metadata/project_settings.config":
                j = json.loads(d)
                j.update(filament_map_mode="Manual", filament_map=karte)
                for k in ("extruder_nozzle_stats", "extruder_nozzle_stats_new"):          # (missing in an unsliced project; without them: "No valid nozzle found")
                    j[k] = j.get(k) or ["Standard#1"] * a.get("koepfe", 2)
                d = json.dumps(j, indent=1).encode()
            if n == "Metadata/model_settings.config":
                t = re.sub(r'\s*<metadata key="(?:gcode_file|filament_maps|filament_volume_maps|filament_map_mode)" value="[^"]*"/>', "", d.decode("utf-8"))
                d = t.replace("<plate>", '<plate>\n    <metadata key="filament_map_mode" value="Manual"/>\n    <metadata key="filament_maps" value="%s"/>' % " ".join(karte)).encode()
            zo.writestr(n, d)
        if a.get("pausen"):          # (each: the height of the layer before which the printer waits, as Bambu Studio's own "Add pause")
            zo.writestr("Metadata/custom_gcode_per_layer.xml", '<?xml version="1.0" encoding="utf-8"?>\n<custom_gcodes_per_layer>\n<plate>\n<plate_info id="1"/>\n' + "".join(
                '<layer top_z="%.4f" type="1" extruder="1" color="" extra="" gcode="M400 U1"/>\n' % z for z in a["pausen"]) + '<mode value="%s"/>\n</plate>\n</custom_gcodes_per_layer>\n' % (
                "MultiExtruder" if len(fil) > 1 else "SingleExtruder"))
out = os.path.join("aus", a["name"])
r = bambu(*grund, "--export-3mf", "roh.3mf", *a["stls"])
if r.returncode == 0 and os.path.exists("aus/roh.3mf"):
    zuordnen("aus/roh.3mf", "aus/projekt.3mf")
    r = bambu("--slice", "0", *(["--allow-mix-temp"] if a.get("gemischt") else []), "--export-3mf", a["name"], "--outputdir", "aus", "aus/projekt.3mf")
if not (r.returncode == 0 and os.path.exists(out)) and karte == ["1"] and not a.get("stuecke"):          # (one filament on the left nozzle also goes the short way)
    r = bambu(*grund, "--slice", "0", "--export-3mf", a["name"], *a["stls"])
for n in ("roh.3mf", "projekt.3mf"):
    if os.path.exists(os.path.join("aus", n)):
        os.remove(os.path.join("aus", n))
res = {"ok": r.returncode == 0 and os.path.exists(out), "rc": r.returncode, "log": ((r.stdout or "")[-1200:] + (r.stderr or "")[-600:])}
if res["ok"]:
    z = zipfile.ZipFile(out)
    plates = sorted(n for n in z.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", n))
    res["plates"] = len(plates)
    info = z.read("Metadata/slice_info.config").decode("utf-8", "ignore")
    res["prediction_s"] = sum(int(x) for x in re.findall(r'key="prediction" value="(\d+)"', info))
    res["weight_g"] = round(sum(float(x) for x in re.findall(r'key="weight" value="([\d.]+)"', info)), 1)
    g = z.read(plates[0]).decode("utf-8", "ignore") if plates else ""
    fm = re.search(r"^; filament_map = (.*)$", g, re.M)
    res["filament_map"] = fm.group(1).strip() if fm else None
    res["filamente"] = [dict(farbe=c, g=round(float(w), 1), m=round(float(l), 2), duese=int(karte[int(i) - 1])) for i, c, l, w in
                        re.findall(r'<filament id="(\d+)"[^>]*? color="([^"]*)"[^>]*? used_m="([\d.]+)" used_g="([\d.]+)"', info)]
    res["pausen"] = len(re.findall(r"^; PAUSE_PRINTING", g, re.M))
    res["wechsel"] = max(0, len([t for t in re.findall(r"^T(\d+)\b", g, re.M) if int(t) < 16]) - 1)
    res["warnungen"] = [w for w in dict.fromkeys(re.findall(r'<warning[^>]*msg="([^"]+)"', info)) if w][:8]
    res["bambu_start_gcode"] = "M1002 gcode_claim_action" in g
    for n in os.listdir("aus"):
        if n.endswith(".gcode") or n == "result.json":
            os.remove(os.path.join("aus", n))
json.dump(res, open(os.path.join("aus", "ergebnis.json"), "w", encoding="utf-8"), indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "log"}))
sys.exit(0 if res["ok"] else 3)
'''


# ---------------------------------------------------------------- the parts, lying on their print face
def printed(doc):
    """{key: (part, face)} of the components made by 3D printing"""
    out = {}
    for key, part in (doc.get('parts') or {}).items():
        m = part.get('manufacturing') or {}
        if part.get('mesh') and print_beds.is_additive(m.get('process') or ''):
            out[key] = (part, (m.get('print') or {}).get('face') or '-Z')
    return out


def part_stl(db, doc, key, part, face):
    frame = cad.resolve(doc['parts'], [key])[key]['frame'] if part.get('tip') else None
    vertices, faces, dims = print_beds.read_mesh(db, dict(mesh=part['mesh'], printFrame=frame))
    points, size = print_beds.shape(vertices, dims, face)
    data = bytearray(84)
    count = 0
    for f in faces:
        a, b, c = (points[i] for i in f)
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        length = sum(x * x for x in n) ** .5
        if length:
            data.extend(struct.pack('<12fH', *(x / length for x in n), *a, *b, *c, 0))
            count += 1
    struct.pack_into('<I', data, 80, count)
    return bytes(data), [round(x, 1) for x in size]


def ascii_name(text):
    for x, y in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss')):
        text = str(text).replace(x, y)
    return re.sub(r'[^A-Za-z0-9_-]+', '_', text).strip('_') or 'Druck'


MAT = {'PETG-CF': 'PETGCF', 'PA-CF': 'PACF', 'PA6-CF': 'PA6CF', 'PLA-CF': 'PLACF', 'PET-CF': 'PETCF', 'PLA': 'PLA', 'PLAMATTE': 'PLA', 'PLASILK': 'PLA', 'PETG': 'PETG', 'PETGMATTE': 'PETG', 'TPU': 'TPU', 'ASA': 'ASA', 'ABS': 'ABS'}          # (compact: matt or silk is no other material)


def _kurz(text, n):
    """a short ASCII word: umlauts transcribed, only letters and digits, the distinguishing first word first"""
    t = str(text or '')
    for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss')):
        t = t.replace(a, b)
    woerter = [w for w in re.split(r'[^A-Za-z0-9]+', t) if w]
    out = ''
    for w in woerter:
        w = w[:1].upper() + w[1:]
        if len(out) + len(w) > n:
            break
        out += w
    return out or (woerter[0][:n] if woerter else 'Teil')


def x2d_dateiname(nr, teil, material, zusatz='', projekt=''):
    """NN-Teil-MAT[-Zusatz]_Projekt.gcode.3mf, at most 40 characters before the extension"""
    mat = MAT.get(str(material).upper().replace(' ', ''), _kurz(material, 8).upper())
    z = re.sub(r'[^A-Za-z0-9]', '', str(zusatz or ''))[:6]          # v2, x4, Probe, 1v3: as written
    kopf = '%02d-%s-%s' % (int(nr), _kurz(teil, 10), mat) + ('-' + z if z else '')
    rest = 40 - len(kopf) - 1
    p = _kurz(projekt, min(12, rest)) if rest >= 3 and projekt else ''
    return kopf + ('_' + p if p else '') + '.gcode.3mf'


VORSCHAU = r'''
import struct, sys, math
import numpy as np
from PIL import Image, ImageDraw
liegt = sys.argv[1].endswith(",liegt")          # (they lie on the bed already, each where it is printed: writing in another colour belongs into its body, not beside it)
farben = [tuple(int(f[i:i + 2], 16) for i in (1, 3, 5)) for f in sys.argv[1].split(",") if f[:1] == "#"]; ziel = sys.argv[2]; stls = sys.argv[3:]          # one colour, or one per part
def lesen(p):
    b = open(p, "rb").read()
    if b[:5].lower() == b"solid" and b"facet" in b[:400]:
        v = [list(map(float, l.split()[1:4])) for l in b.decode("ascii", "replace").splitlines() if l.strip().startswith("vertex")]
        return np.array(v, float).reshape(-1, 3, 3)
    n = struct.unpack("<I", b[80:84])[0]
    a = np.frombuffer(b[84:84 + n * 50], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    return a["v"].reshape(-1, 3, 3).astype(float)
teile, x = [], 0.0
for p in stls:                       # nebeneinander, mit 8 mm Abstand
    t = lesen(p)
    if not liegt:
        lo = t.reshape(-1, 3).min(0); t = t - lo; t[:, :, 0] += x; x = t[:, :, 0].max() + 8
    teile.append(t)
wer = np.concatenate([np.full(len(q), i % len(farben)) for i, q in enumerate(teile)]); t = np.concatenate(teile)
if len(t) > 80000: w = np.linspace(0, len(t) - 1, 80000).astype(int); t, wer = t[w], wer[w]
a, e = math.radians(-35), math.radians(32)   # schraeg von vorn oben
R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
E = np.array([[1, 0, 0], [0, math.cos(e), -math.sin(e)], [0, math.sin(e), math.cos(e)]])
q = t.reshape(-1, 3) @ R.T @ E.T
q = q.reshape(-1, 3, 3)
xy = q[:, :, [0, 2]]; xy[:, :, 1] *= -1
lo, hi = xy.reshape(-1, 2).min(0), xy.reshape(-1, 2).max(0); k = 440 / max(hi - lo)
xy = (xy - lo) * k + (512 - (hi - lo) * k) / 2
nrm = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]); nrm /= (np.linalg.norm(nrm, axis=1)[:, None] + 1e-12)
licht = np.clip(0.35 + 0.65 * np.abs(nrm @ np.array([0.62, 0.3, -0.72]) / np.linalg.norm([0.62, 0.3, -0.72])), 0, 1)
ordnung = np.argsort(q[:, :, 1].mean(1))[::-1]
im = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0)); d = ImageDraw.Draw(im)          # (no background of its own: it stands on any card, by day and by night)
def dunkel(f): x = min(1, max(0, (.34 - max(f) / 255) / .3)); return x * x * (3 - 2 * x)          # (a very dark colour times any light stays black: there the light is added, or the part is a blob without a shape)
auf = [dunkel(f) for f in farben]
for i in ordnung:
    n = wer[i]; c = tuple(min(255, int(f * licht[i] + auf[n] * 87 * max(0, licht[i] - .35))) for f in farben[n])
    d.polygon([tuple(p * 2) for p in xy[i]], fill=c + (255,))
im.resize((512, 512), Image.Resampling.LANCZOS).save(ziel)
'''
FARBE = {'PA6-CF': '#3c3f42', 'PA-CF': '#3c3f42', 'PLA-CF': '#4a4d50', 'PLA': '#e6e6e6', 'PLA Matte': '#e6e6e6', 'PETG': '#3cb55a', 'PETG Matte': '#3cb55a', 'PETG-CF': '#5a5f64', 'TPU': '#3b6fd6',
         'ASA': '#d8cfbf', 'ABS': '#d8d8d8', 'PLA Silk': '#d0a93f', 'PC': '#cfd6da', 'PCTG': '#b9c4c9', 'PET-CF': '#3c3f42', 'PA': '#e6e0cf'}


def vorschau(stls, filament, farben=None, liegt=False):
    """The Bambu CLI creates no preview image: draws an oblique image of the parts for the X2D display (Pillow in the CAD environment), each in its own color"""
    py = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, 'v.png')
        subprocess.run([py, '-c', VORSCHAU, (','.join(farben) if farben else FARBE.get(filament, '#3cb55a')) + (',liegt' if liegt else ''), ziel, *map(str, stls)], check=True, capture_output=True, timeout=180)
        return open(ziel, 'rb').read()


def bild_einsetzen(datei, png):
    """Adds Metadata/plate_1.png and _small.png to a .gcode.3mf when they are missing (the .rels names them)"""
    tmp = str(datei) + '.neu'
    with zipfile.ZipFile(datei) as zin, zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        da = {i.filename for i in zin.infolist()}
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        for n in ('Metadata/plate_1.png', 'Metadata/plate_1_small.png'):
            if n not in da:
                zout.writestr(n, png)
    os.replace(tmp, datei)


def _naechste_nr(db, pid, d=None):
    """die naechste Plattennummer des Projekts (Dateien in Projects/<Projekt>/druck)"""
    d = Path(d) if d else ABLAGE.druck(pid, db)
    nrs = [int(m.group(1)) for f in (d.glob('*.gcode.3mf') if d.is_dir() else []) for m in [re.match(r'(\d\d)-', f.name)] if m]
    return max(nrs, default=0) + 1


def act(pid, request):
    keys = [k for k in ('list', 'slice') if k in request]
    if len(keys) != 1:
        raise ValueError('One action: list or slice.')
    with P.database() as db:
        rid, doc = cad.rev(db, pid)
        parts = printed(doc)
        if 'list' in request:
            return dict(revision=rid, printed=[dict(component=k, name=p.get('name'), face=f, material=(p.get('manufacturing') or {}).get('material'))
                                               for k, (p, f) in parts.items()], filaments=list(DR.filamente()), layers=list(DR.lagen()),
                        summary='%s: %d printed component(s)' % (DR.kurz(), len(parts)))
        s = request['slice'] if isinstance(request['slice'], dict) else {}
        chosen = [k for k in s.get('components') or [] if isinstance(k, str)]
        missing = [k for k in chosen if k not in parts]
        if not chosen or missing:
            raise ValueError('components: printed components of revision %d (%s); not printed: %s' % (rid, ', '.join(parts) or 'none', ', '.join(missing) or '-'))
        FILAMENTS, LAYERS = DR.filamente(), DR.lagen()
        filament = FILAMENTS.get(s.get('filament') or 'PETG')
        layer = LAYERS.get(str(s.get('layer') or '0.20'))
        if not filament or not layer:
            raise ValueError('filament: %s; layer: %s.' % ('|'.join(FILAMENTS), '|'.join(LAYERS)))
        # (the X2D's screen shows about 14 characters) NN-Teil-MAT[-Zusatz]_Projekt, the distinguishing part first
        teil = s.get('teil') or (doc['parts'][chosen[0]].get('name') or chosen[0])
        file = x2d_dateiname(_naechste_nr(db, pid), teil, s.get('filament') or 'PETG',
                             s.get('zusatz') or ('x%d' % len(chosen) if len(chosen) > 1 else ''), s.get('name') or V.project_name(db, pid))
        work = ABLAGE.arbeit('x2d')
        try:
            stls, sizes = [], {}
            for k in chosen:
                data, size = part_stl(db, doc, k, *parts[k])
                fn = 'teil_%s.stl' % V.safe(k)
                (work / fn).write_bytes(data)
                stls.append(fn)
                sizes[k] = size
            (work / 'auftrag.json').write_text(json.dumps(dict(machine=DR.maschine(), koepfe=2 if DR.zwei() else 1, process=layer, filament=filament, stls=stls, name=file)), encoding='utf-8')
            (work / 'slicen.py').write_text(SLICER, encoding='utf-8')
            r = subprocess.run([RK, 'lauf', '--umgebung', 'bambu-2.8.2', '--fuer-maschine', '--etikett', 'projekt=' + V.project_name(db, pid), '--etikett', 'zweck=x2d', '--etikett', 'quelle=vibefab',
                                '--dateien', '.', '--rang', '1', '--ergebnis', 'aus', '--', 'python3', 'slicen.py'], cwd=work, capture_output=True, text=True,
                               timeout=900, stdin=subprocess.DEVNULL)
            result = json.loads((work / 'aus' / 'ergebnis.json').read_text(encoding='utf-8')) if (work / 'aus' / 'ergebnis.json').is_file() else {}
            if not result.get('ok'):
                raise RuntimeError('Slicing failed (%d): %s %s' % (r.returncode, result.get('log', ''), (r.stderr or '')[-600:]))
            try:          # an image of the parts for the display, so that similar plates can also be told apart by the image
                bild_einsetzen(work / 'aus' / file, vorschau([work / fn for fn in stls], s.get('filament') or 'PETG'))
            except Exception as exc:
                print('x2d vorschau:', type(exc).__name__, str(exc)[:200], flush=True)
            target = None
            if ABLAGE.nas_da():
                target_dir = ABLAGE.druck(pid, db, anlegen=True)
                (target_dir / 'teile').mkdir(exist_ok=True)          # (the parts' shapes beside the print files, not among them)
                target = target_dir / file
                shutil.copyfile(work / 'aus' / file, target)
                for fn in stls:
                    shutil.copyfile(work / fn, target_dir / 'teile' / fn)
                (target_dir / (file + '.json')).write_text(json.dumps(dict(revision=rid, components=chosen, stoff=s.get('filament') or 'PETG', filament=filament, layer=layer,
                                                                           sizes=sizes, result={k: v for k, v in result.items() if k != 'log'},
                                                                           made=datetime.datetime.now().isoformat(timespec='seconds')),
                                                                      ensure_ascii=False, indent=1), encoding='utf-8')
            minutes = round(result.get('prediction_s', 0) / 60)
            return dict(file=str(target) if target else None, nasPath='%s/%s' % (ABLAGE.anzeige(ABLAGE.druck(pid, db)), file),
                        printMinutes=minutes, weightG=result.get('weight_g'), plates=result.get('plates'), **(dict(nozzle='left (Direct Drive, AMS)') if DR.zwei() else {}),
                        filament=filament, revision=rid,
                        summary='%s: %s · %d min · %s g' % (DR.kurz(), file, minutes, result.get('weight_g')))
        finally:
            shutil.rmtree(work, ignore_errors=True)


def tools(pid, ProjectTool, tracked, output, production=True):
    async def x2d(args):          # (slicing only in the owner's production order: werkstatt_stufe)
        request = json.loads(args['json'])
        if not isinstance(request, dict):
            raise ValueError('Send a JSON object.')
        if 'slice' in request:
            if not production:
                import werkstatt_stufe
                werkstatt_stufe.refuse('Slicing for the printer')
            ids = [k for k in (request['slice'] or {}).get('components') or [] if isinstance(k, str)] if isinstance(request['slice'], dict) else []
            return tracked('Slice for the printer', 'script', 'bom', lambda: act(pid, request), ids)
        return output(act(pid, request))
    return [ProjectTool('x2d', beschreibung(), {'json': str}, x2d)] if DR.da() else []
