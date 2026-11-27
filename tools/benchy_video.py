"""Turns the frames from tools/benchy_demo.py into the tutorial video (needs Pillow and ffmpeg):

    python3 tools/benchy_video.py [--dir out/benchy_video] [--fps 24] [--preview-only] [--preview-quality 85]

Writes DIR/benchy_tutorial.mp4, DIR/benchy_preview.webp (short loop for the README) and
DIR/benchy_filaments.jpg (one still per filament). The Blender panels are redrawn from the
add-on's own labels and preset values, not captured from a running Blender.
"""
import importlib.util
import json
import math
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
argv = sys.argv[1:]
arg = lambda k, d: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
DIR = os.path.abspath(arg("--dir", os.path.join(ROOT, "out", "benchy_video")))
FPS = int(arg("--fps", 24))
PREVIEW_Q = arg("--preview-quality", "85")
W, H = 1920, 1080

try:
    import shapely  # noqa: F401
except ImportError:  # core.py only needs it for slicing; this script reads the preset table
    sys.modules["shapely"] = type(sys)("shapely")
spec = importlib.util.spec_from_file_location("sf_core", os.path.join(ROOT, "fdm_slicefield", "core.py"))
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

# Must match tools/benchy_demo.py
FILAMENTS = [("PLA", "PLA", (0.50, 0.015, 0.012)), ("Silk PLA", "SILK_PLA", (0.72, 0.36, 0.035)),
             ("Matte PLA", "MATTE_PLA", (0.62, 0.62, 0.58)),
             ("Translucent PETG", "TRANSLUCENT_PETG", (0.10, 0.42, 0.85)),
             ("Carbon Fibre", "CARBON_FIBRE", None), ("Wood Fill", "WOOD_FILL", None)]
LIGHTS = ["Golden hour", "Overcast", "Hard sun"]  # the lighting shot, as in benchy_demo.py
HOLD, BLEND, LIGHT_N, LIGHT_BLEND = 52, 8, 64, 16
timing = {}
for name in ("timing_all.json", "timing_reveal.json"):
    p = os.path.join(DIR, name)
    if os.path.exists(p):
        timing = json.load(open(p))
        break
INFO = timing.get("slice_info", {"h": 0.2, "blocks": 6776, "mem_mb": 34.6, "seconds": 30.3})
DIMS = timing.get("dimensions_mm", (60.0, 31.0, 48.0))

FD = "/usr/share/fonts/truetype/dejavu/"
_fonts = {}


def font(size, bold=False):
    k = (size, bold)
    if k not in _fonts:
        _fonts[k] = ImageFont.truetype(FD + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)
    return _fonts[k]


# Blender dark theme
BG, HEAD, FIELD, BTN, TXT, DIM, ACC, ORANGE = ((48, 48, 48), (61, 61, 61), (84, 84, 84), (90, 90, 90),
                                               (230, 230, 230), (160, 160, 160), (71, 114, 179),
                                               (232, 125, 13))
S = 2  # cards are drawn at 2x and scaled down for smooth edges


