"""SliceField: N-panel (3D Viewport > Sidebar > SliceField) for the slice-field material."""
import atexit
import math
import textwrap
import time
import traceback

import bpy
from bpy.app.handlers import persistent

from . import bake, core

# (panel title, setting keys, closed by default)
GROUPS = [
    ("Filament", ["color", "roughness", "metallic", "subsurface", "transmission"], False),
    ("Lines", ["line_width", "perimeters", "skin_angle"], False),
    ("Surface", ["relief", "layer_jitter", "road_jitter"], True),
    ("Filler", ["grain", "grain_size", "streak", "mottle", "glint"], True),
]
LABELS = {
    "color": "Color", "roughness": "Roughness", "subsurface": "Subsurface",
    "transmission": "Transmission", "metallic": "Metallic",
    "line_width": "Line Width (mm)", "perimeters": "Perimeters",
    "skin_angle": "Top Infill Angle (°)", "relief": "Relief Strength",
    "layer_jitter": "Layer Jitter", "road_jitter": "Line Jitter",
    "grain": "Particles", "grain_size": "Particle Size (mm)", "streak": "Fibre Streaks",
    "mottle": "Tone Variation", "glint": "Glints",
}
HELP = {
    "layer_height": "Thickness of one printed layer, as set in your slicer (typ. 0.1-0.3 mm). "
                    "Spaces the wall lines and the steps on slopes.",
    "texel": "Grid size of the stored top/bottom outlines that place the perimeter lines. "
             "0.08 mm suits 0.4 mm nozzles; smaller is crisper in tight corners but slower "
             "and uses more memory.",
    "seam": "Where each layer's loops start and end, as in your slicer. Walls get a small "
            "bulge (zit) there; None leaves the walls smooth.",
}

_dirty, STALE = set(), set()
_frames = {}  # scene name -> last frame seen by _on_depsgraph


def active_settings(context):
    obj = context.active_object
    if obj and obj.type == "MESH":
        ng = core.object_settings(obj)
        if ng:
            return ng
    return core.find_settings_group()


def _redraw(sidebar_only=False):
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type != "VIEW_3D":
                continue
            if not sidebar_only:
                area.tag_redraw()
                continue
            for region in area.regions:
                if region.type == "UI":
                    region.tag_redraw()


def _check_dirty():
    while _dirty:
        obj = bpy.data.objects.get(_dirty.pop())
        if obj and obj.type == "MESH":
            (STALE.add if core.is_stale(obj) else STALE.discard)(obj.name)
    _redraw()
    return None


@persistent
def _on_depsgraph(scene, depsgraph):
    # A frame change (playback, scrubbing, animation render) re-evaluates deformed
    # meshes every frame; that is animation, not an edit, so it is never checked.
    if core.SWAPPING:   # render settings applied temporarily by core.mesh_arrays
        return
    frame = _frames.get(scene.name)
    _frames[scene.name] = scene.frame_current
    if (frame is not None and frame != scene.frame_current) or bpy.app.is_job_running("RENDER"):
        return
    for u in depsgraph.updates:
        if u.is_updated_geometry and isinstance(u.id, bpy.types.Object) and u.id.get("fdm_sf"):
            _dirty.add(u.id.original.name)
    if _dirty and not bpy.app.timers.is_registered(_check_dirty):
        bpy.app.timers.register(_check_dirty, first_interval=1.0)  # debounce edits


@persistent
def _on_load(_):
    _dirty.clear()
    STALE.clear()
    _frames.clear()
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


