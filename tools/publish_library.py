"""Lay out the remote asset library for a static web server (GitHub Pages): the built
SliceField.blend and catalog file, plus the listing Blender 5.2+ reads.

    python3 tools/publish_library.py LIBRARY_DIR SITE_DIR [--blender blender]

LIBRARY_DIR holds the output of tools/build_library.py; SITE_DIR/library/ is what
extension/blender_manifest.toml's remote_url points at.
"""
import glob
import html
import json
import os
import shutil
import subprocess
import string
import sys

URL = "https://frederikhasecke.github.io/slicefield/library/"
REPO = "https://github.com/FrederikHasecke/slicefield"
HERE = os.path.dirname(os.path.abspath(__file__))
KIND = {"NODETREE": "Geometry Nodes modifier", "MATERIAL": "Filament material"}

argv = sys.argv[1:]
blender = argv[argv.index("--blender") + 1] if "--blender" in argv else "blender"
src, site = (a for a in argv if not a.startswith("--") and a != blender)
lib = os.path.join(site, "library")
shutil.rmtree(lib, ignore_errors=True)
os.makedirs(lib)
for f in ("SliceField.blend", "blender_assets.cats.txt"):
    shutil.copy2(os.path.join(src, f), lib)
subprocess.run([blender, "-b", "--factory-startup", "-c", "asset_listing", "generate", lib], check=True)
meta_path = os.path.join(lib, "_asset-library-meta.json")
meta = json.load(open(meta_path))
meta["name"] = "SliceField"
meta["contact"] = {"name": "SliceField", "url": f"{REPO}/issues"}
with open(meta_path, "w") as f:
    json.dump(meta, f, indent=2)
# Jekyll would drop _v1/ and _asset-library-meta.json if Pages ever built the site itself.
open(os.path.join(site, ".nojekyll"), "w").close()

# The page a browser shows at the library URL; Blender reads only the listing.
assets = [a for p in sorted(glob.glob(os.path.join(lib, "_v1", "assets-*.json")))
          for a in json.load(open(p))["assets"]]
assets.sort(key=lambda a: (a["id_type"] != "NODETREE", a["name"]))
items = "\n".join(
    f'    <li><img src="{html.escape(a["thumbnail"]["url"])}" alt="" loading="lazy" width="256" height="256">'
    f'<div><strong>{html.escape(a["name"].removeprefix("SliceField "))}</strong>'
    f'<span>{KIND.get(a["id_type"], a["id_type"].title())}</span></div></li>'
    for a in assets)
page = string.Template(open(os.path.join(HERE, "library_page.html")).read())
with open(os.path.join(lib, "index.html"), "w") as f:
    f.write(page.substitute(url=URL, repo=REPO, assets=items))
shutil.copy2(os.path.join(HERE, "..", "docs", "images", "benchy_hero.jpg"), os.path.join(lib, "hero.jpg"))
with open(os.path.join(site, "index.html"), "w") as f:
    f.write('<!doctype html><meta charset="utf-8"><title>SliceField</title>'
            '<meta http-equiv="refresh" content="0; url=library/"><a href="library/">SliceField</a>\n')
print("SITE", lib)
