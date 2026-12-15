"""The README gallery's renders: printable parts, modelled here, each in a filament it would be
printed in. GPU, then tools/identity.py lays out the sheets:

    tools/check.sh run blender -b --factory-startup --python tools/readme_scenes.py -- \
        --props POLYHAVEN [--shots bench,evening,parts,macros,own] [--only PART,...] \
        [--out out/scenes] [--res 1800] [--samples 512] [--cpu]

POLYHAVEN holds the CC0 models and the studio HDRI from polyhaven.com the scenes are set with, one
folder each: oak_veneer_01, plastered_wall_04, potted_plant_04, screwdriver, pliers and
poly_haven_studio.

Scene units are metres, sizes below are mm. Every part is modelled as it is printed, +Z up, and
then put to use: the layers stay with it.
"""
import glob
import math
import os
import random
import sys

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
OUT = os.path.abspath(arg("--out", os.path.join(REPO, "out", "scenes")))
PROPS = os.path.expanduser(arg("--props", "~/Downloads/polyhaven"))
RES, SAMPLES = int(arg("--res", 1800)), int(arg("--samples", 512))
ONLY = arg("--only", "").split(",") if arg("--only") else None
MM = 1e-3
TAU = 2 * math.pi
sc = bpy.context.scene


def srgb(hexs):
    lin = lambda c: ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92  # noqa: E731
    return tuple(lin(int(hexs[i:i + 2], 16) / 255) for i in (1, 3, 5)) + (1.0,)


# ---------------------------------------------------------------- modelling

def to_object(name, verts, faces, sharp=35):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in np.asarray(verts) * MM], [], faces)
    me.validate()
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp))
    ob = bpy.data.objects.new(name, me)
    sc.collection.objects.link(ob)
    return ob


def turned(name, outer, zs, inner=None, inner_zs=None, n=360, floor=False, sharp=35,
           twist=lambda z: 0.0):
    """A solid whose outline is a radius per angle and height (star-shaped sections). inner is
    the hole: through, or down to inner_zs[0] with floor. twist turns the section with the
    height, mesh and all, so a slanted crease runs along edges."""
    th = np.arange(n) / n * TAU
    rings = [(np.broadcast_to(outer(z, th), n), z) for z in zs]
    if inner:
        rings += [(np.broadcast_to(inner(z, th), n), z) for z in reversed(inner_zs)]
    verts = np.concatenate([np.stack([r * np.cos(th + twist(z)), r * np.sin(th + twist(z)), np.full(n, z)], 1)
                            for r, z in rings])
    faces, count = [], len(rings)
    closed = inner and not floor
    for i in range(count if closed else count - 1):
        a, b = i * n, (i + 1) % count * n
        faces += [(a + j, a + (j + 1) % n, b + (j + 1) % n, b + j) for j in range(n)]
    if not closed:
        faces += [tuple(range(n))[::-1], tuple((count - 1) * n + j for j in range(n))]
    return to_object(name, verts, faces, sharp)


def rounded(points, radius, steps=8):
    """A polygon with its corners rounded."""
    out, p = [], [Vector(q) for q in points]
    for i, c in enumerate(p):
        u, v = (p[i - 1] - c).normalized(), (p[(i + 1) % len(p)] - c).normalized()
        half = u.angle(v) / 2
        mid = c + (u + v).normalized() * radius / math.sin(half)
        a, b = c + u * radius / math.tan(half) - mid, c + v * radius / math.tan(half) - mid
        out += [tuple(mid + a.slerp(b, t / steps, a)) for t in range(steps + 1)]
    return out


def circle(x, y, r, n=72):
    return [(x + r * math.cos(i / n * TAU), y + r * math.sin(i / n * TAU)) for i in range(n)]


