#!/usr/bin/env bash
# CI: download the latest patch release of a Blender series to DIR (cached by the workflow).
#   tools/ci_blender.sh SERIES DIR      e.g. tools/ci_blender.sh 4.2 ~/blender-4.2
set -euo pipefail
series=$1 dir=$2
if [ ! -x "$dir/blender" ]; then
    file=$(curl -sSf "https://download.blender.org/release/Blender${series}/" \
        | grep -oE "blender-${series//./\\.}\.[0-9]+-linux-x64\.tar\.xz" | sort -uV | tail -1)
    test -n "$file"
    mkdir -p "$dir"
    curl -sSfL "https://download.blender.org/release/Blender${series}/$file" | tar xJ -C "$dir" --strip-components=1
fi
"$dir/blender" --version | head -1
