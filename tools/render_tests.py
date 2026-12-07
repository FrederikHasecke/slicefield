"""Render product + macro views of each mesh in a scene with the SliceField asset (PLA).

    blender -b scene.blend --python tools/render_tests.py -- \
        [--objects A,B] [--samples 128] [--res 1000] [--macro "0.5,0.5;0.4,0.65"] \
        [--macro-dist 0.016] [--diagnostic] [--cpu] [--threads N] [--out DIR]
--cpu skips the GPU (the default uses the first GPU backend that works). Render threads
default to $SF_THREADS, else 2.
Meshes are built along their own +Z from their lowest point, at real size in the scene's units.
Renders and apply_report.json go to DIR/renders, the built library to DIR/library
(default DIR: ./out).
The source scene is opened read-only (never saved).
"""
import json
import math
import os
import sys
import time

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from slicefield import library  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
ROOT = os.path.abspath(arg("--out", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out")))
OUT = os.path.join(ROOT, "renders")
os.makedirs(OUT, exist_ok=True)
LIB = library.build_external(os.path.join(ROOT, "library"))

sc = bpy.context.scene
meshes = [o for o in sc.objects if o.type == "MESH"]
names = arg("--objects", ",".join(o.name for o in meshes)).split(",")
diag = "--diagnostic" in argv

sc.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
sc.cycles.device = "CPU"
for backend in () if "--cpu" in argv else ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):  # first GPU backend that works
    try:
        prefs.compute_device_type = backend
    except TypeError:
        continue
    gpus = [d for d in prefs.get_devices_for_type(backend) if d.type != "CPU"]
    if gpus:
        for dev in gpus:
            dev.use = True
        sc.cycles.device = "GPU"
        break
sc.render.threads_mode = "FIXED"  # tools/check.sh run exports SF_THREADS; never all cores
sc.render.threads = int(arg("--threads", os.environ.get("SF_THREADS", 2)))
sc.cycles.samples = int(arg("--samples", 128))
sc.cycles.use_denoising = False
res = int(arg("--res", 1000))
sc.render.resolution_x, sc.render.resolution_y = res, int(res * 0.75)
sc.render.resolution_percentage = 100
sc.view_settings.view_transform = "AgX"

cam = bpy.data.objects.new("SF_Cam", bpy.data.cameras.new("SF_Cam"))
sc.collection.objects.link(cam)
cam.data.lens = 50
cam.data.clip_start = 0.001
sc.camera = cam


def aim(loc, target):
    cam.location = loc
    cam.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()


report = {}
for name in names:
    obj = bpy.data.objects[name]
    for o in meshes:
        o.hide_render = o is not obj
    t0 = time.time()
    _, mat = library.apply(obj, LIB)
    library.look_of(mat).inputs["Diagnostic View"].default_value = float(diag)
    bpy.context.view_layer.update()
    report[name] = {"apply_s": round(time.time() - t0, 2)}
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    center = sum(corners, Vector()) / 8
    radius = max((c - center).length for c in corners)
    view = Vector((1.0, -1.25, 0.95)).normalized()
    fov = 2 * math.atan(18 * 0.75 / cam.data.lens)
    aim(center + view * radius / math.sin(fov / 2) * 1.05, center)
    tag = name.replace(" ", "_") + ("_diag" if diag else "")
    sc.render.filepath = os.path.join(OUT, f"{tag}_product.png")
    bpy.ops.render.render(write_still=True)
    # Macros: ray-cast the part alone (other parts overlap it in world space)
    # through image points (u,v in 0..1, origin bottom-left), then move in.
    inv = obj.matrix_world.inverted()
    bpy.context.view_layer.update()
    frame = [cam.matrix_world @ p for p in cam.data.view_frame(scene=sc)]  # tr, br, bl, tl
    for mi, uv in enumerate(arg("--macro", "0.5,0.5").split(";")):
        u, v = map(float, uv.split(","))
        target = frame[2] + (frame[1] - frame[2]) * u + (frame[3] - frame[2]) * v
        o_l = inv @ cam.location
        hit, loc, *_ = obj.ray_cast(o_l, (inv @ target - o_l).normalized())
        if not hit:
            continue
        loc = obj.matrix_world @ loc
        aim(loc + (cam.location - loc).normalized() * float(arg("--macro-dist", 0.016)), loc)
        sc.render.filepath = os.path.join(OUT, f"{tag}_macro{mi}.png")
        bpy.ops.render.render(write_still=True)
        aim(center + view * radius / math.sin(fov / 2) * 1.05, center)
        bpy.context.view_layer.update()

with open(os.path.join(OUT, "apply_report.json"), "w") as f:
    json.dump(report, f, indent=1)
