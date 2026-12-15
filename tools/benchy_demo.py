"""3DBenchy renders: import an STL, set the scene to millimetres, apply the SliceField asset
(built from this checkout) and shoot it with Cycles under HDRI lighting in several filament
and lighting presets.

    tools/check.sh run blender -b --factory-startup --python tools/benchy_demo.py -- \
        --stl 3DBenchy.stl --hdri-dir DIR --shot SHOT [--res 1280] [--samples 128] \
        [--frame N,N] [--out out/benchy_video] [--no-denoise] [--cpu]

SHOT is one of clay, reveal, presets, materials, macro, lighting or all. The README video
(tools/benchy_video.py) uses clay, reveal, materials and macro. Frames go to OUT/frames/SHOT/ and
existing ones are skipped, so an interrupted run resumes. --frame N,N renders only those frames of the
shot (and overwrites them). DIR holds studio.exr, sunrise.exr, city.exr and courtyard.exr
(Blender's bundled studio-light HDRIs in datafiles/studiolights/world, CC0 from Poly Haven). Render time and apply time go to
OUT/timing_SHOT.json.
"""
import json
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix, Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.nodes import FILAMENT_PRESETS, LABELS  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
STL = arg("--stl")
HDRI_DIR = arg("--hdri-dir")
SHOT = arg("--shot", "all")
RES = int(arg("--res", 1280))
SAMPLES = int(arg("--samples", 128))
ONLY = {int(x) for x in arg("--frame").split(",")} if "--frame" in argv else None
OUT = os.path.abspath(arg("--out", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                 "out", "benchy_video")))

# Shot lengths in frames (24 fps).
CLAY_N, REVEAL_N, HOLD, BLEND, MACRO_N, LIGHT_N = 72, 60, 52, 8, 96, 64
# name, filament preset, colour override (linear RGB)
FILAMENTS = [
    ("PLA", "PLA", (0.50, 0.015, 0.012)),
    ("Silk PLA", "Silk PLA", (0.72, 0.36, 0.035)),
    ("Matte PLA", "Matte PLA", (0.62, 0.62, 0.58)),
    ("Translucent PETG", "Translucent PETG", (0.10, 0.42, 0.85)),
    ("Carbon Fibre", "Carbon Fibre", None),
    ("Wood Fill", "Wood Fill", None),
]
# name, hdri, rotation, strength, backdrop (linear). Rotation is degrees, or ("key", d): put the
# brightest spot of the HDRI d degrees round from the camera in the middle of its lighting segment.
LIGHTS = [
    ("Studio softboxes", "studio.exr", 150, 1.0, (0.022, 0.025, 0.03)),
    ("Golden hour", "sunrise.exr", ("key", 103), 1.6, (0.04, 0.026, 0.02)),
    ("Overcast", "city.exr", ("key", -107), 1.0, (0.03, 0.033, 0.038)),
    ("Hard sun", "courtyard.exr", ("key", -117), 1.0, (0.035, 0.03, 0.026)),
]
LIGHT_SHOW = (1, 2, 3)  # the lighting shot's segments; the studio light belongs to presets and macro
TARGET = Vector((0, 0, 22))
DIST = 225.0  # camera distance in mm for the product views
REVEAL_AZ = (70.0, 100.0)  # the clay shot ends at 70
MACRO_AZ, MACRO_EL = 38.0, math.degrees(math.atan(0.3))  # first macro frame
LIGHT_SLOW = 0.25  # orbit speed in the lighting shot, relative to the presets shot
LIGHT_BLEND = 16  # frames of HDRI cross-fade
# The materials shot: the library's filament materials in the modifier's Material field, each as
# the asset ships (PLA in the reveal's red), back to PLA for the macro. MAT_HOLD frames each, a
# MAT_WIPE-frame wipe across the hull between them.
MATERIALS = ["PLA", "Silk PLA", "Matte PLA", "PETG", "Translucent PETG", "TPU", "ABS", "Carbon Fibre",
             "Wood Fill", "PLA"]
