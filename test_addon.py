"""Add-on end-to-end check (operators, shared/unique settings, re-slice, staleness).

    blender -b --factory-startup --python-exit-code 1 --python test_addon.py
Builds its own scene (a flat plate and a low-poly smooth sphere, in millimetres) and
saves it to a temp dir so the field EXRs have somewhere to go.
"""
import os, sys, tempfile, bpy
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fdm_slicefield as A
from fdm_slicefield import core
A.register()
bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.6), scale=(20, 16, 1.2))
bpy.context.object.name = "Plate"
bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=3, location=(30, 0, 3))
bpy.context.object.name = "Sphere"
bpy.ops.object.shade_smooth()
sph = bpy.context.object.data                                 # two user materials, kept by slicing
red, blue = bpy.data.materials.new("Red"), bpy.data.materials.new("Blue")
sph.materials.append(red); sph.materials.append(blue)
for p in list(sph.polygons)[::2]: p.material_index = 1
sslot = bpy.context.object.material_slots[1]                 # per-object override, restored by Remove
sslot.link, sslot.material = "OBJECT", bpy.data.materials.new("Green")
link = bpy.data.objects.new("PlateLink", bpy.data.objects["Plate"].data)  # linked duplicate
link.location, link.rotation_euler.z = (0, 40, 0.6), 0.5
sc.collection.objects.link(link)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "t.blend"))  # fields go next to it
names = ["Plate", "Sphere", "PlateLink"]
bpy.ops.object.select_all(action="DESELECT")
for n in names: bpy.data.objects[n].select_set(True)
bpy.context.view_layer.objects.active = bpy.data.objects[names[0]]
sc.fdm_sf.units = "MM"
sc.fdm_sf.layer_height = 0.16
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
o1, o2, o3 = (bpy.data.objects[n] for n in names)
# linked duplicates get their own material + fields; the mesh keeps its own materials
m1, m3 = core.fdm_material(o1), core.fdm_material(o3)
assert m1 and m3 and m1 is not m3, (m1, m3)
assert core.field_images(m1)["atlas"] is not core.field_images(m3)["atlas"]
assert list(o1.data.materials) == [None], list(o1.data.materials)
assert list(o2.data.materials) == [red, blue], list(o2.data.materials)
assert [s.material for s in o2.material_slots] == [core.fdm_material(o2)] * 2
g1, g2 = (core.settings_of(core.fdm_material(o)) for o in (o1, o2))
assert g1 is g2, "selection should share one settings group"
assert o1["fdm_sf"]["h"] == 0.16 and o1["fdm_sf"]["mm_per_unit"] == 1.0
assert o2.modifiers[-1].name == "FDM Phong", "smooth mesh should get the Phong modifier last"
_nt = core.object_group(o1)                                   # the look lives in a node group
_mt = core.fdm_material(o1).node_tree                         # ...that the material shows as is
assert [it.name for it in _nt.interface.items_tree] == [k for k, _ in core.GROUP_OUTPUTS]
assert sorted(n.bl_idname for n in _mt.nodes) == ["ShaderNodeGroup", "ShaderNodeOutputMaterial"]
assert core.settings_of(core.fdm_material(o1)) is core.settings_of(_nt) is g1
_bsdf = next(n for n in _nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
assert _bsdf.inputs["Normal"].links[0].from_node.operation == "NORMALIZE", "reflection guard missing"
assert any(n.bl_idname == "ShaderNodeNewGeometry" for n in _nt.nodes), "reflection guard needs Incoming"
for _tree in (_nt, _mt, g1, core.phong_node_group()):           # a link into a hidden socket is ignored
    _bad = [(l.to_node.bl_idname, l.to_socket.identifier) for l in _tree.links if not l.to_socket.enabled]
    assert not _bad, (_tree.name, _bad)
A._check_dirty(); assert not A.STALE, A.STALE                 # material swap is not a mesh change
assert bpy.ops.fdm_sf.filament_preset(preset="PETG") == {"FINISHED"}
assert abs(core.setting_socket(g1, "roughness").default_value - 0.22) < 1e-6
for _name, _vals in core.FILAMENT_PRESETS.items():            # every preset applies and reads back
    assert bpy.ops.fdm_sf.filament_preset(preset=_name) == {"FINISHED"}
    for _k, _v in _vals.items():
        _got = core.setting_socket(g1, _k).default_value
        assert core.np.allclose(list(_got) if isinstance(_v, tuple) else _got, _v, atol=1e-6), (_name, _k)
# a file sliced before the filler settings existed: the panel draws, a preset upgrades the group
for _k in core.FILLER:
    g1.nodes.remove(g1.nodes[_k])
    g1.interface.remove(next(i for i in g1.interface.items_tree if i.name == _k))


class _Layout:
    def __init__(self): self.props, self.labels = [], []
    def prop(self, sock, *a, **k): self.props.append(k["text"])
    def label(self, **k): self.labels.append(k["text"])


class _Ctx: active_object = o1


assert A.FDMSF_PT_material.poll(_Ctx)                         # settings in Material Properties too
assert any(c.__name__ == "FDMSF_PT_material_filler" for c in A.classes)
_panel = next(c for c in A.classes if c.__name__ == "FDMSF_PT_filler")
_self = type("P", (), {"layout": _Layout()})()
_panel.draw(_self, _Ctx)
assert not _self.layout.props and _self.layout.labels == ["Slice again to enable"], _self.layout.__dict__
assert bpy.ops.fdm_sf.filament_preset(preset="WOOD_FILL") == {"FINISHED"}
assert abs(core.setting_socket(g1, "grain").default_value - core.FILAMENT_PRESETS["WOOD_FILL"]["grain"]) < 1e-6
assert bpy.ops.fdm_sf.filament_preset(preset="PETG") == {"FINISHED"}
assert bpy.ops.fdm_sf.make_unique() == {"FINISHED"}
assert core.settings_of(core.fdm_material(o1)) is not core.settings_of(core.fdm_material(o2))
# re-slice keeps the object's own group and does not pile up materials/images
nm, ni = len(bpy.data.materials), len(bpy.data.images)
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert core.settings_of(core.fdm_material(o1)).name.endswith(o1.name)
assert (len(bpy.data.materials), len(bpy.data.images)) == (nm, ni), (nm, ni, len(bpy.data.materials), len(bpy.data.images))
# slicing again rebuilds the look group in place: edits to the SliceField material and a
# user material wired to the group's outputs both keep their nodes and links
grp, mat, ngr = core.object_group(o1), core.fdm_material(o1), len(bpy.data.node_groups)
mat.node_tree.nodes.new("ShaderNodeBsdfDiffuse").name = "UserEdit"
own = bpy.data.materials.new("Own")
if own.node_tree is None: own.use_nodes = True
own.node_tree.nodes.clear()
_gn, _b = own.node_tree.nodes.new("ShaderNodeGroup"), own.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
_gn.node_tree = grp
for _a, _z in (("Normal", "Normal"), ("Roughness", "Roughness"), ("Base Color", "Base Color")):
    own.node_tree.links.new(_gn.outputs[_a], _b.inputs[_z])
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert core.object_group(o1) is grp and core.fdm_material(o1) is mat and "UserEdit" in mat.node_tree.nodes
assert len(own.node_tree.links) == 3 and all(l.is_valid for l in own.node_tree.links)
assert len(bpy.data.node_groups) == ngr and len(bpy.data.images) == ni
# a Shift+D copy shares the group until it is sliced; then it gets its own, the edits stay
cp = o1.copy(); sc.collection.objects.link(cp)
assert core.object_group(cp) is grp
core.apply_to(cp, h=0.16, mm_per_unit=1.0)
assert core.object_group(cp) not in (None, grp) and core.object_group(o1) is grp
assert core.fdm_material(cp) is not mat and "UserEdit" in core.fdm_material(cp).node_tree.nodes
_cpg = core.object_group(cp).name
assert core.field_images(core.object_group(cp))["atlas"] is not core.field_images(grp)["atlas"]
core.remove_from(cp); bpy.data.objects.remove(cp)
assert _cpg not in bpy.data.node_groups and len(bpy.data.node_groups) == ngr
# ...also when the copy shows a user material wired to the group: the copy gets its own
# copy of that material, pointed at its own group; the original keeps its material
o1.material_slots[0].material = own
cp = o1.copy(); sc.collection.objects.link(cp)
core.apply_to(cp, h=0.16, mm_per_unit=1.0)
cown, cg = cp.material_slots[0].material, core.object_group(cp)
assert cown not in (own, None) and cg not in (None, grp) and cg in core.node_trees(cown), cown
assert o1.material_slots[0].material is own and core.node_trees(own)[1:] == [grp]
core.remove_from(cp); bpy.data.objects.remove(cp)
_imgs = list(core.field_images(cg).values())
bpy.data.materials.remove(cown); bpy.data.node_groups.remove(cg)
for _i in _imgs: bpy.data.images.remove(_i)
o1.material_slots[0].material = mat
# Make Unique on a copy whose material was made single-user: the group holding the settings
# is still shared, so the copy gets its own group first and the original keeps its settings
cp = o1.copy(); sc.collection.objects.link(cp)
cp.material_slots[0].material = mat.copy()
for o in bpy.data.objects: o.select_set(o is cp)
bpy.context.view_layer.objects.active = cp
s1 = core.object_settings(o1)
assert bpy.ops.fdm_sf.make_unique() == {"FINISHED"}
assert core.object_settings(o1) is s1 and core.object_settings(cp) not in (None, s1)
assert core.object_group(o1) is grp and core.object_group(cp) is not grp
_us = core.object_settings(cp)
core.remove_from(cp); bpy.data.objects.remove(cp); bpy.data.node_groups.remove(_us)
for o in bpy.data.objects: o.select_set(o.name in names)
bpy.context.view_layer.objects.active = o1
assert len(bpy.data.node_groups) == ngr and len(bpy.data.images) == ni
bpy.data.materials.remove(own); mat.node_tree.nodes.remove(mat.node_tree.nodes["UserEdit"])
assert len(bpy.data.materials) == nm, (nm, len(bpy.data.materials))
# field textures: packed by default, external EXRs named after .blend + object
imgs = core.field_images(core.fdm_material(o1))
assert set(imgs) == {"atlas", "index", "seam"} and all(i.packed_file for i in imgs.values()), imgs
# four field blocks per atlas texel (RGBA), index exact on the GPU, real memory reported
assert imgs["atlas"].alpha_mode == "CHANNEL_PACKED" and imgs["atlas"].channels == 4
assert not imgs["index"].use_half_precision, "index must be full precision right after slicing"
w, h = imgs["atlas"].size
assert w * h * core.ATLAS_CH >= o1["fdm_sf"]["blocks"] * (core.BLOCK + 2) ** 2
assert o1["fdm_sf"]["mem_mb"] >= w * h * 16 / 1e6 - 0.1, dict(o1["fdm_sf"])
seam = imgs["seam"]                                           # RGBA offsets, alpha is data
assert seam.channels == 4 and seam.alpha_mode == "CHANNEL_PACKED" and o1["fdm_sf"]["seam"] == "ALIGNED"
assert (seam.size[0], seam.size[1]) == tuple(imgs["index"].size)
px = np.array(seam.pixels[:]).reshape(-1, 4)
assert (px < core.SEAM_NONE).any(axis=1).sum() > 0, "no seam stored"
sc.fdm_sf.seam = "REAR"
assert bpy.ops.fdm_sf.slice() == {"FINISHED"} and o1["fdm_sf"]["seam"] == "REAR"
assert (len(bpy.data.materials), len(bpy.data.images)) == (nm, ni)
sc.fdm_sf.storage = "EXTERNAL"
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert (len(bpy.data.materials), len(bpy.data.images)) == (nm, ni)
imgs = core.field_images(core.fdm_material(o1))
assert all(not i.packed_file for i in imgs.values())
assert imgs["atlas"].filepath == "//slicefield_fields/t_Plate_atlas.exr", imgs["atlas"].filepath
assert all(os.path.isfile(bpy.path.abspath(i.filepath)) for i in imgs.values())
o1.name = "Plate2"                                            # rename: no material/image pile-up
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert (len(bpy.data.materials), len(bpy.data.images)) == (nm, ni)
assert core.fdm_material(o1).name == "FDM_SliceField_Plate2"
sc.fdm_sf.storage = "PACK"
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert all(i.packed_file for i in core.field_images(core.fdm_material(o1)).values())
# packed fields survive save + reload with the field folder gone
import shutil
shutil.rmtree(bpy.path.abspath("//slicefield_fields"))
before = {k: sum(i.pixels[:]) for k, i in core.field_images(core.fdm_material(o1)).items()}
bpy.ops.wm.save_mainfile()
bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath)
o1, o2 = (bpy.data.objects[n] for n in ("Plate2", "Sphere"))
after = {k: sum(i.pixels[:]) for k, i in core.field_images(core.fdm_material(o1)).items()}
assert before == after and all(before.values()), (before, after)
# Remove restores the mesh's own materials; shared FDM data goes with the last user
o3 = bpy.data.objects["PlateLink"]
red, blue, green = (bpy.data.materials[n] for n in ("Red", "Blue", "Green"))  # file was reloaded
for o in bpy.data.objects: o.select_set(o.name in ("Sphere", "PlateLink"))
gone = [core.fdm_material(o2).name, core.fdm_material(o3).name]
gone_imgs = [i.name for i in core.field_images(core.fdm_material(o3)).values()]
assert bpy.ops.fdm_sf.remove() == {"FINISHED"}
assert [(s.link, s.material) for s in o2.material_slots] == [("DATA", red), ("OBJECT", green)]
assert not any(k in o2 for k in ("fdm_sf_links", "fdm_sf_mats"))
assert all(core.phong_modifier(o) is None and "fdm_sf" not in o for o in (o2, o3))
assert not any(n in bpy.data.materials for n in gone), gone
assert not any(n in bpy.data.images for n in gone_imgs), gone_imgs
assert list(o1.data.materials) == [None] and core.fdm_material(o1)  # Plate2 still uses the slot
for o in bpy.data.objects: o.select_set(o is o1)
assert bpy.ops.fdm_sf.remove() == {"FINISHED"}
assert len(o1.data.materials) == 0 and not any(m.get("fdm_sf") for m in bpy.data.materials)
# re-slice the sphere for the staleness checks below
for o in bpy.data.objects: o.select_set(o is o2)
bpy.context.view_layer.objects.active = o2
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
# moving is fine, editing geometry is stale
o2.location.x += 0.01; bpy.context.view_layer.update(); A._check_dirty(); assert o2.name not in A.STALE
o2.data.vertices[0].co.z += 0.001; o2.data.update(); bpy.context.view_layer.update(); A._check_dirty()
assert o2.name in A.STALE, "geometry edit not detected"
# animation is not an edit: a shape key keyed over frames deforms the mesh, but a frame
# change must neither queue the object nor flag it
A.STALE.clear(); A._dirty.clear()
o2.shape_key_add(name="Basis"); sk = o2.shape_key_add(name="Bulge")
for v, d in zip(sk.data, o2.data.vertices): v.co = d.co * 1.1
sk.value = 0.0; sk.keyframe_insert("value", frame=1)
sk.value = 1.0; sk.keyframe_insert("value", frame=10)
bpy.context.scene.frame_current = 1; bpy.context.view_layer.update(); A._dirty.clear()
bpy.context.scene.frame_current = 10; bpy.context.view_layer.update()  # frame_set() skips the handler in -b
assert not A._dirty, f"frame change queued {A._dirty}"
A._check_dirty(); assert o2.name not in A.STALE, "animation flagged stale"
bpy.context.scene.frame_current = 1; bpy.context.view_layer.update()
o2.shape_key_clear(); o2.animation_data_clear(); A.STALE.clear(); A._dirty.clear()
o2.data.vertices[0].co.z += 0.001; o2.data.update(); bpy.context.view_layer.update(); A._check_dirty()
assert o2.name in A.STALE, "geometry edit not detected"
# ...and still flagged after saving like that and reopening
assert all(not i.use_half_precision for k, i in core.field_images(core.fdm_material(o2)).items()
           if k == "index"), "index must be full precision (half floats break EEVEE lookups)"
