"""Make local archives from reviewed source or the exact chips.py --keep outputs."""

import argparse
import os
from pathlib import Path
import shutil
import tempfile
import zipfile

from evidence import CURRENT, VERSION, strict_json
from chips import (
    ARM,
    EXAMPLES,
    HERE,
    INTEL,
    LINUX_ARM64,
    LINUX_TARGETS,
    LINUX_X64,
    ROOT,
    TOOL,
    image,
    require,
    run,
    sha,
)

MANIFEST = HERE / "results" / "inputs.sha256"
LOGOS = ("brand/PePoLa/Logo/PePoLa.svg", "brand/PePoLa/Logo/PePoLa-reversed.svg")
FILE_ICONS = ("brand/PePoLa/Editor/pep.svg", "brand/PePoLa/Editor/pep-small.svg")
DISTRIBUTION_FILES = ("LICENSE", *LOGOS)
KIT_FILES = DISTRIBUTION_FILES + FILE_ICONS
EDITOR_ICON = "integrations/editor/pepola-file-icons.vsix"
MAC_ICONS = (
    "integrations/macos/icon.sh",
    "integrations/macos/check.swift",
    "integrations/macos/Info.plist",
    "integrations/macos/PePoLaSource.icns",
)
WINDOWS_ICONS = ("integrations/windows/file_icon.py", "integrations/windows/pep.ico")
KIT_RESOURCES = {
    ARM: (*KIT_FILES, EDITOR_ICON, *MAC_ICONS),
    LINUX_ARM64: (*KIT_FILES, EDITOR_ICON),
    LINUX_X64: (*KIT_FILES, EDITOR_ICON),
    INTEL: (*KIT_FILES, EDITOR_ICON, *WINDOWS_ICONS),
}
HEADER = f"""<picture>
  <source media="(prefers-color-scheme: dark)" srcset="{LOGOS[1]}">
  <img src="{LOGOS[0]}" width="216" alt="PePoLa">
</picture>"""
TOP = (
    ".gitignore",
    ".gitattributes",
    ".github/workflows/check.yml",
    ".github/workflows/parity.yml",
    ".github/ISSUE_TEMPLATE/agent-task.md",
    ".github/ISSUE_TEMPLATE/bug.yml",
    ".github/ISSUE_TEMPLATE/proposal.yml",
    ".github/PULL_REQUEST_TEMPLATE.md",
    "verification/results/studies/routes.json",
    "verification/results/studies/expressions.json",
    "verification/results/studies/replies.json",
    "verification/results/studies/decisions.json",
    "verification/results/studies/order-guide.json",
    "verification/kit-suites.jsonl",
    "AGENTS.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "Cargo.toml",
    "Cargo.lock",
    "pepola",
    "README.md",
    "HARDENING.md",
    "IMPLEMENTATION.md",
    "LANGUAGE.md",
    "ROADMAP.md",
    "RESEARCH.md",
    "PePoLa-card.txt",
    "PePoLa-index.txt",
    "PePoLa-observations.txt",
    "PePoLa.html",
    "index.html",
    *KIT_FILES,
    "brand/PePoLa/Mark/PePoLa.svg",
    "brand/PePoLa/App/PePoLa.png",
    "brand/PePoLa/App/Sizes/PePoLa-128.png",
    "brand/PePoLa/Native/PePoLa.icns",
    "brand/PePoLa/Editor/pep-16.png",
    "brand/PePoLa/Social/PePoLa-card.png",
    "integrations/README.md",
    *MAC_ICONS,
    "integrations/editor/package.json",
    "integrations/editor/build.py",
    "integrations/editor/README.md",
    EDITOR_ICON,
    *WINDOWS_ICONS,
)
GLOBS = (
    "web/*.html",
    "web/*.css",
    "web/*.js",
    "web/*.mjs",
    "web/wasi-notices.txt",
    "web/*.py",
    "web/*.md",
    "brand/PePoLa/Web/*.svg",
    "brand/PePoLa/Web/*.png",
    "brand/PePoLa/Web/*.ico",
    "brand/PePoLa/Web/*.webmanifest",
    "src/*.rs",
    "native/*.c",
    "native/*.h",
    "tests/*.rs",
    "tests/*.c",
    "docs/*.md",
    "stdlib/*.pep",
    "verification/*.py",
    "verification/*.pep",
    "verification/*.ps1",
    "verification/*.swift",
    "verification/*.c",
    "verification/*.sh",
    "verification/windows-cc",
    "verification/README.md",
    "verification/embedded/*.c",
    "verification/embedded/*.ld",
    "verification/results/*.json",
    "verification/results/*.jsonl",
    f"verification/results/v{VERSION}/*.json",
)


