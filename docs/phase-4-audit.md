# Phase 4 · Second correctness audit

**Status on 31 December 2026 — Remediated and verified on both target computers.** The sections below preserve the completed audit record of the published PePoLa 0.2.3 baseline intact. The [remediation and dual-platform verification section](#local-remediation-and-dual-platform-verification) records the root-cause fixes, regression tests, and physical hardware observations for all 11 items.

**0 critical issues confirmed · 1 high · 4 medium · 6 secondary observations**

The highest priority is H1. An agent following the recommended caller review can receive a proposal that fixes the reported problem while preventing another application's tests from finishing.

[Phase 4D](phase-4d.md) · [Prior hardening](../HARDENING.md) · [Verification guide](../verification/README.md)

## Scope and evidence

The audit covered functional correctness and conformance on an Apple M4 Pro Mac and an Intel Core i9-14900 Windows PC. It excluded security testing and new model trials. The findings describe the cases examined. They do not establish that every other program or agent workflow is correct.

The reviewed candidate included local changes on top of `main` at `7d1e37c`. That commit alone identifies the 0.2.2 baseline. The reviewed 0.2.3 source ZIP had SHA-256 `4f2966b54c7903345405991aef3bba382b6bd35d676372d2a655120dbc04d513`.

The original report, fixtures and observations are in the local `pepola-out/phase-4-review-20261231/` directory and the adjacent ZIP. These artifacts are outside version control. Evidence filenames below are relative to that directory's `evidence/` folder. The saved `recheck.json` lists all five primary findings. The six secondary observations were recorded separately.

## H1 · High · Caller review misses a suite that runs an imported test

**First observed in 0.2.3 on both computers.** The fare rule required payment equal to the fare to count as sufficient. Replacing `lt(fare,paid)` with `if(lt(paid,fare),false,true)` corrected all four supplied input pairs. With `"scope":"all"`, the reviewer scanned three files, reported no missing callers and returned `propose` with `proved_within_scope` for the supplied caller.

| State of the second application | Observed result |
|---|---|
| Original source | Both tests passed in 999,999 steps. |
| Exact proposed text applied to a private copy | The suite reached 1,000,000 steps during `test_price` and returned `L001` with `complete: false`. |
| Second application supplied explicitly | The reviewer rejected it because its own `main` did not call the edited function. |

The compiler runs tests from all loaded modules against one package budget. Caller discovery considered only functions defined in the entry file when selecting suites. The imported test could therefore pass in isolation while exhausting the shared budget in another package. The review tool itself left the source untouched.

**Evidence needed for closure.** Discovery includes each package whose loaded tests reach the edit, even if its own `main` does not. An incomplete suite blocks the proposal. In the smaller reproduction, all five layouts should return `inconclusive` at ten steps and permit the correct proposal at eleven. The default-budget fare case should also block the proposal on both computers.

See [caller discovery](../verification/edits.py), [test execution](../src/cli.rs), `caller-flow.json` and `suite-discovery.json`.

## Medium findings

### M1 · Editing can merge adjacent tokens

**Present in 0.2.2 and 0.2.3.** In valid source ending an expression with `add(n,1)fn`, preview accepted the replacement `n`. Applying it to the original byte range produced `nfn` and failed with `P001`. A submitted trailing space disappeared during canonicalization. In a comparison of `add(n,0)` and `3`, the second alternative produced `3fn` and prevented selection of the valid first alternative.

**Evidence needed for closure.** Adjacent and newline-separated declarations yield the same winner. The resulting source parses like the preview, preserves bytes outside the selected range and respects size limits.

See [expression replacement](../verification/edits.py), `regressions-mac.json`, `regressions-windows.json` and `baseline-022.json`.

### M2 · Formatting can exceed the package size limit

**Present in 0.2.2 and 0.2.3.** A valid 262,144-byte package passed formatting. Saving its printed entry added a final newline, bringing the total to 262,145 bytes. The next check failed at imports with exit 4 and `L001`. The formatter only printed the output. The 262,143-byte control still loaded after formatting.

**Evidence needed for closure.** Successful output still loads with the same imports. If the formatted package would exceed the limit, the formatter reports the size problem before returning unusable output. The one-byte-below control still succeeds.

See [formatting](../src/cli.rs), [package loading](../src/package.rs) and the regression records listed under M1.

### M3 · Kit comparison assumes a hardware run already exists

**Present in 0.2.2 and 0.2.3.** The Mac and Windows kits each passed 16 builds. The combined 0.2.3 comparison raised `KeyError: 'runs'` because the cross-build plan correctly recorded `executed: false` and contained no Windows observations. The older comparator failed on the absent `processor` field.

**Verified workaround.** Completing the hardware run before packaging, rebuilding the kits from the retained binaries and verifying them again produced 16 matching results. Changing only the execution record left `START.md` inconsistent with the archive.

**Evidence needed for closure.** The comparator handles both record types without an uncaught exception. A build plan stays unexecuted until hardware evidence exists. If execution is a prerequisite, the command explains it clearly. The completed hardware workflow still matches all 16 results.

See [kit comparison](../verification/kit_checks.py), [packaging](../verification/package.py), `kit-comparison.json` and `kit-recovery.json`.

### M4 · Repeat-run validation compares different record formats

**New check in 0.2.3.** The checker rejected an exact copy of the first Intel run. It accepted all 23 receipts when the same 102 observations were expressed in the receiver's ordinary format, which omits the harness's added arguments.

**The original saved runs differed.** The two decoder measurements differed and the other 100 deterministic results agreed. The audit found a gap in duplicate detection and no evidence that the recorded run had been reused.

**Evidence needed for closure.** Both forms of the duplicate are rejected after validation against the same plan. The original pair remains accepted. Independent execution requires evidence beyond timing variation.

See [receipt validation](../verification/receipts.py), [hardware observations](../verification/chips.py) and `receipt-checks.json`.

## Six secondary observations

These remain open and are excluded from the severity totals above.

| ID | Recorded behavior | Evidence needed for closure |
|---|---|---|
| S1 · [Playground inputs](../web/runner.mjs) | All 48 compact trials passed and all 48 equivalent spaced trials failed across Run and Trace in Chromium, Firefox and WebKit. The playground split `[1, 2]` into two arguments. | Compare against independently specified arguments for arrays, constructors, nested values and quoted text. Preserve spaces inside strings. |
| S2 · [Trap location](../verification/diagnose.py) | After 12 branch choices the brief diagnosis omitted the actual file, `rates.pep`, for the trap in `cost` at bytes 36–44. The caller was `main.pep`. | Brief and full output identify the actual file and span separately from the expected location, even when the route is shortened. |
| S3 · [Parameter order](../verification/edits.py) | For `main(z:bool,a:u32)`, Python retained `z,a` while the CLI serialized the input object as `a,z`. Internal evaluation used the right order. | Clients can read declaration order explicitly without relying on JSON object key order. |
| S4 · [Session evidence](../verification/receipts.py) | The checker accepted a copy missing all 31 incremental session records. It also accepted a separate copy with changed fallback call and reuse data. The actual records were present. | Both altered copies fail and the complete original records pass. |
| S5 · [Session restart](../HARDENING.md) | The hardening guide says later requests run after framing errors. A 65,536-byte line terminated the session with exit 2. An ordinary invalid option allowed the next check. | Guidance agrees with the [language manual](../LANGUAGE.md) on terminal framing errors and recoverable request errors. |
| S6 · [Kit inventory](../verification/README.md) | The guide lists 40 Mac and 37 Windows files. The actual manifests cover 41 and 38 respectively, including the MIT notice and excluding the manifest itself. | Documented counts match the contents of both verified archives under the same counting rule. |

The supporting records are `playground.json`, `regressions-mac.json`, `input-order.json`, `receipt-checks.json`, `regressions-windows.json` and `kit-comparison.json`, respectively.

## Passing controls from the audit

| Check | Recorded result |
|---|---|
| Rust tests | Mac passed 72 in each of debug and release. Both Windows compiler builds passed the same 68 applicable tests. |
| Companion checks | 150 passed on each platform. |
| Hardware suite | 102 passed on Mac and 102 on each of two Intel runs. |
| Values and storage | 1,769 cases matched per build mode. |
| Vector length | 32,768 inputs checked on each host. |
| Allocation accounting | All 25 Mac cases ended with zero live instrumented buffers, including 16 forced allocation failures. |
| Agent tooling | 232 session responses per host matched fresh commands. All 1,944 synthetic witness replies received the expected decisions. |

The checks overlap. Allocation observations cover only the instrumented paths. The portable playground was tested offline after loading from loopback. Direct `file://` navigation remained unverified.

**Historical audit disposition (baseline `f30469e`).** At the close of the audit above, all eleven items were open, H1 had priority, and Phase 5 remained on hold.

## Local remediation and dual-platform verification

All 11 audit items (H1, M1–M4, and S1–S6) have been remediated locally in the working tree without modifying the preserved 0.2.3 baseline receipts under [verification/results/v0.2.3](../verification/results/v0.2.3/). Fresh post-remediation observations are stored outside version control under `pepola-out/phase-4-remediated-20261231/`.

### Remediation summary

| ID | Root-cause change | Added regression coverage | Verification status |
|---|---|---|---|
| **H1** | [edits.py](../verification/edits.py) keeps local `main` (`unit == 0`) for `required`, selects `test_only` siblings whenever any reachable loaded test (`test_*` in any unit) reaches the edit, and blocks approval (`inconclusive`) when a sibling suite is incomplete (`complete: false` / `L001`). | [test_edits.py](../verification/test_edits.py) (all 5 layouts at fuel 10/11, unrelated import control, no-`main` imported-test sibling, incomplete baseline sibling) | **Closed locally** — `recheck.py --native`, `caller_flow.py --native` (default 1,000,000-step budget), and `suite_discovery.py` pass on Mac and Windows. |
| **M1** | [edits.py](../verification/edits.py) splices replacements with minimal lexer-aware spacing (`splice()`) only when adjacent word/number tokens would merge, preserving all bytes outside `[lo, hi]` and handling `fmt` `L001` cleanly. | [test_edits.py](../verification/test_edits.py) (`['n']`, `['n ']`, `['add(n,0)', '3']` with and without newline separation) | **Closed locally** — passes on Mac and Windows. |
| **M2** | [cli.rs](../src/cli.rs) validates aggregate formatted package size (`canonical.len()` + imported units' raw bytes, including embedded standard modules) against `MAX_PACKAGE` (262,144 B) before returning output or reporting `FMT001` under `--check`. | [commands.rs](../tests/commands.rs) (262,143 vs 262,144 B local and embedded `math` imports, `fmt --check` at 262,144 B, whitespace-shrinking control) | **Closed locally** — 73 Mac and 69 Windows Rust tests pass, including the new test on both hosts. |
| **M3** | [kit_checks.py](../verification/kit_checks.py) checks `chip.get("executed")`: executed reports validate `runs` and exact processor cleanly (never `KeyError`); unexecuted cross-build plans (`executed: false`) verify no stray execution fields, run `pc_suite.plan()`, reference Mac `scene_main2`, and validate Intel processor, decoder CPUID, driver, compiler SHA-256, and all 16 builds. | [test_evidence.py](../verification/test_evidence.py) + live executed and cross-built dual-platform kits | **Closed locally** — 16/16 matched local builds on both executed kits and cross-built (`executed: false`) kits across Mac and Windows. |
| **M4** | [receipts.py](../verification/receipts.py) validates both runs through `pc_suite.compare()` and compares canonical observations (`index`, `binary`, `exit`, `result`); [chips.py](../verification/chips.py) enforces exact decoder key sets (`DECODER_FIELDS`). | [test_evidence.py](../verification/test_evidence.py) (enriched copy, raw receiver copy, extra-key tamper) + fresh second physical Intel run | **Closed locally** — rejects both duplicate forms and extra-key copies; accepts genuine second physical Intel run. |
| **S1** | [runner.mjs](../web/runner.mjs) `argumentsFor()` tracks quotes, backslash escapes, `()`/`[]` nesting depth, and constructor whitespace lookahead before `(`. | [runner.test.mjs](../web/runner.test.mjs) (22 Node tests) + 3-browser Playwright runs | **Closed locally** — 96/96 grouped trials (48/48 compact + 48/48 spaced) pass in Chromium, Firefox, and WebKit on regular and portable offline-after-load sites, plus direct `file://` portable check in all 3 browsers. |
| **S2** | [diagnose.py](../verification/diagnose.py) includes actual `"file"` on `case.trap`, keeps expected `"at"` solely under `case.expected`, cross-checks trap file ownership, and preserves `input_order` in `--full`. | [test_diagnose.py](../verification/test_diagnose.py) (`late_trap` brief and full verification) | **Closed locally** — passes on Mac and Windows. |
| **S3** | [edits.py](../verification/edits.py) emits explicit JSON arrays `slot.input_order` and `contexts[name].parameters` immune to `sort_keys=True`; [fill.py](../verification/fill.py) consumes `input_order`. | [test_edits.py](../verification/test_edits.py) (`main(z:bool,a:u32)` CLI `--json` order test) | **Closed locally** — passes on Mac and Windows. |
| **S4** | [receipts.py](../verification/receipts.py) validates the full ordered 31-row `incremental.session` inventory (including `fresh_and_cached_mode` permissions) and all 8 `incremental.fallback` rows (`value`, `calls`, `reused`, `exit`) with defensive type checks. | [test_evidence.py](../verification/test_evidence.py) (missing sessions, mutated fallback, non-dict row) | **Closed locally** — `evidence_regressions.py` and `test_evidence.py` pass on Mac and Windows. |
| **S5** | [HARDENING.md](../HARDENING.md) and [web/hardening.html](../web/hardening.html) updated to match [LANGUAGE.md](../LANGUAGE.md) and `src/session.rs` on terminal framing errors (exit 2, ends session) versus recoverable request errors. | `web/build.py --check` | **Closed locally**. |
| **S6** | [verification/README.md](../verification/README.md) and [web/verification.html](../web/verification.html) updated to state 41 Mac and 38 Windows files (including MIT `LICENSE`, excluding `SHA256SUMS`). | Live kit inventory check (`kit_checks.extract_checked`: 41 Mac, 38 Windows) + `web/build.py --check` | **Closed locally**. |

### Post-remediation hardware verification

All observations below ran against the single frozen post-remediation compiler build (Apple M4 Pro `target/release/pepola` SHA-256 `127d6f4284e30679f2c05f2b26b4727b13115b571a63bba7f2cd5665afb122f6`; cross-compiled Intel Windows `pepola.exe` SHA-256 `f9fe91db8f0cc1a6b03f8d051e2a004b7295296579850532a16e7e671bbcba39`). Remote scratch directories on the Windows PC were removed and verified absent after every run.

| Check | Apple M4 Pro (macOS 27.2.1) | Intel Core i9-14900 (Windows NT 10.0.26300.0, Zig 0.15.2) |
|---|---|---|
| Rust formatting, Clippy (`-D warnings`), tests | Pass; **73/73** in debug and release | **69/69** applicable harnesses (`37 main`, `23 commands`, `9 native`) |
| Companion checks (`unittest`) | **158/158** passed | **158/158** passed |
| Audit regression suite (`recheck.py --native`, `evidence_regressions.py`) | **0 failures** (`H1`, `M1`–`M4`, `S4` cleared) | **0 failures** (`H1`, `M1`–`M4`, `S4` cleared) |
| Dual-chip hardware suite (`chips.py`) | **102/102** passed | **102/102** Run 1 + **102/102** independent Run 2 (`M4` verified) |
| Kits (`package.py` + `kit_checks.py`, executed & cross-built) | 41 files; 9/9 tamper checks; **16/16** local builds | 38 files; **16/16** executed-kit builds & **16/16** cross-kit builds (`M3` verified) |
| Values and storage (`values.py`, `storage.py`, `pc_values.py`) | 1,769 cases × O0, O2, ASan+UBSan | 1,769 cases × O0 and O2 (3,538 runs), 0 differences |
| Vector length rounding (`norms.py`) | 32,768 vectors (`28,707` finite, `4,061` overflow) | 32,768 vectors; bit-for-bit identical `input_sha256` and `results_sha256` |
| Allocation accounting (`allocations.py`) | 25/25 runs ended with `live: 0` (16 forced `H001`) | Not run separately (Mac instrumented C coverage) |
| Agent matrices (`session_matrix.py`, `native_matrix.py`, `rule_matrix.py`) | 232 cold / 111 reused; 250 work budgets (0 diffs); 1,944 witness replies | 232 cold / 111 reused; 250 work budgets (0 diffs) |
| Browser playground (Node + Chromium 161, Firefox 162, WebKit 27.2) | 22/22 Node tests; `check-ui.mjs` 3/3; **96/96** grouped trials (48 compact + 48 spaced) on regular + portable offline-after-load; 3/3 direct `file://` portable | Browser suite executed on Mac |

**Remaining limits.** Historical 0.2.3 receipts in [verification/results/v0.2.3](../verification/results/v0.2.3/) remain untouched; `verification/replay.py` targets that published 0.2.3 baseline until a new release snapshot is cut. Allocation accounting covers only the instrumented generated-C paths on macOS. No new model trials were run.
