# Why this design comes first

[Research](research.md) · [Kernel](kernel.md) · [Validation](validation.md) · [Roadmap](roadmap.md)

**Design direction.** PePoLa is a general-purpose language for AI authors across the full capability range. Start with a compact, statically typed core and a direct text path. Keep source files independent of their author. A compiler must accept the same conforming program whether it came from a small agent, a large agent, a generator or a text editor.

The language has two obligations. Give an agent enough local information to make a **correct change with limited context**, and preserve that change's meaning in native code. Existing toolchains provide comparisons for individual choices such as notation, ownership and feedback latency. Model development is outside PePoLa's scope.

## Priorities when goals conflict

1. **Behavior and containment.** Reject a wrong effect, invalid transfer or unreviewed device operation even if allowing it would raise task completion. Never optimize for passing weak tests.
2. **The least capable supported agent.** Prefer fewer independent facts to remember, small local repairs, deterministic observations and low total context. Measure comprehension as well as authorship.
3. **Predictable native execution.** Preserve the same values, order, first failures and explicit budgets on Apple silicon macOS and Intel Windows. Keep the toolchain independent of model services. Report all memory outside the language’s enforced bounds.
4. **Feedback and performance.** Shorten the route to a trustworthy test result. Measure latency, memory and speed on each workload.
5. **Surface preferences.** Familiar punctuation is useful only if it helps the target agents. No alternate spellings, ornamental syntax or human-focused conveniences without measured benefit.

“Lowest AA” through “highest AA” describes the intended range of authors. Use one language across that range. Let an agent write a complete function with plain text, find the local rules for a library operation and correct a diagnostic without access to a specific provider. Measure reliability on each task size separately. An optional smaller edit can help an agent with limited context. It must never be the only way to use PePoLa.

## Design alternatives and experimental controls