bpy.ops.wm.save_mainfile()
bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath)
o2 = bpy.data.objects["Sphere"]
A._check_dirty()
assert o2.name in A.STALE, "edit saved after slicing not detected on reopen"
# "Part.001" and "Part_001" clean to the same name: their external EXRs must differ
sc = bpy.context.scene
sc.fdm_sf.storage = "EXTERNAL"
parts = []
for n, x in (("Part.001", 0), ("Part_001", 30)):
    bpy.ops.mesh.primitive_cube_add(size=10, location=(x, -40, 5))
    bpy.context.object.name = n
    parts.append(bpy.context.object)
for o in bpy.data.objects: o.select_set(o in parts)
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
pa, pb = (core.field_images(core.fdm_material(o))["atlas"].filepath for o in parts)
assert pa != pb, (pa, pb)
# a mesh without faces fails on its own; the rest of the selection is still sliced
me = bpy.data.meshes.new("Edges")
me.from_pydata([(0, 0, 0), (1, 0, 1)], [(0, 1)], [])
edges = bpy.data.objects.new("Edges", me)
sc.collection.objects.link(edges)
for o in bpy.data.objects: o.select_set(o is edges or o is parts[0])
parts[0]["fdm_sf"] = dict(parts[0]["fdm_sf"], seconds=-1.0)
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert parts[0]["fdm_sf"]["seconds"] >= 0, "good object was not sliced"
assert "fdm_sf" not in edges and core.phong_modifier(edges) is None
for o in bpy.data.objects: o.select_set(o is edges)
try:
    bpy.ops.fdm_sf.slice()
    raise AssertionError("slicing only a faceless mesh should fail")
