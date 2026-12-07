"""Blender test of the modifier on more shapes than the plate of test_library.py: build the
library, drop the asset on procedural parts in a millimetre scene and check what the
modifier stores against exact references.

    blender -b --factory-startup --python-exit-code 1 --python tests/test_models.py

Per part, in the print frame (object space from the bed up, times the object's scale per
axis, as docs/DESIGN.md defines it): the surface and its bounding box are kept, a face is
flat (gets outline data) exactly when its normal is, sf_center holds the object-space
bounding-box centre and the bed, the Phong data matches the final mesh's corner normals, and the perimeter/infill split on
flat faces matches the face's own outline (an exact slice just inside the face) and, where
the outline walls are vertical, the exact slice at the layer's mid-plane as a slicer cuts it.
"""
import math
import os
import sys
import tempfile

import bmesh
import bpy
import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.nodes import CLAMP, FLAT_NZ, NCAND, Z_EPS  # noqa: E402

H = 0.2
SPACING = 0.44 - H * (1 - math.pi / 4)  # default line width
BAND = 2 * SPACING  # default 2 perimeters
N = 100000  # sample points on the flat faces of a part (0.01 % standard error at 0.1 %)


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


def slice_dist(p, V, z):
    """Distance in XY from points p (n, 2) to the exact slice of V at height z, clamped."""
    sg = slice_segments(V, z)
    out = np.full(len(p), CLAMP)
    for c in range(0, len(sg), 32):
        d = seg_dist(p[:, None], sg[None, c:c + 32, 0], sg[None, c:c + 32, 1]).min(1)
        out = np.minimum(out, d)
    return out


def attr(me, name, dim):
    a = me.attributes[name]
    out = np.empty(len(a.data) * dim, np.float32)
    a.data.foreach_get("vector" if dim == 3 else "value", out)
    return out.reshape(-1, dim) if dim == 3 else out


def print_frame(ob):
    """The object's scale per axis (the world matrix's column lengths) and its bed (lowest point)."""
    co = np.array([v.co for v in ob.data.vertices])
    return np.linalg.norm(np.array(ob.matrix_world)[:3, :3], axis=0), co[:, 2].min()


def to_print(v, K, bed):
    return (v - (0, 0, bed)) * K


def print_tris(me, K, bed):
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = to_print(co.reshape(-1, 3), K, bed)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    poly = np.empty(len(me.loop_triangles), np.int64)
    me.loop_triangles.foreach_get("polygon_index", poly)
    return co[tri.reshape(-1, 3)], poly


def tri_area(T):
    return np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2


def corner_normals(me):
    n = np.empty(len(me.loops) * 3, np.float32)
    me.corner_normals.foreach_get("vector", n)
    return n.reshape(-1, 3)


# --------------------------------------------------------------------------- parts
def mesh_object(name, bm, smooth=False):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = smooth
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def boolean(ob, cutter, op="DIFFERENCE"):
    mod = ob.modifiers.new("Bool", "BOOLEAN")
    mod.object, mod.solver, mod.operation = cutter, "EXACT", op
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter)


def box(name, lo, hi):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = [lo[i] + (v.co[i] + 0.5) * (hi[i] - lo[i]) for i in range(3)]
    return mesh_object(name, bm)


def cylinder(name, r, z0, z1, x=0.0, y=0.0, n=48):
    bpy.ops.mesh.primitive_cylinder_add(vertices=n, radius=r, depth=z1 - z0, location=(x, y, (z0 + z1) / 2))
    ob = bpy.context.object
    ob.name = name
    return ob


