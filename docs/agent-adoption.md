<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# Why would an AI agent choose PePoLa?

**Engineering assessment · PePoLa 0.2.2 · 30 December 2026**

[Agent results](#4-do-agents-perform-better) · [Alternatives](#6-what-alternatives-already-offer) · [Six priorities](#7-six-engineering-priorities-to-test) · [Adoption benchmark](#8-the-experiment-that-should-decide-adoption) · [Reproduction](#reproduce-the-score-experiment)

**Update for 0.2.3.** The [new study](phase-4d.md#one-required-result) asks for one required answer and explicitly tests when a rule is missing. The [verification tools](../verification/README.md#supply-one-required-result) can derive cases from independent rules, enumerate bounded local callers and check the expected trap and work. The [current report](../HARDENING.md) covers the compiler. The historical examples and measurements below retain their original scope.

**Why Phase 4D came first.** This assessment recommended an unfamiliar two-file repair before general resources. The [decision record](phase-4d.md) gives the subsequent results. The [caller review tool](../verification/README.md#review-an-edit-from-its-callers) lets an agent test a change at its application root. Default production use remains an open question.

The adoption question is economic and technical. **Does an agent deliver more correct changes, with fewer regressions and less total effort, when it uses PePoLa instead of the best supported alternative for that job?** A clean build, a short expression and a fast check each answer a smaller question.

The [roadmap](../ROADMAP.md) defines the sequence. The [manual](../LANGUAGE.md) now describes 0.2.3. This assessment retains the results for 0.2.2. The score comparison and saved-reply scoring ran on 0.2.1 and were reproduced on 0.2.2. The buffer and caller checks below use 0.2.2. This assessment used archived responses. The fresh [Phase 4D comparison](phase-4d.md#first-blind-comparison) has its own assignments and evidence.

## 1. Where the evidence stands

| Question | Evidence through 0.2.2 | Decision today |
|---|---|---|
| Does it run real native programs? | The compiler emits C11 and builds executables for Apple silicon macOS and Intel x86-64 Windows. Both machines passed their recorded suites. | The two supported targets are credible for the tested subset. Native speed relative to C, C++ or Rust remains open. |
| Can the agent inspect a precise edit? | The compiler reports the expression, type, parent, accessible inputs, ownership state and source revision. | This is the strongest feature to evaluate in a real editing workflow. |
| Can it evaluate repairs? | The compiler compares supplied replacements, checks coverage and declines ambiguous or incomplete comparisons. | Useful when the suite distinguishes the options. A unique winner can violate an untested requirement. |
| Is the syntax easier or cheaper for models? | Small public pilots give different winners by task, model and scoring rule. | No consistent advantage established. |
| Is it memory-safe for full applications? | The checker restricts local fixed-list ownership and borrowing. Several native structures have explicit limits. | General resource safety, parallel execution and universal leak freedom remain unproven. |
| Should an agent build an entire production service in it? | General OS resources, scoped workers, platform libraries, a source debugger and end-to-end application demonstrations remain on the roadmap. | Keep an existing stack as the control. Test a bounded component first. |

Sources include the [toolchain and ABI](../IMPLEMENTATION.md), [language limits](../LANGUAGE.md#limits), [hardware records](../verification/results/chips.json) and [implementation milestones](../ROADMAP.md#what-comes-next).

## 2. What the compiler takes off the agent's plate

An agent editing plain source must identify the right location, infer which names it can use, propose a change, run checks and interpret failures. PePoLa exposes several of those decisions through a single compiler interface. The compiler, interpreter and guides run offline. An external agent may still require a model service.

### Inspect a real edit

Run this from a source checkout on the Mac after following the [build instructions](../README.md#from-a-source-checkout-on-the-mac).

```sh
./pepola inspect examples/buffer.pep --entry replace --path '[2,1,2]' --json
```

This query was rerun against [buffer.pep](../examples/buffer.pep). The selected operation writes a value through a temporary editable view.

| Observed field | Result | Why it matters |
|---|---|---|
| Expression and parent | `write(v,i,n)` inside `edit(buf,v,write(v,i,n))` | The agent can replace exactly one operation. |
| Type and mode | `bool`, `synthesize` | This expression establishes its type. A preview must preserve the selected type and mode. |
| Inputs | `i` and `n` are both `u32` | The agent receives the readable inputs at the selected point. |
| Bindings | `buf` is locked, `v` is editable, both describe a three-element list | The owner cannot be consumed while the view is active. |
| Source revision | `m-556-7a61cd0746788ad2` in this checkout | Pass the current result back as `--base`. A changed file can invalidate the location. |

Two previews put the distinction between types and ownership to a practical test. The replacement `write(v,i,42)` passed the compiler's preview. The replacement `eq(freeze(buf),list(1,2,3))` would also produce a Boolean, but the compiler rejected it with `R001` because it tried to consume the borrowed owner. Neither preview wrote to the file. The successful preview gives no assurance that hardcoding 42 satisfies the task.

The path above is supplied. Locating it also has a cost. In one local walkthrough, JSON for `inspect examples/buffer.pep` used 275 bytes, adding `--entry replace` returned a 1,470-byte node list, and the final slot query used 502 bytes. The three replies together used 2,247 UTF-8 bytes including line endings. The [source file](../examples/buffer.pep) contains 552 bytes. Token counts depend on the tokenizer. A caller that knows the path may skip discovery. Account for both conditions and check whether the structured facts avoid mistakes.

See the [editor implementation](../src/editor.rs), [ownership rules](../LANGUAGE.md#variables-and-owned-lists) and [agent protocol](../LANGUAGE.md#editing-with-an-agent).

### Compare candidate repairs

The agent or its host supplies **2 to 16** alternatives for one expression. The current [selection implementation](../src/cli.rs#L891) and [regression tests](../tests/commands.rs#L333) establish the following behavior.

1. Check the original test signatures and the requested edit location. Reject an attempt by `choose` to edit a test function.
2. Check each alternative against the same original imported sources. For viable candidates, run the suite through the interpreter with a separate work budget per candidate.
3. Require the suite to pass and the edited expression to be reached at least once. Passing tests that never execute the replacement cannot establish coverage.
4. Return a proposed source only for one covered winner. Decline if there are no winners, several winners or an incomplete comparison caused by budget exhaustion.
5. In JSON mode report each verdict and include the proposed source on success. Plain success prints the source. The host must independently test the staged candidate, confirm the revision, apply only an accepted change and retest it, including native checks when required.

The optional `--base` check helps detect stale edits. It provides no write lock. The separate `fix` command can preview a narrow correction to a spelling, delimiter or conversion. It does not infer the intended algorithm. A single agent can use these tools today. Concurrent publication requires additional coordination.

## 3. A repair that passes and is still wrong

The [README score program](../README.md#your-first-program) must return the input score up to 100 and return 100 above that limit. Its tests check 19, 100 and 101. For this experiment the final return value of 100 was deliberately changed to 99 in memory. The compiler received pairs of complete replacements for the function body.

| Candidate | Replacement | Behavior |
|---|---|---|
| A | `points` | Never caps the score. |
| B | `if(eq(points,101),100,points)` | Handles just the first score above 100. |
| C | `if(lt(points,100),points,100)` | Applies the intended cap to every unsigned input. |

**Reproduced result.** The same three pairs were tried again after adding the independent case `125 → 100`.

| Pair | Original three tests | With the fourth test |
|---|---|---|
| A and B | Selects B. Running the chosen source on 125 returns **125**, which violates the rule. | Declines. Neither candidate passes. |
| A and C | Selects C. Running on 125 returns 100. | Selects C. |
| B and C | Declines. Both pass. | Selects C. |

A small Python control that evaluated the same three functions and selected the sole passing one matched **all six decisions**. This control only tests selection on these cases. It implements no parser, ownership checker, revision tracking, execution limits or coverage analysis. The [reproduction below](#reproduce-the-score-experiment) includes both sides.

Three conclusions follow.

- **Abstention matters.** When B and C tie, the compiler exposes a gap in the test suite instead of letting candidate order decide.
- **A unique winner can still violate the requirement.** B wins against A because the visible examples omit its failure. Executing an expression once cannot establish its behavior for all inputs.
- **The basic selection policy is portable.** A case for a separate language must show the additional benefit of integrating that policy with compiler knowledge, validation costs and execution rules.

The missing invariant is short. For every unsigned input `p`, the result equals `p` when `p ≤ 100` and equals 100 otherwise. The bound `result ≤ 100` alone would also accept a program that always returns zero. [Phase 4D](phase-4d.md#behavior-beyond-examples) separates sampled results from proofs, counterexamples and unresolved checks. The [score contract checker](../verification/README.md#check-the-full-score-contract) now checks this rule over all unsigned inputs for a restricted class of functions.

### When leaving the original alone is better

In [buffer.pep](../examples/buffer.pep) the original `write(v,i,n)` respects the caller’s argument. Run this read-only comparison from the source root.

```sh
./pepola choose examples/buffer.pep --entry replace --path '[2,1,2]' --before 'write(v,i,n)' --candidate 'write(v,i,38)' --candidate 'write(v,i,42)' --json
./pepola run examples/buffer.pep 1 7
```

| Alternatives | Four existing tests | Add the independent requirement `eq(main(1,7),11)` |
|---|---|---|
| Fixed 38 and fixed 42 | Selects 38 in either order. The candidate’s `main(1,7)` returns 42. | Neither passes. |
| Original and fixed 38 | Both pass. The tool declines. | Only the original passes. |

The second command still returns 11 because `choose` wrote nothing. In the selected candidate `replace(1,7)` changes from `list(1,7,3)` to `list(1,38,3)`. The visible successful-write test supplied 38 itself. Include “keep the original” in the comparison whenever it is a valid response. If both proposed repairs are wrong, a weaker test can still manufacture a winner.

### Where the caller disappears

In [the scene](../examples/scene/main.pep), `motion::advance` belongs to an imported file. Its state controls whether the scene moves. Compare two views.

```sh
./pepola inspect examples/scene --entry motion::advance --path '[0]' --json
./pepola preview examples/scene --entry motion::advance --path '[0]' --before state --expr 'mode(paused)' --json
./pepola preview examples/scene/motion.pep --entry advance --path '[0]' --before state --expr 'mode(paused)' --json
```

The first command identifies `state`. The second deliberately fails with `V001`. The [entry-file rule](../src/cli.rs#L788) requires editing [motion.pep](../examples/scene/motion.pep) directly, as the third command does. That preview succeeds. With the dependency as its entry, `choose` finds no tests and exits 2. The five tests belong to the caller.

In an isolated copy with the paused proposal applied to the dependency, `check examples/scene --native` succeeded. Running the suite from the scene root failed **2 of 5** tests, `test_position` and `test_stop`. Running the scene with `4 0.5` changed `vec3(5.0,2.0,1.0)` to `vec3(1.0,2.0,3.0)`. The proposal was legal and broke the application’s expectations. [Validate the edit and its callers together](phase-4d.md#dependency-edits-with-caller-checks) before relying on a change.

## 4. Do agents perform better?

### Writing and reading expressions

The [original arithmetic pilot](experiments.md) used six writing prompts and six reading prompts per notation. K is PePoLa's named-call core. The compact infix variant was an experiment. The Python arm allowed a restricted vocabulary. The [offline scorer](../verification/agents.py) checked K typing and evaluated supported answers over every input combination from 0 through 10. Reading required an exact decimal reply.

| Respondent | K writes that type-checked | Correct K writes | Correct K reads | Correct infix writes | Correct restricted Python writes |
|---|---:|---:|---:|---:|---:|
| SmolLM2 135M | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 |
| Qwen2.5-Coder 0.5B | 1/6 | 0/6 | 0/6 | 2/6 | 1/6 |
| Qwen2.5-Coder 1.5B | 4/6 | 1/6 | 1/6 | 4/6 | 3/6 |
| Qwen2.5-Coder 7B, four-bit | 6/6 | 6/6 | 6/6 | 5/6 | 2/6 |
| Apple on-device, separate saved trial | 4/6 | 3/6 | 4/6 | Unmeasured | Unmeasured |

The strict comparison excluded familiar operations such as `>=` and Python's `abs`. A later hand check allowing additional comparisons and `abs` raised the 7B scores to 6/6 for infix and 4/6 for Python. Under the same relaxation the 1.5B model reached 5/6 in both. This sensitivity analysis reused the original replies. It shows how the scoring rule changes the apparent advantage.

For the 7B model the six writing prompts and replies consumed **1,098 tokens in K and 1,033 in Python**. The number of correct answers changed with the scoring rule, while token consumption stayed fixed. Raw token count and cost per correct solution answer different questions.

### Comparison logic exposed a weakness

In the [follow-up study](relations.md), six business rules were each presented twice with the input names swapped. The same 7B model produced the following results.

| Measure | PePoLa K | Python |
|---|---:|---:|
| Correct answers across both presentations | 5/12 | 11/12 |
| Equality and inequality | 4/4 | 4/4 |
| Directional comparisons | **1/8** | **7/8** |
| Directional rules correct in both arrangements | 0/4 | 3/4 |
| Rules correct in both arrangements | 2/6 | 5/6 |
| Prompt tokens | 2,160 | 1,776 |
| Output tokens | 97 | 44 |
| Total prompt and output tokens | 2,257 | 1,820 |

For the rule “required exceeds ready,” the [K response](../PePoLa-observations.txt#L4538) was `if(lt(a,b),false,true)`, equivalent to `a >= b`. The [Python response](../PePoLa-observations.txt#L4765) was `a > b`. Equality separates them. The K expression for strict greater-than can be as short as `lt(b,a)`. The allowed forms differed, so this observation cannot isolate syntax as the cause.

Of the 437 additional K tokens, 384 came from the prompts and 53 from the replies. Shortening the answer alone would miss most of the observed difference. The [matched labels follow-up](relations.md) gave the 7B respondent 22/24 on infix and 18/24 on calls for expressible presentations. Smaller respondents had different rankings. Across all four respondents and formats, just 1/192 unsupported presentations received the required `other` response. The ability to decline needs its own test.

These are small, public, adaptive studies. A repeated presentation is still the same underlying problem. Prompts and accepted operators differed. The 7B run also used different hardware, quantization and decoding settings from the smaller runs. These results motivate [controlled comparisons](phase-4d.md#comparison-meaning). They cannot predict repository-scale performance or a general model-size effect.

### Selection versus independent generation

The [compiler trial](../verification/agents.py#L142) supplied **eight authored problems**, each with the edit location, three alternatives and one explicit goal test. The fixture first previewed and ran every alternative against a known answer, requiring exactly one match. The compiler then selected that option in all six orderings per problem, **48/48**. The harness retested each returned source and checked its identity. These are eight problems and 48 order checks.

**Host-only control.** A deterministic loop using the same slots, alternatives and expected values, with `preview` and `run` alone, reproduced all 48 decisions without `choose` or a model. It still used PePoLa’s parser and evaluator. M4 already returns `none` before any edit. M7 tests an open door only, so a constant 1 would satisfy that example and fail for a closed door. This fixture cannot measure discovery, independent generation, the quality of tests or the extra value of an agent.

The [saved Apple trial](../verification/results/agent-trial.jsonl#L13) returned a correct digit on **3/8** original menus, M1, M3 and M6. Five prose refusals failed the digit-only protocol. Guidance changed for M1 and M6 in 0.2.2. Of the six unchanged original prompts, one archived response was correct. **1/6 is a subset of the old replies.** It supplies no before-and-after model comparison. Nor can 3/8 versus 48/48 measure productivity.

Replaying the archived replies with `python3 -B verification/agents.py` reproduced the [saved scoring report](../verification/results/agents.json) byte for byte. This replay used no new inference. The original [reply archive](../PePoLa-observations.txt) and [study procedures](evidence.md) preserve the inputs.

## 5. Feedback speed, native execution and limits

### What 0.352 ms measures

The [paired benchmark](../verification/paired.py) compared 0.2.1 with 0.2.2 on one Apple M4 Pro with the same 256-function program. For each condition and version, the run recorded 1,000 timed observations after warmups. The 95th percentile is the 950th value in ascending order. These [samples](../verification/results/paired-021.json) also underlie the [hardening report](../HARDENING.md#iteration-and-agent-usability).

| Operation | 0.2.1 p95 | 0.2.2 p95 |
|---|---:|---:|
| Check a valid change via the launcher | 12.261 ms | 12.653 ms |
| Reject a type error via the launcher | 11.955 ms | 12.303 ms |
| Run a change via the launcher | 12.386 ms | 12.711 ms |
| Invoke the compiler directly for a check | 3.531 ms | 3.515 ms |
| Recheck one changed leaf in an open session | 0.345 ms | **0.352 ms** |

The last case excluded startup and file writing. The session reparsed the file and reused 255 of 256 function checks. The direct compiler check was essentially unchanged. The [session interface](../src/session.rs#L28) supports `check`, `test`, `run`, `inspect` and `build`. Timing a session check cannot establish the cost of `choose`, a model call or a complete repair.

The paired session p99 was 0.362 ms for 0.2.1 and 0.370 ms for 0.2.2. A [standalone run](../verification/results/incremental.json) recorded 0.365 ms for 0.2.2. The earlier 0.337 ms p95 was a 0.2.1 observation from `verification/results/paired.json` inside the original `v0.2.1-verified/PePoLa-0.2.1-source.zip`. The current [other pair](../verification/results/paired.json) compares 0.2.0 with 0.2.2. Keep runs separate. The adoption study must include all the time an agent spends solving a task.

### What runs on hardware

The [native build path](../IMPLEMENTATION.md#native-execution-on-the-two-computers) lowers PePoLa to C11, then uses Apple Clang or Zig's C compiler. The programs run under macOS and Windows. The [hardware record](../verification/results/chips.json) shows **102/102 on Apple M4 Pro** and **102/102 on Intel Core i9-14900**. These are mixed compiler, program and decoder checks. Each machine also passed [16 local builds](../verification/results/kits.json). This establishes execution on the tested workloads. Application throughput against another language remains unmeasured.

### Which limits an agent can rely on

| Mechanism | Checked today | Remaining exposure |
|---|---|---|
| Ownership | One outstanding view per local fixed-list owner, restricted access under a loan, invalid reuse after a move, agreement at branch joins. | General heap objects, OS handles, foreign pointers and concurrent sharing need their own rules. |
| Work budget | The default is 1,000,000 evaluated expression entries per run or suite. Each candidate has a suite budget. Exhaustion can identify the stopping expression. | A language step can involve different amounts of work. Fuel supplies no wall-clock deadline or total memory bound. |
| Program size | A named package is limited to 32 modules and 256 KiB of raw source including embedded imports. A native entry has limits of 128 active functions and 4,096 reachable expression nodes. | A successful small example cannot establish behavior on a large application. |
| Native storage | Named-module value cells are capped at 1,048,576 32-bit words, or 4 MiB. A program one word over the cap type-checked but failed native generation with `L001` on both target paths. | This cap excludes other process memory. A passing interpreted candidate still needs a build check. |
| Effects | Current examples use `!{}`. The editor emits an empty effects list for this restricted language. | No demonstrated general permission system for files, networking or concurrent effects. |

Sources include [language limits](../LANGUAGE.md#limits), [editor output](../src/editor.rs#L174), [storage results](../verification/results/storage.json) and [implementation boundaries](../IMPLEMENTATION.md#publication-and-boundaries). The 549 native storage comparisons ran on the Mac. The Windows storage result for the oversized case concerns code generation.

## 6. What alternatives already offer

A fair engineering decision compares complete workflows. For a new database component, for example, include the costs of using an existing library, reviewing changes, debugging, deployment and maintaining the result. The project has yet to quantify the cost of switching stacks, the models' prior familiarity or ecosystem coverage.

The following are capabilities described by the projects themselves. No performance ranking follows from this documentation.

| Alternative | Documented overlap | Comparison PePoLa should face |
|---|---|---|
| Rust | [Ownership rules](https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html) and [structured diagnostics](https://doc.rust-lang.org/rustc/json.html) with applicability grades for suggested fixes. | Give a Rust agent type information, compiler suggestions, tests and the same repair budget. |
| MoonBit | Its [Agent IDE](https://docs.moonbitlang.com/en/stable/toolchain/moonide/index.html) offers type and documentation lookup, reference search, structural outlines and semantic renames. | Measure successful cross-file changes and how much code the agent must read. |
| AILANG | Its [project documentation](https://github.com/sunholo-data/ailang) describes explicit effects, contract checks with Z3, inline tests and package coordination for agents. | Compare the supported properties, failure reports and cost of checking equivalent contracts. |
| Serena | Its [agent toolkit](https://github.com/oraios/serena) provides symbol-based retrieval and editing over language servers and IDE services. | Test how much of the gain is available by improving the tools around an existing language. |

For a wider study, use Python for rapid scripting and test selection, Rust or C/C++ for native components, Go for services and Zig for explicit allocation tasks where the workload warrants it. These are proposed controls. Each needs an implementation of the same observable behavior, equivalent failure cases and realistic libraries.

**The most informative control is an existing language with comparable agent tools.** If that combination matches PePoLa on task success, cost and regressions, the case for migrating a working project becomes weak. If the benefit comes from assistance alone, that supports investing in the interface.

## 7. Six engineering priorities to test

The [roadmap](../ROADMAP.md) separates the first three subjects and calibrated assistance from later work on multi-agent transactions and general resources. The [Phase 4D findings](phase-4d.md#what-changes-first) give the decisions. This list groups the original engineering questions by subject.

### 1. Expand semantic editing

Keep `.pep` as the canonical source. First test an edit to one expression in a dependency while preserving its application’s tests. Record both revisions and the affected callers. Broader refactorings, such as function extraction, can follow if this works.

**Test.** Change a referenced function while a proposal is being prepared. Detect stale inputs, preserve binding scope and ownership, check affected callers and leave no partial change on rejection. Compare against a text patch and an existing semantic refactoring tool.

### 2. Generate only the reasoning context the task needs

Extend `inspect` with relevant signatures, dependency edges, effects, available resource budgets, affected tests and downstream obligations. Identify each fact's source and revision. Let the agent request more context when necessary.

**Test.** Within each calibrated agent configuration compare the compact view with the full relevant files on paired tasks in fresh, counterbalanced sessions. Include a dependency outside the visible function that changes the correct fix. Measure total context retrieved, follow-up requests, missing facts and hidden-test success. Saving tokens while increasing silent failures is a loss.

### 3. Turn specifications into checkable obligations

Start with pure, bounded functions such as the score cap. Combine concrete examples, generated properties and counterexamples. Where a supported proof method exists, report the precise input domain and assumptions. Distinguish a proof, a counterexample, passing samples and an inconclusive result.

**Test.** Present the true cap, the shortcut and a constant-zero implementation. Reject both incorrect implementations under the full contract. Force a timeout and an unsupported operation. Both must remain unresolved. Test the contract independently of the implementation author.

### 4. Coordinate multi-agent changes as transactions

Build on source revisions with explicit read and write sets, dependency validation and atomic publication. A physics agent changing coordinate units and a graphics agent consuming those coordinates can conflict even when their text patches touch different files.

**Test.** Interleave two edits, interrupt one before publication and retry it. Check that independent changes survive, incompatible assumptions trigger a clear conflict and readers never observe half a change. Report validation and waiting time as the number of workers grows.

### 5. Adapt assistance to measured capability

Use the [same semantics at five levels of help](phase-4d.md#one-language-at-five-levels-of-help). Start with concrete predictions and the option to decline. Compare direct relation names and alternative renderings with equivalent operations before proposing any syntax change.

**Test.** Compare several small local models and larger agents under equal budgets. Include missing answers and irrelevant suggestions. Charge the cost of creating candidate menus, generating tests and consulting any stronger model. Measure whether a cheaper agent can reach the same hidden correctness and regression threshold.

### 6. Make native resource guarantees explicit

For a rendering or decoding kernel, expose what the compiler can bound about storage, execution steps, ownership, external effects, disjoint writes, error handling and target compatibility. Distinguish static bounds, enforced runtime limits and observed peaks.

**Test.** Exercise exact and one-over limits, allocation failure, early return and cleanup failure. As features arrive, add cancellation and conflicting writes. Validate native output on both CPUs with equal workloads, comparable optimization and the same observable error semantics. Report latency, throughput, peak memory, code size and any unsupported guarantees separately.

The long-term rationale is a hypothesis. As models become more capable, syntax assistance may matter less. Explicit obligations, reproducible failures and safe coordination could remain useful for stronger agents. Repeating the same evaluation across model generations is how to test that prediction.

## 8. The experiment that should decide adoption

The [first native repair comparison](phase-4d.md#first-blind-comparison) separates independent diagnosis from a supplied location or a supplied menu. The broader [study design](validation.md) still proposes **72 fresh task families** across [six domains](workloads.md), including **18 edit families**. Neither that pilot nor independent confirmation is complete.

### Compare five workflows

| Workflow | Language | Agent access |
|---|---|---|
| A | PePoLa | Ordinary source editing, builds, diagnostics and tests |
| B | PePoLa | A plus compiler inspection, guarded previews and candidate comparison |
| C | Best supported alternative for the task | Ordinary source editing, builds, diagnostics and tests |
| D | Same alternative as C | Comparable semantic tooling, candidate evaluation and test feedback |
| E | Deterministic host on each applicable stack | No model. Same visible information, candidate supply, tests and limits, including the original as a control. |

Compare B with A to measure the benefit of PePoLa assistance. Compare D with C to measure the same effect on the alternative. **B versus D is the adoption comparison.** For success rates, `(B − A) − (D − C)` measures the difference in assistance gains. It can be positive while D still wins. Compare B and D with their corresponding E under matched information. A selector with a supplied menu cannot stand in for an agent given only an issue.

### Protect the comparison

1. **Use new problems.** Cover bounded frame processing on the two computers, backend logic, infrastructure, application state, 3D and games. In each domain use three families each for generation, behavior prediction, debugging and edits that preserve existing behavior. Exclude the public score, scene, buffer and pilot tasks and their close variants.
2. **Separate algorithmic kernels from applications.** Validate equivalent bounded kernels first. Declare missing capabilities and report the resulting coverage gap. Reserve application claims for real persistence, concurrent requests, reversible operations, rendered output and playable interaction.
3. **Freeze the rules.** Before testing, specify models, versions, hardware, existing libraries, time, token and tool budgets, allowed retries, scoring and stopping criteria. Use independent calibration to define the weakest supported group. Use fresh sessions and randomized, counterbalanced task order.
4. **Keep the judge independent.** Freeze hidden examples, properties and disallowed behaviors before exposing the task. Include ties, no valid candidate, stale edits, incomplete checks, tests that miss the changed code and misleading public successes. Keep first attempts, final outcomes and failures.
5. **Treat a task family as the unit of evidence.** Reorderings and retries add observations within a family. Report paired uncertainty by family, model and skill. Publish inconclusive results. Reserve fresh families for a confirmatory study after choosing the workflow.
6. **Evaluate maintainability.** Hand the finished program to a different agent or reviewer for a follow-up change. Measure review time, new defects, context needed and recovery effort. Record the cost of missing libraries and integration work.

### Count the cost of solving the problem

A verified success is a frozen submission that satisfies the independent behavior and regression checks within the agreed budget. Define policy and resource requirements in advance. Report completion rate alongside cost.

```text
cost per verified success =
    total measured cost across all assigned tasks and attempts
    / number of independently verified successes
```

Count failed work, locating the edit, constructing alternatives and tests, prompts, replies, tool output, model calls, compilation, execution, retries, debugging, review, escalation and human intervention. Define monetary rates in advance. Avoid charging twice for inference that already includes compute. Where pricing is unavailable, publish tokens, machine time, elapsed time and human minutes separately. With zero successes the ratio is undefined. Report the failure count.

Also report first-attempt success, final success, error localization, wrong answers accepted, valid edits rejected, appropriate abstentions, p50 and p95 latency, timeouts and regression rates. Include sample sizes and the underlying counts. A faster average among only the successes can conceal abandoned tasks.

### Earlier proposed targets and their status

The earlier assessment floated the following numbers to illustrate possible adoption criteria. **They have no measured basis as thresholds.** They are retained for traceability. None is an achieved result, a forecast or an approved acceptance gate. Calibrate the actual thresholds to the workload and switching costs before the confirmatory trial.

| Metric | Illustrative target | Measurement required |
|---|---:|---|
| Tokens per verified success | 50% lower | All prompt, response and tool tokens, including failures, divided by successes |
| Autonomous completion | 20 percentage points higher | Absolute difference in hidden-test success within budget |
| Failed repair attempts | 50% fewer | Failed attempts per assigned task with identical retry limits |
| Context for local changes | 75% lower | All task-specific context retrieved, including follow-up requests |
| Silent regressions | 80% fewer | Previously accepted changes that break independently checked behavior, with counts and denominators |
| End-to-end development time | 2–5× speedup | Baseline elapsed time divided by PePoLa elapsed time for comparable verified work |
| Native performance | Competitive with optimized Rust and C | Predefined acceptable latency, throughput and memory differences for each workload |
| Human intervention | Substantially reduced | Review minutes, manual corrections and escalations per verified task |

The earlier tenfold cost reduction was an illustration of a compelling outcome. There is no evidence that PePoLa achieves it or needs that exact margin. A smaller reliable gain may justify adoption for one component while failing to cover migration for an entire system.

### Decide what to build next

- **Recommend a defined workload** only if a fresh confirmation clears the [registered decision rule](validation.md#a-decision-rule-that-can-fail) for B versus D with acceptable regressions, supported deployment and a total cost that justifies switching.
- **Investigate the interface** if assistance improves both languages similarly. Report the B versus D result independently. Test whether the same operations would be useful on established stacks.
- **Narrow the claim** if benefits occur only for specific agents, kernels or curated candidate sets. State the population and operating conditions.
- **Withhold a general recommendation** if independent correctness, safety or cost criteria fail, or if the comparison remains too imprecise. Do not expand the benchmark after inspecting results unless that procedure was agreed in advance.

The [first comparison](phase-4d.md#first-blind-comparison) follows this recommendation on a single bounded repair format. Separate follow-ups examined [execution evidence before localization](phase-4d.md#execution-before-location), [writing one known expression](phase-4d.md#one-known-expression) and [enforcing a Boolean reply format](phase-4d.md#boolean-replies). The last two give the author the location and rule. Keep these results separate. Retire the exposed tasks and close variants before making a wider claim.

## Reproduce the score experiment

The commands below use the project root, a POSIX shell and Python 3.11 or later. The [Mac launcher](../pepola) builds the local compiler if needed. The experiment passes source through standard input and leaves the examples untouched. The output columns are test count, offered pair, PePoLa decision, Python decision and the selected PePoLa program's output for 125. A dash means no selection.

```sh
./pepola --version
python3 -B - <<'PY'
from itertools import combinations
import json
from pathlib import Path
import subprocess

guide = Path("README.md").read_text(encoding="utf-8")
example = "module score\n" + guide.split("module score\n", 1)[1].split("\n```", 1)[0] + "\n"
cap = "if(lt(points,100),points,100)"
fault = "if(lt(points,100),points,99)"
broken = example.replace(cap, fault)
choices = {
    "A": ("points", lambda n: n),
    "B": ("if(eq(points,101),100,points)", lambda n: 100 if n == 101 else n),
    "C": (cap, lambda n: min(n, 100)),
}

def invoke(source, *args):
    p = subprocess.run(["target/release/pepola", *args, "--json"], input=source,
                       capture_output=True, text=True, timeout=10)
    result = json.loads(p.stdout or p.stderr)
    if p.returncode and result.get("code") != "V002":
        raise RuntimeError(result)
    return result

tests = [(19, 19), (100, 100), (101, 100)]
for count in (3, 4):
    if count == 4:
        broken += "fn test_far()->bool!{}=eq(main(125),100)\n"
        tests.append((125, 100))
    for a, b in combinations(choices, 2):
        passed = [k for k in (a, b) if all(choices[k][1](x) == y for x, y in tests)]
        control = passed[0] if len(passed) == 1 else ("tie" if passed else "none")
        row = invoke(broken, "choose", "-", "--path", "[]", "--before", fault,
                     "--candidate", choices[a][0], "--candidate", choices[b][0])
        if row["ok"]:
            selected = (a, b)[row["choice"]]
            value = invoke(row["source"], "run", "-", "125")["value"]
            if value != str(choices[selected][1](125)):
                raise ValueError((selected, value))
        else:
            selected = {"multiple candidates passed": "tie",
                        "no covered candidate passed": "none"}[row["message"]]
            value = "-"
        if selected != control:
            raise ValueError((row, control))
        print(count, a + b, selected, control, value)
PY
```

Observed output on the verified 0.2.2 Mac compiler follows. The six decisions and selected values matched 0.2.1.

```text
pepola 0.2.2 (K + modules)
3 AB B B 125
3 AC C C 100
3 BC tie tie -
4 AB none none -
4 AC C C 100
4 BC C C 100
```

For the saved model and compiler trials, run `python3 -B verification/agents.py` without `--collect`. Compare the JSON with [agents.json](../verification/results/agents.json). The [verification guide](../verification/README.md#agent-usability) describes the saved inputs. The hardware and timing tables above use recorded runs. This document review did not initiate new hardware trials, train a model or run a fresh agent benchmark.
