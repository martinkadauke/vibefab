"""vibeFab: nice pictures of a project — Blender renders of the current model, and an image-generator prompt for the concept.

  render     every part of the newest revision, placed as assembled, gets a real-looking material (oak, printed plastic, metal, board,
             clear LED) and goes to Blender 5.2 (BLENDER, mounted at /opt/blender) for Cycles renders. A few words from the owner choose
             views, background, light, quality and an exploded view. Pictures land in the project's data and on the NAS under
             Projects/<project>/bilder/<time>/.
  bildprompt the project's requirements, its made parts and their size as one German prompt for an image generator (Gemini …).

HTTP (project_http, a paired device; writes with the project page's token):
  POST /p/<id>/vibe/render {text}            -> {job}: renders in the background
  GET  /p/<id>/vibe/render                   -> {jobs: [{id, state, text, style, images, error}]} newest first
  GET  /p/<id>/vibe/render/<job>/<file>.png  -> a picture
  GET  /p/<id>/vibe/bildprompt               -> {prompt}"""
import datetime
import json
import os
import re
import shutil
import struct
import subprocess
import threading
import zlib
from pathlib import Path

import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE

BLENDER = os.environ.get('BLENDER', '/opt/blender/blender')
_running = {}
_lock = threading.Lock()

# ---------------------------------------------------------------- the owner's words -> the scene
VIEWS = {'schraeg': (1.0, -1.25, 0.85), 'vorne': (0.0, -1.0, 0.28), 'oben': (0.0, -0.12, 1.0), 'seite': (1.0, 0.0, 0.3), 'hinten': (-0.6, 1.0, 0.5),
         'links': (-1.0, 0.0, 0.3), 'rueck': (0.0, 1.0, 0.28), 'iso': (1.0, -1.0, 1.0), 'iso_hinten': (-1.0, 1.0, 1.0)}          # every side there is


def rundum(teile):
    """the pictures of a whole thing, all of them made before anybody asks: first the five there always were, in their order (a title the user has chosen is remembered by its number)"""
    return [dict(view=v, explode=False) for v in ('schraeg', 'vorne', 'hinten', 'seite')] + ([dict(view='schraeg', explode=True)] if teile > 2 else []) + \
        [dict(view=v, explode=False, iso=v.startswith('iso')) for v in ('links', 'rueck', 'oben', 'iso', 'iso_hinten')] + ([dict(view='iso', explode=True, iso=True)] if teile > 2 else [])


def style_of(text):
    """German (and a few English) words -> {views, explode, background, light, samples, understood}"""
    t = (text or '').lower()
    has = lambda *w: any(x in t for x in w)
    views = [v for v, words in (('schraeg', ('schräg', 'schraeg', '3/4', 'perspektiv')), ('vorne', ('vorne', 'vorn ', 'front')),
                                ('oben', ('oben', 'drauf', 'top')), ('seite', ('seite', 'seitlich', 'side')), ('hinten', ('hinten', 'rück', 'back')))
             if has(*words)]
    if has('rundum', 'alle seiten', 'von allen'):
        views = ['schraeg', 'vorne', 'oben', 'seite']
    explode = has('explosion', 'explodier', 'auseinander', 'exploded')
    background = 'dunkel' if has('dunkel', 'schwarz', 'nacht', 'dark') else 'holz' if has('holz', 'tisch', 'werkbank', 'schreibtisch', 'wood') else 'hell'
    light = 'warm' if has('warm', 'gemütlich', 'abend', 'cozy') else 'dramatisch' if has('dramat', 'kontrast', 'spot') else 'weich'
    samples = 48 if has('schnell', 'vorschau', 'quick') else 224 if has('fein', 'hochwertig', 'detail', 'beste') else 112
    if not views:
        views = ['schraeg', 'vorne']
    shots = [dict(view=v, explode=False) for v in views[:4]]
    if explode:          # the exploded view besides the normal ones
        shots = shots[:3] + [dict(view=shots[0]['view'], explode=True)]
    understood = [x for x in (', '.join(s['view'] + (' explodiert' if s['explode'] else '') for s in shots), 'Hintergrund ' + background,
                              'Licht ' + light, '%d Samples' % samples) if x]
    return dict(shots=shots, background=background, light=light, samples=samples, understood=understood)


