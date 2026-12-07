"""The SliceField modifier: a Geometry Nodes group that prepares a mesh for the look.

It stores, on every flat face, the outline segments of that face's layer nearest to it
(split to SPLIT_MM first, so a few segments per face cover it), the part's centre for the
seam and its lowest point (the bed), and the per-corner Phong data; it marks the outline edges
sharp and assigns the material. Works in object space (build direction = local +Z) and
reads nothing of the object's transform, so moving or animating the object never re-runs it.
"""
import bpy

from .nodes import (AUTO_CODE, AUTO_LEVELS, AUTO_STEP, CONVEX_MIN, FLAT_ATTR, FLAT_NZ, MAX_LEVEL, NCAND, PHONG_ATTRS,
                    SPLIT_DIV, SPLIT_MM, UNITS, ZSEP, layout)

MODIFIER_GROUP = "SliceField"


def _in(n, name):
    return next(s for s in n.inputs if s.name == name and s.enabled)


def _out(n, name):
    return next(s for s in n.outputs if s.name == name and s.enabled)


def modifier_group(material):
    """Build the modifier group (a new one each call); material is the default it assigns."""
    ng = bpy.data.node_groups.new(MODIFIER_GROUP, "GeometryNodeTree")
    ng.is_modifier = True
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    mat_in = ng.interface.new_socket("Material", in_out="INPUT", socket_type="NodeSocketMaterial")
    mat_in.default_value = material
    ng.interface.new_socket("Model Units", in_out="INPUT", socket_type="NodeSocketMenu")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links

    def node(kind, **props):
        n = N.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def feed(sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            L.new(v, sock)
        else:
            sock.default_value = v

    def math_(op, a, b=0.0, c=None):
        n = node("ShaderNodeMath", operation=op)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                feed(n.inputs[i], v)
        return n.outputs[0]

    def vmath(op, a, b):
        n = node("ShaderNodeVectorMath", operation=op)
        feed(n.inputs[0], a)
        feed(n.inputs[1], b)
        return n.outputs["Value" if op in ("DISTANCE", "DOT_PRODUCT", "LENGTH") else "Vector"]

    def on_domain(domain, dtype, v):
        n = node("GeometryNodeFieldOnDomain", domain=domain, data_type=dtype)
        feed(_in(n, "Value"), v)
        return _out(n, "Value")

    def sample_index(geo, dtype, domain, value, index):
        n = node("GeometryNodeSampleIndex", data_type=dtype, domain=domain)
        feed(n.inputs["Geometry"], geo)
        feed(_in(n, "Value"), value)
        feed(n.inputs["Index"], index)
        return _out(n, "Value")

    def separate(geo, domain, sel):
        n = node("GeometryNodeSeparateGeometry", domain=domain)
        feed(n.inputs["Geometry"], geo)
        feed(n.inputs["Selection"], sel)
        return n.outputs["Selection"], n.outputs["Inverted"]

    def store(geo, name, dtype, domain, v):
        n = node("GeometryNodeStoreNamedAttribute", data_type=dtype, domain=domain)
        feed(n.inputs["Geometry"], geo)
        n.inputs["Name"].default_value = name
        feed(_in(n, "Value"), v)
        return n.outputs["Geometry"]

    gi = node("NodeGroupInput")
    # Object space, and no driver: the modifier depends on the mesh alone, so moving or
    # animating the object never re-runs it (any driver on the group would, every frame).
    W = gi.outputs["Geometry"]
    bb = node("GeometryNodeBoundBox")
    feed(bb.inputs[0], W)
    ext = node("ShaderNodeSeparateXYZ")
    L.new(vmath("SUBTRACT", bb.outputs["Max"], bb.outputs["Min"]), ext.inputs[0])
    size = math_("MAXIMUM", math_("MAXIMUM", ext.outputs[0], ext.outputs[1]), ext.outputs[2])

    # Model Units, as far as it is known without the scene and the object's scale: mm per
    # unit for a fixed unit, 0 for Scene Units, and for Auto AUTO_CODE + the part's extents per
    # axis in object units (nodes.auto_code). The shader resolves 0 and Auto with the scene's unit scale and the
    # object's scale (nodes.FLAT_ATTR).
    auto = AUTO_CODE
    for i, e in enumerate((ext.outputs[0], ext.outputs[1], ext.outputs[2])):
        q = math_("ROUND", math_("MULTIPLY", math_("LOGARITHM", math_("MAXIMUM", e, 2.0 ** -16), 2.0), AUTO_STEP))
        q = math_("MINIMUM", math_("ADD", q, AUTO_LEVELS // 2), AUTO_LEVELS - 1)
        auto = math_("ADD", auto, math_("MULTIPLY", q, float(AUTO_LEVELS ** i)))
    menu = node("GeometryNodeMenuSwitch", data_type="FLOAT")
    # Rename the two default items and append the rest, so item identifiers follow menu order
    # (library.set_input relies on it where Blender 4.2 does not expose them).
    for i, (name, mm) in enumerate(UNITS):
        item = menu.enum_items[i] if i < len(menu.enum_items) else menu.enum_items.new(name)
        item.name = name
        feed(_in(menu, name), auto if name == "Auto" else mm or 0.0)
    L.new(gi.outputs["Model Units"], menu.inputs["Menu"])
    ng.interface.items_tree["Model Units"].default_value = "Auto"
    units = menu.outputs[0]
    # Split size in object units (the object's scale is unknown here): SPLIT_MM in the fixed
    # unit; otherwise in mm for a part larger than 1 unit, else in metres. Kept within
    # 1/SPLIT_DIV of the part's size, so a wrong guess (object scale, cm or inch scenes)
    # costs or loses little.
    fixed = math_("MULTIPLY", math_("GREATER_THAN", units, 0.0), math_("LESS_THAN", units, AUTO_CODE * 0.5))
    big = math_("GREATER_THAN", size, 1.0)
    guess = math_("ADD", big, math_("MULTIPLY", math_("SUBTRACT", 1.0, big), 1000.0))
    mm_split = math_("ADD", math_("MULTIPLY", fixed, units),
                     math_("MULTIPLY", math_("SUBTRACT", 1.0, fixed), guess))
    split = math_("DIVIDE", SPLIT_MM, mm_split)
    split = math_("MINIMUM", math_("MAXIMUM", split, math_("DIVIDE", size, SPLIT_DIV[1])),
                  math_("DIVIDE", size, SPLIT_DIV[0]))

    # Weld coincident vertices first (an STL imported without merging), so only the part's own
    # boundary is open. Open edges are marked sharp before, so the part shades as it did.
    seams = node("GeometryNodeSetShadeSmooth", domain="EDGE")
    feed(seams.inputs["Geometry"], W)
    was_open = math_("LESS_THAN", node("GeometryNodeInputMeshEdgeNeighbors").outputs["Face Count"], 1.5)
    feed(seams.inputs["Selection"], was_open)
    seams.inputs["Shade Smooth"].default_value = False
    weld = node("GeometryNodeMergeByDistance")
    feed(weld.inputs["Geometry"], seams.outputs[0])
    feed(weld.inputs["Selection"], math_("GREATER_THAN", on_domain("POINT", "FLOAT", was_open), 0.0))
    feed(weld.inputs["Distance"], math_("MULTIPLY", split, 1e-5))
    # Both copy the mesh, even with nothing selected: skip them on a closed part.
    any_open = node("GeometryNodeAttributeStatistic", data_type="FLOAT", domain="EDGE")
    feed(any_open.inputs["Geometry"], W)
    feed(any_open.inputs["Attribute"], was_open)
    sw = node("GeometryNodeSwitch", input_type="GEOMETRY")
    feed(_in(sw, "Switch"), math_("GREATER_THAN", any_open.outputs["Max"], 0.5))
    feed(_in(sw, "False"), W)
    feed(_in(sw, "True"), weld.outputs[0])
    W = _out(sw, "Output")

    nz = node("ShaderNodeSeparateXYZ")
    L.new(node("GeometryNodeInputNormal").outputs[0], nz.inputs[0])
    flat = math_("GREATER_THAN", math_("ABSOLUTE", nz.outputs[2]), FLAT_NZ)

    # Outline: edges of flat faces that turn convex (or are open). A concave edge, such as
    # the foot of a boss on a top face, is not on the layer's outline.
    touches_flat = math_("GREATER_THAN", on_domain("FACE", "FLOAT", flat), 0.01)
    ea, en = node("GeometryNodeInputMeshEdgeAngle"), node("GeometryNodeInputMeshEdgeNeighbors")
    convex = math_("GREATER_THAN", ea.outputs["Signed Angle"], CONVEX_MIN)
    open_ = math_("LESS_THAN", en.outputs["Face Count"], 1.5)
    is_outline = math_("GREATER_THAN", math_("MULTIPLY", touches_flat, math_("MAXIMUM", convex, open_)), 0.5)
    O, _ = separate(W, "EDGE", is_outline)
    # Outline edges shade sharp: splitting the flat faces adds rim vertices only the flat side
    # has, and on a smooth-shaded mesh their normals would alternate with the shared ones.
    sharp = node("GeometryNodeSetShadeSmooth", domain="EDGE")
    feed(sharp.inputs["Geometry"], W)
    feed(sharp.inputs["Selection"], is_outline)
    sharp.inputs["Shade Smooth"].default_value = False
    W = sharp.outputs[0]

    # Split each flat triangle 4**k ways, k from its longest edge (picked by Corners of Face).
    F, R = separate(W, "FACE", flat)
    tri = node("GeometryNodeTriangulate")
    feed(tri.inputs["Mesh"], F)
    Ft = tri.outputs[0]
    ev = node("GeometryNodeInputMeshEdgeVertices")
    elen = vmath("DISTANCE", ev.outputs["Position 1"], ev.outputs["Position 2"])
    eoc = node("GeometryNodeEdgesOfCorner")
    clen = sample_index(Ft, "FLOAT", "EDGE", elen, eoc.outputs["Next Edge Index"])
    fidx = node("GeometryNodeInputIndex").outputs[0]
    tot = node("GeometryNodeCornersOfFace")
    feed(tot.inputs["Face Index"], fidx)
    cof = node("GeometryNodeCornersOfFace")
    feed(cof.inputs["Face Index"], fidx)
    feed(cof.inputs["Weights"], clen)
    feed(cof.inputs["Sort Index"], math_("SUBTRACT", tot.outputs["Total"], 1.0))
    longest = sample_index(Ft, "FLOAT", "CORNER", clen, cof.outputs["Corner Index"])
    ratio = math_("MAXIMUM", math_("DIVIDE", longest, split), 1.0)
    level = math_("MINIMUM", math_("CEIL", math_("LOGARITHM", ratio, 2.0)), float(MAX_LEVEL))
    join = node("GeometryNodeJoinGeometry")
    for k in range(MAX_LEVEL + 1):
        part, _ = separate(Ft, "FACE", math_("COMPARE", level, float(k), 0.5))
        sub = node("GeometryNodeSubdivideMesh")
        feed(sub.inputs["Mesh"], part)
        sub.inputs["Level"].default_value = k
        L.new(sub.outputs[0], join.inputs[0])
    Fs = join.outputs[0]

    # Per face: the outline edges nearest its centre and first corners, at its own height
    # (Z stretched by ZSEP, so outlines of other layers never win).
    pos = node("GeometryNodeInputPosition").outputs[0]
    samples = [on_domain("FACE", "FLOAT_VECTOR", pos)]
    for i in range(NCAND - 1):
        c = node("GeometryNodeCornersOfFace")
        feed(c.inputs["Face Index"], fidx)
        c.inputs["Sort Index"].default_value = i
        voc = node("GeometryNodeVertexOfCorner")
        L.new(c.outputs["Corner Index"], voc.inputs[0])
        samples.append(sample_index(Fs, "FLOAT_VECTOR", "POINT", pos, voc.outputs[0]))
    Oz = node("GeometryNodeTransform")
    feed(Oz.inputs["Geometry"], O)
    Oz.inputs["Scale"].default_value = (1.0, 1.0, ZSEP)
    out = Fs
    for i, p in enumerate(samples):
        sn = node("GeometryNodeSampleNearest", domain="EDGE")
        feed(sn.inputs["Geometry"], Oz.outputs[0])
        feed(sn.inputs["Sample Position"], vmath("MULTIPLY", p, (1.0, 1.0, ZSEP)))
        for end, sock in (("a", "Position 1"), ("b", "Position 2")):
            v = sample_index(O, "FLOAT_VECTOR", "EDGE", ev.outputs[sock], sn.outputs[0])
            out = store(out, f"sf_s{i}{end}", "FLOAT_VECTOR", "FACE", v)
    out = store(out, FLAT_ATTR, "FLOAT", "FACE", math_("ADD", units, 1.0))

    j2 = node("GeometryNodeJoinGeometry")
    L.new(out, j2.inputs[0])
    L.new(store(R, FLAT_ATTR, "FLOAT", "FACE", math_("MULTIPLY", units, -1.0)), j2.inputs[0])
    # x, y: the centre of the bounding box (seam); z: its bottom, the bed
    mid = node("ShaderNodeVectorMath", operation="SCALE")
    feed(mid.inputs[0], vmath("ADD", bb.outputs["Min"], bb.outputs["Max"]))
    mid.inputs["Scale"].default_value = 0.5
    cxy, bmin = node("ShaderNodeSeparateXYZ"), node("ShaderNodeSeparateXYZ")
    L.new(mid.outputs[0], cxy.inputs[0])
    L.new(bb.outputs["Min"], bmin.inputs[0])
    cb = node("ShaderNodeCombineXYZ")
    L.new(cxy.outputs[0], cb.inputs[0])
    L.new(cxy.outputs[1], cb.inputs[1])
    L.new(bmin.outputs[2], cb.inputs[2])
    geo = store(j2.outputs[0], "sf_center", "FLOAT_VECTOR", "POINT", cb.outputs[0])
    mg = node("GeometryNodeMergeByDistance")
    feed(mg.inputs["Geometry"], geo)
    feed(mg.inputs["Distance"], math_("MULTIPLY", split, 1e-5))
    geo = mg.outputs[0]

    # Phong data on the final mesh: per corner n n^T (diagonal, off-diagonal) and (p.n) n.
    # Normal on the corner domain is the face normal in a file from before 4.4 (the release is
    # built on 4.2), so build the corner normals: split the smooth fans where Blender ends them
    # (sharp edges, flat-shaded faces, edges without exactly two faces: the split flat faces
    # leave the rim open), take the vertex normal there and the face normal on flat-shaded faces.
    # Corners keep their order through Split Edges.
    smooth = node("GeometryNodeInputShadeSmooth").outputs[0]
    sharp_face = math_("SUBTRACT", 1.0, smooth)
    nonmanifold = math_("GREATER_THAN", math_("ABSOLUTE", math_(
        "SUBTRACT", node("GeometryNodeInputMeshEdgeNeighbors").outputs["Face Count"], 2.0)), 0.5)
    cut = math_("MAXIMUM", math_("MAXIMUM", nonmanifold,
                                 math_("SUBTRACT", 1.0, node("GeometryNodeInputEdgeSmooth").outputs[0])),
                on_domain("EDGE", "FLOAT", on_domain("FACE", "FLOAT", sharp_face)))
    fans = node("GeometryNodeSplitEdges")
    feed(fans.inputs["Mesh"], geo)
    feed(fans.inputs["Selection"], math_("GREATER_THAN", cut, 0.0))
    n_in = node("GeometryNodeInputNormal").outputs[0]
    sw = node("GeometryNodeSwitch", input_type="VECTOR")
    feed(_in(sw, "Switch"), smooth)
    feed(_in(sw, "False"), on_domain("FACE", "FLOAT_VECTOR", n_in))
    feed(_in(sw, "True"), on_domain("POINT", "FLOAT_VECTOR", n_in))
    nrm = sample_index(fans.outputs[0], "FLOAT_VECTOR", "CORNER", _out(sw, "Output"),
                       node("GeometryNodeInputIndex").outputs[0])
    sep = node("ShaderNodeSeparateXYZ")
    L.new(nrm, sep.inputs[0])
    off = node("ShaderNodeCombineXYZ")
    for i, (u, v) in enumerate(((0, 1), (0, 2), (1, 2))):
        L.new(math_("MULTIPLY", sep.outputs[u], sep.outputs[v]), off.inputs[i])
    dot = node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
    L.new(pos, dot.inputs[0])
    L.new(nrm, dot.inputs[1])
    cn = node("ShaderNodeVectorMath", operation="SCALE")
    L.new(nrm, cn.inputs[0])
    L.new(dot.outputs["Value"], cn.inputs["Scale"])
    for name, src in zip(PHONG_ATTRS, (vmath("MULTIPLY", nrm, nrm), off.outputs[0], cn.outputs[0])):
        geo = store(geo, name, "FLOAT_VECTOR", "CORNER", src)

    sm = node("GeometryNodeSetMaterial")
    feed(sm.inputs["Geometry"], geo)
    feed(sm.inputs["Material"], gi.outputs["Material"])
    L.new(sm.outputs[0], node("NodeGroupOutput").inputs[0])
    layout(ng)
    return ng
