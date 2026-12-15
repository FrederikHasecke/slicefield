"""The README video: from a plain mesh to a printed 3DBenchy, then every filament material swapped
in. Composes the frames of tools/benchy_demo.py (shots clay, reveal, materials, macro) with
Blender-style panels and captions, then encodes (needs numpy, Pillow, and ffmpeg with libsvtav1):

    python3 tools/benchy_video.py [--dir out/benchy_video] [--fps 24] [--crf 20]

Writes DIR/slicefield_video.mp4 (1080p) and DIR/slicefield_video.avif, the whole video as an
animated AVIF at 1280 px for the README: AV1 keeps it small without the stale blocks an animated
WebP leaves in a slowly moving background. The panels are redrawn from the library's own names,
thumbnails and preset values, not captured from a running Blender.
"""
import glob
import json
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lettering import Print, filament, layers  # noqa: E402
from slicefield.nodes import CLOSED, FILAMENT_PRESETS, PANELS, SETTINGS, UNITS  # noqa: E402

argv = sys.argv[1:]
arg = lambda k, d: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
DIR = os.path.abspath(arg("--dir", os.path.join(ROOT, "out", "benchy_video")))
FPS = int(arg("--fps", 24))
CRF = arg("--crf", "20")
W, H = 1920, 1080
PREVIEWS = os.path.join(ROOT, "library", "previews")
PLA_RED = (0.50, 0.015, 0.012)  # tools/benchy_demo.py FILAMENTS[0]: the PLA colour in the video
DIMS = json.load(open(os.path.join(DIR, "timing_clay.json"))).get("dimensions_mm", (60.0, 31.0, 48.0)) \
    if os.path.exists(os.path.join(DIR, "timing_clay.json")) else (60.0, 31.0, 48.0)


def _inter():
    """Blender's own UI font, from the Blender on PATH; DejaVu if there is none."""
    exe = shutil.which("blender")
    hits = glob.glob(os.path.join(os.path.dirname(os.path.realpath(exe)), "*", "datafiles", "fonts",
                                  "Inter.woff2")) if exe else []
    return hits[0] if hits else None


INTER = _inter()
FD = "/usr/share/fonts/truetype/dejavu/"
_fonts = {}


def font(size, bold=False):
    k = (size, bold)
    if k not in _fonts:
        if INTER:
            f = ImageFont.truetype(INTER, size)
            f.set_variation_by_axes([min(32, max(14, size)), 700 if bold else 450])  # optical size, weight
        else:
            f = ImageFont.truetype(FD + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)
        _fonts[k] = f
    return _fonts[k]


# Blender dark theme
BG, HEAD, FIELD, TXT, DIM, ACC = ((48, 48, 48), (61, 61, 61), (84, 84, 84), (230, 230, 230),
                                  (160, 160, 160), (71, 114, 179))
S = 2  # cards are drawn at 2x and scaled down for smooth edges
_thumbs = {}


def thumb(name, size):
    """The library's own asset preview."""
    k = (name, size)
    if k not in _thumbs:
        _thumbs[k] = Image.open(os.path.join(PREVIEWS, name + ".png")).convert("RGBA").resize(
            (size, size), Image.LANCZOS)
    return _thumbs[k]


def srgb8(c):
    return tuple(int(255 * (min(1, x) * 12.92 if x <= 0.0031308 else 1.055 * min(1, x) ** (1 / 2.4) - 0.055))
                 for x in c[:3])


