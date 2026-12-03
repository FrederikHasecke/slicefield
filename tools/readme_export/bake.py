"""README export images, Blender side: put the SliceField asset on the 3DBenchy and, per filament
preset, bake base colour, roughness and a tangent-space normal map with Cycles' own Bake (plus
one ambient occlusion map), export a .glb with the baked material and two cameras, and render
the SliceField material and the baked one from those cameras with Cycles. Both renderers get
the same light: the studio HDRI split into an environment (studio.hdr) and sun lamps
(lights.json). tools/readme_export/web.py then renders the .glb files in three.js and lays out
the comparison.

    tools/check.sh run blender -b --factory-startup --python tools/readme_export/bake.py -- \
        --stl 3DBenchy.stl [--out out/readme_export] [--size 4096] [--presets PLA,Silk PLA] [--cpu]

--cpu is a small check only (with --size 1024 and one preset): the Cycles renders then come out
at 320x240 and 16 samples. README images render on the GPU.
"""
import json
import math
import os
import sys
import time

import bmesh
import bpy
import numpy as np
import OpenImageIO as oiio
from io_scene_gltf2.blender.com.material_helpers import create_settings_group
from mathutils import Matrix, Vector

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402
from slicefield.nodes import LABELS  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
OUT = os.path.abspath(arg("--out", os.path.join(REPO, "out", "readme_export")))
SIZE = int(arg("--size", 4096))
BG = 0.18  # linear grey the camera sees; three.html uses its displayed value
PRESETS = arg("--presets", "PLA,Silk PLA,Translucent PETG,Wood Fill,Carbon Fibre").split(",")
COLOR = {"PLA": (0.8, 0.25, 0.05, 1)}  # the other presets keep their own colour
THICKNESS = 5.0  # mm of glass three.js refracts through (KHR_materials_volume)
os.makedirs(os.path.join(OUT, "textures"), exist_ok=True)
lib = library.build_external(os.path.join(OUT, "library"))

bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
us = sc.unit_settings
us.system, us.scale_length, us.length_unit = "METRIC", 0.001, "MILLIMETERS"
sc.render.engine = "CYCLES"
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
        break
if sc.cycles.device == "CPU" and "--cpu" not in argv:
    sys.exit("No GPU backend found; pass --cpu only for a small check (--size 1024).")
CPU = sc.cycles.device == "CPU"  # a small check: reference renders at a quarter size, 16 samples
sc.render.threads_mode = "FIXED"
sc.render.threads = int(os.environ.get("SF_THREADS", 2))
sc.render.resolution_x, sc.render.resolution_y = 1280, 960
sc.render.resolution_percentage = 25 if CPU else 100
sc.view_settings.view_transform = "AgX"