class Card:
    """A Blender-style panel drawn top to bottom."""

    def __init__(self, title, w=470, rows=14):
        self.w, self.y = w * S, 0
        self.im = Image.new("RGBA", (self.w, rows * 40 * S), (*BG, 255))
        self.d = ImageDraw.Draw(self.im)
        self.d.rectangle([0, 0, self.w, 38 * S], fill=HEAD)
        self.d.text((16 * S, 19 * S), title, font=font(18 * S, True), fill=TXT, anchor="lm")
        self.y = 46 * S

    def _row(self, h=32):
        y = self.y
        self.y += h * S
        return y

    def header(self, text):
        y = self._row(34)
        self.d.rectangle([0, y - 4 * S, self.w, y + 28 * S], fill=HEAD)
        self.d.text((16 * S, y + 12 * S), "v  " + text, font=font(16 * S, True), fill=TXT, anchor="lm")

    def prop(self, label, value, kind="field", hot=False, bad=False, fill=None):
        y = self._row()
        x0 = int(self.w * 0.42)
        self.d.text((x0 - 12 * S, y + 12 * S), label, font=font(16 * S), fill=DIM, anchor="rm")
        box = [x0, y, self.w - 16 * S, y + 25 * S]
        col = ACC if hot else FIELD
        self.d.rounded_rectangle(box, radius=5 * S, fill=col)
        if kind == "check":
            self.d.rounded_rectangle([x0, y + 2 * S, x0 + 22 * S, y + 24 * S], radius=4 * S, fill=ACC if value else FIELD)
            self.d.rectangle([x0 + 24 * S, y, self.w, y + 26 * S], fill=BG)
            if value:
                self.d.line([x0 + 5 * S, y + 13 * S, x0 + 10 * S, y + 19 * S, x0 + 18 * S, y + 7 * S],
                            fill=(255, 255, 255), width=2 * S)
            return
        if kind == "color":
            self.d.rounded_rectangle(box, radius=5 * S, fill=tuple(int(255 * min(1, c) ** (1 / 2.2)) for c in value[:3]))
            return
        tc = (255, 120, 110) if bad else TXT
        if kind == "dropdown":
            self.d.text((x0 + 12 * S, y + 12 * S), value, font=font(16 * S), fill=tc, anchor="lm")
            self.d.polygon([(box[2] - 22 * S, y + 9 * S), (box[2] - 10 * S, y + 9 * S), (box[2] - 16 * S, y + 17 * S)], fill=DIM)
        else:
            self.d.text(((box[0] + box[2]) // 2, y + 12 * S), value, font=font(16 * S), fill=tc, anchor="mm")

    def button(self, text, hot=False):
        y = self._row(38)
        self.d.rounded_rectangle([16 * S, y, self.w - 16 * S, y + 30 * S], radius=6 * S, fill=ACC if hot else BTN)
        self.d.text((self.w // 2, y + 15 * S), text, font=font(17 * S, True), fill=(255, 255, 255), anchor="mm")

    def note(self, lines, color=DIM, check=False):
        for i, t in enumerate(lines):
            y = self._row(24)
            self.d.text((16 * S + (24 * S if check and i == 0 else 0), y + 10 * S), t, font=font(15 * S),
                        fill=(120, 200, 120) if check and i == 0 else color, anchor="lm")

    def progress(self, f, text):
        y = self._row(38)
        self.d.rounded_rectangle([16 * S, y, self.w - 16 * S, y + 28 * S], radius=6 * S, fill=FIELD)
        self.d.rounded_rectangle([16 * S, y, 16 * S + int((self.w - 32 * S) * f), y + 28 * S], radius=6 * S, fill=ACC)
        self.d.text((self.w // 2, y + 14 * S), text, font=font(15 * S), fill=(255, 255, 255), anchor="mm")

    def space(self, h=10):
        self.y += h * S

    def done(self):
        im = self.im.crop((0, 0, self.w, self.y + 14 * S))
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.size[0] - 1, im.size[1] - 1], radius=12 * S, fill=255)
        im.putalpha(mask)
        return im.resize((im.size[0] // S, im.size[1] // S), Image.LANCZOS)


def menu_card(t):
    c = Card("3D Viewport  File", 470, 12)
    for name, hot in (("New", 0), ("Open...", 0), ("Save", 0), ("Import", 1), ("Export", 0)):
        y = c._row(34)
        if hot:
            c.d.rectangle([0, y - 3 * S, c.w, y + 28 * S], fill=ACC)
        c.d.text((16 * S, y + 12 * S), name + ("   >" if hot else ""), font=font(17 * S), fill=TXT, anchor="lm")
    c.space(6)
    c.d.text((16 * S, c.y + 8 * S), "Import submenu", font=font(14 * S), fill=DIM, anchor="lm")
    c.y += 24 * S
    for name, hot in (("Wavefront (.obj)", 0), ("STL (.stl)", 1), ("glTF 2.0 (.glb/.gltf)", 0)):
        y = c._row(34)
        if hot and t > 0.45:
            c.d.rectangle([0, y - 3 * S, c.w, y + 28 * S], fill=ACC)
        c.d.text((16 * S, y + 12 * S), name, font=font(17 * S), fill=TXT, anchor="lm")
    c.space(8)
    c.note(["Leave the importer's scale at 1:", "the STL's millimetres become Blender units."])
    return c.done()


def units_card(t):
    after = t > 0.5
    c = Card("Scene Properties", 470, 14)
    c.header("Units")
    c.prop("Unit System", "Metric", "dropdown")
    c.prop("Unit Scale", "0.001" if after else "1.000", hot=after and t < 0.62)
    c.prop("Length", "Millimeters" if after else "Meters", "dropdown", hot=after and t < 0.62)
    c.space(14)
    c.header("Item > Dimensions")
    for ax, v in zip("XYZ", DIMS):
        c.prop(ax, f"{v:g} mm" if after else f"{v:g} m", bad=not after)
    c.space(8)
    c.note(["At 1 unit = 1 m this boat is 60 m long.", "Or click 'Use 1 Unit = 1 mm' in the", "SliceField panel instead."]
           if not after else ["Now 1 Blender unit = 1 mm: a 0.2 mm layer", "is really 0.2 mm in the render."])
    return c.done()


def slice_card(stage, f=0.0):
    c = Card("SliceField  (N panel)", 470, 18)
    c.prop("Model Units", "Scene Units", "dropdown")
    c.space(6)
    c.header("Set before slicing")
    c.prop("Layer Height (mm)", f"{INFO['h']:.3f}")
    c.prop("Resolution (mm)", "0.080")
    c.prop("Seam", "Aligned", "dropdown")
    c.prop("Storage", "Packed in .blend", "dropdown")
    c.space(6)
    if stage == "ready":
        c.button("Slice & Apply (1)", hot=False)
    elif stage == "click":
        c.button("Slice & Apply (1)", hot=True)
    elif stage == "run":
        c.progress(f, "3DBenchy (1/1), Esc cancels")
    else:
        c.button("Slice & Apply (1)")
        c.note([f"3DBenchy: {INFO['h']:.2f} mm layers", f"{INFO['blocks']} blocks  {INFO['mem_mb']:.0f} MB RAM  "
                f"{INFO['seconds']:.0f} s"], color=TXT, check=True)
    return c.done()


def vals_at(i):
    """Preset values at preset-segment frame i, as the render blends them."""
    seg = HOLD + BLEND
    k, j = divmod(i, seg)

    def of(n):
        v = dict(core.FILAMENT_PRESETS[FILAMENTS[n][1]])
        if FILAMENTS[n][2]:
            v["color"] = FILAMENTS[n][2]
        return v
    a = of(k)
    if j >= HOLD and k + 1 < len(FILAMENTS):
        b, t = of(k + 1), (j - HOLD + 1) / BLEND
        t = t * t * (3 - 2 * t)
        a = {key: (tuple(x + (y - x) * t for x, y in zip(a[key], b[key])) if hasattr(a[key], "__len__")
                   else a[key] + (b[key] - a[key]) * t) for key in a}
        k += t > 0.5
    return k, a


def preset_card(i):
    k, v = vals_at(i)
    c = Card("SliceField  (N panel)", 470, 18)
    c.prop("Filament Preset", FILAMENTS[k][0], "dropdown", hot=True)
    c.space(6)
    c.header("Filament")
    c.prop("Color", v["color"], "color")
    c.prop("Roughness", f"{v['roughness']:.2f}")
    c.prop("Metallic", f"{v['metallic']:.2f}")
    c.prop("Subsurface", f"{v['subsurface']:.2f}")
    c.prop("Transmission", f"{v['transmission']:.2f}")
    c.space(4)
    c.header("Filler")
    c.prop("Particles", f"{v['grain']:.2f}")
    c.prop("Fibre Streaks", f"{v['streak']:.2f}")
    c.prop("Glints", f"{v['glint']:.2f}")
    c.note(["Pick a preset, then tweak the color."], color=DIM)
    return c.done()


def render_card(i):
    k, j = divmod(i, LIGHT_N)  # the render cross-fades to the next HDRI over the last LIGHT_BLEND frames
    # the last one fades to the studio light of the macro shot: keep its name up to the cut
    name = LIGHTS[min(k + (j >= LIGHT_N - LIGHT_BLEND // 2), len(LIGHTS) - 1)]
    c = Card("Render + World Properties", 470, 16)
    c.header("Render")
    c.prop("Render Engine", "Cycles", "dropdown", hot=True)
    c.prop("Device", "GPU Compute", "dropdown", hot=True)
    c.prop("Max Samples", "128")
    c.prop("Denoise", True, "check")
    c.space(8)
    c.header("World > Surface")
    c.prop("Environment", {"Golden hour": "sunrise.exr", "Overcast": "city.exr", "Hard sun": "courtyard.exr"}[name],
           "dropdown", hot=True)
    c.prop("Strength", "1.0")
    c.note(["Free HDRIs: polyhaven.com (CC0)"])
    return c.done(), name


def macro_card():
    c = Card("What you are looking at", 470, 9)
    c.prop("Layer Height", f"{INFO['h']:.2f} mm")
    c.prop("Line Width", "0.44 mm")
    c.prop("Perimeters", "2")
    c.prop("Seam", "Aligned")
    c.space(6)
    c.note(["Every bead, layer step and seam is", "computed per pixel by the shader.", "No texture tiling, no mesh changes."])
    return c.done()


def gradient(h=360, alpha=170):
    g = Image.new("L", (1, h))
    for y in range(h):
        g.putpixel((0, y), int(alpha * (y / h) ** 1.6))
    black = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    black.putalpha(g.resize((W, h)))
    return black


GRAD = gradient()
BADGE = {}


def caption(im, step, title, sub, alpha=1.0):
    im.alpha_composite(GRAD, (0, H - GRAD.size[1]))
    d = ImageDraw.Draw(im)
    x = 80
    if step:
        d.ellipse([x, H - 168, x + 64, H - 104], fill=ORANGE)
        d.text((x + 32, H - 136), str(step), font=font(36, True), fill=(255, 255, 255), anchor="mm")
        x += 88
    d.text((x, H - 138), title, font=font(54, True), fill=(255, 255, 255), anchor="lm")
    d.text((x, H - 80), sub, font=font(30), fill=(215, 215, 215), anchor="lm")


def paste_card(im, card, a):
    if card is None or a <= 0:
        return
    card = card.resize((int(card.size[0] * 1.3), int(card.size[1] * 1.3)), Image.LANCZOS)
    cx, cy = W - card.size[0] - 70, 70
    shadow = Image.new("RGBA", (card.size[0] + 60, card.size[1] + 60), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, int(150 * a)), (30, 40, 30 + card.size[0], 40 + card.size[1]), card.split()[3])
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    im.alpha_composite(shadow, (cx - 30, cy - 30))
    c = card.copy()
    c.putalpha(c.split()[3].point(lambda v: int(v * a)))
    im.alpha_composite(c, (cx, cy))


def load(shot, i):
    im = Image.open(os.path.join(DIR, "frames", shot, f"{i:04d}.png")).convert("RGBA")
    return im if im.size == (W, H) else im.resize((W, H), Image.LANCZOS)  # e.g. a --res 1280 run


def nframes(shot):
    d = os.path.join(DIR, "frames", shot)
    return len([f for f in os.listdir(d) if f.endswith(".png")])


def text_card(lines_big, lines_small, bg_frame):
    im = load(*bg_frame)
    im = Image.alpha_composite(im, Image.new("RGBA", im.size, (0, 0, 0, 175)))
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
    clay, reveal, pres, mac, lit = (nframes(s) for s in ("clay", "reveal", "presets", "macro", "lighting"))
    out = os.path.join(DIR, "composed")
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    n = [0]

    def emit(im):
        im.convert("RGB").save(os.path.join(out, f"{n[0]:05d}.png"), compress_level=1)
        n[0] += 1

    def fade(i, total, ramp=8):
        return min(1.0, (i + 1) / ramp, (total - i) / ramp)

    # Title
    title = text_card(["Make any Blender mesh", "look 3D printed"],
                      ["SliceField tutorial with the 3DBenchy: import, units, slice, render"], ("clay", 0))
    for i in range(FPS * 3):
        im = title.copy()
        if i > FPS * 3 - 8:
            im = Image.blend(im, load("clay", 0), (i - (FPS * 3 - 8)) / 8)
        emit(im)
    # 1 Import
    for i in range(clay):
        im = load("clay", i)
        caption(im, 1, "Import the STL", "File > Import > STL (.stl), scale 1")
        paste_card(im, menu_card(i / clay), fade(i, clay))
        emit(im)
    # 2 Units: hold the last clay frame (= the first reveal frame, so the cut to step 3 is seamless)
    base, total = load("clay", clay - 1), FPS * 4
    for i in range(total):
        im = base.copy()
        caption(im, 2, "Set the scene to millimetres", "Scene Properties > Units: Unit Scale 0.001, Length Millimeters")
        paste_card(im, units_card(i / total), fade(i, total))
        emit(im)
    # 3 Slice & Apply: click, progress bar, then the layers print up
    pre, post = FPS * 2, FPS
    total3 = pre + reveal + post
    for i in range(total3):
        if i < pre:
            im = load("reveal", 0)
            sub = "N panel > SliceField. Layer height 0.2 mm, then click the button"
            stage = "ready" if i < 14 else "click" if i < 20 else "run"
            c = slice_card(stage, max(0, (i - 20) / (pre - 21)))
        elif i < pre + reveal:
            j = i - pre
            im = load("reveal", j)
            sub = f"Slicing took {INFO['seconds']:.0f} s for this 243k-triangle model; the layers print up from the bed"
            c = slice_card("done" if j > reveal * 0.6 else "run", 1.0)
        else:
            im = load("reveal", reveal - 1)
            sub = "Done: a normal Cycles material, the mesh is untouched"
            c = slice_card("done")
        caption(im, 3, "Slice & Apply", sub)
        paste_card(im, c, fade(i, total3))
        emit(im)
    # 4 Filament presets
    for i in range(pres):
        k, _ = vals_at(i)
        im = load("presets", i)
        caption(im, 4, f"Filament preset: {FILAMENTS[k][0]}", "N panel > Filament Preset, then adjust Color and Roughness")
        paste_card(im, preset_card(i), fade(i, pres))
        emit(im)
    # 5 Lighting + Cycles GPU
    for i in range(lit):
        card, name = render_card(i)
        im = load("lighting", i)
        caption(im, 5, f"Cycles on the GPU, HDRI: {name}", "A CC0 HDRI from polyhaven.com lights the scene; it is hidden from the camera")
        paste_card(im, card, fade(i, lit))
        emit(im)
    # 6 Macro
    for i in range(mac):
        im = load("macro", i)
        caption(im, 6, "Get close", "Layer steps, beads, perimeters and the seam hold up at macro distance")
        paste_card(im, macro_card(), fade(i, mac))
        emit(im)
    # End
    end = text_card(["SliceField"], ["Free and open source: github.com/FrederikHasecke/slicefield",
                                      "3DBenchy by Creative Tools, CC0 (3dbenchy.com)"], ("macro", mac - 1))
    for i in range(FPS * 3):
        emit(Image.blend(load("macro", mac - 1).convert("RGBA"), end, min(1.0, i / 10)))
    return out, n[0]


def encode(out, count):
    # crf 26 keeps it under GitHub's 10 MB video upload limit; layer lines look the same as at 20
    mp4 = os.path.join(DIR, "benchy_tutorial.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(out, "%05d.png"),
                    "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", mp4], check=True)
    preview(out)
    return mp4


def preview(out):
    """README loop from the composed frames (not the mp4, to avoid a second lossy pass): the
    filament section, 6 s at 1280 px."""
    start = FPS * 3 + clay_n() + FPS * 4 + FPS * 2 + reveal_n() + FPS
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-start_number", str(start),
                    "-i", os.path.join(out, "%05d.png"), "-frames:v", str(FPS * 6),
                    "-vf", "fps=12,scale=1280:-1:flags=lanczos", "-loop", "0", "-quality", PREVIEW_Q,
                    "-compression_level", "6", "-preset", "picture", os.path.join(DIR, "benchy_preview.webp")], check=True)


def clay_n():
    return nframes("clay")


def reveal_n():
    return nframes("reveal")


def sheet():
    """One still per filament, from the middle of each hold."""
    cols, w = 3, 640
    h = w * 9 // 16
    im = Image.new("RGB", (cols * w, 2 * h))
    for k in range(len(FILAMENTS)):
        frame = k * (HOLD + BLEND) + HOLD // 2
        f = Image.open(os.path.join(DIR, "frames", "presets", f"{frame:04d}.png")).convert("RGB").resize((w, h), Image.LANCZOS)
        ImageDraw.Draw(f).text((16, h - 40), FILAMENTS[k][0], font=font(28, True), fill=(255, 255, 255))
        im.paste(f, ((k % cols) * w, (k // cols) * h))
    im.save(os.path.join(DIR, "benchy_filaments.jpg"), quality=88)


if __name__ == "__main__":
    if "--preview-only" in argv:  # re-encode the README loop from existing composed frames
        preview(os.path.join(DIR, "composed"))
        sys.exit()
    out, count = build()
    print("frames", count)
    print(encode(out, count))
    sheet()
