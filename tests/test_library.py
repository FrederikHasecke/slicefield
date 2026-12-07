"""Blender test of the asset library: build it, append the modifier into a fresh file as a
user would, and check what the modifier stores against an exact slice of the mesh; that the
layers stay on a part that moves, turns or is parented, without re-running the modifier; and
that a copy of the last release's asset in a user's file keeps working next to the new one.

    blender -b --factory-startup --python-exit-code 1 --python tests/test_library.py
"""
import math
import os
import statistics
import subprocess
import sys
import tempfile
import time

import bpy
import numpy as np
from mathutils import Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.look import LOOK_GROUP  # noqa: E402
from slicefield.nodes import AUTO_CODE, auto_code, auto_extents, CLAMP, FILAMENT_PRESETS, FLAT_ATTR, NCAND, PHONG_ATTRS, Z_EPS  # noqa: E402
from slicefield.outline import MODIFIER_GROUP  # noqa: E402

OLD_RELEASE = "v1.0.1"  # world-space asset; users' files hold copies of it
H = 0.2
SPACING = 0.44 - H * (1 - math.pi / 4)  # default line width
BAND = 2 * SPACING  # default 2 perimeters


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("OK", msg)


def slice_segments(V, z):
    """Triangle/plane intersection segments (k, 2, 2) of the triangles V (n, 3, 3) at z."""
    above = V[:, :, 2] > z
    m = (above.sum(1) == 1) | (above.sum(1) == 2)
    T, ab = V[m], above[m]
    pts, cross = [], []
    for i in range(3):
        a, b = T[:, i], T[:, (i + 1) % 3]
        t = (z - a[:, 2]) / np.where(b[:, 2] == a[:, 2], 1.0, b[:, 2] - a[:, 2])
        cross.append(ab[:, i] != ab[:, (i + 1) % 3])
        pts.append(a[:, :2] + t[:, None] * (b[:, :2] - a[:, :2]))
    cross, pts = np.stack(cross, 1), np.stack(pts, 1)
    pick = np.argsort(~cross, axis=1, kind="stable")[:, :2]
    return np.take_along_axis(pts, pick[:, :, None], 1)


def seg_dist(p, a, b):
    """Distance from points p (n, 2) to segments a-b, each (n, 2) or (k, 2) broadcast."""
    d = b - a
    t = np.clip(((p - a) * d).sum(-1) / np.maximum((d * d).sum(-1), 1e-12), 0, 1)
    return np.linalg.norm(p - (a + t[..., None] * d), axis=-1)


def attr(me, name, dim):
    a = me.attributes[name]
    out = np.empty(len(a.data) * dim, np.float32)
    a.data.foreach_get("vector" if dim == 3 else "value", out)
    return out.reshape(-1, dim) if dim == 3 else out


def print_tris(me, K, bed):
    """Triangles in the print frame: object space minus the bed height, times the object's scale."""
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = (co.reshape(-1, 3) - (0, 0, bed)) * K
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    poly = np.empty(len(me.loop_triangles), np.int64)
    me.loop_triangles.foreach_get("polygon_index", poly)
    return co[tri.reshape(-1, 3)], poly


tmp = tempfile.mkdtemp()
path = library.build(tmp)

# --- the file as shipped -----------------------------------------------------------------
check(os.path.exists(os.path.join(tmp, library.CATS_FILE)), "catalog file written")
check(not bpy.utils.blend_paths(), "self-contained: no external files (remote libraries download only the .blend)")
bpy.ops.wm.read_homefile(use_empty=True)  # the build left SliceField.blend open
with bpy.data.libraries.load(path, assets_only=True) as (src, _):
    assets = {"node_groups": list(src.node_groups), "materials": list(src.materials)}
check(assets["node_groups"] == [MODIFIER_GROUP], f"one modifier asset: {assets['node_groups']}")
check(sorted(assets["materials"]) == sorted(library.material_name(p) for p in FILAMENT_PRESETS),
      f"one material asset per preset ({len(FILAMENT_PRESETS)})")

