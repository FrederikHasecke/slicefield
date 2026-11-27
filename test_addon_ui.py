"""Disabling the extension mid-slice and mid-bake, in a Blender with a window: the modal
operators, their event timers and the Preferences disable are the real ones.

    tools/check.sh ui
check.sh links the extension into the "user_default" repository of a temporary
BLENDER_USER_RESOURCES, where Install from Disk puts it; the bake's second Blender finds it
there too. The run ends by quitting Blender mid-bake; check.sh then checks that the second
Blender and the temp copy of the .blend are gone (SF_QUIT_PROBE: the file for its pid, dir).
A second run (SF_UI_SCENARIO=quit_slice) quits mid-slice.
"""
import os, sys, tempfile, time, traceback, bpy

DEADLINE = time.monotonic() + 600
errors = []  # exceptions raised inside the operators' modal()/cancel()

prefs = bpy.context.preferences
repo = next(r for r in prefs.extensions.repos if r.module == "user_default")
assert os.path.isdir(os.path.join(repo.directory, "fdm_slicefield")), \
    f"fdm_slicefield is not installed in {repo.directory}: run tools/check.sh ui"
MOD = "bl_ext.user_default.fdm_slicefield"


def step(msg):
    print("UI-TEST", msg, flush=True)


def enable():
    assert bpy.ops.preferences.addon_enable(module=MOD) == {"FINISHED"}
    return sys.modules[MOD]


def disable():
    assert bpy.ops.preferences.addon_disable(module=MOD) == {"FINISHED"}
    assert MOD not in prefs.addons


def count_calls(cls):
    """Count the calls Blender makes into the operator's modal(), and record errors."""
    calls, modal, cancel = [0], cls.modal, cls.cancel

    def guarded(f, *args):
        try:
            return f(*args)
        except Exception:
            errors.append(traceback.format_exc())
            raise

    # Blender passes as many arguments as the function names: no *args here
    def counted_modal(self, context, event):
        calls[0] += 1
        return guarded(modal, self, context, event)

    def guarded_cancel(self, context):
        return guarded(cancel, self, context)
    cls.modal, cls.cancel = counted_modal, guarded_cancel
    return calls


def view3d():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    return dict(window=win, area=area, region=region)


def select(obj):
    for o in bpy.context.scene.objects:
        o.select_set(o is obj)
    bpy.context.view_layer.objects.active = obj


def wait(cond, what):
    while not cond():
        assert time.monotonic() < DEADLINE, f"timed out waiting for {what}"
        yield 0.05


def no_handler_left(calls):
    """A modal handler left behind gets every TIMER event of its window: send some."""
    n, wm, win = calls[0], bpy.context.window_manager, view3d()["window"]
    timer = wm.event_timer_add(0.02, window=win)
    yield 1.0
    wm.event_timer_remove(timer)
    assert calls[0] == n, f"modal() still called after disable ({calls[0] - n} times)"


