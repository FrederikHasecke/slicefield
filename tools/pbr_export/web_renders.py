"""PBR export check, web side: render OUT/benchy.glb (from tools/pbr_export/export.py) in
three.js and Babylon.js with headless Chrome (SwiftShader, no GPU), and write side-by-side
sheets with the Cycles renders: OUT/pbr_export{,_paint}_{product,macro}.jpg (the look, and the
material with a paint band mixed over it).

    python3 tools/pbr_export/web_renders.py [--out out/pbr_export]

Needs google-chrome, Pillow and numpy; the pages load three.js and Babylon.js from jsDelivr.
Each engine's HDRI rotation is the one that matched Blender's product shot best: the
equirectangular conventions differ (three.js 180°, Babylon.js 90°).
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
OUT = os.path.abspath(argv[argv.index("--out") + 1] if "--out" in argv
                      else os.path.join(HERE, "..", "..", "out", "pbr_export"))
PORT = 8765
SHOTS = ("product", "macro")
VARIANTS = (("", "SliceField shader"), ("_paint", "your material"))
ENGINES = (("threejs", "three.html", "rot=2", "three.js r170: exported .glb"),
           ("babylon", "babylon.html", "rot=1&tm=aces", "Babylon.js 7.54: exported .glb"))


class Handler(http.server.SimpleHTTPRequestHandler):
    """Static files from OUT; the pages POST their canvas to /save?name=X.png."""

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


def shoot(page, query, path, profile):
    if os.path.exists(path):
        os.remove(path)
    chrome = subprocess.Popen(
        ["nice", "-n", "19", "google-chrome", "--headless=new", "--no-first-run",
         f"--user-data-dir={profile}", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
         "--window-size=1280,960", f"http://127.0.0.1:{PORT}/{page}?{query}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(300):
            if os.path.exists(path) and os.path.getsize(path):
                time.sleep(1)
                return
            time.sleep(1)
        raise RuntimeError(f"{page}?{query} saved nothing")
    finally:
        chrome.kill()
        chrome.wait()


def main():
    for page in ("three.html", "babylon.html"):
        shutil.copy(os.path.join(HERE, page), OUT)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:  # Chrome may still write
        for tag, _ in VARIANTS:
            for key, page, query, _ in ENGINES:
                for cam, shot in enumerate(SHOTS):
                    t = time.time()
                    shoot(page, f"cam={cam}&{query}&glb=benchy{tag}.glb&tag={tag}",
                          os.path.join(OUT, f"{key}_{shot}{tag}.png"), profile)
                    print(f"{key} {shot}{tag}: {time.time() - t:.0f} s")
    server.shutdown()
    font = ImageFont.truetype("DejaVuSans.ttf", 22)
    for (tag, what), shot in ((v, s) for v in VARIANTS for s in SHOTS):
        cols = [("blender", f"Blender Cycles: {what}")] + [(k, label) for k, _, _, label in ENGINES]
        ref = np.asarray(Image.open(os.path.join(OUT, f"blender_{shot}{tag}.png")).convert("RGB"),
                         float)
        sheet = Image.new("RGB", (800 * len(cols), 600))
        for i, (key, label) in enumerate(cols):
            im = Image.open(os.path.join(OUT, f"{key}_{shot}{tag}.png")).convert("RGB")
            diff = np.abs(np.asarray(im, float) - ref).mean() / 255
            print(f"{shot}{tag} {key}: mean abs difference to Cycles {diff:.4f}")
            im = im.resize((800, 600), Image.LANCZOS)
            draw = ImageDraw.Draw(im)
            draw.rectangle((0, 0, 800, 36), fill=(0, 0, 0))
            draw.text((12, 6), label, font=font, fill=(255, 255, 255))
            sheet.paste(im, (800 * i, 0))
        sheet.save(os.path.join(OUT, f"pbr_export{tag}_{shot}.jpg"), quality=88)


if __name__ == "__main__":
    main()