# --- a user's file: mm scene, a plate with a hole and a boss, the asset dropped on it ------
bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
sc.unit_settings.system, sc.unit_settings.scale_length = "METRIC", 0.001
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 2), scale=(30, 24, 4))
plate = bpy.context.object
for kw, op in ((dict(vertices=48, radius=5, depth=10, location=(4, 0, 2)), "DIFFERENCE"),
               (dict(vertices=64, radius=3.5, depth=6, location=(-8, 0, 7)), "UNION")):
    bpy.ops.mesh.primitive_cylinder_add(**kw)
    cut = bpy.context.object
    mod = plate.modifiers.new("Bool", "BOOLEAN")
    mod.object, mod.solver, mod.operation = cut, "EXACT", op
    bpy.context.view_layer.objects.active = plate
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cut)
bpy.ops.object.shade_smooth()  # smooth-shaded CAD edges must not break the outline
plate.location.x = 40.0  # anywhere, turned: the modifier works in object space
plate.rotation_euler.z = math.radians(30)
bpy.context.view_layer.update()
K = np.array(plate.scale)  # the print frame keeps the object's scale (30, 24, 4)
co = np.array([v.co for v in plate.data.vertices])
BED = co[:, 2].min()  # the part's lowest point
V0, _ = print_tris(plate.data, K, BED)

mod, mat = library.apply(plate, path, "Silk PLA")
dg = bpy.context.evaluated_depsgraph_get()
ev = plate.evaluated_get(dg)
me = ev.to_mesh()
idx = np.empty(len(me.polygons), np.int32)
me.polygons.foreach_get("material_index", idx)
check(all(me.materials[i] and me.materials[i].original == mat for i in set(idx.tolist())), "the modifier assigns the picked material")
look = library.look_of(mat)
check(look.node_tree.name.startswith(LOOK_GROUP), "the material shows the look group")
check(abs(look.inputs["Metallic"].default_value - 0.7) < 1e-6, "Silk PLA preset values on the material")
stored = [f"sf_s{i}{e}" for i in range(NCAND) for e in "ab"] + ["sf_flat", "sf_center", *PHONG_ATTRS]
check(all(a in me.attributes for a in stored), "modifier stores outline segments, centre and Phong data")

# drivers: unit scale from the active scene, no Python expressions (asset needs no scripts)
drv = look.node_tree.animation_data.drivers
check(all(d.driver.type == "AVERAGE" for d in drv) and len(drv) == 1, f"{look.node_tree.name}: one non-Python driver")
# a driver on the modifier group would re-evaluate it every frame
check(not (mod.node_group.animation_data and mod.node_group.animation_data.drivers),
      f"{mod.node_group.name}: no driver")
check(abs(look.node_tree.nodes["Unit Scale"].outputs[0].default_value - 0.001) < 1e-9,
      "look reads the scene unit scale (0.001)")

# --- outline distance on flat faces vs an exact slice at each tread's layer plane --------
T, poly = print_tris(me, K, BED)
flat = attr(me, "sf_flat", 1)[poly] > 0.5
check(flat.mean() > 0.3, f"flat faces carry outline data ({flat.mean():.0%} of triangles)")
T, poly = T[flat], poly[flat]
area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
rng = np.random.default_rng(0)
n = 200000  # the error rate is ~0.06 %: 20000 samples left it within noise of the 0.1 % bound
k = rng.choice(len(T), n, p=area / area.sum())
p = np.einsum("nc,ncd->nd", rng.dirichlet((1, 1, 1), n), T[k])
f = poly[k]
mm = 1.0  # 1 unit = 1 mm
best = np.full(n, np.inf)
for i in range(NCAND):
    A, B = ((attr(me, f"sf_s{i}{e}", 3)[f] - (0, 0, BED)) * K * mm for e in "ab")
    far = np.abs(A[:, 2] - p[:, 2]) > 0.5 * H
    best = np.minimum(best, seg_dist(p[:, :2], A[:, :2], B[:, :2]) + far * 1000.0)
best = np.minimum(best, CLAMP)
nrm = np.cross(T[k, 1] - T[k, 0], T[k, 2] - T[k, 0])
s = np.where(nrm[:, 2] > 0, 1.0, -1.0)
jt = np.floor((p[:, 2] + Z_EPS) / H - s * 0.5)
exact = np.full(n, CLAMP)
for j in np.unique(jt):
    sel = jt == j
    sg = slice_segments(V0, (j + 0.5) * H - Z_EPS)
    if len(sg):
        d = np.min([seg_dist(p[sel, :2], sg[c:c + 1, 0], sg[c:c + 1, 1]) for c in range(len(sg))], axis=0)
        exact[sel] = np.minimum(d, CLAMP)