def plate(name, outline, holes, height, chamfer=0.4):
    """A flat part: a 2D outline with holes, extruded, its edges chamfered."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.fill_mode = "2D", "BOTH"
    cu.extrude, cu.bevel_depth, cu.bevel_resolution = (height / 2 - chamfer) * MM, chamfer * MM, 0
    cu.offset = -chamfer * MM
    for loop in [outline] + holes:
        sp = cu.splines.new("POLY")
        sp.points.add(len(loop) - 1)
        for pt, (x, y) in zip(sp.points, loop):
            pt.co = (x * MM, y * MM, 0, 1)
        sp.use_cyclic_u = True
    tmp = bpy.data.objects.new(name, cu)
    sc.collection.objects.link(tmp)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp)
    me.transform(Matrix.Translation((0, 0, height / 2 * MM)))
    me.materials.clear()
    ob = bpy.data.objects.new(name, me)
    sc.collection.objects.link(ob)
    weld = ob.modifiers.new("Weld", "WELD")
    weld.merge_threshold = 1e-6
    bake(ob)
    ob.data.shade_smooth()
    ob.data.set_sharp_from_angle(angle=math.radians(30))
    return ob


def bake(ob):
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    ob.modifiers.clear()
    ob.data = me


def saw(x):
    """Triangle wave, 1 at whole numbers, -1 between them."""
    return 1 - 4 * np.abs(np.mod(x + 0.5, 1) - 0.5)


def planter():
    """Twisted flutes, 48 mm across."""
    def body(z, th):
        return 19 + 5 * (z / 44) ** 0.8 + 0.9 * np.abs(np.sin(9 * th))
    zs = np.linspace(0, 44, 90)
    return turned("Planter", lambda z, th: body(z, th) - max(0, 0.6 - z), zs,
                  lambda z, th: 16.6 + 5 * (z / 44) ** 0.8, np.linspace(2.4, 44, 30), n=720, floor=True,
                  twist=lambda z: -0.9 * z / 44)


def rook():
    """A chess rook with a coursed stone wall, 58 mm high."""
    courses, bricks = 4.0, 12

    def wall(z, th):
        base = np.interp(z, (0, 3, 3.01, 6, 8.5, 40, 44, 44.01, 58), (15, 15, 14, 13.4, 11, 9.4, 13, 13.6, 13.6))
        if not 9 < z < 40:
            return np.full_like(th, base)
        k = math.floor((z - 9) / courses)
        bed = min((z - 9) % courses, courses - (z - 9) % courses)
        joint = (1 - np.abs(saw(th / TAU * bricks + 0.5 * (k % 2)) * 0.5 + 0.5)) * base * TAU / bricks / 2
        return base - 0.55 * (1 - np.clip(np.minimum(bed, joint) / 0.45, 0, 1))
    zs = np.unique(np.concatenate([(0, 0.5, 3, 3.01, 6, 8.5), np.arange(9, 40.01, 0.16), (41, 42, 43, 44, 44.01, 58)]))
    ob = turned("Rook", wall, zs, lambda z, th: np.full_like(th, 9.6), [50, 58], n=720, floor=True, sharp=40)
    for i in range(3):
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 56 * MM), rotation=(0, 0, i * TAU / 6))
        cut = bpy.context.object
        cut.scale = (40 * MM, 5.4 * MM, 10 * MM)
        m = ob.modifiers.new("Cut", "BOOLEAN")
        m.operation, m.object, m.solver = "DIFFERENCE", cut, "EXACT"
        bake(ob)
        bpy.data.objects.remove(cut)
    ob.data.set_sharp_from_angle(angle=math.radians(40))
    return ob


def pawn():
    """A chess pawn, 46 mm high: its ball shows the steps widen towards the top."""
    ball, r = 35.5, 10.5
    low = (0, 3, 3.01, 6, 9, 14, 20, 24, 24.6, 26, 26.6)
    foot = lambda z: np.interp(z, low, (14, 14, 13, 12.6, 9.6, 7.2, 5.9, 5.6, 9.2, 9.2, 5.8))  # noqa: E731
    start = ball - math.sqrt(r * r - 5.8 * 5.8)
    up = [ball - r * math.cos(a) for a in np.linspace(math.acos((ball - start) / r), math.pi - 0.02, 90)]
    return turned("Pawn", lambda z, th: 0 * th + (foot(z) if z < start else math.sqrt(max(0.01, r * r - (z - ball) ** 2))),
                  list(low) + up, n=360)


def lampshade():
    """Pleats that swing back half way up, printed as one open wall, 78 mm high."""
    def wall(z, th):
        bulge = 21 + 8 * math.sin(math.pi * (0.12 + 0.76 * z / 78)) ** 1.2
        return bulge + 1.7 * saw(20 * th / TAU)
    zs = np.linspace(0, 78, 120)
    return turned("Lampshade", wall, zs, lambda z, th: wall(z, th) - 1.3, zs, n=800, sharp=25,
                  twist=lambda z: -0.5 * math.sin(math.pi * z / 78))


def tyre():
    """A model car's tyre, 56 mm across, printed lying down."""
    def tread(z, th):
        v = np.mod(th / TAU * 26, 1)
        shoulder = 1.6 * max(0, abs(z - 11) - 8.5) / 2.5
        groove = 1.9 * np.clip((np.abs(v - 0.5) - 0.32) / 0.05, 0, 1)
        return 28 - shoulder - np.where(abs(z - 11) < 1.0, 1.9, groove)
    zs = np.unique(np.concatenate([np.linspace(0, 22, 67), (9.99, 10.01, 11.99, 12.01)]))
    return turned("Tyre", tread, zs, lambda z, th: 18.0, [0, 22], n=1040, sharp=30,
                  twist=lambda z: -0.22 * abs(z - 11) / 11)