except RuntimeError as e:
    assert "no faces" in str(e), e
# slicing follows the render modifier levels, and leaves the viewport settings alone
bpy.ops.mesh.primitive_cube_add(size=0.04, location=(0.5, 0, 0))
o3 = bpy.context.active_object
sub = o3.modifiers.new("Sub", "SUBSURF"); sub.levels, sub.render_levels = 0, 2
for o in bpy.data.objects: o.select_set(o is o3)
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert (sub.levels, sub.render_levels, sub.show_viewport) == (0, 2, True), "viewport settings changed"
assert len(core.mesh_arrays(o3)[0]) > 8, "sliced the viewport mesh, not the render one"
A._dirty.add(o3.name); A._check_dirty(); assert o3.name not in A.STALE, "render-level slice reads as stale"
# applying the render levels must not re-queue the object (feedback loop in _check_dirty)
calls, orig = [0], core.mesh_arrays
def counted(*a, **k):
    calls[0] += 1
    assert calls[0] < 10, "staleness check re-queues itself"
    return orig(*a, **k)
core.mesh_arrays = counted
o3.data.vertices[0].co.z += 0.002; o3.data.update(); bpy.context.view_layer.update(); A._check_dirty()
core.mesh_arrays = orig
assert calls[0] == 1 and o3.name in A.STALE and not A._dirty, (calls, A.STALE, A._dirty)
# the modal operator's job: fields in short steps on the main thread, Esc, one bad object
# among good ones
import time
def run(job):
    t0 = time.time()
    while not job.step(budget=0.01):
        assert time.time() - t0 < 300, "slice job hangs"
        time.sleep(0.01)
    return job