def copy_resources(stage, names):
    """Copy the project license, approved artwork and setup files for this target."""
    for name in names:
        source = ROOT / name
        require(
            source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(ROOT),
            name,
        )
        destination = stage / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        destination.chmod(0o644)


def catalog(base, names):
    lines = []
    for name in sorted(names):
        path = base / name
        require(
            path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(base.resolve()),
            f"expected a regular package member {name}",
        )
        lines.append(f"{sha(path.read_bytes())}  {name}\n")
    return "".join(lines).encode("ascii")


def write_zip(base, names, destination, *, frozen=None):
    """Stable ordering, modes and timestamps. Publish only at an unused destination."""
    require(len(names) == len(set(names)), "duplicate package member")
    if frozen is None:
        frozen = catalog(base, names)
    digests = {line[66:]: line[:64] for line in frozen.decode("ascii").splitlines()}
    require(
        set(names) == digests.keys() and catalog(base, names) == frozen,
        "staged contents changed before archive creation",
    )
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        temp = Path(tmp) / "archive.zip"
        with zipfile.ZipFile(temp, mode="x") as z:
            for name in sorted(names):
                path = base / name
                require(not path.is_symlink() and path.is_file(), name)
                info = zipfile.ZipInfo(
                    f"{destination.stem}/{name}", date_time=(1980, 1, 1, 0, 0, 0)
                )
                info.create_system = 3
                info.external_attr = (0o100755 if path.stat().st_mode & 0o111 else 0o100644) << 16
                data = path.read_bytes()
                require(sha(data) == digests[name], f"changed package member {name}")
                z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(temp) as z:
            require(len(z.infolist()) == len(names) and z.testzip() is None, "archive verification")
            for name in names:
                data = z.read(f"{destination.stem}/{name}")
                require(sha(data) == digests[name] and data == (base / name).read_bytes(), name)
        require(catalog(base, names) == frozen, "contents changed during packaging")
        if base == ROOT:
            require(
                source_names() | {MANIFEST.relative_to(ROOT).as_posix()} == set(names),
                "source inventory changed while packaging",
            )
        os.link(temp, destination)
    print(f"{sha(destination.read_bytes())}  {destination.name}")


def source_names():
    names = set(TOP)
    for pattern in GLOBS:
        names.update(f.relative_to(ROOT).as_posix() for f in ROOT.glob(pattern))
    names.update(f"examples/{name}.pep" for name in EXAMPLES)
    return names


def sources(directory, refresh):
    names = set(source_names())
    contents = catalog(ROOT, names)
    if refresh:
        require(not MANIFEST.is_symlink(), "unexpected manifest link")
        MANIFEST.write_bytes(contents)
    require(contents == MANIFEST.read_bytes(), "source manifest is stale")
    stamp = MANIFEST.relative_to(ROOT).as_posix()
    names.add(stamp)
    frozen = b"".join(
        sorted(
            [*contents.splitlines(keepends=True), f"{sha(contents)}  {stamp}\n".encode()],
            key=lambda line: line[66:],
        )
    )
    write_zip(ROOT, names, directory / f"PePoLa-{VERSION}-source.zip", frozen=frozen)