def wheel():
    """The tyre's rim: six spokes."""
    holes = [circle(0, 0, 2.6)]
    for i in range(6):
        a, w = i * TAU / 6, 0.36
        arc = [(14.2 * math.cos(a + t), 14.2 * math.sin(a + t)) for t in np.linspace(-w, w, 9)]
        holes.append(rounded([(6.4 * math.cos(a), 6.4 * math.sin(a)), arc[0], arc[-1]], 1.2))
    return plate("Wheel", circle(0, 0, 17.9, 180), holes, 18)


def bracket():
    """A shelf bracket: an L with a braced web, printed on its side."""
    outline = rounded([(0, 0), (58, 0), (58, 7), (7, 66), (0, 66)], 1.6)
    holes = [rounded([(7, 7), (25, 7), (7, 27.5)], 1.6), rounded([(30.5, 7), (48, 7), (34, 23)], 1.6),
             rounded([(7, 34), (28, 10.5), (30.5, 27), (7, 54)], 1.6)]
    return plate("Bracket", outline, holes, 14)


def bowl():
    """A shallow bowl with a ribbed wall, 66 mm across."""
    def wall(z, th):
        return 20 + 12 * math.sin(min(z / 26, 1) * math.pi / 2) ** 0.8 + 0.55 * saw(60 * th / TAU)
    return turned("Bowl", wall, np.linspace(0, 26, 60),
                  lambda z, th: 17.6 + 12 * math.sin(min(z / 26, 1) * math.pi / 2) ** 0.8 + 0 * th,
                  np.linspace(2.2, 26, 40), n=720, floor=True)


SUN, PLANET, MODULE, GEAR = 12, 9, 1.6, 14  # teeth, module and height of the gear set


def gear_set():
    """Herringbone planetary gears: ring, three planets and a sun that mesh. Returns
    [(object, role)], placed in one another."""
    ring = SUN + 2 * PLANET
    rs, rp, rr = (MODULE * n / 2 for n in (SUN, PLANET, ring))

    def swing(r):  # the helix, as a turn of a gear with pitch radius r
        return lambda z: math.tan(math.radians(28)) * abs(z - GEAR / 2) / r

    def teeth(n, r, slack):
        low, high = (-1.1, 0.95) if slack > 0 else (-0.95, 1.1)
        return lambda z, th: r + MODULE * np.clip(2.4 * (saw(n * th / TAU) - slack), low, high)
    zs = np.linspace(0, GEAR, 29)
    hexagon = lambda z, th: 4.1 / np.cos(np.mod(th, TAU / 6) - TAU / 12)  # noqa: E731
    out = [(turned("Ring", lambda z, th: 29.5 + 0 * th + 0.5 * np.clip(2 * saw(45 * th / TAU), -1, 1), zs,
                   teeth(ring, rr, -0.09), zs, n=1800, sharp=25, twist=swing(-rr)), "ring"),
           (turned("Sun", teeth(SUN, rs, 0.09), zs, hexagon, [0, GEAR], n=720, sharp=25, twist=swing(rs)), "sun")]
    for k in range(3):
        a = k * TAU / 3
        ob = turned(f"Planet{k}", teeth(PLANET, rp, 0.09), zs, lambda z, th: 2.6 + 0 * th, [0, GEAR],
                    n=720, sharp=25, twist=swing(-rp))
        ob.location = ((rs + rp) * math.cos(a) * MM, (rs + rp) * math.sin(a) * MM, 0)
        ob.rotation_euler.z = a
        out.append((ob, "planet"))
    return out


