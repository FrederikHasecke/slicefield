"""Build the SliceField asset library (SliceField.blend + blender_assets.cats.txt).

    blender -b --factory-startup --python-exit-code 1 --python tools/build_library.py -- \
        [--out out/library]

Build with the oldest supported Blender for a release: a file saved by a newer Blender does
not open in an older one.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from slicefield import library  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = argv[argv.index("--out") + 1] if "--out" in argv else os.path.join(REPO, "out", "library")
print("LIBRARY", library.build(os.path.abspath(out)))
