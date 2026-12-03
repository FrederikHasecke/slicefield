"""Asset Browser thumbnails: one render per filament material (and the modifier) of a small
print sample, written to library/previews/<asset name>.png, which tools/build_library.py loads.
GPU work: run through tools/check.sh run, and commit the PNGs.

    tools/check.sh run blender -b --factory-startup --python tools/render_previews.py -- [--samples 128]
"""
import math
import os
import sys

import bpy
from mathutils import Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.nodes import FILAMENT_PRESETS  # noqa: E402
from slicefield.outline import MODIFIER_GROUP  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SAMPLES = int(argv[argv.index("--samples") + 1]) if "--samples" in argv else 128
SIZE = 256
lib = library.build_external(os.path.join(REPO, "out", "previews", "library"))

sc = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
sc.unit_settings.system, sc.unit_settings.scale_length = "METRIC", 0.001  # 1 unit = 1 mm
# print sample: a 14 mm boss on a 26 mm disc with a hole, so walls, a flat top and a seam show
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=13, depth=4, location=(0, 0, 2))
part = bpy.context.object
for kw, op in ((dict(vertices=96, radius=7, depth=8, location=(0, 0, 6)), "UNION"),
               (dict(vertices=48, radius=3, depth=30, location=(0, 0, 5)), "DIFFERENCE")):
    bpy.ops.mesh.primitive_cylinder_add(**kw)
    cut = bpy.context.object
    mod = part.modifiers.new("Bool", "BOOLEAN")
    mod.object, mod.solver, mod.operation = cut, "EXACT", op
    bpy.context.view_layer.objects.active = part
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cut)
bpy.ops.object.shade_smooth()

cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
sc.camera = cam
cam.data.lens = 85
target = Vector((0, 0, 4.5))
cam.location = target + Vector((1.0, -1.25, 1.1)).normalized() * 105
cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.data.energy, sun.data.angle = 3.5, math.radians(8)
sun.rotation_euler = (math.radians(45), 0, math.radians(-40))
sc.collection.objects.link(sun)
sc.world = bpy.data.worlds.new("W")
sc.world.color = (0.35, 0.36, 0.4)
sc.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
    try:
        prefs.compute_device_type = backend
    except TypeError:
        continue
    gpus = [d for d in prefs.get_devices_for_type(backend) if d.type != "CPU"]
    if gpus:
        for d in gpus:
            d.use = True
        sc.cycles.device = "GPU"
        break
else:
    sys.exit("No GPU backend found: previews are GPU work")
sc.cycles.samples = SAMPLES
sc.render.resolution_x = sc.render.resolution_y = SIZE
sc.render.film_transparent = True
sc.view_settings.view_transform = "AgX"

out = os.path.join(REPO, "library", "previews")
os.makedirs(out, exist_ok=True)
mod = None
for preset in FILAMENT_PRESETS:
    if mod:
        part.modifiers.remove(mod)
    mod, mat = library.apply(part, lib, preset)
    sc.render.filepath = os.path.join(out, library.material_name(preset) + ".png")
    bpy.ops.render.render(write_still=True)
    if preset == "PLA":
        sc.render.filepath = os.path.join(out, MODIFIER_GROUP + ".png")
        bpy.ops.render.render(write_still=True)
print("PREVIEWS", out)
