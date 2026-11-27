"""PBR export: bake a sliced object's look, or the materials it shows, into PNG maps that other
engines read (base colour, roughness, normal, and metallic when anything is metallic), plus a
plain "<object> PBR" material on them for the glTF, FBX and USD exporters.

Cycles has no base-colour pass, and its roughness pass averages in the diffuse closure as
roughness 1, so colour, roughness and metallic are baked through temporary copies of the
materials in which every BSDF is replaced by an Emission of that property. Mix Shader factors
stay, so a mix bakes as the same mix of the properties. The normal is Cycles' NORMAL pass of
the materials as they are (closure normals, averaged by weight).

The add-on bakes in a second Blender (worker()) on a saved copy of the file, so the UI stays
responsive and Esc can stop it; bake_pbr() bakes in this Blender, for scripts.
"""
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time

import numpy as np

from . import core

BAKE_UV = "SliceField Bake"
MAPS = ("basecolor", "roughness", "metallic", "normal")
SOURCES = ("LOOK", "MATERIAL")
MARGIN = 16  # px of bleed around each UV island, and the gap between islands

# Per BSDF: the input (or constant) that gives its base colour, roughness and metallic.
BSDF_INPUTS = {
    "ShaderNodeBsdfPrincipled": ("Base Color", "Roughness", "Metallic"),
    "ShaderNodeBsdfDiffuse": ("Color", 1.0, 0.0),
    "ShaderNodeBsdfGlossy": ("Color", "Roughness", 1.0),
    "ShaderNodeBsdfAnisotropic": ("Color", "Roughness", 1.0),
    "ShaderNodeBsdfMetallic": ("Base Color", "Roughness", 1.0),
    "ShaderNodeBsdfGlass": ("Color", "Roughness", 0.0),
    "ShaderNodeBsdfRefraction": ("Color", "Roughness", 0.0),
    "ShaderNodeBsdfTranslucent": ("Color", 1.0, 0.0),
    "ShaderNodeSubsurfaceScattering": ("Color", 1.0, 0.0),
    "ShaderNodeBsdfSheen": ("Color", 1.0, 0.0),
    "ShaderNodeBsdfToon": ("Color", 1.0, 0.0),
}
# Shader outputs that only combine or pass on other shaders: kept, their inputs are rewritten.
COMBINE = ("ShaderNodeMixShader", "ShaderNodeAddShader", "NodeReroute", "NodeGroupInput")
PROP = {"basecolor": 0, "roughness": 1, "metallic": 2}


def bake_uv(obj, margin):
    """The UV map to bake into: BAKE_UV, made with Smart UV Project, islands `margin` apart
    (fraction of the map). Later bakes at the same margin keep it, so earlier maps stay
    valid. It becomes the active map (exporters compute tangents from it); the render map,
    which image textures without a UV input read, stays as it was."""
    import bpy
    me = obj.data
    uv = me.uv_layers.get(BAKE_UV)
    if uv is None or me.get("fdm_sf_uv_margin") != margin:
        render = next((u.name for u in me.uv_layers if u.active_render), None)
        uv = uv or me.uv_layers.new(name=BAKE_UV)
        me.uv_layers.active = uv
        view_layer = bpy.context.view_layer
        prev_active = view_layer.objects.active
        # Edit mode takes every selected mesh along, whatever the context says: only obj.
        others = [o for o in view_layer.objects if o != obj and o.select_get()]
        was_selected = obj.select_get()
        sel = np.empty(len(me.polygons), bool)
        me.polygons.foreach_get("select", sel)
        try:
            for o in others:
                o.select_set(False)
            obj.select_set(True)
            view_layer.objects.active = obj
            with bpy.context.temp_override(active_object=obj, object=obj,
                                           selected_objects=[obj],
                                           selected_editable_objects=[obj]):
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                # correct_aspect would read the field atlas in the SliceField material
                bpy.ops.uv.smart_project(island_margin=margin, margin_method="FRACTION",
                                         area_weight=1.0, correct_aspect=False,
                                         scale_to_bounds=False)
                bpy.ops.object.mode_set(mode="OBJECT")
        finally:
            me.polygons.foreach_set("select", sel)
            for o in others:
                o.select_set(True)
            obj.select_set(was_selected)
            view_layer.objects.active = prev_active
        me["fdm_sf_uv_margin"] = margin
        if render is not None:  # a mesh without UVs gets ours as its render map too
            me.uv_layers[render].active_render = True
        uv = me.uv_layers[BAKE_UV]  # edit mode reallocates the layers: the old handle is gone
    me.uv_layers.active = uv
    return uv