class Card:
    """A Blender-style panel drawn top to bottom."""

    def __init__(self, title, w=470, rows=16):
        self.w, self.y = w * S, 0
        self.im = Image.new("RGBA", (self.w, rows * 40 * S), (*BG, 255))
        self.d = ImageDraw.Draw(self.im)
        self.d.rectangle([0, 0, self.w, 38 * S], fill=HEAD)
        self.d.text((16 * S, 19 * S), title, font=font(18 * S, True), fill=TXT, anchor="lm")
        self.y = 48 * S

    def _row(self, h=32):
        y = self.y
        self.y += h * S
        return y

    def header(self, text, closed=False):
        y = self._row(36)
        self.d.rectangle([0, y - 4 * S, self.w, y + 28 * S], fill=HEAD)
        self.d.polygon([(18 * S, y + 6 * S), (27 * S, y + 12 * S), (18 * S, y + 18 * S)] if closed else
                       [(16 * S, y + 7 * S), (28 * S, y + 7 * S), (22 * S, y + 16 * S)], fill=DIM)
        self.d.text((38 * S, y + 12 * S), text, font=font(16 * S, True), fill=TXT, anchor="lm")

    def prop(self, label, value, kind="field", icon=None):
        """Returns the field's box in card pixels (1x)."""
        y = self._row()
        x0 = int(self.w * 0.40)
        self.d.text((x0 - 12 * S, y + 12 * S), label, font=font(16 * S), fill=DIM, anchor="rm")
        box = [x0, y, self.w - 16 * S, y + 25 * S]
        self.d.rounded_rectangle(box, radius=5 * S, fill=FIELD)
        if kind == "color":
            self.d.rounded_rectangle(box, radius=5 * S, fill=srgb8(value))
        else:
            tx = x0 + 12 * S
            if icon:
                ic = thumb(icon, 21 * S)
                self.im.alpha_composite(ic, (x0 + 3 * S, y + 2 * S))
                tx += 22 * S
            if kind == "dropdown":
                self.d.text((tx, y + 12 * S), value, font=font(16 * S), fill=TXT, anchor="lm")
                self.d.polygon([(box[2] - 22 * S, y + 9 * S), (box[2] - 10 * S, y + 9 * S),
                                (box[2] - 16 * S, y + 17 * S)], fill=DIM)
            else:
                self.d.text(((box[0] + box[2]) // 2, y + 12 * S), value, font=font(16 * S), fill=TXT, anchor="mm")
        return [v // S for v in box]

    def modifier(self, name):
        """A modifier header: geometry-nodes icon, name, the usual toggles."""
        y = self._row(40)
        self.d.rounded_rectangle([10 * S, y, self.w - 10 * S, y + 32 * S], radius=6 * S, fill=HEAD)
        self.d.polygon([(22 * S, y + 10 * S), (28 * S, y + 22 * S), (34 * S, y + 10 * S)], fill=DIM)
        self.im.alpha_composite(thumb("SliceField", 22 * S), (42 * S, y + 5 * S))
        self.d.rounded_rectangle([70 * S, y + 4 * S, self.w - 120 * S, y + 28 * S], radius=5 * S, fill=FIELD)
        self.d.text((80 * S, y + 16 * S), name, font=font(16 * S), fill=TXT, anchor="lm")
        for i in range(3):
            cx = self.w - (96 - 30 * i) * S
            self.d.rounded_rectangle([cx - 11 * S, y + 5 * S, cx + 11 * S, y + 27 * S], radius=4 * S, fill=ACC)

    def note(self, lines, color=DIM):
        for t in lines:
            y = self._row(24)
            self.d.text((16 * S, y + 10 * S), t, font=font(15 * S), fill=color, anchor="lm")

    def space(self, h=10):
        self.y += h * S

    def done(self):
        im = self.im.crop((0, 0, self.w, self.y + 14 * S))
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.size[0] - 1, im.size[1] - 1], radius=12 * S, fill=255)
        im.putalpha(mask)
        return im.resize((im.size[0] // S, im.size[1] // S), Image.LANCZOS)


def mesh_card():
    """The imported STL in a default scene: nothing to set."""
    c = Card("Sidebar  ›  Item")
    c.header("Transform")
    for ax in "XYZ":
        c.prop(f"Rotation {ax}", "0°")
    c.space(8)
    for ax, v in zip("XYZ", DIMS):
        c.prop(f"Dimensions {ax}", f"{v:g} m")
    c.space(8)
    c.note(["An STL in mm shows as metres in a default scene.", "SliceField reads it as mm: no units to set."])
    return c.done()


ASSETS = ["SliceField"] + [f"SliceField {p}" for p in FILAMENT_PRESETS]


def asset_card(hot):
    """The Asset Browser on the SliceField library; returns the card and the SliceField tile's box."""
    tile, gap, cols = 84, 8, 5
    w = cols * (tile + gap) + gap + 16
    c = Card("Asset Browser  ›  SliceField", w, 9)
    c.d.text((16 * S, c.y + 8 * S), "SliceField    Filaments", font=font(14 * S), fill=DIM, anchor="lm")
    c.y += 24 * S
    box0 = None
    for i, name in enumerate(ASSETS):
        x = (16 + (i % cols) * (tile + gap)) * S
        y = c.y + (i // cols) * (tile + 34) * S
        if i == 0:
            box0 = [x // S, y // S, x // S + tile, y // S + tile]
            if hot:
                c.d.rounded_rectangle([x - 4 * S, y - 4 * S, x + (tile + 4) * S, y + (tile + 30) * S], radius=8 * S,
                                      fill=ACC)
        c.im.alpha_composite(thumb(name, tile * S), (x, y))
        label = name.replace("SliceField ", "") if i else name
        f = font(12 * S, i == 0)
        while c.d.textlength(label, font=f) > (tile + 6) * S:
            label = label.rstrip("…")[:-1] + "…"
        c.d.text((x + tile * S // 2, y + (tile + 13) * S), label, font=f, fill=TXT, anchor="mm")
    c.y += 2 * (tile + 34) * S
    c.note(["Drag the modifier onto the object,", "or Add Modifier  ›  SliceField."])
    return c.done(), box0


def settings_card(material, vals, opened=()):
    """The SliceField modifier and, below it, that material's settings in their panels (the
    panels closed by default stay closed unless opened, "Lines" closes when another is open).
    Returns the two as one image and the Material field's box."""
    c = Card("Properties  ›  Modifiers")
    c.modifier("SliceField")
    c.space(4)
    box = c.prop("Material", material, "dropdown", icon=f"SliceField {material.replace('SliceField ', '')}")
    c.prop("Model Units", UNITS[0][0], "dropdown")
    top = c.done()
    c = Card(f"Material  ›  {material}", rows=20)
    for panel in PANELS:
        closed = panel in CLOSED and panel not in opened or panel == "Lines" and bool(opened)
        c.header(panel, closed)
        for key, label, *_, where in SETTINGS:
            if where == panel and not closed:
                if key == "color":
                    c.prop(label, vals[key], "color")
                else:
                    c.prop(label, f"{vals[key]:.3f}")
    low = c.done()
    both = Image.new("RGBA", (top.size[0], top.size[1] + 10 + low.size[1]), (0, 0, 0, 0))
    both.paste(top, (0, 0))
    both.paste(low, (0, top.size[1] + 10))
    return both, box


def material_list(hot):
    """The Material field's open list: the library's filament materials."""
    names = list(FILAMENT_PRESETS)
    c = Card("SliceField materials", 330, len(names) + 2)
    for name in names:
        y = c._row(34)
        if name == hot:
            c.d.rectangle([0, y - 2 * S, c.w, y + 30 * S], fill=ACC)
        c.im.alpha_composite(thumb(f"SliceField {name}", 26 * S), (12 * S, y + 1 * S))
        c.d.text((48 * S, y + 14 * S), f"SliceField {name}", font=font(16 * S), fill=TXT, anchor="lm")
    return c.done()


def values(name):
    v = dict(FILAMENT_PRESETS[name])
    if name == "PLA":
        v["color"] = (*PLA_RED, 1.0)
    return v


def gradient(h=360, alpha=170):
    g = Image.new("L", (1, h))
    for y in range(h):
        g.putpixel((0, y), int(alpha * (y / h) ** 1.6))
    black = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    black.putalpha(g.resize((W, h)))
    return black


GRAD = gradient()
CARD_SCALE = 1.2
CARD_X, CARD_Y = 70, 36  # from the right and top edge


BEAD = 4.5  # pixels per line width in every printed letter and step mark
X0, TITLE_Y = 80, 898
MESH = "Matte PLA"  # stands in for the unprinted mesh
PRINT_N = 20  # frames to print a title
_prints = {}


def printed(text, name, **kw):
    """The text as a print in a filament's colour, as the video shows that filament."""
    k = (text, name, *kw.items())
    if k not in _prints:
        _prints[k] = Print(text, **{"bead": BEAD, **kw}, name=name, color=values(name)["color"])
    return _prints[k]


def caption(im, steps, title, sub, t=1.0, grow=True):
    """steps: the filament of each step so far. Title and the step's layers are printed up to t,
    both in the filament that is in the picture."""
    im.alpha_composite(GRAD, (0, H - GRAD.size[1]))
    t = min(1.0, t)
    mark = layers([filament(n, values(n)["color"]) for n in steps], bead=BEAD, t=t if grow else 1.0)
    im.alpha_composite(mark, (X0 - 10, TITLE_Y - 10))
    x = X0 + mark.size[0] + 6
    p = printed(title, steps[-1])
    im.alpha_composite(p.draw(t), (x - p.pad, TITLE_Y - p.pad))
    ImageDraw.Draw(im).text((x, 1026), sub, font=font(30), fill=(225, 225, 225), anchor="lm")


def paste_card(im, card, a, at=None):
    """Card in the top-right corner (or at a screen position), scaled; returns its origin."""
    if card is None or a <= 0:
        return None
    card = card.resize((int(card.size[0] * CARD_SCALE), int(card.size[1] * CARD_SCALE)), Image.LANCZOS)
    cx, cy = at or (W - card.size[0] - CARD_X, CARD_Y)
    shadow = Image.new("RGBA", (card.size[0] + 60, card.size[1] + 60), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, int(150 * a)), (30, 40, 30 + card.size[0], 40 + card.size[1]), card.split()[3])
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    im.alpha_composite(shadow, (cx - 30, cy - 30))
    c = card.copy()
    c.putalpha(c.split()[3].point(lambda v: int(v * a)))
    im.alpha_composite(c, (cx, cy))
    return cx, cy


def card_origin(card):
    return W - int(card.size[0] * CARD_SCALE) - CARD_X, CARD_Y


def cursor(im, x, y):
    d = ImageDraw.Draw(im)
    pts = [(x, y), (x, y + 34), (x + 9, y + 26), (x + 16, y + 41), (x + 22, y + 38), (x + 15, y + 23),
           (x + 26, y + 23)]
    d.polygon(pts, fill=(255, 255, 255), outline=(0, 0, 0), width=2)


def ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def load(shot, i):
    im = Image.open(os.path.join(DIR, "frames", shot, f"{i:04d}.png")).convert("RGBA")
    return im if im.size == (W, H) else im.resize((W, H), Image.LANCZOS)  # e.g. a --res 1280 run


def nframes(shot):
    return len(glob.glob(os.path.join(DIR, "frames", shot, "*.png")))


def text_card(prints, lines, bg, dim=150):
    """Printed lines (Print, part laid down) over a darkened picture, plain text below."""
    im = Image.alpha_composite(bg, Image.new("RGBA", bg.size, (0, 0, 0, dim)))
    d = ImageDraw.Draw(im)
    y = (H - sum(p.cap + 44 for p, _ in prints) - 50 * len(lines)) // 2
    for p, t in prints:
        im.alpha_composite(p.draw(t), (X0 - p.pad, y - p.pad))
        y += p.cap + 44
    for line in lines:
        d.text((X0, y + 25), line, font=font(34), fill=(225, 225, 225), anchor="lm")
        y += 50
    return im


def build():
    clay, reveal, mats, mac = (nframes(s) for s in ("clay", "reveal", "materials", "macro"))
    sched = json.load(open(os.path.join(DIR, "materials.json")))
    out = os.path.join(DIR, "composed")
    os.makedirs(out, exist_ok=True)
    for f in glob.glob(os.path.join(out, "*.png")):
        os.remove(f)
    n = [0]

    def emit(im):
        im.convert("RGB").save(os.path.join(out, f"{n[0]:05d}.png"), compress_level=1)
        n[0] += 1

    def fade(i, total, ramp=8):
        return min(1.0, (i + 1) / ramp, (total - i) / ramp)

    # Title over the plain mesh
    first = load("clay", 0)
    title = text_card([(printed("FROM ANY MESH", MESH, bead=7), 1), (printed("TO 3D PRINTED", "PLA", bead=7), 1)],
                      ["SliceField for Blender: drop one asset, pick a filament"], first)
    total = int(FPS * 2.5)
    for i in range(total):
        emit(Image.blend(title, first, ease((i - (total - 10)) / 10)) if i >= total - 10 else title.copy())
    # 1 The mesh as imported
    for i in range(clay):
        im = load("clay", i)
        caption(im, [MESH], "ANY MESH", "Its own +Z is the build direction, its lowest point sits on the bed",
                (i + 1) / PRINT_N)
        paste_card(im, mesh_card(), fade(i, clay))
        emit(im)
    # 2 Drop the asset: pick it in the Asset Browser, drag it onto the boat, the layers print up
    pre = int(FPS * 1.75)
    total = pre + reveal + 6
    _, tile = asset_card(True)
    for i in range(total):
        if i < pre:
            im = load("reveal", 0)
            t = i / pre
            o = paste_card(im, asset_card(t > 0.2)[0], fade(i, pre + 4))
            tx = o[0] + (tile[0] + tile[2]) / 2 * CARD_SCALE
            ty = o[1] + (tile[1] + tile[3]) / 2 * CARD_SCALE
            k = ease((t - 0.35) / 0.55)
            bx, by = tx + (W * 0.47 - tx) * k, ty + (H * 0.45 - ty) * k
            if t > 0.35:
                g = thumb("SliceField", 96).copy()
                g.putalpha(g.split()[3].point(lambda v: int(v * 0.85)))
                im.alpha_composite(g, (int(bx - 48), int(by - 48)))
            cursor(im, int(bx), int(by))
            caption(im, [MESH, "PLA"], "DROP SLICEFIELD", "Asset Browser: drag the SliceField modifier onto the object",
                    (i + 1) / PRINT_N)
        else:
            j = min(i - pre, reveal - 1)
            im = load("reveal", j)
            card, _ = settings_card("SliceField PLA", values("PLA"))
            paste_card(im, card, min(1.0, (i - pre + 1) / 8))
            caption(im, [MESH, "PLA"], "DROP SLICEFIELD",
                    "Layer lines, perimeters, infill and seams, all in nodes: nothing to slice or bake")
        emit(im)
    # 3 Swap the filament: a different material in the modifier's Material field
    for i in range(mats):
        a, b, t = sched[i]
        im = load("materials", i)
        cur = b if t >= 0.5 else a
        card, box = settings_card(f"SliceField {cur}", values(cur), opened=("Filler",))
        o = paste_card(im, card, 1.0 if i < mats - 8 else (mats - i) / 8)
        # the list opens a few frames before each wipe, with the next material highlighted
        nxt = next((s[1] for s in sched[i:i + 12] if s[0] != s[1]), None)
        if nxt and a == b and i < mats - 8:
            lst = material_list(nxt)
            lx = o[0] + int(box[0] * CARD_SCALE) - 20
            ly = o[1] + int(box[3] * CARD_SCALE) + 4
            lx = min(lx, W - int(lst.size[0] * CARD_SCALE) - 20)
            paste_card(im, lst, 1.0, at=(lx, ly))
        # the next filament's name is printed while the material wipes across the boat
        caption(im, [MESH, "PLA", b], b.upper(),
                "Pick another material in the modifier, then set its Color to your filament's",
                (i + 1) / PRINT_N if i < PRINT_N else t if a != b else 1.0, grow=i < PRINT_N)
        emit(im)
    # 4 Render and get close
    for i in range(mac):
        im = load("macro", i)
        # the red part fills the picture behind the title: print it in the light filament
        caption(im, [MESH, "PLA", "PLA", MESH], "RENDER",
                "Cycles or EEVEE: beads, layer steps, perimeters and the seam hold up at macro distance",
                (i + 1) / PRINT_N)
        emit(im)
    # End
    last = load("macro", mac - 1)
    name = Print("SLICEFIELD", BEAD, stroke=8)  # the asset's default colour; wide strokes get infill
    for i in range(FPS * 3):
        end = text_card([(name, min(1.0, (i + 1) / (FPS * 1.5)))], [
            "Free CC0 asset library for Blender 4.2 and newer", "github.com/FrederikHasecke/slicefield",
            "3DBenchy by Creative Tools, CC0 (3dbenchy.com)"], last)
        emit(Image.blend(last, end, ease(i / 8)))
    return out, n[0]


def encode(out):
    mp4 = os.path.join(DIR, "slicefield_video.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(out, "%05d.png"),
                    "-c:v", "libx264", "-preset", "slow", "-crf", CRF, "-tune", "film",
                    "-x264-params", "aq-mode=3", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4],
                   check=True)
    # From the composed frames, not the mp4, to avoid a second lossy pass. 10 bit against banding
    # in the dark backdrop.
    avif = os.path.join(DIR, "slicefield_video.avif")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(out, "%05d.png"),
                    "-vf", "scale=1280:-2:flags=lanczos,format=yuv420p10le", "-c:v", "libsvtav1",
                    "-preset", "5", "-crf", "30", "-g", str(FPS * 10), avif], check=True)
    return mp4, avif


if __name__ == "__main__":
    out, count = build()
    print("frames", count)
    for p in encode(out):
        print(p, f"{os.path.getsize(p) / 1e6:.1f} MB")
