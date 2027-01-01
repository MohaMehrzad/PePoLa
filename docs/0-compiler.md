<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# 0-Compiler · PePoLa builds itself

[Roadmap](../ROADMAP.md#what-comes-next) · [Stage 0](compiler-readiness.md) · [Host interface](compiler-contract.md) · [Stage 0.5](compiler-port.md) · [Validation](compiler-validation.md)

**Phase 5 → 0-Compiler → Phase 6.** First give PePoLa what it needs to build a compiler. Then write the compiler in PePoLa and use it to rebuild itself. That last step is called *self-hosting*.

**Status · Stage 0 in progress.** [R1 passed](compiler-readiness.md#r1-progress) for Phase 5 revision `5ec213a` across all four native targets. [R2](compiler-readiness.md#r2-progress) and [R3](compiler-readiness.md#r3-progress) have both passed independent adversarial verification on Apple silicon macOS against frozen reference **B** (`0` compiler extensions required; [five openly tracked deferred items](compiler-readiness.md#deferred-findings-and-known-limits) remain open). Non-macOS R2/R3 matrices, `R4–R6`, and `A1–A10` remain open. The [working compiler](../IMPLEMENTATION.md#execution-paths) is still written in Rust. Stage 0.5 starts after the readiness checks pass. The milestone labels leave the language version unchanged.

## The two stages

| Stage | What we do | How we know it worked |
|---|---|---|
| **[0 · Prepare](compiler-readiness.md)** | Preserve a working compiler. Use it to build a small PePoLa program that reads a project, stores its structure and produces C from the input. | With Rust and the checkout unavailable, the rehearsal builds and runs different results for different inputs. It recovers from failure and fits the measured workloads. All ten checks below pass. |
| **[0.5 · Build](compiler-port.md)** | Write the compiler in ordinary `.pep` files. Teach it to read programs, check them, explain mistakes and generate code. Bring over the interpreter and tools agents use to inspect changes. | The new compiler rebuilds its complete source twice without calling the Rust compiler. The builds agree, old projects still work, invalid programs still fail for the right reasons and recovery has been tested. |

## One example to follow

Open [previous.pep](../examples/previous.pep). It returns the number before its input. For zero there is no previous unsigned number.

```pepola
fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))
```

1. **Read.** In Stage 0 we check that a program can hold every byte and point to the word `previous` without losing its place when we read in pieces.
2. **Understand.** In Stage 0.5 the compiler must recognize the test for zero, make sense of the two possible answers and check the subtraction.
3. **Run.** At 42 we expect `some(41)` in eight steps. At zero we expect `none` in five. A compiler that subtracts before checking for zero can get 42 right and still crash on zero.
4. **Explain.** Give input 1 only seven steps. A correct implementation stops at the last argument of the subtraction and reports the exact location. See the [worked comparison](compiler-contract.md#follow-one-request).

This example tests a small part of the language. The [verification plan](compiler-validation.md#v2-compare-behavior) adds projects with multiple files, ownership, cleanup failures, agents and native execution.

## How we make the first compiler

We can use the existing compiler to build the first copy. Each new copy then builds the next from exactly the same PePoLa source.

```text
Existing Rust compiler  →  first copy
First copy              →  second copy
Second copy             →  third copy
```

At each step PePoLa produces C code. A separate C tool turns it into a program the computer can run. In the proposed design, a small [host](compiler-contract.md) handles contact with the operating system. The PePoLa code makes every language decision. We can keep this route while working toward self-hosting. Parallel execution and direct machine-code generation can wait.

Two copies can reproduce the same mistake. We therefore compare the code they generate, test what their programs actually do and check answers specified independently of both compilers.

## Work in order

Use this table to decide what can start. The detailed guides give each task an identifier so a failed check points back to the work that needs attention.

| First question | Work to complete | Evidence to review |
|---|---|---|
| What do we preserve? | [R1 · Baseline](compiler-readiness.md#r1-freeze-the-reference) and [V1 · Reference inputs](compiler-validation.md#v1-freeze-the-reference) | The accepted Phase 5 revision, exact tools and results from all four native targets. |
| Can PePoLa carry the workload? | [R2–R5 · Read, store, size and transfer](compiler-readiness.md#r2-read-source-and-preserve-locations) | Boundary cases, measured memory and work, plus the [interface decisions](compiler-contract.md#decisions-to-record). |
| Can implementation start? | [R6 · Readiness rehearsal](compiler-readiness.md#r6-prove-readiness-for-the-port) | A reproducible rehearsal on all four native targets, a frozen seed compiler and the [Stage 0 checklist](#stage-0-checklist) with evidence for every row. |
| Can it compile its own small core? | [P1–P5 · From tokens to C](compiler-port.md#p1-source-files-and-tokens) | A first self-build with an explicit list of supported features. All other inputs get a clear rejection. |
| Can it do the full job? | [P6–P8 · Execution, agent tools and distribution](compiler-port.md#p6-interpreter-and-execution-traces) | Repeat the build using the entire compiler. Run [V2–V5](compiler-validation.md#v2-compare-behavior), including a recovery rehearsal. |

## Stage 0 checklist

R1–R6 are the preparation tasks. **A1–A10 are the checks that decide whether those tasks are complete.** Keep one record per check and target. Link the input, command, expected result, actual result and failure control.

| Progress | Evidence |
|---|---|
| R1 · Complete | [All nine checks](compiler-readiness.md#r1-progress) passed. [Verify the frozen record](compiler-validation.md#verify-the-saved-reference) before using B. |
| R2 · Verified on Apple silicon macOS (5 deferred items open) | [R2 verification (`r2-attempt-5`)](compiler-readiness.md#r2-progress) passed `25/25` groups (`9` entries / `18` native binaries, `1,844/1,844` pre-execution planned runs, `1,588/1,588` `--resource-trace` rows checked, `439/439` multi-route parity groups, `22/22` tests normal & `-O` reversed, `8/8` compiled negative controls + restore, strict duplicate/exit/harness-hash/normalized-pin/spoof rejection, independent adversarial re-audit **PASS**). Five lower-priority items (`DEF-01`, `DEF-02`, `DEF-04`, `DEF-05`, `DEF-06`) remain openly tracked in [Deferred findings](compiler-readiness.md#deferred-findings-and-known-limits). |
| R3 · Verified on Apple silicon macOS (non-macOS targets open) | [R3 verification (`r3-attempt-3`)](compiler-readiness.md#r3-progress) passed `12/12` groups (`23` compiled entries / `46` native binaries across `r3_tables.pep`, `r3_retries.pep`, `r3_numerics.pep`; `639/639` pre-execution planned runs with exact `canonical_cmd`/symbol/blob/resource-event validation; partial-record `truncated_op` and unclosed-call `unclosed_call` rejection; `7/7` compiled negative controls; `16/16` tests normal & `-O`; reproducible `--extended-numerics` sweep `2,952/2,952` across `765` binade decimals, `8` edge controls, and `211` vectors; `0` B changes required; independent adversarial re-audit **PASS**). Non-macOS targets remain open under `DEF-05`. |
| R4 · Pending | Ready to begin sizing once authorized; not started. Measure both compiler and user workloads. |
| R5–R6 · Pending | Connect the host and install the connected rehearsal. |
| A1–A10 · Open | The reference tells us what to preserve. Only the PePoLa rehearsal and its supporting trials can pass these checks. |

| Check | Evidence required before Stage 0.5 | Work this protects |
|---|---|---|
| **A1 · Run independently** | [The installed rehearsal](compiler-readiness.md#r6-prove-readiness-for-the-port) works without Rust. A good request after a failure matches a fresh run. | P5, P8 |
| **A2 · Fit the whole job** | [Combined workloads](compiler-readiness.md#r4-size-the-compiler-and-its-work) cover both sizes of compiler, dense input and deep interpreted calls. | P1–P6, P8 |
| **A3 · Update tables safely** | [Helpers and loops](compiler-readiness.md#r3-store-names-and-nested-expressions) share real working data. A failed update preserves earlier rows. | P1–P5 |
| **A4 · Report the first error** | [Mixed errors](compiler-readiness.md#r1-freeze-the-reference) and [retried checks](compiler-readiness.md#r3-store-names-and-nested-expressions) preserve error order and ownership. | P3, P4, P7 |
| **A5 · Generate C in order** | [A change in the final record](compiler-contract.md#planning-and-delivering-c) changes an early header and the running program. Incomplete output stays private. | P5, P8 |
| **A6 · Handle every channel** | [Source, values, sessions and traces](compiler-contract.md#input-and-output-channels) obey their own size, framing and error rules. | P1, P2, P6–P8 |
| **A7 · Keep budgets separate** | [A program retains its full allowance](compiler-contract.md#independent-program-budgets) while the compiler holds data and performs its own work. | P6, P7 |
| **A8 · Reuse only valid state** | [Sessions](compiler-contract.md#what-a-session-keeps) preserve valid results through repeated requests and discard stale work. | P7, P8 |
| **A9 · Identify every executable** | [The test runner](compiler-validation.md#v1-freeze-the-reference) detects a substituted compiler even inside a child process. | P1–P8 |
| **A10 · Run after installation** | [A relocated installation](compiler-contract.md#compiler-entry-and-installed-files) can find its libraries and runtime. Every supported command and target has a recorded scope. | P3, P5, P8 |

## When to move on

**Before extending the seed.** Keep B unchanged. Reproduce any missing capability in the agreed subset, measure a smaller alternative and log the change proposed for R. Repeat V1 on R at R6.

**Before Stage 0.5.** Review R1–R6 and A1–A10 together. If a check fails, save the first disagreement and fix the underlying prerequisite. Repeat affected checks after a change to the seed, host, data layout or platform tools. A successful rehearsal lets us begin the real compiler. The first self-build still lies ahead at P5.

**Before Phase 6.** Review the [evidence record](compiler-validation.md#evidence-record) for the full compiler. Keep the first mismatch and its input visible whenever a check fails. Close 0-Compiler only when the required checks pass. Track the browser implementation separately from the native builds.

**Changing the default is a separate decision.** Keep the Rust compiler available for day-to-day work and recovery until that decision. A successful self-build alone leaves the launcher, downloads and published site unchanged.
