"""Load fdm_slicefield/core.py without Blender.

The package __init__ imports bpy, so importing `fdm_slicefield.core` would need
Blender; core.py itself imports bpy only inside the functions that use it.
"""
import importlib.util
import os
import pathlib
import sys

import pytest

# Before numpy loads: BLAS thread pools otherwise spin up one thread per core.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORE = ROOT / "fdm_slicefield" / "core.py"

try:
    import shapely  # noqa: F401  (a venv with shapely wins)
except ImportError:  # shapely unpacked by `tools/wheels.py vendor`
    sys.path.append(str(ROOT / ".vendor"))


@pytest.fixture(scope="session")
def core():
    spec = importlib.util.spec_from_file_location("slicefield_core", CORE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