MAT_HOLD, MAT_WIPE = 34, 18
LERP_KEYS = ("color", "roughness", "metallic", "subsurface", "transmission", "grain", "grain_size",
             "streak", "mottle", "glint")

sc = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)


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
            for d in gpus:
                d.use = True
            sc.cycles.device = "GPU"
            return backend
    if "--cpu" not in argv:
        sys.exit("No GPU backend found. These renders are GPU work; pass --cpu only for a small "
                 "low-resolution check (--res 640 --samples 16).")
    return "CPU"


def setup_render():
    sc.render.engine = "CYCLES"
    backend = gpu()
    sc.render.threads_mode = "FIXED"
    sc.render.threads = int(os.environ.get("SF_THREADS", 2))
    sc.cycles.samples = SAMPLES
    # 128 samples leave speckle in bounce-lit and transmissive areas; OIDN keeps the layer lines
    sc.cycles.use_denoising = "--no-denoise" not in argv
    sc.cycles.denoiser = "OPENIMAGEDENOISE"
    sc.cycles.denoising_use_gpu = True
    sc.cycles.sample_clamp_indirect = 8.0
    sc.cycles.use_animated_seed = True
    sc.render.resolution_x, sc.render.resolution_y = RES, RES * 9 // 16
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    return backend


def mm_scene():
    """Scene Properties > Units in mm: unit scale 0.001. SliceField itself does not need it."""
    us = sc.unit_settings
    us.system, us.scale_length, us.length_unit = "METRIC", 0.001, "MILLIMETERS"


def import_benchy():
    bpy.ops.wm.stl_import(filepath=STL)  # global scale 1: the STL's mm become Blender units
    obj = bpy.context.selected_objects[0]
    obj.name = "Benchy"
    return obj


def ground(obj):
    """Origin to the bottom centre of the bounding box, at the world origin."""
    bpy.context.view_layer.objects.active = obj
    bb = [Vector(c) for c in obj.bound_box]
    lo, hi = Vector(map(min, zip(*bb))), Vector(map(max, zip(*bb)))
    shift = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    obj.data.transform(Matrix.Translation(-shift))
    obj.location = (0, 0, 0)
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))


def node(nt, kind, **kw):
    n = nt.nodes.new(kind)
    for k, v in kw.items():
        setattr(n, k, v)
    return n


def clay_material():
    m = bpy.data.materials.new("Clay")
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.42, 0.42, 0.44, 1)
    b.inputs["Roughness"].default_value = 0.55
    return m