def screw(length=14):
    """M5 cap screw."""
    head = turned("Head", lambda z, th: np.full_like(th, 4.25 - max(0, z - 4.5) - max(0, .4 - z)), [0, .4, 4.5, 5],
                  lambda z, th: 2.3 / np.cos(np.mod(th, TAU / 6) - TAU / 12), [0, 2.6], n=96)
    shaft = turned("Shaft", lambda z, th: 2.3 + 0.2 * saw(z / 0.8 - th / TAU), 5 + np.arange(0, length, 0.1), n=48,
                   sharp=80)
    me = shaft.data
    with bpy.context.temp_override(active_object=head, selected_editable_objects=[head, shaft]):
        bpy.ops.object.join()
    bpy.data.meshes.remove(me)
    head.name = "Screw"
    head.data.transform(Matrix.Translation((0, 0, -0.4 * length * MM)))  # the origin is the simulation's centre of mass
    return head


# ---------------------------------------------------------------- materials, light, camera

LIB = None


def printed(ob, preset, color=None, **settings):
    """Drop the SliceField asset on ob, with its own copy of a filament material."""
    global LIB
    LIB = LIB or library.build_external(os.path.join(OUT, "library"))
    mod, mat = library.apply(ob, LIB, preset)
    mat = mat.copy()
    library.set_input(mod, "Material", mat)
    look = library.look_of(mat).inputs
    if color:
        look["Color"].default_value = srgb(color)
    for label, value in settings.items():
        look[label.replace("_", " ")].default_value = value
    ob["filament"] = mat
    return ob


def material(name, color, roughness=0.5, metallic=0.0, emission=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"].inputs
    b["Base Color"].default_value, b["Roughness"].default_value, b["Metallic"].default_value = color, roughness, metallic
    b["Emission Color"].default_value, b["Emission Strength"].default_value = color, emission
    return m


def prop(folder, names):
    """Objects from a Poly Haven model, with their world transforms, unparented."""
    path = glob.glob(os.path.join(PROPS, folder, "*.blend"))[0]
    with bpy.data.libraries.load(path) as (src, dst):
        dst.objects = [n for n in src.objects if n in names]
    for ob in dst.objects:
        sc.collection.objects.link(ob)
    return {ob.name.split(".")[0]: ob for ob in dst.objects}


def surface(folder, size, location, rotation=(0, 0, 0), repeat=1.0, shift=0.0):
    """A plane with a Poly Haven texture set, repeat times over its width."""
    path = glob.glob(os.path.join(PROPS, folder, "*.blend"))[0]
    with bpy.data.libraries.load(path) as (src, dst):
        dst.materials = [n for n in src.materials if n == folder]
    bpy.ops.mesh.primitive_plane_add(size=size, location=location, rotation=rotation)
    ob = bpy.context.object
    for uv in ob.data.uv_layers[0].data:
        uv.uv = uv.uv * repeat + Vector((shift, shift))
    dst.materials[0].displacement_method = "BUMP"  # true displacement lifts the plane over the parts
    ob.data.materials.append(dst.materials[0])
    return ob


def aim(ob, target):
    ob.rotation_euler = (Vector(target) - ob.location).to_track_quat("-Z", "Y").to_euler()


def area(loc, target, energy, sx, sy, color=(1, 1, 1)):
    ld = bpy.data.lights.new("Area", "AREA")
    ld.energy, ld.size, ld.size_y, ld.shape, ld.color = energy, sx * MM, sy * MM, "RECTANGLE", color
    lo = bpy.data.objects.new("Area", ld)
    sc.collection.objects.link(lo)
    lo.location = Vector(loc) * MM
    aim(lo, Vector(target) * MM)
    return lo


def camera(loc, target, lens, fstop=None):
    cd = bpy.data.cameras.new("Cam")
    cd.lens, cd.clip_start = lens, 0.001
    sc.camera = cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = Vector(loc) * MM
    aim(cam, Vector(target) * MM)
    if fstop:
        cd.dof.use_dof, cd.dof.aperture_fstop = True, fstop
        cd.dof.focus_distance = (Vector(target) - Vector(loc)).length * MM


def world(strength, turn=0.0):
    w = sc.world = bpy.data.worlds.new("World")
    w.use_nodes = True
    nt = w.node_tree
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(glob.glob(os.path.join(PROPS, "poly_haven_studio", "*.exr"))[0], check_existing=True)
    mp, tc = nt.nodes.new("ShaderNodeMapping"), nt.nodes.new("ShaderNodeTexCoord")
    mp.inputs["Rotation"].default_value[2] = math.radians(turn)
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], nt.nodes["Background"].inputs["Color"])
    nt.nodes["Background"].inputs["Strength"].default_value = strength