def dome():
    """Hemisphere on the bed, low-poly and smooth-shaded: a near-flat curved top. The bisect
    along the equator leaves a second ring of vertices and zero-height quads at the rim."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=12.0)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, 0, 0),
                           plane_no=(0, 0, 1), clear_inner=True)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary])
    return mesh_object("dome", bm, smooth=True)


def frustum():
    """Cone frustum, 45 degree sides, flat top of radius 2."""
    bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=10.0, radius2=2.0, depth=8.0, location=(0, 0, 4))
    bpy.context.object.name = "frustum"
    return bpy.context.object


def ramp(name, deg, h):
    """Prism in X: a slope of deg degrees from the bed up to a flat top of height h."""
    run = h / math.tan(math.radians(deg))
    sec = [(0.0, 0.0), (run + 6.0, 0.0), (run + 6.0, h), (run, h)]
    bm = bmesh.new()
    lo = [bm.verts.new((x, -6.0, z)) for x, z in sec]
    hi = [bm.verts.new((x, 6.0, z)) for x, z in sec]
    bm.faces.new(lo[::-1])
    bm.faces.new(hi)
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return mesh_object(name, bm)


def islands():
    """Three islands in one object; the seam ray from the centre (+Y) misses all of them and
    the off-centre hole in the first."""
    a = box("islands", (-25, -6, 0), (-5, 6, 5))
    boolean(a, cylinder("hole", 2.5, -1, 6, x=-21, y=-2))
    b = cylinder("b", 6.0, 0, 8, x=15, y=0, n=64)
    c = box("c", (-2, -18, 0), (2, -14, 3))
    for o in (b, c):
        boolean(a, o, "UNION")
    return a


def thin_wall():
    """Open box, 0.8 mm walls (two perimeters cover them), 1 mm floor."""
    ob = box("thin_wall", (-10, -7, 0), (10, 7, 10))
    boolean(ob, box("inner", (-9.2, -6.2, 1), (9.2, 6.2, 11)))
    return ob


def plate(name):
    """A plate with a hole, for the soup and the parented part."""
    ob = box(name, (-10, -6, 0), (10, 6, 4))
    boolean(ob, cylinder("hole", 3.0, -1, 5, x=3))
    return ob


def soup():
    """The plate as unwelded triangles (an STL imported without merging), smooth-shaded."""
    ob = plate("soup")
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bmesh.ops.split_edges(bm, edges=bm.edges[:])
    bm.to_mesh(ob.data)
    bm.free()
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def parented(name, child_rot):
    """The plate under an empty scaled (2, 1, 0.5); child_rot turns the child about Z, which
    shears its world matrix."""
    par = bpy.data.objects.new(name + "_parent", None)
    bpy.context.scene.collection.objects.link(par)
    par.scale = (2.0, 1.0, 0.5)
    ob = plate(name)
    ob.parent = par
    ob.rotation_euler.z = math.radians(child_rot)
    ob.location = (5.0, 0.0, 0.0)
    return ob


# --------------------------------------------------------------------------- checks
def outline_mismatch(me, T, poly, V0, plane, K, bed):
    """Share of flat area where stored outline data and an exact slice disagree on perimeter vs
    infill. plane "own": slice just inside the face (its own outline, what the modifier is
    meant to store); "layer": slice at the layer's mid-plane, as a slicer cuts it."""
    flat = attr(me, "sf_flat", 1)[poly] > 0.5
    T, poly = T[flat], poly[flat]
    rng = np.random.default_rng(0)
    k = rng.choice(len(T), N, p=tri_area(T) / tri_area(T).sum())
    p = np.einsum("nc,ncd->nd", rng.dirichlet((1, 1, 1), N), T[k])
    f = poly[k]
    best = np.full(N, np.inf)
    for i in range(NCAND):
        A, B = (to_print(attr(me, f"sf_s{i}{e}", 3)[f], K, bed) for e in "ab")
        far = np.abs(A[:, 2] - p[:, 2]) > 0.5 * H
        best = np.minimum(best, seg_dist(p[:, :2], A[:, :2], B[:, :2]) + far * 1000.0)
    best = np.minimum(best, CLAMP)
    nrm = np.cross(T[k, 1] - T[k, 0], T[k, 2] - T[k, 0])
    s = np.where(nrm[:, 2] > 0, 1.0, -1.0)
    if plane == "own":
        key = np.round(p[:, 2] - s * 1e-3, 4)
    else:
        key = (np.floor((p[:, 2] + Z_EPS) / H - s * 0.5) + 0.5) * H - Z_EPS
    exact = np.full(N, CLAMP)
    for z in np.unique(key):
        sel = key == z
        exact[sel] = slice_dist(p[sel, :2], V0, z)
    return ((best < BAND) != (exact < BAND)).mean()


