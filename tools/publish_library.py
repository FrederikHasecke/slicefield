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
meta["contact"] = {"name": "SliceField", "url": "https://github.com/FrederikHasecke/slicefield/issues"}
with open(meta_path, "w") as f:
    json.dump(meta, f, indent=2)
print("SITE", lib)