mis = (best < BAND) != (exact < BAND)
check(mis.mean() < 0.001, f"perimeter/infill as in an exact slice on {1 - mis.mean():.2%} of flat area")
lo, hi = co.min(0), co.max(0)
check(np.allclose(attr(me, "sf_center", 3)[0], [*(lo[:2] + hi[:2]) / 2, lo[2]], atol=1e-5),
      "sf_center = object-space bounding-box centre (seam), its z the lowest point (bed)")


def stored_units(m):
    """Model Units as the modifier packs it into sf_flat: 1 + m on flat faces, -m elsewhere."""
    v = attr(m, FLAT_ATTR, 1)
    return np.where(v > 0.5, v - 1.0, -v)


def resolve(code, scale, k):
    """mm per unit, as the look group reads the stored code with the scene's unit scale and
    the object's scale k per axis (Auto carries the part's extents in object units)."""
    if code > AUTO_CODE / 2:
        big = max(e * ki for e, ki in zip(auto_extents(code), np.broadcast_to(k, 3))) > 1.0
        return 1.0 if abs(scale - 1.0) <= 1e-6 and big else scale * 1000
    return code if code > 0 else scale * 1000


code = stored_units(me)
check(np.all(code == auto_code(hi - lo)) and resolve(code[0], 0.001, K) == 1.0,
      "Model Units Auto in a mm scene: 1 mm per unit")
ext = auto_extents(code[0])
check(all(abs(math.log2(a / b)) <= 0.5 / 4 for a, b in zip(ext, hi - lo)),
      f"Auto keeps the extents per axis within an eighth octave ({np.round(ext, 3)} for {hi - lo})")
faces_mm = len(me.polygons)
ev.to_mesh_clear()


# --- Model Units: the same plate in a scene whose units were never changed ----------------
def units_of(obj, units=None):
    """(stored Model Units code, face count) of obj, with Model Units set (None: as is)."""
    if units is not None:
        library.set_input(obj.modifiers[MODIFIER_GROUP], "Model Units", units)
        obj.update_tag()
    e = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = e.to_mesh()
    v, nf = stored_units(m), len(m.polygons)
    e.to_mesh_clear()
    check(np.ptp(v) <= 1e-5 * max(v[0], 1.0), f"{obj.name}: one Model Units value on the whole part")
    return float(v[0]), nf


sc.unit_settings.scale_length = 1.0  # Blender's default: 1 unit = 1 m
c, nf = units_of(plate)
check(resolve(c, 1.0, K) == 1.0 and nf == faces_mm,
      "Auto: a 30-unit part in an untouched scene is in mm, split as in the mm scene")
check(resolve(units_of(plate, "Scene Units")[0], 1.0, K) == 1000.0, "Scene Units: 1 unit = 1 m")
check(abs(units_of(plate, "Inches")[0] - 25.4) < 1e-5, "Inches: 25.4 mm per unit, stored as such")
bpy.ops.mesh.primitive_cube_add(size=0.03, location=(0, 0, 0.015))  # a 30 mm cube modelled in metres
small = bpy.context.object
small.name = "Metres"
library.apply(small, path)
check(resolve(units_of(small)[0], 1.0, 1) == 1000.0, "Auto: a 0.03-unit part in an untouched scene is in metres")
c_small, c_plate = units_of(small)[0], units_of(plate, "Auto")[0]
check(abs(resolve(c_small, 0.01, 1) - 10.0) < 1e-4 and abs(resolve(c_plate, 0.01, K) - 10.0) < 1e-4,
      "Auto: a scene unit scale the user set (0.01) is used as set")
# Non-uniform scale counts per axis: a mm rod at X scale 0.001 is 0.06 units across (metres),
# a mm plate at the same scale still 50 units in Y (mm).
for dims, mm in (((60.0, 0.02, 0.01), 1000.0), ((60.0, 50.0, 4.0), 1.0)):
    bpy.ops.mesh.primitive_cube_add(size=1.0, scale=dims)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ob = bpy.context.object
    ob.scale = (0.001, 1.0, 1.0)
    library.apply(ob, path)
    check(resolve(units_of(ob)[0], 1.0, ob.scale) == mm,
          f"Auto: a {dims} mesh at scale (0.001, 1, 1) is {mm:g} mm per unit")
    bpy.data.objects.remove(ob)
sc.unit_settings.scale_length = 0.001