def put(ob, x, y, z=0.0, rz=0.0, rx=0.0, ry=0.0):
    ob.location = (x * MM, y * MM, z * MM)
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = Euler([math.radians(v) for v in (rx, ry, rz)])
    return ob


def rest(ob, x, y, rz=0.0, rx=0.0, ry=0.0, scale=1.0, z=0.0):
    """put(), then lower the object until it touches height z."""
    ob.scale = (scale,) * 3
    put(ob, x, y, 0, rz, rx, ry)
    bpy.context.view_layer.update()
    ob.location.z = z * MM - min((ob.matrix_world @ v.co).z for v in ob.data.vertices)
    return ob


def empty():
    for coll in (bpy.data.objects, bpy.data.worlds, bpy.data.lights, bpy.data.cameras):
        for x in list(coll):
            coll.remove(x)


def render(name, aspect, res=RES, exposure=0.0):
    sc.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    sc.cycles.device = "CPU"
    for backend in () if "--cpu" in argv else ("OPTIX", "CUDA"):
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
    print("RENDER", name, sc.cycles.device, flush=True)
    sc.render.threads_mode = "FIXED"
    sc.render.threads = int(os.environ.get("SF_THREADS", 2))
    sc.cycles.samples, sc.cycles.use_denoising = SAMPLES, False
    sc.cycles.max_bounces, sc.cycles.transmission_bounces = 12, 12
    sc.cycles.sample_clamp_indirect = 4
    sc.cycles.caustics_refractive = sc.cycles.caustics_reflective = False
    sc.render.resolution_x, sc.render.resolution_y = res, round(res * aspect)
    sc.view_settings.view_transform, sc.view_settings.look = "AgX", "AgX - Medium High Contrast"
    sc.view_settings.exposure = exposure
    sc.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)


# ---------------------------------------------------------------- scenes

def spill(count, floor, steel):
    """Screws dropped into a bowl. The simulation runs 50 times larger: Bullet is not made for
    parts of a few millimetres."""
    big, rnd = 50, random.Random(4)
    hold = floor.copy()
    hold.data = floor.data.copy()
    hold.modifiers.clear()
    sc.collection.objects.link(hold)
    hold.scale = (big,) * 3
    hold.location = floor.location * big
    first = screw()
    first.data.materials.clear()
    first.data.materials.append(steel)
    screws = [first] + [first.copy() for _ in range(count - 1)]
    for s in screws[1:]:
        sc.collection.objects.link(s)
    for i, s in enumerate(screws):
        s.scale = (big,) * 3
        s.location = hold.location + Vector((rnd.uniform(-7, 7), rnd.uniform(-7, 7), 10 + 6 * i)) * MM * big
        s.rotation_euler = (TAU / 4 + rnd.uniform(-0.5, 0.5), 0, rnd.uniform(0, TAU))
    for ob, kind, shape in [(hold, "PASSIVE", "MESH")] + [(s, "ACTIVE", "CONVEX_HULL") for s in screws]:
        with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
            bpy.ops.rigidbody.object_add(type=kind)
        ob.rigid_body.collision_shape, ob.rigid_body.mesh_source = shape, "FINAL"
        ob.modifiers.new("Coarse", "DECIMATE").ratio = 0.04  # Bullet slows down on the fine mesh
        ob.rigid_body.use_margin, ob.rigid_body.collision_margin = True, 0.004
        ob.rigid_body.friction, ob.rigid_body.restitution = 0.6, 0.0
    sc.rigidbody_world.point_cache.frame_end = 250
    for f in range(1, 251):
        sc.frame_set(f)
    deps = bpy.context.evaluated_depsgraph_get()
    done = [s.evaluated_get(deps).matrix_world.copy() for s in screws]
    bpy.ops.rigidbody.world_remove()
    bpy.data.objects.remove(hold)
    for s, m in zip(screws, done):
        s.modifiers.clear()
        s.matrix_world = Matrix.LocRotScale(m.translation / big, m.to_quaternion(), None)
        if s.location.z < 0:  # it bounced out
            bpy.data.objects.remove(s)
    sc.frame_set(1)


