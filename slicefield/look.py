"""The look: one shader node group that every SliceField material shows.

The printed surface is rebuilt per pixel from the position and the shading normal in the
print frame (docs/DESIGN.md): the object's own axes at world scale, build direction = local
+Z, bed = the part's lowest point (from the modifier), millimetres from the modifier's Model
Units and the scene's unit scale. Flat faces read the outline segments the SliceField modifier stored on them;
everywhere else the tread width follows from the slope.
"""
import math

import bpy

from .nodes import (AUTO_CODE, AUTO_LEVELS, AUTO_MM_ABOVE, AUTO_STEP, BED_BEAD, BRIDGE_BEAD, CLAMP, CLOSED, FLAT_ATTR,
                    GLINT_FRAC, GLINT_TILT, GROUP_OUTPUTS, MOTTLE_GAIN, MOTTLE_LAYER, MOTTLE_MM,
                    MOTTLE_ROAD, NCAND, OCC_T, PANELS, PHONG, PHONG_ATTRS, PHONG_MAX, SEAM_R, SEAM_ZIT, SETTINGS, SMOOTH_SLOPE, STREAK_PITCH,
                    STREAK_TILT, STREAK_TONE, SUBSURFACE_MM, TOP_BEAD, WALL_BEAD, Z_EPS, G, S,
                    scale_driver)

LOOK_GROUP = "SliceField Look"


def _interface(ng):
    """Material inputs in panels, then the outputs."""
    panels = {p: ng.interface.new_panel(p, default_closed=p in CLOSED) for p in PANELS}
    for key, label, default, lo, hi, panel in SETTINGS:
        color = isinstance(default, tuple)
        sock = ng.interface.new_socket(label, in_out="INPUT",
                                       socket_type="NodeSocketColor" if color else "NodeSocketFloat",
                                       parent=panels.get(panel))
        sock.default_value = default
        if not color:
            sock.min_value, sock.max_value = lo, hi
    for name, kind in GROUP_OUTPUTS:
        ng.interface.new_socket(name, in_out="OUTPUT", socket_type=kind)


