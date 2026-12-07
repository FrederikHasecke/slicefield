"""What SliceField costs: modifier evaluation time (the object's evaluation with the modifier minus without) and
Cycles render time (one F12 render: scene sync, the modifier, path tracing) of five parts with
the asset (PLA) against the same part with a plain Principled material of the same colour,
roughness and subsurface. Same scene, camera (the part fills 90 % of the frame), resolution and samples; the median of several
repeats after one warm-up render (kernel and shader compilation).

    tools/check.sh run blender -b --factory-startup --python tools/perf.py -- \
        --stl 3DBenchy.stl [--res 1280] [--samples 128] [--repeats 5] [--out out/perf]

Renders on the GPU (as the README images); --cpu only for a quick try of the script. Writes
OUT/perf.json, OUT/perf.md (the README table) and the last frame of each part and material.
"""
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.nodes import SUBSURFACE_MM  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
STL = arg("--stl")
RES = int(arg("--res", 1280))
SAMPLES = int(arg("--samples", 128))
REPEATS = int(arg("--repeats", 5))
OUT = os.path.abspath(arg("--out", os.path.join(REPO, "out", "perf")))
if not STL:
    sys.exit("--stl 3DBenchy.stl is needed (see CONTRIBUTING.md)")

sc = bpy.context.scene


def gpu():
    prefs = bpy.context.preferences.addons["cycles"].preferences
    sc.cycles.device = "CPU"
    for backend in () if "--cpu" in argv else ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue
        gpus = [d for d in prefs.get_devices_for_type(backend) if d.type != "CPU"]
        if gpus:
            for d in prefs.get_devices_for_type(backend):
                d.use = d.type != "CPU"
            sc.cycles.device = "GPU"
            return f"{backend}: {', '.join(d.name for d in gpus)}"
    if "--cpu" not in argv:
        sys.exit("No GPU backend found; pass --cpu only to try the script.")
    return "CPU"


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    us = sc.unit_settings
    us.system, us.scale_length, us.length_unit = "METRIC", 0.001, "MILLIMETERS"
    sc.render.engine = "CYCLES"
    device = gpu()
    sc.render.threads_mode = "FIXED"
    sc.render.threads = int(os.environ.get("SF_THREADS", 2))
    sc.cycles.samples = SAMPLES
    sc.cycles.use_adaptive_sampling = False  # the same work per pixel for both materials
    sc.cycles.use_denoising = False
    sc.render.resolution_x, sc.render.resolution_y = RES, RES * 9 // 16
    sc.render.resolution_percentage = 100
    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.055, 0.06, 1)
    sc.world = world
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 4.0
    sun.rotation_euler = Euler((math.radians(40), 0, math.radians(30)))
    sc.collection.objects.link(sun)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    cam.data.lens = 70.0
    cam.data.clip_start, cam.data.clip_end = 1.0, 5000.0
    cam.rotation_euler = Euler((math.radians(65), 0, math.radians(35)))
    sc.collection.objects.link(cam)
    sc.camera = cam
    return device


# --------------------------------------------------------------------------- parts
def ground(ob):
    """Bottom centre of the bounding box to the world origin."""
    co = np.array([v.co for v in ob.data.vertices])
    lo, hi = co.min(0), co.max(0)
    ob.data.transform(np.array([[1, 0, 0, -(lo[0] + hi[0]) / 2], [0, 1, 0, -(lo[1] + hi[1]) / 2],
                                [0, 0, 1, -lo[2]], [0, 0, 0, 1]]).tolist())
    ob.location = (0, 0, 0)
    return ob


def from_bmesh(name, bm, smooth):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.polygons.foreach_set("use_smooth", [smooth] * len(me.polygons))
    ob = bpy.data.objects.new(name, me)
    sc.collection.objects.link(ob)
    return ground(ob)


def benchy():
    bpy.ops.wm.stl_import(filepath=STL)
    ob = bpy.context.selected_objects[0]
    ob.name = "3DBenchy"
    ground(ob)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))
    return ob


