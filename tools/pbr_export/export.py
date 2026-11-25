"""PBR export check, Blender side: slice an STL, bake its PBR maps, export a .glb with two
cameras, and render the SliceField look from those cameras with Cycles under the same HDRI
(also written as studio.hdr for the web viewers). tools/pbr_export/web_renders.py then renders
the .glb in three.js and Babylon.js and puts the three side by side.

It bakes twice through the add-on's background bake (a second Blender): the SliceField look
(benchy.glb), and the object's material with a blue metallic band mixed over the look
(benchy_paint.glb, files *_paint*).

    tools/check.sh run blender -b --factory-startup --python tools/pbr_export/export.py -- \
        --stl 3DBenchy.stl [--out out/pbr_export] [--size 4096] [--cpu]
"""
import os
import sys
import time

import bpy
import OpenImageIO as oiio
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import fdm_slicefield as addon  # noqa: E402
from fdm_slicefield import bake, core  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
OUT = os.path.abspath(arg("--out", os.path.join(ROOT, "out", "pbr_export")))
SIZE = int(arg("--size", 4096))
BG = 0.18  # linear grey the camera sees; the viewers use its displayed value
os.makedirs(OUT, exist_ok=True)
addon.register()
bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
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
sc.render.threads_mode = "FIXED"
sc.render.threads = int(os.environ.get("SF_THREADS", 2))
sc.cycles.samples, sc.cycles.use_denoising = 128, False
sc.render.resolution_x, sc.render.resolution_y = 1280, 960
sc.view_settings.view_transform = "AgX"

# The HDRI lights the part; camera rays see flat grey, as in the viewers.
exr = os.path.join(bpy.utils.system_resource("DATAFILES", path="studiolights/world"), "studio.exr")
oiio.ImageBuf(exr).write(os.path.join(OUT, "studio.hdr"))
world = bpy.data.worlds.new("Studio")
sc.world = world
if world.node_tree is None:
    world.use_nodes = True
nt = world.node_tree
nt.nodes.clear()
env = nt.nodes.new("ShaderNodeTexEnvironment")
env.image = bpy.data.images.load(exr)
lit, flat = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeBackground")
flat.inputs["Color"].default_value = (BG, BG, BG, 1)
path, mix = nt.nodes.new("ShaderNodeLightPath"), nt.nodes.new("ShaderNodeMixShader")
nt.links.new(env.outputs[0], lit.inputs[0])
nt.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
nt.links.new(lit.outputs[0], mix.inputs[1])
nt.links.new(flat.outputs[0], mix.inputs[2])
nt.links.new(mix.outputs[0], nt.nodes.new("ShaderNodeOutputWorld").inputs[0])

bpy.ops.wm.stl_import(filepath=os.path.abspath(arg("--stl")))
obj = bpy.context.object
obj.name = "Benchy"
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "benchy.blend"))
t = time.time()
core.apply_to(obj, mm_per_unit=1.0, h=0.2)
print(f"SLICE {time.time() - t:.1f} s")
bpy.ops.fdm_sf.filament_preset(preset="PLA")
core.setting_socket(core.object_settings(obj), "color").default_value = (0.8, 0.25, 0.05, 1)


def background_bake(out_dir, source):
    t = time.time()
    job = bake.BakeJob([obj], out_dir, SIZE, samples=16, source=source)
    while job.running():
        time.sleep(0.2)
    res = job.finish()
    if job.failed:
        raise RuntimeError(job.failed)
    res = res[obj.name]
    print(f"BAKE {source} {time.time() - t:.1f} s (background), {res['texel_mm']:.4f} mm per texel")
    return res


def paint_material(look):
    """The look with a blue metallic band (6-9 mm above the bed) mixed over it."""
    mat = bpy.data.materials.new("Benchy painted")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    group = nt.nodes.new("ShaderNodeGroup")
    group.node_tree = core.object_group(obj)
    paint = nt.nodes.new("ShaderNodeBsdfPrincipled")
    paint.inputs["Base Color"].default_value = (0.02, 0.08, 0.6, 1)
    paint.inputs["Roughness"].default_value, paint.inputs["Metallic"].default_value = 0.25, 1.0
    xyz = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(nt.nodes.new("ShaderNodeTexCoord").outputs["Object"], xyz.inputs[0])
    above, below, band = (nt.nodes.new("ShaderNodeMath") for _ in range(3))
    above.operation, below.operation, band.operation = "GREATER_THAN", "LESS_THAN", "MULTIPLY"
    above.inputs[1].default_value, below.inputs[1].default_value = 6.0, 9.0
    nt.links.new(xyz.outputs["Z"], above.inputs[0])
    nt.links.new(xyz.outputs["Z"], below.inputs[0])
    nt.links.new(above.outputs[0], band.inputs[0])
    nt.links.new(below.outputs[0], band.inputs[1])
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(band.outputs[0], mix.inputs["Fac"])
    nt.links.new(group.outputs["Shader"], mix.inputs[1])
    nt.links.new(paint.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], nt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    return mat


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
look = obj.material_slots[0].material
for tag, source, mat in (("", "LOOK", look), ("_paint", "MATERIAL", paint_material(look))):
    obj.material_slots[0].material = mat
    res = background_bake(f"//textures{tag}", source)
    for cam in cams:
        sc.camera = cam
        sc.render.filepath = os.path.join(OUT, f"blender_{cam.name.lower()}{tag}.png")
        bpy.ops.render.render(write_still=True)
    obj.material_slots[0].material = res["material"]
    bpy.ops.object.select_all(action="DESELECT")
    for o in [obj] + cams:
        o.select_set(True)
    glb = os.path.join(OUT, f"benchy{tag}.glb")
    bpy.ops.export_scene.gltf(filepath=glb, use_selection=True, export_cameras=True,
                              export_apply=True, export_tangents=True)
    print(f"GLB {os.path.basename(glb)} {os.path.getsize(glb) / 1e6:.1f} MB")
obj.material_slots[0].material = look
bpy.ops.wm.save_mainfile()
