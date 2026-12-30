# What the evidence changes

[Design decisions](decisions.md) · [Local measurements](notation.md) · [Source records](sources.md)

**A useful language for an unfamiliar agent must help it select a correct operation, learn what the operation means, and recover from a wrong choice.** Even a perfect parser solves only part of that problem.

**Decision for Phase 4D.** The [adoption assessment](agent-adoption.md) turns this literature into a testable comparison. Give the best existing stack equivalent assistance and include a deterministic host. Hold comparison meaning constant when testing spelling. Treat any gain as a result for the particular workflow until independent confirmation. [Current behavior](../LANGUAGE.md) takes precedence over older proposals.

This is a targeted review conducted on 30 December 2026. It combines language specifications, published systems research, preprints with conflicting results, and documentation from projects targeting AI. It is selective. The studies differ in models, instructions, tools, budgets and success criteria. Combining their scores into a leaderboard would be misleading. Their results below are the authors' reports. Local evidence is reported separately in the [notation study](notation.md), [agent experiments](experiments.md), [matched interfaces](relations.md), [toolchain baselines](baselines.md), [bounded checks](checks.md) and [systems controls](controls.md). The [second source register](evidence.md) supplements the original capture.

## Can a model learn a new language from a card?

**On a narrow task, sometimes.** Al Mazrouei's [Anka study](https://arxiv.org/pdf/2512.23214v1) tested transformations over data. Sections 4–5, Tables 3–4 report an advantage with Claude 3.5 Haiku on multi-step tasks and a disadvantage on the hard category. Read the denominator carefully. A task succeeds if at least half of ten samples are correct. This differs from a single successful first attempt. The Anka prompt also gets a syntax guide while the comparison assumes pandas knowledge. Specialization and prompt design both matter.

**Denominator check.** Table 2 lists ten filter tasks. With one binary verdict per task, the filter score can move only in ten-point steps, yet Table 3 reports 96.7%. Its overall 95.8% also needs an explanation beyond 100 binary task verdicts. The 20 adversarial tasks in Table 2 have no separate Table 3 row. Treat this as directional evidence pending raw counts. Do not use those rates as performance targets.

