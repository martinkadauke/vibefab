"""vibeFab: the one light for every picture Blender makes here, so renders do not come out too bright. Runs inside Blender, copied beside the scene that uses it: schaubild_szene.py (jobs, pieces, prints), the scene of werkstatt_render.py (projects, the finished whole).

One soft lamp from the front left does the work, the others only keep the shadows open, so a shape has a light and a dark side. Then it is measured like a photographer does it, with a grey card and not by eye: everything turns
grey for one tiny picture, and the exposure is set so that the brightest face of that grey comes out as grey. From there on white is white and not burnt out, black stays black, and a colour looks like the colour it has,
whatever the size of the piece, its material and its lamps."""
import math
import os

import bpy
from mathutils import Vector

LICHT = 3          # (3: the finished piece alone, fertig_form.py. Count up when a picture should look different: every picture made in an older light is then made once more, the ones seen first before the others: werkstatt_schaubild.py)
GRAU, HELLSTE = .18, .185          # a grey card; what its brightest face may come out as
BODEN = '#a8a39a'
LAMPEN = (('Haupt', (-1.6, -1.25, 1.9), 1.0, .9, (1, .97, .93)), ('Auf', (1.9, -1.1, .7), .13, 1.6, (.88, .93, 1)), ('Kante', (.9, 1.7, 1.4), .42, .7, (1, 1, 1)), ('Decke', (0, .2, 2.5), .12, 1.8, (1, 1, 1)))


def lin(h):
    return tuple((lambda v: v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)(int(h[i:i + 2], 16) / 255) for i in (1, 3, 5))


def halter(sc, mitte, unten):
    """backdrop and lamps hang on this one: turned with the camera, every picture is lit alike"""
    h = bpy.data.objects.new('Studio', None)
    sc.collection.objects.link(h)
    h.location = (mitte.x, mitte.y, unten)
    return h


def hintergrund(sc, h, gr, farbe=BODEN):
    """a sheet of paper that goes up at the back without a corner"""
    n, tiefe, hoch, r = 24, gr * 5, gr * 4.5, gr * 1.6
    profil = [(-gr * 8, 0)] + [(tiefe - r + r * math.sin(a), r - r * math.cos(a)) for a in (math.pi / 2 * i / n for i in range(n + 1))] + [(tiefe, hoch)]
    netz = bpy.data.meshes.new('Hintergrund')
    netz.from_pydata([(x, p, z) for x in (-gr * 14, gr * 14) for p, z in profil], [], [(i, i + 1, i + 1 + len(profil), i + len(profil)) for i in range(len(profil) - 1)])
    wand = bpy.data.objects.new('Hintergrund', netz)
    sc.collection.objects.link(wand)
    for p in netz.polygons:
        p.use_smooth = True
    m = bpy.data.materials.new('Hintergrund')
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value, b.inputs['Roughness'].default_value, b.inputs['Specular IOR Level'].default_value = (*lin(farbe), 1), .6, .2
    netz.materials.append(m)
    wand.parent = h
    return wand


def lampen(sc, h, gr, hoehe, warm=False, hart=False, metall=False):
    """metall: it has no colour of its own, it shows what is around it. So the lamps at the side and above are big and bright sheets for it to mirror"""
    for name, ort, watt, gross, farbe in LAMPEN:
        if hart and name in ('Auf', 'Decke'):
            continue
        gross *= .35 if hart else 1
        if metall and name in ('Auf', 'Decke'):
            watt, gross = watt * 5, gross * 1.6
        d = bpy.data.lights.new(name, 'AREA')
        d.shape, d.size, d.size_y, d.energy = 'RECTANGLE', gr * gross, gr * gross * .7, watt * 30 * gr * gr
        d.color = (1, .84, .66) if warm and name == 'Haupt' else farbe
        l = bpy.data.objects.new(name, d)
        sc.collection.objects.link(l)
        l.parent, l.location = h, Vector(ort) * gr
        l.rotation_euler = (Vector((0, 0, hoehe / 2)) - l.location).to_track_quat('-Z', 'Y').to_euler()