def gears(x, y, rz=0.0, layer=0.2):
    root = bpy.data.objects.new("Gears", None)
    sc.collection.objects.link(root)
    look = {"ring": ("PETG", "#c8102e"), "planet": ("Matte PLA", "#e9e6dc"), "sun": ("PLA", "#1f5fe0")}
    for ob, role in gear_set():
        printed(ob, *look[role], **{"Layer_Height_(mm)": layer})
        ob.parent = root
    put(root, x, y, 0, rz)


def bench():
    """Daylight on a workbench."""
    empty()
    h = {"Layer_Height_(mm)": 0.28}
    surface("oak_veneer_01", 1.2, (0, 0, 0), (0, 0, math.radians(90)), repeat=1.5)
    surface("plastered_wall_04", 1.6, (0, 0.24, 0), (math.radians(90), 0, 0), repeat=0.8)
    pot = put(printed(planter(), "PLA", "#1f5fe0", **h), -50, 28)
    plant = prop("potted_plant_04", ("potted_plant_04_plant", "potted_plant_04_ground"))
    for ob in plant.values():
        ob.scale = (0.31,) * 3
        ob.location = pot.location + Vector((0, 0, -2 * MM))
    gears(16, -26, 12, 0.28)
    dish = put(printed(bowl(), "Wood Fill", **h), 58, 26, 0, 40)
    bpy.context.view_layer.update()
    spill(22, dish, material("Steel", (0.42, 0.42, 0.43, 1), 0.28, 1.0))
    put(printed(bracket(), "Carbon Fibre", **h), -80, -66, 0, 8)
    tool = prop("screwdriver", ("screwdriver",))["screwdriver"]
    rest(tool, -6, 66, rx=90, rz=74)
    grip = prop("pliers", ("pliers_a", "pliers_b", "pliers_pin"))
    for ob in grip.values():
        put(ob, 10, 108, 9, 100, 90)
    world(0.35, 200)
    area((-320, -60, 330), (0, 10, 0), 9, 260, 200, (1.0, 0.96, 0.9))
    area((340, 60, 190), (0, 0, 20), 2.2, 200, 200, (0.8, 0.9, 1.0))
    camera((22, -385, 222), (-2, 14, 24), 77, fstop=18)
    render("bench", 0.62, exposure=-0.35)


def evening():
    """A lit lampshade, rooks and a wheel on a stack of books."""
    empty()
    h = {"Layer_Height_(mm)": 0.28}
    surface("oak_veneer_01", 1.2, (0, 0, 0), repeat=1.5)
    surface("plastered_wall_04", 1.6, (0, 0.20, 0), (math.radians(90), 0, 0), repeat=0.8, shift=0.3)
    shade = put(printed(lampshade(), "Translucent PETG", "#ffb05c", Roughness=0.45, **h), -52, 8, 5)
    foot = turned("Foot", lambda z, th: 27 - max(0, z - 4) * 0.5 + 0 * th, [0, 4, 5], n=240)
    put(printed(foot, "Matte PLA", "#e9e6dc", **h), -52, 8)
    bulb = bpy.data.lights.new("Bulb", "POINT")
    bulb.energy, bulb.shadow_soft_size, bulb.color = 0.085, 0.014, (1.0, 0.74, 0.45)
    bulb.cycles.use_multiple_importance_sampling = False  # rays that hit it by chance are speckle
    lo = bpy.data.objects.new("Bulb", bulb)
    sc.collection.objects.link(lo)
    lo.location = shade.location + Vector((0, 0, 0.034))
    # Caustics are off: the shade would keep its light from the table, so it casts no shadow of the bulb
    lo.light_linking.blocker_collection = let = bpy.data.collections.new("Let through")
    let.objects.link(shade)
    let.collection_objects[0].light_linking.link_state = "EXCLUDE"
    put(printed(rook(), "Silk PLA", "#d9a520", **h), 4, -12, 0, 10)
    put(printed(pawn(), "Silk PLA", "#d9a520", **h), 30, 30)
    put(printed(pawn(), "Silk PLA", "#7a3fe0", **h), 36, -30)
    rest(printed(tyre(), "TPU", "#22252a", **h), 78, 2, rx=90, rz=-38)
    hub = printed(wheel(), "PLA", "#e6a817", **h)
    ty = bpy.data.objects["Tyre"]
    bpy.context.view_layer.update()
    hub.matrix_world = ty.matrix_world @ Matrix.Translation((0, 0, 2 * MM))
    world(0.05, 200)
    area((260, -200, 260), (30, 0, 25), 1.3, 160, 160, (0.62, 0.75, 1.0))
    camera((40, -400, 112), (10, 0, 37), 76, fstop=18)
    render("evening", 0.62)


