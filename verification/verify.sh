#!/bin/sh
# Local macOS or Linux kit verification. No network required; --build (Linux) needs a C compiler.
set -eu
CDPATH='' cd -P -- "$(dirname -- "$0")"
OS=$(uname -s)
ARCH=$(uname -m)
BUILD=0
for arg in "$@"; do
    case "$arg" in
        --build) BUILD=1 ;;
        *) echo "Unsupported option: $arg" >&2; exit 2 ;;
    esac
done

case "$OS" in
    Darwin)
        if [ "$BUILD" = 1 ]; then
            echo "On macOS, run pwsh -NoProfile -File ./verify.ps1 -Build instead of ./verify.sh --build" >&2
            exit 2
        fi
        test "$ARCH" = arm64
        test "$(sysctl -n sysctl.proc_translated)" = 0
        CPU_TAG=Apple-arm64
        ;;
    Linux)
        case "$ARCH" in
            aarch64|arm64) CPU_TAG=Linux-arm64; TARGET_NAME=linux-arm64 ;;
            x86_64) CPU_TAG=Linux-x86_64; TARGET_NAME=linux-x86_64 ;;
            *) echo "Unsupported Linux architecture: $ARCH" >&2; exit 1 ;;
        esac
        ;;
    *)
        echo "Unsupported operating system: $OS" >&2
        exit 1
        ;;
esac