def check(obj, uv="NEW"):
    """Raise RuntimeError if obj cannot be baked."""
    if not obj.get("fdm_sf") or core.object_group(obj) is None:
        raise RuntimeError("slice it first (files older than the look group: slice again)")
    if obj.library or obj.data.library or obj.override_library:
        raise RuntimeError("linked from a library; make it local first")
    if uv == "ACTIVE" and obj.data.uv_layers.active is None:
        raise RuntimeError("no UV map: use a new UV map")


def prepare(obj, size, uv="NEW"):
    """Check obj and give it the UV map to bake into; returns that map's name."""
    check(obj, uv)
    if uv == "ACTIVE":
        return obj.data.uv_layers.active.name
    # One margin between islands: each keeps half of it, enough for mipmaps, and the
    # 3DBenchy at 4096 px gets 0.046 mm texels instead of 0.074 mm with two.
    return bake_uv(obj, MARGIN / size).name


def texel_mm(obj, uv_name, size):
    """Mean texel edge on the print in mm, from the evaluated mesh: surface area over
    the area its UVs cover in a size x size image."""
    import bpy
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        me.calc_loop_triangles()
        uv = me.uv_layers.get(uv_name)
        if uv is None or not len(me.loop_triangles):
            return None
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        tv = np.empty(len(me.loop_triangles) * 3, np.int64)
        me.loop_triangles.foreach_get("vertices", tv)
        tl = np.empty(len(me.loop_triangles) * 3, np.int64)
        me.loop_triangles.foreach_get("loops", tl)
        st = np.empty(len(me.loops) * 2)
        uv.data.foreach_get("uv", st)
    finally:
        ev.to_mesh_clear()
    M = np.array(obj.matrix_world)[:3, :3] * obj["fdm_sf"]["mm_per_unit"]
    P = (co.reshape(-1, 3) @ M.T)[tv.reshape(-1, 3)]
    T = st.reshape(-1, 2)[tl.reshape(-1, 3)]
    area = 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1).sum()
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    uv_area = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum()
    return float(np.sqrt(area / (uv_area * size * size))) if uv_area > 0 else None


def srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def write_png(path, arr, bits):
    import OpenImageIO as oiio
    a = np.ascontiguousarray(np.flipud(np.clip(arr, 0.0, 1.0)).astype(np.float32))
    spec = oiio.ImageSpec(a.shape[1], a.shape[0], a.shape[2],
                          oiio.UINT16 if bits == 16 else oiio.UINT8)
    out = oiio.ImageOutput.create(path)
    if out is None or not out.open(path, spec) or not out.write_image(a):
        raise RuntimeError(f"could not write {path}: {oiio.geterror()}")
    out.close()


def map_paths(obj, out_dir):
    """PNG paths per map. "Part.001" and "Part_001" both clean to "Part_001": a short hash
    keeps them apart, as in core.field_paths."""
    import bpy
    stem = bpy.path.clean_name(obj.name)
    if stem != obj.name:
        stem += "_" + hashlib.blake2b(obj.name.encode(), digest_size=3).hexdigest()
    return {k: os.path.join(out_dir, f"{stem}_{k}.png") for k in MAPS + ("normal_dx",)}


# --- material rewrite -----------------------------------------------------------------

