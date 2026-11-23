"""Manage the shapely wheels the extension bundles (numpy ships with Blender).

    python3 tools/wheels.py download [--version 2.1.2]  # all Blender pythons x platforms, then `manifest`
    python3 tools/wheels.py manifest                    # rewrite the manifest's wheels list from the folder
    python3 tools/wheels.py vendor [--python 3.13]      # unpack this host's wheel into .vendor/ (dev checkout)

cp311 = Blender 4.2-4.5, cp313 = Blender 5.x. shapely has no Windows-ARM wheel.
`download` needs pip in the running interpreter; it fetches binaries only.
"""
import glob
import os
import platform
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WHEELS = os.path.join(ROOT, "fdm_slicefield", "wheels")
MANIFEST = os.path.join(ROOT, "fdm_slicefield", "blender_manifest.toml")
VENDOR = os.path.join(ROOT, ".vendor")
PYTHONS = ("3.11", "3.13")
PLATFORMS = {  # pip --platform tag -> wheel filename fragment
    "win_amd64": "win_amd64",
    "manylinux_2_17_x86_64": "manylinux_2_17_x86_64",
    "manylinux_2_17_aarch64": "manylinux_2_17_aarch64",
    "macosx_11_0_arm64": "macosx_11_0_arm64",
    "macosx_10_9_x86_64": "macosx_10_9_x86_64",
}
# Blender 5.x (cp313) has no Intel-mac build, and shapely publishes no cp313 macosx_10_9 wheel.
SKIP = {("3.13", "macosx_10_9_x86_64")}
HOST = {
    ("Linux", "x86_64"): "manylinux_2_17_x86_64",
    ("Linux", "aarch64"): "manylinux_2_17_aarch64",
    ("Darwin", "arm64"): "macosx_11_0_arm64",
    ("Darwin", "x86_64"): "macosx_10_9_x86_64",
    ("Windows", "AMD64"): "win_amd64",
}


def arg(argv, key, default):
    return argv[argv.index(key) + 1] if key in argv else default


def download(version):
    os.makedirs(WHEELS, exist_ok=True)
    for py in PYTHONS:
        for plat in PLATFORMS:
            if (py, plat) in SKIP:
                continue
            subprocess.run([sys.executable, "-m", "pip", "download", f"shapely=={version}",
                            "--only-binary=:all:", "--no-deps", "--python-version", py,
                            "--platform", plat, "-d", WHEELS], check=True)


def manifest():
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(WHEELS, "*.whl")))
    if not names:
        sys.exit(f"no wheels in {WHEELS}; run `python3 tools/wheels.py download` first")
    block = "wheels = [\n" + "".join(f'  "./wheels/{n}",\n' for n in names) + "]"
    text = open(MANIFEST).read()
    new, n = re.subn(r"^wheels = \[.*?^\]", block, text, flags=re.S | re.M)
    if n != 1:
        sys.exit("wheels list not found in manifest")
    open(MANIFEST, "w").write(new)
    print(f"manifest: {len(names)} wheels")


def vendor(py):
    plat = HOST.get((platform.system(), platform.machine()))
    if plat is None:
        sys.exit(f"no shapely wheel for {platform.system()} {platform.machine()}")
    tag = "cp" + py.replace(".", "")
    hits = [p for p in glob.glob(os.path.join(WHEELS, f"shapely-*-{tag}-{tag}-*.whl"))
            if PLATFORMS[plat] in os.path.basename(p)]
    if not hits:
        sys.exit(f"no {tag} {plat} wheel in {WHEELS}; run `python3 tools/wheels.py download` first")
    with zipfile.ZipFile(hits[0]) as z:
        z.extractall(VENDOR)
        for info in z.infolist():  # zipfile drops the exec bit on bundled libs
            mode = info.external_attr >> 16
            if mode:
                os.chmod(os.path.join(VENDOR, info.filename), mode)
    print(f"vendored {os.path.basename(hits[0])} -> {VENDOR}")


if __name__ == "__main__":
    argv = sys.argv[1:]
    cmd = argv[0] if argv else ""
    if cmd == "download":
        download(arg(argv, "--version", "2.1.2"))
        manifest()
    elif cmd == "manifest":
        manifest()
    elif cmd == "vendor":
        vendor(arg(argv, "--python", "3.13"))
    else:
        sys.exit(__doc__)