kit_files() {
    if [ "$OS" = Darwin ]; then
        printf '%s\n' LICENSE START.md pepola verify.sh verify.ps1 checks/decoder checks/frames.bin \
            brand/PePoLa/Logo/PePoLa.svg brand/PePoLa/Logo/PePoLa-reversed.svg \
            brand/PePoLa/Editor/pep.svg brand/PePoLa/Editor/pep-small.svg \
            integrations/editor/pepola-file-icons.vsix integrations/macos/Info.plist \
            integrations/macos/icon.sh integrations/macos/check.swift integrations/macos/PePoLaSource.icns \
            checks/scopes checks/scopes.pep checks/boundaries.pep checks/suites.jsonl examples/scene/main.pep examples/scene/motion.pep
    else
        printf '%s\n' LICENSE START.md pepola verify.sh checks/decoder checks/frames.bin \
            brand/PePoLa/Logo/PePoLa.svg brand/PePoLa/Logo/PePoLa-reversed.svg \
            brand/PePoLa/Editor/pep.svg brand/PePoLa/Editor/pep-small.svg \
            integrations/editor/pepola-file-icons.vsix \
            checks/scopes checks/scopes.pep checks/boundaries.pep checks/suites.jsonl examples/scene/main.pep examples/scene/motion.pep
    fi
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
if [ "$OS" = Darwin ]; then
    shasum -a 256 -c SHA256SUMS
else
    extra=$(find . -type f ! -name SHA256SUMS ! -name .DS_Store | sed 's|^\./||' | LC_ALL=C sort)
    if [ "$extra" != "$required" ]; then
        echo "Unexpected extra or missing files in kit directory" >&2
        exit 1
    fi
    LC_ALL=C sha256sum -c SHA256SUMS
fi
./pepola --version
test "$(wc -l < checks/suites.jsonl)" -eq 10
suite_index=0
if [ "$OS" = Darwin ]; then
    field() { printf '%s\n' "$1" | /usr/bin/plutil -extract "$2" raw -expect "$3" -o - -; }
else
    field() {
        python3 -B -c '
import json, sys
obj = json.loads(sys.argv[1])
for part in sys.argv[2].split("."):
    obj = obj[int(part)] if isinstance(obj, list) else obj[part]
kind = sys.argv[3]
if kind == "bool":
    assert type(obj) is bool
    print("true" if obj else "false")
elif kind == "integer":
    assert type(obj) is int
    print(obj)
elif kind == "string":
    assert type(obj) is str
    print(obj)
elif kind == "array":
    assert type(obj) is list
    print(len(obj))
else:
    raise SystemExit(1)
' "$1" "$2" "$3"
    }
fi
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
test "$(field "$frames" cpu string)" = "$CPU_TAG"
test "$(field "$frames" rows integer)" = 11276
test "$(field "$frames" one_short integer)" = 11276
test "$(field "$frames" repeat array)" = 3
test "$(field "$frames" repeat.0 integer)" = 20000
test "$(field "$frames" repeat.1 integer)" = 10000
test "$(field "$frames" repeat.2 integer)" = 30000

if [ "$OS" = Darwin ]; then
    printf 'Verified the Apple silicon kit on %s\n' "$(sysctl -n machdep.cpu.brand_string)"
    printf '31 example tests, 3 scope tests, 3 boundary tests and all 10 native programs passed.\n'
else
    if [ "$BUILD" = 1 ]; then
        python3 -B - "$TARGET_NAME" "$frames" <<'PY'
import hashlib, json, os, platform, subprocess, sys, tempfile
from pathlib import Path

target = sys.argv[1]
frames = json.loads(sys.argv[2])
kit = Path.cwd()
tool = kit / "pepola"
ver_line = subprocess.check_output([str(tool), "--version"], text=True).strip()
version = ver_line.split()[1]
driver = subprocess.check_output(["cc", "--version"], text=True).splitlines()[0].strip()
scene_out = json.loads(subprocess.check_output([str(kit / "bin/scene"), "--json", "4", "0.5"], text=True))

entries = [
    ("core", "examples/core.pep", "main", []),
    ("scene", "examples/scene", "main", ["4", "0.5"]),
    ("packet", "checks/boundaries.pep", "main", ["255", "[2,3,4]", "some(u8(9))", "unit", "i32(-1)", "4294967295", "-0.0"]),
    ("blend", "checks/boundaries.pep", "blend", ["-2.0e38", "2.0e38", "0.5"]),
    ("magnitude", "checks/boundaries.pep", "magnitude", ["vec3(1.0e20,0.0,0.0)"]),
    ("norm", "checks/boundaries.pep", "norm", ["vec3(2.7e-23,0.0,0.0)"]),
    ("snapshot", "checks/boundaries.pep", "snapshot", []),
    ("tie", "examples/real.pep", "main", ["1.001953125"]),
]

builds = []
invalid_rejected = 0
extra_values = 0
explicit_target_checked = False
with tempfile.TemporaryDirectory(prefix="pepola kit build ") as td:
    work = Path(td)
    spaced = work / "dir with spaces"
    spaced.mkdir()
    for bad in (str(spaced) + "/.", str(spaced) + "\\."):
        p = subprocess.run([str(tool), "build", "examples/core.pep", "-o", bad, "--json"], capture_output=True)
        assert p.returncode == 2 and not p.stderr and json.loads(p.stdout)["code"] == "usage"
        invalid_rejected += 1
    for name, src, entry, args in entries:
        ref_cmd = [str(tool), "run", src, "--entry", entry, "--json"]
        if args:
            ref_cmd += ["--", *args]
        ref_proc = subprocess.run(ref_cmd, capture_output=True, check=True)
        assert not ref_proc.stderr and ref_proc.stdout.endswith(b"\n") and b"\r" not in ref_proc.stdout
        ref_raw = ref_proc.stdout
        ref = json.loads(ref_raw)
        for opt in (0, 2):
            out = spaced / f"{name} program {opt}"
            cmd = [str(tool), "build", src, "--entry", entry, "--opt", str(opt), "-o", str(out), "--json"]
            b_proc = subprocess.run(cmd, capture_output=True, check=True)
            assert not b_proc.stderr and b_proc.stdout.endswith(b"\n") and b"\r" not in b_proc.stdout
            b = json.loads(b_proc.stdout)
            assert b["ok"] and b["target"] == "host"
            run_cmd = [str(out), "--json"] + (["--", *args] if args else [])
            got_proc = subprocess.run(run_cmd, capture_output=True, check=True)
            assert not got_proc.stderr and got_proc.stdout.endswith(b"\n") and b"\r" not in got_proc.stdout
            got_raw = got_proc.stdout
            got = json.loads(got_raw)
            assert got_raw == ref_raw and got == ref and got["source_id"] == b["source_id"], (name, opt, ref, got)
            bad_flag = subprocess.run([str(out), "--invalid"], capture_output=True)
            assert bad_flag.returncode == 2 and not bad_flag.stdout
            assert bad_flag.stderr.endswith(b"\n") and b"\r" not in bad_flag.stderr
            if name == "blend":
                ep = json.loads(subprocess.check_output([str(out), "--json", "33554432.0", "1.0", "1.0"], text=True))
                assert ep["value"] == "1.0"
                extra_values += 1
            elif name == "norm":
                for axis in ("1.0e-45", "1.0e-23", "4.5e-23", "41.0", "1.0e20", "3.4028235e38"):
                    chk = json.loads(subprocess.check_output([str(out), "--json", f"vec3({axis},0.0,0.0)"], text=True))
                    assert chk["value"] == ref["value"]
                    extra_values += 1
            elif name == "magnitude":
                ov = subprocess.run([str(out), "--json", "vec3(3.4028235e38,1.0e35,0.0)"], capture_output=True, text=True)
                assert ov.returncode == 3 and not ov.stderr and json.loads(ov.stdout)["code"] == "trap.nonfinite" and json.loads(ov.stdout)["steps"] == 9
                extra_values += 1
                for vec, ans in (
                    ("vec3(2.72225918e38,2.04169367e38,0.0)", "3.40282347e38"),
                    ("vec3(12000003.0,16000004.0,0.0)", "2.0000004e7"),
                    ("vec3(12000003.0,16000004.0,1.0e-45)", "2.0000006e7"),
                ):
                    ob = json.loads(subprocess.check_output([str(out), "--json", vec], text=True))
                    assert ob["value"] == ans and ob["steps"] == 9
                    extra_values += 1
            elif name == "tie":
                z = json.loads(subprocess.check_output([str(out), "--json", "--", "-0.0"], text=True))
                assert z["value"] == "0.0"
                extra_values += 1
            builds.append({
                "program": name,
                "optimization": opt,
                "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
                "source_id": got["source_id"],
                "value": got["value"],
                "steps": got["steps"],
            })
    # Also verify explicit --target matches host build semantics.
    exp_out = spaced / f"scene-explicit-{target}"
    exp_b = json.loads(subprocess.check_output(
        [str(tool), "build", "examples/scene", "--target", target, "--opt", "2", "-o", str(exp_out), "--json"],
        text=True,
    ))
    assert exp_b["ok"] and exp_b["target"] == target
    exp_run = subprocess.run([str(exp_out), "--json", "--", "4", "0.5"], capture_output=True, check=True)
    assert not exp_run.stderr and json.loads(exp_run.stdout) == scene_out and json.loads(exp_run.stdout)["source_id"] == exp_b["source_id"]
    explicit_target_checked = True

report = {
    "tool_version": version,
    "target": target,
    "processor": f"Linux {platform.machine()}",
    "os": f"Linux {platform.release()}",
    "compiler_sha256": hashlib.sha256(tool.read_bytes()).hexdigest(),
    "suite_sha256": hashlib.sha256((kit / "checks/suites.jsonl").read_bytes()).hexdigest(),
    "tests": 31,
    "scopeTests": 3,
    "boundaryTests": 3,
    "binaries": 10,
    "scene": scene_out,
    "frames": frames,
    "local_build": {
        "driver": driver,
        "invalidPathsRejected": invalid_rejected,
        "extraValues": extra_values,
        "byteComparisons": len(builds),
        "explicitTargetChecked": explicit_target_checked,
        "spacedPath": True,
        "lfStdoutAndStderr": True,
        "cleaned": True,
        "builds": builds,
    },
}
print(json.dumps(report, indent=2))
PY
    else
        printf 'Verified the %s kit on Linux %s (%s)\n' "$TARGET_NAME" "$ARCH" "$(uname -r)"
        printf '31 example tests, 3 scope tests, 3 boundary tests and all 10 native programs passed.\n'
    fi
fi