job = run(A.SliceJob(bpy.context, [o2]))
assert job.done == ["Sphere"] and not job.failed and not job.cancelled, vars(job)
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=30, location=(0, 80, 30))
big = bpy.context.object; big.name = "Big"
job = A.SliceJob(bpy.context, [big, o2])
assert not job.step(budget=0.0) and job.work and job.i == 0        # Big is under way
job.cancel = True
run(job)
assert job.cancelled and not job.done and job.i == 1, vars(job)  # Sphere never started
assert "fdm_sf" not in big and core.fdm_material(big) is None and core.phong_modifier(big) is None
mat_before = core.fdm_material(o2)              # Esc while re-slicing keeps the material
job = A.SliceJob(bpy.context, [o2])
assert not job.step(budget=0.0) and job.work                       # Esc mid re-slice
job.cancel = True
run(job)
assert job.cancelled and not job.done and core.fdm_material(o2) is mat_before, vars(job)
empty = bpy.data.objects.new("NoFaces", bpy.data.meshes.new("NoFaces"))
bpy.context.scene.collection.objects.link(empty)
job = run(A.SliceJob(bpy.context, [empty, o2]))
assert job.done == ["Sphere"] and len(job.failed) == 1 and job.failed[0].startswith("NoFaces")
assert core.phong_modifier(empty) is None, "failed object keeps no new modifier"
for o in bpy.data.objects: o.select_set(o in (empty, o2))
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}                 # partial success
for o in bpy.data.objects: o.select_set(o is empty)
try:
    bpy.ops.fdm_sf.slice(); raise AssertionError("nothing sliced should be an error")
except RuntimeError as e:
    assert "NoFaces" in str(e), e
# a field EXR that cannot be written fails the slice instead of leaving no file
_bad = os.path.join(tempfile.mkdtemp(), "missing", "x_atlas.exr")
try:
    core.write_exr(_bad, np.zeros((4, 4, 4), np.float32), half=True)
    raise AssertionError("write_exr wrote nothing and raised nothing")
except RuntimeError as e:
    assert "could not write" in str(e) and _bad in str(e), e
    assert str(e).split(_bad + ": ", 1)[1].strip(), f"the OpenImageIO cause is missing: {e}"
# 0.2.0 files: the FDM material sat on a mesh shared by linked duplicates. Migrating or
# removing one duplicate must not change what the others show.
bpy.ops.mesh.primitive_cube_add(size=10, location=(0, -40, 5))
la = bpy.context.object; la.name = "LegA"
lb = bpy.data.objects.new("LegB", la.data); lb.location.x = 20; bpy.context.scene.collection.objects.link(lb)
core.apply_to(la, h=0.2, mm_per_unit=1.0)
legacy = core.fdm_material(la)                                # fake the 0.2.0 layout
la.material_slots[0].material = None; la.material_slots[0].link = "DATA"
la.data.materials[0] = legacy
for o in (la, lb):
    o["fdm_sf"] = dict(la["fdm_sf"])
    for k in ("fdm_sf_links", "fdm_sf_mats"):
        if k in o: del o[k]
