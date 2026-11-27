#!/usr/bin/env bash
# Local checks with a resource cap, so several sessions can work at once.
#
#   tools/check.sh [core|fast|addon|render|ui]    default: fast
#   tools/check.sh run CMD...           any other heavy job (a render, ...) under the same cap
#
#   core   pytest, field maths without Blender (1 thread)
#   fast   core + the same maths inside Blender (`--check`)
#   addon  fast + manifest validation + test_addon.py
#   render [ARGS...]  render regression check (tests/render/check_renders.py), Cycles on
#          the CPU and EEVEE on Mesa's software OpenGL, so it never touches the GPU
#   ui     test_addon_ui.py: disable mid-slice/mid-bake, quit mid-bake and mid-slice, in a
#          Blender with a window (opens two, one after the other)
#
# Every Blender job runs niced, on SF_THREADS threads (default 2) and under one
# machine-wide lock, so at most one slicefield Blender job runs at a time however
# many sessions ask. CI runs the full matrix; do not repeat it locally.
set -euo pipefail
cd "$(dirname "$0")/.."

THREADS=${SF_THREADS:-2}
LOCK=${SF_LOCK:-${XDG_RUNTIME_DIR:-/tmp}/slicefield-heavy.lock}
PYTHON=${SF_PYTHON:-python3}
export SF_THREADS=$THREADS OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1

# Blender finds this checkout's package and the vendored shapely (cp313, `tools/wheels.py vendor`)
# through PYTHONPATH (Blender reads it only with --python-use-system-env); the add-on sets no paths.
DEVPATH="$PWD:$PWD/.vendor${PYTHONPATH:+:$PYTHONPATH}"

capped() { flock "$LOCK" env PYTHONPATH="$DEVPATH" nice -n 19 ionice -c3 "$@"; }
blender_capped() { capped blender -b --python-use-system-env --threads "$THREADS" "$@"; }

core() { nice -n 19 "$PYTHON" -m pytest -q -p no:cacheprovider; }
fast() {
    core
    blender_capped --factory-startup --python-exit-code 1 --python tools/slicefield.py -- --check
}
addon() {
    fast
    capped blender --command extension validate fdm_slicefield
    blender_capped --factory-startup --python-exit-code 1 --python test_addon.py
}

render() {
    # llvmpipe: EEVEE without a display or GPU, the same renderer CI uses
    env -u DISPLAY -u WAYLAND_DISPLAY LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe \
        LP_NUM_THREADS="$THREADS" __EGL_VENDOR_LIBRARY_FILENAMES="${SF_EGL_VENDOR:-/usr/share/glvnd/egl_vendor.d/50_mesa.json}" \
        PYTHONPATH="$DEVPATH" flock "$LOCK" nice -n 19 ionice -c3 blender -b --python-use-system-env --threads "$THREADS" --factory-startup \
        --python-exit-code 1 --python tests/render/check_renders.py -- "$@"
}

ui() {
    # Modal operators and event timers need a window: this one opens on the desktop for
    # about a minute, drawn by Mesa's software OpenGL so it never touches the GPU.
    local probe pid tmp home
    probe=$(mktemp)
    # installed as Install from Disk does, in a user folder of its own (no user prefs read);
    # its own TMPDIR too, so quitting does not overwrite the user's /tmp/quit.blend
    home=$(mktemp -d)
    mkdir -p "$home/extensions/user_default" "$home/tmp"
    ln -s "$PWD/fdm_slicefield" "$home/extensions/user_default/fdm_slicefield"
    ui_blender() {  # ENV=VALUE... for test_addon_ui.py
        env BLENDER_USER_RESOURCES="$home" TMPDIR="$home/tmp" LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe LP_NUM_THREADS="$THREADS" \
            __EGL_VENDOR_LIBRARY_FILENAMES="${SF_EGL_VENDOR:-/usr/share/glvnd/egl_vendor.d/50_mesa.json}" \
            "$@" PYTHONPATH="$DEVPATH" flock "$LOCK" nice -n 19 ionice -c3 \
            blender --python-use-system-env --threads "$THREADS" --factory-startup --gpu-backend opengl \
            --python-exit-code 1 --python test_addon_ui.py
    }
    ui_blender SF_QUIT_PROBE="$probe" || { rm -rf "$home" "$probe"; exit 1; }
    read -r pid tmp < "$probe" || { echo "the UI test ended before its quit step"; rm -rf "$home" "$probe"; exit 1; }
    rm -f "$probe"
    if ps -p "$pid" -o args= | grep -q bake.blend; then echo "quit mid-bake left the bake running"; exit 1; fi
    if [ -e "$tmp" ]; then echo "quit mid-bake left $tmp"; rm -rf "$home"; exit 1; fi
    echo "UI-QUIT OK"
    # quit mid-slice, in a Blender of its own: a clean exit, no Python error on the way out
    local out rc=0
    out=$(ui_blender SF_UI_SCENARIO=quit_slice 2>&1) || rc=$?
    echo "$out"
    rm -rf "$home"  # rm does not follow the link into the checkout
    if [ "$rc" != 0 ]; then echo "quit mid-slice: Blender exited with $rc"; exit 1; fi
    if ! grep -q "UI-TEST quitting mid-slice" <<< "$out"; then echo "the quit mid-slice run ended before its quit step"; exit 1; fi
    if grep -qE "Traceback|Exception ignored|Error in atexit" <<< "$out"; then echo "quit mid-slice printed a Python error"; exit 1; fi
    echo "UI-QUIT-SLICE OK"
}

case "${1:-fast}" in
    core) core ;;
    fast) fast ;;
    addon) addon ;;
    render) shift; render "$@" ;;
    ui) ui ;;
    run)
        shift
        # Blender takes --threads for everything it does, not only the render
        if [ "$(basename "${1:-}")" = blender ]; then set -- "$1" --python-use-system-env --threads "$THREADS" "${@:2}"; fi
        capped "$@" ;;
    *) sed -n '2,16p' "$0"; exit 2 ;;
esac