# One part per filament: preset, colour (None: the preset's), builder, turn, camera (from, at), lens
PARTS = {
    "PLA": ("PLA", "#1f5fe0", planter, 0, ((95, -250, 120), (0, 0, 21)), 120),
    "SILK_PLA": ("Silk PLA", "#8a2be2", rook, 12, ((79, -208, 104), (0, 0, 28)), 96),
    "TRANSLUCENT_PETG": ("Translucent PETG", "#14b8b0", lampshade, 0, ((105, -300, 130), (0, 0, 38)), 98),
    "TPU": ("TPU", "#e6a817", tyre, 0, ((95, -250, 120), (0, 0, 25)), 122),
    "CARBON_FIBRE": ("Carbon Fibre", None, bracket, 0, ((95, -250, 120), (3, 0, 25)), 90),
    "WOOD_FILL": ("Wood Fill", None, bowl, 0, ((95, -250, 135), (0, 0, 11)), 112),
}
# Close-ups, as printed: preset, colour, builder, camera (from, at), direction the light rakes from
MACROS = {
    "GEARS": (None, None, None, ((22, -52, 66), (3, -7, 12)), (-1, 0.5, 0.45)),
    "PAWN": ("PLA", "#1f5fe0", pawn, ((24, -54, 76), (1, -5, 38)), (-1, 0.2, 0.6)),
    "ROOK": ("Silk PLA", "#8a2be2", rook, ((24, -60, 72), (1, -8, 48)), (-1, -0.3, 0.6)),
    "TYRE": ("TPU", "#e6a817", tyre, ((18, -86, 62), (3, -23, 17)), (-1, 0.4, 0.5)),
    "BRACKET": ("Carbon Fibre", None, bracket, ((38, -36, 58), (24, 12, 13)), (-1, 0.5, 0.5)),
    "BOWL": ("Wood Fill", None, bowl, ((30, -76, 54), (5, -29, 22)), (-1, -0.2, 0.5)),
}


def sweep():
    """A paper backdrop, curved up behind the part."""
    r = 0.10
    prof = [(-1.2, 0)] + [(0.16 + r * math.sin(a), r - r * math.cos(a)) for a in np.linspace(0, math.pi / 2, 24)]
    verts = [(x / MM, y / MM, z / MM) for y, z in prof + [(0.26, 1.0)] for x in (-1.5, 1.5)]
    ob = to_object("Sweep", verts, [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(prof))], 60)
    ob.data.materials.append(material("Paper", srgb("#b9b4aa"), 0.8))


