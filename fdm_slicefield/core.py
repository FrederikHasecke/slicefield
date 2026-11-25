"""Slice-field FDM material: field generation + material graph.

Per pixel, the shader rebuilds the printed staircase analytically from frozen
print-Z and the surface normal (risers occupy 1 - n_z^2 of every layer period,
treads are horizontal). The only mesh-derived data is, for each layer, the
distance to that layer's slice contour, sampled where treads exist and stored
in a sparse texture atlas. No UVs, no per-vertex fields, no mesh changes.

Slicing inputs (layer height, field resolution) are baked per object; every
look parameter lives in a shared "FDM SliceField Settings" node group and is
live-editable.
"""
import contextlib
import hashlib
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    import shapely
except ImportError:  # dev checkout: shapely unpacked by `tools/wheels.py vendor` into <repo>/.vendor
    sys.path.append(os.path.join(HERE, "..", ".vendor"))
    import shapely

LAYER_H = 0.20  # mm, default; baked per object at slice time
TEXEL = 0.08  # mm, default; the stored field is smooth, beads are generated analytically
Z_EPS = 0.02  # mm; keeps CAD heights (multiples of 0.05) off the slicing planes
BLOCK = 32  # texels per sparse block side
CLAMP = 3.0  # mm; deeper than this a tread is plain skin (covers 6 perimeters)
A_MIN = 0.55  # |n_z| below this the tread is < ~0.13 mm wide: analytic is exact enough
MAX_TEX = 16384
ATLAS_CH = 4  # field blocks per atlas tile, one per RGBA channel
SETTINGS_GROUP = "FDM SliceField Settings"

# Live look parameters: key -> default. Lengths in mm, angles in degrees.
SETTINGS = {
    "color": (0.0, 0.097, 0.931, 1.0),
    "roughness": 0.34,
    "subsurface": 0.05,
    "transmission": 0.0,
    "line_width": 0.44,
    "perimeters": 2.0,
    "skin_angle": 45.0,
    "relief": 1.0,
    "layer_jitter": 0.25,
    "road_jitter": 0.30,
    "grain": 0.0,
    "grain_size": 0.06,
    "streak": 0.0,
    "mottle": 0.0,
    "glint": 0.0,
    "diagnostic": 0.0,
}
# Filler look (carbon fibre, wood): all amounts 0 = plain plastic.
FILLER = ("grain", "grain_size", "streak", "mottle", "glint")

def _preset(**kw):
    """A preset also clears the filler look and transmission, so leaving Wood Fill or
    Translucent PETG gives plain plastic."""
    return {**{k: SETTINGS[k] for k in FILLER + ("transmission",)}, **kw}


FILAMENT_PRESETS = {
    "PLA": _preset(roughness=0.34, subsurface=0.05),
    "MATTE_PLA": _preset(roughness=0.62, subsurface=0.03),
    "SILK_PLA": _preset(roughness=0.16, subsurface=0.02),
    "PETG": _preset(roughness=0.22, subsurface=0.12),
    "ABS": _preset(roughness=0.45, subsurface=0.03),
    "TRANSLUCENT_PETG": _preset(roughness=0.12, subsurface=0.0, transmission=1.0),
    "TPU": _preset(roughness=0.40, subsurface=0.08),
    # Milled fibre: dark, matte, fine speckle, sparse glints off fibre ends.
    "CARBON_FIBRE": _preset(color=(0.008, 0.008, 0.009, 1.0), roughness=0.62, subsurface=0.0,
                            grain=0.5, grain_size=0.03, streak=0.5, glint=1.0),
    # Sawdust: tan, rough; fibre streaks along the bead, particles, uneven tone.
    "WOOD_FILL": _preset(color=(0.38, 0.19, 0.075, 1.0), roughness=0.78, subsurface=0.02,
                         grain=0.6, grain_size=0.05, streak=1.0, mottle=0.5),
}

# Bead cross-sections: (peak-to-valley mm, profile exponent), scaled by "relief".
# Higher exponent = flatter crown with a sharper crease between beads.
WALL_BEAD = (0.030, 2.5)
TOP_BEAD = (0.014, 3.0)
BED_BEAD = (0.004, 8.0)  # squished onto the bed
BRIDGE_BEAD = (0.045, 2.0)  # elevated undersides sag into round strands
SUBSURFACE_MM = 0.6
STREAK_PITCH = 0.03  # mm between fibre streaks across a bead
STREAK_TILT = 0.12  # normal tilt of the strongest streak
STREAK_TONE = 0.5  # colour swing of the strongest streak
MOTTLE_MM = 4.0  # length of the tone variation along a bead
MOTTLE_LAYER, MOTTLE_ROAD = 40.0, 13.0  # noise-space offsets that decorrelate layers and roads
MOTTLE_GAIN = 3.0  # noise Fac is narrow around 0.5
GLINT_TILT = 0.5  # normal tilt of a fibre-end glint
GLINT_FRAC = 0.15  # share of particles that glint
OCC_T = 0.25  # mirror-ray clearance (cos) below which a tread blends to the smooth normal

# Seam: where each layer's loops start and end. Placement is chosen from the slice
# ("Set before slicing"); walls within SEAM_R of it get a zit of SEAM_ZIT peak height.
SEAM_MODES = ("REAR", "ALIGNED", "RANDOM", "NONE")
SEAM = "ALIGNED"
SEAM_R = 0.3  # mm
SEAM_ZIT = 0.04  # mm, scaled by "relief"
SEAM_MIN_LOOP = 1.0  # mm; shorter loops (slicing noise, tiny pins) get no seam
SEAM_REACH = 2.0  # mm; Aligned follows the layer below's seam if it is this close
SEAM_CORNER = math.radians(45)  # turns sharper than this count as corners for Aligned
SEAM_NONE = 1000.0  # mm; offset stored for "no seam in this block"

# Smooth-shaded meshes are treated as the curved surface their shading implies
# (Phong tessellation), so layer lines and outlines are round, not faceted.
PHONG = 0.75  # standard Phong tessellation shape factor
PHONG_TOL = 0.02  # mm; slicing subdivides curved triangles until this close
PHONG_MAX = 0.25  # mm; larger offsets fade out (smooth shading across a sharp CAD edge)
PHONG_ATTRS = ("fdm_phong_nn", "fdm_phong_nm", "fdm_phong_c")


# ----------------------------------------------------------------------------
# Field generation (numpy + shapely, no Blender types)
# ----------------------------------------------------------------------------


def slice_segments(V, z):
    """Triangle/plane intersection segments. V: (n,3,3) print mm. No stitching:
    nearest-segment distance does not need connected contours."""
    above = V[:, :, 2] > z
    cnt = above.sum(1)
    m = (cnt == 1) | (cnt == 2)
    T, ab = V[m], above[m]
    cross, pts = [], []
    for i in range(3):
        a, b = T[:, i], T[:, (i + 1) % 3]
        t = (z - a[:, 2]) / np.where(b[:, 2] == a[:, 2], 1.0, b[:, 2] - a[:, 2])
        cross.append(ab[:, i] != ab[:, (i + 1) % 3])
        pts.append(a[:, :2] + t[:, None] * (b[:, :2] - a[:, :2]))
    cross, pts = np.stack(cross, 1), np.stack(pts, 1)
    pick = np.argsort(~cross, axis=1, kind="stable")[:, :2]
    return np.take_along_axis(pts, pick[:, :, None], 1)  # (k,2,2)


def mark_blocks(V, nl, x0, y0, nbx, nby, h, texel):
    """Boolean (nl,nby,nbx): blocks that can hold tread pixels of each layer."""
    n = np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0])
    nz = n[:, 2] / np.maximum(np.linalg.norm(n, axis=1), 1e-30)
    V = V[np.abs(nz) >= A_MIN]
    zmin, zmax = V[:, :, 2].min(1), V[:, :, 2].max(1)
    bs, pad = BLOCK * texel, 2 * texel
    marks = np.zeros((nl, nby, nbx), bool)
    for j in range(nl):
        # Tread pixels of layer j sit at mesh z in [(j-.5)h, (j+1.5)h) - eps; widen by h/2.
        lo, hi = (j - 1.0) * h - Z_EPS, (j + 2.0) * h - Z_EPS
        sel = (zmax >= lo) & (zmin <= hi)
        if not sel.any():
            continue
        T = V[sel]
        inb = (T[:, :, 2] >= lo) & (T[:, :, 2] <= hi)
        cx = [np.where(inb, T[:, :, 0], np.nan)]
        cy = [np.where(inb, T[:, :, 1], np.nan)]
        for zp in (lo, hi):
            for i in range(3):
                a, b = T[:, i], T[:, (i + 1) % 3]
                dz = b[:, 2] - a[:, 2]
                t = (zp - a[:, 2]) / np.where(dz == 0, 1.0, dz)
                ok = (dz != 0) & (t >= 0) & (t <= 1)
                cx.append(np.where(ok, a[:, 0] + t * (b[:, 0] - a[:, 0]), np.nan)[:, None])
                cy.append(np.where(ok, a[:, 1] + t * (b[:, 1] - a[:, 1]), np.nan)[:, None])
        cx, cy = np.concatenate(cx, 1), np.concatenate(cy, 1)
        bx0 = np.floor((np.nanmin(cx, 1) - pad - x0) / bs).astype(int).clip(0, nbx - 1)
        bx1 = np.floor((np.nanmax(cx, 1) + pad - x0) / bs).astype(int).clip(0, nbx - 1)
        by0 = np.floor((np.nanmin(cy, 1) - pad - y0) / bs).astype(int).clip(0, nby - 1)
        by1 = np.floor((np.nanmax(cy, 1) + pad - y0) / bs).astype(int).clip(0, nby - 1)
        diff = np.zeros((nby + 1, nbx + 1), np.int32)
        np.add.at(diff, (by0, bx0), 1)
        np.add.at(diff, (by0, bx1 + 1), -1)
        np.add.at(diff, (by1 + 1, bx0), -1)
        np.add.at(diff, (by1 + 1, bx1 + 1), 1)
        marks[j] = diff.cumsum(0).cumsum(1)[:nby, :nbx] > 0
    return marks


