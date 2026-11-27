#!/usr/bin/env bash
# Local checks with a resource cap, so several sessions can work at once.
#
#   tools/check.sh [core|fast|addon|render]    default: fast
#   tools/check.sh run CMD...           any other heavy job (a render, ...) under the same cap
#
#   core   pytest, field maths without Blender (1 thread)
#   fast   core + the same maths inside Blender (`--check`)
#   addon  fast + manifest validation + test_addon.py
#   render [ARGS...]  render regression check (tests/render/check_renders.py), Cycles on
#          the CPU and EEVEE on Mesa's software OpenGL, so it never touches the GPU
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

case "${1:-fast}" in
    core) core ;;
    fast) fast ;;
    addon) addon ;;
    render) shift; render "$@" ;;
    run)
        shift
        # Blender takes --threads for everything it does, not only the render
        if [ "$(basename "${1:-}")" = blender ]; then set -- "$1" --python-use-system-env --threads "$THREADS" "${@:2}"; fi
        capped "$@" ;;
    *) sed -n '2,14p' "$0"; exit 2 ;;
esac
