# How PePoLa earns a claim

[Design choices](decisions.md) · [Workload specifications](workloads.md) · [Next gates](roadmap.md)

**Scope of the evidence.** The [first Phase 4D comparison](phase-4d.md#first-blind-comparison) covers one bounded two-file repair format, four local respondents and a deterministic host. The [fifth study](phase-4d.md#one-required-result) separated requirements, missing facts, reading, writing and handoff decisions across 4,992 replies. A [guide retest](phase-4d.md#trying-a-six-row-guide) reused the writing tasks and provides no independent confirmation. The [0.2.3 verification](../verification/README.md) covers the compiler on the two computers. The [adoption assessment](agent-adoption.md), [public studies](experiments.md) and [controls](controls.md) expose failure modes. Exclude all used examples, answers and close variants from future blind samples.

## Primary question for agent usability

The [roadmap](../ROADMAP.md) places a focused validation step before resources. A compiler result and an agent result need separate evidence. Keep the same language and adapt only the assigned work and the help available. Reapply the study to broader applications when those capabilities exist.

Under equal, finite budgets, does the least capable supported agent complete more previously unseen tasks correctly with PePoLa than with a well-supported existing alternative? Can it also explain existing behavior by predicting exact results and finding a wrong operation? Report each ability separately. A small performance gap between weak and strong models is uninteresting if both fail.

### Cells to compare

Treat interface access, model and context as independent variables. A 0.5B model and a frontier agent in text-only mode have different capabilities but can be given the same task. Include at least two distinct model families per reported capability group when available. If only one is available, report that model by name and avoid generalizing. Use the same decoding and tool access where supported.

| Cohort | Suggested examples to pin before testing | Access treatment | What it exposes |
|---|---|---|---|
| Small offline | A 0.5–1.5B code-instruct model, plus a small general model | Text only, then fixed-choice help | Minimum viable instruction budget and operation selection |
| Constrained coding | A 3–8B model in each of two families | Card alone, then typed context and feedback | Ability to learn semantics and repair locally |
| Larger local | A 14–32B class coding model with recorded quantization | Same restricted access, then native tools | Whether tool use explains apparent model advantage |
| Frontier | Two versioned provider checkpoints where available | Matched access, then a separate natural-agent run | Planning, coordination and cross-language workaround use |

The examples illustrate configurations to recruit. The access column suggests extra observations. Give every participating model the same matched conditions for each task where the capabilities exist. Label unavailable modes. Never use a stronger model to fill a missing condition.

Classify by observed performance on a separate neutral calibration suite as well as the model label. Never sort by PePoLa results. Include the weakest runnable model even if it scores zero. Record tokenizer, context window, inference settings, model identifier, weights revision or service date, hardware, precision, stopping rules and all model or tool failures. A closed service alias can drift. Retain the dated transcript and repeatability caveat.

### Pilot design

**First comparison.** The [five workflows](phase-4d.md#first-blind-comparison) used eight new two-file programs with a shared three-stage structure. Treat this as one narrow format. A is plain PePoLa and B adds assistance. C is the ordinary existing stack and D adds equivalent help. E uses a deterministic host alone on each applicable stack. Keep the unchanged source as a separate reference, including correct programs. Credit keeping the original only on an explicit no-change decision verified against the frozen requirements. Report it separately from actual repairs.

Make a symptom without a supplied location the primary condition. Measure discovery, diagnosis, candidate generation, public checks, final behavior and a second agent’s follow-up. Separate runs with a given slot or curated choices answer narrower questions. For each information condition, hold the facts available to the host constant. E must never receive a private oracle. Where deterministic automation cannot propose a solution, report its capability and the unchanged outcome. Do not combine these strata into a single success rate.

**Wider exploratory pilot.** The plan below proposes 6 domains × 4 skills × 3 families, or **72 independent families**, only 18 of them edit families. Do not count the focused repairs again. Plan confirmation separately with new families.

1. **Create independent tasks.** Author 12 fresh cases in each of the [six domains](workloads.md), for 72 task families. Per domain use three each of synthesis, output prediction, debugging and an edit preserving existing behavior. Use equivalent algorithmic kernels for K, then a separate integration suite as profiles mature. Exclude the examples in these documents and near duplicates from the blind set.
2. **Pre-register the oracle.** Use exact outputs, accepted state transitions, root-cause plus repair for debugging and independent regression properties for edits. Have a second author review the language-neutral spec and boundary cases. Compare baseline implementations to the oracle before revealing results. In an unassisted debugging arm, collect a location and cause before disclosing any suggested slot, witness or location hint. Score repairs after a supplied location only in a separate assisted category. For an output prediction arm disable execution and grade the answer, including any trap, independently of syntax.
3. **Use matched conditions.** Within each model compare A with B and C with D. Give B and D equivalent semantic tools and test feedback. Match examples, types, decision space, correct-answer availability and effort limits. Give E only the same public inputs and operations where applicable. Freeze how a slot, menu, escape and test oracle are supplied. Masking token logits is a separate treatment. Compare calls with compact infix and direct relation labels as controlled experiments outside the main adoption comparison. Keep current source and experimental spellings separate. Include both primitive-matched and practical ecosystem comparisons, choosing C, Rust, Zig, Go or Python as appropriate.
4. **Counterbalance.** Use a fresh session for each task, workflow and information condition, with no shared memory or examples from the same family. Randomize and counterbalance order with a recorded seed. Hold hidden prompts and oracles outside the candidate workspace. Disallow translation helpers in the direct arm. In a second arm allow them, recording the target authoring strategy and all costs.
5. **Freeze the budgets.** Calibrate a budget for each task class before seeing outcomes. The earlier microtask proposal allowed 2,048 visible tokens per attempt, including up to 512 generated, one initial submission and up to three repairs. The proposed total was 8,192 visible tokens and 120 seconds including tools. These are planning examples, with no approved thresholds. A debugging attempt shares the envelope between a frozen diagnosis and one patch. A follow-up after declining an option shares the remaining allowance. Meter every tool call, lookup, template, repeated fact, reply, retry and intervention. Charge localization, option construction, test design and any stronger agent. Keep a no-tools observation distinct from the first submission under each assigned workflow.
6. **Stop before scoring.** Retain the first submission, all public outcomes and the final frozen submission. Complete the editing budget or stop earlier by a fixed rule. Then score first and final once against a disjoint hidden suite with no feedback. If a host or stronger agent finishes the work, categorize the intervention separately.

Count every eligible task selected in advance. Mark unavailable targets before randomization. On a repair task a syntax error, failure to fit the promised context, refusal, silence, timeout or unsolved case scores zero. Host completion and escalation cannot earn an autonomous success. Score explicitly assigned refusal tasks separately. Report infrastructure faults separately and give both all-assigned and predeclared clean-run sensitivity results. Never delete a difficult task after observing that a model failed it.

## Measurements and decisions

| Measure | Definition | What it guards against |
|---|---|---|
| First correct | Fraction whose first candidate meets every hidden behavior and policy check | Calling a parse success an answer |
| Final correct | Fraction whose frozen candidate meets those checks within budget | Ignoring regressions after a correct intermediate result |
| Comprehension | Exact result, error case or state prediction with no execution | Mistaking synthesis for understanding |
| Debugging | Correct localization and passing fix, scored jointly and separately | Rewriting the whole module without diagnosing the cause |
| Token cost | Sum all billed and visible input, output and tool tokens across assigned tasks, each category reported separately. Divide aggregate visible cost by verified successes. | Excluding expensive failures. With zero successes the ratio is undefined. |
| Time and effort | Distributions of repair rounds, elapsed time, tool calls and budget exhaustion | A fast success masking many stalled runs |
| Capability gap | Strongest calibrated cohort minus weakest calibrated cohort in percentage points, alongside both rates | Convergence through worse frontier performance |
| Constraint loss | Legal continuations excluded, timeouts, fallbacks and final behavior by decoder | A syntax mask discarding correct programs |

Count one first attempt as one observation, even if a host offers many choices. With independent alternatives, report a separate best-of-k experiment with k, sampling settings and full cost. A valid refusal can be a correct decision on an explicitly designated refusal task. Report it separately from actual fixes and report wrong changes to a correct original. For each arm divide total cost on all assignments by independently verified successes. With none, report the failure count and leave the ratio undefined. Keep operator time, tokens, CPU time, elapsed time and monetary prices distinct. A follow-up handoff has its own costs and regressions.

### How to interpret the pilot

The primary adoption comparison is B versus D. Report matched assistance gains B minus A and D minus C. Their difference tests the extra contribution of assistance. Compare with E separately for each matched information condition. An authored menu won by the host gives no evidence of independent generation. For the separate rendering experiment, compare the change from direct to guided access for calls with the same change for infix. Keep the answer vocabulary fixed. Report paired results within model, domain and task. Break failures down by context, format, name, type, semantics, resources, assumptions and infrastructure. Retain both first failure and additional causes.

**Usability pilot.** Before collecting results, register the primary weakest group using independent calibration, rival and access conditions, domain weights, acceptable cost per verified success, minimum success and allowable harm in each skill. A zero-success model in the claimed weakest group blocks advancing that interface for that group. A critical containment defect blocks the affected path. Missing matched cells, uncharged help or unresolved oracle defects invalidate a comparison. Preserve negative and inconclusive outcomes. Passing the pilot permits designing a separate confirmation only. The [illustrative adoption targets](agent-adoption.md#earlier-proposed-targets-and-their-status) supply no pass criteria.

### A decision rule that can fail

Use fresh families after the pilot. For the broad claim, freeze the assisted PePoLa workflow B, its equally supported control D, the weakest group and a primary outcome of final correctness within budget. Give each of the 24 domain-by-skill cells equal weight and the same number of independently sampled families. For a narrower study, specify its own scope, weights and sample sizes in advance. Define a smallest worthwhile positive difference δ, a symmetric equivalence tolerance ε with 0 < ε ≤ δ, absolute performance floors, cost ceilings and per-skill harm limits using the intended deployment. Record the full family of co-primary claims and its error budget. Without those choices, withhold the claim.

| Result in each required weakest-model comparison | Action |
|---|---|
| Lower simultaneous bound strictly above δ, all hard gates passed | Support the tested workflow for precisely the named population and task distribution. Require equivalent support on the existing-language arm. |
| Entire interval within [−ε,+ε], all hard gates passed | Practical tie within the registered tolerance. Report the relative costs of the tested workflows. A small point estimate alone cannot establish a tie. |
| Upper bound below −ε or a prespecified hard floor, skill, cost or safety gate fails | Reject or narrow the affected claim. A different access mode is a new proposal. |
| Other outcomes, including too little precision, inconsistent weakest-model results or an interval excluding a useful win but still permitting harm | Inconclusive for adoption. Do not increase sample size after looking unless a sequential rule was registered. |

Hard failures take priority over the other rows. Require the same favorable verdict across all co-primary weakest models to claim an improvement. Report secondary strata separately, including every strong-model regression. Do not treat shared templates, repeated calls or shuffles of one menu as new tasks. For the broad study, average the paired correctness differences equally across its six domains for each model and skill. Narrower studies need their own preregistered weights and interval method. Require the simultaneous lower bound to be at least the negative of that skill's allowed loss, using the families for **that skill only**. Include these comparisons in the error budget. If the upper bound is below the limit, reject. If the interval straddles the limit, withhold both a win and a tie as inconclusive unless another rule already rejects. A severe debugging regression cannot be offset by better generation.

### A checkable uncertainty calculation

For equally weighted independent families, freeze one final answer per arm. Each family’s paired difference Δ is +1 if only PePoLa passes, −1 if only the rival passes, zero otherwise. The average is (wins minus losses) divided by n. For m predeclared comparisons on such bounded family scores one conservative option is to use half-width `sqrt(2 ln(2m/0.05) / n)` around each mean and clip to [−1,1]. This follows from [Hoeffding's inequality, theorem 2](https://userpages.cs.umbc.edu/lomonaco/f08/643/hwk643/Hoeffding.pdf) on a range of width two, both tails and [Bonferroni](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm). It requires independence across sampled families, fixed sample sizes and fixed weights as specified. Dependence between models on a given family is allowed. The target is the expected rate difference for the specified sampling process. A deliberately chosen public suite supplies no random-sample inference.

For illustration, at n = 72 and m = 2 the half-width is about 0.349. To make this bound at most 0.05 needs at least 3,506 independent pairs per comparison, or **3,528** when balanced over 24 cells. This is a conservative precision illustration, not a power calculation or a commitment to that budget. For planning use pilot discordance to simulate the probability of satisfying the actual decision rule at realistic effect sizes. If feasible, preselect and validate a more efficient paired interval before the fresh run. A paired bootstrap must resample whole independent families within strata. Report wins, losses and ties and use the [exact paired binomial test](https://www.statsmodels.org/stable/generated/statsmodels.stats.contingency_tables.mcnemar.html) only as a sensitivity check for the appropriate equal-marginal null with exchangeable discordances. No discordance cannot establish equivalence by itself. If families are correlated, redesign sampling or analyze the independent cluster as the unit. These bounds do not apply directly to unequally weighted results, elapsed-time ratios or token-cost ratios.

### Factor isolation

Compare these pairs one change at a time. Keep the rest of the prompt, examples and allowed library contracts fixed.

- Compact infix versus named calls, same typed tree.
- Full declaration versus a localized expression, including the cost of locating it.
- Plain diagnostic versus structured witness of the same error.
- Free generation versus complete grammar filtering versus suggestions with escape. Test valid programs deliberately absent from suggestions.
- Documentation only versus retrieval versus tools. Count interactions and data returned.
- Primitive operations versus a reviewed domain library. Give each language equivalent helper behavior.

A win confined to a bespoke library supports that library's design. A win confined to privileged constrained decoding cannot support a claim about text-only agents.

## Runtime, footprint and iteration

Use [six workloads](workloads.md) on Apple silicon macOS and Intel x86-64 Windows. Frame processing is a bounded native workload. The retired board and Linux schedule is outside the active plan. Pin exact CPU, memory, clock policy, compiler builds, runtime versions, flags, profile checks, core affinity, datasets, background load and tool cache states. Save a run manifest and raw distributions. The engineering examples below are proposals, separate from [observed timings](../HARDENING.md#iteration-and-agent-usability) and adoption criteria.

| Question | Trial | Initial engineering target, subject to calibration |
|---|---|---|
| Does it feel interactive? | Use the fixed K graph below. Test larger projects separately within actual package limits. Time submission to a reliable verdict, then to passing selected tests. | The earlier draft suggested a warm leaf-body p95 of 150 ms. Calibrate it against the workload. Report errors, clean builds, signature work and Python and Go edit-to-test times separately. |
| Is it light? | Count stripped code, read-only and initialized data, stack and dynamic peaks separately, including runtime helpers. | Measure E1’s bounded data and process footprint on both computers relative to equivalent C, Zig and Rust builds. |
| Is native performance competitive? | Same algorithms, semantics and equivalent optimization levels. Compare release time with tuned and checked controls. | Investigate every compute kernel over 1.15 times the matched C elapsed time. This is a triage threshold. |
| Do threads help? | In Phase 6 test 1, 2, 4 and 8 workers where available, with equal work and allowed ordering. | Demonstrate real multicore progress on a parallel workload and explain any slowdown. |
| Is debugging useful? | Inject known faults, measure first correct diagnosis, successful repair and trace overhead. | Reproduce every supported deterministic fixture or return an explicit replay gap. |

### Reproducible edit fixture

K allows only 65,535 raw and canonical bytes per module. Ten thousand canonical declarations cannot fit. Instead use 256 LF-terminated declarations ordered by ascending number. Write the root exactly as `fn f000(x:u32)->u32!{}=0`. For i = 1…255 use `fn fIII(x:u32)->u32!{}=wrap_add(fPPP(x),1)`, replacing III by i and PPP by floor((i−1)/2), each as three zero-padded digits. Digits are part of identifiers. The byte count is **10,990** and its SHA-256 is `1d843e6cb31568047407b7fffa22af749347acdabcd6e826bb7978dfdbef6467`. At baseline `f255(0)` returns 8 by derivation.

| Single independent edit from the baseline | Observation required |
|---|---|
| Final 1 in f255 becomes 2 | Valid leaf. f255 returns 9. f254 is unchanged. |
| Final 1 in f255 becomes true | Type rejection at the second argument. No executable from the old cache may stand in for this edit. |
| Root parameter type becomes u8 | The unused parameter is legal, but the u32 arguments in f001 and f002 now fail. |
| Call in f255 changes f127 to f000 | Dependency changed. f255 returns 1. |
| Root body 0 becomes 1 | All descendants observe one greater even though their signatures are unchanged. |

Run each edit against a warmed, baseline-only cache snapshot with changed artifacts absent. Measure from acceptance of the final edit byte by the host with a monotonic clock to delivery of the complete, revision-matched verdict. Time selected tests separately through their last required outcome. Include queueing, invalidation, parsing, checking and response serialization. Validate every result against clean work outside the timed window. Exclude neither errors nor timeouts. Mark missing correct verdicts as failures, count them as infinite latency in the primary percentile, and report any conditional distribution explicitly.

Use 20 independently restarted sessions per condition, each with 10 untimed warmup edits on a separate training graph, then 50 measurements with baseline restoration outside timing. Counterbalance conditions across sessions. Keep one primary edit class and report the others. For the 1,000 ordered measurements use ascending rank `ceil(p × 1000)`, starting at one. The p95 is rank 950. Report session-level spread and bootstrap complete sessions for uncertainty. Measure warm revisits and cold starts separately. A diagnosis includes correct acceptance for a valid edit. Reusing a prior verdict under a different revision is always a failure.

For other timing benchmarks without a dedicated protocol, plan at least 30 independent timed runs for central tendencies after a fixed warmup, increasing counts for precision. Use many more events for tail quantiles. Report sample count, cache state, p50, p95, p99 where justified, maxima and uncertainty. A run of 30 measurements does not characterize rare tails. Use repeated windows and report frame misses directly. Pin network load independently from service response time. Never compare a no-check release to a checked baseline without disclosing both configurations.

## What needs proof, what needs tests

| Obligation | Argument required before a general claim | First falsifier |
|---|---|---|
| K agreement | Unique parse after lexical filtering, normalization round trip, deterministic evaluation, progress to a value or defined trap and type preservation | Untaken overflow branch traps, ambiguous typing or two different first traps |
| R storage | Unique ownership, no escaping loans, correct initialization and disjoint mutation | A moved root remains usable through a container or callback |
| R reclamation | Conservation by identity and eventual discharge for finite closed managed scopes under stated assumptions | One outstanding unexported owner after all queues and recovery are closed |
| T synchronization | Publication and ownership transfer preserve race freedom under a defined memory model | Both sender and receiver own a cancelled frame |
| Target refinement | Correct lowering and explicit proof obligations at every trusted boundary | An optimized binary differs from the independent oracle |
| Replay | Observational equivalence under a complete input trace and declared scheduler | A missing external event is silently replaced with a live read |

Proofs must name the calculus, excluded features and trust assumptions. An argument about K does not transfer automatically to R, T, native code, or device drivers. Memory sanitizers, model checking and fuzzing can find violations but cannot certify every program. The [Go race detector](https://go.dev/doc/articles/race_detector) depends on executed paths and [Loom](https://docs.rs/loom/0.7.2/loom/#limitations-and-caveats) illustrates the coverage restrictions of modeled concurrency.

### Adversarial release checks

- **Storage.** Fail each allocation in turn. Test empty arrays, full pools, deliberately tiny generation counters, wrong pool IDs, self-insertion, live loans during growth, region escape and every managed exit. Repeat an allocation cycle one million times under a tagged allocator. Track peak retained bytes, IDs and recovery entries in addition to final counts.
- **Threads.** Initially enumerate bounded schedules with two producers, one consumer and capacity one. Move cancellation before and after each admission, enqueue, wait registration, dequeue, close and join. Repeat with preemption on native threads. Check for stranded waiters and leaked or twice-released values. Bounded success does not prove liveness.
- **Compiler.** Compare clean, warm and interrupted builds. Differentially test reference semantics and optimized objects with random well-typed programs, targeted invalid programs and an independent arithmetic oracle. Compare value, trap origin, cleanup history and emitted effects.
- **Protocol.** Corrupt fields, echo stale context, reorder retries, change one of two simultaneous requests and force a crash between validation and publication. Test a known wrong solution that passes every public example. It must still fail blind scoring.

A single confirmed safe-program use-after-free, duplicate release, unauthorized effect, data race, silent wrong answer from the compiler or inconsistent publication blocks the affected feature. Fix the mechanism, preserve the counterexample and repeat related tests. A program authored incorrectly by an agent is a scored task failure, distinct from a defective compiler.