def split_hdri(exr, threshold=5.0, min_share=0.01):
    """The light rig both renderers get: each softbox of the HDRI (a patch brighter than
    threshold times the unit radiance) becomes a sun lamp with its irradiance, direction and
    size; the rest, clamped, is the environment (studio.hdr). three.js prefilters an environment
    map coarsely enough to smear a small, very bright softbox over the sky and casts no shadows
    from it; it does from lights. The suns go to lights.json in glTF's axes (Y up)."""
    img = bpy.data.images.load(exr)
    w, h = img.size
    px = np.array(img.pixels[:], np.float32).reshape(h, w, 4)[..., :3]  # row 0 = bottom
    bpy.data.images.remove(img)
    lum = px.mean(-1)
    phi = ((np.arange(w) + 0.5) / w - 0.5) * 2 * np.pi  # Blender: u = atan2(y, -x) / 2pi + 0.5
    th = ((np.arange(h) + 0.5) / h - 0.5) * np.pi
    th, phi = np.meshgrid(th, phi, indexing="ij")
    d = np.stack([-np.cos(th) * np.cos(phi), np.cos(th) * np.sin(phi), np.sin(th)], -1)
    sa = np.cos(th) * (2 * np.pi / w) * (np.pi / h)  # solid angle per pixel
    hot = lum > threshold
    excess = px * (1 - threshold / np.maximum(lum, threshold))[..., None]  # above the clamp
    seen, lights = np.zeros_like(hot), []
    total = (lum * sa).sum()
    for y0, x0 in zip(*np.nonzero(hot)):
        if seen[y0, x0]:
            continue
        seen[y0, x0], todo, patch = True, [(y0, x0)], []
        while todo:  # flood fill, 8-connected, wrapping round in u
            y, x = todo.pop()
            patch.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, (x + dx) % w
                    if 0 <= yy < h and hot[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True
                        todo.append((yy, xx))
        ys, xs = np.array(patch).T
        e = excess[ys, xs] * sa[ys, xs, None]
        if e.mean(-1).sum() < min_share * total:
            continue
        v = Vector((d[ys, xs] * e.mean(-1)[:, None]).sum(0)).normalized()
        irr = e.sum(0)
        angle = 2 * math.sqrt(sa[ys, xs].sum() / math.pi)  # disc of the patch's solid angle
        sun = bpy.data.objects.new(f"Softbox {len(lights)}", bpy.data.lights.new("Softbox", "SUN"))
        sun.data.energy, sun.data.color, sun.data.angle = irr.max(), irr / irr.max(), angle
        sun.rotation_euler = (-v).to_track_quat("-Z", "Y").to_euler()
        sc.collection.objects.link(sun)
        lights.append({"direction": [v.x, v.z, -v.y], "irradiance": [float(c) for c in irr],
                       "angle": angle})
    path = os.path.join(OUT, "studio.hdr")
    oiio.ImageBuf(np.ascontiguousarray((px - excess)[::-1])).write(path)
    with open(os.path.join(OUT, "lights.json"), "w") as f:
        json.dump(lights, f, indent=1)
    share = sum(np.mean(l["irradiance"]) for l in lights) / total
    print(f"HDRI {len(lights)} suns ({', '.join(f'{math.degrees(l["angle"]):.0f}' for l in lights)} deg), "
          f"{share:.0%} of the HDRI's radiance")
    return path


# Blender's studio HDRI, split into environment and suns, lights the part; camera rays see
# flat grey, as in three.js.
hdr = split_hdri(os.path.join(bpy.utils.system_resource("DATAFILES", path="studiolights/world"),
                              "studio.exr"))
world = bpy.data.worlds.new("Studio")
sc.world = world
if world.node_tree is None:
    world.use_nodes = True
nt = world.node_tree
nt.nodes.clear()
env = nt.nodes.new("ShaderNodeTexEnvironment")
env.image = bpy.data.images.load(hdr)
lit, flat = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeBackground")
flat.inputs["Color"].default_value = (BG, BG, BG, 1)
path, mix = nt.nodes.new("ShaderNodeLightPath"), nt.nodes.new("ShaderNodeMixShader")
nt.links.new(env.outputs[0], lit.inputs[0])
nt.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
nt.links.new(lit.outputs[0], mix.inputs[1])
nt.links.new(flat.outputs[0], mix.inputs[2])
nt.links.new(mix.outputs[0], nt.nodes.new("ShaderNodeOutputWorld").inputs[0])

# The STL in mm on the bed, smooth shaded, unwrapped, with the asset as a user drops it.
bpy.ops.wm.stl_import(filepath=os.path.abspath(arg("--stl")))
obj = bpy.context.selected_objects[0]
obj.name = "Benchy"
bpy.context.view_layer.objects.active = obj
bb = [Vector(c) for c in obj.bound_box]
lo, hi = Vector(map(min, zip(*bb))), Vector(map(max, zip(*bb)))
obj.data.transform(Matrix.Translation(-Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))))
bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.smart_project(island_margin=0.002)
bpy.ops.object.mode_set(mode="OBJECT")
bm = bmesh.new()
bm.from_mesh(obj.data)
uv = bm.loops.layers.uv.active
uv_area = sum(abs(sum(l[uv].uv.x * l.link_loop_next[uv].uv.y - l.link_loop_next[uv].uv.x * l[uv].uv.y
                      for l in f.loops)) / 2 for f in bm.faces)
texel = math.sqrt(sum(f.calc_area() for f in bm.faces) / uv_area) / SIZE
bm.free()
print(f"TEXEL {texel:.4f} mm at {SIZE} px")
t = time.time()
mod, _ = library.apply(obj, lib, PRESETS[0])
bpy.context.view_layer.update()
print(f"MODIFIER {time.time() - t:.2f} s")
obj.data.materials.append(None)

c = sum((obj.matrix_world @ Vector(b) for b in obj.bound_box), Vector()) / 8
cams = []
for name, loc, target in (("Product", c + Vector((70, -80, 55)), c),
                          ("Macro", c + Vector((8, -30, 4)), c + Vector((8, -12, 0)))):
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    sc.collection.objects.link(cam)
    cam.data.lens, cam.data.clip_start, cam.data.clip_end = 50, 1, 1000
    cam.location = loc
    cam.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()
    cams.append(cam)