def quickstart(target, executed, *, hosted=False):
    windows = target == INTEL
    linux = target in LINUX_TARGETS
    tool = r".\pepola.exe" if windows else "./pepola"
    demo = r".\bin\scene.exe" if windows else "./bin/scene"
    verifier = (
        r".\verify.ps1 -Hosted"
        if windows and hosted
        else r".\verify.ps1"
        if windows
        else "./verify.sh"
    )
    shell = "PowerShell" if windows else "a POSIX shell" if linux else "Terminal"
    language = "powershell" if windows else "sh"
    state = (
        "The hosted Windows x64 verification suite ran on this target."
        if executed and hosted
        else "The verification suite ran on this target."
        if executed
        else "This build was cross-compiled. Execution on the target machine is still unverified."
    )
    build = (
        "Zig 0.15.2 on PATH or selected by ZIG"
        if windows
        else "GCC or Clang with libc and libm development headers"
        if linux
        else "Apple Clang and a linker"
    )
    built = "my-scene.exe" if windows else "my-scene"
    local_check = (
        r".\verify.ps1 -Hosted -Build"
        if windows and hosted
        else r".\verify.ps1 -Build"
        if windows
        else "./verify.sh --build"
        if linux
        else "pwsh -NoProfile -File ./verify.ps1 -Build"
    )
    verify_prereq = (
        " On Linux, `./verify.sh` requires Python 3 (`python3`) and `sha256sum`."
        if linux
        else ""
    )
    local_check_note = (
        "This optional check needs Python 3, a supported C compiler and a writable temporary directory."
        if linux
        else "This optional check needs PowerShell and a writable temporary directory."
    )
    icon_help = (
        "For Windows Explorer, keep the kit in a stable folder and use Python 3. "
        "Run `py -3 integrations/windows/file_icon.py status` and then "
        "`py -3 integrations/windows/file_icon.py install`. Before moving the kit, run "
        "`py -3 integrations/windows/file_icon.py remove`."
        if windows
        else "No OS file-manager icon installer is bundled for Linux; install the editor extension below if desired."
        if linux
        else "For Finder, run `bash integrations/macos/icon.sh install`. With Swift installed, "
        "run `bash integrations/macos/icon.sh check` to confirm the icon on an existing and a "
        "new file. To unregister it, run `bash integrations/macos/icon.sh uninstall`."
    )
    return f"""{HEADER}

# PePoLa {VERSION} for {target}

[MIT License](LICENSE)

{state} This is a local development build. Extract the archive before running commands.
Use {shell} from this folder. The compiler, examples and native executables run offline.

```{language}
{tool} --version
{tool} run examples/scene 4 0.5 --json
{demo} 4 0.5 --json
{tool} test examples/scene
{tool} inspect examples/scene --entry main --path '[]' --json
{tool} doc R001
{verifier}
```

Both runs should yield `vec3(5.0,2.0,1.0)` in 245 steps. The second runs a compiled
program directly. The verification script checks the file list and hashes, all eight
example suites, three scope tests, three boundary tests, all ten standalone programs
and a native CPU decoder workload. It compares source IDs, values and steps.{verify_prereq}
To test local compilation too, install {build} and run
`{local_check}`.
{local_check_note}

To make a new binary, install {build} and run the following command in a writable
folder with an unused destination name.

```{language}
{tool} build examples/scene -o {built}
```

`examples/` contains the PePoLa programs. `bin/` contains the optimized executables
for the original files. Rebuild after editing. `checks/` contains the scope program,
the boundary cases, the native decoder and its input data. The source archive includes HARDENING.md,
the language manual, implementation notes and known limits. No installer is required.

## Optional .pep icons

<img src="{FILE_ICONS[0]}" width="64" alt="PePoLa document">

{icon_help}

In Antigravity IDE or VS Code, choose **Extensions → Install from VSIX…**, select
[PePoLa File Icons]({EDITOR_ICON}) and reload the editor. A theme can override
language icons. Uninstall the extension to remove it. For custom themes, the
[small document icon]({FILE_ICONS[1]}) is also available.
"""


