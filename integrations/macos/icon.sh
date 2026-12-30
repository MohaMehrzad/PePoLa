#!/bin/bash
# Per-user Finder document art. No file metadata, editor preferences or login items.
set -euo pipefail
here=$(cd -P -- "$(dirname -- "$0")" && pwd)
base="$HOME/Library/Application Support/PePoLa"
bundle="$base/PePoLa Source.app"
registry=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
icon=PePoLaSource.icns

fail() { echo "$*" >&2; exit 1; }
check_copy() {
    [[ -d "$bundle" && ! -L "$bundle" && ! -L "$base" ]] || fail "Unexpected bundle path"
    [[ -z $(find "$bundle" -type l -print -quit) ]] || fail "Unexpected link inside the bundle"
    diff -qr "$bundle/Contents" "$stage/Contents" >/dev/null ||
        fail "Installed resources differ. Use the matching kit to remove them first."
}

case ${1:-} in
    build)
        [[ $# == 2 ]] || fail "Usage: icon.sh build NEW_DIRECTORY"
        src="$here/../../brand/PePoLa/Editor"
        command -v rsvg-convert >/dev/null || fail "Building the icon requires rsvg-convert"
        [[ -f "$src/pep.svg" && -f "$src/pep-small.svg" ]] || fail "Build from the source tree"
        stage=$(mktemp -d "${TMPDIR:-/tmp}/pepola-icon.XXXXXXXX")
        trap 'rm -rf -- "$stage"' EXIT
        mkdir "$stage/source.iconset"
        for points in 16 32 128 256 512; do
            asset=pep.svg
            if (( points <= 32 )); then asset=pep-small.svg; fi
            for scale in 1 2; do
                suffix=''
                if (( scale == 2 )); then suffix='@2x'; fi
                name="icon_${points}x${points}${suffix}.png"
                rsvg-convert -w "$((points * scale))" -o "$stage/source.iconset/$name" "$src/$asset"
            done
        done
        iconutil -c icns -o "$stage/$icon" "$stage/source.iconset"
        mkdir -- "$2"
        cp -X "$stage/$icon" "$2/$icon"
        ;;
    install|uninstall)
        [[ $# == 1 && -x "$registry" ]] || fail "Expected macOS and a single action"
        [[ ! -L "$base" && ! -L "$bundle" ]] || fail "Unexpected link in installation path"
        stage=$(mktemp -d "${TMPDIR:-/tmp}/pepola-type.XXXXXXXX")
        trap 'rm -rf -- "$stage"' EXIT
        plutil -lint "$here/Info.plist" >/dev/null
        mkdir -p "$stage/Contents/Resources"
        cp -X "$here/Info.plist" "$stage/Contents/"
        cp -X "$here/$icon" "$stage/Contents/Resources/"
        if [[ "$1" == install ]]; then
            if [[ ! -e "$bundle" ]]; then
                mkdir -p "$base"
                mkdir "$bundle"
                cp -R "$stage/Contents" "$bundle/"
            fi
            check_copy
            # Launch Services indexes APPL containers, even for icon-only declarations.
            "$registry" -f -v "$bundle"
        elif [[ -e "$bundle" ]]; then
            check_copy
            "$registry" -u -v "$bundle"
            rm "$bundle/Contents/Info.plist" "$bundle/Contents/Resources/$icon"
            rmdir "$bundle/Contents/Resources" "$bundle/Contents" "$bundle"
        fi
        ;;
    check)
        shift
        [[ $# -le 1 ]] || fail "Usage: icon.sh check [EXISTING.pep]"
        exec /usr/bin/swift "$here/check.swift" "$here/$icon" "${1:-$here/../../examples/core.pep}"
        ;;
    *) fail "Usage: icon.sh install | uninstall | check [EXISTING.pep] | build NEW_DIRECTORY" ;;
esac
