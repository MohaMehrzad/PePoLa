"""Check launcher invalidation and failure handling in a disposable checkout."""

from evidence import provenance

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent.parent
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]["version"]


def change(path: Path, data: bytes):
    old = path.stat()
    path.write_bytes(data)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert path.stat().st_mtime_ns == old.st_mtime_ns


def main():
    if not __debug__:
        raise SystemExit("Run verification with Python assertions enabled")
    with tempfile.TemporaryDirectory(prefix="pepola launcher ") as folder:
        temp = Path(folder)
        checkout = temp / "tool checkout"
        checkout.mkdir()
        for name in ("Cargo.toml", "Cargo.lock", "pepola"):
            shutil.copy2(ROOT / name, checkout / name)
        for name in ("src", "native", "stdlib"):
            shutil.copytree(ROOT / name, checkout / name)

        def invoke(*args, env=None):
            return subprocess.run(
                [checkout / "pepola", *args], cwd=temp, env=env, capture_output=True, timeout=120
            )

        def check(expected: bytes, *args, env=None):
            result = invoke(*args, env=env)
            assert result.returncode == 0 and result.stdout.strip() == expected, result

        program = temp / "first file.pep"
        source = b"fn main()->u32!{}=41\n"
        program.write_bytes(source)
        check(b"41", "run", program.name)
        binary = checkout / "target/release/pepola"
        built = binary.stat().st_mtime_ns
        change(program, source.replace(b"41", b"42"))
        check(b"42", "run", program.name)
        change(program, source.replace(b"41", b"true"))
        bad = invoke("run", program.name)
        assert bad.returncode == 1 and b"T001" in bad.stderr
        assert binary.stat().st_mtime_ns == built
        original_binary = binary.read_bytes()
        expected = f"pepola {VERSION} (K + modules)".encode()
        edited = f"pepola {VERSION} (K test)".encode()
        host = subprocess.check_output(
            ["rustc", "--print", "host-tuple"], text=True, timeout=15
        ).strip()
        redirected = dict(
            os.environ, CARGO_BUILD_TARGET=host, CARGO_TARGET_DIR=str(temp / "other target")
        )
        # Exercise the fast path from outside the checkout, including PATH lookup.
        lookup = dict(
            os.environ, PATH=str(checkout) + os.pathsep + os.environ["PATH"], CDPATH=str(checkout)
        )
        alias = temp / "alias"
        alias.symlink_to("tool checkout/pepola")
        chain = temp / "link with spaces"
        chain.symlink_to(alias)
        invocations = (
            "pepola",
            "tool checkout/pepola",
            "./tool checkout/pepola",
            "./alias",
            str(chain),
        )
        for name in invocations:
            launched = subprocess.run(
                [name, "--version"], cwd=temp, env=lookup, capture_output=True, timeout=15
            )
            assert launched.returncode == 0 and launched.stdout.strip() == expected, launched
        direct = subprocess.run(
            ["/bin/sh", "pepola", "--version"], cwd=checkout, capture_output=True, timeout=15
        )
        assert direct.returncode == 0 and direct.stdout.strip() == expected, direct
        assert binary.stat().st_mtime_ns == built

        # A stamp with the right first line alone cannot authorize a warm start.
        deny = temp / "no build"
        deny.mkdir()
        blocker = deny / "cargo"
        blocker.write_text("#!/bin/sh\nexit 73\n")
        blocker.chmod(0o755)
        guarded = dict(os.environ, PATH=str(deny) + os.pathsep + os.environ["PATH"])
        stamp = checkout / "target/.pepola-build.sha256"
        valid = stamp.read_bytes()
        variants = (valid.splitlines()[0] + b"\n", b"", valid + b"partial", valid + valid)
        for damaged in variants:
            change(stamp, damaged)
            rejected = invoke("--version", env=guarded)
            assert rejected.returncode == 73 and not rejected.stdout, rejected
        change(stamp, valid)
        check(expected, "--version", env=guarded)

        unreadable = 0
        for path, mode in ((stamp, 0o000), (binary, 0o111)):
            original_mode = path.stat().st_mode
            try:
                path.chmod(mode)
                if not os.access(path, os.R_OK):
                    fallback_result = invoke("--version", env=guarded)
                    assert fallback_result.returncode == 73 and not fallback_result.stdout, (
                        fallback_result
                    )
                    unreadable += 1
            finally:
                path.chmod(original_mode)
        # One disappearing warm-path input must trigger a lock and a fresh check.
        first = deny / "fail-once"
        first.touch()
        digest = deny / "sha256sum"
        digest.write_text(
            '#!/bin/sh\nif [ -e "$ONCE" ]; then rm "$ONCE"; exit 74; fi\nexec "$SHA" "$@"\n'
        )
        digest.chmod(0o755)
        sha = shutil.which("sha256sum")
        if not sha:
            sha = deny / "sha"
            sha.write_text('#!/bin/sh\nexec shasum -a 256 "$@"\n')
            sha.chmod(0o755)
        check(expected, "--version", env=dict(guarded, ONCE=str(first), SHA=str(sha)))
        assert not first.exists()
        digest.unlink()
        images = checkout / "target/.pepola-images"
        detached = images / ("b" * 64)
        keep = images / "uncached-1.notes"
        for path in (detached, keep):
            path.write_bytes(b"fixture")
            os.utime(path, (42, 42))
        compiler = checkout / "src/cli.rs"
        original = compiler.read_bytes()
        changed = original.replace(b" (K + modules)", b" (K test)")
        assert changed != original
        change(compiler, changed)
        check(edited, "--version", env=redirected)
        check(edited, "--version")
        assert binary.read_bytes() != original_binary
        assert not detached.exists() and keep.read_bytes() == b"fixture"
        # Replace just the published image, keeping the input stamp untouched.
        stale = temp / "earlier executable"
        stale.write_bytes(original_binary)
        stale.chmod(0o755)
        stale.replace(binary)
        check(edited, "--version")
        change(compiler, original + b'\ncompile_error!("intentional build failure");\n')
        failure = invoke("--version")
        assert (
            failure.returncode
            and not failure.stdout
            and b"intentional build failure" in failure.stderr
        )

        # A successful Cargo exit must still fail publication if the live source changed.
        helper = temp / "wrapper"
        helper.mkdir()
        cargo = helper / "cargo"
        cargo.write_text('#!/bin/sh\nset -eu\n"$CARGO_REAL" "$@"\ncp "$EDIT" "$LIVE"\n')
        cargo.chmod(0o755)
        replacement = temp / "replacement.rs"
        replacement.write_bytes(changed)
        change(compiler, original)
        before = binary.read_bytes()
        racing = dict(
            os.environ,
            PATH=str(helper) + os.pathsep + os.environ["PATH"],
            CARGO_REAL=shutil.which("cargo"),
            EDIT=str(replacement),
            LIVE=str(compiler),
        )
        stopped = invoke("--version", env=racing)
        assert (
            stopped.returncode == 5
            and not stopped.stdout
            and b"changed during build" in stopped.stderr
        ), stopped
        assert binary.read_bytes() == before and compiler.read_bytes() == changed
        check(edited, "--version")
        change(compiler, original)
        count = temp / "cold builds"
        cargo.write_text('#!/bin/sh\nset -eu\necho build >> "$COUNT"\nexec "$CARGO_REAL" "$@"\n')
        counted = dict(
            redirected, PATH=racing["PATH"], COUNT=str(count), CARGO_REAL=racing["CARGO_REAL"]
        )
        with ThreadPoolExecutor(max_workers=3) as pool:
            builds = [pool.submit(check, expected, "--version", env=counted) for _ in range(3)]
            for build in builds:
                build.result()
        assert count.read_text().splitlines() == ["build"]
        check(expected, "--version")

        # Simulate interruption between publication of the public binary and its stamp.
        interrupts = temp / "interrupted"
        interrupts.mkdir()
        move = interrupts / "mv"
        move.write_text(
            '#!/bin/sh\nset -eu\nfor arg do dest=$arg; done\n"$REAL_MV" "$@"\n'
            'if [ "$dest" = target/release/pepola ]; then exit 5; fi\n'
        )
        move.chmod(0o755)
        interrupted = dict(
            os.environ,
            PATH=str(interrupts) + os.pathsep + os.environ["PATH"],
            REAL_MV=shutil.which("mv"),
        )
        change(compiler, changed)
        stopped_mid_publish = invoke("--version", env=interrupted)
        assert stopped_mid_publish.returncode == 5 and not stopped_mid_publish.stdout, (
            stopped_mid_publish
        )
        assert binary.read_bytes() != original_binary
        change(compiler, original)
        check(expected, "--version")

        # No SHA utility on the launcher's PATH. Change the public path immediately
        # after verification. The running invocation must use its own verified image.
        fallback = temp / "fallback"
        fallback.mkdir()
        for name in (
            "cat",
            "cksum",
            "cmp",
            "cp",
            "dirname",
            "ln",
            "mkdir",
            "mktemp",
            "mv",
            "rustc",
        ):
            (fallback / name).symlink_to(shutil.which(name))
        if shutil.which("flock"):
            (fallback / "flock").symlink_to(shutil.which("flock"))
        real_cargo = fallback / "cargo"
        real_cargo.write_text('#!/bin/sh\nexport PATH="$HOST_PATH"\nexec "$REAL_CARGO" "$@"\n')
        real_cargo.chmod(0o755)
        cleanup = fallback / "rm"
        cleanup.write_text('#!/bin/sh\nset -eu\n"$REAL_RM" "$@"\nmv "$OLD_IMAGE" "$PUBLIC_IMAGE"\n')
        cleanup.chmod(0o755)
        stale.write_bytes(original_binary)
        stale.chmod(0o755)
        isolated = dict(
            os.environ,
            PATH=str(fallback),
            HOST_PATH=os.environ["PATH"],
            REAL_CARGO=shutil.which("cargo"),
            REAL_RM=shutil.which("rm"),
            OLD_IMAGE=str(stale),
            PUBLIC_IMAGE=str(binary),
        )
        change(compiler, changed)
        check(edited, "--version", env=isolated)
        assert not stale.exists() and binary.read_bytes() == original_binary
        change(compiler, original)
        check(expected, "--version")
        assert not list((checkout / "target").glob(".pepola-build.????????"))
        print(
            json.dumps(
                {
                    **provenance(binary),
                    "version": VERSION,
                    "host": host,
                    "same_mtime": True,
                    "alternate_invocations": len(invocations) + 1,
                    "unreadable_inputs": unreadable,
                    "digest_retry": True,
                    "pruned_old_image": True,
                    "concurrent_cargo_builds": 1,
                    "bad_stamps_rejected": len(variants),
                    "redirected": True,
                    "replaced_image": True,
                    "broken_source_rejected": True,
                    "changed_during_build_exit": stopped.returncode,
                    "concurrent": len(builds),
                    "interrupted_publication_exit": stopped_mid_publish.returncode,
                    "no_sha_verified_image": True,
                    "recovered": True,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