def bake(mat, name, kind, data, **kw):
    """Cycles bake into a new image, as in Render Properties > Bake: the active Image Texture
    node receives it. Bake looks for that node in the object's material slots, not in the
    material the modifier assigns, so the material goes into the slot too."""
    img = bpy.data.images.new(name, SIZE, SIZE, float_buffer=kind == "NORMAL")
    img.colorspace_settings.is_data = data
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = img
    mat.node_tree.nodes.active = tex
    bpy.ops.object.bake(type=kind, margin=16, use_clear=True, **kw)
    mat.node_tree.nodes.remove(tex)
    file = os.path.join(OUT, "textures", name + ".png")
    if kind == "NORMAL":  # 16 bit, so the fine layer slopes do not band
        px = np.array(img.pixels[:], np.float32).reshape(SIZE, SIZE, 4)[::-1, :, :3]
        oiio.ImageBuf(np.ascontiguousarray(px)).write(file, "uint16")
    else:
        img.filepath_raw, img.file_format = file, "PNG"
        img.save()
    bpy.data.images.remove(img)
    out = bpy.data.images.load(file)
    out.colorspace_settings.is_data = data
    return out


def material(preset):
    mat = bpy.data.materials.get(library.material_name(preset))
    if mat is None:
        mat = library.load(lib, (), (library.material_name(preset),))[1][0]
    if preset in COLOR:
        library.look_of(mat).inputs[LABELS["color"]].default_value = COLOR[preset]
    library.set_input(mod, "Material", mat)
    obj.data.materials[0] = mat
    obj.update_tag()
    return mat


gltf_out = create_settings_group("glTF Material Output")
sc.cycles.samples = 64
material(PRESETS[0])
t = time.time()
ao = bake(obj.data.materials[0], "benchy_ao", "AO", True)
print(f"BAKE AO {time.time() - t:.1f} s")
for preset in PRESETS:
    slug = preset.lower().replace(" ", "_")
    look = material(preset)
    group = library.look_of(look)
    out = next(n for n in look.node_tree.nodes if n.bl_idname == "ShaderNodeOutputMaterial")
    sc.cycles.samples = 16
    t = time.time()
    # Base colour from the look's Base Color output (a colour on Surface is emission): a
    # Diffuse Color bake drops the metallic and transmissive part of the colour.
    look.node_tree.links.new(group.outputs["Base Color"], out.inputs["Surface"])
    maps = {"basecolor": bake(look, f"benchy_{slug}_basecolor", "EMIT", False)}
    look.node_tree.links.new(group.outputs["Shader"], out.inputs["Surface"])
    maps["roughness"] = bake(look, f"benchy_{slug}_roughness", "ROUGHNESS", True)
    maps["normal"] = bake(look, f"benchy_{slug}_normal", "NORMAL", True, normal_space="TANGENT")
    print(f"BAKE {preset} {time.time() - t:.1f} s ({SIZE} px, 3 maps, {sc.cycles.device})")

    # The baked material, with the filament's constant settings: what goes into glTF.
    pbr = bpy.data.materials.new(f"Benchy {preset} baked")
    if pbr.node_tree is None:
        pbr.use_nodes = True
    nt = pbr.node_tree
    nt.nodes.clear()
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    for key, sock in (("metallic", "Metallic"), ("transmission", "Transmission Weight")):
        bsdf.inputs[sock].default_value = group.inputs[LABELS[key]].default_value
    tex = {k: nt.nodes.new("ShaderNodeTexImage") for k in (*maps, "ao")}
    for k, n in tex.items():
        n.image = ao if k == "ao" else maps[k]
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(tex["basecolor"].outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex["roughness"].outputs["Color"], bsdf.inputs["Roughness"])
    nt.links.new(tex["normal"].outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs[0], nt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    gl = nt.nodes.new("ShaderNodeGroup")
    gl.node_tree = gltf_out
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(tex["ao"].outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Red"], gl.inputs["Occlusion"])
    if bsdf.inputs["Transmission Weight"].default_value > 0:
        gl.inputs["Thickness"].default_value = THICKNESS

    sc.cycles.samples, sc.cycles.use_denoising = 16 if CPU else 128, False
    for mat, tag in ((look, "blender"), (pbr, "blender_baked")):
        library.set_input(mod, "Material", mat)
        obj.update_tag()
        for cam in cams:
            sc.camera = cam
            sc.render.filepath = os.path.join(OUT, f"{tag}_{slug}_{cam.name.lower()}.png")
            t = time.time()
            bpy.ops.render.render(write_still=True)
            print(f"RENDER {tag} {preset} {cam.name} {time.time() - t:.1f} s")
    for o in cams:
        o.select_set(True)
    glb = os.path.join(OUT, f"benchy_{slug}.glb")
    bpy.ops.export_scene.gltf(filepath=glb, use_selection=True, export_cameras=True,
                              export_apply=True, export_tangents=True)
    print(f"GLB {preset} {os.path.getsize(glb) / 1e6:.1f} MB")
    for o in cams:
        o.select_set(False)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "benchy.blend"))