# Newer Blenders warn when a path property without this option is set to a "//" path;
# 4.2 has no such option.
PATH_OPTIONS = ({"ANIMATABLE", "PATH_SUPPORTS_BLEND_RELATIVE"}
                if "is_path_supports_blend_relative" in bpy.types.Property.bl_rna.properties
                else {"ANIMATABLE"})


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
    seam: bpy.props.EnumProperty(
        name="Seam", default=core.SEAM,
        items=[("REAR", "Rear", "At the back (+Y) of each loop"),
               ("ALIGNED", "Aligned", "Lined up from layer to layer, in a sharp corner where "
                                      "there is one"),
               ("RANDOM", "Random", "A different place on every layer"),
               ("NONE", "None", "No seam: smooth walls, for renders that should not show it")],
        description=HELP["seam"] + " Needs a re-slice")
    storage: bpy.props.EnumProperty(
        name="Field Storage", default="PACK",
        items=[("PACK", "Packed in .blend", "Keep the field textures inside the .blend: "
                                            "the file can be shared or sent to a render farm as is"),
               ("EXTERNAL", "External EXR Files", "Write the field textures to "
                                                  "//slicefield_fields/ next to the .blend")],
        description="Where the slice-field textures are stored (applies on the next slice)")
    bake_size: bpy.props.EnumProperty(
        name="Size", default="2048",
        items=[(n, f"{n} px", "") for n in ("1024", "2048", "4096", "8192")],
        description="Width and height of each baked map")
    bake_samples: bpy.props.IntProperty(
        name="Samples", default=16, min=1, max=1024,
        description="Cycles samples per texel; more smooths the bead lines in each texel")
    bake_uv: bpy.props.EnumProperty(
        name="UV Map", default="NEW",
        items=[("NEW", "New (Smart UV Project)", f'Unwrap into a "{bake.BAKE_UV}" UV map; later '
                                                 "bakes at the same size reuse it"),
               ("ACTIVE", "Active UV Map", "Bake into the mesh's active UV map (no overlaps)")],
        description="Where the baked maps are laid out")
    bake_dir: bpy.props.StringProperty(
        name="Folder", default="//textures/", subtype="DIR_PATH", options=PATH_OPTIONS,
        description="Folder for the PNG maps (// is the .blend's folder)")
    bake_source: bpy.props.EnumProperty(
        name="Source", default="LOOK",
        items=[("LOOK", "SliceField Look", "The SliceField look as sliced, without your material "
                                           "edits"),
               ("MATERIAL", "Object's Materials", "What the object's material slots show: your "
                                                  "edits, mixes and paint over the look. Shaders "
                                                  "without base colour (Transparent, ...) bake "
                                                  "as black")],
        description="What to bake")
    bake_directx: bpy.props.BoolProperty(
        name="DirectX Normal Map", default=False,
        description="Also write <object>_normal_dx.png with Y flipped, for Unreal Engine")
    diagnostic: bpy.props.BoolProperty(
        name="Diagnostic View", get=_diag_get, set=_diag_set,
        description="Flat colours: red = wall, yellow = seam, green = perimeter line, "
                    "blue = outline map hit")


