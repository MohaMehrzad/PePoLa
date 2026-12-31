# PePoLa handoff for Gemini xHigh Neon Orchestrator

**31 December 2026 · PePoLa 0.2.3 · MIT · Phase 4D**

> **Start with H1. Hold Phase 5.** The last change published the Phase 4 work and recorded the audit. All eleven items remain open. The owner paused fixes. On receipt, inspect the checkout and report the starting state. Begin remediation only when the owner resumes it. Starting Phase 5 requires a separate decision after review.

PePoLa is a systems programming language for AI agents of different capabilities. Keep one meaning for ordinary `.pep` source. Give a weaker agent a smaller, independently checkable task. The compiler, tests and runtime must work offline without any model, training, account or service. Preserve named calls, explicit limits, deterministic diagnostics and native execution under **Apple silicon macOS and Intel x86-64 Windows**.

**Audit scope.** The second correctness review confirmed no critical issue. It recorded one high finding, four medium findings and six secondary observations. It covered functional correctness and conformance. It did not include security testing or new model trials.

## Where to start

1. From the repository root, read [AGENTS.md](../AGENTS.md) and [Contributing](../CONTRIBUTING.md). Check the revision and local changes. Preserve work already present. If the revision differs, check which findings have new evidence before assigning them.
2. Read the [second correctness audit](phase-4-audit.md) for the eleven IDs. Keep its evidence separate from the [earlier hardening report](../HARDENING.md), which also uses short IDs. The [root roadmap](../ROADMAP.md#what-comes-next) owns the schedule. The [manual](../LANGUAGE.md) describes the working language.
3. Locate the original review if available. Report the revision, the available evidence, the H1 failure you expect and the control that would catch an overcorrection. If work is still paused, stop there.

```sh
git status --short --branch
git rev-parse HEAD
git log -1 --oneline
git diff --stat f30469e7f7581a153d5b2fa0e4460f1a1796f016 -- .
```

### What shipped and what is local

- [`main` at `f30469e`](https://github.com/MohaMehrzad/PePoLa/commit/f30469e7f7581a153d5b2fa0e4460f1a1796f016) advanced from 0.2.2 at `7d1e37c`. The 143 changed paths include caller and requirement checks, vector length rounding, compiler and playground changes, verification records and the audit.
- [All four GitHub jobs passed](https://github.com/MohaMehrzad/PePoLa/actions/runs/52995462338) and [Pages](https://mohamehrzad.github.io/PePoLa/) deployed 0.2.3. Those checks did not close the audit. The separate `site-preview` download remained on 0.2.2. No 0.2.3 tag or release was created.
- The reviewed 282-file source ZIP and the 283-file published tree differ only by the audit and its generated manifest entry. The [audit](phase-4-audit.md#scope-and-evidence) identifies the original ZIP by digest. Keep historical packages and observations intact.
- The local review lives in `pepola-out/phase-4-review-20261231/`. Its `README.md`, `cases/`, `evidence/` and `SHA256SUMS` belong together. A GitHub checkout omits them. If absent, use the public audit and the cases below to write new regression tests once authorized. Label them as reconstructions. Keep private evidence, transcripts and machine connection details out of Git and external prompts.

## First implementation task once Phase 4 resumes

**H1 · High · A second application can lose its test budget.** Start in [the caller tests](../verification/test_edits.py) beside `test_all_scope_never_loses_a_module_or_test_only_edge`. Establish the failing comparison before changing discovery.

1. Read [`discover` and `assess`](../verification/edits.py) at lines 421–479 and 815–837 of the baseline. Discovery walks resolved edges back to the edit but selects tests from unit zero. Compare [`suite` and `test`](../src/cli.rs) at lines 697–704 and 724–764. The compiler runs tests from **every loaded module** on one budget per package.
2. Use a shared module with a tested function, a caller whose `main` reaches it and a sibling whose `main` is independent. The sibling loads the shared test alongside another test. Start [caller review](../verification/README.md#review-an-edit-from-its-callers) with `"scope":"all","roots":[]`. Supply independent cases for the real caller, inspect again and use the fresh `base` and `before`. Compare the same edit in isolation and in the sibling package.
3. Keep roots whose `main` reaches the edit distinct from packages reached solely through tests. Check those packages through `test_only` with their own complete suites. Preserve source identities, static edges including untaken branches, stale-input rejection and read-only proposals. An unrelated import alone is insufficient.
4. Inspect `discovery` as well as the verdict. The fare case scanned three files but listed only `price.pep` under `test_only`. Require `other.pep` there too. Manually adding it as a caller fails because its `main` never calls the edited function. Check both sides of the budget boundary to rule out a change that always refuses proposals.

| Case | Baseline observation | Required after repair |
|---|---|---|
| Direct, transitive, both tests imported, local edge, local indirect edge | The first three layouts incorrectly returned `propose` at fuel 10. The two local layouts already blocked. | All five return `inconclusive` at 10 and `propose` at 11. The original sibling takes 9 steps. The edited sibling exits 4 at 10 and succeeds at 11. |
| Default-budget fare case on both computers | Correcting equality satisfied all four caller cases. The sibling went from 999,999 steps to `L001` at 1,000,000 with `complete:false` during `test_price`. | The incomplete sibling blocks the proposal. Preserve the equality result and original source bytes. Never increase the budget to pass. |

### Replay from the local review

After authorization, inspect the fixtures and run in a disposable checkout with the matching compiler. The Mac commands assume Rust 1.92, Python 3.11 or newer and Apple Command Line Tools. The review path below assumes the local folder is present. It can also point to the intact original folder outside the checkout.

```sh
review=pepola-out/phase-4-review-20261231
cargo build --locked --offline --release
./target/release/pepola --version
python3 -B "$review/cases/recheck.py" --native --json
```

For 0.2.3, expect exit **1** and `failed` containing H1 and M1–M4. Exit **2**, missing JSON or an exception means the run did not complete. Exit **0** covers only these five checks. The script is version-bound and runs locally. It cannot establish a new Intel run. For H1, isolate `cases/suite_discovery.py` and `cases/caller_flow.py --native`. Compare with `evidence/suite-discovery.json` and `evidence/caller-flow.json`.

## Continue through the other ten items

After H1, verify edit and format round trips (M1–M2), then correct the evidence checks (M3–M4 and S4) before trusting a new hardware report. Finish the browser and agent checks (S1–S3) and align the guides (S5–S6).

**Suggested assignments.** Keep H1, M1 and S3 with one owner of `verification/edits.py`. Coordinate M4 and S4 through one owner of `verification/receipts.py`. Keep M3 and S6 together for the kit count. Give a separate reviewer the expected outcomes before showing them the patch. Integrate one change at a time and rerun dependent checks.

| ID | Start here | Evidence needed to close |
|---|---|---|
| M1 · Token boundaries | [`candidate`](../verification/edits.py) lines 639–661 and [preview](../src/cli.rs) lines 859–869 | Replace `add(n,1)` immediately before `fn` with `n` and with `n `. No `nfn` or `3fn`. Compare `add(n,0)` against `3`. Adjacent and newline-separated declarations give the same valid winner. Reparse the applied bytes, compare with preview and preserve every byte outside the span. |
| M2 · Package size | [Formatter](../src/cli.rs) lines 403–417 and [loader](../src/package.rs) lines 355–365 | Save the printed entry into a copy and reload all imports. A 262,143-byte package may grow by one byte. At 262,144 bytes, reject overflow before returning unusable output. Keep the 65,535-byte per-file limit. |
| M3 · Unexecuted kit plan | [`build_results`](../verification/kit_checks.py), [kit generation](../verification/package.py) | Test both `executed:false` and a real hardware report. Handle missing `runs` explicitly. Either compare supported build facts or explain the hardware prerequisite. Preserve truthful `START.md`, regenerate matching kits and confirm all 16 executed results. |
| M4 · Duplicate observations | [`check_repeat`](../verification/receipts.py), [`compare`](../verification/pc_suite.py), [`verify`](../verification/chips.py) | Validate both observations against the same plan, then compare equivalent representations. Reject exact and receiver-format copies of the first run. Accept the genuine pair. Timing differences alone cannot establish independence. |
| S1 · Playground arguments | [`argumentsFor`](../web/runner.mjs), [browser tests](../web/runner.test.mjs) | Compare compact and spaced arrays, constructors, nesting and quoted text against independent argument lists. Preserve string whitespace and escapes. Exercise Run and Trace in Chromium, Firefox and WebKit on the regular and portable sites. |
| S2 · Trap location | [`observed_case` and `explain`](../verification/diagnose.py), [tests](../verification/test_diagnose.py) | After 12 branches, brief and full output still identify `cost` in `rates.pep` at bytes 36–44. Keep the actual location separate from the caller and expected location. |
| S3 · Parameter order | [Encoding and input validation](../verification/edits.py) | For `main(z:bool,a:u32)`, expose declaration order explicitly across Python and CLI JSON. Check with sorted keys and mixed types. Preserve existing evaluation order. |
| S4 · Session evidence | [Incremental records](../verification/incremental.py), [validation](../verification/receipts.py), [tests](../verification/test_evidence.py) | Keep the complete originals passing. Reject one copy missing all 31 session rows and another with changed fallback call and reuse data. Inspect these results separately from M4. |
| S5 · Session restart | [Hardening report](../HARDENING.md) line 39, [session rules](../LANGUAGE.md#reuse-an-open-session), [reader](../src/session.rs) | Verify that invalid UTF-8 or a 65,536-byte request terminates with exit 2. An ordinary invalid option permits the next check. Correct the guidance and regenerate its page. |
| S6 · Kit inventory | [Archive guide](../verification/README.md#archive-checks), [kit validator](../verification/kit_checks.py) | Recount both actual archives. The 0.2.3 manifests cover 41 Mac and 38 Windows files including the MIT license and excluding `SHA256SUMS`. Correct the old 40/37 guidance and regenerate its page. |

**Local evidence map.** Under `evidence/`, use `regressions-mac.json` and `regressions-windows.json` for M1–M2, S2 and S5. Use `kit-comparison.json` and `kit-recovery.json` for M3 and S6, `receipt-checks.json` for M4 and S4, `playground.json` for S1 and `input-order.json` for S3.

M1–M3 also affected 0.2.2. H1 and the M4 repeat check first appeared in 0.2.3. The existing M3 replay expects successful comparison. If the agreed contract requires an explicit prerequisite error, preserve the original replay and separately test that exact error plus the executed success path. Record the difference.

## Phase 4 completion report

For each ID record **revision, reproducer, expected and observed result before and after, changed files, passing control, target, evidence and remaining limit**. Keep a blocked or untested item open. Report the first divergence. Never rewrite old observations to match a new run.

- Run [the build and test checks](../verification/README.md#build-and-test) on one frozen candidate. The baseline had 72 Mac tests per profile, 68 applicable Windows tests per profile and 150 companion tests per system. Compare test names and outcomes. Allow new regressions to increase counts.
- Use the [two-computer procedure](../ROADMAP.md#repeat-the-verified-4a-run-on-the-intel-pc) on the actual Apple M4 Pro and Intel Core i9-14900 with the same payload. Repeat Windows, compare the 102 hardware cases per run, verify 16 local builds per system at `-O0` and `-O2`, and confirm remote scratch cleanup. Keep hosted CI, cross-builds and physical runs distinct.
- Repeat [value and memory checks](../verification/README.md#values-failures-and-memory), 32,768 vector cases, session equivalence and agent controls. Rebuild [affected guides and playground](../web/README.md), verify the [source manifest](../CONTRIBUTING.md#keep-source-and-outputs-together) and keep private evidence outside the source package.
- Review [Phase 4D decisions](phase-4d.md#evidence-required-to-move-on). Retain named calls, optional help, independent caller facts and escalation for missing requirements. The 4,992 responses measure different tasks. Selection from supplied alternatives does not establish independent repair. Retire those tasks from blind evaluations. Ease of use for the weakest agents remains unproven.

**Decision point.** Present the eleven dispositions, evidence gaps and a recommendation to the owner. Wait for a Phase 5 decision. Keep publication, releases and the separate preview branch outside this handoff.

## Phase 5 after approval

**First deliverable — a resource contract and executable acceptance cases.** Start with [current fixed-list ownership](../LANGUAGE.md#variables-and-owned-lists), [the R proposal](resources.md) and the [implementation map](../IMPLEMENTATION.md#execution-paths). The proposed `using`, `ref` and `mut` forms remain design sketches. Current `!{}` declares no external effects. Specify how a program requests authority for file access and how unsupported targets reject it before adopting syntax.

**Suggested first program.** Read up to four bytes from one authorized temporary file into one owned buffer. For a file containing the bytes `01 02 03 04 05` in hexadecimal, sum the first four and return `10`. For an empty file, return `0`. Require one close and one buffer release in both cases. Add a compile-time rejection for reuse after move and a forced read error followed by a close error.

| Order | Work and code entry points | Evidence before continuing |
|---|---|---|
| 1 · Define the contract | Specify capacity, initialization, ownership transfer, loan lifetime, file acquisition, cleanup, effects, fuel, diagnostics and cancellation points. Use [the double-failure example](resources.md#a-file-that-fails-twice). | Record the result, first failure, secondary errors and owner of every live identity on each exit. Resolve the trap boundary below. |
| 2 · Check the buffer | Trace [operation forms](../src/data.rs), [access states and joins](../src/check.rs) and [ownership checks](../src/check_data.rs). Start with whole-owner moves and bounded views. | Reject use after move, conflicting loans, escaping views, inconsistent branch states and invalid loop back edges before execution. Keep existing fixed-list programs working. |
| 3 · Implement reference behavior | Follow [evaluation](../src/eval.rs) and [module values](../src/eval_data.rs). Introduce bounded allocation, then one scoped file adapter. Use a deterministic test adapter to force errors, then exercise real temporary files. | Check normal return, early error, exhaustion, failed acquisition, transfer, cancellation and failed cleanup. Failed open skips body and close. Read plus close failure keeps read primary. A consumed handle receives no second close. |
| 4 · Match native behavior | Trace [module lowering](../src/module_c.rs) and [native execution](../native/module.c). Test [CLI](../tests/commands.rs), [native programs](../tests/native.rs), inspection, traces and session reuse. | Compare the interpreter and native builds on both CPUs for values, diagnostics, evaluation order, exact limits and resource histories. Preserve offline operation and the playground’s existing lack of host file access. |

**Resolve traps explicitly.** The [roadmap](../ROADMAP.md#what-comes-next) requires a trap test. The [proposed proof](resources.md#proposed-proof-obligation) excludes aborts from managed cleanup. Specify and test what happens on a trap and on fuel exhaustion separately. If work can survive an abort, define a surviving owner or forbid that work. Never report an aborted operation as a successful close.

**Check what an agent can see.** In a rejected reuse case, show the moved binding, location and ownership state. Let a small agent inspect one expression and choose between an invalid reuse and a valid transfer. Have the host verify the caller and cleanup trace independently. Report selection and independent authorship separately.

**Exit evidence.** Track each allocation and handle by identity. For each scope check `opening + created + imported = released + exported + closing`. Verify one owner per live identity, no double release, bounded peak bytes and no unresolved obligations when claiming reclamation. A balanced total alone can hide a leak. Preserve unresolved cleanup under an accountable owner and deny reuse.

Stop at the resource review. Program threads belong to Phase 6. Applications, services, infrastructure, rendered scenes and games belong to Phase 7. Keep claims limited to the cases actually demonstrated.
