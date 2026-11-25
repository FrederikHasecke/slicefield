"""Renders for the Benchy tutorial video: import an STL, set the scene to millimetres, slice,
and shoot it with Cycles under HDRI lighting in several filament and lighting presets.

    tools/check.sh run blender -b --factory-startup --python tools/benchy_demo.py -- \
        --stl 3DBenchy.stl --hdri-dir DIR --shot SHOT [--res 1280] [--samples 128] \
        [--frame N,N] [--out out/benchy_video] [--denoise] [--cpu]

SHOT is one of clay, reveal, presets, macro, lighting or all. Frames go to OUT/frames/SHOT/ and
existing ones are skipped, so an interrupted run resumes. --frame N,N renders only those frames of the
shot (and overwrites them). DIR holds studio.exr, sunset.exr and city.exr (CC0, polyhaven.com). tools/benchy_video.py
turns the frames into the video. Render time and slice time go to OUT/timing_SHOT.json.
"""
import json
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slicefield as sf  # noqa: E402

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
CLAY_N, REVEAL_N, HOLD, BLEND, MACRO_N, LIGHT_N = 72, 60, 52, 8, 96, 48
# name, filament preset, colour override (linear RGB)
FILAMENTS = [
    ("PLA", "PLA", (0.50, 0.015, 0.012)),
    ("Silk PLA", "SILK_PLA", (0.72, 0.36, 0.035)),
    ("Matte PLA", "MATTE_PLA", (0.62, 0.62, 0.58)),
    ("Translucent PETG", "TRANSLUCENT_PETG", (0.10, 0.42, 0.85)),
    ("Carbon Fibre", "CARBON_FIBRE", None),
    ("Wood Fill", "WOOD_FILL", None),
]
# name, hdri, rotation, strength, backdrop (linear). Rotation is degrees, or ("key", d): put the
# brightest spot of the HDRI d degrees round from the first camera position.
LIGHTS = [
    ("Studio softboxes", "studio.exr", 150, 1.0, (0.022, 0.025, 0.03)),
    ("Golden hour", "sunrise.exr", ("key", 140), 1.6, (0.04, 0.026, 0.02)),
    ("Overcast", "city.exr", ("key", -60), 1.0, (0.03, 0.033, 0.038)),
    ("Hard sun", "courtyard.exr", ("key", -60), 1.0, (0.035, 0.03, 0.026)),
]
TARGET = Vector((0, 0, 22))
CAM_AZ_DEG = -52.0  # world azimuth of the first product view (camera az 38)
DIST = 225.0  # camera distance in mm for the product views
LERP_KEYS = ("color", "roughness", "subsurface", "transmission", "grain", "grain_size", "streak",
             "mottle", "glint")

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
    sc.cycles.use_denoising = "--denoise" in argv  # off: it can soften the layer lines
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
    """What the user does in Scene Properties > Units: unit scale 0.001, length in mm."""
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
    mp = node(nt, "ShaderNodeMapping", name="Rotate")
    env = node(nt, "ShaderNodeTexEnvironment", name="Env")
    bg_env = node(nt, "ShaderNodeBackground", name="EnvBackground")
    bg_cam = node(nt, "ShaderNodeBackground", name="CamBackground")
    lp = node(nt, "ShaderNodeLightPath")
    mix = node(nt, "ShaderNodeMixShader")
    out = node(nt, "ShaderNodeOutputWorld")
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg_env.inputs["Color"])
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(bg_env.outputs["Background"], mix.inputs[1])
    nt.links.new(bg_cam.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return nt


WORLD = None
FLOOR = None
OBJ = None
images = {}


def key_rotation(img, world_az):
    """Mapping rotation (deg) that puts the brightest spot of the HDRI at world azimuth world_az."""
    w, h = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[..., :3].mean(-1)
    px = px[: h // 8 * 8, : w // 8 * 8].reshape(h // 8, 8, w // 8, 8).mean((1, 3))
    v, u = np.unravel_index(px.argmax(), px.shape)
    alpha = ((u + 0.5) / px.shape[1] - 0.5) * 360.0  # equirect u = atan2(y, -x) / 2pi + 0.5
    return (180.0 - alpha) - world_az


def set_light(name, rot_offset=0.0):
    _, fn, rot, strength, back = next(l for l in LIGHTS if l[0] == name)
    if fn not in images:
        images[fn] = bpy.data.images.load(os.path.join(HDRI_DIR, fn))
    WORLD.nodes["Env"].image = images[fn]
    if isinstance(rot, tuple):
        rot = key_rotation(images[fn], CAM_AZ_DEG + rot[1])
    WORLD.nodes["Rotate"].inputs["Rotation"].default_value[2] = math.radians(rot + rot_offset)
    WORLD.nodes["EnvBackground"].inputs["Strength"].default_value = strength
    cam = WORLD.nodes["CamBackground"]
    cam.inputs["Color"].default_value = (*back, 1)
    FLOOR.data.materials[0].node_tree.nodes["BackdropEmission"].inputs["Color"].default_value = (*back, 1)


def set_camera(az, el, dist, target=TARGET, lens=70.0):
    cam = sc.camera
    cam.data.lens = lens
    d = Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)),
                -math.cos(math.radians(az)) * math.cos(math.radians(el)),
                math.sin(math.radians(el))))
    cam.location = target + d * dist
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()


