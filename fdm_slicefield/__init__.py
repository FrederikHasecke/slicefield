"""FDM SliceField: N-panel (3D Viewport > Sidebar > FDM) for the slice-field material."""
import textwrap
import traceback

import bpy
from bpy.app.handlers import persistent

from . import core

# (panel title, setting keys, closed by default)
GROUPS = [
    ("Filament", ["color", "roughness", "subsurface"], False),
    ("Lines", ["line_width", "perimeters", "skin_angle"], False),
    ("Surface", ["relief", "layer_jitter", "road_jitter"], True),
]
LABELS = {
    "color": "Color", "roughness": "Roughness", "subsurface": "Subsurface",
    "line_width": "Line Width (mm)", "perimeters": "Perimeters",
    "skin_angle": "Top Infill Angle (°)", "relief": "Relief Strength",
    "layer_jitter": "Layer Jitter", "road_jitter": "Line Jitter",
}
HELP = {
    "layer_height": "Thickness of one printed layer, as set in your slicer (typ. 0.1-0.3 mm). "
                    "Spaces the wall lines and the steps on slopes.",
    "texel": "Grid size of the stored top/bottom outlines that place the perimeter lines. "
             "0.08 mm suits 0.4 mm nozzles; smaller is crisper in tight corners but slower "
             "and uses more memory.",
}

_dirty, STALE = set(), set()


def active_settings(context):
    obj = context.active_object
    if obj and obj.type == "MESH":
        ng = core.settings_of(core.fdm_material(obj))
        if ng:
            return ng
    return bpy.data.node_groups.get(core.SETTINGS_GROUP)


def _redraw():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _check_dirty():
    while _dirty:
        obj = bpy.data.objects.get(_dirty.pop())
        if obj and obj.type == "MESH":
            (STALE.add if core.is_stale(obj) else STALE.discard)(obj.name)
    _redraw()
    return None


@persistent
def _on_depsgraph(scene, depsgraph):
    for u in depsgraph.updates:
        if u.is_updated_geometry and isinstance(u.id, bpy.types.Object) and u.id.get("fdm_sf"):
            _dirty.add(u.id.original.name)
    if _dirty and not bpy.app.timers.is_registered(_check_dirty):
        bpy.app.timers.register(_check_dirty, first_interval=1.0)  # debounce edits


@persistent
def _on_load(_):
    _dirty.clear()
    STALE.clear()
    core.fix_loaded_fields()
    # The mesh may have been edited after slicing and saved like that: check once.
    _dirty.update(o.name for o in bpy.data.objects if o.type == "MESH" and o.get("fdm_sf"))
    if _dirty and not bpy.app.timers.is_registered(_check_dirty):
        bpy.app.timers.register(_check_dirty, first_interval=1.0)


def mm_per_unit(context):
    if context.scene.fdm_sf.units == "MM":
        return 1.0
    return core.scene_mm_per_unit()


def _diag_get(self):
    ng = active_settings(bpy.context)
    return bool(ng) and core.setting_socket(ng, "diagnostic").default_value > 0.5


def _diag_set(self, value):
    ng = active_settings(bpy.context)
    if ng:
        core.setting_socket(ng, "diagnostic").default_value = float(value)


class FDMSF_Props(bpy.types.PropertyGroup):
    units: bpy.props.EnumProperty(
        name="Model Units", default="SCENE",
        items=[("SCENE", "Scene Units", "Blender's unit scale (default scene: 1 unit = 1 m)"),
               ("MM", "1 Unit = 1 mm", "Millimetre data, e.g. an STL/3MF imported at scale 1: "
                                      "a 20 mm part is 20 units, shown as 20 m")],
        description="How long one Blender unit is on the printer (needs a re-slice)")
    layer_height: bpy.props.FloatProperty(
        name="Layer Height", default=core.LAYER_H, min=0.04, max=0.6, step=1, precision=3,
        description=HELP["layer_height"] + " Needs a re-slice")
    texel: bpy.props.FloatProperty(
        name="Resolution", default=core.TEXEL, min=0.03, max=0.3, step=1, precision=3,
        description=HELP["texel"] + " Needs a re-slice")
    storage: bpy.props.EnumProperty(
        name="Field Storage", default="PACK",
        items=[("PACK", "Packed in .blend", "Keep the field textures inside the .blend: "
                                            "the file can be shared or sent to a render farm as is"),
               ("EXTERNAL", "External EXR Files", "Write the field textures to "
                                                  "//slicefield_fields/ next to the .blend")],
        description="Where the slice-field textures are stored (applies on the next slice)")
    diagnostic: bpy.props.BoolProperty(
        name="Diagnostic View", get=_diag_get, set=_diag_set,
        description="Flat colours: red = wall, green = perimeter line, blue = outline map hit")