def scenario():
    A = enable()
    sc = bpy.context.scene
    for o in list(sc.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_cylinder_add(radius=5, depth=10, location=(0, 0, 5))
    cyl = bpy.context.object; cyl.name = "Cyl"
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=30, location=(0, 80, 30))
    big = bpy.context.object; big.name = "Big"
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=8, location=(40, 0, 8))
    mid = bpy.context.object; mid.name = "Mid"
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "ui.blend"))
    sc.fdm_sf.units, sc.fdm_sf.layer_height = "MM", 0.16
    sc.render.threads_mode, sc.render.threads = "FIXED", int(os.environ.get("SF_THREADS", 2))
    select(cyl)
    assert bpy.ops.fdm_sf.slice() == {"FINISHED"}

    # mid-bake: the second Blender, its temp copy of the .blend and its log
    sc.fdm_sf.bake_size, sc.fdm_sf.bake_samples = "2048", 64
    sc.fdm_sf.bake_dir = tempfile.mkdtemp(prefix="slicefield_ui_bake_")
    calls = count_calls(A.FDMSF_OT_bake_pbr)
    with bpy.context.temp_override(**view3d()):
        assert bpy.ops.fdm_sf.bake_pbr("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
    job = A.BAKE_JOB
    step("bake started")
    yield from wait(lambda: calls[0] > 2, "the bake's modal() to run")
    assert job.running() and os.path.isdir(job.tmp), job.tail
    proc, tmp, log = job.proc, job.tmp, job.log
    step("disabling mid-bake")
    disable()
    assert A.BAKE_JOB is None and A.JOB is None
    assert proc.poll() is not None, "bake subprocess left running"
    assert not os.path.exists(tmp) and log.closed, "temp copy of the .blend or its log left"
    assert not bpy.app.timers.is_registered(A._check_dirty), "timer left registered"
    yield from no_handler_left(calls)
    assert not errors, errors

    # mid-slice: the half-done object is dropped, nothing keeps stepping
    A = enable()
    select(big)
    calls = count_calls(A.FDMSF_OT_slice)
    with bpy.context.temp_override(**view3d()):
        assert bpy.ops.fdm_sf.slice("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
    yield from wait(lambda: calls[0] > 2 and A.JOB and A.JOB.work is not None,
                    "the slice's modal() to run")
    assert A.JOB.progress < 1.0
    step("disabling mid-slice")
    disable()
    assert A.JOB is None
    assert "fdm_sf" not in big and A.core.phong_modifier(big) is None, "half-done slice left"
    assert not bpy.app.timers.is_registered(A._check_dirty), "timer left registered"
    yield from no_handler_left(calls)
    assert not errors, errors

    # enabled again: a modal slice runs to the end
    step("enabling again")
    A = enable()
    select(mid)
    with bpy.context.temp_override(**view3d()):
        assert bpy.ops.fdm_sf.slice("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
    yield from wait(lambda: A.JOB is None, "the slice after re-enabling to finish")
    assert "fdm_sf" in mid and A.core.fdm_material(mid), "slice after re-enabling"
    assert not errors, errors
    print("ADDON-UI-TEST OK", flush=True)

    # quit mid-bake: check.sh checks the second Blender and the temp dir are gone
    select(cyl)
    with bpy.context.temp_override(**view3d()):
        assert bpy.ops.fdm_sf.bake_pbr("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
    job = A.BAKE_JOB
    yield from wait(lambda: job.running() and os.path.isdir(job.tmp), "the second bake")
    probe = os.environ.get("SF_QUIT_PROBE")
    if probe:
        with open(probe, "w") as f:
            f.write(f"{job.proc.pid} {job.tmp}\n")
    step("quitting mid-bake")
    bpy.ops.wm.save_mainfile()  # no unsaved-changes prompt on quit
    bpy.ops.wm.quit_blender()


def quit_mid_slice():
    """SF_UI_SCENARIO=quit_slice, a run of its own: quit while a modal slice is under way.
    check.sh checks that Blender exits with 0 and prints no Python error on the way out
    (on exit Blender calls the operator's cancel(), then the add-on's unregister())."""
    A = enable()
    for o in list(bpy.context.scene.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=30, location=(0, 0, 30))
    big = bpy.context.object; big.name = "Big"
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "quit.blend"))
    bpy.context.scene.fdm_sf.units = "MM"
    prefs.view.use_save_prompt = False  # this profile only: quit without the unsaved-changes popup
    select(big)
    calls = count_calls(A.FDMSF_OT_slice)
    with bpy.context.temp_override(**view3d()):
        assert bpy.ops.fdm_sf.slice("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
    yield from wait(lambda: calls[0] > 2 and A.JOB and A.JOB.work is not None,
                    "the slice's modal() to run")
    assert A.JOB.progress < 1.0 and not errors, errors
    step("quitting mid-slice")
    bpy.ops.wm.quit_blender()


steps = quit_mid_slice() if os.environ.get("SF_UI_SCENARIO") == "quit_slice" else scenario()


def tick():
    try:
        return next(steps)
    except StopIteration:
        return None
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(1)


bpy.app.timers.register(tick, first_interval=1.0)
