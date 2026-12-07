"""Build the SliceField asset library: SliceField.blend with the modifier and one material per
filament preset, marked as assets, plus the catalog definition file next to it.

    blender -b --factory-startup --python tools/build_library.py -- [--out out/library]
"""
import os

import bpy

from .look import LOOK_GROUP, look_group
from .nodes import DEFAULT_PRESET, FILAMENT_PRESETS, LABELS
from .outline import MODIFIER_GROUP, modifier_group

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREVIEWS = os.path.join(REPO, "library", "previews")
BLEND = "SliceField.blend"
AUTHOR = "Frederik Hasecke"
LICENSE = "CC0-1.0"
COPYRIGHT = "2026 Frederik Hasecke, dedicated to the public domain (CC0 1.0)"
# Catalog UUIDs stay fixed: users' files and the remote listing refer to them.
CATALOGS = (
    ("SliceField", "2f6a0c1e-5b7d-4c43-9a51-6f0e3f1c2d11"),
    ("SliceField/Filaments", "8d3b9e47-1c2a-4e6f-b0d8-35a7c9e1f402"),
)
CATS_FILE = "blender_assets.cats.txt"


def version():
    """The release version, kept in the extension manifest by release-please."""
    with open(os.path.join(REPO, "extension", "blender_manifest.toml")) as f:
        return next(l.split('"')[1] for l in f if l.startswith("version ="))


def material_name(preset):
    return f"SliceField {preset}"


def preset_material(look, preset):
    mat = bpy.data.materials.new(material_name(preset))
    if mat.node_tree is None:  # Blender < 5.0: node materials are opt-in
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    grp = nt.nodes.new("ShaderNodeGroup")
    grp.node_tree = look
    grp.width = 240
    for key, value in FILAMENT_PRESETS[preset].items():
        grp.inputs[LABELS[key]].default_value = value
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (340, 0)
    nt.links.new(grp.outputs["Shader"], out.inputs["Surface"])
    mat.diffuse_color = FILAMENT_PRESETS[preset]["color"]  # viewport Solid colour
    return mat


def mark(idblock, catalog, description, tags=()):
    idblock.asset_mark()
    meta = idblock.asset_data
    meta.catalog_id = dict(CATALOGS)[catalog]
    meta.description = description
    meta.author = AUTHOR
    meta.license = LICENSE
    meta.copyright = COPYRIGHT
    for t in tags:
        meta.tags.new(t)
    png = os.path.join(PREVIEWS, idblock.name + ".png")
    if os.path.exists(png):
        with bpy.context.temp_override(id=idblock):
            bpy.ops.ed.lib_id_load_custom_preview(filepath=png)


def write_catalogs(folder):
    lines = ["# This is an Asset Catalog Definition file for Blender.", "#",
             "# Empty lines and lines starting with `#` will be ignored.",
             "# The first non-ignored line should be the version indicator.",
             '# Other lines are of the format "UUID:catalog/path/for/assets:simple catalog name"',
             "", "VERSION 1", ""]
    lines += [f"{uuid}:{path}:{path.replace('/', '-')}" for path, uuid in CATALOGS]
    with open(os.path.join(folder, CATS_FILE), "w") as f:
        f.write("\n".join(lines) + "\n")


def build(folder):
    """Write folder/SliceField.blend and its catalog file; returns the .blend path."""
    os.makedirs(folder, exist_ok=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    look = look_group()
    mats = {p: preset_material(look, p) for p in FILAMENT_PRESETS}
    mod = modifier_group(mats[DEFAULT_PRESET])
    mark(mod, "SliceField",
         "Makes a mesh look FDM 3D printed: layer lines, perimeters and infill on flat tops, "
         "seams. Pick a filament material in the modifier. Built along the object's +Z from its "
         "lowest point, the layers stay on the part when it moves; the mesh's units in Model "
         f"Units. (SliceField {version()})",
         ("3D print", "FDM", "material"))
    for p, mat in mats.items():
        mark(mat, "SliceField/Filaments",
             f"{p} filament for the SliceField modifier: pick it in the modifier's Material field. "
             "Settings are on the material; outputs of the SliceField Look group work in any "
             "material.", ("3D print", "FDM", "filament", p))
    look.use_fake_user = False  # comes along with the materials
    write_catalogs(folder)
    path = os.path.join(folder, BLEND)
    bpy.ops.file.pack_all()  # remote libraries and the release download ship the .blend alone
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True)
    return path


def build_external(folder):
    """build() in a separate Blender process, so the open file stays as it is (dev tools)."""
    import subprocess
    subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1",
                    "--python", os.path.join(REPO, "tools", "build_library.py"), "--", "--out", folder],
                   check=True, capture_output=True)
    return os.path.join(folder, BLEND)


def load(path, names=(MODIFIER_GROUP,), materials=()):
    """Append assets from a built library (dev tools and tests; users drag the asset)."""
    with bpy.data.libraries.load(path, link=False, assets_only=True) as (src, dst):
        dst.node_groups = [n for n in names if n in src.node_groups]
        dst.materials = [m for m in materials if m in src.materials]
    return dst.node_groups, dst.materials


def apply(obj, path, preset=DEFAULT_PRESET):
    """Give obj the SliceField modifier with a preset material, as dragging the asset and
    picking a material does. Reuses what an earlier call appended."""
    ng = next((g for g in bpy.data.node_groups if g.name.startswith(MODIFIER_GROUP)
               and g.bl_idname == "GeometryNodeTree" and g.asset_data), None)
    mat = bpy.data.materials.get(material_name(preset))
    if ng is None or mat is None:
        groups, mats = load(path, (MODIFIER_GROUP,) if ng is None else (),
                            (material_name(preset),) if mat is None else ())
        ng = ng or groups[0]
        mat = mat or mats[0]
    mod = obj.modifiers.new(MODIFIER_GROUP, "NODES")
    mod.node_group = ng
    set_input(mod, "Material", mat)
    obj.update_tag()
    return mod, mat


def set_input(mod, name, value):
    """Set a Geometry Nodes modifier input (Blender 5.x keeps them under .properties). A menu
    input takes the item's name."""
    item = mod.node_group.interface.items_tree[name]
    if hasattr(mod, "properties"):
        getattr(mod.properties.inputs, item.identifier).value = value
    else:
        if item.socket_type == "NodeSocketMenu":  # stored as the item's identifier = its index
            switch = next(n for n in mod.node_group.nodes if n.bl_idname == "GeometryNodeMenuSwitch")
            value = [e.name for e in switch.enum_items].index(value)
        mod[item.identifier] = value


def look_of(mat):
    """The look group node in a SliceField material."""
    return next(n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeGroup"
                and n.node_tree and n.node_tree.name.startswith(LOOK_GROUP))