class FDMSF_OT_slice(bpy.types.Operator):
    bl_idname = "fdm_sf.slice"
    bl_label = "Slice & Apply"
    bl_description = ("Slice the selected meshes in their current print orientation and give "
                      "each a slice-field material. Moving/rotating afterwards is fine")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(o.type == "MESH" for o in context.selected_objects)

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        props = context.scene.fdm_sf
        objs = [o for o in context.selected_objects if o.type == "MESH"]
        shared = active_settings(context)
        wm = context.window_manager
        failed = []
        wm.progress_begin(0, len(objs))
        try:
            for i, obj in enumerate(objs):
                # One bad object must not cancel the rest: the ones already sliced
                # changed the file, and CANCELLED would leave them out of the undo step.
                try:
                    own = core.settings_of(core.fdm_material(obj))
                    core.apply_to(obj, h=props.layer_height, texel=props.texel,
                                  settings=own or shared, mm_per_unit=mm_per_unit(context),
                                  pack=props.storage == "PACK",
                                  progress=lambda f, i=i: wm.progress_update(i + f))
                    STALE.discard(obj.name)
                except Exception as e:
                    if not isinstance(e, RuntimeError):
                        traceback.print_exc()
                    failed.append(f"{obj.name}: {e}")
        finally:
            wm.progress_end()
        context.view_layer.update()
        _dirty.difference_update(o.name for o in objs)
        done = len(objs) - len(failed)
        for msg in failed:  # ERROR only when nothing was sliced: it raises in scripts
            self.report({"WARNING"} if done else {"ERROR"}, msg)
        if not done:
            return {"CANCELLED"}
        if props.storage == "EXTERNAL" and not bpy.data.filepath:
            self.report({"WARNING"}, "Unsaved file: field textures are in the temp folder. "
                                     "Save the .blend and slice again to keep them")
        elif not failed:
            self.report({"INFO"}, f"Sliced {done} object(s)")
        return {"FINISHED"}


def _preset_op(kind, presets):
    def execute(self, context):
        ng = active_settings(context)
        if ng is None:
            self.report({"ERROR"}, "Slice an object first")
            return {"CANCELLED"}
        for k, v in presets[self.preset].items():
            core.setting_socket(ng, k).default_value = v
        return {"FINISHED"}
    items = [(k, k.replace("_", " ").title(), "") for k in presets]
    return type(f"FDMSF_OT_{kind}_preset", (bpy.types.Operator,), {
        "bl_idname": f"fdm_sf.{kind}_preset", "bl_label": f"{kind.title()} Preset",
        "bl_options": {"REGISTER", "UNDO"},
        "__annotations__": {"preset": bpy.props.EnumProperty(name="Preset", items=items)},
        "execute": execute})


FDMSF_OT_filament_preset = _preset_op("filament", core.FILAMENT_PRESETS)


class FDMSF_OT_make_unique(bpy.types.Operator):
    bl_idname = "fdm_sf.make_unique"
    bl_label = "Make Settings Unique"
    bl_description = "Give the active object its own copy of the look settings"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == "MESH" and core.fdm_material(obj)

    def execute(self, context):
        obj = context.active_object
        mat = core.fdm_material(obj)
        ng = core.settings_of(mat)
        new = ng.copy()
        new.name = f"{core.SETTINGS_GROUP} - {obj.name}"
        for n in mat.node_tree.nodes:
            if n.bl_idname == "ShaderNodeGroup" and n.node_tree == ng:
                n.node_tree = new
        return {"FINISHED"}


class FDMSF_OT_remove(bpy.types.Operator):
    bl_idname = "fdm_sf.remove"
    bl_label = "Remove FDM Material"
    bl_description = ("Restore the selected objects' own materials and remove the FDM Phong "
                      "modifier")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(o.type == "MESH" and o.get("fdm_sf") for o in context.selected_objects)

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == "MESH" and o.get("fdm_sf")]
        for obj in objs:
            core.remove_from(obj)
            STALE.discard(obj.name)
        self.report({"INFO"}, f"Removed from {len(objs)} object(s)")
        return {"FINISHED"}


LARGE_FIELD_MB = 1000.0  # warn in the panel above this


