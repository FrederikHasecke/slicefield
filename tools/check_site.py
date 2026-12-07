"""Check the remote library site (tools/publish_library.py site) before it is deployed, in
Blender 5.3:

    blender -b --factory-startup --python-exit-code 1 --python tools/check_site.py -- \
        SITE_DIR [PATH...]

For each library PATH under SITE_DIR (default: library/ and every library/vX.Y.Z/), served
from a local web server: Blender's own downloader reads the listing without error, every
file the listing names is there with its size and hash, and each .blend opens and holds
exactly the listed assets. Exits 1 if any library fails.
"""
import functools
import glob
import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
import time

ID_TYPES = {"NODETREE": "node_groups", "MATERIAL": "materials"}


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "SHA256:" + h.hexdigest()


def download(url):
    """Run Blender's listing downloader on url; return an error or None."""
    from _bpy_internal.assets.remote_library import listing_downloader
    done = []
    with tempfile.TemporaryDirectory() as dest:
        d = listing_downloader.RemoteAssetListingDownloader(url, "", dest, lambda *_: None, done.append)
        d.download_and_process()
        start = time.monotonic()
        while not done:
            if time.monotonic() - start > 120:
                d.cancel_and_shutdown()
                return "timed out"
            d.on_timer_event()
            time.sleep(d._DOWNLOAD_POLL_INTERVAL)
        if d.status != listing_downloader.DownloadStatus.FINISHED_SUCCESSFULLY:
            return f"{d.status.value}: {d.error_message}"
    return None


def check(lib):
    """Errors of the library in directory lib, which the downloader has read."""
    import bpy
    errors = []

    def file_ok(rel, size, hash_):
        path = os.path.join(lib, rel)
        if not os.path.isfile(path):
            errors.append(f"missing {rel}")
        elif size is not None and os.path.getsize(path) != size:
            errors.append(f"{rel}: {os.path.getsize(path)} bytes, listing says {size}")
        elif sha256(path) != hash_:
            errors.append(f"{rel}: hash differs from the listing")

    meta = json.load(open(os.path.join(lib, "_asset-library-meta.json")))
    index = json.load(open(os.path.join(lib, meta["api_versions"]["v1"]["url"])))
    assets, files = [], []
    for page in index["pages"]:
        p = json.load(open(os.path.join(lib, page["url"])))
        assets += p["assets"]
        files += p.get("files", [])
    if not assets or len(assets) != index["asset_count"]:
        errors.append(f"{len(assets)} assets in the pages, index says {index['asset_count']}")
    for f in files:
        file_ok(f["path"], f["size_in_bytes"], f["hash"])
    for a in assets:
        file_ok(a["thumbnail"]["url"], None, a["thumbnail"]["hash"])
    if errors:
        return errors

    for f in files:
        listed = {(a["id_type"], a["name"]) for a in assets if f["path"] in a["files"]}
        with bpy.data.libraries.load(os.path.join(lib, f["path"]), assets_only=True) as (src, _):
            held = {(t, n) for t, attr in ID_TYPES.items() for n in getattr(src, attr)}
        if listed != held:
            errors.append(f"{f['path']}: listed but not in the file {sorted(listed - held)}, "
                          f"in the file but not listed {sorted(held - listed)}")
    if ("NODETREE", "SliceField") not in {(a["id_type"], a["name"]) for a in assets}:
        errors.append("no SliceField modifier in the listing")
    return errors


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        sys.exit(__doc__)
    site = os.path.abspath(argv[0])
    paths = argv[1:] or ["library/"] + sorted(
        os.path.relpath(p, site) + "/" for p in glob.glob(os.path.join(site, "library", "v*.*.*")))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    failed = False
    for path in paths:
        url = f"http://127.0.0.1:{server.server_port}/{path.strip('/')}/"
        lib = os.path.join(site, path)
        if not os.path.isfile(os.path.join(lib, "_asset-library-meta.json")):
            errors = ["no _asset-library-meta.json"]
        elif err := download(url):
            errors = [f"Blender's downloader: {err}"]
        else:
            errors = check(lib)
        print(f"SITE-CHECK {'FAIL' if errors else 'ok  '} {path}")
        for e in errors:
            print(f"SITE-CHECK   {e}")
        failed |= bool(errors)
    server.shutdown()
    if failed:
        sys.exit(1)
    print(f"SITE-CHECK OK: {len(paths)} libraries")


# Blender's downloader starts a subprocess that imports this file again: only run as a script.
if __name__ == "__main__":
    main()