assert core.fdm_material(lb) is legacy
core.apply_to(lb, h=0.2, mm_per_unit=1.0)                     # migrate via LegB
assert core.fdm_material(la) is legacy and la.material_slots[0].link == "OBJECT"
assert core.fdm_material(lb) not in (None, legacy) and la.data.materials[0] is None
core.remove_from(la)
assert core.fdm_material(la) is None and core.fdm_material(lb)
la.material_slots[0].link = "DATA"; la.data.materials[0] = core.fdm_material(lb)  # legacy again
core.remove_from(la)                                          # remove's legacy branch
assert core.fdm_material(lb) and lb.material_slots[0].link == "OBJECT"
# a material put into the added slot after slicing survives Remove
bpy.ops.mesh.primitive_cube_add(size=10, location=(0, -80, 5))
solo = bpy.context.object; solo.name = "Solo"
core.apply_to(solo, h=0.2, mm_per_unit=1.0)
paint = bpy.data.materials.new("Paint")
solo.material_slots[0].material = paint                       # object-linked, replaces FDM
core.remove_from(solo)
assert [(s.link, s.material) for s in solo.material_slots] == [("OBJECT", paint)]
# the user's own material using the look group: slicing again keeps it, Remove keeps the group
core.apply_to(solo, h=0.2, mm_per_unit=1.0)
sg = core.object_group(solo)
mine = bpy.data.materials.new("UsesGroup")
if mine.node_tree is None: mine.use_nodes = True
mine.node_tree.nodes.new("ShaderNodeGroup").node_tree = sg
solo.material_slots[0].material = mine
core.apply_to(solo, h=0.2, mm_per_unit=1.0)
assert solo.material_slots[0].material is mine and core.object_group(solo) is sg
assert core.object_settings(solo) is not None and len(core.field_images(sg)) == 3
core.remove_from(solo)
assert solo.material_slots[0].material is mine and sg.name in bpy.data.node_groups
assert len(core.field_images(sg)) == 3 and "fdm_sf_group" not in solo
scn = bpy.context.scene
scn.fdm_sf.units = "SCENE"                                    # one-click fix for mm data at scale 1
bpy.ops.object.select_all(action="DESELECT")
bpy.context.view_layer.objects.active = None
solo.select_set(True)
assert [o.name for o in A._selected_meshes(bpy.context, None)] == ["Solo"]
assert bpy.ops.fdm_sf.use_mm() == {"FINISHED"} and scn.fdm_sf.units == "MM"
# PBR bake: maps written, the object's slots and the render engine come back, and a plain
# material on the maps is made; a re-bake reuses the UV map
from fdm_slicefield import bake
import time
bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=10, depth=8, location=(0, 80, 4),
                                    calc_uvs=False)
cyl = bpy.context.object; cyl.name = "Cyl"
core.apply_to(cyl, h=0.2, mm_per_unit=1.0)
core.setting_socket(core.object_settings(cyl), "color").default_value = (0.8, 0.2, 0.05, 1.0)
try:
    bake.bake_pbr(cyl, "//tex", uv="ACTIVE")
    raise AssertionError("ACTIVE without a UV map should fail")
except RuntimeError:
    pass
