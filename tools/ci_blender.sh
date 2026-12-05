#!/usr/bin/env bash
# CI: the latest patch release of a Blender series (used by .github/actions/blender).
#   tools/ci_blender.sh resolve SERIES               print the release file, e.g. blender-4.2.14-linux-x64.tar.xz
#   tools/ci_blender.sh install SERIES DIR [FILE]    unpack FILE to DIR unless DIR holds it already;
#                                                    without FILE keep the (cached) Blender in DIR
set -euo pipefail
url=https://download.blender.org/release
# download.blender.org refuses CI runners now and then (HTTP 403): retry with backoff
fetch() { curl -sSfL --retry 8 --retry-all-errors --retry-max-time 300 "$@"; }

case $1 in
resolve)
    series=$2
    file=$(fetch "$url/Blender$series/" \
        | grep -oE "blender-${series//./\\.}\.[0-9]+-linux-x64\.tar\.xz" | sort -uV | tail -1)
    test -n "$file"
    echo "$file"
    ;;
install)
    series=$2 dir=$3 file=${4:-}
    if [ -n "$file" ] && [ "$(cat "$dir/.release" 2>/dev/null)" != "$file" ]; then
        rm -rf "$dir"
        mkdir -p "$dir"
        # to a file, not piped: a retry after a partial transfer would corrupt the tar stream
        fetch -o "$RUNNER_TEMP/$file" "$url/Blender$series/$file"
        tar xJf "$RUNNER_TEMP/$file" -C "$dir" --strip-components=1
        rm "$RUNNER_TEMP/$file"
        echo "$file" > "$dir/.release"
    fi
    test -x "$dir/blender" || {
        echo "download.blender.org refused the listing and no Blender $series is cached"; exit 1; }
    "$dir/blender" --version | head -1
    ;;
*)
    echo "usage: $0 resolve SERIES | install SERIES DIR [FILE]" >&2; exit 2
    ;;
esac
