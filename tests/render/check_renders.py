"""Render regression check: a fixed scene with the SliceField asset, rendered small on the
CPU, compared with stored reference images.

    blender -b --factory-startup --python-exit-code 1 --python tests/render/check_renders.py -- \
        [--update] [--engines cycles,eevee] [--only NAME,...] [--out DIR]

Builds the library and its own scene (a plate with a hole, a smooth sphere, a 120 mm plate
whose flat faces are split the most), drops the SliceField modifier (PLA) on each object and
renders a product and a macro view of each with Cycles and EEVEE, plus a Diagnostic View macro. Renders go to
DIR/renders (default DIR: ./out/render_check), with a diff image for each failure.
References live in tests/render/ref/<Blender major.minor>/; --update rewrites them
from this run.

EEVEE needs an OpenGL context: on a machine without a display, run with Mesa's
software renderer (see tools/check.sh render). Cycles always renders on the CPU.
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
VERSION = "%d.%d" % bpy.app.version[:2]
REF = os.path.join(HERE, "ref", VERSION)
OUT = os.path.join(os.path.abspath(arg("--out", os.path.join(REPO, "out", "render_check"))),
                   "renders")
ENGINES = arg("--engines", "cycles,eevee").split(",")
ONLY = set(arg("--only", "").split(",")) - {""}
UPDATE = "--update" in argv
RES = (160, 120)

# Tolerances on images box-filtered 2x2 (display values 0..1): mean absolute difference,
# and the share of pixels whose largest channel difference exceeds BAD_DIFF. Renders on the
# CI runner matched local ones exactly, so these only leave room for float noise; a 20%
# relief change moves the shaded views by 0.0004-0.003. A new Blender patch release or Mesa
# version can shift them: look at the diffs, then --update on that Blender version.
TOL = {"shaded": (0.0005, 0.002), "diag": (0.0005, 0.001)}
BAD_DIFF = 0.1


def build_scene():
    bpy.ops.wm.read_homefile(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system, sc.unit_settings.scale_length = "METRIC", 0.001  # 1 unit = 1 mm

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 2), scale=(30, 24, 4))
    plate = bpy.context.object
    plate.name = "Plate"
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=5, depth=10, location=(4, 0, 2))
    hole = bpy.context.object
    mod = plate.modifiers.new("Hole", "BOOLEAN")
    mod.object, mod.solver = hole, "EXACT"
    bpy.context.view_layer.objects.active = plate
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(hole)

    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=8,
                                         location=(50, 0, 8))
    bpy.context.object.name = "Sphere"
    bpy.ops.object.shade_smooth()

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 120, 0.6), scale=(120, 120, 1.2))
    bpy.context.object.name = "BigPlate"

    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 3.0
    sun.data.angle = math.radians(5)
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    sc.collection.objects.link(sun)
    sc.world = bpy.data.worlds.new("World")
    sc.world.color = (0.25, 0.25, 0.25)
    if hasattr(sc.world, "use_nodes"):
        sc.world.use_nodes = False

    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    cam.data.lens = 50
    cam.data.clip_start, cam.data.clip_end = 0.1, 2000
    sc.collection.objects.link(cam)
    sc.camera = cam

    sc.render.resolution_x, sc.render.resolution_y = RES
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = "Standard"
    sc.render.threads_mode = "FIXED"  # never all cores
    sc.render.threads = int(os.environ.get("SF_THREADS", 2))
    sc.cycles.device = "CPU"
    sc.cycles.seed = 0
    sc.cycles.use_animated_seed = False
    sc.cycles.use_denoising = False
    sc.cycles.use_adaptive_sampling = False
    return sc, cam


# object: macro target (world mm, 1 unit = 1 mm), view direction, macro distance (mm)
SHOTS = {
    "Plate": ((9.5, 0, 4), (0.6, -0.5, 0.8), 14),
    "Sphere": ((50 - 8 * math.cos(math.radians(40)), 0, 8 + 8 * math.sin(math.radians(40))),
               (-1, -0.6, 0.6), 12),
    "BigPlate": ((56, 176, 1.2), (0.6, -0.5, 0.8), 14),
}


def aim(cam, loc, target):
    cam.location = loc
    cam.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()


def views(cam, obj):
    """{view: camera location, target} for the product shot and the macro."""
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    center = sum(corners, Vector()) / 8
    radius = max((c - center).length for c in corners)
    fov = 2 * math.atan(18 * 0.75 / cam.data.lens)
    d = Vector((1.0, -1.25, 0.95)).normalized()
    target, view, dist = SHOTS[obj.name]
    target = Vector(target)
    return {"product": (center + d * radius / math.sin(fov / 2) * 1.05, center),
            "macro": (target + Vector(view).normalized() * dist, target)}


def set_engine(sc, engine, diag):
    if engine == "cycles":
        sc.render.engine = "CYCLES"
        sc.cycles.samples = 4 if diag else 32
    else:
        ids = {i.identifier for i in sc.render.bl_rna.properties["engine"].enum_items}
        sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in ids else "BLENDER_EEVEE"
        sc.eevee.taa_render_samples = 4 if diag else 16


def pixels(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    a = a.reshape(h, w, 4)[..., :3]
    return a[: h // 2 * 2, : w // 2 * 2].reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3))


def compare(new, ref):
    a, b = pixels(new), pixels(ref)
    if a.shape != b.shape:
        return float("inf"), 1.0, None
    d = np.abs(a - b)
    return float(d.mean()), float((d.max(-1) > BAD_DIFF).mean()), d


def write_diff(path, d):
    h, w = d.shape[:2]
    img = bpy.data.images.new("diff", w, h)
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :3] = np.clip(d * 4, 0, 1)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw, img.file_format = path, "PNG"
    img.save()
    bpy.data.images.remove(img)


def main():
    path = library.build(os.path.join(os.path.dirname(OUT), "library"))
    sc, cam = build_scene()
    objs = [sc.objects[n] for n in SHOTS]
    for o in objs:
        _, mat = library.apply(o, path)
    diag = library.look_of(mat).inputs["Diagnostic View"]
    os.makedirs(OUT, exist_ok=True)
    if UPDATE:
        os.makedirs(REF, exist_ok=True)
    shots = [(e, o, v, k) for e in ENGINES for o in objs for v, k in
             (("product", "shaded"), ("macro", "shaded"), ("macro", "diag"))]
    failed, missing = [], []
    for engine, obj, view, kind in shots:
        name = f"{engine}_{obj.name}_{view}" + ("_diag" if kind == "diag" else "")
        if ONLY and name not in ONLY:
            continue
        for o in objs:
            o.hide_render = o is not obj
        aim(cam, *views(cam, obj)[view])
        diag.default_value = float(kind == "diag")
        set_engine(sc, engine, kind == "diag")
        new = os.path.join(OUT, name + ".png")
        sc.render.filepath = new
        bpy.ops.render.render(write_still=True)
        ref = os.path.join(REF, name + ".png")
        if UPDATE:
            os.replace(new, ref)
            print(f"RENDER-CHECK updated {os.path.relpath(ref, REPO)}")
            continue
        if not os.path.exists(ref):
            missing.append(name)
            continue
        mad, bad, d = compare(new, ref)
        tol_mad, tol_bad = TOL[kind]
        ok = mad <= tol_mad and bad <= tol_bad
        print(f"RENDER-CHECK {'ok  ' if ok else 'FAIL'} {name}: mean diff {mad:.5f} "
              f"(max {tol_mad}), pixels off {bad:.5f} (max {tol_bad})")
        if not ok:
            failed.append(name)
            if d is not None:
                write_diff(os.path.join(OUT, name + "_diff.png"), d)
    if missing:
        print(f"RENDER-CHECK no reference for Blender {VERSION}: {', '.join(missing)} "
              f"(run with --update)")
    if failed or missing:
        print(f"RENDER-CHECK renders and diffs in {OUT}")
        sys.exit(1)
    print("RENDER-CHECK OK" if not UPDATE else f"RENDER-CHECK references in {REF}")


main()