def settings_values(preset, color):
    vals = dict(sf.FILAMENT_PRESETS[preset])
    if color is not None:
        vals["color"] = (*color, 1.0)
    return vals


def apply_values(vals):
    ng = sf.settings_group()
    for k, v in vals.items():
        sf.setting_socket(ng, k).default_value = v


def lerp_values(a, b, t):
    out = {}
    for k in LERP_KEYS:
        va, vb = a[k], b[k]
        out[k] = (tuple(x + (y - x) * t for x, y in zip(va, vb)) if hasattr(va, "__len__")
                  else va + (vb - va) * t)
    return out


def ease(t):
    return t * t * (3 - 2 * t)


def reveal_material(obj):
    """Wrap the sliced material: sliced below a rising cut height, clay above, a hot line on
    the cut (the nozzle). Returns the cut-height node."""
    nt = obj.active_material.node_tree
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
    set_light(LIGHTS[0][0])
    for i in range(CLAY_N):
        set_camera(25 + 45 * ease(i / (CLAY_N - 1)), 17, DIST)
        render("clay", i, CLAY_N, timing)


def shoot_reveal(timing, cut):
    set_light(LIGHTS[0][0])
    apply_values(settings_values("PLA", FILAMENTS[0][2]))
    for i in range(REVEAL_N):
        t = i / (REVEAL_N - 1)
        cut.outputs[0].default_value = -1.0 + 50.0 * ease(min(1.0, t * 1.1))
        set_camera(70 + 30 * ease(t), 17, DIST)
        render("reveal", i, REVEAL_N, timing)


def shoot_presets(timing):
    set_light(LIGHTS[0][0])
    vals = [settings_values(p, c) for _, p, c in FILAMENTS]
    seg = HOLD + BLEND
    total = seg * len(FILAMENTS)
    for i in range(total):
        k, j = divmod(i, seg)
        a = vals[k]
        if j >= HOLD and k + 1 < len(vals):
            cur = lerp_values(a, vals[k + 1], ease((j - HOLD + 1) / BLEND))
        else:
            cur = a
        apply_values(cur)
        set_camera(30 + 330 * i / total, 17, DIST)
        render("presets", i, total, timing)


def shoot_macro(timing):
    set_light(LIGHTS[0][0])
    apply_values(settings_values("PLA", FILAMENTS[0][2]))
    cam = sc.camera
    cam.data.dof.use_dof = True
    cam.data.dof.aperture_fstop = 16.0
    az = math.radians(38)
    start = TARGET + Vector((math.sin(az), -math.cos(az), 0.3)).normalized() * DIST
    end = Vector((-1, -26, 11))  # to the starboard hull
    focus = Vector((-1, -15.5, 10))
    aim = Vector((-1, -15.5, 10))
    for i in range(MACRO_N):
        t = ease(i / (MACRO_N - 1))
        cam.location = start.lerp(end, t)
        cam.rotation_euler = (aim.lerp(TARGET, 1 - t) - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = 70.0
        cam.data.dof.focus_distance = (focus - cam.location).length
        render("macro", i, MACRO_N, timing)
    cam.data.dof.use_dof = False


def shoot_lighting(timing):
    apply_values(settings_values("PLA", FILAMENTS[0][2]))
    total = LIGHT_N * len(LIGHTS)
    for i in range(total):
        k, j = divmod(i, LIGHT_N)
        set_light(LIGHTS[k][0])
        set_camera(60 + 40 * i / total, 17, DIST)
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
    info = sf.apply_to(OBJ)  # scene units: 1 unit = 1 mm after mm_scene()
    timing["slice_seconds"] = round(time.time() - t, 2)
    timing["slice_info"] = info
    if SHOT in ("reveal", "all"):
        cut = reveal_material(OBJ)
        shoot_reveal(timing, cut)
        cut.outputs[0].default_value = 1000.0  # all sliced, no hot line, for the later shots
    for name, fn in (("presets", shoot_presets), ("macro", shoot_macro), ("lighting", shoot_lighting)):
        if SHOT in (name, "all"):
            fn(timing)
    finish(timing)


def finish(timing):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"timing_{SHOT}.json"), "w") as f:
        json.dump(timing, f, indent=1)


main()