bpy.ops.object.select_all(action="DESELECT")
cyl.select_set(True); bpy.context.view_layer.objects.active = cyl
_look, _engine = cyl.material_slots[0].material, scn.render.engine
scn.fdm_sf.bake_size, scn.fdm_sf.bake_samples, scn.fdm_sf.bake_directx = "1024", 1, True
assert bpy.ops.fdm_sf.bake_pbr() == {"FINISHED"}                 # exec: in this Blender
assert cyl.material_slots[0].material is _look and scn.render.engine == _engine
assert cyl.data.uv_layers.active.name == bake.BAKE_UV
_pbr = bpy.data.materials[f"{cyl.name} PBR"]
_tex = {n.image.name: n.image for n in _pbr.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage"}
assert sorted(_tex) == sorted(f"Cyl_{k}.png" for k in ("basecolor", "roughness", "normal")), _tex
_ms = core.setting_socket(core.object_settings(cyl), "metallic")   # a metallic look gets the map
_ms.default_value = 0.7; assert bake.has_metallic([_look])
_ms.default_value = 0.0; assert not bake.has_metallic([_look])
def _px(name, d="textures", size=1024):
    im = bpy.data.images.load(bpy.path.abspath(f"//{d}/{name}.png"), check_existing=True)
    im.colorspace_settings.is_data = "normal" in name   # _normal_dx is not loaded by the bake
    im.reload()
    a = np.empty(len(im.pixels), np.float32); im.pixels.foreach_get(a)
    assert im.size[:] == (size, size), im.size[:]
    return a.reshape(-1, 4)
_bc, _n, _ndx, _r = _px("Cyl_basecolor"), _px("Cyl_normal"), _px("Cyl_normal_dx"), _px("Cyl_roughness")
_red = bake.srgb(np.array([0.8, 0.2, 0.05]))
assert np.abs(np.median(_bc[:, :3], 0) - _red).max() < 0.1, (np.median(_bc[:, :3], 0), _red)
assert np.median(_n[:, 2]) > 0.8 and _n[:, :2].std(0).max() > 0.05, (np.median(_n, 0), _n.std(0))  # layer lines (islands may be rotated)
assert np.abs(_ndx[:, 1] - (1.0 - _n[:, 1])).max() < 1e-3                 # DirectX: Y flipped
assert np.abs(_ndx[:, [0, 2]] - _n[:, [0, 2]]).max() < 1e-6
_t = bake.texel_mm(cyl, bake.BAKE_UV, 1024)
assert 0.02 < _t < 0.1, _t                                     # ~0.045 mm: 1131 mm² on ~half of 1024²
_uv = np.empty(len(cyl.data.loops) * 2); cyl.data.uv_layers.active.data.foreach_get("uv", _uv)
_nmat, _ngrp = len(bpy.data.materials), len(bpy.data.node_groups)
bake.bake_pbr(cyl, "//textures", size=1024, samples=1)            # same size: same UV map
_uv2 = np.empty(len(cyl.data.loops) * 2); cyl.data.uv_layers.active.data.foreach_get("uv", _uv2)
assert np.array_equal(_uv, _uv2) and len(bpy.data.materials) == _nmat
assert bpy.data.materials["Cyl PBR"].use_fake_user, "unassigned PBR material lost on save"
# maps of names that clean to the same stem do not overwrite each other
_pa, _pb_ = (bpy.data.objects.new(n, None) for n in ("Part.001", "Part_001"))
assert bake.map_paths(_pa, "/x")["normal"] != bake.map_paths(_pb_, "/x")["normal"]
assert bake.map_paths(cyl, "/x")["normal"] == "/x/Cyl_normal.png"
bpy.data.objects.remove(_pa); bpy.data.objects.remove(_pb_)
# the unwrap touches only its object (not other selected meshes), and image textures without
# a UV input keep reading the render UV map
bpy.ops.mesh.primitive_cube_add(size=4, location=(60, 80, 2)); _c1 = bpy.context.object
bpy.ops.mesh.primitive_cube_add(size=4, location=(70, 80, 2)); _c2 = bpy.context.object
_c1.select_set(True); _c2.select_set(True)
_uvc2 = np.empty(len(_c2.data.loops) * 2); _c2.data.uv_layers["UVMap"].data.foreach_get("uv", _uvc2)
bake.bake_uv(_c1, 0.01)
assert [u.name for u in _c2.data.uv_layers] == ["UVMap"] and _c2.data.uv_layers.active.name == "UVMap"
_uvc2b = np.empty(len(_c2.data.loops) * 2); _c2.data.uv_layers["UVMap"].data.foreach_get("uv", _uvc2b)
assert np.array_equal(_uvc2, _uvc2b) and _c1.select_get() and _c2.select_get()
assert bpy.context.view_layer.objects.active == _c2
assert _c1.data.uv_layers.active.name == bake.BAKE_UV
assert [u.name for u in _c1.data.uv_layers if u.active_render] == ["UVMap"]
for _o in (_c1, _c2): bpy.data.meshes.remove(_o.data)
bpy.ops.object.select_all(action="DESELECT"); cyl.select_set(True)
bpy.context.view_layer.objects.active = cyl
# routing nodes (reroute, group input) pass shaders on: kept, not baked black
_rw = bpy.data.materials.new("Reroute")
if _rw.node_tree is None: _rw.use_nodes = True
_rt = _rw.node_tree; _rt.nodes.clear()
_p, _rr = _rt.nodes.new("ShaderNodeBsdfPrincipled"), _rt.nodes.new("NodeReroute")
_rt.links.new(_p.outputs[0], _rr.inputs[0])
_rt.links.new(_rr.outputs[0], _rt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
_unk = set(); bake._rewrite(_rt, "basecolor", {}, _unk)
assert not _unk and _rr.inputs[0].links[0].from_node.bl_idname == "ShaderNodeEmission"
bpy.data.materials.remove(_rw)
# the rewrite: BSDFs become Emissions of the property, mixes stay, Transparent is reported
_rw = bpy.data.materials.new("Rewrite")
if _rw.node_tree is None: _rw.use_nodes = True
_rt = _rw.node_tree; _rt.nodes.clear()
_p, _tr, _mx = (_rt.nodes.new(t) for t in ("ShaderNodeBsdfPrincipled", "ShaderNodeBsdfTransparent", "ShaderNodeMixShader"))
_p.inputs["Metallic"].default_value = 0.7
_rt.links.new(_tr.outputs[0], _mx.inputs[1]); _rt.links.new(_p.outputs[0], _mx.inputs[2])
_rt.links.new(_mx.outputs[0], _rt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
_unk = set(); bake._rewrite(_rt, "metallic", {}, _unk)
assert sorted(n.bl_idname for n in _rt.nodes) == ["ShaderNodeEmission", "ShaderNodeEmission", "ShaderNodeMixShader", "ShaderNodeOutputMaterial"]
assert _unk == {"Transparent BSDF"} and bake.has_metallic([_rw]) is False   # rewritten: no BSDF left
assert sorted(round(e.inputs["Color"].default_value[0], 3) for e in _rt.nodes if e.bl_idname == "ShaderNodeEmission") == [0.0, 0.7]
bpy.data.materials.remove(_rw)
# Object's Materials: half the look, half blue metal paint. Per texel (same UV, 1 sample):
# colour (linear) and roughness are the same mix of the look's and the paint's
paint = bpy.data.materials.new("Painted")
if paint.node_tree is None: paint.use_nodes = True
_pt = paint.node_tree; _pt.nodes.clear()
_lg, _pb, _pm = (_pt.nodes.new(t) for t in ("ShaderNodeGroup", "ShaderNodeBsdfPrincipled", "ShaderNodeMixShader"))
_lg.node_tree = core.object_group(cyl)
_pb.inputs["Base Color"].default_value = (0, 0, 1, 1)
_pb.inputs["Roughness"].default_value, _pb.inputs["Metallic"].default_value = 0.1, 1.0
_pt.links.new(_lg.outputs["Shader"], _pm.inputs[1]); _pt.links.new(_pb.outputs[0], _pm.inputs[2])
_pt.links.new(_pm.outputs[0], _pt.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
cyl.material_slots[0].material = paint
_nmat = len(bpy.data.materials)
_res = bake.bake_pbr(cyl, "//textures", size=1024, samples=1, source="MATERIAL")
assert cyl.material_slots[0].material is paint and _res["unsupported"] == []
assert len(bpy.data.materials) == _nmat and len(bpy.data.node_groups) == _ngrp, "temporary copies left"
assert set(_res["paths"]) == {"basecolor", "roughness", "metallic", "normal"}
_m = _px("Cyl_metallic")[:, 0]; _in = _m > 0.25                 # texels the part covers
assert abs(np.median(_m[_in]) - 0.5) < 0.01, np.median(_m[_in])
def _lin(a): return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
_bc2, _r2 = _px("Cyl_basecolor")[_in, :3], _px("Cyl_roughness")[_in, 0]
_want = 0.5 * _lin(_bc[_in, :3]) + 0.5 * np.array([0.0, 0.0, 1.0])
assert np.percentile(np.abs(_lin(_bc2) - _want), 99) < 0.02, np.percentile(np.abs(_lin(_bc2) - _want), 99)
assert np.percentile(np.abs(_r2 - (0.5 * _r[_in, 0] + 0.05)), 99) < 0.01
cyl.material_slots[0].material = _look
bake.bake_pbr(cyl, "//textures", size=256, samples=1)             # other size: other island spacing
cyl.data.uv_layers.active.data.foreach_get("uv", _uv2)
assert not np.array_equal(_uv, _uv2) and len(cyl.data.uv_layers) == 1
# the add-on bakes in a second Blender: maps and the PBR material come back, or nothing on cancel
scn.render.threads_mode, scn.render.threads = "FIXED", 2
job = bake.BakeJob([cyl], "//bg", 256, samples=1)
assert job.running() and cyl.material_slots[0].material is _look
_t0 = time.time()
while job.running():
    assert time.time() - _t0 < 300, job.tail
    time.sleep(0.2)
_res = job.finish()
assert job.done == ["Cyl"] and not job.failed, (job.failed, job.tail)
assert all(os.path.exists(p) for p in _res["Cyl"]["paths"].values()) and not os.path.exists(job.tmp)
assert _px("Cyl_basecolor", "bg", 256).shape == (256 * 256, 4)
job = bake.BakeJob([cyl], "//bg2", 256, samples=1)
job.cancel()
assert not job.running() and not os.path.exists(job.tmp) and not os.path.exists(bpy.path.abspath("//bg2/Cyl_normal.png"))
# a worker that cannot start leaves no temp copy of the .blend behind
_tmps = lambda: {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("slicefield_bake_")}
_before, _popen = _tmps(), bake.subprocess.Popen
def _no_worker(*a, **k): raise OSError("no worker")
bake.subprocess.Popen = _no_worker
try:
    bake.BakeJob([cyl], "//bg3", 256, samples=1)
    raise AssertionError("BakeJob started without its worker")
except OSError:
    pass
finally:
    bake.subprocess.Popen = _popen
assert _tmps() == _before, "a failed start left its temp copy"
# the operator's modal path (invoke, TIMER until done, Esc), with a stub window manager:
# background Blender has no window for the timer
_removed = []
class _WM:
    def event_timer_add(self, *a, **k): return "timer"
    def event_timer_remove(self, t): assert t == "timer"; _removed.append(t)
    def modal_handler_add(self, op): pass
class _WS:
    def status_text_set(self, text): self.text = text
class _Ev:
    def __init__(self, type, value="NOTHING"): self.type, self.value = type, value
class _Op:
    def __init__(self): self.reports = []
    def report(self, kind, msg): self.reports.append((sorted(kind)[0], msg))
for _k in ("_start", "_kw", "invoke", "modal", "cancel", "_status", "_end", "_report"):
    setattr(_Op, _k, A.FDMSF_OT_bake_pbr.__dict__[_k])
_ctx = type("C", (), dict(scene=scn, selected_objects=[cyl], mode="OBJECT", window=None,
                          window_manager=_WM(), workspace=_WS()))()
if "is_path_supports_blend_relative" in bpy.types.Property.bl_rna.properties:  # not in 4.2
    assert scn.fdm_sf.bl_rna.properties["bake_dir"].is_path_supports_blend_relative
scn.fdm_sf.bake_size, scn.fdm_sf.bake_dir = "1024", "//modal"
_op = _Op()
assert _op.invoke(_ctx, _Ev("LEFTMOUSE", "PRESS")) == {"RUNNING_MODAL"} and A.BAKE_JOB
assert not A.FDMSF_OT_bake_pbr.poll(_ctx), "a second bake while one runs"
assert _op.modal(_ctx, _Ev("MOUSEMOVE")) == {"PASS_THROUGH"}
assert _op.modal(_ctx, _Ev("A", "PRESS")) == {"RUNNING_MODAL"}      # edits wait
_t0, _seen = time.time(), set()
while (_ret := _op.modal(_ctx, _Ev("TIMER"))) == {"RUNNING_MODAL"}:
    assert time.time() - _t0 < 300
    _seen.add(A.BAKE_JOB.current)
    time.sleep(0.2)
assert _ret == {"FINISHED"} and A.BAKE_JOB is None and _ctx.workspace.text is None, _op.reports
assert any(c.startswith("Cyl: ") for c in _seen), _seen  # progress came through the log file
assert os.path.exists(bpy.path.abspath("//modal/Cyl_basecolor.png")), _op.reports
_op = _Op()
assert _op.invoke(_ctx, _Ev("LEFTMOUSE", "PRESS")) == {"RUNNING_MODAL"}
_tmp = A.BAKE_JOB.tmp
assert _op.modal(_ctx, _Ev("ESC", "PRESS")) == {"CANCELLED"} and A.BAKE_JOB is None
assert ("WARNING", "Bake cancelled") in _op.reports and not os.path.exists(_tmp)
# disabling the extension mid-slice and mid-bake stops the slice, kills the second Blender,
# removes the temp copy of the .blend (and its log) and the timers, and it can be enabled again
class _SOp(_Op): pass
for _k in ("_job", "invoke", "modal", "cancel", "_status", "_end", "_report"):
    setattr(_SOp, _k, A.FDMSF_OT_slice.__dict__[_k])
for o in bpy.data.objects: o.select_set(o is big)
bpy.context.view_layer.objects.active = big
_sctx = type("C", (), dict(scene=scn, selected_objects=[big], active_object=big, mode="OBJECT",
                           window=None, window_manager=_WM(), workspace=_WS(),
                           view_layer=bpy.context.view_layer))()
assert _SOp().invoke(_sctx, _Ev("LEFTMOUSE", "PRESS")) == {"RUNNING_MODAL"} and A.JOB
assert _SOp().modal(_sctx, _Ev("TIMER")) == {"RUNNING_MODAL"}
assert A.JOB.work is not None and not A.JOB.cancelled, "slice should be mid-object"
_removed.clear()
_bop = _Op()
scn.fdm_sf.bake_size, scn.fdm_sf.bake_dir = "1024", "//unreg"
assert _bop.invoke(_ctx, _Ev("LEFTMOUSE", "PRESS")) == {"RUNNING_MODAL"}
_bjob = A.BAKE_JOB
_proc, _btmp, _log = _bjob.proc, _bjob.tmp, _bjob.log
assert _bjob.running() and os.path.isdir(_btmp)
if not bpy.app.timers.is_registered(A._check_dirty):
    bpy.app.timers.register(A._check_dirty, first_interval=100.0)
bpy.app.handlers.load_post.remove(A._on_load)                # a handler already gone: no error
A.unregister()
assert A.JOB is None and A.BAKE_JOB is None
assert _log.closed and len(_removed) == 2, "worker log open or event timers not removed"
assert _proc.poll() is not None, "bake subprocess left running"
assert not os.path.exists(_btmp), "temp copy of the .blend left"
assert not bpy.app.timers.is_registered(A._check_dirty), "timer left registered"
assert "fdm_sf" not in big and core.fdm_material(big) is None, "cancelled slice left changes"
assert not hasattr(bpy.types.Scene, "fdm_sf")
assert core.phong_modifier(big) is None, "cancelled slice left a modifier"
A.register()
assert bpy.ops.fdm_sf.slice() == {"FINISHED"} and "fdm_sf" in big, "slice again after re-enable"
# The add-on's data-blocks are found by marker and type, not by name: a renamed or
# duplicated one is still found, a user's data-block of the same name is left alone, and a
# file saved before the Phong group / PBR material carried a marker still works.
_shared = core.find_settings_group()
assert _shared is not None and _shared.get("fdm_sf_settings")
_shared.name = "Renamed look"
_user = bpy.data.node_groups.new(core.SETTINGS_GROUP, "ShaderNodeTree")   # the user's own group
assert _user.name == core.SETTINGS_GROUP
assert core.find_settings_group() is _shared and core.settings_group() is _shared
_copy = _shared.copy()
assert core.find_settings_group() in (_shared, _copy) and _copy.get("fdm_sf_settings")
assert len(_user.interface.items_tree) == 0 and "fdm_sf_settings" not in _user
bpy.data.node_groups.remove(_copy)
_nsettings = len([g for g in bpy.data.node_groups if g.get("fdm_sf_settings")])
core.settings_group()
assert len([g for g in bpy.data.node_groups if g.get("fdm_sf_settings")]) == _nsettings
bpy.data.node_groups.remove(_user)
_shared.name = core.SETTINGS_GROUP
_phong = core.phong_node_group()
assert _phong.get("fdm_sf_phong") and core.phong_modifier(o2).node_group is _phong
_phong.name = "Renamed phong"
_user = bpy.data.node_groups.new(core.PHONG_GROUP, "ShaderNodeTree")   # same name, wrong type
assert core.phong_node_group() is _phong and core.phong_modifier(o2).node_group is _phong
assert core.find_data(bpy.data.node_groups, "GeometryNodeTree", "fdm_sf_unset", core.PHONG_GROUP) is None
assert "fdm_sf_unset" not in _user and len(_user.nodes) == 0
bpy.data.node_groups.remove(_user)
_phong.name = core.PHONG_GROUP
del _phong["fdm_sf_phong"]                                             # a file from 0.4.0
assert core.phong_modifier(o2).node_group is _phong and _phong["fdm_sf_phong"]
del _phong["fdm_sf_phong"]
assert core.phong_node_group() is _phong and _phong["fdm_sf_phong"]
_pbr.name = "Renamed PBR"
_user = bpy.data.materials.new("Cyl PBR")                                # the user's own material
if _user.node_tree is None: _user.use_nodes = True                       # 4.2; 5.x has a tree
_unodes = len(_user.node_tree.nodes)
assert bake.pbr_material(cyl, {}, bake.BAKE_UV) is _pbr and _pbr["fdm_sf_pbr"] is cyl
assert _user.name == "Cyl PBR" and len(_user.node_tree.nodes) == _unodes and "fdm_sf_pbr" not in _user
bpy.data.materials.remove(_user)
_pbr.name = "Cyl PBR"
del _pbr["fdm_sf_pbr"]                                                   # a file from 0.4.0
assert bake.pbr_material(cyl, {}, bake.BAKE_UV) is _pbr and _pbr["fdm_sf_pbr"] is cyl
cyl.name = "Cyl2"; _pbr.name = "Cyl2 PBR"                               # object and material renamed together
assert bake.pbr_material(cyl, {}, bake.BAKE_UV) is _pbr and _pbr["fdm_sf_pbr"] is cyl
_pbr.name = "Finished plastic"; cyl.name = "Part"                         # renamed apart, the name reused
_other = bpy.data.objects.new("Cyl", bpy.data.meshes.new("other"))
_pn = len(_pbr.node_tree.nodes)
_om = bake.pbr_material(_other, {}, bake.BAKE_UV)
assert _om is not _pbr and _om["fdm_sf_pbr"] is _other and len(_pbr.node_tree.nodes) == _pn
assert bake.pbr_material(cyl, {}, bake.BAKE_UV) is _pbr
bpy.data.materials.remove(_om); bpy.data.objects.remove(_other)
cyl.name = "Cyl"; _pbr.name = "Cyl PBR"
assert bake.pbr_material(cyl, {}, bake.BAKE_UV) is _pbr and _pbr["fdm_sf_pbr"] is cyl
print("ADDON-TEST OK", [ng.name for ng in bpy.data.node_groups if ng.get("fdm_sf_settings")])
A.unregister()