class SliceJob:
    """Slices objects one after another, all on the calling (main) thread: Python threads
    are not supported alongside Blender. step(budget) returns after about budget seconds
    of field building, so the modal operator can hand control back to Blender between
    calls."""

    def __init__(self, context, objs):
        props = context.scene.fdm_sf
        self.names = [o.name for o in objs]
        self.kw = dict(h=props.layer_height, texel=props.texel,
                       mm_per_unit=mm_per_unit(context), pack=props.storage == "PACK",
                       seam=props.seam)
        self.shared = active_settings(context)
        self.i, self.frac = 0, 0.0
        self.done, self.failed = [], []
        self.cancel = False  # Esc: the next step() drops the half-done object
        self.cancelled = False
        self.steps = self.work = None
        self.new_mod = False
        self.timer = None  # (window manager, event timer) of the operator, see _stop_jobs

    @property
    def progress(self):
        return (self.i + self.frac) / max(len(self.names), 1)

    @property
    def current(self):
        return self.names[self.i] if self.i < len(self.names) else ""

    def _abandon(self, obj, err):
        """Drop the half-done object: no material change, no new Phong modifier."""
        if self.work:
            self.work.close()
            self.work = None
        if self.steps:
            self.steps.close()
            self.steps = None
        mod = core.phong_modifier(obj) if obj else None
        if mod and self.new_mod:
            obj.modifiers.remove(mod)
        if err is not None:
            if not isinstance(err, RuntimeError):
                traceback.print_exception(err)
            self.failed.append(f"{self.current}: {err}")

    def _finish(self, result):
        obj = bpy.data.objects.get(self.current)
        self.work = None
        if isinstance(result, BaseException):
            self._abandon(obj, result)
        else:
            try:
                core.finish_steps(self.steps, result)
                self.done.append(self.current)
                STALE.discard(self.current)
            except Exception as e:
                self._abandon(obj, e)
        self.steps = None
        self.i += 1

    def _start(self):
        """Read the current object's mesh and set up its field steps; False if it failed."""
        obj = bpy.data.objects.get(self.current)
        self.frac = 0.0
        try:
            if obj is None:
                raise RuntimeError("object no longer exists")
            self.new_mod = core.phong_modifier(obj) is None
            own = core.object_settings(obj)
            self.steps = core.apply_steps(obj, settings=own or self.shared, **self.kw)
            self.work = core.fields_steps(*next(self.steps))
        except Exception as e:
            self._abandon(obj, e)
            self.i += 1
            return False
        return True

    def step(self, budget=None):
        """Advance the job for about budget seconds (None: to the end); True once every
        object is handled or it was cancelled."""
        end = None if budget is None else time.perf_counter() + budget
        while not (self.cancelled or self.cancel) and self.i < len(self.names):
            if self.work is None:  # reading the mesh is a step of its own
                if not self._start():
                    continue
            else:
                try:
                    self.frac = next(self.work)
                except StopIteration as done:
                    self._finish(done.value)
                except Exception as e:
                    self._finish(e)
            if end is not None and time.perf_counter() >= end:
                return False
        if self.cancel and self.work is not None:
            self._abandon(bpy.data.objects.get(self.current), None)
            self.i += 1
        self.cancelled = self.cancelled or self.cancel
        return True

    def stop(self):
        """Cancel and drop the half-done object."""
        self.cancel = True
        self.step()


JOB = None  # the running modal slice, for the panel
NAV_EVENTS = {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "MIDDLEMOUSE", "WHEELUPMOUSE",
              "WHEELDOWNMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM",
              "NDOF_MOTION"}


