"""The README video: from a plain mesh to a printed 3DBenchy, then every filament material swapped
in. Composes the frames of tools/benchy_demo.py (shots clay, reveal, materials, macro) with
Blender-style panels and captions, then encodes (needs Pillow and ffmpeg):

    python3 tools/benchy_video.py [--dir out/benchy_video] [--fps 24] [--crf 24]

Writes DIR/slicefield_video.mp4 and DIR/slicefield_preview.webp (12 s from the drop onwards as a
loop, for where the video does not play). The panels are redrawn from the library's own names,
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
from slicefield.nodes import DEFAULTS, FILAMENT_PRESETS  # noqa: E402

argv = sys.argv[1:]
arg = lambda k, d: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
DIR = os.path.abspath(arg("--dir", os.path.join(ROOT, "out", "benchy_video")))
FPS = int(arg("--fps", 24))
CRF = arg("--crf", "24")
PREVIEW_FPS = 12  # the WebP loop's frame rate; -frames:v counts its output frames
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
BG, HEAD, FIELD, BTN, TXT, DIM, ACC, ORANGE = ((48, 48, 48), (61, 61, 61), (84, 84, 84), (90, 90, 90),
                                               (230, 230, 230), (160, 160, 160), (71, 114, 179),
                                               (232, 125, 13))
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

    def header(self, text):
        y = self._row(36)
        self.d.rectangle([0, y - 4 * S, self.w, y + 28 * S], fill=HEAD)
        self.d.polygon([(16 * S, y + 7 * S), (28 * S, y + 7 * S), (22 * S, y + 16 * S)], fill=DIM)
        self.d.text((38 * S, y + 12 * S), text, font=font(16 * S, True), fill=TXT, anchor="lm")

    def prop(self, label, value, kind="field", hot=False, bad=False, icon=None):
        """Returns the field's box in card pixels (1x)."""
        y = self._row()
        x0 = int(self.w * 0.40)
        self.d.text((x0 - 12 * S, y + 12 * S), label, font=font(16 * S), fill=DIM, anchor="rm")
        box = [x0, y, self.w - 16 * S, y + 25 * S]
        self.d.rounded_rectangle(box, radius=5 * S, fill=ACC if hot else FIELD)
        if kind == "color":
            self.d.rounded_rectangle(box, radius=5 * S, fill=srgb8(value))
        else:
            tx = x0 + 12 * S
            if icon:
                ic = thumb(icon, 21 * S)
                self.im.alpha_composite(ic, (x0 + 3 * S, y + 2 * S))
                tx += 22 * S
            tc = (255, 120, 110) if bad else TXT
            if kind == "dropdown":
                self.d.text((tx, y + 12 * S), value, font=font(16 * S), fill=tc, anchor="lm")
                self.d.polygon([(box[2] - 22 * S, y + 9 * S), (box[2] - 10 * S, y + 9 * S),
                                (box[2] - 16 * S, y + 17 * S)], fill=DIM)
            else:
                self.d.text(((box[0] + box[2]) // 2, y + 12 * S), value, font=font(16 * S), fill=tc, anchor="mm")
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


def units_card(t):
    after = t > 0.45
    c = Card("Scene Properties")
    c.header("Units")
    c.prop("Unit System", "Metric", "dropdown")
    c.prop("Unit Scale", "0.001" if after else "1.000", hot=after and t < 0.6)
    c.prop("Length", "Millimeters" if after else "Meters", "dropdown", hot=after and t < 0.6)
    c.space(12)
    c.header("Item  ›  Dimensions")
    for ax, v in zip("XYZ", DIMS):
        c.prop(ax, f"{v:g} mm" if after else f"{v:g} m", bad=not after)
    c.space(8)
    c.note(["An STL in mm at 1 unit = 1 m: a 60 m boat."] if not after else
           ["1 unit = 1 mm: a 0.2 mm layer is 0.2 mm.", "World Z = 0 is the bed, +Z the build direction."])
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


def modifier_card(material, vals, color_note=False):
    """Properties: the SliceField modifier with its Material field, and that material's settings.
    Returns the card and the Material field's box."""
    c = Card("Properties  ›  Modifiers")
    c.modifier("SliceField")
    c.space(4)
    box = c.prop("Material", material, "dropdown", icon=f"SliceField {material.replace('SliceField ', '')}")
    c.space(12)
    c.header(f"Material  ›  {material}")
    c.prop("Color", vals["color"], "color")
    c.prop("Roughness", f"{vals['roughness']:.2f}")
    c.prop("Metallic", f"{vals['metallic']:.2f}")
    c.prop("Transmission", f"{vals['transmission']:.2f}")
    c.prop("Particles", f"{vals['grain']:.2f}")
    c.prop("Fibre Streaks", f"{vals['streak']:.2f}")
    c.prop("Layer Height", f"{vals['layer_height']:.2f} mm")
    if color_note:
        c.space(4)
        c.note(["Set Color to your filament's."])
    return c.done(), box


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
CARD_SCALE = 1.3
CARD_X, CARD_Y = 70, 70  # from the right and top edge


def caption(im, step, title, sub):
    im.alpha_composite(GRAD, (0, H - GRAD.size[1]))
    d = ImageDraw.Draw(im)
    x = 80
    if step:
        d.ellipse([x, H - 168, x + 64, H - 104], fill=ORANGE)
        d.text((x + 32, H - 136), str(step), font=font(36, True), fill=(255, 255, 255), anchor="mm")
        x += 88
    d.text((x, H - 138), title, font=font(54, True), fill=(255, 255, 255), anchor="lm")
    d.text((x, H - 80), sub, font=font(30), fill=(215, 215, 215), anchor="lm")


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


def text_card(lines_big, lines_small, bg):
    im = Image.alpha_composite(bg, Image.new("RGBA", bg.size, (0, 0, 0, 175)))
    d = ImageDraw.Draw(im)
    y = H // 2 - 60 * len(lines_big)
    for t in lines_big:
        d.text((W // 2, y), t, font=font(84, True), fill=(255, 255, 255), anchor="mm")
        y += 100
    y += 20
    for t in lines_small:
        d.text((W // 2, y), t, font=font(34), fill=(215, 215, 215), anchor="mm")
        y += 52
    return im


def build():
    clay, reveal, mats, mac = (nframes(s) for s in ("clay", "reveal", "materials", "macro"))
    sched = json.load(open(os.path.join(DIR, "materials.json")))
    out = os.path.join(DIR, "composed")
    os.makedirs(out, exist_ok=True)
    for f in glob.glob(os.path.join(out, "*.png")):
        os.remove(f)
    n = [0]
    marks = {}

    def emit(im):
        im.convert("RGB").save(os.path.join(out, f"{n[0]:05d}.png"), compress_level=1)
        n[0] += 1

    def fade(i, total, ramp=8):
        return min(1.0, (i + 1) / ramp, (total - i) / ramp)

    # Title over the plain mesh
    first = load("clay", 0)
    title = text_card(["From any mesh", "to 3D printed"],
                      ["SliceField for Blender: drop one asset, pick a filament"], first)
    total = int(FPS * 2.5)
    for i in range(total):
        emit(Image.blend(title, first, ease((i - (total - 10)) / 10)) if i >= total - 10 else title.copy())
    # 1 The mesh, at real size on the bed
    for i in range(clay):
        im = load("clay", i)
        caption(im, 1, "Start with any mesh", "On the bed at world Z = 0, at real size: Units, Unit Scale 0.001, Millimeters")
        paste_card(im, units_card(i / clay), fade(i, clay))
        emit(im)
    # 2 Drop the asset: pick it in the Asset Browser, drag it onto the boat, the layers print up
    pre = int(FPS * 1.75)
    total = pre + reveal + 6
    _, tile = asset_card(True)
    marks["drop"] = n[0]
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
            caption(im, 2, "Drop SliceField on it", "Asset Browser: drag the SliceField modifier onto the object")
        else:
            j = min(i - pre, reveal - 1)
            im = load("reveal", j)
            card, _ = modifier_card("SliceField PLA", values("PLA"), color_note=True)
            paste_card(im, card, min(1.0, (i - pre + 1) / 8))
            caption(im, 2, "Drop SliceField on it", "Layer lines, perimeters, infill and seams, all in nodes: nothing to slice or bake")
        emit(im)
    # 3 Swap the filament: a different material in the modifier's Material field
    marks["materials"] = n[0]
    for i in range(mats):
        a, b, t = sched[i]
        im = load("materials", i)
        cur = b if t >= 0.5 else a
        card, box = modifier_card(f"SliceField {cur}", values(cur))
        o = paste_card(im, card, 1.0 if i < mats - 8 else (mats - i) / 8)
        # the list opens a few frames before each wipe, with the next material highlighted
        nxt = next((s[1] for s in sched[i:i + 12] if s[0] != s[1]), None)
        if nxt and a == b and i < mats - 8:
            lst = material_list(nxt)
            lx = o[0] + int(box[0] * CARD_SCALE) - 20
            ly = o[1] + int(box[3] * CARD_SCALE) + 4
            lx = min(lx, W - int(lst.size[0] * CARD_SCALE) - 20)
            paste_card(im, lst, 1.0, at=(lx, ly))
        caption(im, 3, f"Swap the filament: {cur}",
                "Pick another SliceField material in the modifier: a drop-in swap on the same mesh")
        emit(im)
    marks["materials_end"] = n[0]
    # 4 Render and get close
    for i in range(mac):
        im = load("macro", i)
        caption(im, 4, "Render in Cycles or EEVEE",
                "Beads, layer steps, perimeters and the seam hold up at macro distance")
        emit(im)
    # End
    last = load("macro", mac - 1)
    end = text_card(["SliceField"], ["Free CC0 asset library for Blender 4.2 and newer",
                                     "github.com/FrederikHasecke/slicefield",
                                     "3DBenchy by Creative Tools, CC0 (3dbenchy.com)"], last)
    for i in range(FPS * 3):
        emit(Image.blend(last, end, ease(i / 12)))
    return out, n[0], marks


def encode(out, marks):
    mp4 = os.path.join(DIR, "slicefield_video.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(out, "%05d.png"),
                    "-c:v", "libx264", "-preset", "slow", "-crf", CRF, "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", mp4], check=True)
    # README loop from the composed frames (not the mp4, to avoid a second lossy pass): the drop,
    # the layers printing up and the first material swaps
    start, count = marks["drop"], min(FPS * 12, marks["materials_end"] - marks["drop"])
    webp = os.path.join(DIR, "slicefield_preview.webp")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-start_number", str(start),
                    "-i", os.path.join(out, "%05d.png"), "-frames:v", str(count * PREVIEW_FPS // FPS),
                    "-vf", f"fps={PREVIEW_FPS},scale=960:-1:flags=lanczos", "-loop", "0", "-quality", "80",
                    "-compression_level", "6", "-preset", "picture", webp], check=True)
    return mp4, webp


if __name__ == "__main__":
    out, count, marks = build()
    print("frames", count)
    for p in encode(out, marks):
        print(p, f"{os.path.getsize(p) / 1e6:.1f} MB")
