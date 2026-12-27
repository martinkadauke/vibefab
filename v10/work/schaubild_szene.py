"""vibeFab: the show picture of a finished workpiece (werkstatt_schaubild.py). Runs inside Blender:
    blender -b --factory-startup --python schaubild_szene.py -- <folder with netze.json> <output dir> [samples] [width]
A small photo studio: a backdrop without a corner, two soft lights and a rim light, a real studio around for the reflections in metal. The material comes from the folder's own words ("Alu 6061", "Eiche", "Sperrholz" …); what the laser
burned (dark vertices of the mesh) stays burned. Computes on a graphics card when there is one, else on the processor."""
import json
import math
import os
import re
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blender_licht as L
import kamera as K

ORT, ZIEL = (os.path.abspath(p) for p in sys.argv[sys.argv.index('--') + 1:][:2])          # (Blender on Windows takes a relative path for one from the drive's root: "C:\\bilder")
MEHR = sys.argv[sys.argv.index('--') + 3:]
SAMPLES, BREITE = int(MEHR[0]) if MEHR else 128, int(MEHR[1]) if len(MEHR) > 1 else 1600
cfg = json.load(open(os.path.join(ORT, 'netze.json'), encoding='utf-8'))
WORT = cfg.get('material', '').lower()
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene


def lin(h):
    return tuple((lambda v: v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)(int(h[i:i + 2], 16) / 255) for i in (1, 3, 5))


# what the piece is made of: (words, kind, light grain, dark grain or finish)
STOFFE = [('alu|al ?mg|6061|5083|7075', 'metall', '#dfe2e6', .27), ('messing|brass|ms58', 'metall', '#e3b866', .24), ('kupfer|copper', 'metall', '#d9895f', .26), ('stahl|steel', 'metall', '#b9bcc0', .3),
          ('fr4|platine|kupferkaschiert', 'platte', '#b98a4b', .5), ('acryl|plexi|pmma', 'glas', '#f2f6f8', .06), ('nuss|walnut', 'holz', '#8a5a38', '#4a2c1a'), ('eiche|oak', 'holz', '#c79a63', '#8c6236'),
          ('esche|ash', 'holz', '#dcbf92', '#b18d5b'), ('buche|beech', 'holz', '#d8a87c', '#b27d52'), ('ahorn|maple', 'holz', '#ead3ab', '#cfae7c'), ('kirsch|cherry', 'holz', '#b9774c', '#87492b'),
          ('massaranduba|tropen|padouk|mahagoni', 'holz', '#96503a', '#54281d'), ('birke|birch|sperrholz|multiplex|pappel', 'holz', '#e6c899', '#c9a26d'), ('kiefer|fichte|pine|tanne|leimholz', 'holz', '#e8c084', '#c18d4e'),
          ('mdf|hdf', 'platte', '#a9825a', .75), ('holz|wood|brett', 'holz', '#d0a26c', '#9a6b3c')]
art, hell, fein = next(((a, h, f) for w, a, h, f in STOFFE if re.search(w, WORT)), ('holz', '#d0a26c', '#9a6b3c'))
DRUCK = bool(cfg.get('druck'))          # (a print, druck_form.py: it stays on its plate, every filament in its own colour)
if DRUCK:
    art = 'druck'


def filament(t):
    """printed plastic: its colour, how matt this kind is, and the layers, felt more than seen; on top the last layer's lines run slanting"""
    m = bpy.data.materials.new(t['name'])
    m.use_nodes = True
    nt, b = m.node_tree, m.node_tree.nodes['Principled BSDF']
    neu, verb, s = nt.nodes.new, nt.links.new, str(t.get('stoff') or '').upper()
    farbe = lin(t['farbe']) if re.fullmatch('#[0-9A-Fa-f]{6}', str(t.get('farbe'))) else lin('#8a9099')
    b.inputs['Base Color'].default_value = (*(max(.012, v) for v in farbe), 1)
    b.inputs['Roughness'].default_value = .68 if 'CF' in s or 'GF' in s else .5 if s[:3] in ('ABS', 'ASA', 'TPU') else .33 if 'PETG' in s else .42
    ort, form, weg = neu('ShaderNodeTexCoord'), neu('ShaderNodeNewGeometry'), neu('ShaderNodeSeparateXYZ')
    verb(form.outputs['Normal'], weg.inputs[0])
    lagen, bahnen = neu('ShaderNodeTexWave'), neu('ShaderNodeTexWave')
    lagen.wave_type, lagen.bands_direction, bahnen.wave_type, bahnen.bands_direction = 'BANDS', 'Z', 'BANDS', 'DIAGONAL'
    lagen.inputs['Scale'].default_value, bahnen.inputs['Scale'].default_value = .314159 / (max(.08, float(cfg.get('schicht') or .2)) / 1000), .314159 / .00042 / 1.414
    for w in (lagen, bahnen):
        w.inputs['Distortion'].default_value = 0
        verb(ort.outputs['Object'], w.inputs['Vector'])
    oben = neu('ShaderNodeMath')
    oben.operation = 'GREATER_THAN'
    oben.inputs[1].default_value = .92
    verb(weg.outputs['Z'], oben.inputs[0])
    mix = neu('ShaderNodeMix')
    verb(oben.outputs[0], mix.inputs[0])
    verb(lagen.outputs['Fac'], mix.inputs[2])
    verb(bahnen.outputs['Fac'], mix.inputs[3])
    hub = neu('ShaderNodeBump')
    hub.inputs['Strength'].default_value, hub.inputs['Distance'].default_value = .3, .00005
    verb(mix.outputs[0], hub.inputs['Height'])
    verb(hub.outputs['Normal'], b.inputs['Normal'])
    return m


