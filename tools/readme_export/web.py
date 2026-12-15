"""README export images, web side: render OUT/benchy.glb (from tools/readme_export/bake.py) in
three.js with headless Chrome on the GPU, print each render's difference to Cycles, and write
OUT/compare_<filament>.jpg (Cycles, Cycles with the baked maps, three.js) and the two README
sheets, export_threejs.jpg (PLA, product and macro) and export_filaments.jpg (the other
filaments, Cycles above three.js), into DOCS (default OUT); each sheet only when its filaments
were baked. --cpu renders with SwiftShader instead, for a check without the GPU. --sheets only
lays out the sheets again.

    tools/check.sh run python3 tools/readme_export/web.py [--out out/readme_export] [--cpu] [--sheets] [DOCS]

Needs google-chrome, Pillow and numpy; the page loads three.js from jsDelivr.
"""
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from lettering import filament, strip  # noqa: E402

argv = sys.argv[1:]
OUT = os.path.abspath(argv.pop(argv.index("--out") + 1) if "--out" in argv
                      else os.path.join(HERE, "..", "..", "out", "readme_export"))
CPU, SHEETS = "--cpu" in argv, "--sheets" in argv
argv = [a for a in argv if a not in ("--out", "--cpu", "--sheets")]
DOCS = argv[0] if argv else OUT
GL = (["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] if CPU
      else ["--use-angle=gl", "--ignore-gpu-blocklist"])
PORT = 8765
SHOTS = ("product", "macro")
COLS = (("blender", "Cycles: SliceField material"), ("blender_baked", "Cycles: baked maps"),
        ("threejs", "three.js r170: baked .glb"))
SLUGS = sorted(f[7:-4] for f in os.listdir(OUT) if f.startswith("benchy_") and f.endswith(".glb"))


class Handler(http.server.SimpleHTTPRequestHandler):
    """Static files from OUT; the page POSTs its canvas to /save?name=X.png."""

    def __init__(self, *a, **k):
        super().__init__(*a, directory=OUT, **k)

    def do_POST(self):
        name = os.path.basename(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)["name"][0])
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def shoot(slug, cam, path, profile):
    if os.path.exists(path):
        os.remove(path)
    chrome = subprocess.Popen(
        ["nice", "-n", "19", "google-chrome", "--headless=new", "--no-first-run",
         f"--user-data-dir={profile}", *GL, "--window-size=1280,960",
         f"http://127.0.0.1:{PORT}/three.html?slug={slug}&cam={cam}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(300):
            if os.path.exists(path) and os.path.getsize(path):
                time.sleep(1)
                return
            time.sleep(1)
        raise RuntimeError(f"three.html?slug={slug}&cam={cam} saved nothing")
    finally:
        chrome.kill()
        chrome.wait()


NAMES = {"pla": "PLA", "silk_pla": "Silk PLA", "wood_fill": "Wood Fill", "carbon_fibre": "Carbon Fibre",
         "translucent_petg": "Translucent PETG"}
COLOR = {"pla": (0.8, 0.25, 0.05)}  # as in bake.py; the others keep their preset's colour
FOOT = 58  # room for a caption


def label(im, text, slug):
    """The picture with a strip of its filament and a caption below."""
    out = Image.new("RGB", (im.width, im.height + FOOT), (22, 24, 27))
    out.paste(im, (0, 0))
    out.paste(strip(filament(NAMES[slug], COLOR.get(slug))[0], im.width, 3), (0, im.height))
    ImageDraw.Draw(out).text((8, im.height + 41), text, font=ImageFont.truetype("DejaVuSans.ttf", 24),
                             fill=(226, 228, 231), anchor="ls")
    return out


def shoot_all():
    shutil.copy(os.path.join(HERE, "three.html"), OUT)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:  # Chrome may still write
        for slug in SLUGS:
            for cam, shot in enumerate(SHOTS):
                t = time.time()
                shoot(slug, cam, os.path.join(OUT, f"threejs_{slug}_{shot}.png"), profile)
                print(f"three.js {slug} {shot}: {time.time() - t:.0f} s")
    server.shutdown()
    with open(os.path.join(OUT, "renderer.txt")) as f:  # what the page drew with
        renderer = f.read()
    print("WebGL:", renderer)
    if not CPU and "SwiftShader" in renderer:
        sys.exit("Chrome fell back to SwiftShader; README images render on the GPU.")


def main():
    if not SHEETS:
        shoot_all()
    for slug in SLUGS:  # per filament: Cycles, Cycles with the baked maps, three.js
        sheet = Image.new("RGB", (800 * len(COLS), (600 + FOOT) * len(SHOTS)))
        for row, shot in enumerate(SHOTS):
            ref = np.asarray(Image.open(os.path.join(OUT, f"blender_{slug}_{shot}.png")).convert("RGB"), float)
            for col, (key, text) in enumerate(COLS):
                im = Image.open(os.path.join(OUT, f"{key}_{slug}_{shot}.png")).convert("RGB")
                # bake.py --cpu renders Cycles at a quarter size: compare at that size
                small = im.resize((ref.shape[1], ref.shape[0]), Image.LANCZOS)
                diff = np.abs(np.asarray(small, float) - ref).mean() / 255
                if key != "blender":
                    print(f"{slug} {shot} {key}: mean abs difference to Cycles {diff:.4f}")
                sheet.paste(label(im.resize((800, 600), Image.LANCZOS), text, slug), (800 * col, (600 + FOOT) * row))
        sheet.save(os.path.join(OUT, f"compare_{slug}.jpg"), quality=88)

    # README: PLA product and macro, Cycles | three.js
    if "pla" in SLUGS:
        sheet = Image.new("RGB", (1600, 2 * (600 + FOOT)))
        for row, shot in enumerate(SHOTS):
            for col, (key, text) in enumerate((COLS[0], COLS[2])):
                im = Image.open(os.path.join(OUT, f"{key}_pla_{shot}.png")).convert("RGB")
                sheet.paste(label(im.resize((800, 600), Image.LANCZOS), text, "pla"), (800 * col, (600 + FOOT) * row))
        sheet.save(os.path.join(DOCS, "export_threejs.jpg"), quality=88)
    # README: the other filaments, cropped to the cabin of the product view, Cycles over three.js
    others = [s for s in ("silk_pla", "wood_fill", "carbon_fibre", "translucent_petg") if s in SLUGS]
    if not others:
        return
    sheet = Image.new("RGB", (560 * len(others), 2 * (560 + FOOT)))
    for col, slug in enumerate(others):
        for row, (key, text) in enumerate((("blender", "Cycles"), ("threejs", "three.js"))):
            im = Image.open(os.path.join(OUT, f"{key}_{slug}_product.png")).convert("RGB")
            k = im.width / 1280
            im = im.crop((round(270 * k), round(40 * k), round(1010 * k), round(780 * k))).resize((560, 560), Image.LANCZOS)
            sheet.paste(label(im, f"{NAMES[slug]}, {text}", slug), (560 * col, (560 + FOOT) * row))
    sheet.save(os.path.join(DOCS, "export_filaments.jpg"), quality=88)


if __name__ == "__main__":
    main()
