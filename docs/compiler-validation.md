<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# How to verify the PePoLa compiler

[0-Compiler](0-compiler.md) · [0 preparation](compiler-readiness.md) · [0.5 implementation](compiler-port.md) · [Compiler contract](compiler-contract.md)

**V1 passed for B at R1.** Can the new compiler build itself, preserve existing programs and let us recover if something goes wrong? Each question needs separate evidence. A compiler that always generates the wrong answer can still produce two identical copies of itself.

Start a fresh [record](#evidence-record) at each step. V1 must run again for R at R6. V2–V5 and the self-build verdict remain open. A passing rehearsal establishes readiness to write the compiler. Only the full build can qualify for a change of default.

| When | Required evidence |
|---|---|
| Stage 0 | Complete V1 for the reference builds. Freeze the expected answers and budgets. Exercise the [connected rehearsal](compiler-readiness.md#r6-prove-readiness-for-the-port) on each native target, including installation, failure and recovery. Require recorded passes for R1–R6 and A1–A10. Leave the self-build verdict open. |
| Stage 0.5 at P5 | Freeze the restricted source and feature list. Run V1–V4 for that subset, including a build without the Rust seed after the first copy. Keep a tested route back to the seed. |
| Stage 0.5 at P8 | Freeze the entire compiler again. Repeat V1–V4 for both grammars, the public tools and distribution. Complete V5 with the full installation. Record browser compatibility separately. |

## V1 Freeze the reference

Keep three distinct sets of inputs. Give each a permanent identity in the build record.

| Name | What to preserve | Why |
|---|---|---|
| **B** | The accepted Phase 5 source, binaries and results before compiler preparation | Catches regressions introduced while extending the language. |
| **R** | The Rust compiler with the agreed Stage 0 prerequisites, including its build instructions and tested binaries | Builds the first PePoLa compiler and remains available for recovery. |
| **P** | One exact snapshot of the compiler written in PePoLa, its imports, standard modules and declared host interface | Every generation must read the same inputs. Freeze this snapshot when the corresponding implementation exists. |

1. Select an accepted Phase 5 revision. A moving branch or a version number alone cannot identify B. Record the full commit, [source manifest](../verification/README.md#archive-checks), tool versions and SHA-256 digests of the actual binaries, host code and C runtime used. Preserve these outside the working build directory. Repeat for R after the readiness changes.
2. Rebuild B and R independently from their archived inputs. Exercise both on the Phase 5 corpus. Document every deliberate change with the old result, new requirement, affected callers and a regression case. Use separate expectations for new features that only R understands.
3. At R1, inventory [all commands](../src/cli.rs), help, version, modes, targets and failure exits. For each case, record the required build, route, inputs, expected answer and permitted platform differences. Include independent expectations for first errors, exact bytes, resource costs and cleanup. Freeze case IDs and counts before running the candidate.
4. Prepare a runner that accepts an explicit compiler path. Trace the executable actually loaded at every step, including children. For each invocation record the parent, role, resolved path, SHA-256 digest, arguments, working directory, inputs, output streams, exit status and resulting artifacts. Bind the case to that record. Verify the expected identity independently of what the tool reports. Require fresh process and input evidence even when two generations have identical bytes.

**Follow every route.** Start with the table below. Add any other driver that can choose its own compiler, native tool or cached image.

| Route | How a different build could slip in |
|---|---|
| [Commands](../tests/commands.rs#L4), [native tests](../tests/native.rs#L6) and [resource tests](../tests/resources.rs#L8) | Each selects Cargo’s executable. Extract and replay the applicable cases through the selected compiler. Keep Rust unit tests and Cargo-only results in a separate reference record. |
| [Native comparisons](../verification/chips.py), [session checks](../verification/incremental.py) and hosted jobs | A launcher, direct release executable, long-lived session and fresh comparison process may all select independently. Check each role, including copied compilers and generated test programs. |
| [Source launcher](../pepola#L29), editor clients and [installed kits](../verification/package.py) | Check the image actually executed after cache selection, rebuild or extraction. A verified launcher alone leaves its child unidentified. |
| [Browser tests](../web/runner.test.mjs#L7) and [site bundles](../web/pages.py#L190) | Pin the desktop comparison tool, WebAssembly module, worker and runner. Verify the bytes loaded from the staged site and the decoded portable copy. |

**Test the runner.** At R1 run B twice in clean directories. Change one step count, omit a failing case, duplicate a case and replay an old result, one change per trial. Then replace each independently selected executable or module in turn with a different build reporting the same version. Require an identity failure even if the answers match. Remove one required child and require failure without fallback. Repeat with R at R6 and with the applicable candidates at P5 and P8. A route whose identity cannot be observed remains unverified.

**Pass when** another checkout can reproduce the reference results, explain the B-to-R differences and detect every planted discrepancy. Retain every failed attempt even if a retry passes. Record the command, build, failing route if known, test order and concurrency. Run each affected route alone and again in the full suite. A passing repeat cannot resolve an unexplained discrepancy.

### Repeat R1 on Apple silicon

Use the [current runner](../verification/reference.py) with **two trusted, independent binary builds** of the [same archived Phase 5 revision](compiler-readiness.md#r1-progress). Build in each extracted copy with `cargo build --release --locked --offline --target aarch64-apple-darwin`. Set `B1` and `B2` to the absolute paths of the resulting `target/aarch64-apple-darwin/release/pepola` executables. Set `B_SHA` and `CC_SHA` from independently reviewed tool records. Use the actual C driver. An executable shell launcher requires a separate check of its selected image.

Run from the checkout containing this guide. The following uses Apple Clang, a matching macOS SDK, Python 3.11 or later and a new output directory. Save the request IDs before running either compiler. Keep the two tickets separate from the captured rows.

```sh
set -eu
mkdir -p target
work=$(mktemp -d "$PWD/target/r1.XXXXXXXX")
cc=$(xcrun --find clang)
export SDKROOT=$(xcrun --sdk macosx --show-sdk-path)
first=$(uuidgen)
second=$(uuidgen)
printf '%s\n' "$first" "$second" > "$work/requests"
python3 -B verification/reference.py capture --compiler "$B1" \
  --sha256 "$B_SHA" --cc "$cc" --cc-sha256 "$CC_SHA" \
  --attempt "$first" --output "$work/one" > "$work/one.ticket"
python3 -B verification/reference.py capture --compiler "$B2" \
  --sha256 "$B_SHA" --cc "$cc" --cc-sha256 "$CC_SHA" \
  --attempt "$second" --output "$work/two" > "$work/two.ticket"
python3 -B verification/reference.py compare "$work/one" "$work/two" \
  --sha256 "$B_SHA" --cc-sha256 "$CC_SHA" \
  --first-id "$first" --first-ticket "$work/one.ticket" \
  --second-id "$second" --second-ticket "$work/two.ticket"
```

The [case inventory](../verification/reference_cases.py) is written before the first launch. Inspect `plan.json`, the ordered `attempts.jsonl`, C driver receipts under `children/` and exact files stored by digest under `bytes/`. Only a complete attempt produces `record.json`. A failed capture stays in its original directory. Use a fresh directory and request ID to repeat it. Run `python3 -B -m unittest discover -s verification -p 'test_reference*.py'` for the runner controls.

Check `different_image_bytes` even on successful comparison. On this Mac the two unoptimized examples differed only in their Mach-O UUID and code signature. Their C, execution and diagnostic streams agreed. Retain the original binaries and investigate any difference independently. Equality of behavior alone cannot establish byte reproducibility.

### Verify the saved reference

**Accepted 1 January 2027.** B is [Phase 5 revision `5ec213a`](https://github.com/MohaMehrzad/PePoLa/commit/5ec213aad9e322932cee98390b799a825b1adc6a). The [reviewed record](../verification/results/reference-r1.json) pins the source, 148 case results, platform differences, compiler and driver identities, jobs, independent attempts and exact evidence inventory. The [verifier](../verification/reference_freeze.py) reads the retained files offline. It does not execute any binary in the evidence directory.

From the working source checkout, extract the private evidence ZIP into an empty directory or use the local copy. The [handoff](gemini-xhigh-0-compiler-handoff.md) explains how to check both archives. For the local layout run the following.

```sh
python3 -B verification/reference_freeze.py pepola-out/0-Compiler/R1-completion/evidence
python3 -B -m unittest discover -s verification -p 'test_reference*.py'
```

Require a zero exit and the exact revision. Each host directory contains its case plan, the ordered attempts, child records, bytes by digest and two tickets. The Mac is under `native/mac-arm64`. For the other targets use `runs/53134129320/<role>`. Compare a case by ID and inspect the bytes behind each digest. The record stores the Mac table and the exact per-target differences. Fresh executions have new attempt IDs and timestamps. Keep them separate from the archived run.

A missing bundle means the archived proof could not be replayed. A mismatch means the check failed. Preserve the first difference. The `--review` option prints a comparison without accepting it. Never regenerate the reviewed record merely to make a changed result pass.

### R1 coverage and exceptions

| Evidence | Observed result | Boundary |
|---|---|---|
| [Native runs](https://github.com/MohaMehrzad/PePoLa/actions/runs/53134129320) and [host runner](../verification/reference_host.py) | One Mac, both Linux architectures and two Windows jobs each ran the 148 cases through a pinned kit and a clean rebuild. All 1,480 command results and 60 generated program runs agreed under the rules below. | Windows jobs used distinct GitHub runner IDs. The machine names matched. Historical physical PC tests remain separate. The runner observes the selected binaries, driver and program on a trusted host. It does not trace arbitrary descendants of a system tool. |
| [Apple silicon routes](../verification/reference_routes.py) | Two runs each recorded 377 observations across 37 roles. They covered representative Cargo callers, Python helpers, native ordering checks, long-lived and fresh sessions, the launcher, installed kit, generated children and all 102 comparison cases. Each rejected 20 compiler or program substitutions and five driver substitutions. | The editor package contributes language metadata and has no compiler entry point. Cargo unit tests and timing studies cannot establish replacement compiler behavior. |
| [Linux launchers](https://github.com/MohaMehrzad/PePoLa/actions/runs/53134868786) | Explicit host targets reproduced both kit compilers. Cold and warm sessions used the expected images. A same-version cached replacement gave the same answer, failed identity verification and was followed by a good cold rebuild. | Default Cargo and explicit target builds have separate identities on Linux and macOS. |
| [Browser run](https://github.com/MohaMehrzad/PePoLa/actions/runs/53134581672) and [offline validation](../verification/reference_browser.py) | Hosted Linux and two Mac trials agreed on the WebAssembly bytes, 113 desktop calls and both staged playgrounds. All 23 Node tests passed. Each trial rejected 17 substitutions or removals during staging, tests and execution. | This is the Rust-built browser compiler. No live site was deployed. |
| [Earlier reports](../verification/reference_platforms.py) | The original four-target comparison, kits and two 102-case Windows runs remain bound to the same source. | The archived Linux kits used GCC. Earlier Clang summaries are separate. |

**Comparison rules.** All generated C matched. The explicit target reply names its platform. Six Windows builds use `.exe` filenames. Only `check-missing`, `import-first` and `fixture-missing` have different operating system text for error 2. Keep all other bytes, codes, stages, locations and work counts exact. For the two decoder measurements, compare work and results separately from elapsed time and peak memory.

**Executable differences.** The two unoptimized Mac examples differed only in Mach-O UUID and code signature. The unoptimized Windows examples differed only in the PE timestamp. The Windows compiler rebuilds differed from the kit in timestamp and [verified checksum](../verification/reference_pe.py). Optimized products matched within each target. Keep original bytes and compare like toolchains. Treat changes outside these observations as new findings.

**Legacy decision.** Preserve K object generation for both `cortex-m4` and `rv32imac` through P8. Both must still reject a plain named module with `usage` and reachable I/O with `E002` before publication. Device execution is outside R1.

**Two additional controls.** On the Mac, both clean compilers produced identical K object files for `previous.pep` on `cortex-m4` and `rv32imac`. No hardware execution was tested. In a separate disposable build, appending a comment to the embedded C runtime forced the [emitter](../src/module_c.rs#L712) to its exact size limit. Output of 8,388,608 bytes compiled and returned 42. One extra byte gave `L001` without an artifact. This exercises the size check with a modified runtime. It leaves open whether ordinary programs can reach that size under the other limits.

## V2 Compare behavior

Start with these existing commands in a disposable checkout after a [release build](../README.md#build-from-source). On Windows use `.\target\release\pepola.exe`. For a full candidate substitute its verified executable path.

```sh
./target/release/pepola run examples/previous.pep --json -- 0
./target/release/pepola run examples/previous.pep --json -- 42
./target/release/pepola test examples/scene --json
./target/release/pepola run examples/scene --json -- 4 0.5
```

Expect exit 0 and `ok` on each command. Check `none` in five steps, then `some(41)` in eight. The scene must complete all five tests with zero failures and return `vec3(5.0,2.0,1.0)` in 245 steps. The zero case exposes a compiler that evaluates an unchosen subtraction. The scene exercises calls across files.

For the **restricted build**, compare generated programs with R and independently specified answers for the named-module subset declared at P5. Defer interpreter and CLI checks until those components exist. For the **full build**, compare each generation with R and independent expectations across the matrix below. Run the interpreter and actual native programs built at `--opt 0` and `--opt 2`. A successful [native preflight](../IMPLEMENTATION.md#native-execution-on-the-target-platforms) covers C generation only.

| Area | Required observation | A failure worth planting |
|---|---|---|
| Parsing and checking | Compare accepted and rejected K and named programs, canonical text, import origins, types, effects and [diagnostic locations](../IMPLEMENTATION.md#diagnostics-and-traces). | Insert four spaces after `=` in `fn main()->u32!{}=div(1,0)`. At the trap, `source_span` moves from `[18,26]` to `[22,30]`. The canonical `span` stays `[18,26]`. |
| Evaluation | Compare exact value spelling, first trap, location, fuel and trace order where available. Cross-check rounding with the [independent arithmetic reference](../verification/numeric_oracle.py). | In the [strict-call example](../tests/native.rs#L169), the true branch must exhaust at five steps and trap on overflow at six. A division error first exposes reordered evaluation. |
| Tests and editing | Compare complete and interrupted suites, inspection paths, binding rights, proposal bytes, ties and stale edits. Check [caller behavior](../verification/README.md#review-an-edit-from-its-callers) independently. | Cap only the score 101, allowing higher scores through. The [score checker](../verification/README.md#check-the-full-score-contract) must expose the shortcut at 102. |
| Ownership and resources | Follow each allocation and file through release, failed close, recovery or abort. Compare reported events with live memory and descriptor or handle observations. | Force a trap while a file is open. [Resource checks](../tests/resources.rs) must distinguish host reclamation from a managed close. |
| Sessions and publication | Compare a fresh process with a [warm session](../IMPLEMENTATION.md#live-sessions) after editing an imported body, reverting it and changing an interface. | Race two builds for one new destination. Require one winner, unchanged input bytes and no partial output. |

**Carry the Stage 0 controls forward.** Keep the original inputs, predicted failures and observed limits. Repeat each applicable trial with the actual component when it exists.

- **Checking.** Change the last unused helper in a dense package. It must still be checked. Combine a malformed body with a later invalid signature to verify [error order](../src/resolve.rs#L352). Test 15, 16 and 17 eligible [alternate checks](../src/check_data.rs#L566) in one function, then start a new function. Compare restored bindings, ownership, literals and the first diagnostic. Include temporary values that grow by one cell and a valid raw package whose formatted entry exceeds the combined limit.
- **Generation.** Measure the combined dispatcher with both branch graphs reachable even if only one executes. Exercise K and named limits separately. Change the final operation so early layout metadata must change. Compare decoded C, its byte count, locations and execution. Interrupt C transfer before publication and require no new artifact. Separately fail the status write after [publication](../src/build.rs#L341). Require exit 5, run the preserved file, then retry at the same destination and verify that its bytes stay unchanged.
- **Execution.** Keep compiler scratch live while the interpreted program uses its full byte quota, then reduce that quota by one. Repeat with independent file slots, first-allocation faults, cancellation and a small outer work allowance. Check that a resumed computation never repeats a read, release or step. Exercise all 16 candidates, one exhausted alternative and a tie.
- **Streams and reuse.** Distinguish source stdin, [typed value lines](../src/inputs.rs#L203) and [session requests](../src/session.rs#L90). Compare both trace streams together, including events after execution trace truncation. After success, failure and success, require fresh request counters. Repeat a build after changing its published file. Verify cached bytes and permissions, then change optimization and require a cache miss.

Require the complete expected set of case IDs exactly once per configuration. A missing, unexpected, timed-out or inconclusive case blocks its scope. Compare public JSON fields, including source identities and reported C size, unless an explicit versioned change was agreed in advance. Keep process IDs, timings and temporary roots in the original logs. Compare their required properties separately. Never discard a field just because it differs.

## V3 Prove the compiler rebuilds itself

A bootstrap uses an existing compiler to build the next one. Follow the same basic principle as [Rust](https://rustc-dev-guide.rust-lang.org/building/bootstrapping/intro.html) and [GCC](https://gcc.gnu.org/install/build.html). Use a fresh workspace for every row, pin the same native toolchain and flags, and retain each generation's emitted C **before** linking.

| Builder | Source | Save | What this establishes |
|---|---|---|---|
| R | P | C1 and executable G1 | The Rust seed accepts the compiler source. |
| G1 | P | C2 and executable G2 | The new compiler can compile its own source. |
| G2 | P | C3 and executable G3 | A compiler built by PePoLa can repeat that build. |

At P5 and P8, record every compiler module, embedded import, primitive, effect, host operation, runtime asset and intermediate format the source needs. Account for every pass if the compiler is split. Record which inputs and outputs each pass owns. A missing prerequisite reopens the affected [Stage 0 work](compiler-readiness.md) and requires a new seed or a simpler source.

At P8, extract the candidate source archive into a clean directory. Make the original checkout unavailable. Compare the extracted file list with P and the independently recorded host and runtime inputs. Run the whole chain from the extracted copy. Remove a required `.pep` module in a second copy. A build must fail even with a warm cache. A checksum over an incomplete inventory cannot reveal an omitted file.

After G1, make R, Cargo, the Rust source launcher, cached results and older outputs unavailable to each build. Admit only P, the selected builder, the reviewed host and runtime, and pinned native tools and system dependencies. Record the invoked programs and actual inputs. Inspect the host for hidden parsing or code generation. For each generation compare the emitted bytes with the exact bytes received by the C tool. Bind the resulting executable digest to the next invocation. Reject a substituted intermediate or a stale object even if the final program runs.

In separate controls, remove the selected builder and require failure with no artifact, then supply a known-invalid copy of P and require rejection before linking. Change a reachable constant in a test program and verify the output changes to the predicted value. In a disposable fork of P, change an observable compiler response and check that the rebuilt compiler now gives the changed response. Keep that experiment outside the frozen chain.

**Keep three verdicts separate.**

1. **Compiler output.** Compare C2 and C3 byte for byte, including all generated units in order. This is the proposed fixed point. C1 comes from a different implementation. Keep its differences for review. A normalized diff can explain a changing path or timestamp. Resolve the cause and rebuild before claiming exact equality.
2. **Executable bytes.** Compare G2 and G3 within one target and toolchain. Retain raw binaries and digests. Investigate link metadata or signing differences separately. Only identical artifacts under declared conditions qualify as [byte-reproducible](https://reproducible-builds.org/docs/definition/). Document any accepted platform exception and narrow the claim accordingly.
3. **Program behavior.** Run V2 with G1, G2 and G3. Include clean rebuilds from a different directory and independent expected failures. Agreement on a shared compiler bug remains possible.

At P5 declare the restricted feature list and verify rejection outside it. At P8 repeat with the entire compiler source and full public command set. A changed P, host, runtime or toolchain starts a new chain.

## V4 Repeat on every target

Use one frozen source revision and the same case definitions across all hosts. Run V3 locally on each native target. Compare common semantics across machines and executable bytes only inside a matching configuration.

| Target | Required evidence |
|---|---|
| `mac-arm64` | Fresh Apple silicon run, Apple Clang, validated Mach-O images, native execution and live descriptor counts. |
| `linux-arm64` and `linux-x86_64` | Distinct native Ubuntu 24.04 runs. Keep GCC and Clang results separate. Check ELF architecture, actual execution and open descriptors. |
| `windows-x86_64` | Hosted Windows x64 machine A builds and runs the chain with Zig for C. A [second machine](https://github.com/MohaMehrzad/PePoLa/blob/5ec213aad9e322932cee98390b799a825b1adc6a/verification/hosted_parity.py#L1872) verifies the exact bundle digest and replays it without rebuilding. Require distinct runner evidence and fresh child observations. Keep separate kit builds and historical physical Intel runs distinct from replay. |
| Browser | Compare the supported single-file commands against the desktop reference. Use the [WASI checks](../web/runner.test.mjs) and [live playground exercises](../web/README.md#run-the-playground-locally). Test bounded allocation and require `E002` for host file access. Record which compiler actually powers the page. |

**Check what each runner can observe.** The [Phase 5 Windows replay](https://github.com/MohaMehrzad/PePoLa/blob/5ec213aad9e322932cee98390b799a825b1adc6a/verification/hosted_parity.py#L1407) expects 39 flat archive members within a 20 MiB bundle, one JSON line per child and empty standard error. Preserve that check for its original cases. Prepare a separately versioned plan in Stage 0 for additional kit assets, sessions, raw bytes, trace output and expected errors. Include exact membership, sizes, digests, framing and exit status. Reject a missing frame, unexpected stream or changed member. Check the [browser runner](../web/runner.mjs) separately at its own boundaries, including 4,096 UTF-16 code units for run input and 2 MiB of combined output per invocation.

**Verify all four hosts.** The [Phase 5 comparator](https://github.com/MohaMehrzad/PePoLa/blob/5ec213aad9e322932cee98390b799a825b1adc6a/verification/hosted_parity.py#L2455) can succeed without the Mac summary. Require `mac_included=true` and matching revision, input manifest and case evidence before crediting four targets. Omit the Mac summary as a negative test. Check live heap, descriptor or handle counts and combined recovery capacity on every host. Retain the Mac leak check and the independent Windows replay.

**Verify a relocated installation.** In Stage 0 move the rehearsal and declared assets to a fresh directory. At P8 repeat with the extracted kit on every native target. Make the checkout unavailable and use only the installed files, recorded platform dependencies and native tools. Verify exact membership, digests and permissions. Check the [8 MiB image limit](../verification/chips.py) independently of generated C size. For Windows output, test an explicit `ZIG`, a tool on `PATH` and neither available. The [source launcher](../pepola#L154) can supply a cached Zig when neither is set. The [standalone tool](../src/build.rs#L124) has no such fallback.

Request the three embedded libraries by identity in the rehearsal. At P8 resolve real imports despite same-named local files. Exercise callable K output and hosted named output with resources, using prepared operations during the rehearsal. Remove or replace an external asset, or rebuild with a changed embedded asset. Reject unexpected bytes and confirm that an approved asset change invalidates stale output. Check help, version metadata and the offline reference in the full kit.

**Keep the [R1 legacy decision](#r1-coverage-and-exceptions).** Positive K object builds for `cortex-m4` and `rv32imac` remain required. For both [selectors](../src/cli.rs#L513), an ordinary named module should fail with `usage` and a reachable I/O effect with `E002`. Neither should publish a file. Record untested targets separately and limit the compatibility claim accordingly.

Retain the [native comparison cases](../verification/README.md#native-computers), kit checks and platform-specific failures, including wrong-architecture images and existing output files. A Rust-powered browser remains a separate compatibility result. Claim a PePoLa-powered browser only after testing its own shipped bytes.

## V5 Rehearse the switch and recovery

1. Keep the Rust compiler as the default while testing the candidate by explicit path. Compare build time, peak memory, output size and repeated-session cost against R on the same host and workload. Set acceptance budgets in 0, before seeing candidate results.
2. In a disposable installation, archive the current launcher, binary, settings, [build stamp and cached image](../pepola#L29). Switch the test launcher to the verified full build. Check the selected binary digest and run V2, including saved projects, clean builds and existing editor clients. Repeat with empty and warm caches. Check the digest of the image actually executed. A hidden Rust rebuild invalidates the result.
3. Interrupt the switch between publishing the binary and its stamp. Repeat with a missing candidate, a changed runtime asset and a failed check. Stop new builds, retain the failed evidence, restore the archived default with its matching settings, assets, stamp and image, isolate candidate caches and restart affected sessions. Restore the [link between the release binary and cached image](../pepola#L62) where the launcher requires it. Verify the executed digest, rerun the examples and rebuild a known project. Check original file hashes and previous outputs. Separately restore R from its archive and rebuild G1 without a candidate installed.
4. Require reviewed V1–V5 evidence and a separate decision before changing the default. A failed rehearsal leaves the current default in place. Record the first disagreement, reduce it to a small test and repeat affected checks from fresh inputs. Keep the recovery copy after any switch.

## Evidence record

Keep one record per attempt with the raw evidence outside the source inventory. Use **open**, **pass**, **fail** or **inconclusive** for each check. Only a pass satisfies a required check. For each of A1–A10 record the related R task, target, expected and observed success and failure cases, evidence location and verdict. A written requirement or a reference-only result leaves its Stage 0 trial open.

| Field | Record |
|---|---|
| Scope | Stage 0 rehearsal, P5 subset or P8 full build, supported features, exclusions, target, runner, date and attempt ID. |
| Inputs | B, R and P identities as applicable, tool versions, flags, host and runtime hashes, installed assets, case manifest, budgets and expected counts. |
| Routes | Each case ID, parent and child identities, actual paths and digests, invocation log, working directory, input hashes, both output streams, exit and wrong-build control. |
| Chain | Builder and pass identities at each step, C emitted and consumed, executable digests, exact differences and control outcomes. |
| Results | R1–R6, A1–A10, P1–P8 and V1–V5 verdicts in scope, actual counts, first mismatch, resource measurements, browser implementation and links to raw logs. |
| Decision | Reviewer, unresolved exceptions, permitted scope, current default, recovery data and next action. |

Return to [0-Compiler](0-compiler.md) to review milestone progress.
