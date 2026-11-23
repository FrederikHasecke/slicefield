"""Contact sheet of renders, one row per glob pattern (needs Pillow):

    python3 tools/gallery.py OUT.png "out/renders/Suzanne_*.png" "out/renders/Sphere_*.png"
"""
import glob
import os
import sys

from PIL import Image, ImageDraw

W = 420
out, pats = sys.argv[1], sys.argv[2:]
rows = [sorted(glob.glob(p)) for p in pats]
H = int(W * 0.75)
cols = max(len(r) for r in rows)
sheet = Image.new("RGB", (cols * W, len(rows) * (H + 18)), (32, 34, 40))
for ri, row in enumerate(rows):
    for ci, path in enumerate(row):
        im = Image.open(path).convert("RGB").resize((W, H), Image.LANCZOS)
        sheet.paste(im, (ci * W, ri * (H + 18) + 18))
        ImageDraw.Draw(sheet).text((ci * W + 6, ri * (H + 18) + 3),
                                   os.path.basename(path)[:-4].replace("Prusa_Follower_", ""),
                                   fill=(230, 230, 230))
sheet.save(out)
