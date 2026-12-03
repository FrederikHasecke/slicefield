"""Lay out the remote asset library for a static web server (GitHub Pages): the built
SliceField.blend and catalog file, plus the listing Blender 5.2+ reads.

    python3 tools/publish_library.py LIBRARY_DIR SITE_DIR [--blender blender]

LIBRARY_DIR holds the output of tools/build_library.py; SITE_DIR/library/ is what
extension/blender_manifest.toml's remote_url points at.
"""
import json
import os
import shutil
import subprocess
import sys

URL = "https://frederikhasecke.github.io/slicefield/library/"
REPO = "https://github.com/FrederikHasecke/slicefield"
# For a browser that opens the library URL; Blender reads only the listing.
PAGE = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SliceField asset library</title></head>
<body style="font-family: sans-serif; max-width: 40em; margin: 2em auto; padding: 0 1em">
<h1>SliceField asset library</h1>
<p>A Blender remote asset library: a Geometry Nodes modifier and filament materials that make
a mesh look FDM 3D printed. CC0 1.0.</p>
<p>Blender 5.3+: install the SliceField extension. Blender 5.2: add <code>{URL}</code> in
Preferences &rarr; File Paths &rarr; Asset Libraries. Older versions: download
<code>SliceField.blend</code> from the
<a href="{REPO}/releases/latest">latest release</a>.</p>
<p><a href="{REPO}#readme">Documentation and source</a></p>
</body></html>
"""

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
for d in (site, lib):
    with open(os.path.join(d, "index.html"), "w") as f:
        f.write(PAGE)
print("SITE", lib)
