"""Blender test of the asset library: build it, append the modifier into a fresh file as a
user would, and check what the modifier stores against an exact slice of the mesh.

    blender -b --factory-startup --python-exit-code 1 --python tests/test_library.py
"""
import math
import os
import sys
import tempfile

import bpy
import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.look import LOOK_GROUP  # noqa: E402
from slicefield.nodes import AUTO_CODE, CLAMP, FILAMENT_PRESETS, FLAT_ATTR, NCAND, PHONG_ATTRS, Z_EPS  # noqa: E402
from slicefield.outline import MODIFIER_GROUP  # noqa: E402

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


def world_tris(me, W):
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ W[:3, :3].T + W[:3, 3]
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
plate.location.x = 40.0  # anywhere on the bed, turned: the modifier works in world space
plate.rotation_euler.z = math.radians(30)
bpy.context.view_layer.update()
V0, _ = world_tris(plate.data, np.array(plate.matrix_world))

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
W = np.array(plate.matrix_world)
T, poly = world_tris(me, W)
flat = attr(me, "sf_flat", 1)[poly] > 0.5
check(flat.mean() > 0.3, f"flat faces carry outline data ({flat.mean():.0%} of triangles)")
T, poly = T[flat], poly[flat]
area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
rng = np.random.default_rng(0)
n = 20000
k = rng.choice(len(T), n, p=area / area.sum())
p = np.einsum("nc,ncd->nd", rng.dirichlet((1, 1, 1), n), T[k])
f = poly[k]
mm = 1.0  # 1 unit = 1 mm
best = np.full(n, np.inf)
for i in range(NCAND):
    A, B = attr(me, f"sf_s{i}a", 3)[f] * mm, attr(me, f"sf_s{i}b", 3)[f] * mm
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
check(np.allclose(attr(me, "sf_center", 3)[0], (V0.min((0, 1)) + V0.max((0, 1))) / 2, atol=0.01),
      "seam centre = world bounding-box centre")


def stored_units(m):
    """Model Units as the modifier packs it into sf_flat: 1 + m on flat faces, -m elsewhere."""
    v = attr(m, FLAT_ATTR, 1)
    return np.where(v > 0.5, v - 1.0, -v)


def resolve(code, scale):
    """mm per unit, as the look group reads the stored code with the scene's unit scale."""
    if code > AUTO_CODE / 2:
        return 1.0 if abs(scale - 1.0) <= 1e-6 else scale * 1000
    return code if code > 0 else scale * 1000


code = stored_units(me)
check(np.allclose(code, AUTO_CODE) and resolve(AUTO_CODE, 0.001) == 1.0,
      "Model Units Auto in a mm scene: 1 mm per unit")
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
check(resolve(c, 1.0) == 1.0 and nf == faces_mm,
      "Auto: a 30-unit part in an untouched scene is in mm, split as in the mm scene")
check(resolve(units_of(plate, "Scene Units")[0], 1.0) == 1000.0, "Scene Units: 1 unit = 1 m")
check(abs(units_of(plate, "Inches")[0] - 25.4) < 1e-5, "Inches: 25.4 mm per unit, stored as such")
bpy.ops.mesh.primitive_cube_add(size=0.03, location=(0, 0, 0.015))  # a 30 mm cube modelled in metres
small = bpy.context.object
small.name = "Metres"
library.apply(small, path)
check(resolve(units_of(small)[0], 1.0) == 1000.0, "Auto: a 0.03-unit part in an untouched scene is in metres")
c_small, c_plate = units_of(small)[0], units_of(plate, "Auto")[0]
check(abs(resolve(c_small, 0.01) - 10.0) < 1e-4 and abs(resolve(c_plate, 0.01) - 10.0) < 1e-4,
      "Auto: a scene unit scale the user set (0.01) is used as set")
sc.unit_settings.scale_length = 0.001

# --- the look group's outputs work in a user's own material ------------------------------
outs = {s.name for s in look.node_tree.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "OUTPUT"}
check({"Shader", "Base Color", "Roughness", "Normal", "Wall", "Perimeter", "Seam", "Outline Map"} <= outs,
      "look group outputs for user materials")
print("LIBRARY TEST PASSED")