def look_group():
    """Build the look group (a new one each call)."""
    ng = bpy.data.node_groups.new(LOOK_GROUP, "ShaderNodeTree")
    _interface(ng)
    g = G(ng)
    gi = g.node("NodeGroupInput", 0)
    P = {key: S(g, gi.outputs[label], 0) for key, label, *_ in SETTINGS}
    h = P["layer_height"]
    sv = g.node("ShaderNodeValue", 0, label="Scene unit scale (driver)", name="Unit Scale")
    scale_driver(sv.outputs[0])
    tc = g.node("ShaderNodeTexCoord", 0)
    Po, No = S(g, tc.outputs["Object"], 0), S(g, tc.outputs["Normal"], 0)
    ax = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]

    # Print frame: object space stretched by the object's scale per axis, so the layers move
    # with the part and keep their height in mm. A point maps as K p, a normal as n / K.
    K = g.vec(*(g.vm("LENGTH", g.to_world(e, "VECTOR"), out=1) for e in ax))
    C = g.attr("sf_center")  # x, y: seam centre; z: the bed (lowest point), object space

    # mm per unit from the modifier's Model Units, packed into sf_flat (nodes.FLAT_ATTR). Auto
    # carries the part's extents in object units; each times the object's scale on its axis says
    # whether a scene at unit scale 1.0 holds a mesh in mm. The scene terms are constants of the compiled
    # shader (the driver value).
    flat_v = g.attr(FLAT_ATTR, "Fac")
    stored = g.mx(flat_v - 1.0, 0.0) + g.mx(-flat_v, 0.0)
    scene_mm = S(g, sv.outputs[0], 0) * 1000.0
    code, size = stored - AUTO_CODE, 0.0
    for i, e in enumerate(ax):  # the part's size: the largest extent times its own scale factor
        q = g.mod(g.floor(code * (1.0 / AUTO_LEVELS ** i)), AUTO_LEVELS)
        size = g.mx(size, g.pow(2.0, (q - AUTO_LEVELS // 2) * (1.0 / AUTO_STEP)) * g.dot(K, e))
    in_mm = g.m("COMPARE", S(g, sv.outputs[0], 0), 1.0, 1e-6) * (size > AUTO_MM_ABOVE)
    auto_mm = g.sel(in_mm, scene_mm, 1.0)
    mmpu = g.sel(stored > 0.0, scene_mm, g.sel(stored > AUTO_CODE * 0.5, stored, auto_mm))
    bed_pos = g.vec(0.0, 0.0, g.dot(C, ax[2]))

    def to_print(v):
        return g.vm("MULTIPLY", g.vm("SUBTRACT", v, bed_pos), K)

    def normal_to_print(n):
        return g.vm("NORMALIZE", g.vm("DIVIDE", n, K))

    Nw = g.vm("NORMALIZE", g.to_world(No, "NORMAL"))
    Np = normal_to_print(No)
    # Steepness: 0 up to SMOOTH_SLOPE[0], 1 from SMOOTH_SLOPE[1]. Shallower slopes take their
    # height and normal from the facet, so their steps stay as straight as the facets are.
    lo, hi = (math.sin(math.radians(v)) for v in SMOOTH_SLOPE)
    sin_s = g.sqrt(g.mx(1.0 - g.dot(Np, ax[2]) * g.dot(Np, ax[2]), 0.0))
    st = g.mn(g.mx((sin_s - lo) * (1.0 / (hi - lo)), 0.0), 1.0)
    st = st * st * (3.0 - 2.0 * st)

    # --- Phong surface: p + PHONG (c - M p), M = interpolated n n^T, c = interpolated (v.n) n.
    # The attributes come from the SliceField modifier; without it they read 0: plain p.
    nn, nm, pc = ([g.dot(v, e) for e in ax] for v in (g.attr(n) for n in PHONG_ATTRS))
    pp = [g.dot(Po, e) for e in ax]
    M = [[nn[0], nm[0], nm[1]], [nm[0], nn[1], nm[2]], [nm[1], nm[2], nn[2]]]
    off = g.vec(*(PHONG * (pc[i] - (M[i][0] * pp[0] + M[i][1] * pp[1] + M[i][2] * pp[2]))
                  for i in range(3)))
    off_mm = g.vm("LENGTH", g.vm("MULTIPLY", off, K), out=1) * mmpu
    fade = g.mn(g.mx(2.0 - off_mm / PHONG_MAX, 0.0), 1.0) * st
    Pp = to_print(g.vm("ADD", Po, g.vm("SCALE", off, fade)))
    xu, yu, zu = (g.dot(Pp, e) for e in ax)  # scene units
    x, y, z = xu * mmpu, yu * mmpu, zu * mmpu
    zu_flat = g.dot(to_print(Po), ax[2])  # Phong lowers rims; outlines sit on the mesh
    Ng = normal_to_print(g.to_world(S(g, g.node("ShaderNodeNewGeometry", 0).outputs["True Normal"], 0),
                                    "NORMAL", inverse=True))
    Ns = g.vm("NORMALIZE", g.vm("ADD", g.vm("SCALE", Ng, 1.0 - st), g.vm("SCALE", Np, st)))
    nz = g.dot(Ns, ax[2])
    Hd = g.vm("NORMALIZE", g.vec(g.dot(Ns, ax[0]), g.dot(Ns, ax[1])))
    hx, hy = g.dot(Hd, ax[0]), g.dot(Hd, ax[1])

    # --- staircase: riser fraction r = 1 - nz^2, mirrored for down-facing ----------------
    a = g.abs(nz)
    s = (nz > -1e-6) * 2.0 - 1.0
    r = g.mx(1.0 - a * a, 1e-4)
    q = (z + Z_EPS) / h
    psi = g.fract(s * q)
    is_riser = g.abs(psi - 0.5) < r * 0.5
    u = (psi - 0.5) / r + 0.5  # 0..1 across the riser bead
    tau = g.mn(g.fract(psi - 0.5 - r * 0.5) / g.mx(1.0 - r, 1e-4), 1.0)
    j_riser = g.floor(q)
    j_tread = g.floor(q - s * 0.5)

    # --- tread distance to the outline: nearest stored segment on flat faces --------------
    # In scene units, so the segments need no conversion; only the nearest distance does.
    best = gxb = gyb = None
    half_h = h * 0.5 / mmpu
    for i in range(NCAND):
        A, B = to_print(g.attr(f"sf_s{i}a")), to_print(g.attr(f"sf_s{i}b"))
        ax_, ay_ = g.dot(A, ax[0]), g.dot(A, ax[1])
        bx_, by_ = g.dot(B, ax[0]), g.dot(B, ax[1])
        dx, dy = bx_ - ax_, by_ - ay_
        t = g.mn(g.mx(((xu - ax_) * dx + (yu - ay_) * dy) / g.mx(dx * dx + dy * dy, 1e-12), 0.0), 1.0)
        ex, ey = xu - (ax_ + t * dx), yu - (ay_ + t * dy)
        az = g.dot(A, ax[2])
        # an outline of another height does not count
        di = g.sqrt(ex * ex + ey * ey) + (g.abs(az - zu_flat) > half_h) * 1e6
        if best is None:
            best, gxb, gyb = di, ex, ey
        else:
            closer = di < best
            best, gxb, gyb = g.sel(closer, best, di), g.sel(closer, gxb, ex), g.sel(closer, gyb, ey)
    best = best * mmpu
    grad = g.vm("NORMALIZE", g.vec(gxb, gyb))
    hit = (flat_v > 0.5) * (best < 999.0)  # no outline at this height: slope
    tread_w = h * a / g.sqrt(r)
    d = g.sel(hit, tau * tread_w, g.mn(best, CLAMP))
    # direction of increasing d (inward); on slopes that is up/into the slope
    gdx = g.sel(hit, -hx, g.dot(grad, ax[0]))
    gdy = g.sel(hit, -hy, g.dot(grad, ax[1]))

    # --- tread roads: perimeter iso-bands, then rectilinear skin -------------------------
    spacing = P["line_width"] - h * (1 - math.pi / 4)  # PrusaSlicer bead pitch
    perim = d < g.m("ROUND", P["perimeters"]) * spacing
    odd = g.mod(j_tread, 2.0)
    theta = P["skin_angle"] * (math.pi / 180) + odd * (math.pi / 2)
    sin_t, cos_t = g.sin(theta), g.cos(theta)
    c = (y * cos_t - x * sin_t) / spacing
    k = g.sel(perim, g.floor(c), g.floor(d / spacing) + 1000.0)
    v = g.sel(perim, g.fract(c), g.fract(d / spacing))
    road_x = g.sel(perim, -sin_t, gdx)  # across-road direction
    road_y = g.sel(perim, cos_t, gdy)
    bed = (s < 0.0) * (j_tread < 0.5)
    bridge = (s < 0.0) * (j_tread > 0.5)
    depth = g.sel(bed, g.sel(bridge, TOP_BEAD[0], BRIDGE_BEAD[0]), BED_BEAD[0])
    expo = g.sel(bed, g.sel(bridge, TOP_BEAD[1], BRIDGE_BEAD[1]), BED_BEAD[1])
    road_var = 1.0 + (g.white(j_tread, k, 3.0) - 0.5) * (2.0 * P["road_jitter"])

    def bead_slope(w, e):
        """d/dv of the bead height 1 - |2v-1|^e, negated (w = 2v - 1)."""
        return g.m("SIGN", w) * g.pow(g.abs(w), e - 1.0) * (2.0 * e)

    wv, wu = 2.0 * v - 1.0, 2.0 * u - 1.0

    # --- filler: fibre streaks along the bead, particles, tone, glints ------------------
    # sn is constant along a bead and changes across it: lines parallel to the extrusion.
    sn = g.white(g.sel(is_riser, k, j_riser), g.floor(g.sel(is_riser, v * spacing, u * h) / STREAK_PITCH),
                 g.sel(is_riser, 6.0, 5.0)) - 0.5
    vdist, (vr, vg, vb) = g.voronoi(g.vec(x, y, z), g.m("DIVIDE", 1.0, P["grain_size"]))
    fm = g.mn(g.mx(1.6 - vdist * 3.0, 0.0), 1.0)  # particle disc
    glint_m = P["glint"] * ((vg < GLINT_FRAC) * fm)
    # Tone varies along the extrusion only: sample at the bead centreline and shift per layer and road.
    offv = (v - 0.5) * spacing
    mot = g.noise(g.vec(g.sel(is_riser, x - offv * road_x, x), g.sel(is_riser, y - offv * road_y, y),
                        g.sel(is_riser, j_tread * MOTTLE_LAYER + k * MOTTLE_ROAD,
                              j_riser * MOTTLE_LAYER)), 1.0 / MOTTLE_MM) - 0.5
    # Every filler term is amount * pattern, so amount 0 folds away in Cycles.
    tone = g.mx(1.0 + P["grain"] * ((vr - 0.5) * 2.0 * fm) + P["streak"] * (STREAK_TONE * 2.0 * sn)
                + P["mottle"] * (MOTTLE_GAIN * mot), 0.0)
    tilt_s = P["streak"] * (2.0 * STREAK_TILT * sn)
    t_tread = P["relief"] * depth * road_var / spacing * bead_slope(wv, expo) + tilt_s

    # --- wall bead per riser: tilts up at its top, down at its bottom -------------------
    layer_var = 1.0 + (g.white(j_riser, 7.0, 0.0) - 0.5) * (2.0 * P["layer_jitter"])
    t_riser = s * (P["relief"] * WALL_BEAD[0] / h) * layer_var * bead_slope(wu, WALL_BEAD[1]) + tilt_s

    # --- seam: where the wall crosses the ray from the object's centre at angle phi -------
    # (+Y, the rear; or a new angle per layer). One seam per loop the ray leaves through.
    Cp = to_print(C)
    cx, cy = g.dot(Cp, ax[0]) * mmpu, g.dot(Cp, ax[1]) * mmpu
    phi = 0.5 * math.pi + P["seam_random"] * (2.0 * math.pi) * g.white(j_riser, 13.0, 0.0)
    sdx, sdy = g.cos(phi), g.sin(phi)
    rx, ry = x - cx, y - cy
    along = rx * sdx + ry * sdy
    px, py = rx - along * sdx, ry - along * sdy  # offset from the seam point, across the ray
    leaves = (along > 0.0) * ((hx * sdx + hy * sdy) > 0.2)
    tx, ty = -hy, hx  # along the wall
    sw = g.mx(1.0 - (px * px + py * py) * (1.0 / SEAM_R ** 2), 0.0) * leaves * P["seam"]
    size = SEAM_ZIT * (0.5 + g.white(j_riser, 11.0, 0.0))  # bulges vary per layer
    # bump H (1 - rho^2/R^2)^2: the surface tilts by -dZ/d(along wall) = 4 H w e / R^2
    tilt = P["relief"] * size * (4.0 / SEAM_R ** 2) * (sw * (px * tx + py * ty))
    wall_x, wall_y = hx + tilt * tx, hy + tilt * ty
    t_riser = t_riser * (1.0 + size * (1.0 / WALL_BEAD[0]) * sw * sw)  # rounder bead
    near_seam = sw > 0.0

    gl = glint_m * (2.0 * GLINT_TILT)
    n_p = g.vec(g.sel(is_riser, t_tread * road_x, wall_x) + gl * (vb - 0.5),
                g.sel(is_riser, t_tread * road_y, wall_y) + gl * (vr - 0.5),
                g.sel(is_riser, s, t_riser))
    n_w = g.vm("NORMALIZE", g.to_world(g.vm("MULTIPLY", n_p, K), "NORMAL"))  # print frame to world
    # Reflection guard: a tread normal points straight up, so on a slope its mirror ray can
    # dip below the surface. Where the ray gets within OCC_T of the smooth surface, blend to it.
    D = n_w.d + 1
    V = S(g, g.node("ShaderNodeNewGeometry", D).outputs["Incoming"], D)
    R = g.vm("SUBTRACT", g.vm("SCALE", n_w, 2.0 * g.dot(n_w, V)), V)
    wg = g.mn(g.mx(1.0 - g.dot(R, Nw) * (1.0 / OCC_T), 0.0), 1.0)
    wg = wg * wg * (3.0 - 2.0 * wg)
    n_f = g.vm("NORMALIZE", g.vm("ADD", g.vm("SCALE", n_w, 1.0 - wg), g.vm("SCALE", Nw, wg)))

    D = n_f.d + 1
    bsdf = g.node("ShaderNodeBsdfPrincipled", D)
    ng.links.new(n_f.sock, bsdf.inputs["Normal"])
    valley = g.sel(is_riser, g.abs(wv), g.abs(wu))
    base = g.vm("SCALE", P["color"], tone)
    rough = ((P["roughness"] + 0.12 * g.pow(valley, 4.0) + P["streak"] * (0.4 * sn))
             * (1.0 - 0.85 * glint_m))
    g.feed(bsdf.inputs["Base Color"], base)
    g.feed(bsdf.inputs["Roughness"], rough)
    g.feed(bsdf.inputs["Metallic"], P["metallic"])
    g.feed(bsdf.inputs["Subsurface Weight"], P["subsurface"])
    g.feed(bsdf.inputs["Transmission Weight"], P["transmission"])
    g.feed(bsdf.inputs["Subsurface Scale"], SUBSURFACE_MM / mmpu)
    bsdf.inputs["Subsurface Radius"].default_value = (1.0, 1.0, 1.0)

    # Diagnostic View: red = wall, green = perimeter line, blue = outline segments used,
    # yellow (red + green) = seam.
    em = g.node("ShaderNodeEmission", D)
    g.feed(em.inputs["Color"], g.vec(is_riser, g.sel(is_riser, perim, near_seam), hit))
    mix = g.node("ShaderNodeMixShader", D + 1)
    g.feed(mix.inputs["Fac"], P["diagnostic"])
    ng.links.new(bsdf.outputs[0], mix.inputs[1])
    ng.links.new(em.outputs[0], mix.inputs[2])
    out = g.node("NodeGroupOutput", D + 2)
    out.hide = False
    ng.links.new(mix.outputs[0], out.inputs["Shader"])
    for key, val in (("Base Color", base), ("Roughness", rough), ("Normal", n_f), ("Wall", is_riser),
                     ("Perimeter", g.sel(is_riser, perim, 0.0)), ("Outline Map", hit),
                     ("Seam", g.sel(is_riser, 0.0, near_seam))):
        g.feed(out.inputs[key], val)
    gi.hide = out.hide = False
    return ng