def add_scene_props():
    """A PEI-style print plate on a floor that fades into the backdrop colour."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, -1.5))
    plate = bpy.context.object
    plate.name = "Plate"
    plate.scale = (110, 110, 3)
    bpy.ops.object.transform_apply(scale=True)
    bev = plate.modifiers.new("Bevel", "BEVEL")
    bev.width, bev.segments = 2.0, 4
    m = bpy.data.materials.new("PEI")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.02, 0.021, 0.023, 1)
    b.inputs["Roughness"].default_value = 0.55
    b.inputs["Specular IOR Level"].default_value = 0.3
    noise = node(nt, "ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 14.0
    noise.inputs["Detail"].default_value = 6.0
    bump = node(nt, "ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.1
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    plate.data.materials.append(m)
    bpy.ops.mesh.primitive_plane_add(size=4000, location=(0, 0, -3))
    floor = bpy.context.object
    floor.name = "Floor"
    fm = bpy.data.materials.new("Floor")
    fm.use_nodes = True
    nt = fm.node_tree
    nt.nodes.clear()
    diff = node(nt, "ShaderNodeBsdfPrincipled")
    diff.inputs["Base Color"].default_value = (0.03, 0.032, 0.036, 1)
    diff.inputs["Roughness"].default_value = 0.7
    emit = node(nt, "ShaderNodeEmission", name="BackdropEmission")
    geo = node(nt, "ShaderNodeNewGeometry")
    length = node(nt, "ShaderNodeVectorMath", operation="LENGTH")
    rng = node(nt, "ShaderNodeMapRange")
    rng.inputs["From Min"].default_value, rng.inputs["From Max"].default_value = 70, 300
    mix = node(nt, "ShaderNodeMixShader")
    out = node(nt, "ShaderNodeOutputMaterial")
    nt.links.new(geo.outputs["Position"], length.inputs[0])
    nt.links.new(length.outputs["Value"], rng.inputs["Value"])
    nt.links.new(rng.outputs["Result"], mix.inputs["Fac"])
    nt.links.new(diff.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    floor.data.materials.append(fm)
    return floor


def build_world():
    w = bpy.data.worlds.new("Studio")
    sc.world = w
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    tc = node(nt, "ShaderNodeTexCoord")
    env_mix = node(nt, "ShaderNodeMixShader", name="EnvMix")  # cross-fade between two HDRIs
    for i, sfx in enumerate(("", "2")):
        mp = node(nt, "ShaderNodeMapping", name="Rotate" + sfx)
        env = node(nt, "ShaderNodeTexEnvironment", name="Env" + sfx)
        bg_env = node(nt, "ShaderNodeBackground", name="EnvBackground" + sfx)
        nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
        nt.links.new(env.outputs["Color"], bg_env.inputs["Color"])
        nt.links.new(bg_env.outputs["Background"], env_mix.inputs[1 + i])
    bg_cam = node(nt, "ShaderNodeBackground", name="CamBackground")
    lp = node(nt, "ShaderNodeLightPath")
    mix = node(nt, "ShaderNodeMixShader")
    out = node(nt, "ShaderNodeOutputWorld")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(env_mix.outputs["Shader"], mix.inputs[1])
    nt.links.new(bg_cam.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return nt


WORLD = None
FLOOR = None
OBJ = None
MAT = None  # the SliceField material the modifier assigns
MOD = None  # the SliceField modifier
LIB = None  # the built SliceField.blend
images = {}
light_rot = {}


def key_rotation(img, world_az):
    """Mapping rotation (deg) that puts the brightest spot of the HDRI at world azimuth world_az."""
    w, h = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[..., :3].mean(-1)
    px = px[: h // 8 * 8, : w // 8 * 8].reshape(h // 8, 8, w // 8, 8).mean((1, 3))
    v, u = np.unravel_index(px.argmax(), px.shape)
    alpha = ((u + 0.5) / px.shape[1] - 0.5) * 360.0  # equirect u = atan2(y, -x) / 2pi + 0.5
    return (180.0 - alpha) - world_az


def set_light(k, k2=None, t=0.0):
    """LIGHTS[k], cross-faded towards LIGHTS[k2] by t."""
    k2 = k if k2 is None else k2
    for sfx, idx in (("", k), ("2", k2)):
        _, fn, rot, strength, _ = LIGHTS[idx]
        if fn not in images:
            images[fn] = bpy.data.images.load(os.path.join(HDRI_DIR, fn))
        if idx not in light_rot:
            # camera azimuth a is world azimuth a - 90
            light_rot[idx] = rot if not isinstance(rot, tuple) else key_rotation(
                images[fn], ORBIT[PRESET_N + LIGHT_N * LIGHT_SHOW.index(idx) + LIGHT_N // 2][0] - 90 + rot[1])
        WORLD.nodes["Env" + sfx].image = images[fn]
        WORLD.nodes["Rotate" + sfx].inputs["Rotation"].default_value[2] = math.radians(light_rot[idx])
        WORLD.nodes["EnvBackground" + sfx].inputs["Strength"].default_value = strength
    WORLD.nodes["EnvMix"].inputs["Fac"].default_value = t
    back = (*(a + (b - a) * t for a, b in zip(LIGHTS[k][4], LIGHTS[k2][4])), 1)
    WORLD.nodes["CamBackground"].inputs["Color"].default_value = back
    FLOOR.data.materials[0].node_tree.nodes["BackdropEmission"].inputs["Color"].default_value = back


def set_camera(az, el, dist, target=TARGET, lens=70.0):
    cam = sc.camera
    cam.data.lens = lens
    d = Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)),
                -math.cos(math.radians(az)) * math.cos(math.radians(el)),
                math.sin(math.radians(el))))
    cam.location = target + d * dist
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()


def settings_values(preset, color):
    vals = dict(FILAMENT_PRESETS[preset])
    if color is not None:
        vals["color"] = (*color, 1.0)
    return vals


def apply_values(vals):
    look = library.look_of(MAT)
    for k, v in vals.items():
        look.inputs[LABELS[k]].default_value = v


def lerp_values(a, b, t):
    out = {}
    for k in LERP_KEYS:
        va, vb = a[k], b[k]
        out[k] = (tuple(x + (y - x) * t for x, y in zip(va, vb)) if hasattr(va, "__len__")
                  else va + (vb - va) * t)
    return out


def ease(t):
    return t * t * (3 - 2 * t)


PRESET_N = len(FILAMENTS) * (HOLD + BLEND)


def orbit():
    """Camera (azimuth, elevation) for every frame of the presets shot and then the lighting shot:
    one move from the last reveal frame to the first macro frame, so neither cut jumps. It starts
    and ends at rest and slows down for the lighting shot so the light changes read."""
    p, ramp = PRESET_N, 24
    n = p + LIGHT_N * len(LIGHT_SHOW)
    steps = [ease(min(1, (f + 1) / ramp)) * ease(min(1, (n - 1 - f) / ramp))
             * (1 + (LIGHT_SLOW - 1) * ease(min(1, max(0, f - p + 1) / ramp))) for f in range(n - 1)]
    cum = np.concatenate([[0.0], np.cumsum(steps)])
    az = REVEAL_AZ[1] + (MACRO_AZ + 360 - REVEAL_AZ[1]) * cum / cum[-1]
    el = [17.0 if f < p else 17.0 + (MACRO_EL - 17.0) * ease((f - p) / (n - 1 - p)) for f in range(n)]
    return list(zip(az.tolist(), el))


ORBIT = orbit()
MATERIALS_N = len(MATERIALS) * MAT_HOLD + (len(MATERIALS) - 1) * MAT_WIPE


def materials_orbit():
    """Camera azimuth for the materials shot: from the last reveal frame once round to the first
    macro frame, starting and ending at rest."""
    n, ramp = MATERIALS_N, 24
    steps = [ease(min(1, (f + 1) / ramp)) * ease(min(1, (n - 1 - f) / ramp)) for f in range(n - 1)]
    cum = np.concatenate([[0.0], np.cumsum(steps)])
    return (REVEAL_AZ[1] + (MACRO_AZ + 360 - REVEAL_AZ[1]) * cum / cum[-1]).tolist()


def materials_schedule():
    """(material, next material, wipe progress 0..1) for every frame of the materials shot."""
    out = []
    for k, name in enumerate(MATERIALS):
        out += [(name, name, 0.0)] * MAT_HOLD
        if k + 1 < len(MATERIALS):
            out += [(name, MATERIALS[k + 1], ease((j + 1) / (MAT_WIPE + 1))) for j in range(MAT_WIPE)]
    return out


def wipe_material(a, b):
    """Material a on the right of a vertical plane, b on its left, a thin light line on the plane.
    Returns the material and its plane normal and offset value nodes."""
    m = bpy.data.materials.new(f"Wipe {a.name} > {b.name}")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    groups = []
    for src in (a, b):
        look = library.look_of(src)
        g = node(nt, "ShaderNodeGroup")
        g.node_tree = look.node_tree
        for i, s in enumerate(look.inputs):
            if hasattr(s, "default_value"):
                g.inputs[i].default_value = s.default_value
        groups.append(g)
    geo = node(nt, "ShaderNodeNewGeometry")
    axis = node(nt, "ShaderNodeCombineXYZ", name="Axis")
    cut = node(nt, "ShaderNodeValue", name="Cut")
    dot = node(nt, "ShaderNodeVectorMath", operation="DOT_PRODUCT")
    side = node(nt, "ShaderNodeMath", operation="LESS_THAN")
    delta = node(nt, "ShaderNodeMath", operation="SUBTRACT")
    absd = node(nt, "ShaderNodeMath", operation="ABSOLUTE")
    band = node(nt, "ShaderNodeMath", operation="LESS_THAN")
    band.inputs[1].default_value = 0.12  # mm, half the line width
    line = node(nt, "ShaderNodeEmission")
    line.inputs["Color"].default_value = (0.85, 0.92, 1.0, 1)
    line.inputs["Strength"].default_value = 4.0
    m1 = node(nt, "ShaderNodeMixShader")
    m2 = node(nt, "ShaderNodeMixShader")
    out = node(nt, "ShaderNodeOutputMaterial")
    nt.links.new(geo.outputs["Position"], dot.inputs[0])
    nt.links.new(axis.outputs[0], dot.inputs[1])
    nt.links.new(dot.outputs["Value"], side.inputs[0])
    nt.links.new(cut.outputs[0], side.inputs[1])
    nt.links.new(dot.outputs["Value"], delta.inputs[0])
    nt.links.new(cut.outputs[0], delta.inputs[1])
    nt.links.new(delta.outputs[0], absd.inputs[0])
    nt.links.new(absd.outputs[0], band.inputs[0])
    nt.links.new(side.outputs[0], m1.inputs["Fac"])
    nt.links.new(groups[0].outputs["Shader"], m1.inputs[1])
    nt.links.new(groups[1].outputs["Shader"], m1.inputs[2])
    nt.links.new(band.outputs[0], m2.inputs["Fac"])
    nt.links.new(m1.outputs[0], m2.inputs[1])
    nt.links.new(line.outputs[0], m2.inputs[2])
    nt.links.new(m2.outputs[0], out.inputs["Surface"])
    return m, axis, cut


def reveal_material(obj):
    """Wrap the SliceField material: printed below a rising cut height, clay above, a hot line on
    the cut (the nozzle). Returns the cut-height node."""
    nt = MAT.node_tree
    out = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial")
    sliced = out.inputs["Surface"].links[0].from_node
    clay = node(nt, "ShaderNodeBsdfPrincipled")
    clay.inputs["Base Color"].default_value = (0.42, 0.42, 0.44, 1)
    clay.inputs["Roughness"].default_value = 0.55
    hot = node(nt, "ShaderNodeEmission")
    hot.inputs["Color"].default_value = (1.0, 0.32, 0.04, 1)
    hot.inputs["Strength"].default_value = 12.0
    geo = node(nt, "ShaderNodeNewGeometry")
    sep = node(nt, "ShaderNodeSeparateXYZ")
    cut = node(nt, "ShaderNodeValue", name="Cut")
    above = node(nt, "ShaderNodeMath", operation="GREATER_THAN")
    delta = node(nt, "ShaderNodeMath", operation="SUBTRACT")
    absd = node(nt, "ShaderNodeMath", operation="ABSOLUTE")
    band = node(nt, "ShaderNodeMath", operation="LESS_THAN")
    band.inputs[1].default_value = 0.35
    m1 = node(nt, "ShaderNodeMixShader")
    m2 = node(nt, "ShaderNodeMixShader")
    nt.links.new(geo.outputs["Position"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], above.inputs[0])
    nt.links.new(cut.outputs[0], above.inputs[1])
    nt.links.new(sep.outputs["Z"], delta.inputs[0])
    nt.links.new(cut.outputs[0], delta.inputs[1])
    nt.links.new(delta.outputs[0], absd.inputs[0])
    nt.links.new(absd.outputs[0], band.inputs[0])
    nt.links.new(above.outputs[0], m1.inputs["Fac"])
    nt.links.new(sliced.outputs[0], m1.inputs[1])
    nt.links.new(clay.outputs["BSDF"], m1.inputs[2])
    nt.links.new(band.outputs[0], m2.inputs["Fac"])
    nt.links.new(m1.outputs[0], m2.inputs[1])
    nt.links.new(hot.outputs[0], m2.inputs[2])
    nt.links.new(m2.outputs[0], out.inputs["Surface"])
    return cut


def render(shot, i, n, timing):
    d = os.path.join(OUT, "frames", shot)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{i:04d}.png")
    if ONLY is not None and i not in ONLY or ONLY is None and os.path.exists(path):
        return
    sc.render.filepath = path
    t = time.time()
    bpy.ops.render.render(write_still=True)
    timing.setdefault(shot, []).append(round(time.time() - t, 2))
    print(f"FRAME {shot} {i + 1}/{n} {timing[shot][-1]} s", flush=True)


def shoot_clay(timing):
    set_light(0)
    for i in range(CLAY_N):
        set_camera(25 + 45 * ease(i / (CLAY_N - 1)), 17, DIST)
        render("clay", i, CLAY_N, timing)


def shoot_reveal(timing, cut):
    set_light(0)
    apply_values(settings_values("PLA", FILAMENTS[0][2]))
    for i in range(REVEAL_N):
        t = i / (REVEAL_N - 1)
        cut.outputs[0].default_value = -1.0 + 50.0 * ease(min(1.0, t * 1.1))
        set_camera(REVEAL_AZ[0] + (REVEAL_AZ[1] - REVEAL_AZ[0]) * ease(t), 17, DIST)
        render("reveal", i, REVEAL_N, timing)


def shoot_presets(timing):
    set_light(0)
    vals = [settings_values(p, c) for _, p, c in FILAMENTS]
    seg = HOLD + BLEND
    total = PRESET_N
    for i in range(total):
        k, j = divmod(i, seg)
        a = vals[k]
        if j >= HOLD and k + 1 < len(vals):
            cur = lerp_values(a, vals[k + 1], ease((j - HOLD + 1) / BLEND))
        else:
            cur = a
        apply_values(cur)
        set_camera(*ORBIT[i], DIST)
        render("presets", i, total, timing)


def shoot_materials(timing):
    """Swap the material in the modifier's Material field, as a user picks another asset; the
    wipe frames assign a material that shows the old and the new one either side of a plane."""
    set_light(0)
    apply_values(settings_values("PLA", FILAMENTS[0][2]))
    mats = {"PLA": MAT}
    for name in MATERIALS:
        if name not in mats:
            mats[name] = library.load(LIB, (), (library.material_name(name),))[1][0]
    co = np.empty(len(OBJ.data.vertices) * 3, dtype=np.float32)
    OBJ.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)  # world = local: ground() leaves the object at the origin, unrotated
    sched, az = materials_schedule(), materials_orbit()
    with open(os.path.join(OUT, "materials.json"), "w") as f:
        json.dump(sched, f)
    wipes = {}
    for i, (a, b, t) in enumerate(sched):
        set_camera(az[i], 17 + (MACRO_EL - 17) * i / (MATERIALS_N - 1), DIST)
        if a == b:
            library.set_input(MOD, "Material", mats[a])
        else:
            if (a, b) not in wipes:
                wipes[(a, b)] = wipe_material(mats[a], mats[b])
            m, axis, cut = wipes[(a, b)]
            right = (math.cos(math.radians(az[i])), math.sin(math.radians(az[i])), 0.0)
            axis.inputs[0].default_value, axis.inputs[1].default_value = right[:2]
            proj = co @ np.array(right, dtype=np.float32)
            cut.outputs[0].default_value = float(proj.min() - 1 + (proj.max() - proj.min() + 2) * t)
            library.set_input(MOD, "Material", m)
        OBJ.update_tag()
        render("materials", i, MATERIALS_N, timing)


def shoot_macro(timing):
    set_light(0)
    apply_values(settings_values("PLA", FILAMENTS[0][2]))
    cam = sc.camera
    cam.data.dof.use_dof = True
    cam.data.dof.aperture_fstop = 16.0
    az = math.radians(MACRO_AZ)
    start = TARGET + Vector((math.sin(az), -math.cos(az), 0.3)).normalized() * DIST
    # push in on the cabin's front corner: roof top infill and perimeter, wall layers, the
    # bridge over the window arch, the bow deck rim and the roof-corner seam in one frame
    aim, el = Vector((9, -3, 34)), math.radians(38)
    end = aim + Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el))) * 75.0
    for i in range(MACRO_N):
        t = ease(i / (MACRO_N - 1))
        cam.location = start.lerp(end, t)
        look = TARGET.lerp(aim, t)
        cam.rotation_euler = (look - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = 70.0
        cam.data.dof.focus_distance = (look - cam.location).length
        render("macro", i, MACRO_N, timing)
    cam.data.dof.use_dof = False


def shoot_lighting(timing):
    """Picks up from the last presets frame (Wood Fill, studio light) and blends back to PLA while
    the studio light fades into the first HDRI, then cross-fades from each HDRI to the next in the
    last LIGHT_BLEND frames of its segment, ending on the studio light of the macro shot."""
    wood, pla = settings_values(*FILAMENTS[-1][1:]), settings_values(*FILAMENTS[0][1:])
    apply_values(pla)
    total = LIGHT_N * len(LIGHT_SHOW)
    for i in range(total):
        s, j = divmod(i, LIGHT_N)
        k = LIGHT_SHOW[s]
        if s == 0 and j < LIGHT_BLEND:
            set_light(0, k, ease((j + 1) / LIGHT_BLEND))
        elif j >= LIGHT_N - LIGHT_BLEND:
            nxt = LIGHT_SHOW[s + 1] if s + 1 < len(LIGHT_SHOW) else 0
            set_light(k, nxt, ease((j - (LIGHT_N - LIGHT_BLEND) + 1) / LIGHT_BLEND))
        else:
            set_light(k)
        apply_values(lerp_values(wood, pla, ease(min(1.0, (i + 1) / BLEND))))
        set_camera(*ORBIT[PRESET_N + i], DIST)
        render("lighting", i, total, timing)


def main():
    global WORLD, FLOOR, OBJ
    backend = setup_render()
    mm_scene()
    OBJ = import_benchy()
    dims = tuple(round(x, 2) for x in OBJ.dimensions)
    ground(OBJ)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    cam.data.clip_start, cam.data.clip_end = 1.0, 3000.0
    sc.camera = cam
    WORLD = build_world()
    FLOOR = add_scene_props()
    timing = {"backend": backend, "dimensions_mm": dims}
    if SHOT in ("clay", "all"):
        OBJ.data.materials.append(clay_material())
        shoot_clay(timing)
        OBJ.data.materials.clear()
    if SHOT == "clay":
        return finish(timing)
    t = time.time()
    global MAT, MOD, LIB
    LIB = library.build_external(os.path.join(OUT, "library"))
    MOD, MAT = library.apply(OBJ, LIB)
    bpy.context.view_layer.update()  # scene units: 1 unit = 1 mm after mm_scene()
    timing["apply_seconds"] = round(time.time() - t, 2)
    if SHOT in ("reveal", "all"):
        cut = reveal_material(OBJ)
        shoot_reveal(timing, cut)
        cut.outputs[0].default_value = 1000.0  # all sliced, no hot line, for the later shots
    for name, fn in (("presets", shoot_presets), ("materials", shoot_materials), ("macro", shoot_macro),
                     ("lighting", shoot_lighting)):
        if SHOT in (name, "all"):
            fn(timing)
    finish(timing)


def finish(timing):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"timing_{SHOT}.json"), "w") as f:
        json.dump(timing, f, indent=1)


main()
