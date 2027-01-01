<a href="index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa 0.2.3 | Phase 4 hardening

**Local verification · 30 December 2026 · Apple silicon macOS and Intel Windows**

Two large finite vectors exposed two opposite errors in `length`. One calculation trapped even though it should have returned the largest finite value. Another silently returned that value when it should have trapped. The new implementation rounds the length once. **Both computers passed 102 hardware checks, 16 local builds and the same 32,768 length examples.** The scene calculation for `4 0.5` still takes exactly 245 expression entries on both. With 244 available, it stops with `L001`.

For agents the most important change is a check before writing code. The host can now [derive the result of one missing test](verification/README.md#supply-one-required-result) from the requirement alone, or point to the input that needs a decision. A second check [discovers applications that use the edited function](verification/README.md#review-an-edit-from-its-callers). Both work offline. This report records the 0.2.3 Phase 4 hardening baseline; subsequent Phase 5 bounded-resource and Stage 0 0-Compiler work is tracked in the [roadmap](ROADMAP.md) and [0-Compiler guide](docs/0-compiler.md).

[Current tests](verification/README.md) · [What agents could do](docs/phase-4d.md#one-required-result) · [Repeat the checks](#repeat-the-current-checks) · [Previous audit](#earlier-audit)

## Correcting the result at the boundary

The [Windows comparison](verification/results/v0.2.3/windows-control.json) used the 0.2.2 and 0.2.3 compiler kits on the same machine. The first two runs below called `length` directly. Those calls now take seven steps, down from 79. The [two smaller inputs](verification/length.pep) show why doing all the arithmetic in a wider floating-point format and narrowing at the end can still fail.

| Stored input expressed in PePoLa | Required result in 0.2.3 | What the test catches |
|---|---|---|
| `vec3(2.72225918e38,2.04169367e38,0.0)` | `3.40282347e38` | A false overflow in 0.2.2 |
| `vec3(3.4028235e38,1.0e35,0.0)` | `trap.nonfinite` | A missed overflow in 0.2.2 |
| `vec3(12000003.0,16000004.0,0.0)` | `2.0000004e7` | An exact tie at 20,000,005 goes to the even neighbor |
| `vec3(12000003.0,16000004.0,1.0e-45)` | `2.0000006e7` | A contribution too small to survive ordinary summation breaks the tie |

[Try the halfway case](web/play.html?example=length). The [implementation](IMPLEMENTATION.md#rounding-vector-length) uses an exact comparison with a squared midpoint. The [independent calculation](verification/numeric_oracle.py) uses integer square roots and ratios. In each interpreter and each native mode, 28,707 finite results and 4,061 overflow traps matched. The [Mac](verification/results/v0.2.3/norms.json) and [PC](verification/results/v0.2.3/windows-norms.json) also compare ordered result digests. The exercise resets execution state for every vector. It samples the space of triples.

**Compatibility.** Rebuild programs using `geometry`, refresh source IDs and recalculate exact budgets. Existing executables contain their old implementation. A local or directly imported declaration named `hypot3` still wins. The [session checks](verification/results/v0.2.3/incremental.json) add, remove and move such a declaration across a dependency boundary while the entry stays open. K retains its original operators. The new named-module operation requires no reserved word.

## What could pass for the wrong reason

| Failure | Change in this pass | Regression check |
|---|---|---|
| A legal edit silences a symptom and breaks another application | Optional `scope: "all"` discovers callers from resolved function indices, including transitive calls and untaken branches. Recheck each candidate in a private copy. | [Two applications, same-spelled functions, incomplete roots and test-only siblings](verification/test_edits.py) |
| A changed trap or budget looks like the same failure | Cases can require a trap, symbol, path and exact steps. Exhaustion stays unresolved. | [Wrong trap, wrong location and earlier cutoff](verification/test_edits.py) |
| A guessed answer can reward an incorrect program | [Independent rules](verification/witness.py) must justify the answer. Incomplete tables are withheld. The task ID binds the complete input even when the question is shortened. | [Partial tables, contradictory rules, stale answers and question bounds](verification/test_witness.py) |
| A stale or partial reply appears successful | [Shared protocol checks](verification/protocol.py) validate typed totals, identity, transitions, full test inventory and work. Requests are copied before inspection. `preview` reports the submitted expression when the slot is valid. | [Diagnostic paths](verification/test_diagnose.py), [one-expression replies](verification/test_fill.py) and [score contract](verification/test_cap.py) |
| A malformed session line loses its response shape | Overlong lines and invalid UTF-8 emit one terminal `usage` record with exit 2 and zero reuse counts, then end the session. An ordinary invalid command or flag lets later requests run. | [Command tests](tests/commands.rs) and [cold comparisons](verification/incremental.py) |
| Two identical wrong result sets can agree | The ordered inputs and deterministic outputs must also match the trusted plan. Hardware identity, file inventory, both optimization levels and cleanup are checked separately. | [Negative controls](verification/test_evidence.py) alter both sides, omit checks and substitute a second copy of one mode. |
| A file changes between a check and packaging | Freeze the source catalog and check the actual archive bytes. Read a bounded snapshot for checks and digesting. | [Source and kit checks](verification/package.py), [disposable archive tests](verification/test_evidence.py) |
| One test can replace another without changing the total | Compare all ten [suite records](verification/kit-suites.jsonl), including names, results and steps. | [Both Mac verifiers](verification/results/v0.2.3/kits.json) accept intact and restored copies and reject seven damaged variants each. The [Windows kit](verification/results/v0.2.3/windows-kit.json) passed on Intel. |

**One equality error can survive almost every example.** The new [ordering checker](verification/README.md#check-an-ordering-requirement) checks the supported source against one of six requirements across all pairs of unsigned inputs. A regression hides one wrong result at `3000000001,3000000001`. The [tests](verification/test_order.py) find it. Native execution covers selected boundary points. The [guide experiment](docs/phase-4d.md#trying-a-six-row-guide) found that extra examples helped some agents and cost others correct answers. Extra guidance is opt-in.

## Hardware and memory

| Check | Apple M4 Pro | Intel Core i9-14900 |
|---|---|---|
| Rust compiler, command line and native tests | [72 passed](verification/results/v0.2.3/compiler.json) in debug and release | [68 applicable tests passed](verification/results/v0.2.3/windows-tests.json), four Unix-only exclusions |
| [Shared hardware suite](verification/results/v0.2.3/chips.json) | 102/102 | 102/102 plus a [second run](verification/results/v0.2.3/windows-repeat.json) of the same 38-file payload |
| [Independent local builds](verification/results/v0.2.3/kits.json) | Eight entries at two optimization levels | Same 16 results, source IDs and steps |
| Module and storage observations | [1,586 module cases](verification/results/v0.2.3/values.json) in each of three modes and [183 storage cases](verification/results/v0.2.3/storage.json) | [1,769 cases](verification/results/v0.2.3/windows-values.json) in each of two modes, including 181 traps and 490 cutoffs per mode |
| Decoder at each optimization level | 11,276 exact budgets, 11,276 one-short budgets, 60,000 repeats | Same results and work limits |

The checks overlap. The [Mac K oracle](verification/results/v0.2.3/host.json) adds separate arithmetic expectations. The [stress test](verification/results/v0.2.3/stress.json) exercises the 32-module boundary and normalization and interpolation tolerances. Rechecking a stored report never counts as another execution.

[Allocation accounting](verification/results/v0.2.3/allocations.json) found zero outstanding instrumented buffers on nine ordinary or error paths and 16 injected allocation failures. All injected failures returned `H001` with exit 5. Four restricted Mac process checks observed zero leaks. Each Intel decoder's peak grew by 4 KiB during the repeated workload. Neither a peak measurement nor a bounded leak observation proves general leak freedom. Resource management and threads remain [later work](ROADMAP.md#what-comes-next).

| Median peak memory on the Mac | 0.2.0 | 0.2.3 |
|---|---:|---:|
| 512 sequential owners | 112.45 MiB | 4.39 MiB |
| 16 competing edits | 89.14 MiB | 15.91 MiB |
| One session rotating imports | 84.28 MiB | 22.38 MiB |

[Eleven alternating trials](verification/results/v0.2.3/hardening.json) per version include earlier lifetime improvements. The memory comparison starts at 0.2.0. The following iteration comparison starts at 0.2.2.

## Editing speed

| Paired Mac edit loop | 0.2.2 p50 | 0.2.3 p50 | 0.2.2 p95 | 0.2.3 p95 |
|---|---:|---:|---:|---:|
| Launcher, valid check | 10.014 ms | 10.025 ms | 11.227 ms | 11.269 ms |
| Launcher, invalid check | 10.032 ms | 10.036 ms | 11.316 ms | 11.370 ms |
| Launcher, valid run | 10.026 ms | 10.028 ms | 10.333 ms | 10.370 ms |
| Direct compiler, valid check | 2.581 ms | 2.580 ms | 2.823 ms | 2.798 ms |
| Open session, one leaf | 0.338 ms | 0.338 ms | 0.360 ms | 0.360 ms |

The [paired trial](verification/results/v0.2.3/paired-022.json) used 1,000 timed invocations per condition per version on a single 256-function fixture. The session timer starts after writing the edit. It excludes process startup. Both percentiles use nearest rank. The p95 resampling intervals overlap in all five conditions. This experiment does not establish a general speed difference.

## Clean builds and browser checks

A fresh source build on each computer used Rust 1.92.0, offline Cargo and a separate temporary directory. [The Mac replay](verification/replay.py) checks the exact source manifest and member list, rebuilds both test profiles and requires the same compiler bytes as the measurement. On Windows, building from source with `x86_64-pc-windows-gnu` exercises a different path from running the prebuilt Windows kit. It includes the scene through the interpreter and a newly built executable, the two lesson suites and the ordered length corpus.

The [150 companion checks](verification/README.md#review-an-edit-from-its-callers) include an alias changed between inspection and the final decision. The two copies have identical bytes. Changing only the resolved directory must invalidate the decision. The Windows test uses a junction and the Mac test uses a symbolic link. The separate hard-link test runs on both systems.

The [browser parity tests](web/runner.test.mjs) compare the actual generated examples with the desktop compiler. The [browser exercise](web/README.md#check-loading-and-recovery) caught enabled buttons after a failed Firefox reload and a version warning that could disappear on the next edit. Both corrections passed on Chrome, Firefox and WebKit on the Mac. The build rejected a real 0.2.2 browser compiler. We checked the new lessons offline and rechecked the existing examples, worker cancellation, Unicode selection and trace ownership. Layout checks covered 16 pages at 11 combinations of size, color scheme and text scaling in each engine. This tests browser rendering on the Mac, including narrow viewports.

## Repeat the current checks

```sh
./pepola --version
./pepola test verification/strict.pep --json
python3 -B verification/order.py verification/strict.pep --relation greater --native
./pepola test verification/length.pep --json
./pepola run verification/length.pep 0.0
./pepola run verification/length.pep 1.0e-45
./pepola run examples/scene 4 0.5 --json
python3 -B verification/norms.py
python3 -B verification/decisions.py
python3 -B -m unittest discover -s verification -p 'test_*.py'
```

The [verification guide](verification/README.md) gives the remaining compiler, archive and hardware commands. The [decision study](docs/phase-4d.md#one-required-result) records the difference between a verified requirement and a plausible reply. The [current roadmap](ROADMAP.md) keeps the programming language independent of any model.

## Earlier audit

**Historical record.** The remainder of this page describes 0.2.2, including the 43 decisions about 0.2.1. Counts, paths, timings and compiler behavior in this section belong to that version. Use the current results above for 0.2.3.

**30 December 2026 · Local build · Apple M4 Pro and Intel Core i9-14900**

PePoLa passed **102 of 102 hardware checks on each computer**. Each computer also compiled and ran 16 programs locally. The 0.2.1 audit identified real errors in number handling, module resolution and Windows output. It also raised questions about design limits and gaps in our tests. All 43 items have an outcome below. This report closes the 0.2.2 corrective work for Phases 4A–4C. The later [Phase 4D work](docs/phase-4d.md) has separate tests and a separate decision record.

[Run the language](README.md) · [Language manual](LANGUAGE.md) · [Verification instructions](verification/README.md) · [Next phases](ROADMAP.md)

## What changes for a program or an agent

- Unrelated modules can reuse a private spelling. A module must import a name directly to use it. If two imports supply the same name, the use needs disambiguation. Select a particular function in tools with `--entry module::function`. The [manual](LANGUAGE.md#files-and-packages) describes the special case for a root named like a library.
- Recheck saved programs. Refresh `source_id` and inspect the selected slot before editing. A view read has mode `view`. Recalculate exact budgets when calling the changed libraries. Already compiled executables retain their original code.
- Use `check --native` before a native build. It checks the reachable code and generates hosted C in memory. A successful check leaves the external compiler, linker and output path to be tested by `build`.
- Windows native standard output and diagnostics use LF. Both the interpreter and the compiled scene still return `vec3(5.0,2.0,1.0)` in 245 steps on each CPU.

## Before and after

The [Mac comparison](verification/results/corrective.json) uses both compiler versions on the same inputs. The [Windows comparison](verification/results/windows-control.json) ran both compilers on the Intel PC with Zig 0.15.2.

| Observation | 0.2.1 | 0.2.2 |
|---|---|---|
| Two siblings with their own `helper` and `state` | Rejected with `N001` | Returned `19` |
| Declaration conflicting with a direct import | Blamed `std/math.pep` | Points to `main.pep` |
| Repeat session with local and embedded `std/math.pep` | 0 parses reused | 2 parses reused |
| Inspect a redirected descriptor | `V001` | Accepted |
| Native cells for a large view length | 12,291 | 8,195 |
| `lerp(-2.0e38,2.0e38,0.5)` | `trap.nonfinite` | `0.0` |
| `lerp(33554432.0,1.0,1.0)` | `0.0` | `1.0` |
| Length of a single axis of `1.0e20` | `trap.nonfinite` | `1.00000002e20` |
| Normalize the positive x-axis at `1.0e-23` | `none` | Unit x-axis |
| Normalize it at `2.7e-23` and `4.5e-23` | x was about 0.721 and 1.202 | x was exactly 1 in both |
| Windows build in a folder with spaces | Successful | Successful |
| Windows output path ending in `\.` | Exit 0, created a file | Exit 2, no file |
| Windows native JSON line ending | CRLF | LF, exact byte match |

An axis with magnitude 41 also normalized to exactly 1. The zero vector still returns `none`. The largest observed deviation from unit length among the [multi-axis checks](verification/results/values.json) was about 0.00000003. The library still uses binary32. The exact length of a vector can exceed its finite range.

## Audit decisions

The IDs correspond to the 30 December review of 0.2.1. They carry the original priorities. Each entry distinguishes a correction, an evidence gap or an intentional rule. The evidence covers the two named computers.

### High priority

| Audit outcome | Evidence and scope |
|---|---|
| **H1** · Fixed module collisions | [Resolution](src/link.rs) distinguishes declarations by module. [Native tests](tests/native.rs) cover distinct types and same-named tests. A direct conflict is still an error. |
| **H2** · Build failure did not reproduce | The original Windows compiler built the scene from a folder with spaces. We retained canonical paths. The [new Windows kit](verification/results/windows-kit.json) also built eight entries at both optimization levels. Other path lengths and drivers remain untested. |
| **H3** · Strengthened the numeric test | The [oracle](verification/numeric_oracle.py) uses exact ratios and midpoint checks for 294 grid cases. It checks the decimal spelling including `0.0` for negative zero and `1.00195312` for the rounding tie. |

### Medium priority

| Audit outcome | Evidence and scope |
|---|---|
| **M1** · Fixed root and library identity | A root named `math` can load embedded `math` through a helper. The [header tests](src/tests.rs) reject `fn`, `module`, `use`, `enum` and `struct` as module names. |
| **M2** · Corrected error location | A local function or type that conflicts with a direct import now points at the editable declaration. [Comparison](verification/results/corrective.json) |
| **M3** · Fixed visibility checks | Only visible declarations participate in call and constructor checks. An indirect dependency no longer supplies a hidden signature for a local spelling. [Resolver](src/resolve.rs) |
| **M4** · Removed redundant view copies | [Native lowering](src/module_c.rs) saved a 4,096-word copy in the length case. Reads still cost one node. A changing index preserves the earlier value. [Snapshot](verification/boundaries.pep) returns `some(10)` in 12 steps. |
| **M5** · Kept limits and added a preflight | [Boundary checks](verification/results/corrective.json) accept 63 nested bindings and reject 64 in this fixture. The 1,100 assignments run in 4,448 steps. `check --native` reports the 4,096-node ceiling in advance. |
| **M6** · Corrected output validation | Both trailing `/.` and `\.` are rejected. The [Intel control](verification/results/windows-control.json) checked the exit code and absence of an unintended file. |
| **M7** · Adjusted host link flags | The [build driver](src/build.rs) requests Shell32 on Windows and the math library on non-Apple Unix hosts. Additional Unix systems and Windows ARM64 have no hardware result here. |
| **M8** · Fixed stream revalidation | [Descriptor and FIFO tests](verification/corrective.py) use one read and still check disk imports. On broken source `fix` labels the raw entry and the checked proposal [separately](LANGUAGE.md#editing-with-an-agent). |
| **M9** · Fixed Windows line endings | Native streams use [binary mode](native/arguments.c). The receiver checks raw bytes before decoding JSON. A parsed-value comparison alone missed the old CRLF difference. |
| **M10** · Corrected interpolation | [Math](stdlib/math.pep) returns exact endpoints, avoids an overflowing difference across opposite signs and bounds results between the endpoints for fractions from zero to one. Extrapolation can trap. |
| **M11** · Corrected vector scaling | [Geometry](stdlib/geometry.pep) scales first, then divides by the scaled length. [Tests](verification/values.py) cover zero, 16 axis directions, mixed axes and lengths beyond the representable range. |
| **M12** · Fixed launcher lookup | Direct paths, links and name lookup are covered by [six alternate invocations](verification/results/launcher.json). |
| **M13** · Recovered unreadable cache state | The [launcher](pepola) rebuilds on failed reads. Tests include unreadable inputs, a digest read failure and four damaged stamps. |
| **M14** · Serialized cold publication | Three concurrent callers required one Cargo build. [Interruption tests](verification/results/launcher.json) saw a failed publication stop, followed by recovery. The binary and stamp still need separate filesystem operations. |
| **M15** · Improved Windows test reliability | [Transport](verification/chips.py) checks transfer locations and preserves failure diagnostics. The [receiver](verification/chips.ps1) drains both pipes concurrently, bounds waits and uses byte streams. Remote execution still requires matching SSH and SFTP homes, compatible console support and permission to run the script. |
| **M16** · Strengthened executable checks | The [hardware suite](verification/chips.py) checks executable layout and entry points. [Controls](verification/results/hardening.json) include short files, incomplete headers and wrong targets. |
| **M17** · Made incomplete comparisons fail | Cross and PC modes require a Windows compiler. Omitting it returned exit 2. A [complete hardware result](verification/results/chips.json) includes 26 compiler invocations. |
| **M18** · Expanded native comparisons | [New cases](verification/boundaries.pep) cover bytes, byte arrays, widening, wrapping, float conversion, optional and unit inputs, and signed and float equality. They ran on [both CPUs](verification/results/windows-values.json). |
| **M19** · Added explicit archive bounds | The [shared reader](verification/evidence.py) checks outer and member sizes and caps reads. [Controls](verification/results/corrective.json) check the exact boundary, oversized inputs, a link and a directory. No unlimited expansion was demonstrated on the original runtime. |
| **M20** · Corrected arithmetic help | [Offline help](src/guide.rs) explains signed division overflow and nonfinite float results. [Command tests](tests/commands.rs) check the text. |
| **M21** · Corrected ABI instructions | A site is a byte offset in the whole canonical K source. Inspect the callee too. [At both optimization levels](verification/results/host.json), site 60 mapped to `smaller`, original bytes 68 through 75. |

### Lower priority

| Audit outcome | Evidence and scope |
|---|---|
| **L1** · Preserved diagnostic categories | The [manual](LANGUAGE.md#limits) distinguishes malformed literals, form errors and type errors from capacity or fuel exhaustion. Agents should read the stage and code. |
| **L2** · Separated parse cache keys | The [loader](src/package.rs) distinguishes embedded and local sources sharing a display path. Both parses were reused on the second check. |
| **L3** · Checked opened imports | The [loader](src/package.rs) checks the actual file handle. It prevents following a sibling leaf link on the Mac, checks device and inode there and rejects Windows reparse points. This does not lock the whole directory tree. |
| **L4** · Unified constructor spacing | The [two execution paths](tests/native.rs) accept spaces around parentheses and inside wrapped integers. Invalid forms still return exit 2. |
| **L5** · Fixed forward-reference guidance | [Named types](src/data.rs) distinguish a type declared later from a type that was never declared. Define each field type before using it. |
| **L6** · Fixed mode selection | The [parser](src/syntax.rs) checks an entire `module` token and uses the same whitespace rules as the lexer. A longer identifier or initial form feed cannot select module mode. |
| **L7** · Fixed session framing | [Tests](tests/commands.rs) cover a bare final CR, the 65,535-byte limit, startup flag placement, `--` and one explicit JSON option per request. |
| **L8** · Corrected CLI streams | A stray `--trace` cannot turn unrelated commands into JSON. A startup response that cannot be written reports host exit 5. [CLI](src/main.rs) |
| **L9** · Preserved build metadata | The [build cache](src/build.rs) reuses original Unix permissions. An empty `ZIG` uses the normal lookup. The legacy object targets have no new hardware qualification. |
| **L10** · Improved truncated image diagnostics | [Image checks](src/images.rs) recognize short headers as invalid output. The [build tests](verification/results/hardening.json) require that no file be published. |
| **L11** · Flushed both output streams | The [native host](native/arguments.c) checks both flush results. [Closed-pipe tests](tests/native.rs) require exit 5 on the Mac. |
| **L12** · Skipped the empty copy | [Text concatenation](native/module.c) avoids the second copy for an empty suffix. This simplifies the full 255-byte boundary. The audit did not demonstrate a failed result. |
| **L13** · Documented the clamp precondition | `doc math` and the [library manual](LANGUAGE.md#embedded-modules) require ordered bounds. Callers must check them. No new behavior is promised for inverted bounds. |
| **L14** · Added cache maintenance | Cold builds can prune recognized unused images older than seven days. The [launcher requirements](IMPLEMENTATION.md#local-build-reuse) include `test -ef` and a lock utility. There is no hard quota. |
| **L15** · Enforced exit classes | [Value checks](verification/values.py) independently require exit 2 for input errors, 3 for traps and 4 for exhaustion, as well as matching diagnostics. |
| **L16** · Matched kit checks | The [shell](verification/verify.sh) and [PowerShell](verification/verify.ps1) scripts check test counts, source IDs, standalone results and the decoder. [Damage controls](verification/results/kits.json) also check the manifests and artwork. |
| **L17** · Corrected test harnesses | The [host checks](verification/host.py) refresh the compiler and check the ABI. Tests check complete results, live and peak allocations, fixture cleanup and optimized C assertions. [Native tests](tests/native.rs) |
| **L18** · Linked evidence to the build | [Replay](verification/replay.py) checks 21 current JSON receipts against compiler hashes. Older research and raw replies remain historical. Local output folders have a version index and prior archives are intact. |
| **L19** · Aligned reference and help | Plain `doc` includes limits. The [manual](LANGUAGE.md) and [implementation guide](IMPLEMENTATION.md) explain legacy selectors, frozen research, `set`, `edit`, Zig lookup and source changes during `fix`. |

## Correctness and memory

| Check | Mac | Intel Windows |
|---|---|---|
| [CPU suite](verification/results/chips.json) | 102/102 | 102/102, repeated with the same 38-file payload |
| [Rust tests](verification/results/compiler.json) | 68/68 in debug and release | [64/64 applicable tests](verification/results/windows-tests.json) using cross-built harnesses on the PC |
| [Local builds from extracted kits](verification/results/kits.json) | 8 entries at two optimization levels | Same 16 source IDs, results and step counts |
| [Module comparisons](verification/results/values.json) | 1,426 per mode at `-O0`, `-O2` and with sanitizers | [1,426 per mode](verification/results/windows-values.json) at `-O0` and `-O2` |
| [Storage comparisons](verification/results/storage.json) | 183 per mode, same three builds | 183 per mode, same two builds |

The 102 checks comprise 26 compiler commands, 74 standalone runs and two native decoder processes. Each decoder checked 11,276 inputs at the exact budget and one step short, then made 60,000 repeat calls. The separate local builds address a gap in the original suite. Four Unix-only Rust tests cover descriptor input, invalid argument encoding and two broken pipes. The Windows harnesses ran on the Intel PC without a local Rust installation.

The additional 3,218 Intel comparisons checked 923 successes, 27 input errors, 169 traps and 490 budget cutoffs per optimization level. The [Mac K oracle](verification/results/host.json) separately checked 524,288 byte cases, 17,952 word cases and 47 CLI results per level. These workloads overlap. Adding them would overstate coverage.

The [Mac stress run](verification/results/stress.json) checked 4,096 additional numeric inputs against independent bounds and compared every result with optimized native code. In a 32-module package, all 31 siblings could declare their own `helper`, `state` and `test_ok`. The sum went from 775 to 806 across 31 edits with unchanged timestamps. After rejecting a 33rd module, the same session recovered with reversed import order and returned 806 again.

The native storage test fills exactly 1,048,576 cells (4 MiB). Each computer exercised the 85-function chain at 171 budgets. One additional word causes native generation to fail before publication. The 512-owner workload still uses 12,594 cells.

| Mac workload | 0.2.0 peak | 0.2.2 peak | Reduction |
|---|---:|---:|---:|
| 512 sequential owners | 112.47 MiB | 4.38 MiB | 96.1% |
| 16 competing edits | 89.16 MiB | 15.98 MiB | 82.1% |
| One session rotating imports | 83.94 MiB | 22.47 MiB | 73.2% |

These are median peak resident sizes across [seven alternating trials](verification/results/hardening.json) per revision on the Mac. The baseline for this table is **0.2.0**. The figures include earlier lifetime improvements. They do not isolate the effect of 0.2.2.

The [allocation tests](verification/results/allocations.json) finished with zero live instrumented buffers on 25 paths, including 16 forced failures. Four restricted Mac leak checks observed no leaks. This leaves library internals, other programs and broader resource lifetimes unproven. General resource ownership is [future work](ROADMAP.md#what-comes-next).

## Iteration and agent usability

| Mac edit loop | 0.2.1 median | 0.2.2 median | 0.2.1 p95 | 0.2.2 p95 |
|---|---:|---:|---:|---:|
| Launcher, valid check | 9.805 ms | 10.091 ms | 12.261 ms | 12.653 ms |
| Launcher, invalid check | 9.829 ms | 10.128 ms | 11.955 ms | 12.303 ms |
| Launcher, valid run | 9.763 ms | 10.052 ms | 12.386 ms | 12.711 ms |
| Compiler directly, valid check | 2.595 ms | 2.595 ms | 3.531 ms | 3.515 ms |
| Open session, one edited leaf | 0.320 ms | 0.327 ms | 0.345 ms | 0.352 ms |

The [paired 0.2.1 comparison](verification/results/paired-021.json) alternated order for 1,000 samples per condition per version. The warm launcher added about **0.29 ms** to the median valid check. Direct checks were nearly unchanged. An open session remained the fastest measured edit loop. Its timer excludes starting the process and writing the edit. The [separate 0.2.0 comparison](verification/results/paired.json) and [standalone measurements](verification/README.md#iteration-time) used different runs.

[Candidate selection](verification/results/agents.json) picked the unique passing edit in every ordering of eight authored tasks (48/48 checks). The [adoption review](docs/agent-adoption.md#selection-versus-independent-generation) found that a host using the same slots, alternatives and answers also matched all 48 decisions with `preview` and `run` alone. A missing assertion can reward a wrong edit. The [buffer](docs/agent-adoption.md#when-leaving-the-original-alone-is-better) and [scene](docs/agent-adoption.md#where-the-caller-disappears) cases show separate limits in test coverage and caller scope.

Archived responses passed three of eight original menus. Two guide texts changed, leaving one pass among six unchanged prompts. This is a subset of the same saved replies. This archived replay required no fresh inference. The [subsequent comparison](docs/phase-4d.md#first-blind-comparison) uses new local responses and distinguishes independent repairs, supplied locations and authored choices.

## Repeat the checks

From the source root on the Mac, run these with the local compiler.

```sh
./pepola check examples/scene --native --json
./pepola test verification/boundaries.pep --json
./pepola run verification/boundaries.pep --entry blend --json -- -2.0e38 2.0e38 0.5
./pepola run verification/boundaries.pep --entry norm --json 'vec3(2.7e-23,0.0,0.0)'
./pepola run verification/scopes.pep 3 1 --fuel 82 --json
./pepola run verification/scopes.pep 3 1 --fuel 81 --json
```

The preflight succeeds. All three boundary tests pass. The numeric results are `0.0` and `some(vec3(1.0,0.0,0.0))`. The 82-step run returns `snapshot(list(1,2),list(1,42),"edited")`. The 81-step run deliberately fails with `L001` and exit 4. In the extracted kits use `checks/` for the two regression files.

The [verification guide](verification/README.md#archive-checks) explains how to replay a clean source build and check the runtime kits. The local `pepola-out/v0.2.2` directory holds four archives, `SHA256SUMS`, `replay.json` and the Intel observations. That source ZIP preserves the reader and 0.2.1 assessment as packaged. The [current assessment](docs/agent-adoption.md) and [research guide](RESEARCH.md) include later documentation work. The compiler and recorded receipts are unchanged.