class FDMSF_OT_slice(bpy.types.Operator):
    bl_idname = "fdm_sf.slice"
    bl_label = "SliceField: Slice & Apply"
    bl_description = ("Slice the selected meshes in their current print orientation and give "
                      "each a slice-field material and an FDM Phong modifier (pinned last; "
                      "the material needs it for smooth shading). Moving/rotating afterwards "
                      "is fine. Esc cancels")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return JOB is None and any(o.type == "MESH" for o in context.selected_objects)

    def _job(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        return SliceJob(context, [o for o in context.selected_objects if o.type == "MESH"])

    def execute(self, context):  # scripts / redo: same job, synchronously
        job = self._job(context)
        job.step()
        return self._report(context, job)

    def invoke(self, context, event):
        global JOB
        JOB = self._job(context)
        wm = context.window_manager
        # shorter than step()'s budget, so the fields are built nearly all the time
        self._timer = wm.event_timer_add(0.01, window=context.window)
        JOB.timer = wm, self._timer
        wm.modal_handler_add(self)
        self._status(context)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC" and event.value == "PRESS":
            JOB.cancel = True
        elif event.type == "TIMER":
            if JOB.step(budget=0.02):
                return self._end(context)
            self._status(context)
        elif event.type in NAV_EVENTS:
            return {"PASS_THROUGH"}  # look around while it slices; edits wait
        return {"RUNNING_MODAL"}

    def cancel(self, context):  # Blender aborts the modal, e.g. on file load
        if JOB:
            JOB.stop()
            self._end(context)

    def _status(self, context):
        context.workspace.status_text_set(
            f"Slicing {JOB.current} ({JOB.i + 1}/{len(JOB.names)}): "
            f"{JOB.frac * 100:.0f}%   Esc: cancel")
        _redraw(sidebar_only=True)  # the progress bar; redrawing the viewport costs a frame

    def _end(self, context):
        global JOB
        job, JOB = JOB, None
        context.window_manager.event_timer_remove(self._timer)
        context.workspace.status_text_set(None)
        _redraw()
        return self._report(context, job)

    def _report(self, context, job):
        context.view_layer.update()
        _dirty.difference_update(job.done)
        n, done = len(job.names), len(job.done)
        for msg in job.failed:  # ERROR only when nothing was sliced: it raises in scripts
            self.report({"WARNING"} if done else {"ERROR"}, msg)
        if job.cancelled:
            self.report({"WARNING"}, f"Cancelled: sliced {done} of {n} object(s)")
        if not done:
            return {"CANCELLED"}
        if context.scene.fdm_sf.storage == "EXTERNAL" and not bpy.data.filepath:
            self.report({"WARNING"}, "Unsaved file: field textures are in the temp folder. "
                                     "Save the .blend and slice again to keep them")
        elif not (job.failed or job.cancelled):
            self.report({"INFO"}, f"Sliced {done} object(s)")
        return {"FINISHED"}


def _preset_op(kind, presets):
    def execute(self, context):
        ng = active_settings(context)
        if ng is None:
            self.report({"ERROR"}, "Slice an object first")
            return {"CANCELLED"}
        old_file = any(k not in ng.nodes for k in presets[self.preset])
        ng = core.settings_group(ng)  # files sliced before a setting existed lack it
        for k, v in presets[self.preset].items():
            core.setting_socket(ng, k).default_value = v
        if old_file:
            self.report({"INFO"}, "Slice again to apply the filler look to this material")
        return {"FINISHED"}
    items = [(k, k.replace("_", " ").title(), "") for k in presets]
    return type(f"FDMSF_OT_{kind}_preset", (bpy.types.Operator,), {
        "bl_idname": f"fdm_sf.{kind}_preset", "bl_label": f"SliceField: {kind.title()} Preset",
        "bl_options": {"REGISTER", "UNDO"},
        "__annotations__": {"preset": bpy.props.EnumProperty(name="Preset", items=items)},
        "execute": execute})


FDMSF_OT_filament_preset = _preset_op("filament", core.FILAMENT_PRESETS)


class FDMSF_OT_make_unique(bpy.types.Operator):
    bl_idname = "fdm_sf.make_unique"
    bl_label = "SliceField: Make Settings Unique"
    bl_description = "Give the active object its own copy of the look settings"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == "MESH" and core.object_settings(obj)

    def execute(self, context):
        obj = context.active_object
        core.own_group(obj)  # a Shift+D copy still shares the group that holds the settings
        ng = core.object_settings(obj)
        new = ng.copy()
        new.name = f"{core.SETTINGS_GROUP} - {obj.name}"
        for nt in core.node_trees(core.object_group(obj) or core.fdm_material(obj)):
            for n in core.group_nodes(nt, "fdm_sf_settings"):
                if n.node_tree == ng:
                    n.node_tree = new
        return {"FINISHED"}


class FDMSF_OT_remove(bpy.types.Operator):
    bl_idname = "fdm_sf.remove"
    bl_label = "SliceField: Remove Material"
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


TEXELS_PER_LAYER = 3  # fewer and the baked normal map loses the layer lines


BAKE_JOB = None  # the running background bake, for the panel


class FDMSF_OT_bake_pbr(bpy.types.Operator):
    bl_idname = "fdm_sf.bake_pbr"
    bl_label = "SliceField: Bake PBR Maps"
    bl_description = ("Bake the selected sliced objects into base colour, roughness, normal (and "
                      "metallic) PNG maps with Cycles, in a second Blender, and make a plain "
                      "<object> PBR material from them for export (glTF, FBX, USD). Esc cancels")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return JOB is None and BAKE_JOB is None and any(
            o.type == "MESH" and o.get("fdm_sf") for o in context.selected_objects)

    def _start(self, context):
        props = context.scene.fdm_sf
        if props.bake_dir.startswith("//") and not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend first, or pick an absolute folder")
            return None
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        return [o for o in context.selected_objects if o.type == "MESH" and o.get("fdm_sf")]

    def _kw(self, context):
        props = context.scene.fdm_sf
        return dict(size=int(props.bake_size), samples=props.bake_samples,
                    directx=props.bake_directx, uv=props.bake_uv, source=props.bake_source)

    def execute(self, context):  # scripts / redo: in this Blender, synchronously
        objs = self._start(context)
        if objs is None:
            return {"CANCELLED"}
        results, failed = {}, []
        for obj in objs:
            try:
                results[obj.name] = bake.bake_pbr(obj, context.scene.fdm_sf.bake_dir,
                                                  **self._kw(context))
            except Exception as e:
                if not isinstance(e, RuntimeError):
                    traceback.print_exception(e)
                failed.append(f"{obj.name}: {e}")
        return self._report(context, results, failed, cancelled=False)

    def invoke(self, context, event):
        global BAKE_JOB
        objs = self._start(context)
        if objs is None:
            return {"CANCELLED"}
        try:
            job = bake.BakeJob(objs, context.scene.fdm_sf.bake_dir, **self._kw(context))
        except Exception as e:  # saving the copy or starting the worker failed
            traceback.print_exception(e)
            self.report({"ERROR"}, f"Could not start the bake: {e}")
            return {"CANCELLED"}
        if job.proc is None:  # nothing could be baked
            return self._report(context, {}, job.failed, cancelled=False)
        BAKE_JOB = job
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.2, window=context.window)
        BAKE_JOB.timer = wm, self._timer
        wm.modal_handler_add(self)
        self._status(context)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC" and event.value == "PRESS":
            BAKE_JOB.cancel()
            return self._end(context, cancelled=True)
        if event.type == "TIMER":
            if not BAKE_JOB.running():
                return self._end(context, cancelled=False)
            self._status(context)
        elif event.type in NAV_EVENTS:
            return {"PASS_THROUGH"}  # look around while it bakes; edits wait
        return {"RUNNING_MODAL"}

    def cancel(self, context):  # Blender aborts the modal, e.g. on file load
        if BAKE_JOB:
            BAKE_JOB.cancel()
            self._end(context, cancelled=True)

    def _status(self, context):
        context.workspace.status_text_set(
            f"Baking {BAKE_JOB.current or 'starting'}: {BAKE_JOB.progress * 100:.0f}%   "
            "Esc: cancel")
        _redraw()

    def _end(self, context, cancelled):
        global BAKE_JOB
        job, BAKE_JOB = BAKE_JOB, None
        context.window_manager.event_timer_remove(self._timer)
        context.workspace.status_text_set(None)
        _redraw()
        results = {} if cancelled else job.finish()
        return self._report(context, results, job.failed, cancelled)

    def _report(self, context, results, failed, cancelled):
        for msg in failed:
            self.report({"WARNING"}, msg)
        size = int(context.scene.fdm_sf.bake_size)
        for name, res in results.items():
            if res["unsupported"]:
                self.report({"WARNING"}, f"{name}: baked as black (no base colour): "
                                         + ", ".join(res["unsupported"]))
            t, h = res["texel_mm"], bpy.data.objects[name]["fdm_sf"]["h"]
            if t and t > h / TEXELS_PER_LAYER:
                need = 1 << math.ceil(math.log2(size * t * TEXELS_PER_LAYER / h))
                fix = (f"{need} px would show them" if need <= 8192 else
                       "unwrap it with fewer islands and bake into the Active UV Map")
                self.report({"WARNING"}, f"{name}: {t:.3f} mm per texel, too coarse for "
                                         f"{h:.2f} mm layers; {fix}")
        if cancelled:
            self.report({"WARNING"}, "Bake cancelled")
            return {"CANCELLED"}
        if not results:
            self.report({"ERROR"}, "Nothing baked")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Baked to {context.scene.fdm_sf.bake_dir}: material(s) "
                              + ", ".join(f'"{n} PBR"' for n in results))
        return {"FINISHED"}


