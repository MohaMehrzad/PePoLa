<a href="index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa toolchain and native interfaces

[Run PePoLa](README.md) · [Language manual](LANGUAGE.md) · [Verification](verification/README.md) · [Phase 4 hardening](HARDENING.md) · [Current roadmap](ROADMAP.md)

Version 0.2.3 supports the original K core and the named module language. The compiler uses Rust 2024, forbids unsafe Rust and has no third-party Rust dependencies. It emits C11 and builds ordinary executables for the selected operating system. Compiled programs require neither a model nor a virtual machine.

The [adoption review](docs/agent-adoption.md) tests what this interface tells an agent. [Phase 4D](docs/phase-4d.md) adds optional host tools around the existing commands. Its evidence and JSON requests are separate from the 0.2.3 compiler protocol.

## Execution paths

```text
source bytes and direct imports
  → parse raw spans and print canonical spans
  → validate definitions, forms, bindings and the acyclic call graph
  → check types, assignment, ownership and all possible branches
      → explicit-stack interpreter → value, first trap or exhausted budget
      → sequenced C11 → Apple Clang or Zig cc → native executable
```

The interpreter and generator share the front end. They implement control flow, arithmetic, tags and step accounting separately. Agreement can expose a lowering error. Negative examples, independent arithmetic and frame calculations and code review check behavior that both routes could get wrong together.

| Responsibility | Files | Invariant |
|---|---|---|
| Grammar and packages | [syntax](src/syntax.rs), [package](src/package.rs), [module names](src/link.rs), [data](src/data.rs) | Keep original and printed spans. Load the declared graph once. Bind functions and nominal types in their defining modules. |
| Binding and typing | [resolve](src/resolve.rs), [check](src/check.rs), [module checks](src/check_data.rs) | Resolve lexical scopes, call cycles, type layouts and ownership on every arm. |
| Reference execution | [values](src/value.rs), [inputs](src/inputs.rs), [evaluator](src/eval.rs), [module values](src/eval_data.rs), [resources](src/resources.rs) | Give calls their own frames. Evaluate only the selected branch. Enforce bounded `byte_buf` quotas, capability-slot files, double-failure merging, and abort vs. supervisor reclamation. |
| Agent commands | [CLI](src/cli.rs), [editor](src/editor.rs), [repair](src/repair.rs), [guide](src/guide.rs), [diagnostics](src/report.rs) | Check the entire candidate and preserve typing mode. Do not write proposed edits. |
| Native lowering | [K](src/codegen.rs), [modules](src/module_c.rs), [K runtime](native/runtime.c), [module runtime](native/module.c), [resource runtime](native/resources.c) | Sequence operands, copy arguments before a new call, emit `PP_HAS_RESOURCES` only when needed, and report the first reached failure. |
| Reuse and publication | [session](src/session.rs), [builder](src/build.rs) | Recheck changed facts and publish only to a new name. |

### Module identity

The loader checks declarations within each module before resolving shared spellings. A local declaration conflicting with a direct import is diagnosed at that declaration. Among sibling modules, a shared name gets a module-qualified internal key. A reference resolves against its own module and its direct imports before the checker looks at arity or payloads. Multiple matching imports are ambiguous at the use. Imported types register before layout so a forward field reference gets a different message from an unknown type.

`inspect --entry module::function` can select any loaded function. A local root named like a standard library always uses `root::math`, `root::strings` or `root::geometry` as its qualifier. This keeps a saved selector stable when imports change. Use `embedded` and `module_source_id` with `file` in tool output. A local file and an embedded library can both display `std/math.pep`. The parse cache keys them separately by origin and name.

For `hypot3`, the linker tries the ordinary visible declaration set before selecting the built-in operation. Function and constructor names can shadow the operation. The fallback has a distinct internal identity. Adding or removing a visible declaration invalidates reuse of checked resolutions. The [session checks](verification/results/v0.2.3/incremental.json) cover direct, removed and transitive declarations.

### Local build reuse

The [launcher](pepola) checks a manifest covering the compiler executable, Rust sources, C templates, header, embedded `stdlib/*.pep`, Cargo manifest and lockfile. It uses `sha256sum` or `shasum`. A warm start requires both an exact manifest match and a link to the same executable. File timestamps alone cannot select a cached build.

