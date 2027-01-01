<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa 0.2.3 verification

[Getting started](../README.md) · [Hardening report](../HARDENING.md) · [Language](../LANGUAGE.md) · [Implementation](../IMPLEMENTATION.md) · [Current roadmap](../ROADMAP.md) · [Source hashes](results/inputs.sha256)

**30 December 2026, local time.** Local evidence comes from an Apple M4 Pro running ARM64 macOS 27.2.1 with translation disabled. The toolchain used Rust and Cargo 1.92.0, Apple Clang 21.0.0, Zig 0.15.2 and Python 3.14.2. The compiler uses no third-party Rust crates. The Intel Core i9-14900 returned a complete native x86-64 run under Windows 10.0.26300 using 64-bit Windows PowerShell 5.1. No emulated CPU result is included in this version's verification totals.

The 0.2.3 observations cover the [compiler](results/v0.2.3/compiler.json), [native code](results/v0.2.3/chips.json) and [local validation tools](results/v0.2.3/kits.json). The older files directly inside `results/` retain the versions printed inside them. The [decision pilot](#recount-the-decision-pilot) records separate evidence about the needs of an agent. An execution check cannot establish the author's intent.

## Build and test

Run from the project root with Python 3.11 or later and assertions enabled. The scripts use temporary data and the Python standard library. The compiled language tool has no Python dependency. Use a new output directory for every retained build. The credentials and network connection used to reach the second machine stay outside the project.

```sh
cargo fmt --all -- --check
cargo clippy --locked --offline --all-targets -- -D warnings
cargo test --locked --offline
cargo test --locked --offline --release
./pepola --version
python3 -B verification/launcher.py
python3 -B verification/host.py
python3 -B verification/values.py
python3 -B verification/norms.py
python3 -B verification/stress.py
python3 -B verification/allocations.py
python3 -B verification/incremental.py
python3 -B verification/iteration.py
python3 -B verification/agents.py
python3 -B -m unittest discover -s verification -p 'test_*.py'
```

**All [72 Mac baseline tests](results/v0.2.3/compiler.json) passed in both debug and release** in the 0.2.3 receipt. The current checkout adds 1 ELF64 image-validator unit test, 1 CLI regression test and 8 [Phase 5 & platform ABI integration tests](../tests/resources.rs) (**82 Rust tests total** on macOS and Linux: 38 compiler, 24 [CLI](../tests/commands.rs), 12 [native](../tests/native.rs) and 8 [resource/platform](../tests/resources.rs) tests; **78 applicable Rust tests** on Windows, excluding the same 4 Unix-only OS interface tests) covering bounded `byte_buf`, scoped `using_file` capability slots, static ownership/effect/loan/escape rejection (`R001` + `moved_at`, `E001`, `E002`), double-failure `io_failure`, `close_uncertain` recovery transfer, cooperative cancellation, traps and `L001` aborts with supervisor reclamation, fixture/host error parity, per-identity conservation, open-session zero-leak reuse, Linux ARM64/x86-64 `<fcntl.h>` `O_NOFOLLOW` ABI and FIFO rejection, Windows `CreateFileW` spaced/Unicode/NTFS-junction/`NUL`/delete-reopen checks, honest cross-target rejection, macOS and Linux Clang ASan/UBSan, and exact Rust ↔ C11 `-O0`/`-O2` parity. The [0.2.3 Windows run](results/v0.2.3/windows-tests.json) passed all 68 applicable baseline tests on the historical Intel PC; current hosted Windows x64 parity runs all 78 applicable tests natively on `windows-2025`. Four tests exercise Unix-only OS interfaces. See [Windows test harnesses](#windows-test-harnesses) for the historical build method.

The eight example suites contain **31 PePoLa tests**. [Scope](scopes.pep) and [boundary](boundaries.pep) programs add three each. Two further examples cover [a strict comparison](strict.pep) and [rounding at a midpoint](length.pep) with three tests each. These two lessons run in the source replay and browser checks. The decoder and predecessor have external checks. The [launcher regression](launcher.py) changes compiler inputs with preserved timestamps in a disposable checkout. The [receipt](results/v0.2.3/launcher.json) covers six alternate invocation styles, two unreadable inputs, three simultaneous callers sharing one Cargo build, changes during compilation, interrupted publication, replacement of the public executable, damaged stamps, cold-image pruning and fallback without a SHA tool. It checks the result after recovery.

### Reproduce the hardening comparisons

Run on a native Apple silicon Mac with the [tools above](#build-and-test) and Zig 0.15.2. The historical comparisons need the original local artifacts. The scripts pin their digests. Use `hardening.py` without a baseline to exercise the current fixtures alone.

```sh
python3 -B verification/storage.py
python3 -B verification/hardening.py --samples 11 --baseline pepola-out/v0.2.0/mac-arm64/pepola
python3 -B verification/paired.py pepola-out/v0.2.2/PePoLa-0.2.2-source.zip
python3 -B verification/corrective.py pepola-out/v0.2.1-verified/mac-arm64/pepola
```

[hardening.py](hardening.py) records the full [before and after data](results/v0.2.3/hardening.json). Each memory fixture uses eleven new processes per version measured by `/usr/bin/time -l`, alternating which revision goes first. This is peak process resident memory. The native cell counter is a separate measure. The check also compares six session requests against cold starts as the entry path changes, tests eight diagnostic boundaries, and uses deliberately incomplete compiler outputs plus wrong-architecture controls. It checks for both the right failure and an absent output path.

[corrective.py](corrective.py) compares the original 0.2.1 Mac kit with this compiler on the [same inputs](results/v0.2.3/corrective.json). It checks the actual rendered numbers, module collisions, the file named in a diagnostic, reuse when two files share a display name, emitted copy counts, a redirected descriptor and a FIFO read exactly once. It also probes the exact and one-over depth and ZIP member boundaries and requires the incomplete cross-check to fail.

[storage.py](storage.py) exercises both arms with distinct 4,096-cell matrices. It runs an 85-function chain at all 171 budgets from 0 through 170. An interrupted call must identify the first unpaid node. The full chain costs 169 steps. By default it runs host-only on macOS ARM64, Linux ARM64 and Linux x86-64 (pass `--windows` on macOS with Zig to add Windows PE32+ cross-checks). That script’s [0.2.3 receipt](results/v0.2.3/storage.json) covers Mac execution and Windows cross-compilation. The [extended PC comparison](results/v0.2.3/windows-values.json) separately runs the positive-size fixtures on Windows.

### Linux ARM64, Linux x86-64 and hosted Windows x64 parity

On any matching Linux ARM64 or x86-64 host (Ubuntu 24.04 LTS glibc with Rust 1.92.0, GCC, Clang + `libclang-rt-18-dev`, Python 3.12+, `binutils`, `util-linux` and GNU `time`), hosted Windows x64 host (`windows-2025` with Rust 1.92.0 `x86_64-pc-windows-gnu`, Zig 0.15.2, Python 3.12 and `pwsh`), or local Apple silicon Mac, run the unified entry point [hosted_parity.py](hosted_parity.py):

```sh
# Linux ARM64 or x86-64 (separately with GCC and Clang as cc)
python3 -B verification/hosted_parity.py verify-linux --compiler-label gcc --out pepola-out/linux-run
# Hosted Windows x64 Build A + deterministic 102-case bundle + kit + handle-count check
python -B verification/hosted_parity.py verify-windows-a --out pepola-out/win-a
# Clean Windows x64 Replay B (without recompiling; M4 independent repeat)
python -B verification/hosted_parity.py verify-windows-b --bundle pepola-out/win-a/bundle/bundle.zip --expected-sha <SHA256> --out pepola-out/win-b
# Local Apple silicon macOS reference at the same commit SHA
python3 -B verification/hosted_parity.py verify-mac --out pepola-out/mac-run
```

`chip_driver.c` normalizes Linux `ru_maxrss` (KiB) to bytes and uses `CLOCK_MONOTONIC`, and supports `-DPP_HOSTED_WINDOWS` on hosted x64 VMs (recording `Windows-x86_64-<vendor>` for AMD or Intel CPUs while keeping the default `GenuineIntel` check intact for historical PC receipts). `hardening.py` uses GNU `/usr/bin/time -v` (KiB normalized to bytes) on Linux and checks ELF64 tampering. `hosted_parity.py` measures live open-session OS descriptors or handles and live heap allocations after warm-up across all three OS families (`/usr/sbin/lsof` + `/usr/bin/heap` + `/usr/bin/leaks` on macOS, `/proc/pid/fd` + a glibc `LD_PRELOAD` allocator interposer on Linux, and Win32 `GetProcessHandleCount` + Toolhelp32 `Heap32` heap walk on Windows), verifies standalone `close_uncertain` recovery transfer up to `MAX_RECOVERY=8`, tests Windows PE32+ executable publication rejection directly (wrong-architecture i386/ARM64 PEs, ELF64, compiled Windows DLL, truncated headers/sections, entry-in-headers, text and empty output), runs cold-start `iteration.py` on Windows as well as macOS and Linux, and checks per-case result digests across all hosts for all 32,768 `norms.py` cases, 100 non-decoder `chips.py` runs, 1,586 `values.py` cases, 183 `storage.py` cases, 4,096 `stress.py` numeric cases, `incremental.py` edits, 25 `allocations.py` rows, `host.py` frames and 16 kit builds. `verify.sh --build` compiles and verifies all eight entries at `-O0` and `-O2` (16 `--target host` builds + explicit target check + 24 extra boundary values + stderr LF-only checks) on Linux; `verify.ps1 -Hosted -Build` does the equivalent on hosted Windows x64 while leaving non-`-Hosted` historical Intel PC checks unchanged. The branch-only parity workflow [.github/workflows/parity.yml](../.github/workflows/parity.yml) runs `ubuntu-24.04-arm`, `ubuntu-24.04`, `windows-2025` (Build A + independent Replay B), `site` (including Playwright Chromium `web/check-ui.mjs` + Phase 5 `!{alloc}`/`!{io}` checks on regular and portable sites), and `final-comparison` while leaving [.github/workflows/check.yml](../.github/workflows/check.yml) untouched.

## Native computers

[Hardware report, image sizes and hashes](results/v0.2.3/chips.json) · [Native driver](chip_driver.c) · [Harness](chips.py) · [PowerShell receiver](chips.ps1)

| Evidence | Apple silicon Mac | Intel Windows PC |
|---|---|---|
| Compiler file | ARM64 Mach-O, 1,025,808 bytes | AMD64 PE32+, 992,256 bytes |
| Optimized scene program | 34,824 bytes | 39,424 bytes |
| CPU execution | Apple M4 Pro verified locally | Intel Core i9-14900 verified over SSH |
| Verified results | 102 invocations comprising 2 decoder processes, 74 standalone runs and 26 compiler commands | 102 matching invocations with the same breakdown and 38 verified file hashes. |
| Optimized decoder | 11,276 complete and 11,276 one-short checks plus 60,000 repeated calls | Same corpus, budgets and repeat counts at both optimization levels |
| Process peak around 60,000 repeats | `-O0` stayed at 1,753,088 bytes. `-O2` stayed at 1,753,088. | `-O0` went from 4,329,472 to 4,333,568 bytes. `-O2` went from 4,313,088 to 4,317,184. |

Both computers ran the scene directly and through PePoLa. With the normal budget, `4 0.5` returned `vec3(5.0,2.0,1.0)` in 245 entries. With `--fuel 244` the standalone program stopped at step 244 with `L001` and exit 4 at both optimization levels. The 102 cases include 26 compiler commands. None of those 26 builds a native program on Windows. Separate checks of the [Mac kit](results/v0.2.3/kits.json) and [Windows kit](results/v0.2.3/windows-kit.json) compiled eight entries on each machine at both optimization levels. Their source IDs, steps and values matched. The [version comparison](results/v0.2.3/windows-control.json) used the same Zig 0.15.2 to build a scene on the PC from both versions, inspected the output path ending in `\.` and compared the redirected last bytes from `real`. It also checked the change from 0.2.2 on two distinct length overflow boundaries.

Each decoder process checks 20,000 accepted frames, 10,000 bad checksums and 30,000 bad lengths during repetition. These reuse six inputs after an initial corpus. The peak is a process high-water mark. Each Intel decoder recorded a 4 KiB increase in this run. These measurements alone cannot establish ongoing growth or leak freedom.

### Reproduce locally

The first command runs only the Mac suite. For cross-compilation use Zig 0.15.2 on `PATH` or set `ZIG`. [windows.py](windows.py) needs the matching Rust standard library for `x86_64-pc-windows-gnullvm`. Use an installed target or a separate matching sysroot with `--sysroot PATH`. The recorded build used a separate sysroot checked against the Rust 1.92.0 component manifest. There is no installation step in these scripts.

```sh
./pepola --version
python3 -B verification/chips.py
mkdir -p pepola-out
python3 -B verification/windows.py -o pepola-out/pepola.exe
python3 -B verification/chips.py --cross --windows-compiler pepola-out/pepola.exe --keep pepola-out/retained
```

Pick fresh paths. The cross-build checks the formats and hashes, and marks the Windows plan unexecuted. Both `--pc` and `--cross` require `--windows-compiler`. The 38 files retained per target have to match their own report. Rebuilds can differ in timestamp bytes. Keep the exact tested binaries.

### Verify the authorized PC

Use the existing SSH alias for the intended PC. Replace `winpc` if the saved alias differs. Choose one of the following two commands. Both connect to the PC. The first uses the exact Windows files associated with this snapshot. It needs Python on the Mac and the matching Intel test ZIP. No development toolchain is required on the PC. The command checks the internal payload against the trusted local hash before opening the connection. It uses the receiver from this checkout. An existing report file is never replaced.

```sh
python3 -B verification/pc_suite.py connect --pc winpc pepola-out/v0.2.3/PePoLa-0.2.3-intel-checks.zip --report pepola-out/intel-result.json
```

For a fresh build and a new joint report, use the second command with an unused local retention path. An unoptimized build can differ in its executable metadata even when the source is unchanged. Pair every report with the exact binaries tested.

```sh
python3 -B verification/chips.py --pc winpc --windows-compiler pepola-out/pepola.exe --keep pepola-out/pc-run
```

The Mac needs OpenSSH `ssh` and [`sftp`](https://man.openbsd.org/sftp.1). The PC needs the SFTP subsystem, the same user home for SSH and SFTP, and local permission to run the verifier. Both commands use the existing trusted host key and batch mode with forwarding disabled. SFTP creates a fresh transfer directory and uploads the verifier and the bounded test ZIP. SSH invokes the verifier after comparing its digest. The Mac checks the downloaded result against the digest returned over SSH. Cleanup removes only the three named transfer files and the new directory. A cleanup failure prevents a pass. The receiver checks the [Windows processor inventory](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-processor), the archive and every file hash, uses a new temporary directory and requests cleanup in `finally`. The decoder independently checks Intel CPUID. Each child has a 10-second timeout. A complete result requires matching expected values and statuses, the full set of case numbers and executable names, hashes and a cleanup confirmation. If a connection drops after login, cleanup must be checked before making a claim. Hardware identification alone cannot independently exclude virtualization.

The [initial hardware comparison](results/v0.2.3/chips.json) and [separate `connect` run](results/v0.2.3/windows-repeat.json) used the same 38 files. Each matched the 102 expected observations. Decoder timings and working sets vary. The local PowerShell rehearsal is separate from the two PC runs. The verifier starts readers before writing child input, enforces an I/O deadline, captures stderr and reports the failing case and observed exit. It decodes strict UTF-8 and checks for one LF-terminated record before parsing JSON. This catches a Windows CRLF mismatch even when the two result objects would otherwise match.

Windows PowerShell 5.1 previously added a UTF-8 preamble to redirected child input. The receiver uses a BOM-free encoding where the runtime exposes that child setting. Otherwise it temporarily selects a BOM-free [console encoding](https://learn.microsoft.com/en-us/dotnet/api/system.console.inputencoding?view=netframework-4.8.1) if needed. It attempts to restore the previous value. A legacy console without the required support, a restrictive script policy or different SSH and SFTP homes can prevent the run. No policy or permanent system setting is changed.

Local image validation uses the [PE specification](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format) and [Mach-O header](https://raw.githubusercontent.com/apple-oss-distributions/xnu/main/EXTERNAL_HEADERS/mach-o/loader.h). [A PowerShell 7.7.1 rehearsal](results/v0.2.3/powershell-transport.json) passed 102 cases on macOS ARM64 for each of the stream and file paths. Both used the same ARM payload, rejected a damaged archive and confirmed cleanup. The file path also refused to overwrite an earlier result. The rehearsal substitutes the local CPU check and runs ARM executables. The verifier rejected the Mac CPU record for an Intel run. It also rejected a repeated block of unoptimized results in place of the optimized block, including a copy with renumbered observations. Reproduce the rehearsal with `python3 -B verification/powershell_transport.py /path/to/pwsh`.

### Full run without SSH

The separate `PePoLa-0.2.3-intel-checks.zip` contains the same 102 invocations as the SSH suite and includes both optimization levels. The [packager](pc_suite.py) reconstructs the cases from the trusted Mac runs and requires the original `bundle_sha256` from the [hardware report](results/v0.2.3/chips.json). Use the matching archive or regenerate it from those same retained files.

```sh
python3 -B verification/pc_suite.py make --built pepola-out/retained --output pepola-out/offline
```

Extract the outer archive to a fresh writable folder on the intended PC. Leave `tests.zip` unchanged. Run `.\verify.ps1` in 64-bit Windows PowerShell there if local settings permit. It checks the archive, runs each program in a temporary directory, checks the exit statuses, removes the scratch directory and creates `result.json` beside the script. A [create-new file](https://learn.microsoft.com/en-us/dotnet/api/system.io.filemode?view=netframework-4.8.1) prevents replacement. Transfer that result privately back to the Mac. Use the source snapshot that produced the archive.

```sh
python3 -B verification/pc_suite.py check /path/to/result.json
```

The comparison requires the expected Windows payload hash, all 38 file hashes, the complete ordered sequence of observations, Windows identification, both native Intel checks, positive memory and timing measurements and successful cleanup. It compares the actual values and errors to the Mac results. Review the CPU name and both memory measurements. A returned JSON file is an observation from a trusted machine. Its contents cannot independently prove where the test ran. The comparison does not update the saved evidence automatically.

### Windows test harnesses

On the Mac, [windows_tests.py](windows_tests.py) uses `rustc --test` for the Intel Windows target and the [same linker](windows-cc) as the compiler. Use `--sysroot PATH` when the Rust target is stored separately. This optional developer check requires the exact tested `pepola.exe` and a writable output location.

```sh
python3 -B verification/windows_tests.py --compiler pepola-out/v0.2.3/windows-x86_64/pepola.exe -o pepola-out/windows-tests.zip
```

Verify the ZIP digest after transfer. On the PC extract to a fresh folder and run `.\verify-rust.ps1` with Zig available and script execution permitted. Keep `windows-tests.json`. The [runner](windows_tests.ps1) checks CPU identity, hashes each harness and lists each passed test. The [68 tests](results/v0.2.3/windows-tests.json) comprise 37 compiler, 22 CLI and nine native tests. They ran as Windows executables, with local Zig compilation inside the native suite. These harnesses run without a Windows Rust installation. Four Unix-only tests cover descriptor input, invalid Unix argument bytes and closed pipes. The clean Mac replay verifies that exact exclusion list. The [C caller](../tests/abi.c) explicitly keeps its assertions active with `-O2`.

## Values, failures and memory

| Check | Observations |
|---|---|
| [K host oracle](results/v0.2.3/host.json) | At each of `-O0` and `-O2`, 524,288 ordered byte cases, 17,952 word cases, 47 CLI comparisons, an exact callee site, the full decoder corpus at both budgets and 60,000 repetitions. |
| [Module differential checks](results/v0.2.3/values.json) | 1,586 cases per mode at `-O0`, `-O2` and `-O1` with [AddressSanitizer](https://clang.llvm.org/docs/AddressSanitizer.html) and [UndefinedBehaviorSanitizer](https://clang.llvm.org/docs/UndefinedBehaviorSanitizer.html). All 4,758 native results matched. |
| [Length rounding](results/v0.2.3/norms.json) | 32,768 inputs in the Mac interpreter. Every result matched the exact oracle and each of three native builds. The [Intel run](results/v0.2.3/windows-norms.json) repeated all 32,768 in the Windows interpreter and at `-O0` and `-O2`. The set includes 28,707 finite results and 4,061 overflows. |
| [Extended Intel checks](results/v0.2.3/windows-values.json) | 1,586 module cases plus 183 storage cases on Windows at each of `-O0` and `-O2`. All 3,538 invocations matched the checked Mac results. |
| [Allocation accounting](results/v0.2.3/allocations.json) | 25 runs, including injected failure at the initial allocation and each of 15 subsequent growth attempts. No instrumented buffer remained live. Each injected failure produced `H001` and exit 5. |
| [Process leak observations](results/v0.2.3/values.json) | Four `leaks -atExit` checks reported zero observed leaks. The processes were restricted to read-only inspection. |

[host.py](host.py) loads two builds of emitted K C through a separately declared C layout and computes arithmetic expectations in Python. [frames.py](frames.py) rebuilds 1,036 original and 10,240 extended deterministic cases, including repeats. Each row contains the original unsigned length and an initialized 34-byte prefix. The expected answers are 70 accepted, 35 checksum failures and 11,171 length failures. The native driver checks exact steps and deliberate interruptions. The host and chip reports overlap and must not be added as independent data.

[values.py](values.py) covers signed arithmetic, typed inputs, overflow and wrapping, Unicode, invalid encodings, nested records, tags, ownership, snapshots, lazy arms and selected fuel cutoffs. The direct [boundary program](boundaries.pep) exercises `u8`, `array(u8,3)`, `widen`, `wrap_add`, `to_f32`, optional and `unit` arguments, signed and float equality, interpolation, vectors and side effects during indexing. The suite checks a 70,021-byte value and the 16 MiB line boundary. Expected input errors, traps and exhaustion independently require exits 2, 3 and 4. Successful records match in full. Native input errors omit the interpreter’s file field. Evaluation failures compare code, stage, symbol, path, both spans, steps and version labels.

The [numeric oracle](numeric_oracle.py) computes each of 294 arithmetic grid expectations from exact ratios and midpoint tests, including square roots, then checks the printed string. `-0.0` must print `0.0`. The tie `1.001953125` must print `1.00195312`. [norms.py](norms.py) separately checks `length` by summing the squares as rational numbers and using an integer square root to locate the lower endpoint on the binary32 grid. It tests the squared halfway point exactly, including the boundary at infinity. Its native loop reinitializes execution state for every input. On Windows use `python -B verification/norms.py` from the checkout with the release `pepola.exe` in `target/release` and Zig 0.15.2 on PATH or in `ZIG`. The Mac uses Clang and adds a build with address and undefined-behavior sanitizers. Both targets must agree on the ordered input and result digests. The ordinary executable path also covers 103 exact length cases in `values.py`. These finite experiments cannot exhaust the full input space. Normalization and interpolation use separate tolerances. The interpreter and native paths share the front end.

The [Mac stress script](stress.py) also checks a fixed seed across 2,048 interpolation cases and 1,024 vectors each for length and normalization. The [recorded run](results/v0.2.3/stress.json) includes 339 exact endpoint checks. Interior interpolation uses a scale-dependent absolute tolerance. Nonzero directions must agree component by component with a higher-precision reference, with unit length error below 0.0000003. All 4,096 session results matched the optimized native records. The script also creates a 32-module package, selects 31 identically named helpers, checks both optimization levels and compares an open session against 33 cold runs across edits and recovery from the file limit. This additional run is specific to the Mac.

To run the additional Windows comparison, use an authorized PC and a fresh results directory. This command rebuilds the Mac programs and checks their results before cross-compiling 19 programs per optimization level. It sends only native programs, fixed inputs and a test plan. It verifies each result and removes the transfer and execution folders.

```sh
python3 -B verification/pc_values.py --pc winpc --keep pepola-out/new-observations
```

The [driver](pc_values.py) compares 1,071 successful records, 27 invalid inputs, 181 traps and 490 exhausted budgets per mode. Twelve large matrix invocations use stdin after a Mac equivalence check. The receiver reconstructs leading spaces on near-limit records and verifies a digest of the complete bytes before sending them. The individual `windows-values-O0.json` and `windows-values-O2.json` observations are kept alongside the local archives. These cases overlap the Mac corpus. The Windows runs used no sanitizers.

[allocations.py](allocations.py) compiles the actual generated program with [allocation wrappers](allocations.c). They intercept its explicit `malloc`, `realloc` and `free` calls. The checked paths include early errors, the maximum legal CRLF-terminated value, an oversized record, a trap and fuel exhaustion. A failed resize must release the previous allocation. This instrumentation excludes library internals, Windows APIs, the compiler and other applications.

## Iteration time

| Operation on the 256-function fixture | p50 | p95 | p99 | Maximum |
|---|---:|---:|---:|---:|
| Fresh launcher, check valid edit | 9.845 ms | 10.508 ms | 11.216 ms | 13.029 ms |
| Fresh launcher, check invalid edit | 9.861 ms | 11.809 ms | 12.477 ms | 13.529 ms |
| Fresh launcher, run valid edit | 9.866 ms | 11.907 ms | 12.295 ms | 20.642 ms |
| Fresh compiler, check valid edit | 2.499 ms | 2.730 ms | 2.964 ms | 3.435 ms |
| Open session, alternate one leaf | 0.336 ms | 0.349 ms | 0.362 ms | 0.375 ms |

[Fresh-process samples](results/v0.2.3/iteration.json) use [iteration.py](iteration.py). Each row has 20 batches of 50 timed invocations, rotating order with 10 warmups per batch. Time includes process creation, source submission on stdin and verified JSON output. A valid edit returns 9 in 33 entries. An invalid edit must give `T001` at `f255` path `[1]`. No verdict failed. The p95 is nearest rank, sample 950 of 1,000. The table rounds to the nearest microsecond with ties rounded up.

[Session samples](results/v0.2.3/incremental.json) use [incremental.py](incremental.py). The timer starts after each file write and ends after checking the response. Every timed iteration re-reads and reparses the edited file and reuses 255 unchanged checked functions. This row excludes process startup and editing time. The same script checks validation against cold invocations, timestamp-preserving dependency changes, cycles, missing and symlink imports, recovery, traps, budgets, invalid requests and reuse after modifying a published executable. The measurements describe one warm machine and fixture. They do not compare PePoLa to another language.

The [paired script](paired.py) compares [0.2.3 with 0.2.2](results/v0.2.3/paired-022.json). The earlier comparisons of 0.2.2 with [0.2.0](results/paired.json) and [0.2.1](results/paired-021.json) remain available. It rebuilds each pair of source trees in fresh sibling directories and checks the tool hashes across the run. Each pair alternates which version runs first. The command order rotates between batches. Each version contributes 1,000 timed results per condition after warmups. The two open sessions see the same edit before each pair of requests. Compare revisions only within a paired run. The table above uses separate samples.

## Agent usability

[Replay script](agents.py) · [Raw on-device replies](results/agent-trial.jsonl) · [Scored results](results/v0.2.3/agents.json) · [Earlier records](../PePoLa-observations.txt)

The test asks an existing agent to write six small K expressions and read six results. The tool previews a bounded answer as an expression in its required type. A separate arithmetic evaluator checks supported answers over all parameter combinations from 0 through 10. A program outside the trial grammar cannot receive a correctness score from this evaluator. An answer can type-check and still fail the task.

| Existing respondent | Typed writes | Correct writes | Correct reads |
|---|---:|---:|---:|
| SmolLM2 135M, archived | 0/6 | 0/6 | 0/6 |
| Qwen2.5 Coder 0.5B, archived | 1/6 | 0/6 | 0/6 |
| Qwen2.5 Coder 1.5B, archived | 4/6 | 1/6 | 1/6 |
| Qwen2.5 Coder 7B 4-bit, archived | 6/6 | 6/6 | 6/6 |
| Apple on-device, saved trial | 4/6 | 3/6 | 4/6 |

The first four rows replay 48 archived replies. The [optional local probe](agent_probe.swift) previously collected 20 replies from an [existing on-device model](https://developer.apple.com/documentation/foundationmodels/generating-content-and-performing-tasks-with-foundation-models). It used greedy sampling, a new session per prompt and a 64-token cap. In that earlier trial 3 of 8 module selections were correct under digit-only scoring. The installed `set` and `geometry` guidance has since changed for prompts M1 and M6. Only six module prompts still match the original instructions, with one correct archived response among those six. Both prompt digests and `new_inference: false` are in the [record](results/v0.2.3/agents.json). This pass used the saved replies offline. PePoLa itself runs without a model.

Separately, the compiler’s `choose` command received three authored alternatives and one explicit goal test per task. It selected the unique passing edit in all 48 permutations of eight problems. The suite reran every selected source and checked its identity. The [fixture](agents.py#L142) had already established the unique answer by previewing and running each supplied alternative. The [host-only replay](../docs/agent-adoption.md#selection-versus-independent-generation) matched those decisions. The 48 permutations supply eight authored tasks, with no evidence about finding the location, inventing a correct option or writing a discriminating test.

### What a passing check still leaves open

| Check | What it establishes | Keep a separate check for |
|---|---|---|
| `preview` | Slot, type, mode and package validity | Intended result and unchanged caller behavior |
| `choose` | A single offered option passed and the tests executed the edit | Absent solutions, an already correct original, weak assertions and hidden regressions |
| `check --native` | The entry can be lowered to hosted C | Build, actual execution, values, first failure and resource bounds on each target |
| Saved-reply scoring | A response under the original prompt scored under the stated rules | Fresh agent behavior and the costs of discovery, help and retries |

Repeat the [score pairs](../docs/agent-adoption.md#reproduce-the-score-experiment) and [buffer comparison](../docs/agent-adoption.md#when-leaving-the-original-alone-is-better) to check for a superficially successful repair. For the [scene case](../docs/agent-adoption.md#where-the-caller-disappears), use a disposable copy containing both files. Recheck the candidate at the application root and expect `test_position` and `test_stop` to expose the paused-state error.

### Start with a symptom

[Diagnosis](diagnose.py) takes a caller and public examples. It works before anyone has named a suspect file or function. Use a trusted source checkout, Python 3.11 or later and a release compiler. On the Mac, run `./pepola --version` from the checkout first. On Windows, supply the verified compiler path with `--tool`. These optional tools have no role in a compiled program.

This example introduces the paused-state mistake **in a disposable copy**. The caller should move after two half-second steps. Find the import that ran, inspect the expression controlling movement, then compare a proposed repair with the broken source.

```python
from pathlib import Path
import shutil
import tempfile
from verification.diagnose import diagnose
from verification.edits import review

with tempfile.TemporaryDirectory() as scratch:
    project = Path(scratch)
    for name in ("main.pep", "motion.pep"):
        shutil.copyfile(Path("examples/scene") / name, project / name)
    motion = project / "motion.pep"
    motion.write_bytes(motion.read_bytes().replace(b"match(state,", b"match(mode(paused),"))
    issue = {
        "file": "main.pep",
        "cases": [{"args": ["2", "0.5"], "expect": "vec3(3.0,2.0,2.0)"}]
    }
    trace = diagnose(project, issue)
    print(trace["status"], trace["case"]["actual"])
    print(trace["functions"]["advance"]["file"], trace["functions"]["advance"]["visits"])
    detail = diagnose(project, {
        **issue,
        "revision": trace["revision"],
        "focus": {"symbol": "advance", "path": [0]}
    })
    answer = review(project, {**detail["review_request"], "candidates": ["state"]})
    print(detail["slot"]["before"], answer["decision"])
```

The expected output is `mismatch vec3(1.0,2.0,3.0)`, `motion.pep 2` and `mode(paused) propose`. The example supplies the choice of `advance`, the slot and the proposed fix. The tool shows what actually ran. A visited function is not necessarily faulty.

For the original, working scene, the following command returns `samples_passed` and the path through the caller. Its exit status is 0.

```sh
printf '%s\n' '{"file":"main.pep","cases":[{"args":["2","0.5"],"expect":"vec3(3.0,2.0,2.0)"}]}' |
  python3 -B verification/diagnose.py examples/scene
```

| Step | What the host or agent receives |
|---|---|
| Send `file` and one or more public `cases`, with optional `fuel`. | The first mismatch or trap in order. If all pass, the trace illustrates the first case. `checked` and `total` distinguish an early stop. |
| Add `--brief` or call `diagnose(project, request, brief=True)`. | The ordered `route` gives up to 12 calls and branch choices. Each path in brackets uses zero-based argument indices. `omitted` counts the remaining calls and choices. |
| Inspect `functions` and `calls`. | Each function’s resolved symbol, file and visit count. Each call edge has the caller’s expression path. Repeated calls share an edge count. A local body over 256 UTF-8 bytes is omitted as a whole. Embedded functions are read only. |
| Repeat with the same `revision` and `--full` when necessary. | The illustrated trace, declared cases, import graph and complete resolved local sources. Keep private checks out of this input. The revision binds the project directory, exact sibling bytes, obligations, fuel and compiler. |
| Add `focus` with one recorded `symbol` and a visited `path`. | A typed slot and a `review_request` bound to that revision and one caller. Add `candidates` before sending it to `edits.py`. If sending compact JSON, `candidate_array_bytes` gives space for the encoded array including brackets, reserving a final line feed. |
| Another application depends on the same function or native checks are required. | Inspect again with **all** relevant `roots` and matching flags as described below. The initial request covers just the named application and the interpreter. |

For a small context, add `--brief` to the command above. The scene starts with `main[0] called simulate in main.pep`. It shows 12 of 16 events and reports `"omitted":4`. The encoded `route` array is limited to 768 bytes. The rest of the record, including the caller arguments, is separate. The tool still requires a complete underlying trace. It never fills gaps by guessing. Omit `--brief` when requesting `--full` or `focus`. Reuse the returned `revision` to bind that follow-up to the same inputs.

Exit 1 means a mismatch or unexpected trap, 2 means rejected input, and 3 means inconclusive evidence. A stale revision, a skipped path or an embedded function cannot produce a focused request. A truncated illustrated trace or incomplete execution is inconclusive. Diagnosis and its focused inspection share a 120-second budget. A new review starts its own budget. Run `python3 -B verification/test_diagnose.py -v` for [diagnostic tests](test_diagnose.py).

### Request one expression

When the location is known, [fill.py](fill.py) asks the author for one ordinary PePoLa expression. The trusted host chooses a slot, writes a short public rule and retains the caller checks. Give the author **only** `job["prompt"]`. The current expression and rule must be suitable for that author to see. The task ID, test inputs, answers and full review stay with the host.

Try the [buffer case](../docs/agent-adoption.md#when-leaving-the-original-alone-is-better) with a real repair. This example supplies the answer itself to demonstrate the protocol. It runs in a temporary directory and verifies the proposed bytes.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from verification.fill import fill

with TemporaryDirectory() as folder:
    project = Path(folder)
    original = Path("examples/buffer.pep").read_bytes()
    edited = original.replace(b"write(v,i,n)", b"write(v,i,38)")
    (project / "buffer.pep").write_bytes(edited)
    task = {
        "file": "buffer.pep", "entry": "replace", "path": [2, 1, 2],
        "rule": "Write n to index i using the editable view v.",
        "roots": [{"file": "buffer.pep", "cases": [
            {"args": ["1", "7"], "expect": "11"}
        ]}]
    }
    job = fill(project, task)
    print(job["prompt"])
    result = fill(project, {**task, "task_id": job["task_id"], "reply": "write(v,i,n)"})
    print(result["decision"], result["review"]["reports"]["0"]["status"])
    assert result["review"]["source"].encode() == original
    assert (project / "buffer.pep").read_bytes() == edited
```

Expect `propose samples_passed`. The four original tests also passed before the repair. The extra input distinguishes 11 from 42. A passing sample establishes only those cases. A complete `domain` table enables the [scoped proof](#review-an-edit-from-its-callers) for unsigned and Boolean inputs. If the target and all available input and binding types are Boolean, the short prompt explains `eq` and `if`.

From a source checkout with a built compiler, send one JSON object to `python3 -B verification/fill.py PROJECT` on standard input. Use the same `--tool` and optional `--native` settings for each call.

1. Send the inspection fields used by [edits.py](edits.py) plus a printable, single-line `rule`. The prompt includes visible variables, access restrictions, mode and type. It is capped at 2,048 UTF-8 bytes. Choose a smaller expression or use the full review if needed.
2. Repeat the original fields with the returned `task_id` and a `reply`. Pass a single expression, `KEEP` or `PASS`. A changed rule, guide, caller, case, compiler or source invalidates the old ID. The companion never calls a model or applies the proposed edit.
3. Read the outer `decision` before any nested `review`. Exit 0 means inspection, an explicit supported `keep` or a unique `propose`. Exit 1 covers `declined`, `unsupported`, `ambiguous` and `none`. If a bad expression loses to the original, the host can keep the original while the author receives `unsupported`. Exit 2 means rejected input or expression. Exit 3 means incomplete evidence. Keep the source unchanged on any unresolved outcome.

**Optional comparison help.** For a Boolean slot with exactly two `u32` inputs and no local bindings, include `"guide":"order"` in both requests to see all six comparisons written with the actual names. The default prompt is shorter. The [repeat exercise](../docs/phase-4d.md#trying-a-six-row-guide) found mixed results. If the host already knows the relation, use the [ordering checker](#check-an-ordering-requirement) directly.

A prompt needs at least one independent case per caller and enough fuel for any required steps. The field `reply_json_bytes` reports the remaining space for a quoted reply in compact UTF-8 JSON, counting quotes and escapes. It uses the tighter allowance of the submission and the internal comparison, reserving one byte for a final newline. The raw reply still has an 8 KiB cap. Joined emoji and nonbreaking spaces in single-line text literals are accepted. Embedded line breaks are rejected.

[Run the integration tests](test_fill.py) with `python3 -B verification/test_fill.py -v`. The [known-location comparison](../docs/phase-4d.md#one-known-expression) measures a narrower task than finding the problem.

### Supply one required result

Use [witness.py](witness.py) before choosing a program. The host supplies the independent requirement, an input domain and any known facts. The tool never reads source or consults a running program. A mistake shared by a program and its specification still needs an independent review.

```python
from verification.witness import resolve

request = {
    "file": "main.pep", "domain": [[1, 3], [1, 3]], "cases": [],
    "rules": [
        {"order": "less", "expect": "false"},
        {"order": "greater", "expect": "true"},
    ],
    "query": ["2", "2"],
}
job = resolve(request)
assert job["decision"] == "needs_rule" and "root" not in job
reply = resolve({**request, "task_id": job["task_id"], "reply": "true"})
assert reply["decision"] == "unsupported" and "case" not in reply

# An independent requirement says equality must return false.
request["rules"].append({"order": "equal", "expect": "false"})
resolved = resolve(request)
assert resolved["case"] == {"args": ["2", "2"], "expect": "false"}
assert len(resolved["root"]["cases"]) == 9
```

Send `resolved["root"]` directly as one entry of `roots` in a caller review. Check that the domain and argument order describe the application, even when a helper swaps arguments. For flags, `{"when":["*","true"],"expect":"true"}` matches either first argument whenever the second is true. Each rule must have a match. Overlapping rules and existing facts must agree everywhere. The result is always Boolean. Existing facts may include an exact step obligation. Derived rows constrain the value only.

When asking an agent, send just `job["prompt"]`. Keep the host inputs and `task_id`, then add `reply` and the ID to the original request. The question is limited to 2,048 UTF-8 bytes. If shortened, it reports that the host checked every rule. `shown_rules` and `matched_rules` list zero-based positions. A different task ID requires a new question. Only an independent rule can support an answer. A correct reply to a covered query is `confirmed`. An incorrect reply is a `contradiction`. An answer to an unspecified case is `unsupported`. `ASK` requests a rule or defers a known case. `PASS` declines. No declined, deferred, contradicted or unsupported answer supplies a case or table.

With no query the host first selects an unexplained point, then a point missing from the original facts. A result can contain one valid `case` while other points remain unresolved. Use `root` only when present. `python3 -B verification/witness.py` reads one JSON object from standard input. It returns 0 for `derived`, `confirmed` or `complete`, 1 for an unanswered or disputed requirement and 2 for rejected input. See [the controls](test_witness.py) and [the decision pilot](#recount-the-decision-pilot).

### Review an edit from its callers

The optional [review companion](edits.py) runs from a **source checkout** with Python 3.11 or later and the 0.2.3 release compiler. It can examine a change to an imported function without losing the application’s tests. It never writes a proposal to the project. The ordinary compiler commands and generated executables have no Python dependency.

On the Mac, run `./pepola --version` once from the checkout to build the release binary. On Windows use a trusted `pepola.exe` from the matching kit. Supply its path with `--tool` or place it at `target/release/pepola.exe` in the checkout. For the Python interface, pass `compiler=Path("pepola.exe")` with the actual path in both calls if the binary is elsewhere.

Run this example from the repository root. It inspects the expression that chooses the motion state, then checks a paused state and the original expression. The caller must still move after two half-second steps.

```python
from pathlib import Path
from verification.edits import review

project = Path("examples/scene")
request = {
    "file": "motion.pep",
    "entry": "advance",
    "path": [0],
    "roots": [{
        "file": "main.pep",
        "cases": [{"args": ["2", "0.5"], "expect": "vec3(3.0,2.0,2.0)"}]
    }]
}
slot = review(project, request)
answer = review(project, {
    **request,
    "base": slot["base"],
    "before": slot["before"],
    "candidates": ["mode(paused)", "state"]
})
failed = answer["reports"]["0"]["roots"][0]
print(slot["before"], answer["decision"])
print(failed["counterexample"]["actual"])
print([t["symbol"] for t in failed["tests"]["tests"] if not t["ok"]])
```

Expect `state keep`, `vec3(1.0,2.0,3.0)` and the names `test_position` and `test_stop`. The suggested pause type-checks and reaches the slot. The caller stops moving. The second choice duplicates the original. Keeping it is a decision, with no proposed source to apply.

An agent can also send one UTF-8 JSON object on standard input. This command prints the slot, its current expression and the caller graph. To compare choices, send the same request with the returned `base`, `before` and a `candidates` array as in the example above. Use the same settings twice.

```sh
printf '%s\n' '{"file":"motion.pep","entry":"advance","path":[0],"roots":[{"file":"main.pep","cases":[{"args":["2","0.5"],"expect":"vec3(3.0,2.0,2.0)"}]}]}' |
  python3 -B verification/edits.py examples/scene --full
```

| Field or option | Contract |
|---|---|
| `file`, `entry`, `path` | One sibling module file, local non-test function name and zero-based expression path. `[]` selects the body. `slot` reports the type, mode, local inputs, explicit `input_order`, binding rights, effects and raw UTF-8 byte range; each caller context also includes an explicit `parameters` array so declaration order survives JSON key sorting. |
| `roots` | One to eight distinct caller files. Each must own `main` and resolve the same slot. Empty only for discovery as below. |
| `scope` | `"declared"` (default) covers the specified roots. `"all"` checks every sibling module in the bounded folder and requires the full discovered caller set before comparing candidates. |
| `cases` | Up to 256 rows with `args` in parameter order and exactly one of `expect` (exact result spelling) or `trap`. Use canonical unsigned decimal strings and `"true"` or `"false"` for booleans. Other types can have equivalent spellings. Optional `steps` is an exact positive integer. A trap can also require `at` with the exact symbol and path. |
| `domain` | Optional per root. List one axis per caller argument, in declaration order. Use an inclusive `[low, high]` pair for `u32` and `"bool"` for both Boolean values. Provide exactly one case for each tuple, at most 256 total. Other types support samples only. |
| `fuel` | Optional unsigned 32-bit budget. The default is 1,000,000 entries per independent run and separately for each complete suite. |
| `base`, `before` | Use both from a fresh inspection. The base binds the project location, source bytes including sibling files, caller obligations, compiler, host and options. `before` is the canonical expression. A changed input requires another inspection. |
| `candidates` | One to sixteen replacement expressions. Indices start at zero. Equivalent formatting shares one checked source. The original is always included. |
| `--full` | Add source hashes, resolved caller graphs, parent context and the supplied cases. This changes only the detail returned. |
| `--native` | Use for both calls, or pass `native=True` twice. Record the compiler driver and build and execute each eligible caller at optimization levels 0 and 2. The Mac needs `cc`. Windows needs Zig on PATH or an absolute `ZIG` path. Without this option the companion checks native lowering and uses the interpreter for observations. |

**Find every local application.** Inspect with `"scope":"all","roots":[]`. In the scene example `discovery.required` contains `main.pep`. Supply its independent cases, inspect again and use the new `base` for the comparison. The compiler supplies static call edges, including calls under branches that never run in the examples. An import or a function with the same spelling alone does not establish a caller. The review follows the edges backwards from the selected function. It reruns suites whose tests alone reach it, reports anonymous files separately and checks the inventory after each edit. A broken sibling prevents a complete scan. Missing callers, extra roots, changed dependencies or an incomplete suite can block a choice. The scan covers this directory only. It cannot infer expectations or find consumers elsewhere.

**Require a failure at the right place.** For a division by the first input in the body of `main`, a case could be `{"args":["0"],"trap":"trap.divide_zero","at":{"symbol":"main","path":[]},"steps":3}`. Use the exact symbol from that caller’s inspection. `trap.overflow`, `trap.nonfinite`, `trap.domain` and `trap.capacity` are also supported. An invalid input or exhausted budget cannot satisfy a trap. Both [diagnosis](diagnose.py) and caller review accept the same outcome fields. The [shared checks](protocol.py) validate the source and version, test identities, totals, runtime status and trace structure before relying on an observation.

**What counts as passing.** A caller must pass a nonempty, completed test suite and independent cases. At least one of those cases must visit the slot in the caller’s trace. `covered` describes the group. The first counterexample records its own `slot_visited`, which is `null` when trace truncation prevents an answer. A trap includes its location. Native runs must also agree with the interpreter on values, types, steps and observable failures.

**Example with two argument types.** For `main(z:bool,a:u32)`, use `"domain":["bool",[1,2]]`. The four argument lists are `["false","1"]`, `["false","2"]`, `["true","1"]` and `["true","2"]`. Give each its own independently derived `expect`. The row order is arbitrary. Omitting a row or swapping the axes is an error. The [mixed table test](test_edits.py) shows why one constant can pass the embedded test and still fail for `true,2`.

`samples_passed` applies to the listed rows. `proved_within_scope` establishes exhaustive agreement with the supplied finite table under those settings. The table still needs an independent review. A discrepancy is a `counterexample`. A missing obligation, ambiguous observation, exhausted budget or native disagreement can leave the result `inconclusive`. A rejected expression is `invalid`. An invalid alternative cannot win. An unresolved one blocks selection.

| Decision | What to do |
|---|---|
| `propose` | One distinct new source passed and the original did not. Review `source` and `choice`. Preserve the exact bytes outside the edit and recheck the accepted project before using it. |
| `keep` | Only the original passed. Leave it unchanged. |
| `ambiguous`, `none` | Several distinct sources passed, or none did. Ask for a distinguishing obligation or another candidate. |
| `rejected`, `inconclusive` | Refresh invalid or stale input, or resolve the missing evidence. No approval is issued. |

The CLI returns 0 for inspection, `keep` or `propose`, 1 for a completed comparison without a unique answer, 2 for rejected input, and 3 when a required tool or observation fails outside a completed comparison. Read the decision even after exit 0. The Python function raises `Invalid` for rejected input and `Unresolved` for an incomplete operation. Callers must also handle I/O and timeout exceptions.

**Scope.** Use trusted tools and a private, stable directory with regular, unlinked sibling `.pep` files. The project root itself must be a real directory. Directory links, including Windows junctions at that final component, are rejected. Paths must match case exactly. The companion allows 64 files, 65,535 bytes each and 1 MiB in total. The [compiler’s package limits](../LANGUAGE.md#limits) still apply. The CLI accepts 256 KiB of JSON, with 8 KiB per expression, argument vector and expected spelling. It uses a 120-second wall budget with per-command deadlines of 20 seconds, or up to 90 for a build. Temporary copies, input rechecks and a driver hash do not lock the workspace, pin the whole operating system or isolate an untrusted toolchain.

**Companion tests.** Run `python3 -B -m unittest discover -s verification -p 'test_*.py' -v`. The 161 tests include 19 diagnosis, 49 caller review, 18 single-expression, 11 witness, 11 ordering proof, 11 score proof, 28 study, 11 evidence and 3 [Phase 5 resource](test_resources.py) checks (caller review over `!{alloc}`, `!{io}`, and owned-parameter helpers, symptom diagnosis over `!{io}` traces, and per-identity resource conservation). Both platforms reject a directory or a multiply linked file masquerading as a source. The alias test changes a parent during review while both copies contain identical bytes. It uses a Windows junction or a macOS symbolic link. macOS also checks a file symlink and a named pipe. Compiler tests are counted separately.

Run `python3 -B verification/test_edits.py -v` for the [integration tests](test_edits.py). Set `PEPOLA_TEST_TOOL` if the binary is outside the default location. The tests use disposable sources. One deliberately breaks the imported motion branch, verifies a byte-exact repair, changes the project and checks that the stale request fails.

### Check an ordering requirement

Should `main(a,b)` return true only when the first unsigned number is greater? [Try the equal case in the playground](../web/play.html?example=strict), then check [the corrected program](strict.pep) from the repository root.

```sh
python3 -B verification/order.py verification/strict.pep --relation greater --native
python3 -B verification/order.py verification/strict.pep --relation at-least
python3 -B verification/test_order.py -v
```

The first command returns `proved_within_scope` and exit 0. The second deliberately changes the requirement. It returns `counterexample` and exit 1 with inputs `0,0`, expected `true`, observed `false` and three steps. The checker includes a `reference_expression` in both results. Treat this as the host’s example of the required behavior. Read `reference_steps` and `reference_fits_fuel` before considering it. A replacement may cost more steps than the program being checked. It neither patches the file nor checks callers.

Use exactly one `--relation` from `less`, `at-most`, `equal`, `different`, `greater` or `at-least`. The [manual table](../LANGUAGE.md#read-a-comparison-at-the-boundary) compares the first **declared** parameter with the second. Use `--tool` for another verified compiler and `--fuel` for the step limit. Decimal flags must use canonical unsigned integers. Repeating flags, an unsupported body, insufficient fuel on even one path or a failed observation produces `inconclusive` and exit 3.

**What the proof covers.** [The checker](order.py) accepts a named module with no imports and a pure `main` taking two `u32` parameters and returning `bool`. Unsigned terms are parameters or literals. Boolean expressions use `true`, `false`, `lt`, `eq` and `if`. Both branches must belong to this subset, including unused branches. The checker reconstructs the typed body and matches it against the source, then partitions each axis at every integer literal. Within each pair of intervals it separates less, equal and greater wherever possible. Every comparison and selected branch is then fixed throughout the region. This determines the result and exact work for all its pairs.

The regions must account for exactly **18,446,744,073,709,551,616** input pairs. `input_pairs_decimal` and regional counts are strings to preserve precision. The [tests](test_order.py) include a single error at `3000000001,3000000001`, exhaustive partitions of small domains, different declaration orders and all six manual rows. More than 128 regions is outside the supported scope.

**What actually runs.** The sample has three regions and eight distinct boundary inputs. The interpreter must agree with the prediction on every sample. With `--native` each of two optimization levels must match those same values and steps. The full-domain conclusion concerns the source semantics under the trusted compiler’s typed interpretation. Use [caller checks](#review-an-edit-from-its-callers) for the surrounding application.

### Check the full score contract

Save [the first program](../README.md#your-first-program) as `score.pep` in the checkout. Run these checks after building the 0.2.3 release compiler. Windows users can pass the path of a verified `pepola.exe` with `--tool`.

```sh
python3 -B verification/cap.py score.pep --limit 100
python3 -B verification/cap.py score.pep --limit 100 --native
python3 -B verification/test_cap.py -v
```

[The checker](cap.py) tests whether `main(n)` returns `min(n, limit)` for **all 4,294,967,296 unsigned inputs**. It accepts a single named module without imports and a `main` that takes one `u32` and returns a `u32`. Every result is the argument, a decimal constant or an `if` selecting another such result. Every guard is `lt` or `eq` on two atoms, each the argument or a constant. Other functions and test suites are outside the claim. Use the [caller checks](#review-an-edit-from-its-callers) separately.

**Why it works.** The tool rebuilds the entire canonical body from the compiler’s typed nodes. It separates each literal and the supplied limit from the gaps between them. In a gap, the ordering of the input and every constant is fixed. Every guard therefore selects the same branch throughout that gap. The number of steps is one for the leaf plus four per selected conditional. Both the implementation and the required result are either the input itself or a fixed value on each interval. Agreement at both endpoints establishes agreement everywhere inside it. A singleton needs just one execution.

The example has three intervals, `0…99`, `100` and `101…4294967295`. The interpreter must agree with the typed tree on output and steps at inputs 0, 99, 100, 101 and 4294967295. With `--native`, local builds at optimization levels 0 and 2 must match the same **five samples**. This proof assumes the trusted 0.2.3 typed tree and source semantics. It does not establish correct machine code for every input.

| Exit | JSON status | Interpretation |
|---|---|---|
| 0 | `proved_within_scope` | Complete source-level argument for this entry, limit, fuel and revision. |
| 1 | `counterexample` | Includes input, expected value and actual value. The `101` shortcut fails at 102. Constant zero fails at 1. |
| 3 | `inconclusive` | Unsupported expression, invalid source or bounds, insufficient fuel, too many intervals, timeout, disagreement or a stale input. Withhold approval. |

Use an explicit `--limit` from 0 to 4294967295. An optional `--fuel` sets the per-execution allowance. The checker accepts up to 128 intervals and uses the same directory, file and tool restrictions as the review companion. The [tests](test_cap.py) include an isolated error at 3000000001, both extreme limits, an unsupported operation in a skipped branch and an intentionally mismatched native result.

### Replay the Phase 4D comparison

The [first comparison](../docs/phase-4d.md#first-blind-comparison) has a separate local evidence archive. The original compiler receipts, tests and runtime kits remain separate. The private trial folder contains the frozen protocol, exact input tables, transcripts, checksums, controller, independent judge, native observations and an offline report. All tasks in it are now spent. Do not reuse them as fresh blind evidence.

With the original evidence archive available, set `PEPOLA_EVIDENCE` to its extracted directory. From the matching checkout, run the [data replay](phase4d.py) with Python 3.11 or later.

```sh
python3 -B verification/phase4d.py "$PEPOLA_EVIDENCE"
python3 -B verification/phase4d.py "$PEPOLA_EVIDENCE" --json
```

The replay verifies the registration, sealed responses and scored records, checks each repair against the observed caller outputs and recomputes the summaries. It executes no trial program or inference. Open `report.html` inside the evidence archive to inspect a decision, source, prompt and each public or withheld result. The companion `README.md` in that folder explains how to repeat native checks and replay the public sessions from the frozen replies. A source archive alone omits the private evidence folder. No model files are bundled. The [wider pilot and confirmation](../docs/validation.md#pilot-design) remain open.

### Recount the follow-up studies

These three separately registered experiments each assigned 16 new programs to four existing respondents in two conditions. Every program has a counterpart under the other condition for the same respondent. Do not combine the studies into one rate. Each [route assignment](results/studies/routes.json) had five questions. Each [known-expression assignment](results/studies/expressions.json) and [Boolean assignment](results/studies/replies.json) had one.

```sh
python3 -B verification/routes.py
python3 -B verification/routes.py --json
python3 -B verification/expressions.py
python3 -B verification/expressions.py --json
python3 -B verification/replies.py
python3 -B verification/replies.py --json
```

The [route recount](routes.py) checks pair membership, shape balance, menu outcomes, reply states and costs. The [expression recount](expressions.py) checks the canonical report digest and computes per-respondent repairs, correct keeps, wins, losses and costs. The [Boolean recount](replies.py) also reconstructs 155 expressions from their truth tables and checks both deterministic controls. A cost per success of `null` means no success in that group. The [findings](../docs/phase-4d.md#execution-before-location) describe what was shown to the author and what was verified separately.

These public commands analyze outcome records. They cannot authenticate private replies or reproduce model execution. The separate local archives for the route, expression and Boolean studies contain their own protocols, assignment orders, environments, preflight controls, sealed replies, first grading and replay instructions. Each scored record matched a second replay. Registration and sealing are local integrity checks with no independent timestamp witness. All used problems and close variants are retired from blind testing.

### Recount the decision pilot

```sh
python3 -B verification/decisions.py
python3 -B verification/decisions.py --json
```

The [public recount](decisions.py) checks [4,992 compact observations](results/studies/decisions.json) against the frozen schedule, [questions](questions.py), budgets, answer categories and control counts. The JSON separates expected results, comparison reading, expression writing and handoffs. Each respondent’s counts, matched changes, tokens and costs are available separately. The ledger omits generated text. Reclassification and verification of raw submissions require the original local archive. See [one required result](../docs/phase-4d.md#one-required-result) for interpretation.

[One post-study check](results/studies/order-guide.json) reuses the same 24 PePoLa writing questions. Run `python3 -B verification/test_decisions.py -v` to regenerate all four prompt variants, match original categories and tokens to the frozen ledger and check the paired gains and losses. The extra 384 replies are exploratory. [Read the limits and token counts](../docs/phase-4d.md#trying-a-six-row-guide).

## Archive checks

A Git checkout includes [a separate inventory check](tracked.py). Run `python3 -B verification/tracked.py` after staging a change to compare the index with the source manifest. This reads the actual Git objects and checks executable modes. The original Windows JSON records retain their line endings. The GitHub source download and the replay ZIP contain the same tracked project files under different directory names. Use the PePoLa packager for archive replay.

Use `shasum -a 256 --check verification/results/inputs.sha256` in the source root. [package.py](package.py) produces archives with stable member order, mode bits and timestamps. It refuses to replace an existing archive. To create kits from the same inputs, first review and save the exact matching `chips.py` report as `verification/results/v0.2.3/chips.json`, then pass its retained directory.

```sh
python3 -B verification/package.py kits --built pepola-out/retained --output pepola-out/new-kits
python3 -B verification/kit_checks.py pepola-out/new-kits --pwsh /path/to/pwsh --build
python3 -B verification/package.py source --output pepola-out/new-source
```

[Kit checks](kit_checks.py) verify the archive inventory, file modes, trusted bytes and recomputed manifest. They run the Mac shell and PowerShell verifiers on disposable copies. Both must accept the intact and restored kits and reject seven changes for the intended reasons. Those changes are a missing program or artwork together with its manifest line, a duplicated or reordered line damaged program or artwork bytes and a changed test identity with the same total. Both kits carry light and dark logos, document icons, the editor extension and optional [platform setup](../integrations/README.md). Their manifests cover 41 Mac and 38 Windows files, including the MIT license and excluding `SHA256SUMS`.

Each verifier compares every suite with [the exact records](kit-suites.jsonl). These include 31 example tests, three scope tests and three boundary tests. It also runs all ten standalone programs and the decoder. `--build` adds a local Mac compile from an extracted kit. Use `--windows-report PATH` as well to compare it to the corresponding Windows run. When comparing against a cross-build plan (`executed: false`), `build_results` keeps the 102-case plan unexecuted, verifies the cross-build inventory and Mac scene reference, and requires Intel CPUID, decoder, driver, compiler SHA-256 and all 16 local build results to match. The [Mac receipt](results/v0.2.3/kits.json) distinguishes local execution from the [Windows receipt](results/v0.2.3/windows-kit.json). The latter wraps the JSON from `.\verify.ps1 -Build` as `verified`, with `tool_version`, `compiler_sha256`, `windows_kit_executed`, the transferred `zip_sha256` and `checked_files` from the manifest. The comparison verifies matching archive and executable identities and identical values, source IDs and steps for each program and optimization.

All distributed archives use fresh output paths. The [shared reader](evidence.py) rejects symbolic links and nonregular outer inputs, checks sizes and reads each requested member with an explicit cap before checking actual length and content. Use trusted local source hashes and the corresponding external archive digests. An internal manifest alone does not establish provenance.

For the **current checkout**, use `python3 -B verification/replay.py` to stage its trusted files, or pass `--archive pepola-out/new-source/PePoLa-0.2.3-source.zip` after creating a matching source archive as above. [Clean replay](replay.py) checks exact names, bytes and file modes against the checkout. It uses a disposable home, empty Cargo and Zig caches and offline Cargo. It cross-checks all 23 saved historical 0.2.3 receipts read-only, including both Intel observations, verifies the four separate Phase 4D follow-up ledgers, rebuilds the current compiler, verifies identical 82-test debug and release inventories across all four Rust harnesses (`main`, `commands`, `native`, `resources`), and runs all 161 companion checks on the isolated Mac copy. It runs all four manual programs (`score`, `fare`, `sample`, `sum4`), example table, eight example suites, the four three-test suites and all 92 `doc` entries (69 forms, 3 standard libraries, 20 diagnostics and 17 limits). It records honestly whether the rebuilt compiler bytes match the archived pre-Phase-5 0.2.3 binary. It repeats the 32,768 length checks and the 32-module and 4,096-number stress tests and compares their case inventory with the saved run. It also checks a correct ordering rule, the counterexample for an inclusive rule, a broken score limit, invalid loan, session reuse, tracing, native preflight, a native Mac result and the Windows image format. Only the separate hardware or hosted-Windows receipts establish Windows execution.

The local `pepola-out/v0.2.3/replay.json` identifies the packaged snapshot, source ZIP, manifest and compiler. For a historical replay use the corresponding checkout and original digests. The original 0.2.2 ZIP predates the Phase 4D documentation refresh. Do not overwrite an earlier archive or relabel its report.

When deliberately updating the source snapshot, `--refresh-manifest` with the source command rewrites the local source hash record. Review changes first. The [historical engineering references](results/references.json), [older embedded report](results/embedded.json) and [original trial replies](results/agent-trial.jsonl) remain preserved under their original scope.
