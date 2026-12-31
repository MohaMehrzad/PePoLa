#!/bin/sh
# Local macOS kit verification. No network or build tools required.
set -eu
CDPATH='' cd -P -- "$(dirname -- "$0")"
test "$(uname -s)" = Darwin
test "$(uname -m)" = arm64
test "$(sysctl -n sysctl.proc_translated)" = 0
kit_files() {
    printf '%s\n' LICENSE START.md pepola verify.sh verify.ps1 checks/decoder checks/frames.bin \
        brand/PePoLa/Logo/PePoLa.svg brand/PePoLa/Logo/PePoLa-reversed.svg \
        brand/PePoLa/Editor/pep.svg brand/PePoLa/Editor/pep-small.svg \
        integrations/editor/pepola-file-icons.vsix integrations/macos/Info.plist \
        integrations/macos/icon.sh integrations/macos/check.swift integrations/macos/PePoLaSource.icns \
        checks/scopes checks/scopes.pep checks/boundaries.pep checks/suites.jsonl examples/scene/main.pep examples/scene/motion.pep
    for program in buffer core counter frame message previous real scene ticks transfer; do
        printf 'bin/%s\n' "$program"
        if [ "$program" != scene ]; then printf 'examples/%s.pep\n' "$program"; fi
    done
}
required=$(kit_files | LC_ALL=C sort)
listed=$(LC_ALL=C awk '
    length($1) != 64 || $1 !~ /^[0-9a-f]+$/ || $0 != $1 "  " $2 { exit 1 }
    { print $2 }
' SHA256SUMS) || { echo "Invalid kit manifest" >&2; exit 1; }
if [ "$listed" != "$required" ]; then
    echo "Kit manifest must list every expected file exactly once in order" >&2
    exit 1
fi
shasum -a 256 -c SHA256SUMS
./pepola --version
test "$(wc -l < checks/suites.jsonl)" -eq 10
suite_index=0
field() { printf '%s\n' "$1" | /usr/bin/plutil -extract "$2" raw -expect "$3" -o - -; }
suite() {
    suite_index=$((suite_index + 1))
    expected_suite=$(sed -n "${suite_index}p" checks/suites.jsonl)
    # The sentinel keeps command substitution from stripping trailing LFs.
    actual_suite=$(./pepola test "$1" --json && printf '#')
    if [ "$actual_suite" != "$expected_suite
#" ]; then
        echo "Unexpected test inventory or result for $1" >&2
        exit 1
    fi
    result=$expected_suite
    test "$(field "$result" ok bool)" = true
    test "$(field "$result" complete bool)" = true
    test "$(field "$result" failed integer)" = 0
    total=$(field "$result" tests array)
}
count=0
for src in core ticks transfer counter buffer message real scene; do
    if [ "$src" = scene ]; then suite examples/scene; else suite "examples/$src.pep"; fi
    count=$((count + total))
done
test "$count" = 31
suite checks/scopes.pep
test "$total" = 3
scopes_id=$(field "$result" source_id string)
scope=$(./checks/scopes 3 1 --json)
test "$(field "$scope" source_id string)" = "$scopes_id"
test "$(field "$scope" ok bool)" = true
test "$(field "$scope" value string)" = 'snapshot(list(1,2),list(1,42),"edited")'
test "$(field "$scope" steps integer)" = 82
suite checks/boundaries.pep
test "$total" = 3
compare() {
    program=$1
    expected=$2
    shift 2
    src=examples/$program.pep
    if [ "$program" = scene ]; then src=examples/scene; fi
    actual=$("./bin/$program" --json "$@")
    reference=$(./pepola run "$src" --json "$@")
    test "$actual" = "$reference"
    test "$(field "$actual" ok bool)" = true
    test "$(field "$actual" value string)" = "$expected"
    if [ "$program" = scene ]; then test "$(field "$actual" steps integer)" = 245; fi
}
compare core 42
compare frame 0 '[2,255,2,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]' 4
compare scene 'vec3(5.0,2.0,1.0)' 4 0.5
compare buffer 42 1 38
compare message 'greeting("Hi, 世界",10,6)' '"世界"'
compare previous 'some(41)' 42
compare ticks 42 5 2 8 100
compare transfer 'ok(7)' 12 10 5
compare counter 'i32(42)' 'i32(42)' 'i32(-1)'
compare real 1.00195312 1.001953125
frames=$(cd checks && ./decoder)
test "$(field "$frames" cpu string)" = Apple-arm64
test "$(field "$frames" rows integer)" = 11276
test "$(field "$frames" one_short integer)" = 11276
test "$(field "$frames" repeat array)" = 3
test "$(field "$frames" repeat.0 integer)" = 20000
test "$(field "$frames" repeat.1 integer)" = 10000
test "$(field "$frames" repeat.2 integer)" = 30000
printf 'Verified the Apple silicon kit on %s\n' "$(sysctl -n machdep.cpu.brand_string)"
printf '31 example tests, 3 scope tests, 3 boundary tests and all 10 native programs passed.\n'
