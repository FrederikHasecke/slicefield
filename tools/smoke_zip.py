"""Install a built extension zip into a clean Blender profile and use it.

    python3 tools/smoke_zip.py dist/fdm_slicefield-X.Y.Z-linux_x64.zip

This is what a user (and the extensions.blender.org reviewer) does with the zip:
Install from Disk, enable, use. The other checks import the repo as a plain package
(`sys.path`, shapely from `.vendor`); this one loads `bl_ext.user_default.fdm_slicefield`
with the wheels installed by Blender, and bakes in the second Blender through the same
profile. Steps, on a fresh profile with online access off:

  1. `extension validate` and `extension install-file -e` of the zip;
  2. slice a cube, apply a filament preset, bake one small map (BakeJob);
  3. again with the package directory read-only (a "System" repository install);
  4. `extension remove`, and the package directory is gone.

The profile lives in a temp dir (BLENDER_USER_RESOURCES), so the user's own Blender is
not touched. `blender` comes from PATH or $BLENDER; SF_THREADS caps its threads.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = "fdm_slicefield"
REPO = "user_default"


def blender(*args, env):
    cmd = [os.environ.get("BLENDER", "blender"), "-b", "--factory-startup", "--offline-mode",
           "--threads", os.environ.get("SF_THREADS", "2"), *args]
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, env=env, check=True, stdin=subprocess.DEVNULL)


def set_readonly(path, readonly):
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            p = os.path.join(root, name)
            if not os.path.islink(p):
                os.chmod(p, os.stat(p).st_mode & ~0o222 if readonly else os.stat(p).st_mode | 0o200)
    os.chmod(path, os.stat(path).st_mode & ~0o222 if readonly else os.stat(path).st_mode | 0o200)


def drive(zip_path):
    zip_path = os.path.abspath(zip_path)
    profile = tempfile.mkdtemp(prefix="sf_smoke_")
    # BLENDER_USER_CONFIG, _EXTENSIONS, ... override _RESOURCES: drop them, or the install
    # would land in the user's own Blender
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("BLENDER_USER_", "BLENDER_SYSTEM_"))}
    env.update(BLENDER_USER_RESOURCES=profile, SF_SMOKE_PROFILE=profile)
    pkg = os.path.join(profile, "extensions", REPO, EXT)
    try:
        blender("-c", "extension", "validate", zip_path, env=env)
        blender("-c", "extension", "install-file", "-r", REPO, "-e", zip_path, env=env)
        assert os.path.isdir(pkg), f"install-file left no {pkg}"
        inside = ["--python-exit-code", "1", "--python", os.path.abspath(__file__), "--"]
        blender(*inside, "inside", env=env)

        set_readonly(pkg, True)
        try:
            try:
                open(os.path.join(pkg, "probe"), "w").close()
                sys.exit("the package directory is still writable (running as root?): "
                         "the read-only run would prove nothing")
            except OSError:
                pass
            blender(*inside, "inside", env=env)
        finally:
            set_readonly(pkg, False)

        blender("-c", "extension", "remove", EXT, env=env)
        assert not os.path.exists(pkg), f"extension remove left {pkg}"
        print("smoke test passed:", os.path.basename(zip_path))
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def inside():
    import time
    import bpy

    profile = os.environ["SF_SMOKE_PROFILE"]
    module = f"bl_ext.{REPO}.{EXT}"
    # --factory-startup ignores the saved preferences, so enable it the way the UI does
    bpy.ops.preferences.addon_enable(module=module)
    assert module in sys.modules, f"{module} did not load"
    assert hasattr(bpy.ops.fdm_sf, "slice"), f"{module} enabled but its operators are not registered"
    pkg = sys.modules[module]
    root = os.path.realpath(os.path.join(profile, "extensions"))
    where = os.path.realpath(pkg.__file__)
    assert where.startswith(root + os.sep), where
    core = sys.modules[f"{module}.core"]
    import shapely
    sh = os.path.realpath(shapely.__file__)
    assert sh.startswith(root + os.sep), f"shapely is not the one Blender installed: {sh}"
    print("extension:", where, "\nshapely:  ", sh, flush=True)

    scene = bpy.context.scene
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 4), scale=(8, 8, 8))
    cube = bpy.context.object
    work = tempfile.mkdtemp(prefix="sf_smoke_work_")  # fields and baked maps go next to the file
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(work, "smoke.blend"))
    scene.fdm_sf.units = "MM"
    scene.fdm_sf.layer_height = 0.2
    assert bpy.ops.fdm_sf.slice() == {"FINISHED"}
    assert core.fdm_material(cube) is not None and "fdm_sf" in cube
    assert bpy.ops.fdm_sf.filament_preset(preset="PETG") == {"FINISHED"}
    rough = core.setting_socket(core.settings_of(core.fdm_material(cube)), "roughness")
    assert abs(rough.default_value - core.FILAMENT_PRESETS["PETG"]["roughness"]) < 1e-6

    # the package directory must stay untouched: fields are packed, maps go next to the .blend
    scene.render.threads_mode, scene.render.threads = "FIXED", 2
    job = pkg.bake.BakeJob([cube], "//maps", 256, samples=1)
    t0 = time.time()
    while job.running():
        assert time.time() - t0 < 300, job.tail
        time.sleep(0.2)
    result = job.finish()
    assert job.done == [cube.name] and not job.failed, (job.failed, job.tail)
    paths = result[cube.name]["paths"]
    assert paths and all(os.path.getsize(p) > 0 for p in paths.values()), paths
    assert all(os.path.realpath(p).startswith(os.path.realpath(work)) for p in paths.values()), paths
    print("sliced, preset applied, baked:", ", ".join(sorted(paths)), flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[-1] == "inside":  # run by blender() above, `-- inside`
        inside()
    elif len(sys.argv) == 2:
        drive(sys.argv[1])
    else:
        sys.exit(__doc__)