The letters in this historical design matrix label architectural ideas. The [Phase 4D study arms](phase-4d.md#first-blind-comparison) label workflows and have a different meaning.

| Route | Mechanism | Change from existing practice | Cheapest discriminating test |
|---|---|---|---|
| A | Give an existing language the same small task cards and errors | Incremental, remove a step | Compare guided Rust, Zig and Python before attributing a gain to a new language. |
| B | Constrain a familiar syntax and lower it to a small checked tree | Adjacent, reuse learned patterns | Give infix and call forms identical boundary tasks. |
| C | Named calls plus scoped typed edits | Adjacent, combine checking and structured editing | Test a nested guard repair with a frozen signature. |
| D | A JSON array tree as the only source | Adjacent, structural transport | Compare format failures and full context cost against plain text. |
| E | Agents choose numbered typed holes exclusively | Radical, remove free-form writing | Count turns and failures when the right operation is missing. |
| F | Generate only a postcondition and let a solver synthesize everything | Radical, invert authorship | Try bounded integer selection, then add an I/O effect and measure the specification burden. |
| G | Generate a concatenative stack program | Radical, minimize written operands | Ask a small agent to repair an incorrect argument order and predict the remaining stack. |
| H | A family of restricted domain languages | Adjacent, specialize for each workload | Compare a filter pipeline with a cross-domain file-to-render change. |
| I | Emit backend IR directly | Radical, target the machine | Require correct overflow behavior, cleanup and a local edit with no undefined operations. |

### Judgment before experiments

Ordinal design judgments only. A higher value is more favorable, including less engineering effort and less risk. Agent fit estimates ease of operation and recovery. Scores express preferences. They do not estimate success probabilities. Totals summarize practical convenience. Long-term system goals remain separate hard requirements. Only A through F were scored in this early shortlist. G through I remain qualitative comparisons. The judgments predate the [model results](experiments.md) and must never be read as an empirical ranking.

| Route | Impact | Feasibility | Low effort | Low risk | Reversible | Agent fit | Sum | Reason |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| A | 3 | 5 | 5 | 5 | 5 | 4 | 27 | Cheap, familiar and an essential control, but limited control over host semantics. |
| B | 4 | 4 | 3 | 3 | 4 | 4 | 22 | Compact and familiar with extra precedence and mutation rules to learn. |
| C | 5 | 4 | 3 | 3 | 5 | 5 | 25 | Uniform tree with a replaceable spelling and local evidence. New-language risk remains. |
| D | 3 | 5 | 4 | 3 | 4 | 2 | 21 | Easy interchange. Verbose edits in the [small sample](notation.md). |
| E | 4 | 3 | 2 | 3 | 5 | 3 | 20 | Helps selection but risks missing choices and too many tool turns. |
| F | 4 | 2 | 1 | 1 | 3 | 2 | 13 | Attractive when the oracle is already exact. Hard to specify every interaction. |

**Revised recommendation.** Keep the typed operations and checked edits of C as a provisional internal contract. Treat B and C as competing presentations. The [first model runs](experiments.md) did not justify freezing C. A remains the least costly control in the initial judgment. E cannot be the sole interface because choice positions can dominate replies. A host check must be free to reject every option. Where an exact small decision is already computable, have a verified library or solver decide it and report the help. Keep F limited to specifications that can be checked independently. Use comparison results to improve the written form and to separate language benefits from tooling benefits. In the [matched six-choice probe](relations.md) infix did best for 7B while the smaller coding configurations had more success with short names. All configurations missed unsupported cases. Use those results to test a shared spelling and optional tools. All routes must produce the same language.

## Decision register

The register records the original design hypotheses. The [current manual](../LANGUAGE.md) defines accepted 0.2.3 syntax. Named calls, text, local expression previews, a reference evaluator, a C11 path and restricted fixed-list loans work today. Resource managers, broader protocols, profiles and scoped workers remain proposals. The [current roadmap](../ROADMAP.md) sets their order.

| ID | Proposed decision | Main cost | Reopen when |
|---|---|---|---|
| D01 | One typed tree. Calls remain the reference rendering. Infix is a competing experiment. | Named calls are unfamiliar to pretrained agents. | Already reopened by the development results. Decide using matched blind behavior and total cost. |
| D02 | Offer text, a localized expression or controlled prefix completion with independent checking. Keep the revision and edit authority in the host. | Extra orchestration and limited access to logits. | Already reopened. The public card failed on elementary tasks. Avoid assuming menu availability fixes this. |
| D03 | Pure K first, checked unsigned arithmetic and explicit tagged failures | More checks and narrow expressiveness | A real kernel requires a missing operation with a stable test oracle. |
| D04 | Single owners, call-only loans, checked keys, bounded scratch | Restricted views and extra lookups | Copy volume or repeated borrow workarounds dominate measured failures. |
| D05 | Automatic total cleanup plus explicit fallible managers | More runtime state at adapter boundaries | A release protocol cannot represent failure or prove safe recovery. |
| D06 | Scope-owned bounded workers, channels and partitioned data | Admission limits and potential contention | A measured bottleneck justifies new sharing or multiplexing with a proof plan. |
| D07 | One evaluator first, one native backend second | Toolchain work and equivalence testing | The reference loop misses its latency budget after profiling or the native path cannot support the target. |
| D08 | Keep hosted execution on the two computers. Retain the Bare profile as historical research and Frame as a later proposal. | Maintaining a capability matrix | Profiles disagree on a shared computation or duplicate language semantics. |
| D09 | Trusted, narrow C boundaries and no general unsafe agent edits | Adapter review limits initial library access | A high-value dependency cannot be integrated with the current boundary. |
| D10 | Evaluate writing, reading, debugging and extension across the full AA range while the compiler develops. | Additional evidence needed to claim usability | A task depends on a provider, a model-specific dialect or hidden help. |

## Open choices with a concrete way to decide

- **Surface.** Keep named calls in 0.2.3. In [Phase 4D](phase-4d.md#comparison-meaning), isolate vocabulary, rendering and equality errors before reserving more keywords. Compare the same relations in both name orders.
- **Targets.** Compare interpreter and native results on Apple silicon macOS and Intel Windows. The original [emulated C runs](controls.md) remain separate evidence.
- **Next decision.** Can the weakest calibrated agents diagnose and fix a bounded problem with fewer regressions or lower effort? Compare matched assistance, the unchanged original and a host-only control. Record failures even when a stronger agent can finish the job.
- **Sharing.** Prefer copy or move initially. Add read-only shared graphs only if representative workloads show material loss and construction, cycles, final release and concurrency can be accounted for.

The highest-risk assumption remains that small contracts can offset little or no training data. The [paper tasks](trial.md) and [observed outcomes](experiments.md) identify where that assumption breaks. Retest with fresh tasks and preserve the same independent rejection path across every interface.
