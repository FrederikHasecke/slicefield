"""Lay out the remote asset library for a static web server (GitHub Pages).

    python3 tools/publish_library.py library LIBRARY_DIR ZIP [--blender blender]
    python3 tools/publish_library.py site SITE_DIR ZIP... [--latest X.Y.Z]

library: one release's library as a zip: the built SliceField.blend and catalog file
(LIBRARY_DIR holds the output of tools/build_library.py), the listing Blender reads, the CC0
notice and the page a browser shows. CI attaches it to the release as
slicefield-library-X.Y.Z.zip and never replaces it afterwards.

site: the whole site from release zips (slicefield-library-X.Y.Z.zip). Each goes to
library/vX.Y.Z/, the remote_url of that version's extension, and stays unchanged there. The
newest (or --latest) is also copied to library/, the URL Blender 5.2 users add by hand.
There the newest gets its web page from this checkout, so the page can change between releases.
library/versions.json lists the versions.
"""
import glob
import html
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import zipfile

BASE = "https://frederikhasecke.github.io/slicefield/library/"
REPO = "https://github.com/FrederikHasecke/slicefield"
HERE = os.path.dirname(os.path.abspath(__file__))
KIND = {"NODETREE": "Geometry Nodes modifier", "MATERIAL": "Filament material"}
ZIP_NAME = re.compile(r"slicefield-library-(\d+)\.(\d+)\.(\d+)\.zip$")


def write_page(lib):
    """The page a browser shows at the library URL; Blender reads only the listing."""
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
        f.write(page.substitute(url=BASE, repo=REPO, assets=items))
    for image, name in (("bench.jpg", "hero.jpg"), ("social_card.jpg", "card.jpg")):
        shutil.copy2(os.path.join(HERE, "..", "docs", "images", image), os.path.join(lib, name))
    for image in glob.glob(os.path.join(HERE, "site", "*.png")):  # tools/identity.py
        shutil.copy2(image, lib)


def library(src, out_zip, blender):
    with tempfile.TemporaryDirectory() as lib:
        for f in ("SliceField.blend", "blender_assets.cats.txt"):
            shutil.copy2(os.path.join(src, f), lib)
        subprocess.run([blender, "-b", "--factory-startup", "-c", "asset_listing", "generate", lib],
                       check=True)
        meta_path = os.path.join(lib, "_asset-library-meta.json")
        meta = json.load(open(meta_path))
        meta["name"] = "SliceField"
        meta["contact"] = {"name": "SliceField", "url": f"{REPO}/issues"}
        with open(meta_path, "w") as f:
            json.dump(meta, f, indent=2)

        write_page(lib)
        shutil.copy2(os.path.join(HERE, "..", "library", "LICENSE"), os.path.join(lib, "LICENSE.txt"))

        os.makedirs(os.path.dirname(os.path.abspath(out_zip)), exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(lib):
                dirs.sort()
                for name in sorted(files):
                    path = os.path.join(root, name)
                    z.write(path, os.path.relpath(path, lib))
    print("LIBRARY", out_zip)


def site(out, zips, latest):
    versions = {}
    for path in zips:
        m = ZIP_NAME.search(os.path.basename(path))
        if not m:
            sys.exit(f"not a slicefield-library-X.Y.Z.zip: {path}")
        versions[tuple(map(int, m.groups()))] = path
    if not versions:
        sys.exit("no library zips")
    pick = tuple(map(int, latest.split("."))) if latest else max(versions)
    if pick not in versions:
        sys.exit(f"--latest {latest}: no zip for that version")

    shutil.rmtree(out, ignore_errors=True)
    lib = os.path.join(out, "library")
    names = {}
    for v, path in sorted(versions.items()):
        name = "%d.%d.%d" % v
        names[v] = name
        with zipfile.ZipFile(path) as z:
            z.extractall(os.path.join(lib, "v" + name))
    shutil.copytree(os.path.join(lib, "v" + names[pick]), lib, dirs_exist_ok=True)
    if pick == max(versions):  # an older version keeps the page that describes it
        write_page(lib)
    with open(os.path.join(lib, "versions.json"), "w") as f:
        json.dump({"latest": names[pick], "versions": [names[v] for v in sorted(versions)]}, f,
                  indent=2)
    # Jekyll would drop _v1/ and _asset-library-meta.json if Pages ever built the site itself.
    open(os.path.join(out, ".nojekyll"), "w").close()
    with open(os.path.join(out, "index.html"), "w") as f:
        f.write('<!doctype html><meta charset="utf-8"><title>SliceField</title>'
                '<meta http-equiv="refresh" content="0; url=library/"><a href="library/">SliceField</a>\n')
    print("SITE", lib, "latest", names[pick], "versions", ", ".join(names[v] for v in sorted(versions)))


argv = sys.argv[1:]
opts = {}
for key in ("--blender", "--latest"):
    if key in argv:
        i = argv.index(key)
        opts[key] = argv[i + 1]
        del argv[i:i + 2]
if len(argv) >= 3 and argv[0] == "library":
    library(argv[1], argv[2], opts.get("--blender", "blender"))
elif len(argv) >= 3 and argv[0] == "site":
    site(argv[1], argv[2:], opts.get("--latest"))
else:
    sys.exit(__doc__)