def _rewrite(nt, prop, groups, unknown):
    """Replace every shader node in nt (and copies of the groups it uses) by an Emission of
    its `prop`; Mix and Add Shader stay. Shaders without that property emit black; their
    node types go to `unknown` (plain Emission is left out: it is not a surface property)."""
    for node in list(nt.nodes):
        if node.bl_idname == "ShaderNodeGroup" and node.node_tree:
            if not any(s.type == "SHADER" for s in node.outputs):
                continue  # values only, e.g. the settings group
            key = node.node_tree.name
            if key not in groups:
                groups[key] = node.node_tree.copy()
                _rewrite(groups[key], prop, groups, unknown)
            node.node_tree = groups[key]
            continue
        outs = [s for s in node.outputs if s.type == "SHADER"]
        if not outs or node.bl_idname in COMBINE:
            continue
        spec = BSDF_INPUTS.get(node.bl_idname)
        src = spec[PROP[prop]] if spec else 0.0
        sock = node.inputs.get(src) if isinstance(src, str) else None
        if (spec is None or sock is None and isinstance(src, str)) \
                and node.bl_idname != "ShaderNodeEmission":
            unknown.add(node.bl_label or node.bl_idname)
        em = nt.nodes.new("ShaderNodeEmission")
        em.location = node.location
        col = em.inputs["Color"]
        if sock is None:
            col.default_value = (src, src, src, 1.0) if not isinstance(src, str) else (0, 0, 0, 1)
        else:
            if sock.is_linked:
                nt.links.new(sock.links[0].from_socket, col)
            elif sock.type == "RGBA":
                col.default_value = tuple(sock.default_value)
            else:
                col.default_value = (sock.default_value,) * 3 + (1.0,)
        for out in outs:
            for link in list(out.links):
                nt.links.new(em.outputs[0], link.to_socket)
        nt.nodes.remove(node)


def _trees(nt, seen=None):
    seen = set() if seen is None else seen
    if nt is None or nt.name in seen:
        return
    seen.add(nt.name)
    yield nt
    for n in nt.nodes:
        if n.bl_idname == "ShaderNodeGroup":
            yield from _trees(n.node_tree, seen)


def has_metallic(mats):
    """True if any of mats can bake a nonzero metallic map."""
    for m in mats:
        for nt in _trees(getattr(m, "node_tree", None)):
            for n in nt.nodes:
                spec = BSDF_INPUTS.get(n.bl_idname)
                if spec is None:
                    continue
                src = spec[PROP["metallic"]]
                if isinstance(src, str):
                    sock = n.inputs.get(src)
                    if sock is None:
                        continue
                    if sock.is_linked:
                        # the look feeds its Metallic setting: metallic only when that is
                        fs = sock.links[0].from_socket
                        st = getattr(fs.node, "node_tree", None)
                        if st is None or not st.get("fdm_sf_settings"):
                            return True
                        if core.setting_socket(st, fs.name).default_value > 0.0:
                            return True
                    elif sock.default_value > 0.0:
                        return True
                elif src > 0.0:
                    return True
    return False


def source_materials(obj, source):
    """The materials to bake, one per slot: the object's own, or ("LOOK") a temporary
    material showing only its look group. Returns (materials, temporary ones)."""
    if source == "LOOK":
        mat = core.build_material(f"{obj.name} look bake", core.object_group(obj))
        return [mat] * len(obj.material_slots), [mat]
    return [s.material for s in obj.material_slots], []


def _bake_copy(mat, prop, img, uv_name, groups, unknown):
    """A temporary copy of mat that bakes `prop` (or the normal, prop None) into img."""
    import bpy
    if mat is None:  # an empty slot renders as a grey default: bake it as one
        mat = bpy.data.materials.new("SliceField empty slot")
        if mat.node_tree is None:
            mat.use_nodes = True
        copy = mat
    else:
        copy = mat.copy()
        if copy.node_tree is None:  # a material without nodes: its viewport colour
            copy.use_nodes = True
    nt = copy.node_tree
    out = nt.get_output_node("CYCLES")
    if out is not None and out.inputs["Volume"].is_linked:
        nt.links.remove(out.inputs["Volume"].links[0])
    if prop is not None:
        _rewrite(nt, prop, groups, unknown)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.uv_map = uv_name
    nt.links.new(uvn.outputs[0], tex.inputs["Vector"])
    for n in nt.nodes:
        n.select = False
    tex.select = True
    nt.nodes.active = tex
    return copy


@contextlib.contextmanager
def _bake_scene(scene, samples):
    """Cycles with `samples`, viewed from above the surface, for the block; the scene's own
    settings come back after. The view matters for the look's reflection guard: it sees
    V = smooth normal, which matched renders of the look better than no guard."""
    cy, bk = scene.cycles, scene.render.bake
    saved = (scene.render.engine, cy.samples, cy.use_denoising, bk.view_from)
    scene.render.engine = "CYCLES"
    cy.samples, cy.use_denoising, bk.view_from = samples, False, "ABOVE_SURFACE"
    try:
        yield
    finally:
        scene.render.engine = saved[0]
        cy.samples, cy.use_denoising, bk.view_from = saved[1:]


