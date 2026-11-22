"""Add-on end-to-end check (operators, shared/unique settings, re-slice, staleness).

    blender -b --factory-startup --python-exit-code 1 --python test_addon.py
Builds its own scene (a flat plate and a low-poly smooth sphere, in millimetres) and
saves it to a temp dir so the field EXRs have somewhere to go.
"""
import os, sys, tempfile, bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fdm_slicefield as A
from fdm_slicefield import core
A.register()
bpy.ops.wm.read_homefile(use_empty=True)
sc = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.6), scale=(20, 16, 1.2))
bpy.context.object.name = "Plate"
bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=8, location=(30, 0, 8))
bpy.context.object.name = "Sphere"
bpy.ops.object.shade_smooth()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "t.blend"))  # fields go next to it
names = ["Plate", "Sphere"]
bpy.ops.object.select_all(action="DESELECT")
for n in names: bpy.data.objects[n].select_set(True)
bpy.context.view_layer.objects.active = bpy.data.objects[names[0]]
sc.fdm_sf.units = "MM"
sc.fdm_sf.layer_height = 0.16
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
o1, o2 = (bpy.data.objects[n] for n in names)
g1, g2 = (core.settings_of(core.fdm_material(o)) for o in (o1, o2))
assert g1 is g2, "selection should share one settings group"
assert o1["fdm_sf"]["h"] == 0.16 and o1["fdm_sf"]["mm_per_unit"] == 1.0
assert o2.modifiers[-1].name == "FDM Phong", "smooth mesh should get the Phong modifier last"
A._check_dirty(); assert not A.STALE, A.STALE                 # material swap is not a mesh change
assert bpy.ops.fdm_sf.filament_preset(preset="PETG") == {"FINISHED"}
assert abs(core.setting_socket(g1, "roughness").default_value - 0.22) < 1e-6
assert bpy.ops.fdm_sf.make_unique() == {"FINISHED"}
assert core.settings_of(core.fdm_material(o1)) is not core.settings_of(core.fdm_material(o2))
# re-slice keeps the object's own group and does not pile up materials/images
nm, ni = len(bpy.data.materials), len(bpy.data.images)
assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
assert core.settings_of(core.fdm_material(o1)).name.endswith(o1.name)
assert (len(bpy.data.materials), len(bpy.data.images)) == (nm, ni), (nm, ni, len(bpy.data.materials), len(bpy.data.images))
# moving is fine, editing geometry is stale
o2.location.x += 0.01; bpy.context.view_layer.update(); A._check_dirty(); assert o2.name not in A.STALE
o2.data.vertices[0].co.z += 0.001; o2.data.update(); bpy.context.view_layer.update(); A._check_dirty()
assert o2.name in A.STALE, "geometry edit not detected"
print("ADDON-TEST OK", [ng.name for ng in bpy.data.node_groups if ng.get("fdm_sf_settings")])
A.unregister()