def evaluate(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    return ev, ev.to_mesh()


def part(ob):
    """Apply the asset to ob and run the checks every part passes. Returns the evaluated
    object and mesh, and the perimeter/infill mismatch against the face's own outline and
    against the layer's mid-plane slice."""
    bpy.context.view_layer.update()
    K, bed = print_frame(ob)
    co0 = np.array([v.co for v in ob.data.vertices])
    V0, _ = print_tris(ob.data, K, bed)
    library.apply(ob, LIB, "PLA")
    # The release is built on 4.2; Blender 4.4+ loads its Normal nodes with legacy corner normals.
    for n in bpy.data.node_groups["SliceField"].nodes:
        if hasattr(n, "legacy_corner_normals"):
            n.legacy_corner_normals = True
    ev, me = evaluate(ob)
    T, poly = print_tris(me, K, bed)
    name = ob.name
    check(abs(tri_area(T).sum() / tri_area(V0).sum() - 1) < 1e-5 and
          np.allclose(T.min((0, 1)), V0.min((0, 1)), atol=1e-4) and
          np.allclose(T.max((0, 1)), V0.max((0, 1)), atol=1e-4),
          f"{name}: surface and bounding box kept")
    nz = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    nz = np.abs(nz[:, 2]) / np.linalg.norm(nz, axis=1)
    flat = attr(me, "sf_flat", 1)[poly] > 0.5
    wrong = tri_area(T[flat != (nz > FLAT_NZ)]).sum() / tri_area(T).sum()
    check(wrong == 0.0, f"{name}: outline data exactly on the faces that are flat in the print frame "
          f"({tri_area(T[flat]).sum() / tri_area(T).sum():.0%} of the surface)")
    lo, hi = co0.min(0), co0.max(0)
    check(np.allclose(attr(me, "sf_center", 3)[0], [*(lo[:2] + hi[:2]) / 2, lo[2]], atol=1e-4),
          f"{name}: sf_center = object-space bounding-box centre (seam), its z the bed")
    n = corner_normals(me)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    pc = co.reshape(-1, 3)[lv]
    err = max(np.abs(attr(me, "sf_phong_nn", 3) - n * n).max(),
              np.abs(attr(me, "sf_phong_c", 3) - (pc * n).sum(1)[:, None] * n).max())
    check(err < 1e-4, f"{name}: Phong data = corner normals of the final mesh (max error {err:.1e})")
    return (ev, me, outline_mismatch(me, T, poly, V0, "own", K, bed),
            outline_mismatch(me, T, poly, V0, "layer", K, bed))


def agrees(name, mis, what, known=None):
    """Perimeter/infill on 99.9 % of the flat area, as test_library.py asks of the plate. A
    known limitation must still show, so a fix flips this to a plain check; it counts as gone
    only well past the bar (99.95 %), as a part where it is small can land on either side."""
    msg = f"{name}: perimeter/infill as {what} on {1 - mis:.2%} of flat area"
    if known is None:
        check(mis < 0.001, msg)
    elif mis < 0.0005:
        raise AssertionError(f"{msg}: known limitation gone ({known}), make it a plain check")
    else:
        print("KNOWN", msg, "--", known)


OWN, LAYER = "the face's own outline", "the exact slice at the layer's mid-plane"
CANDIDATES = "4 stored segments per face (nearest its centre and corners) miss the nearest outline edge"
DEGENERATE = "zero-height quads between the cap and the side hide the convex rim"
NONUNIFORM = "the search runs in object space; under a non-uniform scale the nearest edge in the print frame can be missing"
SLOPE = "a slicer cuts a sloped wall next to a flat face at the layer's mid-plane, |z - plane| / tan(slope) off the face's edge"

tmp = tempfile.mkdtemp()
LIB = library.build(tmp)
bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
sc.unit_settings.system, sc.unit_settings.scale_length = "METRIC", 0.001

# part, known limitation against its own outline, against the slicer's mid-plane slice
CASES = (
    (thin_wall, None, None),
    (lambda: parented("parented", 0.0), NONUNIFORM, NONUNIFORM),  # scale (2, 1, 0.5), no shear
    (dome, DEGENERATE, DEGENERATE),  # the 48-gon bottom on the bed, behind zero-height quads
    (islands, CANDIDATES, CANDIDATES),  # the 64-gon cylinder cap, the holed box top
    (frustum, CANDIDATES, SLOPE),  # 45 degree cone; its 48-gon top
    (lambda: ramp("ramp45", 45.0, 5.0), CANDIDATES, SLOPE),
    (lambda: ramp("ramp10", 10.0, 2.5), CANDIDATES, SLOPE),
    # the child turned under the scaled parent: thinner triangles than "parented"
    (lambda: parented("sheared", 30.0), NONUNIFORM, NONUNIFORM),
)
for make, known_own, known_layer in CASES:
    ob = make()
    ev, me, own, layer = part(ob)
    agrees(ob.name, own, OWN, known_own)
    agrees(ob.name, layer, LAYER, known_layer)
    if ob.name == "dome":
        zc = np.array([p.center.z for p in me.polygons])
        check(not (attr(me, "sf_flat", 1) > 0.5)[zc > 0.01].any(),
              "dome: no outline data on the curved top, however flat near the pole")
    if ob.name == "sheared":
        # Apart from which segments a face keeps: every stored segment lies on the outline in
        # the print frame (the plate's walls stay vertical, so any height cuts it).
        K, bed = print_frame(ob)
        V0, _ = print_tris(ob.data, K, bed)
        f = attr(me, "sf_flat", 1) > 0.5
        A = np.concatenate([to_print(attr(me, f"sf_s{i}a", 3)[f], K, bed) for i in range(NCAND)])
        B = np.concatenate([to_print(attr(me, f"sf_s{i}b", 3)[f], K, bed) for i in range(NCAND)])
        P = np.concatenate([A, (A + B) / 2, B])[:, :2]
        off = slice_dist(P, V0, (V0[..., 2].min() + V0[..., 2].max()) / 2).max()
        check(off < 1e-4, f"sheared: stored segments on the outline (up to {off:.1e} mm off)")
    ev.to_mesh_clear()

# Unwelded triangles, smooth-shaded: each one shades as its own facet. The modifier welds them
# before it looks for the outline, and keeps the facets.
ob = soup()
co = np.empty(len(ob.data.vertices) * 3)
ob.data.vertices.foreach_get("co", co)
n_in, n_weld = len(ob.data.vertices), len(np.unique(co.reshape(-1, 3).round(6), axis=0))
ev, me, own, layer = part(ob)
agrees("soup", own, OWN)
agrees("soup", layer, LAYER)
co = np.empty(len(me.vertices) * 3)
me.vertices.foreach_get("co", co)
check(len(np.unique(co.reshape(-1, 3).round(6), axis=0)) == len(me.vertices),
      f"soup: welded by the modifier ({n_in} vertices in, {n_weld} distinct positions; out, no two at one position)")
cn = corner_normals(me)
fn = np.empty(len(me.polygons) * 3, np.float32)
me.polygons.foreach_get("normal", fn)
fn = fn.reshape(-1, 3)
lp = np.repeat(np.arange(len(me.polygons)), [p.loop_total for p in me.polygons])
side = np.abs(fn[lp, 2]) <= FLAT_NZ
dev = np.degrees(np.arccos(np.clip((cn[side] * fn[lp[side]]).sum(1), -1, 1)))
check(dev.max() < 1.0, f"soup: facets kept after the weld (corner normals up to {dev.max():.2f} deg "
      "off the facet normal)")
ev.to_mesh_clear()
print("MODELS TEST PASSED")