def contour_loops(segs):
    """Slice segments joined into polylines, closed where the mesh is. Endpoints are
    rounded so neighbouring triangles' segments meet exactly; a loop that still does
    not close comes out in pieces, each of which gets its own seam."""
    q = np.round(segs, 5)
    q = q[np.any(q[:, 0] != q[:, 1], axis=1)] if len(q) else q
    if not len(q):
        return []
    merged = shapely.line_merge(shapely.multilinestrings(shapely.linestrings(q)))
    return [p for p in shapely.get_parts(merged) if p.length >= SEAM_MIN_LOOP]


def loop_corners(line):
    """Vertices of a loop turning by more than SEAM_CORNER: (points (k,2), turn (k,))."""
    c = shapely.get_coordinates(shapely.simplify(line, 0.02))
    closed = len(c) > 3 and np.allclose(c[0], c[-1])
    if closed:
        c = c[:-1]
        e = np.diff(np.vstack([c[-1:], c, c[:1]]), axis=0)
    else:
        e = np.diff(c, axis=0)
    a = np.arctan2(e[:, 1], e[:, 0])
    turn = np.abs((a[1:] - a[:-1] + math.pi) % (2 * math.pi) - math.pi)
    pts = c if closed else c[1:-1]
    sharp = turn > SEAM_CORNER
    return pts[sharp], turn[sharp]


def rear_point(line):
    """Rearmost (max print Y) point; a flat back edge gives its middle."""
    x0, _, x1, y1 = line.bounds
    far = shapely.Point((x0 + x1) / 2, y1 + 10 * line.length + 1.0)
    return line.interpolate(line.project(far))


def layer_seams(loops, mode, prev, rng):
    """One seam point per loop: (k,2). prev: the layer below's seams (Aligned follows
    them, snapping to a corner close by; new loops start at their sharpest corner, or
    at the rear if they have none)."""
    out = []
    for ln in loops:
        if mode == "RANDOM":
            p = ln.interpolate(rng.uniform(0, ln.length))
        elif mode == "REAR":
            p = rear_point(ln)
        else:
            cp, turn = loop_corners(ln)
            p = None
            if len(prev):
                dist = shapely.distance(ln, shapely.points(prev))
                i = int(np.argmin(dist))
                if dist[i] < SEAM_REACH:
                    p = ln.interpolate(ln.project(shapely.Point(prev[i])))
                    if len(cp):
                        dc = np.hypot(cp[:, 0] - p.x, cp[:, 1] - p.y)
                        if dc.min() < 2 * SEAM_R:
                            p = shapely.Point(cp[np.argmin(dc)])
            if p is None and len(cp):  # sharpest corner; the rearmost of equally sharp ones
                sharp = turn >= turn.max() - 0.1
                p = shapely.Point(cp[sharp][np.argmax(cp[sharp][:, 1])])
            if p is None:
                p = rear_point(ln)
        out.append((p.x, p.y))
    return np.array(out, float).reshape(-1, 2)