def build_single_kit(directory, built, target, report, *, hosted=False):
    files = report[target]["files"]
    source = built / target
    suffix = ".exe" if target == INTEL else ""
    label_name = f"{target}-hosted" if hosted else target
    for name, digest in files.items():
        require(Path(name).name == name and "\\" not in name, "unexpected file name")
        path = source / name
        require(
            path.is_file() and not path.is_symlink() and sha(path.read_bytes()) == digest, name
        )
        if not name.endswith((".bin", ".pep")):
            image(path, target)
    compiler = "pepola" + suffix
    require(files["scopes.pep"] == sha((HERE / "scopes.pep").read_bytes()), "rerun scope checks")
    members = {
        compiler: compiler,
        "checks/decoder" + suffix: "decoder2" + suffix,
        "checks/frames.bin": "frames.bin",
        "checks/scopes.pep": "scopes.pep",
        "checks/scopes" + suffix: "scopes2" + suffix,
    }
    for example in EXAMPLES:
        name = Path(example).name + ".pep"
        require(
            files[name] == sha((ROOT / "examples" / (example + ".pep")).read_bytes()),
            f"rerun chip verification for {example}",
        )
        members["examples/" + example + ".pep"] = name
        if example != "scene/motion":
            label = "scene" if example == "scene/main" else example
            members["bin/" + label + suffix] = example.replace("/", "_") + "2" + suffix
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / "kit"
        stage.mkdir()
        for name, original in members.items():
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / original, dest)
            require(
                sha(dest.read_bytes()) == files[original]
                and dest.stat().st_size == report[target]["file_bytes"][original],
                name,
            )
            dest.chmod(0o644 if name.endswith((".pep", ".bin")) else 0o755)
        if target not in LINUX_TARGETS:
            shutil.copy2(HERE / "verify.ps1", stage / "verify.ps1")
        shutil.copy2(HERE / "kit-suites.jsonl", stage / "checks/suites.jsonl")
        shutil.copy2(HERE / "boundaries.pep", stage / "checks/boundaries.pep")
        if target != INTEL:
            shutil.copy2(HERE / "verify.sh", stage / "verify.sh")
            (stage / "verify.sh").chmod(0o755)
        copy_resources(stage, KIT_RESOURCES[target])
        (stage / "START.md").write_text(
            quickstart(target, report[target]["executed"], hosted=hosted),
            encoding="utf-8",
            newline="\n",
        )
        names = [p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()]
        manifest = catalog(stage, names)
        (stage / "SHA256SUMS").write_bytes(manifest)
        names.append("SHA256SUMS")
        frozen = catalog(stage, names)
        require(
            catalog(stage, set(names) - {"SHA256SUMS"}) == manifest
            and all(sha((stage / n).read_bytes()) == files[k] for n, k in members.items()),
            "kit changed after copying",
        )
        if target != INTEL:
            run(stage / "verify.sh", cwd=stage)
        elif hosted and os.name == "nt":
            pwsh = shutil.which("pwsh") or "powershell.exe"
            run(
                pwsh,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                stage / "verify.ps1",
                "-Hosted",
                cwd=stage,
            )
        write_zip(stage, names, directory / f"PePoLa-{VERSION}-{label_name}.zip", frozen=frozen)
        stage.rename(directory / label_name)


def windows_hosted_kit(directory, built, report_path):
    report = strict_json(report_path.read_bytes())
    version = run(TOOL, "--version").decode().strip()
    require(
        report.get("hosted") is True
        and report["compiler"] == version
        and report["tool_version"] == VERSION
        and report[INTEL]["executed"] is True
        and report[INTEL]["files"]["pepola.exe"] == sha(TOOL.read_bytes()),
        "rerun hosted Windows chip verification for this compiler",
    )
    build_single_kit(directory, built, INTEL, report, hosted=True)


