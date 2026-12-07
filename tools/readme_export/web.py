"""README export images, web side: render OUT/benchy.glb (from tools/readme_export/bake.py) in
three.js with headless Chrome on the GPU, print each render's difference to Cycles, and write
OUT/compare_<filament>.jpg (Cycles, Cycles with the baked maps, three.js) and the two README
sheets, export_threejs.jpg (PLA, product and macro) and export_filaments.jpg (the other
filaments, Cycles above three.js), into DOCS (default OUT); each sheet only when its filaments
were baked. With Translucent PETG baked it also writes export_translucent.jpg: Cycles and the
.glb in three.js as exported, double-sided, with a depth colour and with the HDRI behind it.
--cpu renders with SwiftShader instead, for a check without the GPU.

    tools/check.sh run python3 tools/readme_export/web.py [--out out/readme_export] [--cpu] [DOCS]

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
argv = sys.argv[1:]
OUT = os.path.abspath(argv.pop(argv.index("--out") + 1) if "--out" in argv
                      else os.path.join(HERE, "..", "..", "out", "readme_export"))
CPU = "--cpu" in argv
argv = [a for a in argv if a not in ("--out", "--cpu")]
DOCS = argv[0] if argv else OUT
GL = (["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] if CPU
      else ["--use-angle=gl", "--ignore-gpu-blocklist"])
PORT = 8765
SHOTS = ("product", "macro")
COLS = (("blender", "Cycles: SliceField material"), ("blender_baked", "Cycles: baked maps"),
        ("threejs", "three.js r170: baked .glb"))
SLUGS = sorted(f[7:-4] for f in os.listdir(OUT) if f.startswith("benchy_") and f.endswith(".glb"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from slicefield.nodes import FILAMENT_PRESETS  # noqa: E402

ATTC = "attc=" + ",".join(f"{c:.4f}" for c in FILAMENT_PRESETS["Translucent PETG"]["color"][:3])
# Translucent PETG in three.js: tag, query for three.html, label
VARIANTS = (("double", "side=1", "double-sided"),
            ("depth10", f"side=1&att=10&{ATTC}", "double-sided, depth colour 10 mm"),
            ("depth4", f"side=1&att=4&{ATTC}", "double-sided, depth colour 4 mm"),
            ("hdri", "env=1", "HDRI behind"),
            ("hdri_double", "env=1&side=1", "HDRI behind, double-sided"))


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


def shoot(slug, cam, path, profile, query=""):
    if os.path.exists(path):
        os.remove(path)
    chrome = subprocess.Popen(
        ["nice", "-n", "19", "google-chrome", "--headless=new", "--no-first-run",
         f"--user-data-dir={profile}", *GL, "--window-size=1280,960",
         f"http://127.0.0.1:{PORT}/three.html?slug={slug}&cam={cam}&{query}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(300):
            if os.path.exists(path) and os.path.getsize(path):
                time.sleep(1)
                im = np.asarray(Image.open(path).convert("RGB"), int)
                if (np.abs(im - im[0, 0]).sum(-1) > 12).mean() < 0.01:
                    raise RuntimeError(f"{path} shows only the background")
                return
            time.sleep(1)
        raise RuntimeError(f"three.html?slug={slug}&cam={cam} saved nothing")
    finally:
        chrome.kill()
        chrome.wait()


def label(im, text, font):
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, im.width, 36), fill=(0, 0, 0))
    draw.text((12, 6), text, font=font, fill=(255, 255, 255))
    return im


def main():
    shutil.copy(os.path.join(HERE, "three.html"), OUT)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:  # Chrome may still write
        for slug in SLUGS:
            for cam, shot in enumerate(SHOTS):
                t = time.time()
                shoot(slug, cam, os.path.join(OUT, f"threejs_{slug}_{shot}.png"), profile)
                print(f"three.js {slug} {shot}: {time.time() - t:.0f} s")
        if "translucent_petg" in SLUGS:
            for tag, query, _ in VARIANTS:
                for cam, shot in enumerate(SHOTS):
                    shoot("translucent_petg", cam, os.path.join(OUT, f"threejs_translucent_petg_{shot}_{tag}.png"),
                          profile, f"{query}&v={tag}")
                print(f"three.js translucent_petg {tag}")
    server.shutdown()
    with open(os.path.join(OUT, "renderer.txt")) as f:  # what the page drew with
        renderer = f.read()
    print("WebGL:", renderer)
    if not CPU and "SwiftShader" in renderer:
        sys.exit("Chrome fell back to SwiftShader; README images render on the GPU.")
    font = ImageFont.truetype("DejaVuSans.ttf", 22)
    for slug in SLUGS:  # per filament: Cycles, Cycles with the baked maps, three.js
        sheet = Image.new("RGB", (800 * len(COLS), 600 * len(SHOTS)))
        for row, shot in enumerate(SHOTS):
            ref = np.asarray(Image.open(os.path.join(OUT, f"blender_{slug}_{shot}.png")).convert("RGB"), float)
            for col, (key, text) in enumerate(COLS):
                im = Image.open(os.path.join(OUT, f"{key}_{slug}_{shot}.png")).convert("RGB")
                # bake.py --cpu renders Cycles at a quarter size: compare at that size
                small = im.resize((ref.shape[1], ref.shape[0]), Image.LANCZOS)
                diff = np.abs(np.asarray(small, float) - ref).mean() / 255
                if key != "blender":
                    print(f"{slug} {shot} {key}: mean abs difference to Cycles {diff:.4f}")
                sheet.paste(label(im.resize((800, 600), Image.LANCZOS), text, font), (800 * col, 600 * row))
        sheet.save(os.path.join(OUT, f"compare_{slug}.jpg"), quality=88)

    # README: PLA product and macro, Cycles | three.js
    if "pla" in SLUGS:
        sheet = Image.new("RGB", (1600, 1200))
        for row, shot in enumerate(SHOTS):
            for col, (key, text) in enumerate((COLS[0], COLS[2])):
                im = Image.open(os.path.join(OUT, f"{key}_pla_{shot}.png")).convert("RGB")
                sheet.paste(label(im.resize((800, 600), Image.LANCZOS), text, font), (800 * col, 600 * row))
        sheet.save(os.path.join(DOCS, "export_threejs.jpg"), quality=88)
    # README: the other filaments, cropped to the cabin of the product view, Cycles over three.js
    others = [s for s in ("silk_pla", "wood_fill", "carbon_fibre", "translucent_petg") if s in SLUGS]
    if not others:
        return
    sheet = Image.new("RGB", (560 * len(others), 1120))
    for col, slug in enumerate(others):
        for row, (key, text) in enumerate((("blender", "Cycles"), ("threejs", "three.js"))):
            im = Image.open(os.path.join(OUT, f"{key}_{slug}_product.png")).convert("RGB")
            k = im.width / 1280
            im = im.crop((round(270 * k), round(40 * k), round(1010 * k), round(780 * k))).resize((560, 560), Image.LANCZOS)
            name = slug.replace("_", " ").title().replace("Pla", "PLA").replace("Petg", "PETG")
            sheet.paste(label(im, f"{name}, {text}", font), (560 * col, 560 * row))
    sheet.save(os.path.join(DOCS, "export_filaments.jpg"), quality=88)
    if "translucent_petg" not in SLUGS:
        return
    # README: Translucent PETG, cabin crops as above; the last tile the macro view with the HDRI behind
    tiles = [("blender_translucent_petg_product", "Cycles"), ("threejs_translucent_petg_product", "three.js as exported")]
    tiles += [(f"threejs_translucent_petg_product_{tag}", text) for tag, _, text in VARIANTS]
    tiles.append(("threejs_translucent_petg_macro_hdri", "HDRI behind, macro"))
    sheet = Image.new("RGB", (560 * 4, 560 * 2))
    for i, (name, text) in enumerate(tiles):
        im = Image.open(os.path.join(OUT, name + ".png")).convert("RGB")
        k = im.width / 1280
        box = (270, 40, 1010, 780) if "product" in name else (270, 110, 1010, 850)
        im = im.crop(tuple(round(v * k) for v in box)).resize((560, 560), Image.LANCZOS)
        sheet.paste(label(im, text, font), (560 * (i % 4), 560 * (i // 4)))
    sheet.save(os.path.join(DOCS, "export_translucent.jpg"), quality=88)


if __name__ == "__main__":
    main()
