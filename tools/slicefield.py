"""Command-line / Python-console entry for the slice-field material.
Implementation and N-panel add-on: fdm_slicefield/ (core.py, __init__.py). Run it through
`tools/check.sh run`, which puts the vendored shapely on PYTHONPATH for Blender.

    tools/check.sh run blender -b --factory-startup --python-exit-code 1 --python tools/slicefield.py -- --check
    tools/check.sh run blender -b scene.blend --python tools/slicefield.py -- \
        [--objects A,B] [--layer 0.2] [--mm] [--seam rear|aligned|random|none] [--out DIR] [--diagnostic]
        [--save copy.blend]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fdm_slicefield.core import *  # noqa: E402,F401,F403
from fdm_slicefield.bake import bake_pbr  # noqa: E402,F401
from fdm_slicefield.core import main  # noqa: E402

if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