def welt(sc, staerke=.2, dunkel=False):
    """the room around: what metal mirrors, and a little light from everywhere"""
    w = bpy.data.worlds.new('Welt')
    sc.world = w
    w.use_nodes = True
    hg = w.node_tree.nodes['Background']
    hdr = next((os.path.join(d, 'studio.exr') for d, _, f in os.walk(os.path.dirname(bpy.app.binary_path)) if d.endswith('studiolights' + os.sep + 'world') and 'studio.exr' in f), None)
    hg.inputs['Strength'].default_value = .04 if dunkel else staerke
    if hdr:
        bild = w.node_tree.nodes.new('ShaderNodeTexEnvironment')
        bild.image = bpy.data.images.load(hdr)
        w.node_tree.links.new(bild.outputs['Color'], hg.inputs['Color'])
    else:
        hg.inputs['Color'].default_value = (.8, .85, .9, 1)


# ---------------------------------------------------------------- as the user wishes it (werkstatt_ansicht.py): another floor, another light, or their own photo behind it
def tisch(sc, h, gr):
    """a table of dark wood under it, that goes on without an end"""
    netz = bpy.data.meshes.new('Tisch')
    g = gr * 14
    netz.from_pydata([(-g, -g, 0), (g, -g, 0), (g, g, 0), (-g, g, 0)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new('Tisch', netz)
    sc.collection.objects.link(o)
    m = bpy.data.materials.new('Tisch')
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    m.node_tree.links.new(holz(m.node_tree, b, lin('#6b452c'), lin('#38200f'), max(.35, gr * 2.2)), b.inputs['Base Color'])
    b.inputs['Roughness'].default_value = .42
    netz.materials.append(m)
    o.parent = h
    return o


def studio(sc, h, gr, hoehe, wie, metall=False):
    """wie: dict(boden: hell | dunkel | holz | '#rrggbb', licht: weich | warm | dramatisch, foto: like kamera.im_foto with licht_von, licht_hoehe, hart, warm, umgebung)"""
    f = wie.get('foto')
    if not f:
        b = str(wie.get('boden') or 'hell')
        if b == 'holz':
            tisch(sc, h, gr)
        else:
            hintergrund(sc, h, gr, dict(hell=BODEN, dunkel='#26272a').get(b, b if len(b) == 7 and b[0] == '#' else BODEN))
        hart = wie.get('licht') == 'dramatisch'
        welt(sc, .7 if metall else .2, dunkel=b == 'dunkel' or hart)
        lampen(sc, h, gr, hoehe, warm=wie.get('licht') == 'warm', hart=hart, metall=metall)
        return
    # user photo: nothing of the studio, only a floor that catches the shadow, one light from where it comes in the photo, and the photo's own colour from all around
    netz = bpy.data.meshes.new('Schatten')
    g = gr * 12
    netz.from_pydata([(-g, -g, 0), (g, -g, 0), (g, g, 0), (-g, g, 0)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new('Schatten', netz)
    sc.collection.objects.link(o)
    o.parent = h
    o.is_shadow_catcher = True
    sc.render.film_transparent = True
    a, e = math.radians(f['licht_von']), math.radians(max(8, min(85, f['licht_hoehe'])))
    d = bpy.data.lights.new('Licht', 'SUN')
    d.energy, d.angle = 1.2 + 3.2 * f['hart'], math.radians(3 + 60 * (1 - f['hart']))
    w = max(0, min(1, (6500 - f['warm']) / 4000))
    d.color = (1, 1 - .26 * w, 1 - .58 * w) if f['warm'] <= 6500 else (.86, .93, 1)
    l = bpy.data.objects.new('Licht', d)
    sc.collection.objects.link(l)
    l.parent = h          # (h is turned with the camera: here it looks along +y, so 0 is behind the camera, 90 to its right)
    l.rotation_euler = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))).to_track_quat('Z', 'Y').to_euler()
    n = bpy.data.worlds.new('Welt')
    sc.world = n
    n.use_nodes = True
    n.node_tree.nodes['Background'].inputs['Color'].default_value, n.node_tree.nodes['Background'].inputs['Strength'].default_value = (*lin(f.get('umgebung') or '#c8c4be'), 1), 1.0


def entwickeln(sc):
    """scene -> picture: colours stay what they are (Blender's film look bleaches what is bright)"""
    v = sc.view_settings
    for art, look in (('Khronos PBR Neutral', 'None'), ('AgX', 'AgX - Medium High Contrast')):
        try:
            v.view_transform = art
            v.look = look
            return art
        except TypeError:
            continue
    return ''


def belichten(sc, teile, mehr=0.0):
    """the grey card, for the camera as it stands now -> the exposure it has set"""
    import tempfile

    from bpy_extras.object_utils import world_to_camera_view
    bpy.context.view_layer.update()
    r, s, b = sc.render, sc.cycles, sc.render.image_settings
    alt = (r.resolution_x, r.resolution_y, r.filepath, s.samples, s.use_denoising, b.file_format, b.color_depth)
    grau = bpy.data.materials.get('Graukarte') or bpy.data.materials.new('Graukarte')
    grau.use_nodes = True
    g = grau.node_tree.nodes['Principled BSDF']
    g.inputs['Base Color'].default_value, g.inputs['Roughness'].default_value, g.inputs['Specular IOR Level'].default_value = (GRAU, GRAU, GRAU, 1), 1, 0
    p = [world_to_camera_view(sc, sc.camera, o.matrix_world @ Vector(c)) for o in teile for c in o.bound_box]
    w, h = 160, round(160 * alt[1] / alt[0])
    x0, x1, y0, y1 = (max(0, min(q.x for q in p)) * w, min(1, max(q.x for q in p)) * w, max(0, min(q.y for q in p)) * h, min(1, max(q.y for q in p)) * h)
    weg = os.path.join(tempfile.mkdtemp(), 'grau.exr')
    try:
        bpy.context.view_layer.material_override = grau
        r.resolution_x, r.resolution_y, r.filepath, s.samples, s.use_denoising = w, h, weg, 48, False
        b.file_format = 'OPEN_EXR'
        bpy.ops.render.render(write_still=True)
        bild = bpy.data.images.load(weg)
        px = list(bild.pixels)
        bpy.data.images.remove(bild)
        l = sorted(px[4 * (y * w + x) + 1] for y in range(int(y0), max(int(y0) + 1, int(y1))) for x in range(int(x0), max(int(x0) + 1, int(x1))))
        hell = l[int(.94 * (len(l) - 1))]
        sc.view_settings.exposure = max(-5.0, min(5.0, math.log2(HELLSTE / max(hell, 1e-5)) + mehr))
    except (RuntimeError, IndexError, OSError) as e:
        print('GRAUKARTE', type(e).__name__, str(e)[:200], flush=True)
    finally:
        bpy.context.view_layer.material_override = None
        r.resolution_x, r.resolution_y, r.filepath, s.samples, s.use_denoising, b.file_format = alt[:6]
        try:
            b.color_depth = alt[6]
        except TypeError:
            pass
        if os.path.exists(weg):
            os.remove(weg)
            os.rmdir(os.path.dirname(weg))
    print('BELICHTUNG %.2f' % sc.view_settings.exposure, flush=True)
    return sc.view_settings.exposure


def holz(nt, b, hell, dunkel, gross, laengs=0):
    """wood, the same in every picture: rings of a tree cut lengthwise, a little wild, with pores. hell, dunkel: linear colours; gross: how long the piece is (m), the grain goes by it; laengs: the axis it runs along
    -> the colour's output (it is linked already)"""
    neu, verb = nt.nodes.new, nt.links.new
    dreh = neu('ShaderNodeMapping')
    dreh.inputs['Rotation'].default_value = ((0, 0, 0), (0, 0, -math.pi / 2), (0, math.pi / 2, 0))[laengs]
    verb(neu('ShaderNodeTexCoord').outputs['Object'], dreh.inputs['Vector'])
    quelle = dreh.outputs['Vector']
    lage = neu('ShaderNodeMapping')
    lage.inputs['Scale'].default_value = (.22, 3.2, 3.2)
    lage.inputs['Rotation'].default_value = (.12, .05, .03)
    verb(quelle, lage.inputs['Vector'])
    wild = neu('ShaderNodeTexNoise')
    wild.inputs['Scale'].default_value, wild.inputs['Detail'].default_value = 7 / gross, 3
    verb(lage.outputs['Vector'], wild.inputs['Vector'])
    ring = neu('ShaderNodeTexWave')
    ring.wave_type, ring.bands_direction = 'BANDS', 'Y'
    ring.inputs['Scale'].default_value, ring.inputs['Distortion'].default_value, ring.inputs['Detail'].default_value, ring.inputs['Detail Scale'].default_value = 2.6 / gross, 14, 4, .9
    verb(lage.outputs['Vector'], ring.inputs['Vector'])
    pore = neu('ShaderNodeTexNoise')
    dehn = neu('ShaderNodeMapping')
    dehn.inputs['Scale'].default_value = (.05, 1, 1)
    verb(quelle, dehn.inputs['Vector'])
    verb(dehn.outputs['Vector'], pore.inputs['Vector'])
    pore.inputs['Scale'].default_value, pore.inputs['Detail'].default_value = 1500, 2
    misch = neu('ShaderNodeMath')
    misch.operation = 'MULTIPLY_ADD'
    verb(ring.outputs['Fac'], misch.inputs[0])
    misch.inputs[1].default_value = .4
    teil = neu('ShaderNodeMath')
    teil.operation = 'MULTIPLY'
    teil.inputs[1].default_value = .75
    verb(wild.outputs['Fac'], teil.inputs[0])
    verb(teil.outputs[0], misch.inputs[2])
    rampe = neu('ShaderNodeValToRGB')
    rampe.color_ramp.elements[0].position, rampe.color_ramp.elements[1].position = .28, 1.0
    rampe.color_ramp.elements[0].color, rampe.color_ramp.elements[1].color = (*hell, 1), (*dunkel, 1)
    verb(misch.outputs[0], rampe.inputs['Fac'])
    matt = neu('ShaderNodeMix')
    matt.data_type, matt.blend_type = 'RGBA', 'MULTIPLY'
    matt.inputs[0].default_value = .35
    prampe = neu('ShaderNodeValToRGB')
    prampe.color_ramp.elements[0].position, prampe.color_ramp.elements[1].position = .36, .5
    prampe.color_ramp.elements[0].color = (.45, .38, .32, 1)
    verb(pore.outputs['Fac'], prampe.inputs['Fac'])
    verb(rampe.outputs['Color'], matt.inputs[6])
    verb(prampe.outputs['Color'], matt.inputs[7])
    farbe = matt.outputs[2]
    b.inputs['Roughness'].default_value = .48
    b.inputs['Coat Weight'].default_value, b.inputs['Coat Roughness'].default_value = .12, .35          # (a breath of oil)
    beule = neu('ShaderNodeBump')
    beule.inputs['Strength'].default_value, beule.inputs['Distance'].default_value = .06, .0002
    verb(pore.outputs['Fac'], beule.inputs['Height'])
    verb(beule.outputs['Normal'], b.inputs['Normal'])
    verb(farbe, b.inputs['Base Color'])
    return farbe