def platte(lo, hi):
    """the printer's plate under it: textured, the colour of dull gold"""
    netz = bpy.data.meshes.new('Platte')
    x0, x1, y0, y1 = (v / 1000 for v in (min(0, lo[0] - 8), max(256, hi[0] + 8), min(0, lo[1] - 8), max(256, hi[1] + 8)))
    e = [(x, y, z) for z in (-.0012, 0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    netz.from_pydata(e, [], [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    o = bpy.data.objects.new('Platte', netz)
    sc.collection.objects.link(o)
    w = o.modifiers.new('Kante', 'BEVEL')
    w.width, w.segments, w.affect = .006, 6, 'EDGES'
    w.limit_method = 'WEIGHT'
    g = netz.attributes.new('bevel_weight_edge', 'FLOAT', 'EDGE')
    for k in netz.edges:
        a, b = (netz.vertices[i].co for i in k.vertices)
        g.data[k.index].value = 1.0 if abs(a.z - b.z) > .0005 else 0.0
    m = bpy.data.materials.new('Platte')
    m.use_nodes = True
    nt, b = m.node_tree, m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value, b.inputs['Metallic'].default_value, b.inputs['Roughness'].default_value = (*lin('#8f7436'), 1), .35, .62
    korn, ort, hub = nt.nodes.new('ShaderNodeTexNoise'), nt.nodes.new('ShaderNodeTexCoord'), nt.nodes.new('ShaderNodeBump')
    korn.inputs['Scale'].default_value, korn.inputs['Detail'].default_value = 1400, 2
    hub.inputs['Strength'].default_value, hub.inputs['Distance'].default_value = .5, .00012
    nt.links.new(ort.outputs['Object'], korn.inputs['Vector'])
    nt.links.new(korn.outputs['Fac'], hub.inputs['Height'])
    nt.links.new(hub.outputs['Normal'], b.inputs['Normal'])
    netz.materials.append(m)
    return o


def stoff(rund):
    m = bpy.data.materials.new('Werkstück')
    m.use_nodes = True
    nt, b = m.node_tree, m.node_tree.nodes['Principled BSDF']
    neu, verb = nt.nodes.new, nt.links.new
    ort = neu('ShaderNodeTexCoord')
    farbe = None
    if art == 'holz':          # rings of a tree cut lengthwise: long along X, a little wild, with pores
        farbe = L.holz(nt, b, lin(hell), lin(fein), GROSS)
    elif art == 'metall':          # freshly milled: bright, with a fine uneven sheen
        b.inputs['Base Color'].default_value, b.inputs['Metallic'].default_value = (*lin(hell), 1), 1
        fleck = neu('ShaderNodeTexNoise')
        fleck.inputs['Scale'].default_value, fleck.inputs['Detail'].default_value = 26 / GROSS, 4
        verb(ort.outputs['Object'], fleck.inputs['Vector'])
        spanne = neu('ShaderNodeMapRange')
        spanne.inputs['To Min'].default_value, spanne.inputs['To Max'].default_value = fein - .07, fein + .11
        verb(fleck.outputs['Fac'], spanne.inputs['Value'])
        verb(spanne.outputs['Result'], b.inputs['Roughness'])
        if not rund:
            b.inputs['Anisotropic'].default_value = .4
    elif art == 'glas':
        b.inputs['Base Color'].default_value, b.inputs['Transmission Weight'].default_value, b.inputs['Roughness'].default_value, b.inputs['IOR'].default_value = (*lin(hell), 1), 1, fein, 1.49
    else:
        b.inputs['Base Color'].default_value, b.inputs['Roughness'].default_value = (*lin(hell), 1), fein
    return m, b, farbe


def gebrannt(m, b, farbe):
    """the laser's trace: the mesh carries it as dark vertices"""
    nt = m.node_tree
    at = nt.nodes.new('ShaderNodeAttribute')
    at.attribute_name = 'Col'
    mix = nt.nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    mix.inputs[6].default_value = (.018, .009, .005, 1)
    if farbe:
        nt.links.new(farbe, mix.inputs[7])
    else:
        mix.inputs[7].default_value = b.inputs['Base Color'].default_value
    rampe = nt.nodes.new('ShaderNodeValToRGB')
    rampe.color_ramp.elements[0].position, rampe.color_ramp.elements[1].position = .01, 1          # (how dark: laserton.py. The eye's own scale: light as the file has it)
    nt.links.new(at.outputs['Fac'], rampe.inputs['Fac'])
    nt.links.new(rampe.outputs['Color'], mix.inputs[0])
    nt.links.new(mix.outputs[2], b.inputs['Base Color'])


# ---------------------------------------------------------------- the pieces, side by side on the table (1 unit = 1 m)
GROSS = max(max(t['masse']) for t in cfg['teile']) / 1000          # (how coarse its grain is)
objekte = []
for t in cfg['teile']:
    vorher = set(bpy.data.objects)
    bpy.ops.wm.ply_import(filepath=os.path.join(ORT, t['datei']), global_scale=.001, import_colors='SRGB')
    o = next(x for x in bpy.data.objects if x not in vorher)
    o.data.transform(o.matrix_basis)          # (the importer may leave the millimetres in the object's scale: grain and sheen are drawn in metres)
    o.matrix_basis.identity()
    if DRUCK:          # (everything lies where it lay on the plate)
        o.data.materials.clear()
        o.data.materials.append(filament(t))
        bpy.context.view_layer.objects.active = o
        o.select_set(True)
        try:
            bpy.ops.object.shade_smooth_by_angle(angle=math.radians(32))
        except Exception:
            bpy.ops.object.shade_flat()
        o.select_set(False)
        objekte.append(o)
        continue
    m, b, f = stoff(t['rund'])
    if o.data.color_attributes:
        o.data.color_attributes[0].name = 'Col'
        gebrannt(m, b, f)
    elif f:
        m.node_tree.links.new(f, b.inputs['Base Color'])
    o.data.materials.clear()
    o.data.materials.append(m)
    if t.get('harz') and o.data.color_attributes:          # (what was poured: smooth, with a shine. Its corners carry exactly its colour)
        n = len(o.data.vertices)
        ton = [tuple(round(255 * v) for v in q.color_srgb[:3]) for q in o.data.color_attributes[0].data]
        for k, f_ in enumerate(t['harz'], 1):
            q = bpy.data.materials.new('Harz %d' % k)
            q.use_nodes = True
            p = q.node_tree.nodes['Principled BSDF']
            p.inputs['Base Color'].default_value, p.inputs['Roughness'].default_value = (*(max(.012, v) for v in lin(f_)), 1), .16
            p.inputs['Coat Weight'].default_value = .5
            o.data.materials.append(q)
            soll = tuple(int(f_[i:i + 2], 16) for i in (1, 3, 5))
            da = [max(abs(a - b) for a, b in zip(w, soll)) <= 2 for w in ton[:n]]
            for flaeche in o.data.polygons:
                if all(da[v] for v in flaeche.vertices):
                    flaeche.material_index = k
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    if t['rund']:
        bpy.ops.object.shade_smooth()
    else:
        try:
            bpy.ops.object.shade_smooth_by_angle(angle=math.radians(38))
        except Exception:
            bpy.ops.object.shade_flat()
    o.select_set(False)
    objekte.append(o)
kiste = [K.um([(c, c) for c in o.bound_box]) for o in objekte]
if not DRUCK:          # (each one's grain begins in its own middle)
    for o, (lo, hi), weg in zip(objekte, kiste, K.reihe(kiste)):
        eigen = Vector((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]))
        o.data.transform(Matrix.Translation(eigen))
        o.location = Vector(weg) - eigen
bpy.context.view_layer.update()
kiste = [K.um([(p, p) for p in (o.matrix_world @ Vector(c) for c in o.bound_box)]) for o in objekte]
lo, hi = (Vector(v) for v in K.um(kiste))
mitte, gr = (lo + hi) / 2, (hi - lo).length
VON_OBEN = bool(cfg.get('von_oben'))          # (a small job cut out of a big board: letters are read from above)
EIGEN = cfg.get('kamera')          # (the way the user has turned it, to hand on: without the printer's plate. werkstatt_ansicht.py)
if DRUCK and not EIGEN:
    platte(cfg['lo'], cfg['hi'])

# ---------------------------------------------------------------- the studio (blender_licht.py: the same light for every picture)
metall = art == 'metall'
halter = L.halter(sc, mitte, lo.z - (.0013 if DRUCK and not EIGEN else 0))
WIE = cfg.get('studio')          # (as the user has chosen: floor, light, own photo)
if WIE:
    L.studio(sc, halter, gr, hi.z - lo.z, WIE, metall)
else:
    L.hintergrund(sc, halter, gr)
    L.welt(sc, .7 if metall else .2)
    L.lampen(sc, halter, gr, hi.z - lo.z, metall=metall)

# ---------------------------------------------------------------- the camera and the pictures
kd = bpy.data.cameras.new('Kamera')
kd.lens = K.FOTO_LINSE
kam = bpy.data.objects.new('Kamera', kd)
sc.collection.objects.link(kam)
sc.camera = kam
sc.render.resolution_x, sc.render.resolution_y = BREITE, round(BREITE * .75)
sc.render.image_settings.file_format, sc.render.image_settings.quality = 'JPEG', 92
sc.render.engine = 'CYCLES'
sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.max_bounces = SAMPLES, True, 8
L.entwickeln(sc)
karte = ''
try:          # a graphics card, if this machine has one that Cycles can use
    ein = bpy.context.preferences.addons['cycles'].preferences
    for typ in ([os.environ['RK_GPU_ART']] if os.environ.get('RK_GPU_ART') in ('CUDA', 'OPTIX', 'METAL') else [] if os.environ.get('RK_GPU') == '0' else ['CUDA', 'OPTIX']):
        # (the compute service says which kind this computer's card can do; without its word OptiX only on an RTX: a GTX 1060 lists it, and its kernel then fails)
        try:
            ein.compute_device_type = typ
        except TypeError:
            continue
        ein.refresh_devices()
        karten = [d for d in ein.devices if d.type == typ]
        if typ == 'OPTIX' and not any('RTX' in d.name for d in karten):
            ein.compute_device_type = 'CUDA' if karte else 'NONE'
            ein.refresh_devices()
            for d in ein.devices:
                d.use = d.type == 'CUDA'
            break
        if karten:
            for d in ein.devices:
                d.use = d.type == typ
            sc.cycles.device, karte = 'GPU', karten[0].name
except (KeyError, AttributeError, TypeError):
    pass
if karte:
    sc.cycles.denoising_use_gpu = True          # (on the laptop's RTX 5 s a picture instead of 24)
else:
    sc.cycles.samples = min(SAMPLES, 112)
    sc.cycles.device = 'CPU'
    sc.render.threads_mode, sc.render.threads = 'FIXED', max(1, min(8, len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count() or 4))

os.makedirs(ZIEL, exist_ok=True)
bilder = []
kd.sensor_fit = 'HORIZONTAL'
IM_FOTO = (WIE or {}).get('foto')
if IM_FOTO:
    sc.render.resolution_y = round(BREITE * IM_FOTO['seiten'])
    sc.render.image_settings.file_format, sc.render.image_settings.color_mode = 'PNG', 'RGBA'
for k in [K.im_foto(kiste, EIGEN['dreh'], IM_FOTO)] if IM_FOTO else [K.ansicht(kiste, EIGEN, (BREITE, round(BREITE * .75)))] if EIGEN else K.foto(kiste, DRUCK, VON_OBEN):          # (kamera.py: the same place from which the phone begins to turn the shape)
    name, weit, (steht, richtung) = k['name'], k['weit'], K.ort(k)
    halter.rotation_euler.z = -k['dreh']
    kam.location, kam.rotation_euler = steht, (-Vector(richtung)).to_track_quat('-Z', 'Y').to_euler()
    kd.clip_start, kd.clip_end = weit / 100, weit * 40
    kd.lens, (kd.shift_x, kd.shift_y) = K.SENSOR / 2 / k['tx'], k.get('schub') or (0, 0)
    kd.dof.use_dof = False          # (sharp from front to back, no photographer's blur)
    L.belichten(sc, objekte, (.25 if metall else 0) + (IM_FOTO['hell'] if IM_FOTO else 0))
    fn = '%s.%s' % (name, 'png' if IM_FOTO else 'jpg')
    sc.render.filepath = os.path.join(ZIEL, fn)
    bpy.ops.render.render(write_still=True)
    bilder.append(fn)
    print('BILD', fn, flush=True)
json.dump(dict(bilder=bilder, karte=karte or 'CPU', material=art, licht=L.LICHT, bahnen=cfg.get('bahnen') or 0), open(os.path.join(ZIEL, 'fertig.json'), 'w'))
print('FERTIG', karte or 'CPU')
