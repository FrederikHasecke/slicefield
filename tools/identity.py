"""The project's media in its own lettering (tools/lettering.py). Needs numpy and Pillow:

    python3 tools/identity.py gallery SCENES    docs/images/: bench, evening, filaments, details and
                                                own_materials.jpg from tools/readme_scenes.py
    python3 tools/identity.py card              docs/images/social_card.jpg, 1280 x 640
    python3 tools/identity.py site              tools/site/: wordmark, icon and step marks of the
                                                web page

Titles and filament names are printed, in the filament they name or the asset's default blue;
steps are counted in layers; type under about 60 px is plain, as its beads would not show.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

from lettering import Print, filament, layers, strip

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGES = os.path.join(ROOT, "docs", "images")
SITE = os.path.join(ROOT, "tools", "site")
BACK = (22, 24, 27)
STEPS = ("Matte PLA", "PLA", "PETG", "TPU", "Silk PLA")  # the quick start's five steps
# The renders of tools/readme_scenes.py: filament and its colour there (None: the preset's)
PARTS = (("PLA", "#1f5fe0"), ("Silk PLA", "#8a2be2"), ("Translucent PETG", "#14b8b0"),
         ("TPU", "#e6a817"), ("Carbon Fibre", None), ("Wood Fill", None))
# and with a caption
MACROS = (("macro_GEARS", "Flat tops: perimeters trace every tooth", "PETG", "#c8102e"),
          ("macro_PAWN", "Round top: the steps widen to the summit", "PLA", "#1f5fe0"),
          ("macro_ROOK", "Walls: fine, even layer lines", "Silk PLA", "#8a2be2"),
          ("macro_TYRE", "Treads and grooves: layers on every face", "TPU", "#e6a817"),
          ("macro_BRACKET", "Top infill between rounded holes", "Carbon Fibre", None),
          ("macro_BOWL", "Wood grain that runs with the line", "Wood Fill", None))
OWN = (("own_AS_IS", "As it comes", "PLA", "#1f5fe0"),
       ("own_PAINT", "Paint band, on the group's Normal", "PLA", "#f2b41b"),
       ("own_PRIMER", "Primer on the Wall mask", "Matte PLA", "#9c9c9a"),
       ("own_PERIMETER", "Colour on the Perimeter mask", "PLA", "#f2b41b"))


def linear(hexs):
    c = [int(hexs[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c]


def plain(size):
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)


def save(im, name):
    im.convert("RGB").save(os.path.join(IMAGES, name), quality=88, optimize=True, progressive=True)


def tiles(scenes, files, cols, w, h, foot):
    """Pictures in a grid with room below each; yields where its caption goes."""
    sheet = Image.new("RGB", (cols * w - 6, -(-len(files) // cols) * (h + foot)), BACK)
    spots = []
    for i, name in enumerate(files):
        x, y = i % cols * w, i // cols * (h + foot)
        im = Image.open(os.path.join(scenes, name + ".png")).convert("RGB")
        sheet.paste(im.resize((w - 6, h), Image.LANCZOS), (x, y))
        spots.append((x, y + h))
    return sheet, spots


def captioned(scenes, items, cols):
    sheet, spots = tiles(scenes, [i[0] for i in items], cols, 760, 570, 78)
    for (x, y), (_, text, name, color) in zip(spots, items):
        sheet.paste(strip(filament(name, color and linear(color))[0], 754), (x, y + 6))
        ImageDraw.Draw(sheet).text((x + 4, y + 54), text, font=plain(28), fill=(226, 228, 231), anchor="ls")
    return sheet


def gallery(scenes):
    for name in ("bench", "evening"):
        save(Image.open(os.path.join(scenes, name + ".png")), name + ".jpg")
    save(captioned(scenes, MACROS, 3), "details.jpg")
    save(captioned(scenes, OWN, 2), "own_materials.jpg")
    sheet, spots = tiles(scenes, ["part_" + n.upper().replace(" ", "_") for n, _ in PARTS], 3, 660, 528, 176)
    for (x, y), (name, color) in zip(spots, PARTS):
        # a long name takes a second line: every letter keeps the same line width
        for j, text in enumerate([name] if len(name) < 13 else name.split(" ")):
            p = Print(text, 3, color=color and linear(color), name=name, shadow=False)
            letters = p.draw()
            sheet.paste(letters, (x + 4 - p.pad, y + 20 + 74 * j - p.pad), letters)
    save(sheet.crop((0, 0, sheet.width, sheet.height - 74)), "filaments.jpg")


def card():
    """The wordmark in two lines beside the parts of the bench."""
    im = Image.new("RGB", (1280, 640), BACK)
    bench = Image.open(os.path.join(IMAGES, "bench.jpg")).convert("RGB")
    bench = bench.resize((round(bench.width * 640 / bench.height), 640), Image.LANCZOS)
    im.paste(bench.crop((32, 0, 772, 640)), (540, 0))
    for i, text in enumerate(("SLICE", "FIELD")):
        p = Print(text, 3.5, stroke=8)
        letters = p.draw()
        im.paste(letters, (32 - p.pad, 112 + 164 * i - p.pad), letters)
    for i, text in enumerate(("Make any Blender mesh", "look 3D printed. Free, CC0.")):
        ImageDraw.Draw(im).text((34, 490 + 44 * i), text, font=plain(32), fill=(226, 228, 231), anchor="ls")
    save(im, "social_card.jpg")


def site():
    os.makedirs(SITE, exist_ok=True)
    im = Print("SLICEFIELD", 4.5, stroke=8, shadow=False).draw()
    im.crop(im.getbbox()).save(os.path.join(SITE, "wordmark.png"), optimize=True)
    for i in range(len(STEPS)):
        mark = layers([filament(n) for n in STEPS[:i + 1]], total=len(STEPS), bead=8, rows=3, outline=(.5, .8))
        mark.save(os.path.join(SITE, f"step{i + 1}.png"), optimize=True)
    s = Print("S", 10, shadow=False).draw()
    s = s.crop(s.getbbox())
    icon = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    s = s.resize((round(s.width * 244 / s.height), 244), Image.LANCZOS)
    icon.alpha_composite(s, ((256 - s.width) // 2, 6))
    icon.resize((64, 64), Image.LANCZOS).save(os.path.join(SITE, "icon.png"), optimize=True)


if __name__ == "__main__":
    jobs = {"gallery": gallery, "card": card, "site": site}
    if len(sys.argv) < 2 or sys.argv[1] not in jobs:
        sys.exit(__doc__)
    jobs[sys.argv[1]](*sys.argv[2:])