For a rebuild, the launcher copies the compiler inputs to a fresh directory and compares that snapshot with the original manifest. It asks [rustc for the host](https://doc.rust-lang.org/1.92.0/rustc/command-line-arguments/print-options.html) and invokes [Cargo](https://doc.rust-lang.org/1.92.0/cargo/commands/cargo-build.html) offline with a locked dependency set, explicit host and private target directory. It checks for edits again after compilation. Without a SHA tool it builds on every invocation and compares the source bytes before publishing. A checksum in this fallback is only a lookup hint.

The source launcher resolves symbolic links before locating the project. Missing or unreadable cache state takes the rebuild path. A cold publisher uses `lockf` on the Mac or `flock` where available, then checks again in case another process just finished. It links the verified image under `target/.pepola-images`, replaces the public binary and stamp separately and checks both before launching the image. A mismatch stops the launch or triggers a rebuild. An interrupted publisher cannot designate an unchecked binary as current.

This workflow uses local hard links, a shell with `test -ef` and a supported lock command. It does not promise portability to every POSIX shell. On a cold build the launcher may prune recognized, single-link cache files whose access and modification ages both exceed seven days. That is best-effort maintenance with no hard disk quota.

The checkout, build tools and local cache are trusted. A digest detects changes. Someone able to replace the files and their manifest can change the result. Rebuild after a toolchain or environment change. Running `target/release/pepola` directly skips these checks. The compiler uses a nonempty `ZIG` or searches for `zig` on `PATH`. If both are absent, the source launcher also checks `$HOME/Library/Caches/PePoLa/tools-0.1.0/ziglang/zig`. Each command reads the current PePoLa program.

### Live sessions

A session resolves the original file or directory argument anew for each request and compares full bytes for cached parses. On each request it reloads the graph, resolves names and checks signatures, module identities, origins, import edges and type definitions. A changed interface discards all checked bodies. Within a compatible graph, a raw body including its source locations must equal the previous one for reuse. Even a whitespace change can invalidate later positions. The parser and checker share immutable expression bodies within a process. Failed compilations leave the last successful checked snapshot intact. A one-shot command keeps no parse cache. A session keeps only reachable parses after success. Even across failed loads the parse cache holds at most 32 files and 256 KiB of raw input. Allocated trees, the last checked program and native artifacts have separate costs.

The checker walks reverse call edges from every changed body, including calls in unselected branches. Only previous successful pure tests outside this set can be reused; tests declaring `!{io}` or `!{cancel}` are never cached across session requests. Reuse still consumes the original number of logical steps. A test whose cached cost exceeds the remaining budget runs again to locate the exact interruption. Failed tests are never cached. These rules apply even with an intervening `check` between a dependency edit and `test`.

A session remembers at most one binary up to 8 MiB for an exact match of generated C, target and optimization. It retains the bytes and, on Unix, the original permission bits. Reuse publishes to a fresh path and never copies a user-modified output. Restart after a compiler or environment change. Changed generated C still triggers whole-translation-unit recompilation. Caches end with the process.

Malformed request bytes and requests over 65,535 bytes get one terminal JSON record with `exit` and `reused`. Their reuse counters are zero. Ordinary commands with invalid flags are recoverable. A failure to write the reply can still prevent delivery.

### Agent assistance

`doc` serves local rules, compiler limits, error help and the exact embedded library sources. Type mismatches expose `expected_type` and `actual_type` when known. `fix` uses typed mismatch data and a bounded set of possible local repairs. Only candidates passing a fresh whole-program check appear in `suggestions`. A unique candidate leaves the original whitespace outside its edit unchanged. Spelling corrections use the same declarations and imported bytes that produced the diagnostic. A delimiter repair may be the first parseable source. In that case the checker retains the dependencies of the successful correction. Changed inputs suppress stale suggestions.

`choose` checks all test signatures before comparing alternatives. Each proposal uses the original imported bytes. It retains the first passing source and discards it on a second pass. Every alternative receives a verdict. One candidate wins only if its full suite passes, execution reaches the selected expression, all comparisons finish, and every other candidate is ineligible. Tests may still omit requirements.

Before reporting an edit, `choose`, `preview`, `inspect` and a valid-input `fix` compare regular file bytes and local imports again. A mismatch returns `V001`. On invalid input, changed bytes suppress stale repair suggestions. One-shot stdin, descriptors and nonregular inputs use the bytes already read. Local dependencies are still checked. Sessions require repeatable inputs. Imported siblings must be regular files. On macOS the loader uses nonblocking, no-follow opens and compares the device and inode with the opened handle. On Windows it opens the reparse point itself and rejects reparse attributes. These checks cannot make concurrent filesystem edits transactional.

### Rounding vector length

The [interpreter](src/eval_data.rs) and [native code](native/module.c) square the three finite binary32 inputs exactly in binary64. They use the square root of the approximate sum to find a candidate and check both adjacent midpoints against the exact sum. At the top of the range the next mathematical value is 2^128. A tie there rounds out of range. Zero returns positive zero.

For descending squares `a ≥ b ≥ c`, compare `a + b + c` with the squared midpoint `t`. A square needs at most 48 significant bits and `t` at most 50. Reject values outside `[a,3a]` first. Inside this range `t − a` is exact in binary64. If the remainder lies between `b` and `2b`, the second subtraction is also exact. Compare `c` with the remaining difference. This preserves even a tiny tie breaker. An [independent rational calculation](verification/numeric_oracle.py) checks both implementations. These bounds assume the normal target floating-point environment with gradual underflow.

## Original K program rules

The running K rules apply to files starting with `fn`. The [research K tables](docs/kernel.md) record the original paper rules. The running compiler’s limits, diagnostics and trap names on this page take precedence. K files have ASCII tokens, no comments, an explicit return type and one expression per function. Parameters and locals have unique names within each function. No binding shadows a function. Forward calls are allowed. Even a cycle in an unused branch is rejected.

- A decimal is `u32`. Use `u8(3)` for a byte in source and `widen(b)` to convert a byte to a word. `add`, `sub` and `mul` check the unsigned range. `wrap_add` requests modular addition. Zero divisors trap in `div` and `rem`.
- `array(u8,N)` is supplied by the caller. `at(a,i)` returns `option(u8)` without narrowing the index. `len(a)` returns a word. There are no array literals in a K body.
- `if`, `opt` and `res` evaluate the selector once. `let` always evaluates its initializer. `fold(n,i,a,seed,step)` evaluates the count and seed once, then binds a zero-based index and accumulator only in the step.
- Bare `none`, `ok` with a payload and `err` with a payload need a known target type. In a synthesizing position, `some(x)` requires that `x` synthesize its own type. A later branch or use cannot retroactively supply that type.
- Inputs to the command line are a separate value notation. A byte can be supplied as `7` or `u8(7)`. Array elements are plain decimal bytes. Tags must include their whole active payload. Decimal signs, leading zeroes and values outside the selected width fail before execution.

### Limits and accounting

| Limit | Behavior |
|---|---|
| 65,535 input bytes and 65,535 printed bytes | The reader takes at most one byte past the input limit. The canonical form ends each declaration with LF. |
| 64-byte names, 64 parameters, 64 open delimiters, depth 64 | Apply depth to normalized expressions, declared types and inferred types. A byte literal counts once. A binding name occupies a path position without adding an expression level. |
| Fixed arrays of 0 through 65,535 bytes | Data is immutable. Empty arrays allow no successful element lookup. |
| 1,000,000 default entries | `--fuel N` accepts a canonical decimal from 0 to 4,294,967,295. Each top-level run starts inside the entry body. The test driver shares one budget across the suite. |
| 1,024 trace events | If additional events occur, append one `truncated` record. Evaluation continues within its fuel. |
| 4 MiB per full node listing or slot description | Return a limit failure instead of silently omitting constraints. |
| 128 active functions and 4,096 expression nodes in native generation | Count the longest static call path including the entry and all nodes of reachable functions, with each function counted once. All declarations still pass through the checker. The reference evaluator has no corresponding native code-size cutoff. |

Charge on entry to every evaluated expression. A user call pays for the call node, argument expressions and callee body. Skip binder labels. If the budget is zero before the next entry, return `L001` there. If the final operand took the last unit, the parent operation can still return or trap. For `div(1,0)`, two units exhaust at `[1]` and three trap at `[]`. These units measure language work. Physical time, compiler resources, memory and stack depth require separate budgets.

### Diagnostics and traces

All data commands accept `--json`. Each top-level result has `v`, `tool_version` and `ok`. A complete source read adds a `source_id`. A direct `doc` query has no source. Successful runs also have `symbol`, `type`, `value` and `steps`. Values are strings in PePoLa's external notation, including lists and tags. An `err(...)` value is a regular return.

For K, `source_id` combines the raw byte count and a 64-bit [FNV-1a](https://www.rfc-editor.org/rfc/rfc9923.html) fingerprint. It helps correlate files, diagnostics, traces and builds. Different raw whitespace can change it. Collisions are possible. It supplies no authentication, transaction history, edit lock or publication guarantee. Errors before a full read can omit it. A standalone executable has its compiled source label even on bad flags.

A checked module uses an `m-` label over loaded file bytes, each preceded by its little-endian 32-bit length in first-visit order. A failure before full package checking can carry the raw root label. For a repair, `fix --json` retains that label for the broken original and gives the checked candidate its own `edit.result_id`. The candidate becomes the current identity only after applying and checking those bytes with the same dependencies. Use `inspect FILE --entry NAME --json` to locate the symbol of a compiled diagnostic in its own module.

| Exit | Code or result | Meaning |
|---|---|---|
| 0 | `ok` | Command succeeded. |
| 1 | `P001`, `S001`, `N001`, `T001` | Syntax, structural form, name or cycle, type or literal rejection. |
| 1 | `M001`, `R001`, `E001`, `E002`, `V002` | Invalid imports, ownership errors (with `moved_at` on use-after-move), undeclared effects, target-unsupported effects or unresolved candidate choice. |
| 1 | `FMT001`, `V001` or failed tests | Noncanonical input, stale or absent slot, or a completed suite with failures. |
| 2 | `usage`, `input` | Command, entry, test shape or supplied value is invalid. |
| 3 | `trap.overflow`, `trap.divide_zero` | The selected operation trapped. |
| 3 | `trap.domain`, `trap.nonfinite`, `trap.capacity` | Negative square root, nonfinite float or text overflow. |
| 4 | `L001` | An intake, structural, inspection, execution or target budget was exceeded. |
| 5 | `H001` or output failure | Host I/O, compilation or publication failed. A broken output sink can prevent a diagnostic. |

`span` counts bytes in canonical source. `source_span` counts bytes in the original input. Both use zero-based half-open ranges. Line and column, where present, are one-based in raw source. Columns count bytes. `path` counts child arguments from zero including binder positions. A binder has no expression slot. The decimal in `u8(7)` is data. `[]` addresses the function body.

Reference `run --trace` writes JSON Lines to standard error. An `enter` event spends one step. `branch` gives the chosen argument index. `iteration` gives the zero-based loop index. `call` and `return` identify caller site and callee. A failing child aborts the call before a return event. Pair `--trace` with `--json` to keep the terminal diagnostic on standard output. Without `--json` the final error joins the structured trace on standard error.

`test` validates every `test_*` signature first. A returned `false` or trap fails that test. A suite that exhausts reports completed rows, total steps, interrupted test, inner location and count yet to start. It cannot report a pass.

### Agent editing

`inspect --path` shows the current expression, immediate parent, expected type, incoming mode, visible local values and effects. Use `inspect FILE --json` separately for signatures and the index-aligned `functions` array. Each `calls` list contains sorted, unique indices into this same array. `unit` indexes the modules in the matching `check` result, or is null in K. Recompute indices when the graph changes. In `preview`, `--before` must be the exact canonical subtree. An optional `--base` compares the loaded source label. The candidate must parse in isolation, satisfy the replacement slot's type and incoming mode, and pass all whole-package checks. Even a change to an unused initializer cannot silently alter the slot type.

A successful preview prints a complete canonical candidate. With JSON, `base` labels the original and `source_id` labels the proposed source. The response also echoes `submitted`. Replacement failures after slot validation retain the original `base`, `requested_symbol`, `requested_path` and `submitted`, independently of any diagnostic location. A parse error within the proposed expression uses `<expression>`. An error after substitution uses `<preview>`. The tool never modifies the working file. Run independent tests on the candidate before adopting it. A type-correct edit can still give the wrong answer.

### The scope of an edit

The [slot check](src/cli.rs#L788) accepts a replacement only for a function owned by the selected entry. A qualified inspection can locate an imported function. Editing it requires opening the dependency itself, which loads its dependencies but omits callers outside that graph. Session test invalidation within a loaded graph and validation of a separately opened dependency solve different problems.

For example, a replacement in [motion](examples/scene/motion.pep) can pass the type checker and native generation while breaking [scene](examples/scene/main.pep). The host must keep the original project layout, check the candidate from the application root, test the callers and compare the exact inputs before using a proposal. The [current manual](LANGUAGE.md#editing-an-imported-file) gives the procedure.

[Diagnosis](verification/README.md#start-with-a-symptom) runs the declared caller in an isolated copy. It connects each observed call and entered expression to a compiler-resolved symbol. A focus request must match the earlier project and public obligations, identify a visited path and resolve to a local file. Its inspection uses the time left in the diagnostic budget. The [score contract checker](verification/README.md#check-the-full-score-contract) separately verifies a restricted typed body using intervals of unsigned inputs.

The optional [review companion](verification/README.md#review-an-edit-from-its-callers) uses the existing compiler to locate the same expression in the edited module and each declared caller. It verifies the formatted preview against a single raw-byte replacement in a temporary project, then checks the caller suites and independent cases. Its base digest covers the declared sources, tool and settings. A final recheck detects changes to those inputs. It offers no atomic publication or write lock. See [how the report limits each claim](docs/phase-4d.md#behavior-beyond-examples).

<a id="native-execution-on-the-two-computers"></a>
## Native execution on the target platforms

`build` uses the host's C compiler at `-O2` by default on macOS and Linux. `--target mac-arm64` selects `clang -arch arm64` on macOS. `--target linux-arm64` and `--target linux-x86_64` invoke `cc` with `-lm` on matching Linux hosts (`aarch64-unknown-linux-gnu` and `x86_64-unknown-linux-gnu`); requesting a mismatched Linux or macOS explicit target fails cleanly with `H001` without publishing output. `--target windows-x86_64` selects `zig cc -target x86_64-windows-gnu` and links Shell32 for the wide command line. The Windows x64 compiler selects that Zig route for `host` too. `--opt 0` and `--opt 2` select the tested optimization levels. Generated programs use C11 (`_POSIX_C_SOURCE 200809L` on hosted Linux so POSIX `SIGPIPE` and `<fcntl.h>` flags are defined cleanly under `-std=c11`) and disable floating-point contraction. Avoid fast-math transformations when compiling emitted C independently.

The [image checks](src/images.rs) validate [Mach-O](https://raw.githubusercontent.com/apple-oss-distributions/xnu/main/EXTERNAL_HEADERS/mach-o/loader.h) (`mac-arm64`), [ELF64 little-endian](https://gabi.xinuos.com/elf/02-eheader.html) executables and PIE binaries (`linux-arm64` machine 183, `linux-x86_64` machine 62, verifying `PT_LOAD` extents, section header table extents when present, executable `e_entry`, valid `PT_INTERP` when dynamic, and rejecting `ET_REL` objects and `-shared` libraries), and [PE32+](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format) (`windows-x86_64`). They apply to the explicit targets and to native `host` builds on the matching platforms. These structural checks catch incomplete compiler output. They cannot establish that a loader accepted an image or that a CPU ran it. The [chip harness](verification/chips.py) checks actual results separately.

On Unix, [open_regular](src/package.rs) applies architecture-specific `O_NONBLOCK` and `O_NOFOLLOW` constants (`0x4`/`0x100` on macOS, `0x800`/`0x8000` on Linux ARM64, and `0x800`/`0x20000` on Linux x86-64) plus `dev`/`ino` confirmation after opening. On Windows it opens reparse points directly (`FILE_FLAG_OPEN_REPARSE_POINT`) and rejects reparse attributes.

The Windows tool itself is built with the [Rust Windows gnullvm target](https://doc.rust-lang.org/rustc/platform-support/windows-gnullvm.html) and [Zig's C toolchain](https://ziglang.org/learn/overview/). The linker wrapper uses Zig's startup objects and UCRT imports. Generated debug checks retain source file names while [stripping local parent paths](https://clang.llvm.org/docs/UndefinedBehaviorSanitizer.html). Both OS builds depend on their system runtimes.

`check FILE --native [--entry NAME]` follows the hosted generator in memory and returns the selected `symbol` and `c_bytes` under `native` in JSON. A successful preflight establishes this generator’s limits only. Toolchain availability, linking, image validation, destination permissions and actual execution still require `build` and a run. The legacy `cortex-m4` and `rv32imac` targets produce K-only objects. Neither is part of the active hardware checks.

### Named module lowering

`emit-c` on a named module prints one complete host translation unit with `main`. The module backend gives each reachable function a disjoint bank of 32-bit cells sized to its peak reservation. A result stays live while its children use temporary cells. Those cells become available again when the expression finishes. Branches share temporary space above the live selector. Function arguments retain separate values until all are evaluated. Initializer storage can become a local binding, and a move can reuse the consumed owner’s cells. Acyclic calls permit one bank per function. Even nested calls to the same function in argument positions finish and copy results before the outer invocation fills its parameter slots. Zero-filled unused payloads, normalized floating zero and value copies make same-type structural comparison possible.

A borrowed or editable list read is an expression in `view` mode. It preserves the depth, fuel, trace event and span of the read. A bare target binding in `write` or `freeze` is a label. In C, `len` and ordinary `at` read the owner’s cells directly. If an index contains a write to that same owner, the generator snapshots the list before evaluating the index. This preserves left-to-right order. A replacement slot must keep its mode. The interpreter shares an immutable reference until a write needs a separate version.

An enum occupies one cell for its variant index. Records concatenate field layouts. Lists repeat one element layout. Options and results store a discriminator followed by their largest payload. Text stores a length and 255 byte cells. The compiler memoizes shared type descriptors. The static cell budget is 4 MiB per generated entry. Metadata, code, host stack, I/O and system libraries are separate. The generated CLI uses static state for one process invocation. It has no public reentrant module ABI.

[Value operations](native/module.c) check signed arithmetic using wider intermediates and use `memcpy` for floating bit conversion. When a reachable function uses Phase 5 effects or resource types (`byte_buf`, `file`, `io_error`, `io_failure`) in its signature, locals or effects, `emit-c` defines `PP_HAS_RESOURCES` and embeds [native/resources.c](native/resources.c); pure 0.2.3 modules omit it completely so their static cell footprint and zero-allocation execution remain unchanged. The C11 resource runtime mirrors `src/resources.rs` across POSIX (`lstat` + `open(O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)` + `fstat`) and Windows (`CreateFileW` with `FILE_FLAG_OPEN_REPARSE_POINT` + `GetFileInformationByHandle` + `ReadFile` + `CloseHandle`), deterministic `--io-fixture` fault injection, LIFO owner release, `using_file` double-failure merge, `--resource-trace` JSONL output, and `pp_supervisor_teardown` after traps or `L001` aborts (with `"aborted":true` and `"aborted_identities":[...]`). On real OS handles, C11 checks the return status of `close(2)` / `CloseHandle` and maps a close failure to `io_error(close_failed)`, whereas the safe-Rust reference evaluator relies on `std::fs::File` drop (deterministic close-failure testing uses `--io-fixture`). [Stream input](native/module_host.c) maintains one growable line buffer with a 16 MiB data ceiling plus framing space. It frees that buffer on success, malformed input, allocation failure and before expression execution. On Windows binary stdin avoids interpreting Ctrl-Z as EOF. Hosted programs also select binary stdout and stderr to keep LF endings. Both streams are flushed and checked before exit. [Argument handling](native/arguments.c) converts Windows UTF-16 through [CommandLineToArgvW](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-commandlinetoargvw) and [WideCharToMultiByte](https://learn.microsoft.com/en-us/windows/win32/api/stringapiset/nf-stringapiset-widechartomultibyte). It rejects malformed UTF-8 on Unix and handles a closed output pipe as a host error.

### K calling convention

`build` on K links a command-line wrapper accepting the selected entry's typed values, `--fuel` and `--json`. Its fixed array input storage is sized for the largest active array per parameter. OS argument lengths may be smaller than an encoded array. `emit-c` on K prints a separate C11 translation unit exposing the following interface without a CLI. Use one generated entry per link unit. Entry selection occurs at compile time. Use the reference runner for traces.

For [`pepola_run`](native/pepola.h), use the target C compiler's natural layout and alignment. Pass an argument vector in signature order, its count, a `uint32_t` budget and writable result storage. The return is a status word, also stored in `out->status` when `out` is non-null. The call has no allocation API.

| `pp_value` field | Encoding |
|---|---|
| `tags` | Read the low bit first. A 1 selects `some` or `ok`. A 0 selects `none` or `err`. Use the signature to interpret each layer. Stop at `none` or a leaf. All unused bits must be zero. Depth 64 allows at most 63 active tags. |
| `data` | Immutable byte pointer for an active array. Null is permitted for an empty array and required for scalar and absent payloads. |
| `n` | Exact array length, scalar magnitude, boolean 0 or 1, or zero for `unit` and `none`. |

For `result(option(u32),u8)` the representations of `ok(some(42))`, `ok(none)` and `err(u8(7))` have `(tags,n)` equal to `(3,42)`, `(1,0)` and `(0,7)`, respectively. All have a null data pointer.

| C status | Value | Output |
|---|---:|---|
| `PP_OK` | 0 | Valid result and spent steps. |
| `PP_INVALID` | 1 | Invalid descriptor, count or required pointer. No body execution. |
| `PP_OVERFLOW` | 2 | First reached checked overflow or underflow. |
| `PP_DIVIDE_ZERO` | 3 | First reached zero divisor. |
| `PP_EXHAUSTED` | 4 | Next entry could not be paid. |

The status table is separate from shell exit codes. Check the status before reading a value. `site` is the zero-based starting byte of a trap or unpaid expression in the **entire canonical K source**. Otherwise it is `UINT32_MAX`. The bare C result has no symbol. `inspect FILE --entry main --json` lists only `main`’s nodes. Inspect each reachable function separately and match the start of `span` to `site`. Its `source_span` maps back to the original bytes.

The [host regression](verification/host.py) compiles `fn main(n:u32)->u32!{}=smaller(n)` followed by `fn smaller(n:u32)->u32!{}=sub(n,1)`, with extra whitespace in the input. Running the ABI with argument 0 and budget 5 reports `PP_OVERFLOW` at site 60. The node occurs only in `smaller` at path `[]`. Its canonical span is `[60,68)` and its original span is `[68,76)`. Both optimization levels returned the [same mapping](verification/results/v0.2.3/host.json).

The caller must supply properly aligned, initialized and accessible objects. During evaluation the byte buffers must stay valid, readable and immutable. They must be disjoint from output storage. A result may refer to an input buffer, so keep it alive through the last result use. Reusing `out->value` as an argument descriptor works because all argument reads finish before output publication. The compiler cannot establish the validity of an arbitrary foreign pointer.

## Publication and boundaries

A private staging directory in the canonical destination parent holds generated code. Both `/.` and `\.` endings are invalid output names. Windows-local Zig accepted the canonical paths in the tested directories containing spaces. No claim covers arbitrary network shares or path lengths. A [hard link](https://doc.rust-lang.org/std/fs/fn.hard_link.html) publishes without replacing a file. Use a trusted toolchain, environment and output directory on a filesystem with hard-link support. Concurrent publication has one winner. There is no guarantee of crash durability, authentication or sandboxing.

The reference tool uses host memory for parsed trees, frames, local values and traces. It clears a completed binding, chosen payload or fold accumulator while leaving the expression result on the value stack. Managed cleanup (including `using_file` close) spends no language steps and therefore cannot exhaust fuel once the body completes. Traps and `L001` fuel exhaustion halt language execution immediately without running managed cleanup, report `"aborted":true` and `"aborted_identities":[...]`, and then invoke host-boundary supervisor reclamation (`supervisor_reclaim_after_abort` / `pp_supervisor_teardown`) so OS handles and heap buffers are never leaked across standalone exits or open `session` requests. Native call-depth and layout limits bound particular structures. They are insufficient to prove a general memory bound. The [verification suite](verification/README.md) records which paths were exercised, including Phase 5 resource accounting and injected input-buffer failures. Pools, scratch arenas, device queues and scoped parallelism remain [future language work](ROADMAP.md).