def build_seams(V, lay, mode=SEAM, progress=None):
    """Seam texture, same layout as the index: per (layer, block) the offsets from the
    block centre of the (up to) two seams nearest it within SEAM_R of the block, as RGBA
    (x1, y1, x2, y2) mm; SEAM_NONE where there is none."""
    h, nl, lx, nbx, nby = lay["h"], lay["nl"], lay["lx"], lay["nbx"], lay["nby"]
    bs = BLOCK * lay["texel"]
    img = np.full((lay["ih"], lay["iw"], 4), SEAM_NONE, np.float32)
    if mode == "NONE":  # no seam stored anywhere: the walls stay smooth
        return img
    order = np.argsort(V[:, :, 2].min(1))
    Vs = V[order]
    zmin, zmax = Vs[:, :, 2].min(1), Vs[:, :, 2].max(1)
    prev = np.empty((0, 2))
    for j in range(nl):
        z = (j + 0.5) * h - Z_EPS  # the same plane the atlas is sliced at
        k = np.searchsorted(zmin, z)
        T = Vs[:k][zmax[:k] > z]
        loops = contour_loops(slice_segments(T, z)) if len(T) else []
        prev = layer_seams(loops, mode, prev, np.random.default_rng(j))
        cells = {}
        for p in prev:
            b0 = np.floor((p - SEAM_R - (lay["x0"], lay["y0"])) / bs).astype(int)
            b1 = np.floor((p + SEAM_R - (lay["x0"], lay["y0"])) / bs).astype(int)
            for by in range(max(b0[1], 0), min(b1[1], nby - 1) + 1):
                for bx in range(max(b0[0], 0), min(b1[0], nbx - 1) + 1):
                    cells.setdefault((by, bx), []).append(p)
        for (by, bx), ps in cells.items():
            c = np.array([lay["x0"] + (bx + 0.5) * bs, lay["y0"] + (by + 0.5) * bs])
            off = np.array(ps) - c
            off = off[np.argsort(np.hypot(off[:, 0], off[:, 1]))[:2]]
            img[(j // lx) * nby + by, (j % lx) * nbx + bx, :off.size] = off.ravel()
        if progress:
            progress((j + 1) / nl)
    return img


def seam_lookup(lay, seam, j, x, y):
    """numpy mirror of the shader's seam lookup: distance (mm) from (x, y) to the
    nearest seam of layer j stored in that point's block."""
    bs = BLOCK * lay["texel"]
    bx = np.clip(np.floor((x - lay["x0"]) / bs), 0, lay["nbx"] - 1)
    by = np.clip(np.floor((y - lay["y0"]) / bs), 0, lay["nby"] - 1)
    col = (np.mod(j, lay["lx"]) * lay["nbx"] + bx).astype(int)
    row = (np.floor(j / lay["lx"]) * lay["nby"] + by).astype(int)
    s = seam[row, col]
    ex, ey = x - lay["x0"] - (bx + 0.5) * bs, y - lay["y0"] - (by + 0.5) * bs
    return np.minimum(np.hypot(ex - s[..., 0], ey - s[..., 1]),
                      np.hypot(ex - s[..., 2], ey - s[..., 3]))


def build_fields(P, tri, h=LAYER_H, texel=TEXEL, seam=SEAM, progress=None):
    """P: (v,3) print-mm vertices, tri: (t,3). Returns layout dict + atlas/index/seam
    arrays (bottom-up rows, i.e. row 0 is v=0 in Blender). seam: placement, one of
    SEAM_MODES."""
    if seam not in SEAM_MODES:
        raise ValueError(f"seam placement {seam!r}, expected one of {SEAM_MODES}")
    V = P[tri]
    lo, hi = P.min(0), P.max(0)
    bs = BLOCK * texel
    x0, y0 = lo[0] - bs / 2, lo[1] - bs / 2
    nbx = int(math.ceil((hi[0] - x0) / bs)) + 1
    nby = int(math.ceil((hi[1] - y0) / bs)) + 1
    nl = int(math.ceil((hi[2] + Z_EPS) / h)) + 1

    marks = mark_blocks(V, nl, x0, y0, nbx, nby, h, texel)
    slots = np.argwhere(marks)  # (s, [j, by, bx]) sorted by layer
    # Blender holds every float image as RGBA float32, so a 1-channel atlas would
    # waste 3 of 4 channels: slot s lives in channel s % 4 of tile s // 4.
    ng = max(int(math.ceil(len(slots) / ATLAS_CH)), 1)
    side = BLOCK + 2
    sx_n = min(int(math.ceil(math.sqrt(ng))), MAX_TEX // side)  # near-square texture
    sy_n = int(math.ceil(ng / sx_n))
    if sy_n * side > MAX_TEX:
        raise RuntimeError(f"atlas too large ({len(slots)} blocks); "
                           "use a coarser field resolution")
    atlas = np.full((sy_n * side, sx_n * side, ATLAS_CH), CLAMP, np.float32)

    i = np.arange(-1, BLOCK + 1) + 0.5
    layers = np.unique(slots[:, 0])
    for li, j in enumerate(layers):
        ids = np.nonzero(slots[:, 0] == j)[0]
        segs = slice_segments(V, (j + 0.5) * h - Z_EPS)
        bx, by = slots[ids, 2], slots[ids, 1]
        px = x0 + (bx[:, None, None] * BLOCK + i[None, None, :]) * texel
        py = y0 + (by[:, None, None] * BLOCK + i[None, :, None]) * texel
        px, py = np.broadcast_to(px, (len(ids), side, side)), np.broadcast_to(py, (len(ids), side, side))
        d = np.full(px.size, CLAMP, np.float32)
        if len(segs):
            tree = shapely.STRtree(shapely.linestrings(segs))
            (qi, _), dist = tree.query_nearest(
                shapely.points(px.ravel(), py.ravel()), max_distance=CLAMP,
                return_distance=True, all_matches=False)
            d[qi] = dist
        d = d.reshape(len(ids), side, side)
        for k, s in enumerate(ids):
            tile, ch = divmod(int(s), ATLAS_CH)
            r, c = divmod(tile, sx_n)
            atlas[r * side:(r + 1) * side, c * side:(c + 1) * side, ch] = d[k]
        if progress:
            progress((li + 1) / (len(layers) + nl))

    lx = int(math.ceil(nl / max(1, MAX_TEX // nby)))
    index = np.full((int(math.ceil(nl / lx)) * nby, lx * nbx), -1.0, np.float32)
    if index.shape[1] > MAX_TEX:
        raise RuntimeError(f"part too large for the field index ({nl} layers x {nby} "
                           "block rows); use a coarser field resolution or layer height")
    for s, (j, by, bx) in enumerate(slots):
        index[(j // lx) * nby + by, (j % lx) * nbx + bx] = s
    lay = dict(h=h, texel=texel, x0=x0, y0=y0, nbx=nbx, nby=nby, nl=nl, lx=lx, sx=sx_n,
               iw=index.shape[1], ih=index.shape[0], aw=atlas.shape[1], ah=atlas.shape[0],
               blocks=len(slots))
    done = len(layers) / (len(layers) + nl)
    seams = build_seams(V, lay, seam, progress and (lambda f: progress(done + (1 - done) * f)))
    return lay, atlas, index, seams


def lookup(lay, atlas, index, j, x, y):
    """numpy mirror of the shader lookup (same math as the node graph): manual
    bilinear from 4 nearest taps (no GPU mipmaps across block seams), plus the
    gradient of that bilinear patch. Returns d, dd/dx, dd/dy (per texel)."""
    t = lay["texel"]
    gx, gy = (x - lay["x0"]) / t, (y - lay["y0"]) / t
    bx = np.clip(np.floor(gx / BLOCK), 0, lay["nbx"] - 1)
    by = np.clip(np.floor(gy / BLOCK), 0, lay["nby"] - 1)
    col = np.mod(j, lay["lx"]) * lay["nbx"] + bx
    row = np.floor(j / lay["lx"]) * lay["nby"] + by
    s = index[row.astype(int), col.astype(int)]
    tile = np.floor((s + 0.5) / ATLAS_CH)
    ch = np.clip(s - tile * ATLAS_CH, 0, ATLAS_CH - 1).astype(int)
    sy = np.floor((tile + 0.5) / lay["sx"])
    sx = tile - sy * lay["sx"]
    u = sx * (BLOCK + 2) + 1 + gx - bx * BLOCK  # image texel coords, centers at +0.5
    v = sy * (BLOCK + 2) + 1 + gy - by * BLOCK
    u0, v0 = np.floor(u - 0.5).astype(int), np.floor(v - 0.5).astype(int)
    fu, fv = u - 0.5 - u0, v - 0.5 - v0
    a = atlas
    d00, d10 = a[v0, u0, ch], a[v0, u0 + 1, ch]
    d01, d11 = a[v0 + 1, u0, ch], a[v0 + 1, u0 + 1, ch]
    d = (1 - fv) * ((1 - fu) * d00 + fu * d10) + fv * ((1 - fu) * d01 + fu * d11)
    du = (1 - fv) * (d10 - d00) + fv * (d11 - d01)
    dv = (1 - fu) * (d01 - d00) + fu * (d11 - d10)
    miss = s < 0
    return np.where(miss, np.nan, d), np.where(miss, np.nan, du), np.where(miss, np.nan, dv)


def self_check():
    """Plate with a hole: atlas lookup must match exact contour distance."""
    import itertools

    def box(x0, y0, x1, y1, z0, z1, flip=False):
        c = np.array(list(itertools.product([x0, x1], [y0, y1], [z0, z1])), float)
        f = [(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
             (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)]
        f = np.array(f)[:, ::-1] if flip else np.array(f)
        return c, f
    # Phong: corners stay put, a coarse sphere triangle bulges back toward the sphere.
    V = np.array([[[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]])
    w, t = bary_grid(4)
    pts = phong_points(V, V, w)[0]
    assert np.allclose(pts[[0, 4, 14]], V[0]) and len(t) == 16, "phong corners moved"
    flat, ph = np.linalg.norm(w @ V[0], axis=1), np.linalg.norm(pts, axis=1)
    assert np.all(np.abs(ph - 1) <= np.abs(flat - 1) + 1e-9) and ph.min() > 0.85, "phong not round"

    c1, f1 = box(-10, -8, 10, 8, 0, 1.2)
    c2, f2 = box(-2, -2, 2, 2, 0, 1.2, flip=True)
    P, tri = np.vstack([c1, c2]), np.vstack([f1, f2 + 8])
    rng = np.random.default_rng(101)
    for h, top_layer in ((0.20, 5), (0.12, 9)):
        lay, atlas, index, _ = build_fields(P, tri, h=h)
        x, y = rng.uniform(-9.9, 9.9, 4000), rng.uniform(-7.9, 7.9, 4000)
        keep = (np.abs(x) > 2.05) | (np.abs(y) > 2.05)
        x, y = x[keep], y[keep]
        d, du, dv = lookup(lay, atlas, index, np.full(x.shape, top_layer), x, y)
        exact = np.minimum.reduce([10 - np.abs(x), 8 - np.abs(y),
                                   np.where(np.abs(y) <= 2, np.abs(x) - 2, np.inf),
                                   np.where(np.abs(x) <= 2, np.abs(y) - 2, np.inf),
                                   np.hypot(np.abs(x) - 2, np.abs(y) - 2)])
        exact = np.minimum(exact, CLAMP)
        ok = ~np.isnan(d)
        err = np.abs(d[ok] - exact[ok])
        near = exact[ok] < CLAMP - TEXEL  # clamp knee is allowed to blur
        assert ok.mean() > 0.99, f"top layer blocks missing: {ok.mean():.3f}"
        assert err[near].max() < 0.25 * TEXEL, f"atlas error {err[near].max():.4f} mm"
        # Gradient must point inward (away from the contour), i.e. along +d. Near
        # the outer edge x=+10 that is -x; it drives the perimeter bead normals.
        edge = ok & (x > 9.0) & (np.abs(y) < 6.0)
        gdir = np.arctan2(dv[edge], du[edge])
        assert np.all(np.abs(np.abs(gdir) - math.pi) < 0.05), "contour gradient direction wrong"
        # Layer convention: flat top -> its tread layer, bed -> 0, stable under noise.
        z = 1.2 + rng.normal(0, 1e-4, 1000)
        assert np.all(np.floor((z + Z_EPS) / h - 0.5) == top_layer)
        assert np.all(np.floor((0 + Z_EPS) / h + 0.5) == 0)
        print(f"SELF-CHECK OK h={h}: blocks={lay['blocks']} max_err={err[near].max():.4f} mm")


# ----------------------------------------------------------------------------
# Blender side
# ----------------------------------------------------------------------------


class S:
    """Node socket with arithmetic, so the shading model reads like the math."""

    def __init__(self, g, sock, depth):
        self.g, self.sock, self.d = g, sock, depth

    def __add__(s, o): return s.g.m("ADD", s, o)
    def __radd__(s, o): return s.g.m("ADD", o, s)
    def __sub__(s, o): return s.g.m("SUBTRACT", s, o)
    def __rsub__(s, o): return s.g.m("SUBTRACT", o, s)
    def __mul__(s, o): return s.g.m("MULTIPLY", s, o)
    def __rmul__(s, o): return s.g.m("MULTIPLY", o, s)
    def __truediv__(s, o): return s.g.m("DIVIDE", s, o)
    def __rtruediv__(s, o): return s.g.m("DIVIDE", o, s)
    def __neg__(s): return s.g.m("MULTIPLY", s, -1.0)
    def __lt__(s, o): return s.g.m("LESS_THAN", s, o)
    def __gt__(s, o): return s.g.m("GREATER_THAN", s, o)


class G:
    def __init__(self, nt):
        self.nt, self.rows = nt, {}

    def node(self, kind, depth, **props):
        n = self.nt.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        r = self.rows.get(depth, 0)
        self.rows[depth] = r + 1
        n.location = (depth * 190, -r * 36)
        n.hide = True
        return n

    def feed(self, sock, v):
        if isinstance(v, S):
            self.nt.links.new(v.sock, sock)
            return v.d
        sock.default_value = v
        return 0

    def m(self, op, a, b=0.0, c=None):
        d = max(x.d for x in (a, b, c) if isinstance(x, S)) + 1
        n = self.node("ShaderNodeMath", d, operation=op)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                self.feed(n.inputs[i], v)
        return S(self, n.outputs[0], d)

    def vec(self, x, y, z=0.0):
        d = max([v.d for v in (x, y, z) if isinstance(v, S)] + [0]) + 1
        n = self.node("ShaderNodeCombineXYZ", d)
        for i, v in enumerate((x, y, z)):
            self.feed(n.inputs[i], v)
        return S(self, n.outputs[0], d)

    def vm(self, op, a, b=None, out=0):
        d = max(x.d for x in (a, b) if isinstance(x, S)) + 1
        n = self.node("ShaderNodeVectorMath", d, operation=op)
        self.feed(n.inputs[0], a)
        if b is not None:
            self.feed(n.inputs["Scale" if op == "SCALE" else 1], b)
        return S(self, n.outputs[out], d)

    def dot(self, a, b): return self.vm("DOT_PRODUCT", a, b, out=1)
    def floor(self, a): return self.m("FLOOR", a)
    def fract(self, a): return self.m("FRACT", a)
    def abs(self, a): return self.m("ABSOLUTE", a)
    def sqrt(self, a): return self.m("SQRT", a)
    def pow(self, a, b): return self.m("POWER", a, b)
    def mod(self, a, b): return self.m("FLOORED_MODULO", a, b)
    def mn(self, a, b): return self.m("MINIMUM", a, b)
    def mx(self, a, b): return self.m("MAXIMUM", a, b)
    def sin(self, a): return self.m("SINE", a)
    def cos(self, a): return self.m("COSINE", a)

    def sel(self, f, a, b):
        """f in {0,1}: a if f==0 else b."""
        d = max(x.d for x in (f, a, b) if isinstance(x, S)) + 1
        n = self.node("ShaderNodeMix", d, data_type="FLOAT", clamp_factor=True)
        self.feed(n.inputs["Factor"], f)
        self.feed(n.inputs[2], a)
        self.feed(n.inputs[3], b)
        return S(self, n.outputs[0], d)

    def tex(self, img, u, v, interp):
        uv = self.vec(u, v)
        n = self.node("ShaderNodeTexImage", uv.d + 1, image=img, interpolation=interp,
                      extension="EXTEND")
        self.feed(n.inputs["Vector"], uv)
        sep = self.node("ShaderNodeSeparateColor", uv.d + 2)
        self.nt.links.new(n.outputs["Color"], sep.inputs[0])
        return S(self, sep.outputs[0], uv.d + 2)

    def voronoi(self, v, scale):
        """Particles: (distance to nearest cell point, [R, G, B] random per cell)."""
        d = max(x.d for x in (v, scale) if isinstance(x, S)) + 1
        n = self.node("ShaderNodeTexVoronoi", d, voronoi_dimensions="3D", feature="F1")
        self.feed(n.inputs["Vector"], v)
        self.feed(n.inputs["Scale"], scale)
        sep = self.node("ShaderNodeSeparateColor", d + 1)
        self.nt.links.new(n.outputs["Color"], sep.inputs[0])
        return S(self, n.outputs["Distance"], d), [S(self, sep.outputs[i], d + 1) for i in range(3)]

    def noise(self, v, scale):
        d = v.d + 1
        n = self.node("ShaderNodeTexNoise", d, noise_dimensions="3D")
        n.inputs["Detail"].default_value = 2.0
        n.inputs["Roughness"].default_value = 0.6
        self.feed(n.inputs["Vector"], v)
        n.inputs["Scale"].default_value = scale
        return S(self, n.outputs["Fac"], d)

    def tex_channel(self, img, u, v, w_rgb, w_a):
        """Closest texel of a channel-packed image, one channel picked by one-hot
        weights: dot(rgb, w_rgb) + alpha * w_a."""
        uv = self.vec(u, v)
        n = self.node("ShaderNodeTexImage", uv.d + 1, image=img, interpolation="Closest",
                      extension="EXTEND")
        self.feed(n.inputs["Vector"], uv)
        rgb, alpha = S(self, n.outputs["Color"], uv.d + 1), S(self, n.outputs["Alpha"], uv.d + 1)
        return self.dot(rgb, w_rgb) + alpha * w_a

    def tex4(self, img, u, v):
        """Nearest-texel RGBA tap (img alpha_mode CHANNEL_PACKED): [r, g, b, a]."""
        uv = self.vec(u, v)
        n = self.node("ShaderNodeTexImage", uv.d + 1, image=img, interpolation="Closest",
                      extension="EXTEND")
        self.feed(n.inputs["Vector"], uv)
        sep = self.node("ShaderNodeSeparateColor", uv.d + 2)
        self.nt.links.new(n.outputs["Color"], sep.inputs[0])
        return [S(self, sep.outputs[i], uv.d + 2) for i in range(3)] + [
            S(self, n.outputs["Alpha"], uv.d + 1)]

    def white(self, *xyz):
        v = self.vec(*xyz)
        n = self.node("ShaderNodeTexWhiteNoise", v.d + 1, noise_dimensions="3D")
        self.feed(n.inputs["Vector"], v)
        return S(self, n.outputs["Value"], v.d + 1)


def settings_group(name=SETTINGS_GROUP):
    """Shared look parameters: one Value/RGB node per setting, exposed as group
    outputs. Editing a node here updates every material that uses the group.
    Missing settings are added, so older files pick up new parameters."""
    import bpy
    ng = bpy.data.node_groups.get(name)
    if ng is None:
        ng = bpy.data.node_groups.new(name, "ShaderNodeTree")
        ng["fdm_sf_settings"] = True
    out = next((n for n in ng.nodes if n.bl_idname == "NodeGroupOutput"), None)
    if out is None:
        out = ng.nodes.new("NodeGroupOutput")
        out.location = (400, 0)
    have = {it.name for it in ng.interface.items_tree if it.item_type == "SOCKET"}
    for i, (key, default) in enumerate(SETTINGS.items()):
        if key in have:
            continue
        color = isinstance(default, tuple)
        ng.interface.new_socket(key, in_out="OUTPUT",
                                socket_type="NodeSocketColor" if color else "NodeSocketFloat")
        n = ng.nodes.new("ShaderNodeRGB" if color else "ShaderNodeValue")
        n.name = n.label = key
        n.location = (0, -i * 90)
        n.outputs[0].default_value = default
        ng.links.new(n.outputs[0], out.inputs[key])
    return ng


def setting_socket(ng, key):
    """The editable socket that holds a setting's value."""
    return ng.nodes[key].outputs[0]


# Outputs of an object's look group, for use in any material of that object.
GROUP_OUTPUTS = (
    ("Shader", "NodeSocketShader"),     # the complete look, Diagnostic View included
    ("Base Color", "NodeSocketColor"),
    ("Roughness", "NodeSocketFloat"),
    ("Normal", "NodeSocketVector"),     # world space, for a BSDF's Normal input
    ("Wall", "NodeSocketFloat"),        # 1 on risers
    ("Perimeter", "NodeSocketFloat"),   # 1 on perimeter lines of a tread
    ("Seam", "NodeSocketFloat"),        # 1 on the wall around a seam
    ("Outline Map", "NodeSocketFloat"),  # 1 where the stored outline field is read
)


def build_group(ng, A, b, lay, atlas_img, index_img, settings, mm_per_unit, seam_img=None):
    """Fill the shader node group ng (emptied first) with one object's look.
    A, b: object-space -> print-mm affine frozen at slice time. seam_img: the
    build_seams texture (None: no seam).

    The printed surface normal is built analytically instead of with a Bump
    node: risers face horizontally along the smooth shading normal and treads
    face straight up/down, each tilted by its bead cross-section. Nothing is
    differentiated over the triangles, so smooth shading is respected and low
    poly facets do not show through."""
    nt = ng
    nt.nodes.clear()
    # Keep existing sockets: removing one drops the links to it in every material.
    have = {it.name for it in nt.interface.items_tree if it.item_type == "SOCKET"}
    for key, kind in GROUP_OUTPUTS:
        if key not in have:
            nt.interface.new_socket(key, in_out="OUTPUT", socket_type=kind)
    g = G(nt)
    tc = g.node("ShaderNodeTexCoord", 0)
    gs = g.node("ShaderNodeGroup", 0, node_tree=settings, label="Settings (shared)")
    gs.hide = False
    P = {k: S(g, gs.outputs[k], 0) for k in SETTINGS}
    Po, No = S(g, tc.outputs["Object"], 0), S(g, tc.outputs["Normal"], 0)
    # Phong: p + PHONG * (c - M p), M = interpolated n n^T, c = interpolated (v.n) n.
    # Attributes come from the "FDM Phong" modifier; without it they read 0: plain p.
    att = [S(g, g.node("ShaderNodeAttribute", 0, attribute_name=n).outputs["Vector"], 0)
           for n in PHONG_ATTRS]
    ax = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    nn, nm, pc = ([g.dot(v, e) for e in ax] for v in att)
    pp = [g.dot(Po, e) for e in ax]
    M = [[nn[0], nm[0], nm[1]], [nm[0], nn[1], nm[2]], [nm[1], nm[2], nn[2]]]
    off = g.vec(*(PHONG * (pc[i] - (M[i][0] * pp[0] + M[i][1] * pp[1] + M[i][2] * pp[2]))
                  for i in range(3)))
    off_mm = g.vm("LENGTH", g.vec(*(g.dot(off, tuple(A[i])) for i in range(3))), out=1)
    fade = g.mn(g.mx(2.0 - off_mm / PHONG_MAX, 0.0), 1.0)
    Ps = g.vm("ADD", Po, g.vm("SCALE", off, fade))
    Ninv = np.linalg.inv(A).T
    x, y, z = (g.dot(Ps, tuple(A[i])) + float(b[i]) for i in range(3))
    Np = g.vm("NORMALIZE", g.vec(*(g.dot(No, tuple(Ninv[i])) for i in range(3))))
    nz = g.dot(Np, (0.0, 0.0, 1.0))
    Hd = g.vm("NORMALIZE", g.vec(g.dot(Np, (1.0, 0.0, 0.0)), g.dot(Np, (0.0, 1.0, 0.0))))
    hx, hy = g.dot(Hd, (1.0, 0.0, 0.0)), g.dot(Hd, (0.0, 1.0, 0.0))
    h, texel = lay["h"], lay["texel"]

    # --- staircase: riser fraction r = 1 - nz^2, mirrored for down-facing ------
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

    # --- tread contour distance + direction: sparse atlas, analytic on slopes --
    gx, gy = (x - lay["x0"]) / texel, (y - lay["y0"]) / texel
    bx = g.mn(g.mx(g.floor(gx / BLOCK), 0.0), lay["nbx"] - 1.0)
    by = g.mn(g.mx(g.floor(gy / BLOCK), 0.0), lay["nby"] - 1.0)
    jc = g.mn(g.mx(j_tread, 0.0), lay["nl"] - 1.0)
    col = g.mod(jc, lay["lx"]) * lay["nbx"] + bx
    row = g.floor(jc / lay["lx"]) * lay["nby"] + by
    slot = g.tex(index_img, (col + 0.5) / lay["iw"], (row + 0.5) / lay["ih"], "Closest")
    tile = g.floor((slot + 0.5) / ATLAS_CH)
    ch = slot - tile * ATLAS_CH  # RGBA channel holding this slot
    w = [g.m("COMPARE", ch, float(c), 0.5) for c in range(ATLAS_CH)]
    w_rgb = g.vec(w[0], w[1], w[2])
    sy = g.floor((tile + 0.5) / lay["sx"])
    sx = tile - sy * lay["sx"]
    U = sx * (BLOCK + 2) + 1 + gx - bx * BLOCK - 0.5
    V = sy * (BLOCK + 2) + 1 + gy - by * BLOCK - 0.5
    u0, v0 = g.floor(U), g.floor(V)
    fu, fv = U - u0, V - v0
    tap = {(i, k): g.tex_channel(atlas_img, (u0 + (i + 0.5)) / lay["aw"],
                                 (v0 + (k + 0.5)) / lay["ah"], w_rgb, w[3])
           for i in (0, 1) for k in (0, 1)}
    d00, d10, d01, d11 = tap[0, 0], tap[1, 0], tap[0, 1], tap[1, 1]
    d_atlas = (1.0 - fv) * ((1.0 - fu) * d00 + fu * d10) + fv * ((1.0 - fu) * d01 + fu * d11)
    grad = g.vm("NORMALIZE", g.vec((1.0 - fv) * (d10 - d00) + fv * (d11 - d01),
                                   (1.0 - fu) * (d01 - d00) + fu * (d11 - d10)))
    hit = slot > -0.5
    tread_w = h * a / g.sqrt(r)
    d = g.sel(hit, tau * tread_w, d_atlas)
    # direction of increasing d (inward); on slopes that is up/into the slope
    gdx = g.sel(hit, -hx, g.dot(grad, (1.0, 0.0, 0.0)))
    gdy = g.sel(hit, -hy, g.dot(grad, (0.0, 1.0, 0.0)))

    # --- tread roads: perimeter iso-bands, then rectilinear skin --------------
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

    # --- filler: fibre streaks along the bead, particles, tone, glints ---------
    # sn is constant along a bead and changes across it: lines parallel to the extrusion.
    sn = g.white(g.sel(is_riser, k, j_riser), g.floor(g.sel(is_riser, v * spacing, u * h) / STREAK_PITCH),
                 g.sel(is_riser, 6.0, 5.0)) - 0.5
    vdist, (vr, vg, vb) = g.voronoi(g.vec(x, y, z), g.m("DIVIDE", 1.0, P["grain_size"]))
    fm = g.mn(g.mx(1.6 - vdist * 3.0, 0.0), 1.0)  # particle disc
    glint_m = P["glint"] * ((vg < GLINT_FRAC) * fm)
    # Tone varies along the extrusion only: sample at the bead centreline (tread: remove the
    # across-road offset; wall: z is dropped) and shift the noise per layer and per road.
    off = (v - 0.5) * spacing
    mot = g.noise(g.vec(g.sel(is_riser, x - off * road_x, x), g.sel(is_riser, y - off * road_y, y),
                        g.sel(is_riser, j_tread * MOTTLE_LAYER + k * MOTTLE_ROAD,
                              j_riser * MOTTLE_LAYER)), 1.0 / MOTTLE_MM) - 0.5
    # Every filler term is amount * pattern, so amount 0 folds away in Cycles.
    tone = g.mx(1.0 + P["grain"] * ((vr - 0.5) * 2.0 * fm) + P["streak"] * (STREAK_TONE * 2.0 * sn)
                + P["mottle"] * (MOTTLE_GAIN * mot), 0.0)
    tilt_s = P["streak"] * (2.0 * STREAK_TILT * sn)

    t_tread = P["relief"] * depth * road_var / spacing * bead_slope(wv, expo) + tilt_s

    # --- wall bead per riser: tilts up at its top, down at its bottom --------
    layer_var = 1.0 + (g.white(j_riser, 7.0, 0.0) - 0.5) * (2.0 * P["layer_jitter"])
    t_riser = s * (P["relief"] * WALL_BEAD[0] / h) * layer_var * bead_slope(wu, WALL_BEAD[1]) + tilt_s

    # --- seam zit: bump of height H (1 - rho^2/R^2)^2 around this layer's seam --
    wall_x, wall_y, near_seam = hx, hy, 0.0
    if seam_img is not None:
        jr = g.mn(g.mx(j_riser, 0.0), lay["nl"] - 1.0)
        col_r = g.mod(jr, lay["lx"]) * lay["nbx"] + bx
        row_r = g.floor(jr / lay["lx"]) * lay["nby"] + by
        sm = g.tex4(seam_img, (col_r + 0.5) / lay["iw"], (row_r + 0.5) / lay["ih"])
        bs = BLOCK * texel
        ex = x - (lay["x0"] + 0.5 * bs) - bx * bs
        ey = y - (lay["y0"] + 0.5 * bs) - by * bs
        tx, ty = -hy, hx  # along the wall
        zw, ze = [], []
        for i in (0, 2):
            dx, dy = ex - sm[i], ey - sm[i + 1]
            w = g.mx(1.0 - (dx * dx + dy * dy) * (1.0 / SEAM_R ** 2), 0.0)
            zw.append(w)
            ze.append(w * (dx * tx + dy * ty))
        size = SEAM_ZIT * (0.5 + g.white(j_riser, 11.0, 0.0))  # blobs vary per layer
        # surface normal tilts by -dZ/d(along wall) = 4 H w e / R^2
        tilt = P["relief"] * size * (4.0 / SEAM_R ** 2) * (ze[0] + ze[1])
        wall_x, wall_y = hx + tilt * tx, hy + tilt * ty
        wsum = zw[0] + zw[1]
        t_riser = t_riser * (1.0 + size * (1.0 / WALL_BEAD[0]) * wsum * wsum)  # rounder bead
        near_seam = wsum > 0.0

    gl = glint_m * (2.0 * GLINT_TILT)
    n_print = g.vec(g.sel(is_riser, t_tread * road_x, wall_x) + gl * (vb - 0.5),
                    g.sel(is_riser, t_tread * road_y, wall_y) + gl * (vr - 0.5),
                    g.sel(is_riser, s, t_riser))
    # print frame -> object (normals transform by A^T) -> world
    n_obj = g.vec(*(g.dot(n_print, tuple(A[:, i])) for i in range(3)))
    D = n_obj.d + 1
    xf = g.node("ShaderNodeVectorTransform", D, vector_type="NORMAL",
                convert_from="OBJECT", convert_to="WORLD")
    g.feed(xf.inputs["Vector"], n_obj)  # by name: Blender 5.3 put a hidden input first
    n_w = S(g, xf.outputs[0], D)
    # Reflection guard. A tread normal points straight up, so on a slope its mirror ray can
    # dip below the surface. Cycles then bends the normal per facet of the render mesh, which
    # shows as triangles on coarse smooth meshes. Do the same against the smooth surface
    # normal instead: where the ray gets within OCC_T of the surface, blend towards it.
    xs = g.node("ShaderNodeVectorTransform", D, vector_type="NORMAL",
                convert_from="OBJECT", convert_to="WORLD")
    g.feed(xs.inputs["Vector"], No)
    ns_w = g.vm("NORMALIZE", S(g, xs.outputs[0], D))
    V = S(g, g.node("ShaderNodeNewGeometry", D).outputs["Incoming"], D)
    R = g.vm("SUBTRACT", g.vm("SCALE", n_w, 2.0 * g.dot(n_w, V)), V)
    wg = g.mn(g.mx(1.0 - g.dot(R, ns_w) * (1.0 / OCC_T), 0.0), 1.0)
    wg = wg * wg * (3.0 - 2.0 * wg)
    n_f = g.vm("NORMALIZE", g.vm("ADD", g.vm("SCALE", n_w, 1.0 - wg), g.vm("SCALE", ns_w, wg)))
    bsdf = g.node("ShaderNodeBsdfPrincipled", D + 1)
    nt.links.new(n_f.sock, bsdf.inputs["Normal"])
    valley = g.sel(is_riser, g.abs(wv), g.abs(wu))
    base = g.vm("SCALE", P["color"], tone)
    rough = ((P["roughness"] + 0.12 * g.pow(valley, 4.0) + P["streak"] * (0.4 * sn))
             * (1.0 - 0.85 * glint_m))
    g.feed(bsdf.inputs["Base Color"], base)
    g.feed(bsdf.inputs["Roughness"], rough)
    g.feed(bsdf.inputs["Subsurface Weight"], P["subsurface"])
    g.feed(bsdf.inputs["Transmission Weight"], P["transmission"])
    bsdf.inputs["Subsurface Scale"].default_value = SUBSURFACE_MM / mm_per_unit
    bsdf.inputs["Subsurface Radius"].default_value = (1.0, 1.0, 1.0)

    # Diagnostic: red = riser, green = perimeter tread, blue = atlas hit, yellow = seam.
    em = g.node("ShaderNodeEmission", D + 1)
    g.feed(em.inputs["Color"], g.vec(is_riser, g.sel(is_riser, perim, near_seam), hit))
    mix = g.node("ShaderNodeMixShader", D + 2)
    g.feed(mix.inputs["Fac"], P["diagnostic"])
    nt.links.new(bsdf.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    out = g.node("NodeGroupOutput", D + 3)
    out.hide = False
    nt.links.new(mix.outputs[0], out.inputs["Shader"])
    for key, v in (("Base Color", base), ("Roughness", rough), ("Normal", n_f), ("Wall", is_riser),
                   ("Perimeter", g.sel(is_riser, perim, 0.0)), ("Outline Map", hit),
                   ("Seam", g.sel(is_riser, 0.0, near_seam) if seam_img is not None else 0.0)):
        g.feed(out.inputs[key], v)
    return ng


def build_material(name, group):
    """A material that shows an object's look group as it is. The rest of its node
    tree is the user's: slicing again rebuilds only the group."""
    import bpy
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:  # Blender < 5.0: node materials are opt-in
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    gn = nt.nodes.new("ShaderNodeGroup")
    gn.node_tree = group
    gn.width = 200
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    nt.links.new(gn.outputs["Shader"], out.inputs["Surface"])
    return mat


SWAPPING = False   # set while render settings are applied; the depsgraph handler ignores it


@contextlib.contextmanager
def render_modifier_settings(obj):
    """Apply each modifier's render settings (visibility, Subdivision / Multires levels)
    for the duration of the block. Python cannot get a render-mode depsgraph, and the
    viewport one would slice a different surface than Cycles renders. Only settings that
    differ are touched; the edits (and their restore) are evaluated inside the block so
    the add-on's depsgraph handler does not read them as a geometry edit."""
    global SWAPPING
    import bpy
    saved = []
    for m in obj.modifiers:
        want_levels = m.render_levels if hasattr(m, "render_levels") and hasattr(m, "levels") else None
        if m.show_viewport != m.show_render or (want_levels is not None and m.levels != want_levels):
            saved.append((m, m.show_viewport, getattr(m, "levels", None)))
    if not saved:
        yield
        return
    SWAPPING = True
    try:
        for m, _, _ in saved:
            m.show_viewport = m.show_render
            if hasattr(m, "render_levels") and hasattr(m, "levels"):
                m.levels = m.render_levels
        yield
    finally:
        for m, show, levels in saved:
            m.show_viewport = show
            if levels is not None:
                m.levels = levels
        bpy.context.evaluated_depsgraph_get()
        SWAPPING = False


def mesh_arrays(obj, geometry_only=False):
    """Evaluated (co, tri, loops-per-tri, corner normals); geometry_only returns just
    (co, tri), which is all geometry_hash needs and about 2x cheaper."""
    import bpy
    with render_modifier_settings(obj):
        deps = bpy.context.evaluated_depsgraph_get()
        ev = obj.evaluated_get(deps)
        me = ev.to_mesh()
        return _mesh_to_arrays(me, ev, geometry_only)


def _mesh_to_arrays(me, ev, geometry_only):
    me.calc_loop_triangles()
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    tri = np.empty(len(me.loop_triangles) * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    if geometry_only:
        ev.to_mesh_clear()
        return co.reshape(-1, 3), tri.reshape(-1, 3)
    tl = np.empty(len(me.loop_triangles) * 3, np.int64)
    me.loop_triangles.foreach_get("loops", tl)
    cn = np.empty(len(me.loops) * 3)
    me.corner_normals.foreach_get("vector", cn)
    ev.to_mesh_clear()
    return co.reshape(-1, 3), tri.reshape(-1, 3), tl.reshape(-1, 3), cn.reshape(-1, 3)


def geometry_hash(co, tri):
    return hashlib.blake2b(co.astype(np.float32).tobytes() + tri.tobytes(),
                           digest_size=8).hexdigest()


def field_memory_mb(*fields):
    """RAM the field images take once Blender loads them: every float image is held
    as RGBA float32 (16 bytes per texel), whatever the file stores."""
    texels = sum(f.shape[0] * f.shape[1] for f in fields)
    return round(texels * 16 / 1e6, 1)


def write_exr(path, arr, half):
    import OpenImageIO as oiio
    a = np.flipud(arr).astype(np.float32)
    a = np.ascontiguousarray(a if a.ndim == 3 else a[:, :, None])
    spec = oiio.ImageSpec(a.shape[1], a.shape[0], a.shape[2], oiio.HALF if half else oiio.FLOAT)
    spec.attribute("compression", "zip")
    out = oiio.ImageOutput.create(path)
    out.open(path, spec)
    out.write_image(a)
    out.close()


FIELD_KINDS = ("atlas", "index", "seam")


def field_paths(obj, out_dir):
    """Atlas / index EXR paths. Named after the .blend and the object, so two .blend
    files sharing a folder (both with a "Cube") never overwrite each other's fields."""
    import bpy
    stem = os.path.splitext(bpy.path.basename(bpy.data.filepath))[0] or "untitled"
    raw = f"{stem}_{obj.name}"
    tag = bpy.path.clean_name(raw)
    if tag != raw:  # "Part.001" and "Part_001" both clean to "Part_001": keep them apart
        tag += "_" + hashlib.blake2b(raw.encode(), digest_size=3).hexdigest()
    return {k: os.path.join(out_dir, f"{tag}_{k}.exr") for k in FIELD_KINDS}


def group_nodes(nt, flag):
    """Group nodes in nt whose node group carries the custom property flag."""
    return [n for n in nt.nodes if n.bl_idname == "ShaderNodeGroup" and n.node_tree
            and n.node_tree.get(flag)] if nt else []


def node_trees(owner):
    """A material's node tree (or a node group itself) and the look groups it uses.
    Files sliced before the look group had everything in the material."""
    nt = getattr(owner, "node_tree", owner) if owner else None
    return [nt] + [n.node_tree for n in group_nodes(nt, "fdm_sf")] if nt else []


def object_group(obj):
    """The object's look group: what its SliceField material shows, and what any
    other material can use. None for files sliced before it existed."""
    ng = obj.get("fdm_sf_group")
    if ng is None:
        found = group_nodes(getattr(fdm_material(obj), "node_tree", None), "fdm_sf")
        ng = found[0].node_tree if found else None
    return ng


def redirect(obj, prev, ng):
    """Point obj's materials that use the look group prev at ng. A material that another
    object also shows is copied first, with its edits, so only obj changes."""
    import bpy
    done = {}
    for slot in obj.material_slots:
        m = slot.material
        if m is None or prev not in node_trees(m):
            continue
        if m.name not in done:
            shared = any(o != obj and any(s.material == m for s in o.material_slots)
                         for o in bpy.data.objects)
            new = done[m.name] = m.copy() if shared else m
            for n in group_nodes(new.node_tree, "fdm_sf"):
                if n.node_tree == prev:
                    n.node_tree = ng
        if done[m.name] is not m:
            slot.link = "OBJECT"  # through the mesh it would change the other objects too
            slot.material = done[m.name]


def own_group(obj):
    """obj's look group. A Shift+D copy shares its original's group until it is sliced or
    made unique; then it gets a copy, and its materials are pointed at it."""
    import bpy
    prev = object_group(obj)
    if prev is None or not any(o != obj and object_group(o) == prev for o in bpy.data.objects):
        return prev
    ng = prev.copy()
    ng.name = f"FDM_SliceField_{obj.name}"
    obj["fdm_sf_group"] = ng
    redirect(obj, prev, ng)
    return ng


def field_images(mat):
    """{kind: image} used by an FDM material or look group (also recognises 0.2.0 files)."""
    found = {}
    for n in (n for nt in node_trees(mat) for n in nt.nodes):
        img = n.image if n.bl_idname == "ShaderNodeTexImage" else None
        if img is None:
            continue
        kind = img.get("fdm_sf") or next(
            (k for k in FIELD_KINDS if img.filepath.endswith(f"_{k}.exr")), None)
        if kind:
            found[kind] = img
    return found


def full_precision_index(img, kind):
    """Blender uploads float images to the GPU as half floats, which hold integers
    exactly only up to 2048. Index slots go far higher, so in EEVEE and the viewport
    a half index reads a neighbouring block's field."""
    if kind == "index" and img.use_half_precision and not img.library:
        img.use_half_precision = False


def fix_loaded_fields():
    """Files sliced before the index was forced to full precision."""
    import bpy
    for owner in [*bpy.data.materials, *bpy.data.node_groups]:
        if owner.get("fdm_sf"):
            for kind, img in field_images(owner).items():
                full_precision_index(img, kind)


def load_field_image(path, kind, pack):
    """A new non-colour image for a field EXR. Packed images are read into the .blend
    and their temp file deleted; external ones keep a blend-relative path."""
    import bpy
    img = bpy.data.images.load(path, check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    img["fdm_sf"] = kind
    if kind in ("atlas", "seam"):  # four independent channels: never (un)premultiply by alpha
        img.alpha_mode = "CHANNEL_PACKED"
    full_precision_index(img, kind)
    if pack:
        img.pack()
        os.remove(path)
    elif bpy.data.filepath:
        try:
            img.filepath = bpy.path.relpath(path)
        except ValueError:  # other drive on Windows: keep it absolute
            pass
    return img


def scene_mm_per_unit():
    """mm per Blender unit from the scene unit scale (default scene: 1 unit = 1 m)."""
    import bpy
    return bpy.context.scene.unit_settings.scale_length * 1000.0


def phong_points(V, Nc, w, A=np.eye(3)):
    """Phong-tessellated points (same math as the shader). V, Nc: (t,3,3) corner
    positions / unit normals, w: (k,3) barycentrics, A: object -> mm. -> (t,k,3)."""
    p = np.einsum("kc,tcd->tkd", w, V)
    proj = np.einsum("tkcd,tcd->tkc", p[:, :, None, :] - V[:, None], Nc)
    off = -PHONG * np.einsum("kc,tkc,tcd->tkd", w, proj, Nc)
    fade = np.clip(2.0 - np.linalg.norm(off @ A.T, axis=2, keepdims=True) / PHONG_MAX, 0, 1)
    return p + fade * off


def bary_grid(n):
    """Barycentric points and sub-triangles of an n x n triangle subdivision."""
    ij = [(i, j) for j in range(n + 1) for i in range(n + 1 - j)]
    at = {p: k for k, p in enumerate(ij)}
    w = np.array([(1 - (i + j) / n, i / n, j / n) for i, j in ij])
    t = [(at[i, j], at[i + 1, j], at[i, j + 1]) for i, j in ij if i + j < n]
    t += [(at[i + 1, j], at[i + 1, j + 1], at[i, j + 1]) for i, j in ij if i + j < n - 1]
    return w, np.array(t)


def phong_soup(V, Nc, A):
    """Subdivide curved triangles (object space) until the Phong surface is
    within PHONG_TOL mm. Returns a triangle soup (points, tris), object space."""
    cen = phong_points(V, Nc, np.full((1, 3), 1 / 3), A)[:, 0] - V.mean(1)
    n = np.clip(np.ceil(np.sqrt(np.linalg.norm(cen @ A.T, axis=1) / PHONG_TOL)), 1, 8).astype(int)
    pts, tris, base = [], [], 0
    for k in np.unique(n):
        sel = n == k
        w, t = bary_grid(int(k))
        p = phong_points(V[sel], Nc[sel], w, A)
        pts.append(p.reshape(-1, 3))
        tris.append((t[None] + (base + len(w) * np.arange(sel.sum()))[:, None, None]).reshape(-1, 3))
        base += p.shape[0] * p.shape[1]
    return np.concatenate(pts), np.concatenate(tris)


PHONG_GROUP = "FDM Phong Attributes"


def phong_node_group():
    """Geometry Nodes group storing per-corner n n^T and (p.n) n on the final
    (evaluated) mesh, so it works after Bevel, Subsurf, Weighted Normal, ..."""
    import bpy
    ng = bpy.data.node_groups.get(PHONG_GROUP)
    if ng:
        return ng
    ng = bpy.data.node_groups.new(PHONG_GROUP, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    nrm, pos = N.new("GeometryNodeInputNormal"), N.new("GeometryNodeInputPosition")
    sep, comb = N.new("ShaderNodeSeparateXYZ"), N.new("ShaderNodeCombineXYZ")
    L.new(nrm.outputs[0], sep.inputs[0])
    for i, (u, v) in enumerate(((0, 1), (0, 2), (1, 2))):
        m = N.new("ShaderNodeMath")
        m.operation = "MULTIPLY"
        L.new(sep.outputs[u], m.inputs[0])
        L.new(sep.outputs[v], m.inputs[1])
        L.new(m.outputs[0], comb.inputs[i])
    nn = N.new("ShaderNodeVectorMath")
    nn.operation = "MULTIPLY"
    L.new(nrm.outputs[0], nn.inputs[0])
    L.new(nrm.outputs[0], nn.inputs[1])
    dot, c = N.new("ShaderNodeVectorMath"), N.new("ShaderNodeVectorMath")
    dot.operation, c.operation = "DOT_PRODUCT", "SCALE"
    L.new(pos.outputs[0], dot.inputs[0])
    L.new(nrm.outputs[0], dot.inputs[1])
    L.new(nrm.outputs[0], c.inputs[0])
    L.new(dot.outputs["Value"], c.inputs["Scale"])
    geo = N.new("NodeGroupInput").outputs[0]
    for name, src in zip(PHONG_ATTRS, (nn.outputs[0], comb.outputs[0], c.outputs[0])):
        st = N.new("GeometryNodeStoreNamedAttribute")
        st.data_type, st.domain = "FLOAT_VECTOR", "CORNER"
        st.inputs["Name"].default_value = name
        L.new(geo, st.inputs["Geometry"])
        L.new(src, st.inputs["Value"])
        geo = st.outputs[0]
    L.new(geo, N.new("NodeGroupOutput").inputs[0])
    return ng


def phong_modifier(obj):
    return next((m for m in obj.modifiers if m.type == "NODES"
                 and m.node_group and m.node_group.name == PHONG_GROUP), None)


def ensure_phong_modifier(obj):
    """Last modifier in the stack; the shader reads its corner attributes."""
    mod = phong_modifier(obj)
    if mod is None:
        mod = obj.modifiers.new("FDM Phong", "NODES")
        mod.node_group = phong_node_group()
    mod.use_pin_to_last = True  # pinned, then moved past other pinned ones (Smooth by Angle)
    obj.modifiers.move(list(obj.modifiers).index(mod), len(obj.modifiers) - 1)
    mod.show_viewport = mod.show_render = True


def freeze(obj, mm_per_unit):
    """Object-space -> print-mm affine from the current world placement
    (each part independently centred in XY, min Z on the bed), plus the
    Phong-smoothed triangle soup to slice in print mm."""
    new_mod = phong_modifier(obj) is None
    ensure_phong_modifier(obj)
    co, tri, tl, cn = mesh_arrays(obj)
    if not len(tri):
        if new_mod:
            obj.modifiers.remove(phong_modifier(obj))
        raise RuntimeError("no faces to slice")
    M = np.array(obj.matrix_world)
    A = mm_per_unit * M[:3, :3]
    W = co @ A.T + mm_per_unit * M[:3, 3]
    lo, hi = W.min(0), W.max(0)
    b = mm_per_unit * M[:3, 3] - np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    ghash = geometry_hash(co, tri)
    co, tri = phong_soup(co[tri], cn[tl], A)
    return A, b, co @ A.T + b, tri, ghash


def fdm_material(obj):
    return next((s.material for s in obj.material_slots
                 if s.material and s.material.get("fdm_sf")), None)


def backup_slots(obj):
    """Remember each slot's link mode and object-linked material before the first
    slice, so remove_from() can put per-object overrides back. Kept across re-slices."""
    if "fdm_sf_links" in obj:
        return
    slots = obj.material_slots
    obj["fdm_sf_links"] = "".join("O" if s.link == "OBJECT" else "D" for s in slots)
    obj["fdm_sf_mats"] = {str(i): s.material for i, s in enumerate(slots)
                          if s.link == "OBJECT" and s.material and not s.material.get("fdm_sf")}


def migrate_legacy(me, keep=None):
    """0.2.0 put the FDM material on the mesh itself. Move it onto every object that
    shows it through that mesh slot (except keep), then clear the mesh slot, so
    migrating one linked duplicate leaves the others' look unchanged."""
    import bpy
    users = [o for o in bpy.data.objects if o.data == me and o != keep]
    for i, m in enumerate(me.materials):
        if not (m and m.get("fdm_sf")):
            continue
        for o in users:
            slot = o.material_slots[i]
            if slot.link == "DATA":
                backup_slots(o)
                slot.link = "OBJECT"
                slot.material = m
        me.materials[i] = None


def assign_material(obj, mat):
    """Show mat on every face through object-linked slots. The mesh keeps its own
    materials, so linked duplicates (shared mesh) each get their own placement and
    remove_from() restores the originals. A mesh without materials gets one empty slot,
    flagged so the last remove_from() takes it away again."""
    me = obj.data
    backup_slots(obj)
    migrate_legacy(me, keep=obj)
    if not me.materials:
        me.materials.append(None)
        me["fdm_sf_slot"] = True
    for slot in obj.material_slots:
        slot.link = "OBJECT"
        slot.material = mat


def drop_unused(mat, imgs, group=None):
    """Remove an FDM material, look group and field images once nothing uses them."""
    import bpy
    if mat and mat.users == 0:
        bpy.data.materials.remove(mat)
    if group and group.users == 0:
        bpy.data.node_groups.remove(group)
    for img in imgs:
        if img.users == 0:
            bpy.data.images.remove(img)


def remove_from(obj):
    """Undo apply_to: the object's slots get their original link mode and materials back
    and the FDM Phong modifier goes. The FDM material and images go once no other
    object uses them."""
    import bpy
    mat, group = fdm_material(obj), object_group(obj)
    imgs = {*field_images(mat).values(), *field_images(group).values()}
    me = obj.data
    migrate_legacy(me, keep=obj)
    links = obj.get("fdm_sf_links", "")
    mats = obj.get("fdm_sf_mats", {})
    for i, slot in enumerate(obj.material_slots):
        if not (slot.link == "OBJECT" and slot.material and slot.material.get("fdm_sf")):
            continue  # not ours, or changed by the user since
        if i < len(links) and links[i] == "O":
            slot.material = mats.get(str(i))
        else:
            slot.material = None
            slot.link = "DATA"
    users = [o for o in bpy.data.objects if o.data == me]
    if me.get("fdm_sf_slot") and not any(o != obj and fdm_material(o) for o in users):
        # The slot is ours, but keep it if someone put their own material in it since.
        overrides = any(s.link == "OBJECT" and s.material for o in users
                        for s in o.material_slots)
        if list(me.materials) == [None] and not overrides:
            me.materials.clear()
        del me["fdm_sf_slot"]
    mod = phong_modifier(obj)
    if mod:
        obj.modifiers.remove(mod)
    for key in ("fdm_sf", "fdm_sf_links", "fdm_sf_mats", "fdm_sf_group"):
        if key in obj:
            del obj[key]
    drop_unused(mat, imgs, group)  # a user material that uses the group keeps it


def settings_of(mat):
    """The settings group used by an FDM material or look group."""
    found = [n for nt in node_trees(mat) for n in group_nodes(nt, "fdm_sf_settings")]
    return found[0].node_tree if found else None


def object_settings(obj):
    return settings_of(object_group(obj)) or settings_of(fdm_material(obj))


BAKE_UV = "SliceField Bake"
BAKE_MAPS = ("basecolor", "roughness", "normal")


def bake_uv(obj, margin):
    """The UV map to bake into: BAKE_UV, made with Smart UV Project, islands `margin` apart
    (fraction of the map). Later bakes at the same margin keep it, so earlier maps stay
    valid. It becomes the active and render map."""
    import bpy
    me = obj.data
    uv = me.uv_layers.get(BAKE_UV)
    if uv is None or me.get("fdm_sf_uv_margin") != margin:
        uv = uv or me.uv_layers.new(name=BAKE_UV)
        me.uv_layers.active = uv
        view_layer = bpy.context.view_layer
        prev_active = view_layer.objects.active
        with bpy.context.temp_override(active_object=obj, object=obj, selected_objects=[obj],
                                       selected_editable_objects=[obj]):
            sel = np.empty(len(me.polygons), bool)
            me.polygons.foreach_get("select", sel)
            view_layer.objects.active = obj
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            # correct_aspect would read the field atlas in the SliceField material
            bpy.ops.uv.smart_project(island_margin=margin, margin_method="FRACTION",
                                     area_weight=1.0, correct_aspect=False,
                                     scale_to_bounds=False)
            bpy.ops.object.mode_set(mode="OBJECT")
            me.polygons.foreach_set("select", sel)
            view_layer.objects.active = prev_active
        me["fdm_sf_uv_margin"] = margin
        uv = me.uv_layers[BAKE_UV]  # edit mode reallocates the layers: the old handle is gone
    me.uv_layers.active = uv
    uv.active_render = True
    return uv


def texel_mm(obj, uv_name, size):
    """Mean texel edge on the print in mm, from the evaluated mesh: surface area over
    the area its UVs cover in a size x size image."""
    import bpy
    deps = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(deps)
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


def _srgb(c):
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


@contextlib.contextmanager
def _bake_scene(scene, samples):
    """Cycles with `samples`, viewed from above the surface, for the block; the scene's own
    settings come back after."""
    cy, bk = scene.cycles, scene.render.bake
    saved = (scene.render.engine, cy.samples, cy.use_denoising, bk.view_from)
    scene.render.engine = "CYCLES"
    cy.samples, cy.use_denoising, bk.view_from = samples, False, "ABOVE_SURFACE"
    try:
        yield
    finally:
        scene.render.engine = saved[0]
        cy.samples, cy.use_denoising, bk.view_from = saved[1:]


def bake_material(obj, group, img, uv_name):
    """A throwaway material: the look group into an Emission (colour, roughness) or a
    Diffuse BSDF (normal), and the image node Cycles bakes into."""
    import bpy
    mat = bpy.data.materials.new(f"{obj.name} bake")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    gn = nt.nodes.new("ShaderNodeGroup")
    gn.node_tree = group
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    df = nt.nodes.new("ShaderNodeBsdfDiffuse")
    # The reflection guard sees the bake's view straight down the smooth normal, which
    # matched renders of the look closer than the unguarded normal.
    nt.links.new(gn.outputs["Normal"], df.inputs["Normal"])
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.uv_map = uv_name
    nt.links.new(uvn.outputs[0], tex.inputs["Vector"])
    nt.nodes.active = tex
    return mat, gn, out, em, df


def pbr_material(obj, images, settings, uv_name):
    """<object> PBR: a plain Principled BSDF on the baked maps, which glTF, FBX and USD
    export as is. Subsurface and transmission are constant over the part: copied over."""
    import bpy
    name = f"{obj.name} PBR"
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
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
    nm.uv_map = uvn.uv_map
    nm.location = (-250, -350)
    nt.links.new(nm.outputs[0], bsdf.inputs["Normal"])
    for i, (kind, dst) in enumerate((("basecolor", bsdf.inputs["Base Color"]),
                                     ("roughness", bsdf.inputs["Roughness"]),
                                     ("normal", nm.inputs["Color"]))):
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = images[kind]
        tex.location = (-600, 300 - i * 300)
        nt.links.new(uvn.outputs[0], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Color"], dst)
    if settings:
        for key, sock in (("subsurface", "Subsurface Weight"),
                          ("transmission", "Transmission Weight")):
            if key in settings.nodes:
                bsdf.inputs[sock].default_value = setting_socket(settings, key).default_value
        bsdf.inputs["Subsurface Radius"].default_value = (1.0, 1.0, 1.0)
        bsdf.inputs["Subsurface Scale"].default_value = (SUBSURFACE_MM
                                                         / obj["fdm_sf"]["mm_per_unit"])
    return mat


def bake_pbr(obj, out_dir, size=2048, samples=16, margin=16, directx=False, uv="NEW"):
    """Bake obj's look (its look group, not other material edits) into PNG maps for other
    engines: <name>_basecolor (sRGB), _roughness (8 bit) and _normal (tangent space,
    16 bit, OpenGL Y+ as in Blender, glTF, Unity and Godot); directx also writes
    _normal_dx (Y-, Unreal). uv "NEW" bakes into the BAKE_UV map (made with Smart UV Project if
    missing), "ACTIVE" into the active UV map. Metallic is 0 everywhere, so it gets no
    map. Returns dict(paths, material, texel_mm)."""
    import bpy
    group = object_group(obj)
    if group is None:
        raise RuntimeError("slice again first: the file is older than the look group")
    if obj.library or obj.data.library or obj.override_library:
        raise RuntimeError("linked from a library; make it local first")
    if uv == "ACTIVE":
        if obj.data.uv_layers.active is None:
            raise RuntimeError("no UV map: use a new UV map")
        uv_name = obj.data.uv_layers.active.name
    else:
        # one margin between islands: each keeps half of it, enough for mipmaps, and
        # Benchy at 4096 gets 0.046 mm texels instead of 0.074 mm with two
        uv_name = bake_uv(obj, margin / size).name
    out_dir = bpy.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    stem = bpy.path.clean_name(obj.name)
    paths = {k: os.path.join(out_dir, f"{stem}_{k}.png") for k in BAKE_MAPS}
    t0 = time.time()
    img = bpy.data.images.new(f"{obj.name} bake", size, size, alpha=False,
                              float_buffer=True, is_data=True)
    mat, gn, out, em, df = bake_material(obj, group, img, uv_name)
    saved = [(s.link, s.material) for s in obj.material_slots]
    buf = np.empty(size * size * 4, np.float32)
    try:
        for s in obj.material_slots:
            s.material = mat
        with _bake_scene(bpy.context.scene, samples), \
                bpy.context.temp_override(active_object=obj, object=obj,
                                          selected_objects=[obj],
                                          selected_editable_objects=[obj]):
            for kind in BAKE_MAPS:
                links = mat.node_tree.links
                for lk in list(out.inputs["Surface"].links) + list(em.inputs["Color"].links):
                    links.remove(lk)
                if kind == "normal":
                    links.new(df.outputs[0], out.inputs["Surface"])
                else:
                    src = gn.outputs["Base Color" if kind == "basecolor" else "Roughness"]
                    links.new(src, em.inputs["Color"])
                    links.new(em.outputs[0], out.inputs["Surface"])
                bpy.ops.object.bake(type="NORMAL" if kind == "normal" else "EMIT",
                                    normal_space="TANGENT", normal_r="POS_X",
                                    normal_g="POS_Y", normal_b="POS_Z", margin=margin,
                                    margin_type="EXTEND", use_clear=True,
                                    use_selected_to_active=False, target="IMAGE_TEXTURES")
                img.pixels.foreach_get(buf)
                rgb = buf.reshape(size, size, 4)[:, :, :3]
                if kind == "basecolor":
                    write_png(paths[kind], _srgb(rgb), 8)
                elif kind == "roughness":
                    write_png(paths[kind], rgb[:, :, :1], 8)
                else:
                    write_png(paths[kind], rgb, 16)
                    if directx:
                        rgb[:, :, 1] = 1.0 - rgb[:, :, 1]
                        paths["normal_dx"] = os.path.join(out_dir, f"{stem}_normal_dx.png")
                        write_png(paths["normal_dx"], rgb, 16)
    finally:
        for s, (link, m) in zip(obj.material_slots, saved):
            s.link, s.material = link, m
        bpy.data.materials.remove(mat)
        bpy.data.images.remove(img)
    images = {}
    for kind in BAKE_MAPS:
        im = bpy.data.images.load(paths[kind], check_existing=True)
        im.reload()
        im.colorspace_settings.is_data = kind != "basecolor"
        if bpy.data.filepath:
            try:
                im.filepath = bpy.path.relpath(paths[kind])
            except ValueError:  # another drive on Windows
                pass
        images[kind] = im
    pbr = pbr_material(obj, images, object_settings(obj), uv_name)
    res = dict(paths=paths, material=pbr, texel_mm=texel_mm(obj, uv_name, size),
               seconds=round(time.time() - t0, 1))
    print(f"SLICEFIELD bake {obj.name}: {res}")
    return res


# apply_steps is a generator so the add-on can slice without freezing Blender: the bpy
# work runs on the calling (main) thread, and it yields (P, tri, h, texel) for
# build_fields, which is pure numpy/shapely and can run on a worker thread. Send the
# result back with finish_steps() to get the info dict. apply_to does it all in one go.
def apply_steps(obj, out_dir=None, h=LAYER_H, texel=TEXEL, settings=None,
                mm_per_unit=None, pack=None, seam=SEAM):
    """Slice obj and give it a slice-field material. mm_per_unit defaults to the
    scene unit scale; pass 1.0 for millimetre data (unscaled STL). seam: placement,
    one of SEAM_MODES.

    pack (default: True unless out_dir is given) stores the field textures inside the
    .blend, so the file can be shared or sent to a render farm as is. Otherwise they are
    EXRs in out_dir, default <blend dir>/slicefield_fields (Blender's temp dir if
    unsaved); '//' paths are blend-relative. Keeps the object's current settings group
    when re-slicing."""
    import bpy
    if obj.library or obj.data.library or obj.override_library:
        raise RuntimeError("linked from a library; make it local first")
    pack = out_dir is None if pack is None else bool(pack)
    if pack:
        out_dir = bpy.app.tempdir
    elif not out_dir:
        out_dir = ("//slicefield_fields" if bpy.data.filepath
                   else os.path.join(bpy.app.tempdir, "slicefield_fields"))
    out_dir = bpy.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    h, texel = round(float(h), 4), round(float(texel), 4)  # UI floats are float32
    mm_per_unit = float(mm_per_unit or scene_mm_per_unit())
    t0 = time.time()
    A, b, P, tri, ghash = freeze(obj, mm_per_unit)
    lay, atlas, index, seams = yield P, tri, h, texel, seam
    paths = field_paths(obj, out_dir)
    write_exr(paths["atlas"], atlas, half=True)
    write_exr(paths["index"], index, half=False)
    write_exr(paths["seam"], seams, half=True)
    imgs = {k: load_field_image(paths[k], k, pack) for k in FIELD_KINDS}
    backup_slots(obj)
    migrate_legacy(obj.data, keep=obj)
    old, prev = fdm_material(obj), object_group(obj)
    old_imgs = {*field_images(old).values(), *field_images(prev).values()}
    settings = settings or object_settings(obj) or settings_group()
    settings_group(settings.name)  # add any settings missing from older files
    name = f"FDM_SliceField_{obj.name}"
    # The look group is rebuilt in place, so the SliceField material and any other material
    # using it keep their nodes.
    ng = own_group(obj) or bpy.data.node_groups.new(name, "ShaderNodeTree")
    ng["fdm_sf"] = True
    build_group(ng, A, b, lay, imgs["atlas"], imgs["index"], settings, mm_per_unit, imgs["seam"])
    obj["fdm_sf_group"] = ng
    mat = fdm_material(obj)
    if prev is None or (mat is not None and ng not in node_trees(mat)):
        mat = build_material(name, ng)
        assign_material(obj, mat)
    # else the materials showing the group stay; none at all: the user's materials stay
    # Drop the previous material and images unless another object still uses them.
    drop_unused(old, old_imgs)
    ng.name = name
    if mat:
        mat.name = name
        mat["fdm_sf"] = True
    for k, img in imgs.items():
        img.name = os.path.basename(paths[k])
    info = dict(h=h, texel=texel, mm_per_unit=mm_per_unit, blocks=lay["blocks"], hash=ghash,
                packed=pack, seam=seam,
                seconds=round(time.time() - t0, 2), tris=len(tri),
                mem_mb=field_memory_mb(atlas, index, seams))
    obj["fdm_sf"] = info
    print(f"SLICEFIELD {obj.name}: {info}")
    return info


def finish_steps(steps, fields):
    """Send build_fields' result into an apply_steps generator; returns its info."""
    try:
        steps.send(fields)
    except StopIteration as done:
        return done.value
    raise RuntimeError("apply_steps did not finish")


def apply_to(obj, out_dir=None, h=LAYER_H, texel=TEXEL, settings=None, progress=None,
             mm_per_unit=None, pack=None, seam=SEAM):
    """Slice obj and give it a slice-field material (see apply_steps for the arguments).
    progress(f) is called with f in 0..1 while the fields are built."""
    steps = apply_steps(obj, out_dir, h, texel, settings, mm_per_unit, pack, seam)
    return finish_steps(steps, build_fields(*next(steps), progress=progress))


def is_stale(obj):
    """True if the evaluated mesh no longer matches what was sliced."""
    info = obj.get("fdm_sf")
    if not info:
        return False
    co, tri = mesh_arrays(obj, geometry_only=True)
    return geometry_hash(co, tri) != info["hash"]


def main(argv):
    import bpy
    if "--check" in argv:
        self_check()
        return
    out_dir = argv[argv.index("--out") + 1] if "--out" in argv else None
    h = float(argv[argv.index("--layer") + 1]) if "--layer" in argv else LAYER_H
    seam = argv[argv.index("--seam") + 1].upper() if "--seam" in argv else SEAM
    names = (argv[argv.index("--objects") + 1].split(",") if "--objects" in argv
             else [o.name for o in bpy.context.selected_objects if o.type == "MESH"])
    for n in names:
        apply_to(bpy.data.objects[n], out_dir, h=h, mm_per_unit=1.0 if "--mm" in argv else None,
                 seam=seam)
    if "--diagnostic" in argv:
        setting_socket(settings_group(), "diagnostic").default_value = 1.0
    if "--save" in argv:
        bpy.ops.wm.save_as_mainfile(filepath=argv[argv.index("--save") + 1], copy=True)
