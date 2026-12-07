"""Constants, material settings and the small node-building helpers the library is made with.

Lengths are mm on the printer, angles degrees. Nothing here is shipped: tools/build_library.py
runs these modules inside Blender and saves the result as SliceField.blend.
"""
import math

# ----------------------------------------------------------------------------- model
Z_EPS = 0.02  # mm; keeps CAD heights (multiples of 0.05) off the layer boundaries
CLAMP = 3.0  # mm; deeper than this a tread is plain skin (covers 6 perimeters)
OCC_T = 0.25  # mirror-ray clearance (cos) below which a tread blends to the smooth normal
SUBSURFACE_MM = 0.6

# Bead cross-sections: (peak-to-valley mm, profile exponent), scaled by Relief Strength.
# Higher exponent = flatter crown with a sharper crease between beads.
WALL_BEAD = (0.030, 2.5)
TOP_BEAD = (0.014, 3.0)
BED_BEAD = (0.004, 8.0)  # squished onto the bed
BRIDGE_BEAD = (0.045, 2.0)  # elevated undersides sag into round strands

STREAK_PITCH = 0.03  # mm between fibre streaks across a bead
STREAK_TILT = 0.12  # normal tilt of the strongest streak
STREAK_TONE = 0.5  # colour swing of the strongest streak
MOTTLE_MM = 4.0  # length of the tone variation along a bead
MOTTLE_LAYER, MOTTLE_ROAD = 40.0, 13.0  # noise-space offsets that decorrelate layers and roads
MOTTLE_GAIN = 3.0  # noise Fac is narrow around 0.5
GLINT_TILT = 0.5  # normal tilt of a fibre-end glint
GLINT_FRAC = 0.15  # share of particles that glint

SEAM_R = 0.3  # mm, radius of the seam bulge on the wall
SEAM_ZIT = 0.04  # mm, its height, scaled by Relief Strength

# Smooth-shaded meshes are shaded as the curved surface their normals imply (Phong
# tessellation), so layer lines on low-poly smooth meshes come out round.
PHONG = 0.75  # standard Phong tessellation shape factor
PHONG_MAX = 0.25  # mm; larger offsets fade out (smooth shading across a sharp CAD edge)
PHONG_ATTRS = ("sf_phong_nn", "sf_phong_nm", "sf_phong_c")
# deg; below the first slope the steps follow the facets, above the second the smooth surface.
# On a shallow slope a height error h_e moves a step by h_e / tan(slope) across the surface, so
# Phong offsets and smoothed normals blended in from a neighbouring fillet bend the steps.
SMOOTH_SLOPE = (5.0, 25.0)

# Outline modifier
FLAT_NZ = 0.99999  # |n_z| above this (tilt < 0.26 deg): flat face, gets outline segments
CONVEX_MIN = math.radians(8)  # outline edges of a flat face: convex by more than this, or open
SPLIT_MM = 3.0  # flat faces are split until their longest edge is below this
SPLIT_DIV = (8, 64)  # ... and between 1/8 and 1/64 of the part's size (units are guessed)
MAX_LEVEL = 6  # at most 4**6 triangles from one flat triangle
ZSEP = 1e4  # the nearest-edge search stretches Z by this: only same-height outlines compete
NCAND = 4  # outline segments stored per flat face: nearest to its centre and 3 corners

# Model Units on the modifier: menu item -> mm per Blender unit (None: from the scene).
UNITS = (("Auto", None), ("Scene Units", None), ("Millimetres", 1.0), ("Centimetres", 10.0),
         ("Metres", 1000.0), ("Inches", 25.4))
# Auto in a scene whose unit scale was never changed (1.0): a part larger than this many
# units (its size times the object's scale) is a mesh in mm (a default STL import), a smaller
# one is in metres.
AUTO_MM_ABOVE = 1.0
# The modifier hands Model Units (m) to the shader in sf_flat, as EEVEE allows no further
# attribute: 1 + m on flat faces, -m elsewhere. m is mm per unit for a fixed unit, 0 for the
# scene's unit scale, AUTO_CODE + the part's packed extents (auto_code) for Auto. The modifier
# reads neither a driver nor the object's transform (either would re-run it every frame), so
# the shader resolves the last two with its driver and the object's scale per axis. A copy from before Model Units stores 1 and 0; every copy of the shader tests flat as
# > 0.5.
FLAT_ATTR = "sf_flat"
AUTO_CODE = 1e6
# Auto's extents in object units, per axis: q = round(AUTO_STEP * log2 e) + AUTO_LEVELS / 2,
# clamped to 0..AUTO_LEVELS - 1 (quarter octaves from 2**-16 to 2**15.75 units), packed as
# q_x + 128 q_y + 128**2 q_z. AUTO_CODE + 2**21 stays an exact float.
AUTO_STEP, AUTO_LEVELS = 4.0, 128