def bake_maps(obj, out_dir, size, samples=16, directx=False, source="LOOK", uv_name=BAKE_UV,
              progress=None):
    """Bake obj into PNGs in out_dir (see the module docstring). progress(map, i, n) is called
    before each pass. The object's slots and the scene come back as they were. Returns
    (paths of the written maps, names of shader nodes baked as black)."""
    import bpy
    out_dir = bpy.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    every = map_paths(obj, out_dir)
    mats, temp = source_materials(obj, source)
    passes = [m for m in MAPS if m != "metallic" or has_metallic(mats)]
    img = bpy.data.images.new(f"{obj.name} bake", size, size, alpha=False, float_buffer=True,
                              is_data=True)
    saved = [(s.link, s.material) for s in obj.material_slots]
    buf = np.empty(size * size * 4, np.float32)
    paths, unknown = {}, set()
    try:
        with _bake_scene(bpy.context.scene, samples), \
                bpy.context.temp_override(active_object=obj, object=obj, selected_objects=[obj],
                                          selected_editable_objects=[obj]):
            for i, kind in enumerate(passes):
                if progress:
                    progress(kind, i, len(passes))
                prop = None if kind == "normal" else kind
                groups, copies = {}, {}
                try:
                    for slot, m in zip(obj.material_slots, mats):
                        key = m.name if m else None
                        if key not in copies:
                            copies[key] = _bake_copy(m, prop, img, uv_name, groups, unknown)
                        slot.material = copies[key]
                    bpy.ops.object.bake(type="NORMAL" if prop is None else "EMIT",
                                        normal_space="TANGENT", normal_r="POS_X",
                                        normal_g="POS_Y", normal_b="POS_Z", margin=MARGIN,
                                        margin_type="EXTEND", use_clear=True,
                                        use_selected_to_active=False, uv_layer=uv_name,
                                        target="IMAGE_TEXTURES")
                finally:
                    for slot, (link, m) in zip(obj.material_slots, saved):
                        slot.link, slot.material = link, m
                    for c in copies.values():
                        bpy.data.materials.remove(c)
                    for g in groups.values():
                        bpy.data.node_groups.remove(g)
                img.pixels.foreach_get(buf)
                rgb = buf.reshape(size, size, 4)[:, :, :3]
                paths[kind] = every[kind]
                if kind == "basecolor":
                    write_png(every[kind], srgb(rgb), 8)
                elif kind != "normal":
                    write_png(every[kind], rgb[:, :, :1], 8)
                else:
                    write_png(every[kind], rgb, 16)
                    if directx:
                        rgb[:, :, 1] = 1.0 - rgb[:, :, 1]
                        paths["normal_dx"] = every["normal_dx"]
                        write_png(every["normal_dx"], rgb, 16)
    finally:
        for m in temp:
            bpy.data.materials.remove(m)
        bpy.data.images.remove(img)
    return paths, sorted(unknown)


