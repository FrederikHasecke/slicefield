#!/usr/bin/env bash
# Local checks with a resource cap, so several sessions can work at once.
#
#   tools/check.sh [core|fast|addon]    default: fast
#   tools/check.sh run CMD...           any other heavy job (a render, ...) under the same cap
#
#   core   pytest, field maths without Blender (1 thread)
#   fast   core + the same maths inside Blender (`--check`)
#   addon  fast + manifest validation + test_addon.py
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

capped() { flock "$LOCK" nice -n 19 ionice -c3 "$@"; }
blender_capped() { capped blender -b --threads "$THREADS" "$@"; }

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

case "${1:-fast}" in
    core) core ;;
    fast) fast ;;
    addon) addon ;;
    run)
        shift
        # Blender takes --threads for everything it does, not only the render
        if [ "$(basename "${1:-}")" = blender ]; then set -- "$1" --threads "$THREADS" "${@:2}"; fi
        capped "$@" ;;
    *) sed -n '2,12p' "$0"; exit 2 ;;
esac
