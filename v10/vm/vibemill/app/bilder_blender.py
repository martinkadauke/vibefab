# -*- coding: utf-8 -*-
"""Runs INSIDE Blender (blender -b --factory-startup --python bilder_blender.py -- auftrag.json), called by
bilder.rendern. Fixed scene: mesh from the PLY, wood material (grain as a wave texture, corner color = laser trace),
orthographic camera per view framed on the outlines, Cycles CPU with fixed samples and seed, transparent
background. Same job → same image."""
import json
import math
import sys

import bpy
from mathutils import Matrix, Vector

auftrag = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
farbe = auftrag["farbe"]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.ply_import(filepath=auftrag["ply"])
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
try:
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(35))
except Exception:  # noqa: BLE001 - ältere Blender: flach lassen
    pass

# Material: wood (two tones, grain along X) × corner color (white = wood, dark = laser trace)
mat = bpy.data.materials.new("Werkstueck")
mat.use_nodes = True
nt = mat.node_tree
bsdf = nt.nodes["Principled BSDF"]
attr = nt.nodes.new("ShaderNodeVertexColor")
attr.layer_name = obj.data.color_attributes[0].name if obj.data.color_attributes else ""
mix = nt.nodes.new("ShaderNodeMix")
mix.data_type = "RGBA"
mix.blend_type = "MULTIPLY"
mix.inputs["Factor"].default_value = 1.0
if farbe["metall"]:
    nt.links.new(attr.outputs["Color"], mix.inputs["B"])
    mix.inputs["A"].default_value = (*farbe["hell"], 1.0)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = 0.32
else:
    welle = nt.nodes.new("ShaderNodeTexWave")
    welle.wave_type = "BANDS"
    welle.bands_direction = "Y"
    welle.inputs["Scale"].default_value = 0.012
    welle.inputs["Distortion"].default_value = 6.0
    welle.inputs["Detail"].default_value = 3.0
    koord = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(koord.outputs["Object"], welle.inputs["Vector"])
    rampe = nt.nodes.new("ShaderNodeValToRGB")
    rampe.color_ramp.elements[0].color = (*farbe["dunkel"], 1.0)
    rampe.color_ramp.elements[1].color = (*farbe["hell"], 1.0)
    rampe.color_ramp.elements[0].position = 0.25
    nt.links.new(welle.outputs["Fac"], rampe.inputs["Fac"])
    nt.links.new(rampe.outputs["Color"], mix.inputs["A"])
    nt.links.new(attr.outputs["Color"], mix.inputs["B"])
    bsdf.inputs["Roughness"].default_value = 0.62
nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
obj.data.materials.append(mat)

# Light: bright sky, sun from front upper left, fill light from the right
welt = bpy.data.worlds.new("Welt")
bpy.context.scene.world = welt
welt.use_nodes = True
welt.node_tree.nodes["Background"].inputs["Color"].default_value = (0.75, 0.76, 0.78, 1.0)
welt.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.55
sonne = bpy.data.objects.new("Sonne", bpy.data.lights.new("Sonne", "SUN"))
sonne.data.energy = 3.2
sonne.data.angle = math.radians(8)
sonne.rotation_euler = (math.radians(42), math.radians(-18), math.radians(-35))
bpy.context.scene.collection.objects.link(sonne)
fuell = bpy.data.objects.new("Fuell", bpy.data.lights.new("Fuell", "SUN"))
fuell.data.energy = 0.9
fuell.rotation_euler = (math.radians(60), math.radians(30), math.radians(120))
bpy.context.scene.collection.objects.link(fuell)

szene = bpy.context.scene
szene.render.engine = "CYCLES"
szene.cycles.device = "CPU"
szene.cycles.samples = 48
szene.cycles.seed = 0
szene.cycles.use_denoising = True
szene.render.film_transparent = True
szene.render.resolution_x, szene.render.resolution_y = 1400, 900
szene.render.resolution_percentage = 100
szene.render.image_settings.file_format = "PNG"
szene.render.image_settings.color_mode = "RGBA"
szene.view_settings.view_transform = "Standard"

kam = bpy.data.objects.new("Kamera", bpy.data.cameras.new("Kamera"))
kam.data.type = "ORTHO"
szene.collection.objects.link(kam)
szene.camera = kam
ecken = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
mitte = sum(ecken, Vector()) / 8.0
groesse = max((max(c[i] for c in ecken) - min(c[i] for c in ecken)) for i in range(3))
seiten = szene.render.resolution_x / szene.render.resolution_y

RICHTUNG = {"schraeg": (Vector((-0.55, -1.0, 0.85)), Vector((0, 0, 1))),
            "oben": (Vector((0, 0, 1)), Vector((0, 1, 0))),
            "unten": (Vector((0, 0, -1)), Vector((0, 1, 0)))}
for ansicht in auftrag["ansichten"]:
    richtung, hoch = RICHTUNG[ansicht]
    richtung = richtung.normalized()
    kam.location = mitte + richtung * (groesse * 3.0)
    vorn = -richtung
    rechts = vorn.cross(hoch).normalized()
    oben = rechts.cross(vorn).normalized()
    # Camera axes directly: X = right, Y = up, Z = against the viewing direction. to_track_quat("-Z", "Y") has no unique
    # rotation about the view axis when looking exactly vertically, so "up" came out rotated by 180° (front at the top of the
    # image). "schraeg" stays the same (up = world Z across the view, as with to_track_quat).
    kam.rotation_euler = Matrix((rechts, oben, -vorn)).transposed().to_euler()
    # frame on the outlines: extent of the corners across the viewing direction
    bpy.context.view_layer.update()
    m = kam.matrix_world.inverted()
    pk = [m @ c for c in ecken]
    w = max(p.x for p in pk) - min(p.x for p in pk)
    h = max(p.y for p in pk) - min(p.y for p in pk)
    kam.data.ortho_scale = max(w, h * seiten) * 1.08
    kam.data.shift_x = ((max(p.x for p in pk) + min(p.x for p in pk)) / 2) / kam.data.ortho_scale
    kam.data.shift_y = ((max(p.y for p in pk) + min(p.y for p in pk)) / 2) / kam.data.ortho_scale
    kam.data.clip_end = groesse * 10
    szene.render.filepath = auftrag["ziel"] + "/" + (auftrag["muster"] % ansicht)
    bpy.ops.render.render(write_still=True)
print("FERTIG")