# ---------------------------------------------------------------- the model -> meshes with materials
def kind_of(part):
    """the look of a part: wood, metal, board, led, module, plastic"""
    m = part.get('manufacturing') or {}
    words = ' '.join(str(x) for x in (part.get('name'), m.get('material'), m.get('process'))).lower()
    if re.search(r'\b(?:sand|kies|splitt)\b', words):          # not "Erde": in the planetarium that is a planet
        return 'sand'
    if re.search(r'eiche|oak|holz|wood|buche|birke|kiefer|fichte|sperrholz|multiplex|mdf', words):
        return 'wood'
    if re.search(r'\b(petg|pla|abs|asa|tpu|pa12|nylon|pc)\b|3d[- ]?print|fdm|gedruckt', words):
        return 'plastic'
    if re.search(r'\bled\b|leuchtdiode', words):
        return 'led'
    if re.search(r'lochraster|perfboard|platine|pcb|leiterplatte', words):
        return 'board'
    if re.search(r'esp32|supermini|modul|module|empfänger|receiver|vs1838|tsop|transistor|bc547|ic\b|chip', words):
        return 'module'
    if re.search(r'schraube|screw|mutter|nut\b|stahl|steel|edelstahl|messing|brass|alu|metall|metal|einsatz|insert|washer|scheibe', words):
        return 'brass' if re.search(r'messing|brass|einsatz|insert', words) else 'metal'
    if re.search(r'widerstand|resistor', words):
        return 'resistor'
    return 'plastic'