# --- the look group's outputs work in a user's own material ------------------------------
outs = {s.name for s in look.node_tree.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "OUTPUT"}
check({"Shader", "Base Color", "Roughness", "Normal", "Wall", "Perimeter", "Seam", "Outline Map"} <= outs,
      "look group outputs for user materials")

# --- the layers stay on the part: Diagnostic View with the camera parented to the part -----
diag = look.inputs["Diagnostic View"]
diag.default_value = 1.0  # emission only: independent of the lights and the world
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
sc.camera, cam.data.lens, cam.data.clip_start = cam, 50, 0.1
target = plate.matrix_world @ Vector((9.5 / 30, 0.0, 0.5))  # the hole's rim on the top
eye = target + Vector((0.6, -0.5, 0.8)).normalized() * 14
cam.location, cam.rotation_euler = eye, (target - eye).to_track_quat("-Z", "Y").to_euler()
bpy.context.view_layer.update()
cam.parent, cam.matrix_parent_inverse = plate, plate.matrix_world.inverted()
sc.render.engine = "CYCLES"
sc.cycles.device, sc.cycles.samples, sc.cycles.seed = "CPU", 4, 0
sc.cycles.use_denoising = sc.cycles.use_adaptive_sampling = False
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 120, 90, 100
sc.render.threads_mode, sc.render.threads = "FIXED", int(os.environ.get("SF_THREADS", 2))
sc.view_settings.view_transform = "Standard"


def diag_render(name):
    sc.render.filepath = os.path.join(tmp, name + ".png")
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(sc.render.filepath)
    a = np.array(img.pixels[:], np.float32).reshape(90, 120, 4)[..., :3]
    bpy.data.images.remove(img)
    return a


rest = diag_render("rest")
check((rest.max(-1) > 0.5).mean() > 0.5, "diagnostic render shows the part")
pose = plate.matrix_world.copy()
hinge = bpy.data.objects.new("Hinge", None)
sc.collection.objects.link(hinge)
hinge.location, hinge.rotation_euler = (-20.0, 15.0, 30.0), (0.4, -0.7, 1.1)
for how in ("moved by half a layer and tilted", "parented to a turned empty"):
    if how.startswith("moved"):
        plate.location.z += 0.5 * H
        plate.rotation_euler.x = math.radians(20)
    else:
        plate.parent = hinge
    bpy.context.view_layer.update()
    a = diag_render(how.split()[0])
    changed = (np.abs(a - rest).max(-1) > 0.1).mean()
    check(changed < 0.002, f"layers stay on the part {how}: {changed:.2%} of pixels change")
plate.parent = None
plate.matrix_world = pose

# --- Auto counts the object's scale: in a scene whose units were never changed, a mesh in mm
# renders as Metres at object scale 0.001 and as Millimetres at scale 1 ----------------------
sc.unit_settings.scale_length = 1.0
plate.hide_render = True
cam.parent = None
cam.data.clip_start = 1e-4
bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=10.0, depth=6.0)
part = bpy.context.object
part_mod, _ = library.apply(part, path, "Silk PLA")  # the material in Diagnostic View
# (a mm cylinder 20 x 20 x 6 at scale (0.001, 0.001, 0.1) is 0.6 units tall: metres)
for (k, kz), units in (((0.001, 0.001), "Metres"), ((1.0, 1.0), "Millimetres"), ((0.001, 0.1), "Metres")):
    part.scale, part.location = (k, k, kz), (2.0, 0.0, 3.0 * kz)
    target = Vector((2.0 + 9.5 * k, 0.0, 6.0 * kz))  # the top's rim
    eye = target + Vector((0.6, -0.5, 0.8)).normalized() * 14.0 * k
    cam.location, cam.rotation_euler = eye, (target - eye).to_track_quat("-Z", "Y").to_euler()
    shots = []
    other = "Millimetres" if units == "Metres" else "Metres"
    for u in ("Auto", units, other):
        library.set_input(part_mod, "Model Units", u)
        part.update_tag()
        shots.append(diag_render(f"units_{k}_{kz}_{u}"))
    changed, apart = ((np.abs(shots[0] - b).max(-1) > 0.1).mean() for b in shots[1:])
    check((shots[0].max(-1) > 0.5).mean() > 0.5 and changed < 0.002 and apart > 0.05,
          f"Auto: a mm mesh at object scale ({k}, {k}, {kz}) renders as {units} ({changed:.2%} of pixels "
          f"differ; {apart:.0%} from {other})")