**On unfamiliar general computation, risk is substantial.** In [Kumar et al., PyLang](https://arxiv.org/pdf/2605.15607v2), Tables 2 and 4, three worked examples gave base Qwen3-4B only 4 solved problems out of 352. In one fine-tuned condition its problem pass rate was 36.1% in PyLang and 47.7% in Python. A model can learn the symbols and still misapply a boundary, range or operation. Their suite mixes Codeforces and MBPP, with a specific language and training recipe. For any comparison, use matched rows in the tables. The abstract's headline gap does not bound every pair.

**Engineering consequence.** Make common operations available as tested functions with narrow contracts. Show signatures, one example and one boundary case at the edit site. Start with completion of one typed expression. Include a no-tools path, translation from familiar semantics and an assisted path as separate treatments. Test cold agents before contemplating fine-tuning.

### What the second review adds

- [Hasan et al.](https://arxiv.org/pdf/2507.03160v4) evaluate 20 small models across five code benchmarks. Their lowest reported parameter range begins above our smallest model. Precision, language distribution and task format also vary. Keep individual model settings in every result and resist extrapolating from parameter count.
- [Pezeshkpour and Hruschka](https://aclanthology.org/2024.findings-naacl.130.pdf) investigate option-order sensitivity in multiple-choice questions. Their task distribution is different, so we tested order directly in PePoLa. Requiring valid labels still left a model always choosing the first option across 432 follow-up prompts.
- [Rashid et al., SWE-PolyBench](https://arxiv.org/pdf/2504.08703v3) build execution-based repository tasks spanning multiple languages and kinds of edits. A useful comparison must eventually measure whether the agent locates a problem and preserves surrounding behavior. A supplied digit slot eliminates that work.
- [Solar-Lezama's synthesis lecture](https://people.csail.mit.edu/asolar/SynthesisCourse/Lecture17.htm) separates proposing a candidate from checking it and learning from counterexamples. When a small exact oracle already exists, use deterministic enumeration as a control. It can make a model redundant for that slot. General product intent rarely arrives as such an oracle.

For this pass the original tables were reopened alongside the new studies. The Anka category count above and the MoonBit denominator below remain unresolved. The cited PyLang 36.1 and 47.7 pair belongs specifically to the question-to-code 4B row. The agent helper comparison combines written guidance with a helper library. It cannot isolate a library-only effect.

## Should a decoder force valid output?

| Evidence | What it establishes in its setting | What could go wrong here |
|---|---|---|
| [Fei et al., MoonBit](https://llm4code.github.io/2024/assets/pdf/papers/7.pdf), Table 1 | Semantic sampling raised reported compilation from 43.75% to 56.25% in a small task sample. | The paper describes 33 tasks. Neither percentage can be reconstructed from 33 binary outcomes alone. The outcome was compilation, which can miss a reversed comparison. |
| [Mündler et al.](https://arxiv.org/pdf/2504.09246v2), Tables 2–4 and 6 | For a TypeScript experiment, type guidance improved several tasks. Gemma 2 2B HumanEval synthesis rose from 29.1 to 30.2 pass@1, with larger gains in some repair tasks. | The supported type fragment and overhead matter. Borrowing and cleanup add state. |
| [Biagiola et al.](https://arxiv.org/pdf/2606.21619v2), Tables I, III and IV | Under a different setup, constrained Gemma-2 2B HumanEval at temperature 0.1 reached 32.0% functional correctness versus 35.7% unconstrained. An incomplete filter can exclude good continuations and increase timeouts. | A proposed mask might accept only built-ins, then block the user-defined function needed to solve the task. |

The two Gemma comparisons are separate experiments. Mündler et al. aggregate four seeds on HumanEval. Biagiola et al. report averages over ten runs across several temperature settings. This conflict justifies a controlled replication. It does not establish a universal sign for the effect.

**Decision.** The final verifier is mandatory. Decoder guidance is optional and must be evaluated with valid-prefix recall, timeouts and behavior. An incomplete suggestion list must offer an unrestricted text path through the same verifier. If the decoder cannot represent an otherwise legal completion, treat that as a tooling failure. The agent must never need privileged token-level integration. Supplying `other` alone is insufficient. Even when every returned label parses, the host must detect a wrong choice or withhold publication whenever its contract cannot be established.

## Does better tooling close the gap?

- [Shen et al., Cangjie-bench](https://arxiv.org/pdf/2602.06976v1), Tables 2–3, report gains from interactive documentation and execution in generation, translation and repair. The method includes a multi-turn agent. It gives no estimate for one offline completion.
- [Sharma et al.](https://arxiv.org/pdf/2606.10933v1), Table 3 and section 4, found helpers useful for some agents tackling unfamiliar esoteric languages. In one Brainfuck condition, GPT-5.4 mini went from 5 to 53 of 80 with written advice plus helpers while Haiku 4.5 went from 4 to 7. This motivates recording the actual route used, including whether a different language generated the solution.
- [Wu et al.](https://arxiv.org/pdf/2607.22807v2), Tables 2–3, report model-dependent costs across four languages and work spent after a correct solution. Count whole trajectories, including unnecessary changes, rejected patches and diagnostic text. Keep the last known good version.
- [Gu et al., CRUXEval](https://arxiv.org/pdf/2401.03065v1), sections 2–4, separate reasoning about a given program from synthesis. [Cassano et al., MultiPL-E](https://arxiv.org/pdf/2208.08227v4) show how to adapt tests across languages. [Liu et al., EvalPlus](https://arxiv.org/pdf/2305.01210v3), Table 3, expose wrong answers missed by the original tests. Give comprehension its own score and add adversarial tests independently of the authoring agent.

### Two direct precedents

[MoonBit Pilot](https://www.moonbitlang.com/blog/intro-moonbit-pilot) connects semantic navigation, compilation and repair. [Sunholo AILANG](https://ailang.sunholo.com/docs) documents effect declarations, budgets and verification tools. Both are useful comparison subjects. Project demonstrations do not establish superiority. PePoLa's distinguishing experiment is whether **one small contract can drive a text-only answer, a checked tree edit and a bounded native program**. Test against helpful tools in existing languages before paying the cost of a new ecosystem.

## What to take from systems languages

| Starting point | Adopt | Cost or limit and proposed response |
|---|---|---|
| [C11 draft N1570](https://www.open-std.org/jtc1/sc22/wg14/www/docs/n1570.pdf), 5.1.2.1 and 5.1.2.4 | A freestanding execution contract. Separate startup and target ABI from ordinary arithmetic. | Data races can mean undefined behavior in C. Allow communication only through defined synchronization. A C boundary still requires proof. |
| [Rust drop scopes](https://doc.rust-lang.org/reference/destructors.html), [forget](https://doc.rust-lang.org/std/mem/fn.forget.html) and [cycles](https://doc.rust-lang.org/book/ch15-06-reference-cycles.html) | A unique owner can account for storage along multiple paths. | Safe forgetting and strong reference cycles defeat a blanket leak claim. Forbid those operations, separate fallible finalization and measure retention. |
| [Zig 0.14.1](https://ziglang.org/documentation/0.14.1/#Memory), Memory and errdefer | Choose storage explicitly and test allocation failure. | A cleanup statement can be omitted. Make the resource scope carry the obligation automatically. |
| [Python 3.13 execution model](https://docs.python.org/3.13/reference/executionmodel.html) and [interpreter](https://docs.python.org/3.13/tutorial/interpreter.html) | Small executable units and immediate feedback. | An interactive command is not a timing baseline. Compare the time until an actual test verdict on the same edit. |
| [Go memory model](https://go.dev/ref/mem), [pipelines](https://go.dev/blog/pipelines) and [diagnostics](https://go.dev/doc/diagnostics) | Channel synchronization, goroutine stacks, blocking profiles, traces. | A producer can remain blocked when its consumer exits. Specify shutdown and ownership transfer together. Measure instrumentation cost. |

### Memory options under the same constraints

| Choice | Strength | Counterexample | Place in PePoLa |
|---|---|---|---|
| Unique ownership with first-class lifetime parameters | Zero-copy views can live inside data structures. | A scene stores a view into a vector that later reallocates. Correctness depends on the lifetime and mutation of another field. | Start with second-class call loans. Reopen if copying or refactoring dominates. |
| Lexical regions | Reclaim a batch with a single storage reset. See [Cyclone](https://web.eecs.umich.edu/~bchandra/courses/papers/Grossman_Cyclone.pdf). | Keeping a request arena alive for the entire service retains dead intermediate objects. Resetting bytes cannot close a socket. | Bounded scratch for values without cleanup, with checked escape restrictions. |
| Strong reference counting | Convenient independent readers. | Two strong edges retain a cycle. A long last-release chain can consume a whole frame. | Exclude general strong sharing initially. Benchmark immutable snapshots later. |
| Tracing collector | Arbitrary cyclic graphs can become collectible. | A retained root keeps an unused cache alive. Collection timing does not specify when a file is flushed. [Go GC guide](https://go.dev/doc/gc-guide) describes the space and CPU trade. | Viable hosted control experiment. A mandatory collector would add work to the no-allocator case. |
| Owner plus checked keys | Graph edges need no individual ownership. | A slot generation can wrap, or a key can target the wrong pool. See [slotmap 1.0.7](https://docs.rs/slotmap/1.0.7/slotmap/). | Require pool identity and retirement on exhaustion. Charge every lookup. |

[Austral](https://austral-lang.org/spec/spec.html#rationale-linear-types) shows why linearity must propagate through containers. [Hylo](https://docs.hylo-lang.org/language-tour/bindings) separates binding and consumption. [Pony](https://www.ponylang.io/learn/tutorial/reference-capabilities/reference-capabilities/) motivates isolation for transfer. [RustBelt](https://people.mpi-sws.org/~dreyer/papers/rustbelt/paper.pdf) models safety in a subset with proof obligations for libraries. None proves PePoLa sound. These precedents lead to [separate accounting for storage, external resources and concurrent work](resources.md).

## What would change the recommendation?

If a constrained agent with equal support makes fewer semantic errors using an existing language, retain PePoLa's checked task interface and reconsider the surface. If failure comes from missing libraries, fix the library contract first. If syntax alone is the bottleneck, swap the rendering and rerun the same tasks. If even the smallest typed choice fails repeatedly, narrow the delegated operation or report the task as unsolved. Do not silently substitute a stronger model and count it as a success.