def pbr_material(obj, paths, uv_name):
    """<object> PBR: a Principled BSDF on the baked maps, which glTF, FBX and USD export as
    is. Subsurface and transmission are constant over the part: copied from the settings."""
    import bpy
    name = f"{obj.name} PBR"
    mat = core.find_data(bpy.data.materials, "Material", "fdm_sf_pbr", name, obj)
    if mat is None:
        mat = bpy.data.materials.new(name)
    mat["fdm_sf_pbr"] = obj  # its owner: a pointer survives renames of either, unlike a name
    mat.use_fake_user = True  # not in a slot yet: without it, saving the file drops it
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.uv_map = uv_name
    uvn.location = (-900, 0)
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.uv_map = uv_name
    nm.location = (-250, -650)
    nt.links.new(nm.outputs[0], bsdf.inputs["Normal"])
    dst = {"basecolor": bsdf.inputs["Base Color"], "roughness": bsdf.inputs["Roughness"],
           "metallic": bsdf.inputs["Metallic"], "normal": nm.inputs["Color"]}
    for i, kind in enumerate(k for k in MAPS if k in paths):
        img = bpy.data.images.load(paths[kind], check_existing=True)
        img.reload()
        img.colorspace_settings.is_data = kind != "basecolor"
        if bpy.data.filepath:
            try:
                img.filepath = bpy.path.relpath(paths[kind])
            except ValueError:  # another drive on Windows
                pass
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.location = (-600, 300 - i * 300)
        nt.links.new(uvn.outputs[0], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Color"], dst[kind])
    settings = core.object_settings(obj)
    if settings:
        for key, sock in (("subsurface", "Subsurface Weight"),
                          ("transmission", "Transmission Weight")):
            if key in settings.nodes:
                bsdf.inputs[sock].default_value = core.setting_socket(settings, key).default_value
        bsdf.inputs["Subsurface Radius"].default_value = (1.0, 1.0, 1.0)
        bsdf.inputs["Subsurface Scale"].default_value = (core.SUBSURFACE_MM
                                                         / obj["fdm_sf"]["mm_per_unit"])
    return mat


def bake_pbr(obj, out_dir, size=2048, samples=16, directx=False, uv="NEW", source="LOOK"):
    """Bake obj in this Blender: PNG maps <name>_basecolor (sRGB), _roughness, _metallic (only
    if anything is metallic; 8 bit) and _normal (tangent space, 16 bit, OpenGL Y+ as in
    Blender, glTF, Unity and Godot; directx also writes _normal_dx, Y-, for Unreal), and the
    "<name> PBR" material. source "LOOK" bakes the look group, "MATERIAL" the materials in
    obj's slots (mixes, paint over the look, ...). uv "NEW" bakes into BAKE_UV (Smart UV
    Project, redone when the size changes), "ACTIVE" into the active UV map.
    Returns dict(paths, material, texel_mm, seconds, unsupported)."""
    t0 = time.time()
    uv_name = prepare(obj, size, uv)
    paths, unknown = bake_maps(obj, out_dir, size, samples, directx, source, uv_name)
    res = dict(paths=paths, material=pbr_material(obj, paths, uv_name),
               texel_mm=texel_mm(obj, uv_name, size), seconds=round(time.time() - t0, 1),
               unsupported=unknown)
    return res


# --- background bake ------------------------------------------------------------------

TAG = "SLICEFIELD_BAKE "


def worker(argv):
    """Entry point of the worker Blender (see BakeJob): bake each object of the job in the
    file it was started on, printing TAG + JSON lines for progress and results."""
    job = json.loads(argv[argv.index("--") + 1])
    import bpy
    if job.get("device"):  # this Blender's Cycles devices, which may not be saved in the prefs
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = job["device"]["type"]
        prefs.get_devices_for_type(job["device"]["type"])
        for d in prefs.devices:
            d.use = d.id in job["device"]["ids"]
    for name, uv_name in job["objects"]:
        def tick(kind, i, n):
            print(TAG + json.dumps({"object": name, "map": kind, "i": i, "n": n}), flush=True)
        try:
            paths, unknown = bake_maps(bpy.data.objects[name], job["out_dir"], job["size"],
                                       job["samples"], job["directx"], job["source"], uv_name,
                                       progress=tick)
            msg = {"object": name, "paths": paths, "unsupported": unknown}
        except Exception as e:
            msg = {"object": name, "error": f"{type(e).__name__}: {e}"}
        print(TAG + json.dumps(msg), flush=True)


class BakeJob:
    """Bakes objects in a second Blender on a saved copy of the file, so this one stays
    responsive and the bake can be stopped. The UV maps are made here first; the PBR
    materials are made here when the maps are back."""

    def __init__(self, objs, out_dir, size, samples=16, directx=False, uv="NEW",
                 source="LOOK"):
        import bpy
        import tempfile
        self.size, self.done, self.failed, self.results = size, [], [], {}
        self.uv, todo = {}, []
        for obj in objs:
            try:
                self.uv[obj.name] = prepare(obj, size, uv)
                todo.append(obj.name)
            except Exception as e:
                self.failed.append(f"{obj.name}: {e}")
        self.names = todo
        self.step, self.steps, self.current = 0, max(len(todo), 1), ""
        self.tail, self.proc, self.log, self.timer = [], None, None, None
        if not todo:
            return
        self.tmp = tempfile.mkdtemp(prefix="slicefield_bake_")
        try:
            self._launch(bpy, out_dir, size, samples, directx, source)
        except BaseException:  # saving the copy or starting the worker failed: leave nothing
            if self.proc is not None:
                self.proc.kill()
                self.proc.wait()
                self.proc = None
            self._cleanup()
            raise

    def _launch(self, bpy, out_dir, size, samples, directx, source):
        """Save the copy of the file into self.tmp and start the worker Blender on it."""
        blend = os.path.join(self.tmp, "bake.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend, copy=True)
        code = ("import importlib, sys\n"
                f"importlib.import_module({__package__ + '.bake'!r}).worker(sys.argv)\n")
        job = dict(objects=[(n, self.uv[n]) for n in self.names],
                   out_dir=bpy.path.abspath(out_dir),
                   size=size, samples=samples, directx=directx, source=source, device=None)
        cycles = bpy.context.preferences.addons.get("cycles")
        if cycles and cycles.preferences.compute_device_type != "NONE":
            p = cycles.preferences
            job["device"] = dict(type=p.compute_device_type,
                                 ids=[d.id for d in p.devices if d.use])
        # the worker sees the same Python environment as this Blender (dev runs set PYTHONPATH)
        env_flag = [] if sys.flags.ignore_environment else ["--python-use-system-env"]
        # The worker writes to a file that running() reads on the operator's timer: a pipe
        # would need a reader thread, and Python threads are not supported alongside Blender.
        log = os.path.join(self.tmp, "worker.log")
        with open(log, "w") as out:
            self.proc = subprocess.Popen(
                [bpy.app.binary_path, *env_flag, "--threads",
                 str(bpy.context.scene.render.threads), "-b", blend, "--python-exit-code", "1",
                 "--python-expr", code, "--", json.dumps(job)],
                stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.log, self.partial = open(log, encoding="utf-8", errors="replace"), ""

    def _read(self):
        """Handle the lines the worker has finished writing since the last call."""
        if self.log is None:
            return
        lines = (self.partial + self.log.read()).split("\n")
        self.partial = lines.pop()
        for line in lines:
            if not line.startswith(TAG):
                self.tail = (self.tail + [line.rstrip()])[-20:]
                continue
            msg = json.loads(line[len(TAG):])
            if "map" in msg:
                self.current = f"{msg['object']}: {msg['map']}"
                self.steps = max(self.steps, len(self.names) * msg["n"])
                self.step = self.names.index(msg["object"]) * msg["n"] + msg["i"]
            else:
                self.results[msg["object"]] = msg

    @property
    def progress(self):
        return self.step / self.steps

    def running(self):
        self._read()
        return self.proc is not None and self.proc.poll() is None

    def finish(self):
        """After the worker exits: make the PBR materials. Returns {name: result} like
        bake_pbr's, without "seconds"; failures go to self.failed."""
        import bpy
        if self.proc is not None:
            self.proc.wait()
            self._read()
            self._cleanup()
        out = {}
        for name in self.names:
            msg, obj = self.results.get(name), bpy.data.objects.get(name)
            if msg is None:
                last = next((t for t in reversed(self.tail) if t.strip()), "no output")
                self.failed.append(f"{name}: the bake stopped ({last})")
            elif "error" in msg:
                self.failed.append(f"{name}: {msg['error']}")
            elif obj is None:
                self.failed.append(f"{name}: object no longer exists")
            else:
                out[name] = dict(paths=msg["paths"], unsupported=msg["unsupported"],
                                 material=pbr_material(obj, msg["paths"], self.uv[name]),
                                 texel_mm=texel_mm(obj, self.uv[name], self.size))
                self.done.append(name)
        return out

    def cancel(self):
        if self.running():
            self.proc.kill()
        if self.proc is not None:
            self.proc.wait()
            self._cleanup()

    def _cleanup(self):
        import shutil
        if self.log is not None:
            self.log.close()  # Windows cannot delete an open file
            self.log = None
        shutil.rmtree(self.tmp, ignore_errors=True)