def sculpt():
    """Icosphere (327,680 triangles) with a smooth lumpy displacement, 40 mm across."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=8, radius=20.0)
    for v in bm.verts:
        x, y, z = v.co / 20.0
        v.co *= 1 + 0.08 * math.sin(5 * x + 1) * math.sin(4 * y) + 0.05 * math.sin(9 * z + 2 * x) \
            + 0.02 * math.sin(23 * y + 17 * z)
    return from_bmesh("Sculpt", bm, True)


def lowpoly():
    """Suzanne, smooth-shaded, 40 mm wide."""
    bm = bmesh.new()
    bmesh.ops.create_monkey(bm)
    bmesh.ops.scale(bm, vec=(20, 20, 20), verts=bm.verts)
    return from_bmesh("Suzanne", bm, True)


def plate():
    """A 200 x 200 x 2 mm plate: two large flat faces."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(200, 200, 2), verts=bm.verts)
    return from_bmesh("Plate", bm, False)


def cad():
    """A bracket: 60 x 40 x 8 mm plate, four bolt holes, a boss with a bore, filleted
    corners as a CAD export has them, smooth by angle."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(60, 40, 8), verts=bm.verts)
    ob = from_bmesh("Bracket", bm, False)
    ops = [(dict(vertices=32, radius=2.75, depth=20, location=(x, y, 4)), "DIFFERENCE")
           for x in (-24, 24) for y in (-14, 14)]
    ops += [(dict(vertices=96, radius=10, depth=12, location=(0, 0, 10)), "UNION"),
            (dict(vertices=96, radius=6, depth=40, location=(0, 0, 10)), "DIFFERENCE")]
    for kw, op in ops:
        bpy.ops.mesh.primitive_cylinder_add(**kw)
        cut = bpy.context.object
        mod = ob.modifiers.new("Bool", "BOOLEAN")
        mod.object, mod.solver, mod.operation = cut, "EXACT", op
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.data.objects.remove(cut)
    bev = ob.modifiers.new("Bevel", "BEVEL")
    bev.width, bev.segments, bev.limit_method = 0.8, 4, "ANGLE"
    bpy.ops.object.modifier_apply(modifier=bev.name)
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))
    return ob


# --------------------------------------------------------------------------- measuring
def frame(ob):
    """Point the camera at the part so its vertices fill 90 % of the frame."""
    cam = sc.camera
    bpy.context.view_layer.update()
    W = np.array(ob.matrix_world)
    co = np.empty(len(ob.data.vertices) * 3)
    ob.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ W[:3, :3].T + W[:3, 3]
    lo, hi = co.min(0), co.max(0)
    centre = Vector((lo + hi) / 2)
    corners = [x for c in np.stack(np.meshgrid(*zip(lo, hi)), -1).reshape(-1, 3) for x in c]
    cam.location, _ = cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(), corners)
    for _ in range(4):  # the projected size scales with the distance; settle it in a few steps
        bpy.context.view_layer.update()
        P = np.array(cam.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(), x=sc.render.resolution_x,
                                            y=sc.render.resolution_y) @ cam.matrix_world.inverted())
        h = np.c_[co, np.ones(len(co))] @ P.T
        ndc = h[:, :2] / h[:, 3:]
        span = np.abs(ndc - (ndc.max(0) + ndc.min(0)) / 2).max() * 2 / 2  # NDC spans 2
        cam.location = centre + (cam.location - centre) * span / 0.9


def faces(ob):
    me = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
    return n


def render_times(n, name):
    out = []
    for _ in range(n + 1):  # the first one compiles kernels and shaders: not counted
        t = time.perf_counter()
        bpy.ops.render.render(write_still=False)
        out.append(time.perf_counter() - t)
    bpy.data.images["Render Result"].save_render(os.path.join(OUT, name + ".png"))
    return out[1:]


def eval_times(ob, n):
    """Wall time of re-evaluating the object (NodesModifier.execution_time stays 0 in
    background mode)."""
    out = []
    for _ in range(n):
        ob.update_tag()
        t = time.perf_counter()
        bpy.context.view_layer.update()
        out.append(time.perf_counter() - t)
    return out


def plain_material(sf_mat):
    look = library.look_of(sf_mat)
    m = bpy.data.materials.new("Plain")
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = look.inputs["Color"].default_value
    p.inputs["Roughness"].default_value = look.inputs["Roughness"].default_value
    p.inputs["Metallic"].default_value = look.inputs["Metallic"].default_value
    p.inputs["Transmission Weight"].default_value = look.inputs["Transmission"].default_value
    p.inputs["Subsurface Weight"].default_value = look.inputs["Subsurface"].default_value
    # The look's subsurface scale and radius, so both do the same subsurface work
    p.inputs["Subsurface Scale"].default_value = SUBSURFACE_MM * 1e-3 / bpy.context.scene.unit_settings.scale_length
    p.inputs["Subsurface Radius"].default_value = (1.0, 1.0, 1.0)
    return m


def main():
    os.makedirs(OUT, exist_ok=True)
    device = setup()
    lib = library.build_external(os.path.join(OUT, "library"))
    rows = []
    for make in (benchy, sculpt, lowpoly, plate, cad):
        ob = make()
        dims = [round(x, 1) for x in ob.dimensions]
        tris_in = faces(ob)
        frame(ob)
        mod, mat = library.apply(ob, lib, "PLA")
        plain = plain_material(mat)
        mod.show_render = mod.show_viewport = False
        ob.data.materials.clear()
        ob.data.materials.append(plain)
        t_plain = render_times(REPEATS, ob.name + "_plain")
        e_plain = eval_times(ob, REPEATS + 2)
        ob.data.materials.clear()
        mod.show_render = mod.show_viewport = True
        e_sf = eval_times(ob, REPEATS + 2)
        tris_out = faces(ob)
        t_sf = render_times(REPEATS, ob.name + "_slicefield")
        row = dict(part=ob.name, dimensions_mm=dims, triangles=tris_in, triangles_sf=tris_out,
                   eval_plain_s=e_plain, eval_sf_s=e_sf, render_plain_s=t_plain, render_sf_s=t_sf)
        rows.append(row)
        print("PERF", json.dumps(row), flush=True)
        bpy.data.objects.remove(ob)
    try:
        gpu_name = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                                  capture_output=True, text=True).stdout.strip()
    except OSError:
        gpu_name = ""
    cpu = next((ln.split(":", 1)[1].strip() for ln in open("/proc/cpuinfo") if ln.startswith("model name")),
               platform.processor()) if os.path.exists("/proc/cpuinfo") else platform.processor()
    meta = dict(blender=bpy.app.version_string, device=device, gpu=gpu_name, cpu=cpu,
                threads=sc.render.threads, resolution=[sc.render.resolution_x, sc.render.resolution_y],
                samples=SAMPLES, repeats=REPEATS)
    with open(os.path.join(OUT, "perf.json"), "w") as f:
        json.dump(dict(meta=meta, rows=rows), f, indent=1)
    med = statistics.median
    lines = ["| Part | Size (mm) | Triangles | Modifier | Render, plain | Render, SliceField |",
             "|---|---|--:|--:|--:|--:|"]
    for r in rows:
        p, s = med(r["render_plain_s"]), med(r["render_sf_s"])
        m = (med(r["eval_sf_s"]) - med(r["eval_plain_s"])) * 1000
        lines.append(f"| {r['part']} | {' × '.join(f'{d:g}' for d in r['dimensions_mm'])} | "
                     f"{r['triangles']:,} | {m:.{0 if m >= 10 else 1}f} ms | {p:.2f} s | "
                     f"{s:.2f} s (×{s / p:.2f}) |")
    with open(os.path.join(OUT, "perf.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("META", json.dumps(meta))


main()
