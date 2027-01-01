<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# Stage 0.5 · Write the compiler in PePoLa

[0-Compiler](0-compiler.md) · [Stage 0 readiness](compiler-readiness.md) · [Compiler contract](compiler-contract.md) · [Validation and transition](compiler-validation.md)

**Planned work between Stage 0 and Phase 6.** Start after the [connected rehearsal](compiler-readiness.md#r6-prove-readiness-for-the-port) passes. First build a compiler that can read its own source and produce the C11 needed to rebuild itself. Then bring over the tools people and agents use every day. Keep a separate Rust copy for comparisons and recovery.

## How to use this plan

Follow P1 through P8 in order. P1–P4 form a shared path from source bytes to checked operations. P5 and P6 consume those operations independently. Work in a separate source tree. The filenames below describe a proposed flat `compiler/` package. Start with `main.pep` as the entry, give helpers distinct names, import providers directly and keep calls acyclic. Split the package only along boundaries measured in Stage 0.

Use **B** for the recorded Phase 5 baseline and **R** for the Rust compiler with the Stage 0 prerequisites. Preserve B cases unchanged and track intentional extensions separately. R builds the first version of each component. Send identical inputs to R and the port, retain both outputs and compare against independent expectations. Keep the first disagreement with its source bytes, settings and command. A component passes when its positive and negative cases agree and its resource use fits the declared limits.

Bring the tested Stage 0 adapter, table layouts, numeric routines, workload measurements and case inventory into the port. Replace rehearsal operations with the real components below. Update the [capacity measurements](compiler-readiness.md#r4-size-the-compiler-and-its-work) as each component joins the others. If the combined program exceeds a limit, revisit the affected Stage 0 decision before proceeding.

| Point | What the compiler must handle | What remains open |
|---|---|---|
| P5 · Restricted build | Every form, library, host operation and output path its own frozen source needs. | The rest of the language and the public tool suite. |
| P8 · Full build | The entire compiler source, both language forms, all supported commands and the agreed platforms. | The separate decision to change the default compiler. |

## P1 Source files and tokens

**Write `source.pep` and `scan.pep`.** Ask the host for bytes from the requested entry. Preserve the file identity and original bytes. [Select the grammar](../src/syntax.rs#L529) before scanning literals. After leading whitespace, the complete word `module` selects named syntax. A prefix such as `module2` stays in the small K grammar. Read names, numbers, punctuation and literals in order. Record each token's kind and byte range so later steps can quote the original spelling.

**First check.** In [previous.pep](../examples/previous.pep), the name `previous` occupies bytes 3 through 10, written as the half-open range `[3,11)`. Feed the file in one piece and again with a split inside the name. In a named module, split a string escape and a multibyte character. Require identical tokens or the same first error. Include empty input, malformed literals, a 65-byte name and one byte beyond the file limit. Reject oversized input before treating a truncated prefix as a program.

Follow [tokenization](../src/syntax.rs#L52), [source loading](../src/package.rs) and [diagnostics](../src/report.rs). Carry the error code, stage, file and available location through every later step. Count columns in bytes and treat CRLF as a single line break, even across chunks. Preserve the first lexical error in a file before reporting a parser error in that file.

## P2 Expressions and declarations

**Write `parse.pep` and `format.pep`.** Turn tokens into declarations and nested expressions. Store each expression once in a numbered row. Record the ordered child references in a separate table. An explicit stack remembers unfinished calls as the parser sees opening and closing parentheses. Check depth and table capacity before adding entries. Preserve the difference between a name and a call with zero arguments.

Use [syntax](../src/syntax.rs#L196) and [source locations](../src/lang.rs) to produce both original and canonical byte ranges. The canonical form prints one declaration per line. Preserve literal spelling, sort declared effects as specified and print only the entry file for `fmt`.

Check the [formatting limit](../src/cli.rs#L453) separately. At the 256 KiB raw package ceiling, adding a final newline to the entry can leave `check` successful and make `fmt` fail with `L001`. Count the formatted entry plus the **raw** bytes of its imports. Remove one padding byte from an import. Require `fmt` to succeed and `fmt --check` to report `FMT001` until the formatted entry is applied in a disposable copy. Neither command edits the input.

Keep raw child positions even in invalid calls. During [form validation](../src/resolve.rs#L120), `seq` accepts 2–64 arguments, `list` accepts 1–256, and `match` needs an odd count from 3 to 129 before its type-specific checks. Replay the [oversized form and header cases](compiler-readiness.md#r3-store-names-and-nested-expressions) to detect premature rejection.

**Check the difference between positions and values.** In `previous`, path `[2]` names `some(sub(n,1))` and `[2,0]` names the subtraction. Insert extra spaces. The original byte positions must move while the canonical positions and paths stay fixed. In `let(x,u8(23),x)`, the binder occupies position zero, the byte literal is one expression at `[1]`, and the body is at `[2]`. Round-trip the result twice. Include unmatched delimiters, trailing input and a file whose printed form exceeds its limit.

## P3 Names and module boundaries

**Write `modules.pep` and `resolve.pep`.** Starting at the entry, request only reachable imports. Build a table of modules, declarations, definitions and call edges. Record whether bytes came from an embedded library or a local file. Assign stable identities from the defining module and declaration. Use indexed lookups and explicit work lists for scopes and cycle detection. Preserve first-visit order for package identity.

Keep `math`, `geometry` and `strings` bound to their embedded sources. Preserve forward calls and reject cycles even through branches that never execute. A visible declaration named `hypot3` [takes precedence](../src/link.rs#L62) over the named grammar's built-in fallback. Test this with a local function alongside an imported geometry calculation.

**Preserve the first error across the whole program.** After loading the entry and its imports, follow these passes in order.

1. For named packages, [link declarations](../src/link.rs), compute record layouts in dependency and declaration order, then [validate signature types](../src/package.rs#L476). Distinguish a forward field type from an unknown one.
2. In both grammars, [check function names and all parameter names](../src/resolve.rs#L336) before checking the structure of the bodies. Then resolve body names and call edges, reject cycles and proceed to P4.
3. Compare an early malformed `add(1)` with a later named function's header. An unknown parameter type must win with `T001`. A parameter named `add` with a valid type must win with `N001`. With a valid header the malformed call gives `S001`. Check the winning file and range in each case.

Reproduce [source labels](../IMPLEMENTATION.md#diagnostics-and-traces) with the arithmetic from [Stage 0](compiler-readiness.md#r3-store-names-and-nested-expressions). K uses the raw bytes. Named packages prefix each file with its four-byte little-endian length. Retain the original bytes for exact comparison.

**Check a shared name.** Give two siblings a function named `helper`. A wrapper in each sibling must call its own helper. A third module importing both must reject an ambiguous call with `N001`. Remove one direct import and require the remaining helper. Also verify that a transitive import alone cannot make a name visible. Compare paths, qualified symbols and static call edges with the [module tests](../src/tests.rs#L1294).

## P4 Types and ownership

**Write `types.pep`, `check.pep` and `loans.pep`.** Convert resolved expressions into checked operations with result type, binding rights, required effects, evaluation order and location. Compute storage for each type before generating code. Keep a separate record of which values each branch can read, move or edit. Join the branch records according to the existing rules and check every arm.

Follow [data definitions](../src/data.rs), [type checking](../src/check.rs) and [ownership checking](../src/check_data.rs). Preserve the distinction between inferring a type, checking against an expected type and reading a borrowed view. The editor will need all three.

**Check every function**, including unused helpers. Run the dense R4 package, then corrupt the last unused helper and require the error. Exercise the [R3 storage design](compiler-readiness.md#r3-store-names-and-nested-expressions) while source, node rows and child references are live together. Include intermediate values in layout checks. A 4,096-cell list fits, but `updated` wraps it in an option and exceeds the limit by one cell. Preserve the different K limits.

**Restore state on a retry.** When `using_file` expects `result(T,io_failure)`, follow the [choice of body error type](../src/check_data.rs#L545). Only a first `T001` with budget left allows the alternate check. Spend one of [16 retries per function](../src/check.rs#L543), restore ownership and bindings, and truncate the literal table to its saved length. If both attempts fail, report the first error. Test 15, 16 and 17 required retries in one function, a fresh budget in the next, and a move and a literal recorded before the failed attempt.

**Check a plausible bad edit.** In [buffer.pep](../examples/buffer.pep), try to consume the owner while its editable view is active. Require `R001` even if the replacement produces the expected Boolean type. Check use after move with its original move site, two simultaneous readers, an overlapping writer, an escaping file handle, a missing effect (`E001`) and an unsupported I/O target (`E002`). Keep the [resource tests](../tests/resources.rs) as independent checks.

## P5 C11 generation and the first self-build

**Write `emit.pep`, `layout.pep` and the first build entry in `main.pep`.** Read the checked operations reachable from the requested function. Calculate live storage and work limits, then emit deterministic C11 in a fixed order. Preserve left-to-right evaluation, separate argument values, branch selection, step charges and the first trap. Give generated temporaries numeric identities. Copy reviewed runtime assets by pinned identity. Stream the C through the [host interface](compiler-contract.md), checking each write and the total length.

Start with the named-module forms used by the compiler. Freeze the exact feature list, including generated helpers, embedded imports and how the named entry connects to the adapter. Refuse unsupported input explicitly. A new feature used to write the compiler must already be understood by R and by the compiler being rebuilt. If one is missing, reduce the source to supported forms or return to Stage 0 and record a new reference.

**Measure the combined entry.** Include [calls in untaken branches](../src/codegen.rs#L29) and add the reserved storage of [all reachable functions](../src/module_c.rs#L627). Test two individually compilable branches whose combination exceeds the native limit. If R4 selected multiple passes, build every pass and verify all intermediate data, including rejection of stale inputs.

**Plan before sending.** In the [named output](../src/module_c.rs#L653), storage size, type tables and diagnostic locations precede the function bodies. Use the bounded layout pass or temporary store proved in R6. Change a late expression that alters an early header. For named programs, compare the byte count from `check --native` with the decoded C from `emit-c --json`. Before publication a size or write failure must leave the destination untouched. After publication a failed status reply must preserve the complete file.

| Output to implement | Existing source to follow | Distinguishing check |
|---|---|---|
| Named programs | [Module generator](../src/module_c.rs), [values](../native/module.c), [resource runtime](../native/resources.c), [module host](../native/module_host.c) | An index expression that mutates a list must still read the correct snapshot. Include the runtime if any reachable function has effects or a resource-bearing parameter, result or slot. Check omission for an ordinary integer-only program. Even [returning `none` as `option(byte_buf)`](../tests/resources.rs) requires it. |
| K programs | [Generator](../src/codegen.rs), [public header](../native/pepola.h), [runtime](../native/runtime.c), [host](../native/host.c) | K `emit-c` exposes `pepola_run`. Hosted `build` adds an executable entry. Exercise both with the [host checks](../verification/host.py). |
| Shared argument handling | [Native arguments](../native/arguments.c) | Invalid encodings and a closed output stream must produce the specified failures. |

For the **restricted build**, freeze the compiler source P. R builds G1. G1 rebuilds P into G2. G2 rebuilds the same P into G3. Use the R6 adapter to transport bytes and invoke the C toolchain. After G1, isolate the builders from Rust, Cargo, the original launcher and prior outputs. Compare the C emitted to build G2 and G3, then run independent programs through all three. Follow the [validation procedure](compiler-validation.md#v3-prove-the-compiler-rebuilds-itself). Complete the K path and all remaining named forms before claiming full coverage.

## P6 Interpreter and execution traces

**Write `values.pep`, `eval.pep` and `resources.pep`.** Decode inputs as data. Execute checked operations with an explicit stack of calls, local values and pending work. Implement `run`, `test`, execution traces and resource events. Keep the interpreter independent of emitted C so the two paths can expose different mistakes.

Use [typed inputs](../src/inputs.rs), [values](../src/value.rs), [execution](../src/eval.rs), [module arithmetic](../src/eval_data.rs) and [resource handling](../src/resources.rs). Reproduce the single rounding of `hypot3` using the Stage 0 strategy for wider intermediate values. Replay the [numeric expectations](../verification/numeric_oracle.py) and [vector lengths](../verification/norms.py). Account for every owner and handle. Distinguish a managed close, an uncertain close transferred to recovery, and host reclamation after a trap or exhausted budget.

**Keep program limits independent.** Replay the [2,001-function chain](../src/tests.rs#L517). Interpretation must return 77 in 2,001 steps even though native generation exceeds its depth limit. While the compiler holds scratch space, let a program allocate its full 1 MiB and then reduce its quota by one byte. Reset program file slots, identities, cancellation and allocation faults for each test. Confirm that a forced first-allocation failure occurs in each of two tests. Interrupt the interpreter's own work and check that resuming never duplicates a read or a charge.

**Test cleanup under pressure.** Replay the [combined open and recovery limit](compiler-contract.md#independent-program-budgets). Fail a read and both enclosing closes. Preserve the primary error and first secondary error, increment the omitted count to one and test saturation at the maximum. If the body successfully returns an owned buffer but the close fails, [release the undelivered value](../src/eval.rs#L379) exactly once. Verify the resource trace and live counts.

**Keep the streams distinct.** For named files, decode a [16 MiB input line](../src/inputs.rs#L203) incrementally and reject one extra byte. With both trace flags, send execution events first, including a single truncation marker if they exceed 1,024. Then send the resource events even if that limit was reached. Preserve the [cause of a trace write failure](../src/cli.rs#L628). Replay the [fixture precedence and trace routing cases](compiler-contract.md#input-and-output-channels) through each applicable route.

**Check the last step.** With two units of fuel `div(1,0)` exhausts at `[1]`. With three it traps at `[]`. For `previous(42)` expect `some(41)` in eight steps. At zero the untaken subtraction must never run. Compare the first failure, path, result and steps with native runs at both optimization levels. For a test suite, preserve the shared fuel budget, completed rows and remaining count when interrupted.

## P7 Agent tools and sessions

**Write `inspect.pep`, `edits.pep`, `guide.pep` and `session.pep`.** Reuse checked locations, call edges and ownership information. Keep all proposals separate from the original files.

| Capability | Preserve | Test a misleading success |
|---|---|---|
| [Inspection](../src/editor.rs#L167) and [editing commands](../src/cli.rs#L953) | `inspect` can follow imports. For `preview` and `choose`, open the defining file as the entry. Compare `--before` with the canonical expression at the path. Check the base ID when provided. Preserve type and mode. | Reject stale input and attempts to edit an imported body through its caller. A single passing edit still needs [independent caller checks](../verification/edits.py). |
| [Repairs](../src/repair.rs) and [offline help](../src/guide.rs) | Recheck `fix` suggestions against the same dependency bytes. Match `doc` names, error help and embedded sources. | Change an import during a single `fix` request, before the [final dependency recheck](../src/repair.rs#L187). Withhold the stale proposal. Test an old `--base` separately with `preview`. |
| [Session reuse](../src/session.rs) | Re-read sources, invalidate dependent tests, charge cached work and preserve reply framing. | Change a helper, run `check`, then `test`. Compare with a fresh process. Repeat with a smaller budget and an I/O test. |

**Preserve independent alternatives.** Parse each replacement as [one expression](../src/syntax.rs#L566), then recheck it in the full package. Retain the original, working and winning bytes separately. Give each of 16 `choose` candidates the same test budget. Reject a seventeenth. A passing edit beside an exhausted alternative must return `L001`. With all comparisons complete, two covered winners give `V002`. A passing suite that never visited the edit cannot select it. For `fix`, [more than 12 options](../src/repair.rs#L163) must withhold suggestions. Recheck original sources before returning a proposal.

**Exercise a long-lived session.** Preserve the [session protocol](../LANGUAGE.md#reuse-an-open-session) and exact reuse counts. Run an invalid command between valid requests, then send invalid UTF-8 in a separate trial. Only the framing failure ends the session. In the [incremental checks](../verification/incremental.py), change an import without changing timestamps, restore it, and verify all affected callers. A changed published binary must leave the private cached copy intact. Changing the optimization level must miss the cache.

Replay the [command cases](../tests/commands.rs) against the selected compiler. In a disposable [scene](../examples/scene/main.pep), replace the state in [motion](../examples/scene/motion.pep) with a permanent pause. The edit can type-check. The application must expose the lost movement. Restore the original and require five passing tests and `vec3(5.0,2.0,1.0)` in 245 steps for inputs `4` and `0.5`.

## P8 Command line and distribution

**Complete `main.pep` and write `commands.pep`, `report.pep` and `build.pep`.** Match the [entry point](../src/main.rs), [command protocol](../LANGUAGE.md#command-and-data-protocol), [diagnostic fields](../src/report.rs), [build behavior](../src/build.rs) and [image checks](../src/images.rs). Compare exit codes, both output streams, JSON, original and canonical spans, source labels and test completion. Include malformed requests, occupied destinations, interrupted builds and wrong-target images. A successful `check --native` establishes generation limits only. Build and run the actual artifact.

**Run the complete command inventory.** Exercise `check`, `fmt`, `run`, `test`, `inspect`, `preview`, `choose`, `fix`, `doc`, `session`, `emit-c` and `build`, plus help and version. Check stdin conflicts, negative arguments after `--`, raw `fix` output without an added newline, failed flushes and the R1 decision on legacy K object targets. Match [target rejections](../src/cli.rs#L513) separately for named programs with and without reachable I/O.

Include every compiler `.pep` file and host input in the [source inventory](../verification/package.py), [launcher manifest](../pepola#L42), [private build copy](../pepola#L83) and byte comparison used when no SHA tool is available. All four must cover the same required compiler inputs. The existing launcher copies Rust sources and invokes Cargo. Keep that recovery route separate. Start the candidate with an empty cache using a verified PePoLa builder and no Rust or Cargo. Test both cache paths, remove a required module and change a runtime asset. Neither stale output nor an implicit Rust build may stand in for a successful rebuild.

Move a kit to an empty directory without the checkout. Resolve all three embedded libraries, generate both C profiles, verify offline help and version, and repeat with a missing or altered external asset if any are required.

Freeze the entire source P again. Repeat the full G1 through G3 sequence using this new inventory. Exercise the [launcher](../pepola) and [kits](../verification/package.py) in clean directories. Identify the actual compiler used in every route. Keep the [browser compiler](../web/README.md) explicitly identified as Rust until a replacement passes [browser comparisons](../web/runner.test.mjs), including I/O rejection and trace limits. Preserve independent Python checks and the [editor integration](../integrations/editor/README.md).

Submit separate evidence for self-compilation, command compatibility, each native target and browser status. Use the [V1 runner inventory](compiler-validation.md#v1-freeze-the-reference) to verify every executable, including child processes. A different compiler reporting the same version must fail the identity check. Keep Rust-only tests separate. Use the [transition checks](compiler-validation.md) before changing any default. Keep the Rust reference and a tested way back.