def _fmt_mb(mb):
    return f"{mb / 1000:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB"


def _wrap(layout, context, text):
    col = layout.column(align=True)
    col.scale_y = 0.75
    for line in textwrap.wrap(text, max(24, int(context.region.width / 7.5))):
        col.label(text=line)


class FDMSF_PT_main(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "FDM"
    bl_label = "FDM SliceField"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        props = context.scene.fdm_sf
        obj = context.active_object

        layout.prop(props, "units")
        if obj and obj.type == "MESH":
            size_mm = max(obj.dimensions) * mm_per_unit(context)
            if props.units == "SCENE" and size_mm > 2000.0:
                box = layout.box()
                box.alert = True
                _wrap(box, context, f"{obj.name} would print {size_mm / 1000:.1f} m tall/wide. "
                                    "Millimetre data? Set Model Units to 1 Unit = 1 mm.")

        box = layout.box()
        box.label(text="Set before slicing", icon="MOD_LINEART")
        box.prop(props, "layer_height", text="Layer Height (mm)")
        _wrap(box, context, HELP["layer_height"])
        box.prop(props, "texel", text="Resolution (mm)")
        _wrap(box, context, HELP["texel"])
        box.prop(props, "storage", text="Storage")
        n = sum(o.type == "MESH" for o in context.selected_objects)
        layout.operator("fdm_sf.slice", text=f"Slice & Apply ({n})", icon="MOD_ARRAY")

        info = obj.get("fdm_sf") if obj else None
        if info:
            box = layout.box().column(align=True)
            row = box.row()
            row.label(text=f"{obj.name}: {info['h']:.2f} mm layers", icon="CHECKMARK")
            row.operator("fdm_sf.remove", text="", icon="X", emboss=False)
            # RAM once loaded. Before 0.3 the atlas had one channel, so Blender's
            # RGBA float32 copy took 8x the half-float size stored as atlas_mb.
            mem = info.get("mem_mb", info.get("atlas_mb", 0.0) * 8)
            box.label(text=f"{info['blocks']} blocks · {_fmt_mb(mem)} RAM · {info['seconds']} s")
            if "mem_mb" not in info:
                box.label(text="Older field format: slice again for 1/4 the memory", icon="INFO")
            if mem > LARGE_FIELD_MB:
                sub = box.column(align=True)
                sub.alert = True
                _wrap(sub, context, f"Large field ({_fmt_mb(mem)}). A coarser Resolution "
                                    "uses less: memory grows with 1/resolution².")
            if obj.name in STALE:
                box.alert = True
                box.label(text="Mesh changed: slice again", icon="ERROR")
            if abs(info["h"] - props.layer_height) > 1e-6:
                box.label(text="Layer height differs: slice again to apply", icon="INFO")
            if abs(info.get("mm_per_unit", 1000.0) - mm_per_unit(context)) > 1e-9:
                box.label(text="Model units differ: slice again to apply", icon="INFO")

        ng = active_settings(context)
        if ng:
            layout.operator_menu_enum("fdm_sf.filament_preset", "preset", text="Filament Preset")
            row = layout.row(align=True)
            row.label(text=ng.name, icon="NODETREE")
            row.operator("fdm_sf.make_unique", text="", icon="DUPLICATE")
            layout.prop(props, "diagnostic")


def _settings_panel(title, keys, closed):
    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        ng = active_settings(context)
        for k in keys:
            layout.prop(core.setting_socket(ng, k), "default_value", text=LABELS[k])
    return type(f"FDMSF_PT_{title.replace(' ', '_').lower()}", (bpy.types.Panel,), {
        "bl_space_type": "VIEW_3D", "bl_region_type": "UI", "bl_category": "FDM",
        "bl_parent_id": "FDMSF_PT_main", "bl_label": title,
        "bl_options": {"DEFAULT_CLOSED"} if closed else set(),
        "poll": classmethod(lambda cls, context: active_settings(context) is not None),
        "draw": draw})


classes = [FDMSF_Props, FDMSF_OT_slice, FDMSF_OT_filament_preset, FDMSF_OT_make_unique,
           FDMSF_OT_remove, FDMSF_PT_main] + [_settings_panel(*g) for g in GROUPS]


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.fdm_sf = bpy.props.PointerProperty(type=FDMSF_Props)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    bpy.app.handlers.load_post.append(_on_load)


def unregister():
    bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    bpy.app.handlers.load_post.remove(_on_load)
    del bpy.types.Scene.fdm_sf
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