def linux_kit(directory, built, target, report_path):
    require(target in LINUX_TARGETS, "linux-kit requires linux-arm64 or linux-x86_64")
    report = strict_json(report_path.read_bytes())
    version = run(ROOT / "pepola", "--version").decode().strip()
    require(
        report["compiler"] == version
        and report["tool_version"] == VERSION
        and report[target]["executed"] is True
        and report[target]["files"]["pepola"] == sha(TOOL.read_bytes()),
        "rerun Linux chip verification for this compiler",
    )
    build_single_kit(directory, built, target, report)


def kits(directory, built):
    from pc_suite import plan, compare

    report = strict_json((CURRENT / "chips.json").read_bytes())
    plan(report)
    pc = report[INTEL]
    if pc.get("executed") is True:
        compare(report, pc)
    else:
        require(
            pc.get("executed") is False and not pc.keys() & {"runs", "archive", "lf_records"},
            "inconsistent cross-build evidence",
        )
    version = run(ROOT / "pepola", "--version").decode().strip()
    require(
        report["compiler"] == version and report["tool_version"] == VERSION,
        "different compiler versions",
    )
    require(
        report[ARM]["executed"] and report[ARM]["files"]["pepola"] == sha(TOOL.read_bytes()),
        "rerun chip verification for this compiler",
    )
    for target in (ARM, INTEL):
        build_single_kit(directory, built, target, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("source", "kits", "linux-kit", "windows-hosted-kit"))
    parser.add_argument("--output", type=Path, required=True, help="parent folder for new outputs")
    parser.add_argument("--built", type=Path, help="directory created with chips.py --keep")
    parser.add_argument("--target", choices=LINUX_TARGETS, help="Linux target for linux-kit")
    parser.add_argument("--report", type=Path, help="chips.py JSON report for linux-kit/windows-hosted-kit")
    parser.add_argument(
        "--refresh-manifest", action="store_true", help="regenerate the reviewed source hashes"
    )
    args = parser.parse_args()
    if args.action == "kits" and (not args.built or args.refresh_manifest):
        parser.error("kits requires --built and does not update source hashes")
    if args.action == "linux-kit" and (
        not args.built or not args.target or not args.report or args.refresh_manifest
    ):
        parser.error("linux-kit requires --built, --target and --report")
    if args.action == "windows-hosted-kit" and (
        not args.built or not args.report or args.target or args.refresh_manifest
    ):
        parser.error("windows-hosted-kit requires --built and --report")
    if args.action == "source" and (args.built or args.target or args.report):
        parser.error("--built/--target/--report apply to kits")
    destination = args.output.resolve()
    destination.mkdir(exist_ok=True, parents=True)
    labels = (
        ("source",)
        if args.action == "source"
        else (args.target,)
        if args.action == "linux-kit"
        else (f"{INTEL}-hosted",)
        if args.action == "windows-hosted-kit"
        else (ARM, INTEL)
    )
    outputs = [destination / f"PePoLa-{VERSION}-{label}.zip" for label in labels]
    if args.action == "kits":
        outputs.extend([destination / ARM, destination / INTEL])
    elif args.action == "linux-kit":
        outputs.append(destination / args.target)
    elif args.action == "windows-hosted-kit":
        outputs.append(destination / f"{INTEL}-hosted")
    require(not any(p.exists() or p.is_symlink() for p in outputs), "choose a new output directory")
    if args.action == "kits":
        kits(destination, args.built.resolve())
    elif args.action == "linux-kit":
        linux_kit(destination, args.built.resolve(), args.target, args.report.resolve())
    elif args.action == "windows-hosted-kit":
        windows_hosted_kit(destination, args.built.resolve(), args.report.resolve())
    else:
        sources(destination, args.refresh_manifest)


if __name__ == "__main__":
    main()