def own(key):
    """The look group in a user's material: the sun gear as it comes, with a paint band over the
    group's Normal, primer on its Wall mask and its Perimeter mask coloured."""
    empty()
    sweep()
    for ob, role in gear_set():
        if role != "sun":
            bpy.data.objects.remove(ob)
            continue
        mat = printed(ob, "PLA", "#1f5fe0")["filament"]
    nt, look = mat.node_tree, library.look_of(mat)
    link = nt.links.new
    surface_in = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial").inputs["Surface"]
    coat = nt.nodes.new("ShaderNodeBsdfPrincipled")
    link(look.outputs["Normal"], coat.inputs["Normal"])
    if key == "PERIMETER":
        tint = nt.nodes.new("ShaderNodeMix")
        tint.data_type = "RGBA"
        sockets = {i.identifier: i for i in tint.inputs}
        link(look.outputs["Perimeter"], sockets["Factor_Float"])
        link(look.outputs["Base Color"], sockets["A_Color"])
        sockets["B_Color"].default_value = srgb("#f2b41b")
        link(next(o for o in tint.outputs if o.identifier == "Result_Color"), coat.inputs["Base Color"])
        link(look.outputs["Roughness"], coat.inputs["Roughness"])
        link(coat.outputs[0], surface_in)
    elif key != "AS_IS":
        mix = nt.nodes.new("ShaderNodeMixShader")
        link(look.outputs["Shader"], mix.inputs[1])
        link(coat.outputs[0], mix.inputs[2])
        link(mix.outputs[0], surface_in)
        if key == "PRIMER":
            coat.inputs["Base Color"].default_value, coat.inputs["Roughness"].default_value = (0.33, 0.33, 0.32, 1), 0.7
            link(look.outputs["Wall"], mix.inputs["Fac"])
        else:
            coat.inputs["Base Color"].default_value, coat.inputs["Roughness"].default_value = srgb("#f2b41b"), 0.3
            split, band = nt.nodes.new("ShaderNodeSeparateXYZ"), nt.nodes.new("ShaderNodeMath")
            link(nt.nodes.new("ShaderNodeTexCoord").outputs["Object"], split.inputs[0])
            band.operation = "COMPARE"
            band.inputs[1].default_value, band.inputs[2].default_value = 8 * MM, 2.5 * MM
            link(split.outputs["Z"], band.inputs[0])
            link(band.outputs[0], mix.inputs["Fac"])
    world(0.15, 200)
    at = Vector((0, -2, 7))
    area(at + Vector((-1, 0.1, 0.6)).normalized() * 130, at, 0.9, 50, 50, (1.0, 0.95, 0.88))
    area(at + Vector((0.8, -0.7, 0.5)).normalized() * 160, at, 0.45, 90, 90, (0.8, 0.9, 1.0))
    camera((16, -64, 52), at, 85, fstop=40)
    render("own_" + key, 0.75, RES * 5 // 9, exposure=-0.3)


def part(key):
    preset, color, build, rz, view, lens = PARTS[key]
    empty()
    sweep()
    h = {"Layer_Height_(mm)": 0.28}
    ob = printed(build(), preset, color, **h)
    if key == "TPU":
        rest(ob, 0, 0, rx=90, rz=-32)
        hub = printed(wheel(), "Matte PLA", "#3a3d44", **h)
        bpy.context.view_layer.update()
        hub.matrix_world = ob.matrix_world @ Matrix.Translation((0, 0, 2 * MM))
    elif key == "CARBON_FIBRE":
        rest(ob, -22, 0, rx=90, rz=-24)
    else:
        put(ob, 0, 0, 0, rz)
    if key == "TRANSLUCENT_PETG":
        bulb = bpy.data.lights.new("Bulb", "POINT")
        bulb.energy, bulb.shadow_soft_size = 0.2, 0.014
        lo = bpy.data.objects.new("Bulb", bulb)
        sc.collection.objects.link(lo)
        lo.location = (0, 0, 0.034)
    world(0.35, 200)
    area((-240, -120, 260), (0, 0, 20), 4, 140, 180, (1.0, 0.96, 0.9))
    area((220, 120, 150), (0, 0, 25), 2, 60, 220, (0.8, 0.9, 1.0))
    camera(*view, lens)
    render("part_" + key, 0.8, RES * 5 // 9, exposure=-0.4)


def macro(key):
    preset, color, build, view, rake = MACROS[key]
    empty()
    sweep()
    if build:
        printed(build(), preset, color)
    else:
        gears(0, 0, 12)
    world(0.12, 200)
    at = Vector(view[1])
    area(at + Vector(rake).normalized() * 130, at, 0.9, 50, 50, (1.0, 0.95, 0.88))
    area(at + Vector((0.8, -0.5, 0.6)).normalized() * 160, at, 0.35, 90, 90, (0.8, 0.9, 1.0))
    camera(*view, 85, fstop=40)
    render("macro_" + key, 0.75, RES * 5 // 9, exposure=-0.3)


SHOTS = arg("--shots", "bench,evening,parts,macros,own").split(",")
os.makedirs(OUT, exist_ok=True)
for name in SHOTS:
    if name in ("bench", "evening"):
        {"bench": bench, "evening": evening}[name]()
        continue
    for key in {"parts": PARTS, "macros": MACROS, "own": ("AS_IS", "PAINT", "PRIMER", "PERIMETER")}[name]:
        if ONLY is None or key in ONLY:
            {"parts": part, "macros": macro, "own": own}[name](key)
