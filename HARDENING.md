<a href="index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa 0.2.2 | Phase 4 hardening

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