LARGE_FIELD_MB = 1000.0  # warn in the panel above this


def _fmt_mb(mb):
    return f"{mb / 1000:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB"


OVERSIZE_MM = 2000.0  # a part printing longer than this is almost certainly mm data


def _selected_meshes(context, active):
    objs = {o.name: o for o in context.selected_objects if o.type == "MESH"}
    if active and active.type == "MESH":
        objs[active.name] = active
    return list(objs.values())


class FDMSF_OT_use_mm(bpy.types.Operator):
    bl_idname = "fdm_sf.use_mm"
    bl_label = "SliceField: Use 1 Unit = 1 mm"
    bl_description = "Treat one Blender unit as 1 mm (STL/3MF imported at scale 1). Slice again to apply"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        context.scene.fdm_sf.units = "MM"
        return {"FINISHED"}


def _wrap(layout, context, text):
    col = layout.column(align=True)
    col.scale_y = 0.75
    for line in textwrap.wrap(text, max(24, int(context.region.width / 7.5))):
        col.label(text=line)


class FDMSF_PT_main(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "SliceField"
    bl_label = "SliceField"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        props = context.scene.fdm_sf
        obj = context.active_object

        layout.prop(props, "units")
        if props.units == "SCENE":
            big = max(_selected_meshes(context, obj),
                      key=lambda o: max(o.dimensions), default=None)
            if big and max(big.dimensions) * mm_per_unit(context) > OVERSIZE_MM:
                box = layout.box()
                box.alert = True
                _wrap(box, context, f"{big.name} would print "
                                    f"{max(big.dimensions) * mm_per_unit(context) / 1000:.1f} m "
                                    "tall/wide. Millimetre data, e.g. an STL/3MF imported at scale 1?")
                box.operator("fdm_sf.use_mm", text="Use 1 Unit = 1 mm")

        box = layout.box()
        box.label(text="Set before slicing", icon="MOD_LINEART")
        box.prop(props, "layer_height", text="Layer Height (mm)")
        box.prop(props, "texel", text="Resolution (mm)")
        box.prop(props, "seam")
        box.prop(props, "storage", text="Storage")
        if JOB:
            layout.progress(factor=JOB.progress, type="BAR",
                            text=f"{JOB.current} ({JOB.i + 1}/{len(JOB.names)}), Esc cancels")
        else:
            n = sum(o.type == "MESH" for o in context.selected_objects)
            layout.operator("fdm_sf.slice", text=f"Slice & Apply ({n})", icon="MOD_ARRAY")

        info = obj.get("fdm_sf") if obj else None
        if info:
            box = layout.box().column(align=True)
            row = box.row()
            row.label(text=f"{obj.name}: {info['h']:.2f} mm layers", icon="CHECKMARK")
            # No confirmation: Blender asks only for what Undo cannot restore, and this is undoable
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
            if info.get("seam") != props.seam:
                box.label(text="Seam differs: slice again to apply", icon="INFO")
            if abs(info.get("mm_per_unit", 1000.0) - mm_per_unit(context)) > 1e-9:
                box.label(text="Model units differ: slice again to apply", icon="INFO")

        ng = active_settings(context)
        if ng:
            _draw_look(layout, context, ng)


class FDMSF_PT_bake(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "SliceField"
    bl_parent_id = "FDMSF_PT_main"
    bl_label = "Export PBR Maps"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and bool(obj.get("fdm_sf"))

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        props = context.scene.fdm_sf
        for key in ("bake_source", "bake_size", "bake_samples", "bake_uv", "bake_dir",
                    "bake_directx"):
            layout.prop(props, key)
        if BAKE_JOB:
            layout.progress(factor=BAKE_JOB.progress, type="BAR",
                            text=f"{BAKE_JOB.current or 'Starting'}, Esc cancels")
        else:
            n = sum(o.type == "MESH" and bool(o.get("fdm_sf")) for o in context.selected_objects)
            layout.operator("fdm_sf.bake_pbr", text=f"Bake PBR Maps ({n})", icon="TEXTURE")
        _wrap(layout, context, 'Put the "<object> PBR" material in the slot before exporting.')


def _draw_look(layout, context, ng):
    layout.operator_menu_enum("fdm_sf.filament_preset", "preset", text="Filament Preset")
    row = layout.row(align=True)
    row.label(text=ng.name, icon="NODETREE")
    row.operator("fdm_sf.make_unique", text="", icon="DUPLICATE")
    layout.prop(context.scene.fdm_sf, "diagnostic")


class FDMSF_PT_material(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_context = "PROPERTIES", "WINDOW", "material"
    bl_label = "SliceField"

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "MESH" and core.object_settings(obj) is not None

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        obj = context.active_object
        _draw_look(layout, context, core.object_settings(obj))
        group = core.object_group(obj)
        if group:
            # The fields are in this object's coordinates: on another object they do not fit.
            _wrap(layout, context, f'Add > Group > "{group.name}" puts this look in any '
                                   f'material of {obj.name}: the full shader, or its normal, '
                                   'roughness, colour and masks.')
        else:
            layout.label(text="Slice again to get the node group", icon="INFO")


def present_settings(ng, keys):
    """The keys whose setting exists in this group; older files lack newer ones."""
    return [k for k in keys if k in ng.nodes]


VIEW3D_SPACE = {"bl_space_type": "VIEW_3D", "bl_region_type": "UI", "bl_category": "SliceField"}
MATERIAL_SPACE = {"bl_space_type": "PROPERTIES", "bl_region_type": "WINDOW", "bl_context": "material"}


def _settings_panel(title, keys, closed, parent="FDMSF_PT_main", space=VIEW3D_SPACE):
    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        ng = active_settings(context)
        shown = present_settings(ng, keys)
        for k in shown:
            layout.prop(core.setting_socket(ng, k), "default_value", text=LABELS[k])
        if len(shown) < len(keys):  # sliced before these settings existed
            layout.label(text="Slice again to enable", icon="INFO")
    prefix = "" if parent == "FDMSF_PT_main" else "material_"
    return type(f"FDMSF_PT_{prefix}{title.replace(' ', '_').lower()}", (bpy.types.Panel,), {
        **space, "bl_parent_id": parent, "bl_label": title,
        "bl_options": {"DEFAULT_CLOSED"} if closed else set(),
        "poll": classmethod(lambda cls, context: active_settings(context) is not None),
        "draw": draw})


classes = [FDMSF_Props, FDMSF_OT_slice, FDMSF_OT_filament_preset, FDMSF_OT_make_unique,
           FDMSF_OT_remove, FDMSF_OT_use_mm, FDMSF_OT_bake_pbr, FDMSF_PT_main,
           FDMSF_PT_material] + [
    _settings_panel(*g) for g in GROUPS] + [FDMSF_PT_bake] + [
    _settings_panel(*g, "FDMSF_PT_material", MATERIAL_SPACE) for g in GROUPS]


def _stop_jobs():
    """Stop a running slice and bake (second Blender, temp copy of the .blend and its log)
    and drop their event timers. Disabling the extension may not call the modal operators'
    cancel(), so unregister() does it here. On quit Blender calls cancel() first, and this
    finds nothing left to stop; the atexit hook is for an exit that skips both."""
    global JOB, BAKE_JOB
    job, bake_job, JOB, BAKE_JOB = JOB, BAKE_JOB, None, None
    for j in (job, bake_job):
        if j is not None and j.timer is not None:
            try:
                j.timer[0].event_timer_remove(j.timer[1])
            except Exception:  # window already gone
                pass
    if job is not None:
        job.stop()
    if bake_job is not None:
        bake_job.cancel()
    if job is not None or bake_job is not None:
        for ws in bpy.data.workspaces:
            ws.status_text_set(None)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.fdm_sf = bpy.props.PointerProperty(type=FDMSF_Props)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    bpy.app.handlers.load_post.append(_on_load)
    atexit.register(_stop_jobs)  # an exit without cancel()/unregister() must not orphan the bake


def unregister():
    for handlers, h in ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                        (bpy.app.handlers.load_post, _on_load)):
        if h in handlers:
            handlers.remove(h)
    _stop_jobs()  # after the handlers: stopping edits the scene, which must not queue a timer
    atexit.unregister(_stop_jobs)
    if bpy.app.timers.is_registered(_check_dirty):
        bpy.app.timers.unregister(_check_dirty)
    if hasattr(bpy.types.Scene, "fdm_sf"):
        del bpy.types.Scene.fdm_sf
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
