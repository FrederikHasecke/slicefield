"""Load fdm_slicefield/core.py without Blender.

The package __init__ imports bpy, so importing `fdm_slicefield.core` would need
Blender; core.py itself imports bpy only inside the functions that use it.
"""
import importlib.util
import os
import pathlib

import pytest

# Before numpy loads: BLAS thread pools otherwise spin up one thread per core.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

CORE = pathlib.Path(__file__).resolve().parent.parent / "fdm_slicefield" / "core.py"


@pytest.fixture(scope="session")
def core():
    spec = importlib.util.spec_from_file_location("slicefield_core", CORE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