def auto_code(extent):
    """The Auto value the modifier stores for a part of these object-space extents (x, y, z)."""
    code = AUTO_CODE
    for i, e in enumerate(extent):
        q = round(AUTO_STEP * math.log2(max(e, 2.0 ** -16))) + AUTO_LEVELS // 2
        code += min(max(q, 0), AUTO_LEVELS - 1) * AUTO_LEVELS ** i
    return code


def auto_extents(code):
    """The extents (x, y, z) the look decodes from an Auto value."""
    c = int(round(code - AUTO_CODE))
    return [2.0 ** ((c // AUTO_LEVELS ** i % AUTO_LEVELS - AUTO_LEVELS // 2) / AUTO_STEP) for i in range(3)]

# ----------------------------------------------------------------------------- settings
# The material's inputs: (key, label, default, min, max, panel). Keys name the presets'
# values; labels are what users see on the material.
SETTINGS = (
    ("color", "Color", (0.0, 0.097, 0.931, 1.0), None, None, "Filament"),
    ("roughness", "Roughness", 0.34, 0.0, 1.0, "Filament"),
    ("metallic", "Metallic", 0.0, 0.0, 1.0, "Filament"),
    ("subsurface", "Subsurface", 0.05, 0.0, 1.0, "Filament"),
    ("transmission", "Transmission", 0.0, 0.0, 1.0, "Filament"),
    ("layer_height", "Layer Height (mm)", 0.20, 0.04, 0.6, "Lines"),
    ("line_width", "Line Width (mm)", 0.44, 0.2, 1.2, "Lines"),
    ("perimeters", "Perimeters", 2.0, 0.0, 10.0, "Lines"),
    ("skin_angle", "Top Infill Angle (°)", 45.0, -180.0, 180.0, "Lines"),
    ("seam", "Seam", 1.0, 0.0, 1.0, "Lines"),
    ("seam_random", "Random Seam", 0.0, 0.0, 1.0, "Lines"),
    ("relief", "Relief Strength", 1.0, 0.0, 3.0, "Surface"),
    ("layer_jitter", "Layer Jitter", 0.25, 0.0, 1.0, "Surface"),
    ("road_jitter", "Line Jitter", 0.30, 0.0, 1.0, "Surface"),
    ("grain", "Particles", 0.0, 0.0, 1.0, "Filler"),
    ("grain_size", "Particle Size (mm)", 0.06, 0.01, 0.5, "Filler"),
    ("streak", "Fibre Streaks", 0.0, 0.0, 1.0, "Filler"),
    ("mottle", "Tone Variation", 0.0, 0.0, 1.0, "Filler"),
    ("glint", "Glints", 0.0, 0.0, 1.0, "Filler"),
    ("diagnostic", "Diagnostic View", 0.0, 0.0, 1.0, None),
)
DEFAULTS = {k: d for k, _, d, *_ in SETTINGS}
LABELS = {k: label for k, label, *_ in SETTINGS}
PANELS = ("Filament", "Lines", "Surface", "Filler")
CLOSED = ("Surface", "Filler")  # panels closed by default
FILLER = ("grain", "grain_size", "streak", "mottle", "glint")


def _preset(color=None, **kw):
    return {**DEFAULTS, **kw, **({"color": color} if color else {})}


def _srgb(hexs):
    """Linear RGBA of an sRGB hex colour."""
    c = [int(hexs[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c) + (1.0,)


# Material name suffix -> settings. Every preset is a full set, so switching between preset
# materials never carries a filler or transmission over. The plastics' colours only tell them
# apart in the Asset Browser: set Color to the filament's.
FILAMENT_PRESETS = {
    "PLA": _preset(roughness=0.34, subsurface=0.05),
    "Matte PLA": _preset(_srgb("#c9c6bd"), roughness=0.62, subsurface=0.03),
    # Pearlescent pigment: highlights take the filament colour, the body goes dark off them.
    "Silk PLA": _preset(_srgb("#8a2be2"), roughness=0.16, subsurface=0.02, metallic=0.7),
    "PETG": _preset(_srgb("#d6203a"), roughness=0.22, subsurface=0.12),
    "ABS": _preset(_srgb("#3a3d44"), roughness=0.45, subsurface=0.03),
    "Translucent PETG": _preset(_srgb("#14b8b0"), roughness=0.12, subsurface=0.0, transmission=1.0),
    "TPU": _preset(_srgb("#e6a817"), roughness=0.40, subsurface=0.08),
    # Milled fibre: dark, matte, fine speckle, sparse glints off fibre ends.
    "Carbon Fibre": _preset((0.008, 0.008, 0.009, 1.0), roughness=0.62, subsurface=0.0,
                            grain=0.5, grain_size=0.03, streak=0.5, glint=1.0),
    # Sawdust: tan, rough; fibre streaks along the bead, particles, uneven tone.
    "Wood Fill": _preset((0.38, 0.19, 0.075, 1.0), roughness=0.78, subsurface=0.02,
                         grain=0.6, grain_size=0.05, streak=1.0, mottle=0.5),
}
DEFAULT_PRESET = "PLA"

# Outputs of the look group, for use in any material.
GROUP_OUTPUTS = (
    ("Shader", "NodeSocketShader"),     # the complete look, Diagnostic View included
    ("Base Color", "NodeSocketColor"),
    ("Roughness", "NodeSocketFloat"),
    ("Normal", "NodeSocketVector"),     # world space, for a BSDF's Normal input
    ("Wall", "NodeSocketFloat"),        # 1 on risers
    ("Perimeter", "NodeSocketFloat"),   # 1 on perimeter lines of a tread
    ("Seam", "NodeSocketFloat"),        # 1 on the wall around a seam
    ("Outline Map", "NodeSocketFloat"),  # 1 where the modifier's outline segments are used
)


# ----------------------------------------------------------------------------- helpers
def scale_driver(sock):
    """sock.default_value := the active scene's unit scale. A Context Property driver of the
    Averaged Value type: no Python expression, and no link to one scene, so it keeps working
    after the asset is appended into another file."""
    drv = sock.driver_add("default_value").driver
    drv.type = "AVERAGE"
    var = drv.variables.new()
    var.type = "CONTEXT_PROP"
    var.targets[0].context_property = "ACTIVE_SCENE"
    var.targets[0].data_path = "unit_settings.scale_length"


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
    """Shader node builder: nodes laid out in columns by dependency depth."""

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

    def white(self, *xyz):
        v = self.vec(*xyz)
        n = self.node("ShaderNodeTexWhiteNoise", v.d + 1, noise_dimensions="3D")
        self.feed(n.inputs["Vector"], v)
        return S(self, n.outputs["Value"], v.d + 1)

    def attr(self, name, out="Vector"):
        return S(self, self.node("ShaderNodeAttribute", 0, attribute_name=name).outputs[out], 0)

    def to_world(self, v, kind, inverse=False):
        """Object to world space (world to object with inverse); v a socket or a constant."""
        d = (v.d if isinstance(v, S) else 0) + 1
        frm, to = ("WORLD", "OBJECT") if inverse else ("OBJECT", "WORLD")
        n = self.node("ShaderNodeVectorTransform", d, vector_type=kind, convert_from=frm, convert_to=to)
        self.feed(n.inputs["Vector"], v)  # by name: Blender 5.3 put a hidden input first
        return S(self, n.outputs[0], d)


def layout(nt, dx=200, dy=-110):
    """Columns by longest path from the inputs, so a generated tree opens readable."""
    depth = {n: 0 for n in nt.nodes}
    for _ in range(len(nt.nodes)):
        moved = False
        for lk in nt.links:
            d = depth[lk.from_node] + 1
            if d > depth[lk.to_node]:
                depth[lk.to_node], moved = d, True
        if not moved:
            break
    rows = {}
    for n in nt.nodes:
        r = rows.get(depth[n], 0)
        rows[depth[n]] = r + 1
        n.location = (depth[n] * dx, r * dy)