bpy.data.objects.remove(part)
plate.hide_render = False
sc.unit_settings.scale_length = 0.001
diag.default_value = 0.0

# --- a transform-only animation does not re-run the modifier ---------------------------
for f, loc, rz, k in ((1, (40, 0, 0), 30, 1.0), (12, (80, 20, 10), 120, 1.5)):
    plate.location, plate.rotation_euler, plate.scale = loc, (0, 0, math.radians(rz)), K * k
    for prop in ("location", "rotation_euler", "scale"):  # the scale counts in the look only
        plate.keyframe_insert(prop, frame=f)
sc.frame_set(1)
runs, times = set(), []
for f in range(2, 13):
    t0 = time.perf_counter()
    sc.frame_set(f)
    times.append(time.perf_counter() - t0)
    ev = plate.evaluated_get(bpy.context.evaluated_depsgraph_get())
    runs.add(ev.modifiers[mod.name].execution_time)
check(len(runs) == 1, f"moving, turning and scaling the part re-runs the modifier on {len(runs) - 1 or 0} of 11 frames "
      f"(frame change {statistics.median(times) * 1e3:.2f} ms, modifier {max(runs) * 1e3:.1f} ms)")
plate.animation_data_clear()

# --- a user's file with the last release's asset: it keeps working next to the new one ---
old = os.path.join(tmp, "old")
src = subprocess.run(["git", "-C", REPO, "archive", OLD_RELEASE,
                      "slicefield", "tools", "extension", "library"],
                     capture_output=True, check=True).stdout
os.makedirs(old)
subprocess.run(["tar", "-x", "-C", old], input=src, check=True)
subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1",
                "--threads", os.environ.get("SF_THREADS", "2"), "--python",
                os.path.join(old, "tools", "build_library.py"), "--", "--out", os.path.join(old, "out")],
               check=True, capture_output=True)
old_path = os.path.join(old, "out", library.BLEND)


def stored(obj):
    m = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    out = {n: attr(m, n, 3) for n in ("sf_s0a", "sf_center", PHONG_ATTRS[2])}
    obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
    return out


bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
sc.unit_settings.system, sc.unit_settings.scale_length = "METRIC", 0.001
bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=6, depth=5, location=(30, 10, 2.5),
                                    rotation=(0, 0, 0.5))
part = bpy.context.object
with bpy.data.libraries.load(old_path, assets_only=True) as (src, dst):
    dst.node_groups, dst.materials = [MODIFIER_GROUP], [library.material_name("PLA")]
old_mod = part.modifiers.new(MODIFIER_GROUP, "NODES")
old_mod.node_group = dst.node_groups[0]
library.set_input(old_mod, "Material", dst.materials[0])
before = stored(part)
user = os.path.join(tmp, "user.blend")
bpy.ops.wm.save_as_mainfile(filepath=user)
name = part.name
bpy.ops.wm.open_mainfile(filepath=user)
part = bpy.data.objects[name]
old_mod, old_mat = part.modifiers[MODIFIER_GROUP], bpy.data.materials[library.material_name("PLA")]
check(all(np.array_equal(v, stored(part)[k]) for k, v in before.items()),
      f"a file with the {OLD_RELEASE} asset reopens with the same modifier output")
bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=6, depth=5, location=(60, 10, 2.5))
new_part = bpy.context.object
groups, mats = library.load(path, (MODIFIER_GROUP,), (library.material_name("PLA"),))
new_mod = new_part.modifiers.new(MODIFIER_GROUP, "NODES")
new_mod.node_group = groups[0]
library.set_input(new_mod, "Material", mats[0])
check(groups[0] != old_mod.node_group and mats[0] != old_mat,
      f"the new asset comes in next to the old copy ({groups[0].name}, {mats[0].name})")
check(all(np.array_equal(v, stored(part)[k]) for k, v in before.items()),
      "the old copy's modifier output is unchanged by the new asset")
old_look = library.look_of(old_mat).node_tree
check(old_look != library.look_of(mats[0]).node_tree,
      f"the old material keeps its own look ({old_look.name})")
lo = np.array([v.co for v in new_part.data.vertices]).min(0)
check(abs(stored(new_part)["sf_center"][0, 2] - lo[2]) < 1e-5, "the new asset works in the same file")
print("LIBRARY TEST PASSED")