def colour_of(part, kind):
    c = ((part.get('manufacturing') or {}).get('color') or '').strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}', c):          # (Blender wants linear values, the hex is sRGB)
        return [(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    return {'plastic': [0.035, 0.035, 0.04], 'module': [0.03, 0.06, 0.18], 'resistor': [0.55, 0.45, 0.3]}.get(kind)


def package(db, pid, folder):
    """the newest revision's parts as binary STL (millimetres, assembled) and scene.json -> (revision, parts)"""
    rid, doc = cad.rev(db, pid)
    import project_rules
    import werkstatt_falle
    parts = []
    for key, part in (doc.get('parts') or {}).items():
        if not part.get('mesh') or project_rules.role(part) == 'reference' or project_rules.role(part) == 'made' and werkstatt_falle.zwischenstand(part):          # (the finished thing, not how its board looks in between)
            continue
        row = db.execute('SELECT payload FROM cad_asset WHERE hash=?', (part['mesh'],)).fetchone()
        if row is None:
            continue
        geo = json.loads(zlib.decompress(row[0]))
        v, f = geo.get('v') or [], geo.get('f') or []
        if not v or not f:
            continue
        data = bytearray(84)
        n = 0
        for a, b, c in ((v[i], v[j], v[k]) for i, j, k in f):
            data.extend(struct.pack('<12fH', 0, 0, 0, *a, *b, *c, 0))
            n += 1
        struct.pack_into('<I', data, 80, n)
        fn = re.sub(r'[^A-Za-z0-9_-]+', '_', key)[:40] + '.stl'
        (folder / fn).write_bytes(bytes(data))
        kind = kind_of(part)
        parts.append(dict(file=fn, name=part.get('name', key), kind=kind, colour=colour_of(part, kind)))
    if not parts:
        raise ValueError('This project has no 3D model yet.')
    return rid, parts


# ---------------------------------------------------------------- Blender (bpy), run as: blender -b --factory-startup --python szene.py -- scene.json
SCENE = r'''import bpy, json, math, os, sys
from mathutils import Matrix, Vector
cfg = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
here = os.path.dirname(os.path.abspath(sys.argv[sys.argv.index("--") + 1])); aus = os.path.join(here, "bilder"); os.makedirs(aus, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sys.path.insert(0, here)
import blender_licht as L
import kamera as K

def mat(name, kind, colour, ground=False, masse=(.4, .1, .1)):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    col = lambda c: (c[0], c[1], c[2], 1)
    if kind == "wood" and not ground:          # (blender_licht.py: the same wood as in the photos of the mill jobs)
        c0 = colour or (0.43, 0.25, 0.08)
        # (how much of the grain is seen: dark woods have a strong one, light boards of plywood hardly any. maserung: what the user says about it)
        a = {"keine": 0, "ruhig": .3, "stark": 1.3}.get(cfg.get("maserung"), .42 if sum(c0) > 1.05 else 1)
        L.holz(nt, b, tuple(min(1, x * (1 + .6 * a)) for x in c0), tuple(x * (1 - .54 * min(a, 1.5)) for x in c0), max(masse), max(range(3), key=lambda i: masse[i]))
    elif kind == "wood":
        tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping")
        # (18 Dec) the table: long, calm grain over the plane's own 0..1 coordinates; before, object space made a zigzag
        mp.inputs["Scale"].default_value = (0.5, 9, 1)
        wv = nt.nodes.new("ShaderNodeTexWave"); wv.inputs["Scale"].default_value = 2.5; wv.inputs["Distortion"].default_value = 1.8
        wv.inputs["Detail"].default_value = 3
        nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 40
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "FLOAT"; mix.inputs["Factor"].default_value = 0.25
        rp = nt.nodes.new("ShaderNodeValToRGB")
        lo_c, hi_c = (0.035, 0.016, 0.007), (0.11, 0.055, 0.025)          # a dark walnut table, so the part stands out
        rp.color_ramp.elements[0].color = (*lo_c, 1); rp.color_ramp.elements[1].color = (*hi_c, 1)
        nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"]); nt.links.new(mp.outputs["Vector"], wv.inputs["Vector"])
        nt.links.new(wv.outputs["Fac"], mix.inputs[2]); nt.links.new(nz.outputs["Fac"], mix.inputs[3])
        nt.links.new(mix.outputs[0], rp.inputs["Fac"]); nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = 0.55
    elif kind in ("metal", "brass"):
        b.inputs["Base Color"].default_value = col(colour) if colour else (0.78, 0.6, 0.32, 1) if kind == "brass" else (0.72, 0.72, 0.74, 1)
        b.inputs["Metallic"].default_value = 1.0; b.inputs["Roughness"].default_value = 0.28
    elif kind == "led":
        b.inputs["Base Color"].default_value = (0.95, 0.95, 0.97, 1); b.inputs["Transmission Weight"].default_value = 1.0
        b.inputs["Roughness"].default_value = 0.04; b.inputs["IOR"].default_value = 1.5
    elif kind == "sand":          # (loose, dull, in grains: as big as the picture can show them, not as they are)
        c0 = colour or (0.69, 0.53, 0.26)
        tc = nt.nodes.new("ShaderNodeTexCoord"); nz = nt.nodes.new("ShaderNodeTexNoise"); rp = nt.nodes.new("ShaderNodeValToRGB"); bu = nt.nodes.new("ShaderNodeBump")
        nz.inputs["Scale"].default_value = 220 / max(max(masse), 1e-4); nz.inputs["Detail"].default_value = 6; nz.inputs["Roughness"].default_value = 0.75
        rp.color_ramp.elements[0].position, rp.color_ramp.elements[1].position = 0.3, 0.7
        rp.color_ramp.elements[0].color = (*(x * 0.62 for x in c0), 1); rp.color_ramp.elements[1].color = (*(min(1, x * 1.22) for x in c0), 1)
        bu.inputs["Strength"].default_value = 0.55; bu.inputs["Distance"].default_value = max(masse) / 500
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"]); nt.links.new(nz.outputs["Fac"], rp.inputs["Fac"]); nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
        nt.links.new(nz.outputs["Fac"], bu.inputs["Height"]); nt.links.new(bu.outputs["Normal"], b.inputs["Normal"])
        b.inputs["Roughness"].default_value = 0.95; b.inputs["Specular IOR Level"].default_value = 0.15
    elif kind == "board":
        b.inputs["Base Color"].default_value = (0.52, 0.34, 0.14, 1); b.inputs["Roughness"].default_value = 0.6
    else:
        b.inputs["Base Color"].default_value = col(colour or (0.05, 0.05, 0.05)); b.inputs["Roughness"].default_value = 0.45
        if kind == "plastic":
            b.inputs["Specular IOR Level"].default_value = 0.35
    return m

objs = []
for p in cfg["parts"]:
    before = set(bpy.data.objects)
    bpy.ops.wm.stl_import(filepath=os.path.join(here, p["file"]), global_scale=0.001)
    o = [x for x in bpy.data.objects if x not in before][0]; o.name = p["name"][:60]
    o.data.transform(o.matrix_basis); o.matrix_basis.identity()          # (the importer leaves the millimetres in the object's scale: grain is drawn in metres)
    if cfg.get("dreh"): o.data.transform(Matrix(cfg["dreh"]).to_4x4()); o.data.update()          # (the whole thing laid down otherwise, to see it from below)
    o.data.materials.append(mat(p["name"], p["kind"], p["colour"], masse=tuple(o.dimensions)))
    bpy.context.view_layer.objects.active = o; o.select_set(True)
    try: bpy.ops.object.shade_smooth_by_angle(angle=math.radians(32))          # round parts round, flat faces flat
    except Exception: pass
    o.select_set(False)
    objs.append(o)

def bounds(obs):
    bpy.context.view_layer.update()          # (a part that was just moved: without this it still counts where it was, and the exploded picture cut the lamp off)
    pts = [o.matrix_world @ Vector(c) for o in obs for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi

lo, hi = bounds(objs); centre = (lo + hi) / 2; size = (hi - lo).length
home = {o.name: o.location.copy() for o in objs}

# ground, world, light (blender_licht.py: the same for every picture; what he has chosen himself changes only that)
bg, warm, drama = cfg["background"], cfg["light"] == "warm", cfg["light"] == "dramatisch"
studio = L.halter(sc, centre, lo.z)
wie = cfg.get("studio")          # (as he has wished it: floor, light, his own photo; blender_licht.studio)
if wie: L.studio(sc, studio, size, hi.z - lo.z, wie, cfg["parts"][0]["kind"] in ("metal", "brass"))
elif bg in ("dunkel", "holz"):
    bpy.ops.mesh.primitive_plane_add(size=size * 40, location=(centre.x, centre.y, lo.z))
    ground = bpy.context.active_object
    ground.data.materials.append(mat("Boden", "wood" if bg == "holz" else "plastic", (0.004, 0.004, 0.005), ground=True))
else:
    L.hintergrund(sc, studio, size)
if not wie: L.welt(sc, dunkel=bg == "dunkel" or drama)
blank = any(p["kind"] in ("metal", "brass") for p in cfg["parts"][:1])
if blank and bg != "dunkel" and not wie: L.welt(sc, .5)
if not wie: L.lampen(sc, studio, size, hi.z - lo.z, warm=warm, hart=drama, metall=blank)

cam_data = bpy.data.cameras.new("Kamera"); cam_data.lens = K.GANZ_LINSE
cam = bpy.data.objects.new("Kamera", cam_data); sc.collection.objects.link(cam); sc.camera = cam
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = cfg["samples"]; sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = cfg.get("groesse") or (1600, 1200); sc.render.image_settings.file_format = "PNG"
sc.render.threads_mode = "FIXED"; sc.render.threads = cfg.get("threads", 12)
try:          # a graphics card, if this computer has one (as in schaubild_szene.py: the service says which kind its card can do)
    ein, karte = bpy.context.preferences.addons["cycles"].preferences, False
    for typ in ([os.environ["RK_GPU_ART"]] if os.environ.get("RK_GPU_ART") in ("CUDA", "OPTIX", "METAL") else [] if os.environ.get("RK_GPU") == "0" else ["CUDA"]):
        ein.compute_device_type = typ; ein.refresh_devices()
        for d in ein.devices: d.use = d.type == typ; karte = karte or d.type == typ
    if karte: sc.cycles.device = "GPU"; sc.cycles.denoising_use_gpu = True; sc.cycles.samples = int(cfg["samples"] * 2)
    elif hasattr(os, "sched_getaffinity"): sc.render.threads = max(1, min(12, len(os.sched_getaffinity(0))))
except (KeyError, AttributeError, TypeError):
    pass
L.entwickeln(sc)

out = []
kisten = [bounds([o]) for o in objs]
for i, (shot, k) in enumerate(zip(cfg["shots"], [K.im_foto(kisten, cfg["kamera"]["dreh"], wie["foto"])] if wie and wie.get("foto") else [K.ansicht(kisten, cfg["kamera"], cfg.get("groesse") or (1600, 1200))] if cfg.get("kamera") else K.ganz(kisten, cfg["shots"], cfg["views"], cfg.get("groesse") or (1600, 1200), cfg.get("frei"), cfg.get("nah")))):          # (kamera.py: the same place from which the phone begins to turn the shape)
    for n, o in enumerate(objs): o.location = home[o.name] + Vector(k["lage"][n] if k.get("lage") else (0, 0, 0))
    bpy.context.view_layer.update()
    dist, (steht, direction) = k["weit"], K.ort(k); cam_data.shift_x, cam_data.shift_y = k.get("schub") or (0, 0); cam_data.lens = K.SENSOR / 2 / k["tx"]
    cam.location, cam.rotation_euler = steht, (-Vector(direction)).to_track_quat("-Z", "Y").to_euler()
    cam_data.clip_start = dist / 100; cam_data.clip_end = dist * 50
    studio.rotation_euler.z = -k["dreh"]          # (the lamps come along with the camera)
    if wie and wie.get("foto"): sc.render.resolution_y = round(sc.render.resolution_x * wie["foto"]["seiten"]); sc.render.image_settings.color_mode = "RGBA"
    L.belichten(sc, objs, wie["foto"]["hell"] if wie and wie.get("foto") else 0)
    name = "%02d_%s%s.png" % (i + 1, shot["view"], "_explosion" if shot["explode"] else "")
    sc.render.filepath = os.path.join(aus, name)
    bpy.ops.render.render(write_still=True)
    out.append(name)
json.dump({"bilder": out}, open(os.path.join(aus, "ergebnis.json"), "w"))
'''


def _bilder(pid, style, ziel, eilig=True, titel=''):
    """the project as it is now, photographed: on the computer the compute server chooses (werkstatt_schaubild.blender), without one here -> (revision, names of the pictures in ziel)"""
    import werkstatt_schaubild as S
    work = ABLAGE.arbeit('render')
    try:
        with P.database() as db:
            rid, parts = package(db, pid, work)
            name = (db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone() or ['Projekt'])[0]
        cfg = dict(parts=parts, shots=style['shots'], background=style['background'], light=style['light'], samples=style['samples'], views=VIEWS, threads=int(os.environ.get('VIBE_RENDER_THREADS', '12')))
        (work / 'scene.json').write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
        (work / 'szene.py').write_text(SCENE, encoding='utf-8')
        S.beilegen(work)
        etikett = [x for k, v in (('projekt', name[:60]), ('titel', name[:70]), ('job', titel or 'Ganzes Projekt'), ('zweck', 'render'), ('quelle', 'vibefab')) for x in ('--etikett', '%s=%s' % (k, v))]
        if not S.blender(work, 'szene.py', lambda karte: ['scene.json'], etikett, eilig):
            if not os.path.isfile(BLENDER):
                raise RuntimeError('Blender is not set up here (BLENDER).')
            r = S._leise_hier([BLENDER, '-b', '--factory-startup', '-noaudio', '--python', str(work / 'szene.py'), '--', str(work / 'scene.json')], timeout=1800, cwd=work)
            if not (work / 'bilder' / 'ergebnis.json').is_file():
                raise RuntimeError('Blender rendered nothing: ' + ((r.stderr or '') + (r.stdout or ''))[-900:])
        bilder = json.loads((work / 'bilder' / 'ergebnis.json').read_text(encoding='utf-8')).get('bilder') or []
        if not bilder:
            raise RuntimeError('Blender rendered nothing.')
        ziel.mkdir(parents=True, exist_ok=True)
        for f in bilder:
            shutil.copyfile(work / 'bilder' / f, ziel / f)
        return rid, bilder
    finally:
        shutil.rmtree(work, ignore_errors=True)


DECK = 'deckbild'


def deckbild(pid, weg=lambda: False):
    """the project's own photo, made anew by itself whenever the design has changed and rests; every object that exists in the app is pre-rendered in Blender and re-rendered when it changes: as assembled, and apart when it has several parts -> [what went wrong] (werkstatt_selbst)"""
    ziel, neu = ABLAGE.projekt(pid, 'renders', DECK), ABLAGE.projekt(pid, 'renders', '.' + DECK)
    shutil.rmtree(neu, ignore_errors=True)
    style = style_of('schräg')
    with P.database() as db:
        _, doc = cad.rev(db, pid)
    style['shots'] = rundum(1 + 2 * (sum(1 for p in (doc.get('parts') or {}).values() if p.get('mesh')) > 1))          # (apart as soon as there are two)
    if not any(p.get('mesh') for p in (doc.get('parts') or {}).values()):
        return []
    rid, bilder = _bilder(pid, style, neu, eilig=False, titel='Deckbild')
    if weg():
        shutil.rmtree(neu, ignore_errors=True)
        return []
    subprocess.run([cad.cad_python(), '-I', '-c', "import sys;from PIL import Image;i=Image.open(sys.argv[1]).convert('RGB');i.thumbnail((720,720));i.save(sys.argv[2],'JPEG',quality=86)", str(neu / bilder[0]), str(neu / 'klein.jpg')],
                   timeout=60, stdin=subprocess.DEVNULL)          # for the cards: 40 KB instead of 2 MB on a phone
    (neu / 'stand.json').write_text(json.dumps(dict(id=DECK, state='fertig', text='', style=[], images=bilder, revision=rid, v=rid, started=datetime.datetime.now().isoformat(timespec='seconds'), ended=datetime.datetime.now().isoformat(timespec='seconds')),
                                               ensure_ascii=False), encoding='utf-8')
    shutil.rmtree(ziel, ignore_errors=True)
    neu.rename(ziel)
    return []


def deck_url(pid):
    """for the start page's cards: its photo; None while there is none"""
    try:
        o = ABLAGE.projekt(pid, 'renders', DECK)
        s = json.loads((o / 'stand.json').read_text(encoding='utf-8'))
        return '/p/%s/vibe/render/%s/%s?v=%s' % (pid, DECK, 'klein.jpg' if (o / 'klein.jpg').is_file() else s['images'][0], s.get('v'))
    except (OSError, ValueError, KeyError, IndexError):
        return None


def render(pid, text, job=None):
    """render now (the agent's tool) or in the background thread (the button) -> {job, images, style, nas}"""
    style = style_of(text)
    stamp = job or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    folder = ABLAGE.projekt(pid, 'renders', stamp)
    folder.mkdir(parents=True, exist_ok=True)
    state = dict(id=stamp, state='läuft', text=text or '', style=style['understood'], images=[], started=datetime.datetime.now().isoformat(timespec='seconds'))
    (folder / 'stand.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
    try:
        rid, images = _bilder(pid, style, folder, titel=(text or '')[:60])
        state.update(state='fertig', images=images, revision=rid)
        if ABLAGE.nas_da():
            nas = ABLAGE.bilder(pid, anlegen=True) / stamp
            nas.mkdir(parents=True, exist_ok=True)
            for f in images:
                shutil.copyfile(folder / f, nas / f)
            state['nas'] = ABLAGE.anzeige(nas) + '/'
    except Exception as error:
        state.update(state='fehler', error=str(error)[:1200])
    state['ended'] = datetime.datetime.now().isoformat(timespec='seconds')
    (folder / 'stand.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
    return state


def start(pid, text):
    with _lock:
        if _running.get(pid):
            raise ValueError('Ein Render läuft schon für dieses Projekt.')
        job = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        _running[pid] = job

    def run():
        try:
            render(pid, text, job)
        finally:
            with _lock:
                _running.pop(pid, None)
    threading.Thread(target=run, name='render-' + pid, daemon=True).start()
    return dict(job=job)


def jobs(pid):
    out = []
    for f in sorted((f for f in ABLAGE.projekt(pid, 'renders').glob('*/stand.json') if not f.parent.name.startswith('.')), reverse=True)[:12]:
        try:
            out.append(json.loads(f.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    return dict(jobs=out, running=_running.get(pid))


# ---------------------------------------------------------------- the prompt for an image generator
SKIP = re.compile(r'kauf|liefer|vibemill|stückliste|prüfung|abgegeben|gesliced|slicen|DE-BW|deutschland|lötet|lötschritt|test nach|Ω|'
                  r'\bbc\d|vs1838|tsop|esp32|stromversorgung|bauteile:|\bx2d\b|carvera|fräst|home assistant|anlernen', re.I)
LOOK = re.compile(r'gehäuse|sockel|gravur|led|holz|eiche|farbe|fenster|steht|form|oberfläche|schwarz|weiß|matt|glänz', re.I)


def bildprompt(pid):
    with P.database() as db:
        row = db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone()
        name = row[0] if row else pid
        import project_brief
        snap = project_brief.snapshot(db, pid)
        reqs = []
        try:
            reqs = [r['text'] for r in json.loads(snap['synthesis']).get('requirements') or []] if snap and snap['synthesis'] else []
        except (ValueError, KeyError, TypeError, IndexError):
            reqs = []
        rid, doc = cad.rev(db, pid)
        made, size = [], None
        import project_rules
        for part in (doc.get('parts') or {}).values():
            if project_rules.role(part) == 'made':
                m = part.get('manufacturing') or {}
                made.append('%s (%s)' % (part.get('name', ''), m.get('material') or kind_of(part)))
        try:
            pts = []
            for part in (doc.get('parts') or {}).values():
                if part.get('mesh'):
                    r = db.execute('SELECT payload FROM cad_asset WHERE hash=?', (part['mesh'],)).fetchone()
                    if r:
                        pts.extend(json.loads(zlib.decompress(r[0])).get('v') or [])
            if pts:
                size = [round((max(p[i] for p in pts) - min(p[i] for p in pts)) / 10, 1) for i in range(3)]
        except Exception:
            size = None
    keep = [r for r in reqs if not SKIP.search(r)]
    keep = ([r for r in keep if LOOK.search(r)] + [r for r in keep if not LOOK.search(r)])[:6]          # (what can be seen first)
    lines = ['Fotorealistisches Produktfoto: „%s“, ein selbst gebautes Maker-Objekt.' % name]
    lines += keep
    if made:
        lines.append('Sichtbare Teile: ' + '; '.join(made[:8]) + '.')
    if size:
        lines.append('Gesamtgröße etwa %s × %s × %s cm.' % tuple(str(x).replace('.', ',') for x in size))
    lines.append('Stil: hochwertige Produktfotografie, weiches Studiolicht mit sanften Schatten, echte Materialien (Holzmaserung, '
                 'feine Druckschichten bei 3D-gedruckten Teilen), Ansicht schräg von oben, 50-mm-Objektiv, leichte Unschärfe im '
                 'Hintergrund, aufgeräumte Werkstatt- oder Wohnumgebung. Keine Beschriftungen oder Logos außer den genannten.')
    return dict(prompt='\n'.join(lines), revision=rid)


# ---------------------------------------------------------------- HTTP and the agent's tool
def http(h, pid, sub, post, body):
    if sub == 'bildprompt' and not post:
        return h._send(200, bildprompt(pid))
    if sub == 'render':
        if post:
            return h._send(202, start(pid, str((body or {}).get('text') or '')[:600]))
        return h._send(200, jobs(pid))
    m = re.fullmatch(r'render/(\d{8}-\d{6}|deckbild)/(\d\d_[a-z_]+\.png|klein\.jpg)', sub)
    if m and not post:
        f = ABLAGE.projekt(pid, 'renders', m.group(1), m.group(2))
        if f.is_file():
            return h._send(200, f.read_bytes(), 'image/jpeg' if f.suffix == '.jpg' else 'image/png', cache='private, max-age=86400')
    return h._send(404, {'error': 'Unknown route.'})


def tools(pid, ProjectTool, tracked, output):
    async def blender(args):
        request = json.loads(args['json'])
        text = str((request or {}).get('render') or '')[:600] if isinstance(request, dict) else ''

        def run():
            st = render(pid, text)
            if st.get('state') != 'fertig':
                raise RuntimeError(st.get('error') or 'render failed')
            return dict(st, summary='Blender: %d Bild(er) · %s' % (len(st['images']), ', '.join(st['style'])))
        return tracked('Blender render', 'script', 'design', run)
    return [ProjectTool('blender', 'Nice Blender renders (Cycles) of the newest revision for the owner, as assembled, with real-looking '
                        'materials. {"render": "<the owner\'s words: views (schräg, vorne, oben, seite, hinten, rundum), Explosion, '
                        'Hintergrund hell|dunkel|Holztisch, Licht weich|warm|dramatisch, schnell|fein>"}. Takes a few minutes. The pictures '
                        'land on the NAS (bilder/) and in the project\'s Render button; tell the owner where.', {'json': str}, blender)]
