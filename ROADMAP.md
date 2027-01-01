<a href="index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa roadmap for the two target computers

[Run the language](README.md) · [Manual](LANGUAGE.md) · [Evidence](verification/README.md)

**Phase 5 · Bounded resources and explicit cleanup.** The [0.2.3 report](HARDENING.md) covers Phases 4A–4D, and [Phase 4D](docs/phase-4d.md) established [caller review](verification/README.md#review-an-edit-from-its-callers), [independent requirements](verification/README.md#supply-one-required-result) and [five bounded studies](docs/phase-4d.md). Phase 5 now implements the initial resource slice—bounded `byte_buf`, scoped read-only `using_file`, explicit `!{alloc,cancel,io}` effects, double-failure `io_failure`, cooperative cancellation, per-identity `--resource-trace` conservation, and Two-Layer Abort vs. host-boundary supervisor reclamation—leaving pools, arenas, device queues and parallelism for later milestones.

PePoLa is a systems programming language for AI agents, from those that can make one constrained choice to those that can design a system. Keep one meaning for ordinary `.pep` source, adapt assistance to demonstrated ability and judge the result by correct changes that preserve behavior. Compilation, checking and execution stay independent of any model, training process or service.

The native targets are Apple silicon macOS (`mac-arm64`), Linux ARM64 (`linux-arm64`, Ubuntu 24.04 LTS glibc baseline), Linux x86-64 (`linux-x86_64`, Ubuntu 24.04 LTS glibc baseline) and 64-bit Windows (`windows-x86_64`, verified on hosted `windows-2025` VMs with historical Intel PC 0.2.3 receipts preserved separately). Each operating system provides startup and services. The [research roadmap](docs/roadmap.md) maps the original milestones to this sequence. The old board proposal has been retired.

## Phase 4 · Version 0.2.3

**The verified baseline covers 4A–4C.** The [hardening report](HARDENING.md) covers the current fixes and retains the earlier accounting of 43 findings against 0.2.1. Hardware results, language checks and agent usability each answer a different question.

| Work | Working result | Acceptance status |
|---|---|---|
| 4A · Native execution | Verify the compiler and standalone programs on both CPUs, including typed input, Unicode, floats, traps, exact budgets and repeated frame processing. | **102/102 on each computer.** The Intel PC [repeated the same 38-file payload](verification/results/v0.2.3/windows-repeat.json). Each kit ran eight entries at `-O0` and `-O2` for 16 local builds. [Hardware](verification/results/v0.2.3/chips.json) · [Local comparison](verification/results/v0.2.3/kits.json) |
| 4B · Language and libraries | Isolated module declarations, direct imports, mutable locals, owned fixed lists, text, signed integers, binary32, records and enums. | **Implemented.** Large and tiny vectors and interpolation endpoints now have [regression cases](verification/boundaries.pep). [Exact length checks](verification/results/v0.2.3/norms.json) cover overflow and halfway cases. Native capacity limits remain explicit. |
| 4C · Agent tools | Offline guide, inspected expressions, repair suggestions, candidate selection, session reuse and `check --native`. | **Implemented for the current subset.** The compiler distinguished the intended choice across 48 orderings of eight authored menus. The current companion follows caller edges, checks expected traps and reports exact work mismatches. |

### Repeat the verified 4A run on the Intel PC

1. Use the configured connection for the intended Intel PC. Verify the saved host key and processor identification. Keep the SSH destination private. The [offline verification archive](verification/README.md#full-run-without-ssh) can also collect the PC observations locally.
2. Compare the [same suite](verification/README.md#verify-the-authorized-pc) on the Mac and the PC. Reuse the exact Windows payload associated with this Mac run or build both again. Include the Windows compiler itself and programs at both optimization levels. Require exact case counts, semantic agreement and named CPU and OS evidence.
3. Confirm that the transferred files match the local hashes and that the remote scratch directory is gone. Check both the PowerShell inventory and the native decoder's CPUID result. A cross-build, a local PowerShell rehearsal or a different computer cannot satisfy this test.
4. Keep the first divergent record, input and flags on failure. Build kits only from the matched files. Run each kit’s optional `-Build` check on its own CPU, including Windows-local compilation. Compare the two receipts before updating the [source manifest](verification/README.md#archive-checks).

## Phase 4D · AI-native language validation

**First comparison.** All four local respondents failed to repair an unfamiliar PePoLa fault from the issue alone. The [decision record](docs/phase-4d.md) separates actual repairs, correct decisions to keep working programs and selections from a menu. Assisted Rust also produced no issue-only repairs. The [adoption assessment](docs/agent-adoption.md) documents the earlier public counterexamples.

| Order | Question | Evidence for the decision |
|---|---|---|
| P0 · Meaning | Where do agents misread direction or equality? | Predict results, then write the rule. Vary comparison vocabulary and rendering independently. Preserve operand order, first trap and exact work limits. |
| P0 · Behavior | Can the tool distinguish intent from a shortcut? | Independently specified obligations, failing witnesses and separate outcomes for proof, samples and unresolved checks. Include a correct unchanged program. |
| P0 · Callers | Does a change in a dependency preserve its users? | Bind the edit and validation root to the exact inputs. Reject stale changes and rerun caller checks in an isolated project. |
| P1 · Assistance | Which facts and how much help are worth their cost? | Compare compact context with full files. Measure discovery, retries, missing facts, escalation and a second agent’s follow-up. |
| P1 · Adoption | Does PePoLa improve verified work? | Compare plain and assisted PePoLa with plain and equally assisted alternatives. Add a deterministic host without a model. Report failures and cost for each capability group and skill. |

**Three separate follow-ups.** A [short execution route](docs/phase-4d.md#execution-before-location) produced no repairs in 64 matched pairs. With an [already identified expression](docs/phase-4d.md#one-known-expression), the 7B respondent fixed four of 12 faults when asked for just the expression. None of the smaller respondents repaired a fault in that study. The host still supplied the location, rule and verification cases. On [three-flag tasks](docs/phase-4d.md#boolean-replies), enforcing the output format eliminated malformed replies. Only the largest respondent gained correct decisions, from six to eight out of 16.

**One more decision at a time.** [The fifth study](docs/phase-4d.md#one-required-result) tested a known expected result, a genuinely missing requirement, comparison reading, one-expression writing and a handoff. It recorded 4,992 responses. The independent host resolved all 48 supported questions and withheld all 24 unsupported ones. Given complete finite requirements and two implementations, the caller checks kept all 12 working originals and proposed all 12 corrections. The host was given the alternatives. It did not discover the repairs.

**Review before Phase 5.** Keep [caller checks](verification/README.md#review-an-edit-from-its-callers), [ordering](verification/README.md#check-an-ordering-requirement) and [score](verification/README.md#check-the-full-score-contract) proofs, [short traces](verification/README.md#start-with-a-symptom) and [single-expression tasks](verification/README.md#request-one-expression). Use [explicit requirements](verification/README.md#supply-one-required-result) to derive small test tables. Escalate a missing fact to the requirement owner. Retain the [evidence criteria](docs/phase-4d.md#evidence-required-to-move-on) for independent repairs, incomplete information and cost. Keep the grammar stable and defer adoption claims.

## What comes next

| Stage | Deliverable | Evidence required before expanding scope |
|---|---|---|
| 5 · Resources | **Initial slice implemented with 4-platform parity (macOS ARM64, Linux ARM64, Linux x86-64, hosted Windows x64).** Extended [local ownership](LANGUAGE.md#bounded-buffers-scoped-files-and-effects) to bounded `byte_buf` allocation, explicit `!{alloc,cancel,io}` effects, scoped read-only capability-slot `using_file`, explicit double-failure `io_failure`, cooperative `cancelled()`, per-identity `--resource-trace` accounting and Two-Layer Abort vs. host-boundary supervisor reclamation across Rust and C11 plus WASM `!{io}` gating (`E002`). | Verified ordinary return, early error, trap, `L001` exhaustion, failed acquisition, double failure, `close_uncertain` recovery transfer, moves (`R001` + `moved_at`), concurrent borrows vs. conflicting edits, cancellation, per-ID conservation, Mach-O/ELF64/PE32+ validation, Linux ARM64/x86-64 `O_NOFOLLOW` ABI, Windows `CreateFileW` reparse rejection, and zero-leak open sessions (`/proc/<pid>/fd` on Linux and `GetProcessHandleCount` on Windows). Pools, arenas, device queues and Phase 6 await owner approval. |
| 6 · Parallel programs | Add [scoped workers](docs/parallel.md), disjoint data partitions, joins, bounded communication and explicit cancellation. | Demonstrate real simultaneous progress and deterministic ownership transfer on the two CPUs. Force a blocked send, receiver failure, cancellation and competing shutdown. Identify the waiting operation and its wakeup condition. |
| 7 · Application paths | Build small end-to-end applications on the [workload specifications](docs/workloads.md). Add package versioning, platform libraries, a source debugger and incremental native compilation where measurements justify it. | Show persisted application state, concurrent backend requests, reversible infrastructure changes, a rendered scene and a playable loop. A calculation alone cannot establish an application result. |
| 8 · Edition and usability | Stabilize syntax, libraries, diagnostics and artifact formats. Repeat the Phase 4D comparisons on the expanded language and realistic projects. | Confirm with fresh, independent tasks, matched help, calibrated capability groups, regression limits, maintenance effort and compatibility checks. Keep each claim within its tested scope. |

Phase 4D brings agent usability into language design before the larger features. Repeat its checks as resources, threads and applications arrive. Today’s canonical source uses named calls. Additional relation names such as `gt` and `ge` and [compact infix](docs/notation.md) remain experimental. No new command, grammar or safety guarantee follows from this roadmap.
