"""Load fdm_slicefield/core.py without Blender.

The package __init__ imports bpy, so importing `fdm_slicefield.core` would need
Blender; core.py itself imports bpy only inside the functions that use it.
"""
import importlib.util
import pathlib

import pytest

CORE = pathlib.Path(__file__).resolve().parent.parent / "fdm_slicefield" / "core.py"


@pytest.fixture(scope="session")
def core():
    spec = importlib.util.spec_from_file_location("slicefield_core", CORE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
