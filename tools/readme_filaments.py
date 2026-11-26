"""The README filament gallery (docs/images/filaments.jpg): one sliced Suzanne per preset,
plus macros of the filled filaments. Render the tiles on the GPU, then compose the sheet
(needs Pillow):

    tools/check.sh run blender -b --factory-startup --python tools/readme_filaments.py -- \
        [--out out/filaments] [--res 1000] [--samples 384] [--only SILK_PLA,TPU] [--cpu]
    python3 tools/readme_filaments.py out/filaments docs/images/filaments.jpg

Scene units are metres, sizes below are mm.
"""
import math
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MM = 1e-3
# (preset, colour, label); None keeps the preset's own colour
SPECS = [("PLA", "#1f5fe0", "PLA"), ("SILK_PLA", "#8a2be2", "Silk PLA"),
         ("TRANSLUCENT_PETG", "#14b8b0", "Translucent PETG"), ("TPU", "#e6a817", "TPU"),
         ("CARBON_FIBRE", None, "Carbon Fibre"), ("WOOD_FILL", None, "Wood Fill")]
MACROS = ("CARBON_FIBRE", "WOOD_FILL")


def compose(folder, out):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)

    def grid(items, cols, w, h):
        sheet = Image.new("RGB", (cols * w, (len(items) + cols - 1) // cols * h), (18, 20, 26))
        d = ImageDraw.Draw(sheet)
        for i, (name, text) in enumerate(items):
            x, y = i % cols * w, i // cols * h
            im = Image.open(os.path.join(folder, name + ".png")).convert("RGB")
            sheet.paste(im.resize((w, h), Image.LANCZOS), (x, y))
            d.rectangle((x + 6, y + 6, x + 22 + d.textlength(text, font=font), y + 40), fill=(18, 22, 34))
            d.text((x + 14, y + 10), text, font=font, fill=(255, 255, 255))
        return sheet

    tiles = grid([("fil_" + k, t) for k, _, t in SPECS], 3, 600, 480)
    macros = grid([(f"fil_{k}_macro", f"{t}, macro") for k, _, t in SPECS if k in MACROS], 2, 900, 675)
    sheet = Image.new("RGB", (1800, tiles.height + macros.height))
    sheet.paste(tiles, (0, 0))
    sheet.paste(macros, (0, tiles.height))
    sheet.save(out, quality=90)


if __name__ == "__main__" and "bpy" not in sys.modules:
    compose(*sys.argv[1:3])
    sys.exit()

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

sys.path.insert(0, REPO)
from fdm_slicefield import core  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
OUT = os.path.abspath(arg("--out", os.path.join(REPO, "out", "filaments")))
RES, SAMPLES = int(arg("--res", 1000)), int(arg("--samples", 384))
ONLY = arg("--only")
sc = bpy.context.scene


def srgb(hexs):
    lin = lambda c: ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92  # noqa: E731
    return tuple(lin(int(hexs[i:i + 2], 16) / 255) for i in (1, 3, 5)) + (1.0,)


def aim(ob, target):
    ob.rotation_euler = (Vector(target) - ob.location).to_track_quat("-Z", "Y").to_euler()


def area(name, loc, target, energy, sx, sy, col):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy, ld.size, ld.size_y, ld.shape, ld.color = energy, sx, sy, "RECTANGLE", col
    lo = bpy.data.objects.new(name, ld)
    sc.collection.objects.link(lo)
    lo.location = loc
    aim(lo, target)
    return lo


def camera(loc, target, lens):
    cd = bpy.data.cameras.new("Cam")
    cd.lens, cd.clip_start = lens, 0.0005
    sc.camera = cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = loc
    aim(cam, target)


def clear(kind):
    for o in [o for o in bpy.data.objects if o.type == kind]:
        bpy.data.objects.remove(o)


def studio():
    w = sc.world = bpy.data.worlds.new("W")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.012, 0.0126, 0.0144, 1)
    bpy.ops.mesh.primitive_plane_add(size=3.0, location=(0, 0, 0))
    m = bpy.data.materials.new("Floor")
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb("#1b1d23")
    b.inputs["Roughness"].default_value = 0.55
    bpy.context.object.data.materials.append(m)


def key_and_rims():
    area("Key", (-0.22, -0.30, 0.28), (0, 0, 0.03), 7, 0.32, 0.2, (1.0, 0.95, 0.9))
    area("RimR", (0.28, 0.22, 0.12), (0, 0, 0.04), 11, 0.04, 0.3, (0.55, 0.75, 1.0))
    area("RimL", (-0.26, 0.24, 0.10), (0, 0, 0.04), 8, 0.04, 0.3, (1.0, 0.7, 0.45))


def macro_lights(target_mm, normal, dist_mm, e=1.6, fill=0.4):
    """Raking key across the layer lines, close-up camera along normal."""
    t = Vector(target_mm) * MM
    camera(t + Vector(normal).normalized() * dist_mm * MM, t, lens=100)
    clear("LIGHT")
    for d, en, sz, col in (((-1.0, -0.35, 0.45), e, 0.07, (1.0, 0.94, 0.86)),
                           ((0.6, -0.5, 0.5), e * fill, 0.12, (0.75, 0.85, 1.0))):
        ld = bpy.data.lights.new("L", "AREA")
        ld.energy, ld.size, ld.color = en, sz, col
        lo = bpy.data.objects.new("L", ld)
        sc.collection.objects.link(lo)
        lo.location = t + Vector(d).normalized() * 0.13
        aim(lo, t)


def suzanne():
    """Subdivided Suzanne, ~22 mm radius, tilted back 12° and resting on the bed."""
    me = bpy.data.meshes.new("Suzanne")
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_monkey(bm)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Suzanne", me)
    sc.collection.objects.link(ob)
    s = ob.modifiers.new("sub", "SUBSURF")
    s.levels = s.render_levels = 4
    ob.scale = (22 * MM,) * 3
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.context.view_layer.update()
    bpy.ops.object.convert(target="MESH")
    ob.data.shade_smooth()
    ob.rotation_euler = (math.radians(-12), 0, 0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    ob.select_set(False)
    ob.location.z = -min(v.co.z for v in ob.data.vertices)
    return ob


def slice_part(ob, key, col):
    vals = dict(core.FILAMENT_PRESETS[key])
    preset_col = vals.pop("color", None)
    ng = core.settings_group().copy()
    ng.name = "S_" + key
    ng["fdm_sf_settings"] = True
    for k, v in vals.items():
        core.setting_socket(ng, k).default_value = v
    if col or preset_col:
        core.setting_socket(ng, "color").default_value = srgb(col) if col else preset_col
    core.apply_to(ob, os.path.join(OUT, "fields"), h=0.2, settings=ng, seam="ALIGNED")


def render(name, aspect=0.75):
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
    print("RENDER DEVICE", sc.cycles.device)
    sc.render.threads_mode = "FIXED"
    sc.render.threads = int(os.environ.get("SF_THREADS", 2))
    sc.cycles.samples = SAMPLES
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces, sc.cycles.transmission_bounces = 10, 12
    sc.render.resolution_x, sc.render.resolution_y = RES, int(RES * aspect)
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    sc.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)


os.makedirs(OUT, exist_ok=True)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
studio()
for key, col, _ in SPECS:
    if ONLY and key not in ONLY.split(","):
        continue
    clear("LIGHT")
    key_and_rims()
    ob = suzanne()
    slice_part(ob, key, col)
    clear("CAMERA")
    if key == "TRANSLUCENT_PETG":
        area("Back", (0, 0.2, 0.12), (0, 0, 0.02), 4, 0.15, 0.1, (1.0, 0.97, 0.92))
    camera((0.10, -0.15, 0.085), (0.001, 0, 0.018), lens=80)
    sc.view_settings.exposure = -0.3
    render("fil_" + key, aspect=0.8)
    if key in MACROS:
        top = max(ob.data.vertices, key=lambda v: v.co.z).co
        macro_lights((top.x / MM, top.y / MM - 4, top.z / MM - 2), (0.15, -0.45, 0.85), 38)
        sc.view_settings.exposure = -0.6
        render(f"fil_{key}_macro")
    bpy.data.objects.remove(ob)
