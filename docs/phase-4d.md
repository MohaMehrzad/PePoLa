<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# Phase 4D · AI-native language validation

**Decision · Check the requirement first.** None of four local respondents fixed a faulty PePoLa program from the issue alone in the first comparison. With the location supplied, one respondent fixed four of 12 faults. Even a single Boolean decision proved difficult when a fact was missing. The [fifth study](#one-required-result) found both unnecessary requests for information and guesses where the owner needed to decide. Use the [independent rules](../verification/README.md#supply-one-required-result) first. Keep [comparison help](#trying-a-six-row-guide) optional.

[First comparison](#what-the-agents-actually-fixed) · [Execution before location](#execution-before-location) · [One expression](#one-known-expression) · [Boolean replies](#boolean-replies) · [One required result](#one-required-result) · [Inspect a failure](../verification/README.md#start-with-a-symptom) · [Review a proposed edit](../verification/README.md#review-an-edit-from-its-callers) · [Read the decisions](#evidence-required-to-move-on)

[PePoLa 0.2.3](../LANGUAGE.md) retains the named-call grammar. The [hardening report](../HARDENING.md) covers changes to numerical results, the compiler protocol and tools. The first four studies used 0.2.2. The fifth used 0.2.3. Phase 5 awaits review.

[Roadmap](../ROADMAP.md) · [Adoption evidence](agent-adoption.md) · [Study methods](validation.md) · [Current tools](../LANGUAGE.md#editing-with-an-agent)

**Can an agent fix an unfamiliar native program, preserve its callers and show why the change is right?** Start with the least capable agents we intend to support. Check whether help reduces their mistakes and total effort. Repeat on stronger agents to detect regressions and unnecessary constraints.

PePoLa is a programming language. Every author works on ordinary `.pep` files. The same source, dependencies, compiler, settings and target must give the same meaning regardless of who wrote the program or which help they used. Checking and running a self-contained program stay offline. Existing agents are test users. Training, hosting and selecting a model are outside the language.

## What changes first

The [0.2.2 review](agent-adoption.md) found three ways a plausible answer can be wrong. These **public examples** guide design and regression tests. Keep them and their close variants out of blind scoring.

| Observation | Decision it motivates | What would expose a bad solution |
|---|---|---|
| A 7B respondent got 4/4 equality or inequality presentations right in both languages, but only 1/8 directional comparisons in K against 7/8 in Python. | Test whether the agent reverses operands, mishandles equality, misunderstands the rule or cannot express it. | Swap the argument names, include equal inputs and ask for a prediction before a repair. |
| A shortcut won the score test but returned 125 instead of 100. A fixed write passed four buffer tests but changed `main(1,7)` from 11 to 42. | Specify the full behavior independently and keep the original program as a control. | Reject the shortcut, a constant and an unnecessary edit even when all visible examples pass. |
| Editing `motion.pep` in isolation left out the scene’s tests. A proposed paused state passed native preflight and broke two caller tests. | Name both the file to change and the project that must still work. | Change an import during review or leave the dependency well typed while breaking a caller. |

**First priority (P0).** Diagnose the weakest agents’ failures, isolate comparison meaning from spelling, specify independent checks for bounded behavior and validate dependency edits from the application root. A safe refusal or a request for missing information must be possible.

**Second priority (P1).** Compare compact compiler context with full files, test different amounts of help and measure end-to-end effort against equally supported alternatives. Include an unassisted baseline. Use isolated sessions and counterbalance the order of conditions.

**Later.** Revisit general refactoring, coordinated publication by multiple agents and application-scale work after the bounded case. General resources belong to Phase 5 and program threads to Phase 6. Two agents editing files and two threads executing a program have different correctness requirements.

## Seven design rules

| Rule | What to give the agent | How to check it |
|---|---|---|
| Minimize reasoning | A direct way to express the intended relation and a precise description of failures | Count reversals, missed boundaries and wrong explanations on fresh tasks. |
| Minimize context | The facts needed for this decision, their origin and a way to request more | Charge discovery and follow-ups. Include a decisive fact outside the edited function. |
| State behavioral contracts | Inputs, required results, protected behavior, failures and limits | Seek counterexamples that distinguish the intended function from a shortcut. |
| Edit by meaning | A named function and an expression with its type, mode and ownership state | Reject a stale location, a moved owner or a change that silently alters the binding. |
| Verify the whole change | The affected callers, independent checks and a result tied to the exact revision | Recheck from the root. A clean build can still return the wrong value. |
| Adapt assistance | A task small enough for the measured ability, with a way to decline or escalate | Report unaided and assisted results separately, including who finished the work. |
| Make execution predictable | Order of evaluation, trap site, work budget, storage bounds and target | Compare reference and native results, first failure and exact limits on both computers. |

## One language at five levels of help

These are ways to assign a task. The first comparison tested bounded selection and expression edits. Work on larger units remains a proposal. They are independent of model size, vendor and price. Calibrate reading, writing, diagnosis and editing separately on unrelated problems. A strong writer can still need help identifying a fault.

| Task the agent can handle | Smallest useful assignment | Responsibility retained by the host |
|---|---|---|
| 1 · Select an operation | Choose an offered action or explicitly decline when none fits. | Construct and check the choices. Handle ties, missing answers and escalation. |
| 2 · Complete an expression | Supply a replacement under local type, value and ownership constraints. | Locate the slot, provide context, preview and test the candidate. |
| 3 · Write a function | Implement a signature with examples and a behavioral obligation. | Maintain independent requirements, boundary cases and caller checks. |
| 4 · Change a module | Choose an algorithm, find affected callers and preserve interfaces. | Validate the dependency graph, resources and target behavior. |
| 5 · Coordinate a system | Decompose a change across modules or authors and review the handoff. | Preserve invariants across revisions and verify the integrated result. |

Use the least help that meets a predeclared correctness and effort requirement. Keep direct source available at every level. A menu win establishes selection only. If a stronger agent supplies the location, algorithm or tests, attribute and charge that work. Level 5 describes a future workflow. Version 0.2.3 has no transactional multi-agent publisher.

## Three engineering trials

### Comparison meaning

Today `lt(a,b)` and `eq(a,b)` are the comparison primitives. For **already evaluated** unsigned values, `lt(b,a)` expresses strict greater-than. Equality must yield false. We compared direct names such as `gt` and `ge` with the existing comparisons in experimental prompts. We also compared call and infix renderings with the same available relations. The additional names and infix syntax remain outside 0.2.3.

First ask for the answer on concrete inputs. Next ask for the rule and its expression. Vary one factor at a time, including the prompt guide. Match operation sets, decision space, examples and budgets. Record total input and output costs. Require success in both name orders on new rules. Keep a separate practical comparison with unrestricted idiomatic alternatives.

A spelling experiment must preserve left-to-right, exactly-once evaluation. Swapping two unevaluated expressions can change the first trap or which operation spends the last unit of fuel. Test order, repeated work, skipped branches and exact budgets before considering any language change. Do not silently insert extra charged operations.

### Behavior beyond examples

For every `u32` input `p` the score result must equal `p` when `p ≤ 100` and 100 otherwise. The weaker rule “at most 100” admits constant zero. The shortcut that handles only 101 fails at 125. Keep this requirement independent of the code under review.

| Review result | Meaning |
|---|---|
| Proved within scope | A sound argument covers the stated domain, assumptions and execution semantics. Name the method and exclusions. |
| Counterexample | A reproducible input violates an obligation. Show the expected and actual result or failure. |
| Samples passed | All listed cases passed. State the coverage and what was left out. |
| Inconclusive | A required check was unsupported, timed out, exceeded its budget or lacked information. Withhold approval. |

Use independent cases for ordinary, boundary and wrong-but-plausible behavior. Check the specification itself against known bad implementations. Passing examples cannot become a proof by relabeling them. The [host tools](../verification/README.md#review-an-edit-from-its-callers) implement these statuses. For the score rule, [check the full input range](../verification/README.md#check-the-full-score-contract) when the function uses only the supported comparisons and branches. For a two-input unsigned comparison, [check every ordering region](../verification/README.md#check-an-ordering-requirement), including equality. These are optional host tools.

### Dependency edits with caller checks

1. Identify the issue, validation root, edit file, symbol and slot. Capture the relevant source bytes, import resolution, tool version and settings. Keep the original as a baseline.
2. Inspect the caller obligations and ownership facts. Show why each fact was included. Ask for a missing dependency instead of guessing.
3. Stage a candidate in an isolated copy that preserves the project layout. Check the edited module and every declared validation root, including independent caller tests. Run native preflight and the required builds and executions for the claim.
4. If any read input has changed, discard the stale verdict and inspect again. A revision label is a useful hint. Compare exact inputs before accepting the result.
5. Report the proposed change, failures and limits. Keep the original intact on ambiguity, incomplete checks or conflict. Rerun the relevant checks on the actual accepted revision. A preview grants no write authority.

Run the [working example](../verification/README.md#review-an-edit-from-its-callers) with `verification/edits.py`. Its `file` selects the edited module and `roots` lists the application entries. With `scope` set to `all`, it also discovers all local `main` functions that can reach the edit and checks affected sibling test suites. It compares the original and alternatives without publishing a change. [The scene example](agent-adoption.md#where-the-caller-disappears) shows why the distinction matters.

## First blind comparison

**30 December 2026 · local experiment.** Four existing models worked as test users on Apple silicon. Each received an issue affecting two files, a requirement for each of three stages, the original source and three public checks. The agent had to identify the first wrong helper, show the actual and required value there for another input and submit one change or `KEEP`. It saw public feedback once before its final decision. A mistaken diagnosis did not prevent a repair.

| Arm | Language | Help available |
|---|---|---|
| A | PePoLa | Ordinary source, native build and public execution feedback |
| B | PePoLa | A plus inspection of a guessed helper, caller information and a checked comparison |
| C | Rust | Ordinary source, native build and public execution feedback |
| D | Rust | C plus a checked signature, caller information and a checked comparison |
| E | Both, separately | A deterministic host with the same public inputs. It can keep the original, check supplied choices, report a tie or decline. It cannot invent a change. |

**What was blind.** Test users received no private answers, repository access, shared session or other respondent’s transcript. Authors and reviewers knew the problems. The controller kept the independent judge outside the public edit loop. A [local record](../verification/README.md#replay-the-phase-4d-comparison) fixes the protocol, allocation, compiler, respondent files, checks and scoring code before calibration. All submissions closed before scoring. There is no external timestamp witness.

**What counts.** Six original programs contained a fault, four in a dependency and two in the caller. Two already worked and required an explicit `KEEP`. Only a correct decision with all caller results right earns credit. An agent could replace one whole helper expression in a bounded unsigned arithmetic fragment. The source had to compile. All three stage outputs mattered, including intermediate values the last stage could mask.

**Scope.** The eight original applications have 351 caller rows, 24 public and 327 withheld. Two changed requirements add 84 rows and two context controls add 72. Before exposure we checked 64 program variants per language against the finite contracts, including deliberately bad changes and offered alternatives. Both native stacks ran at optimization level 2 with checked arithmetic. The PePoLa interpreter also had to agree. The Rust programs used a fixed driver. Rust offered ordinary comparison symbols. The two languages had matched tasks and assistance, with distinct syntax and checker internals.

**Budget.** Each editing assignment allowed 120 seconds, 4,096 input and output tokens combined, at most 1,536 input tokens per call and 72 generated tokens per reply. The initial diagnosis or a request for more context could add a third call. Each calibration, prediction or expression question allowed 30 seconds, 640 total tokens and one reply. Greedy decoding used the original chat templates and fresh sessions. No answer was retried or selected from several attempts.

**Which comparisons matter.** B against D is primary. B minus A and D minus C measure the change with assistance on each stack. E measures what a fixed procedure can do with the same public information. A supplied location, a menu, a reordered menu and a follow-up each answer different questions. None adds a new independent issue. The 1,144 assignments comprise 32 calibration questions, 720 main assignments, 72 caller-context controls, 32 predictions, 256 expression presentations and 32 follow-ups.

### Registered expectations

We calibrated reading, writing, diagnosis and editing with two unrelated questions each. The lowest total defined the primary respondent before the language tasks. For assisted PePoLa we set a working floor of **6/8 decisions, 4/6 actual fixes, 2/2 correct keeps and 3/6 exact diagnoses paired with a fix** for every respondent at that minimum. The operating limits were 5,500 visible tokens and 160 seconds per verified issue decision, charging failed assignments too.

An improvement of one decision in eight was worth investigating. The descriptive equivalence margin was 6.25 percentage points. A loss greater than one decision in eight on a matched edit or prediction measure required review. These are exploratory engineering criteria. The eight related tasks cannot establish statistical equivalence, agent-wide performance or economic value. The larger [72-family pilot](validation.md#pilot-design) and fresh confirmation remain separate.

### What the agents actually fixed

**No autonomous PePoLa repair passed from the issue alone.** The first and final scores were the same for A and B. The only credited decisions in those workflows were explicit choices to keep two already-correct programs. They came from a respondent that said `KEEP` on all eight issues.

| Respondent | Calibration | A · PePoLa | B · assisted | C · Rust | D · assisted | B only / D only |
|---|---|---|---|---|---|---|
| SmolLM2 135M | 0/8 | 0/8 | 0/8 | 0/8 | 0/8 | 0 / 0 |
| Qwen2.5-Coder 0.5B | 1/8 | 2/8 | 2/8 | 0/8 | 0/8 | 2 / 0 |
| Qwen2.5-Coder 1.5B | 4/8 | 0/8 | 0/8 | 0/8 | 0/8 | 0 / 0 |
| Qwen2.5-Coder 7B · 4-bit | 6/8 | 0/8 | 0/8 | 1/8 | 0/8 | 0 / 0 |
| E · deterministic host | No inference | 2/8 on PePoLa | Same host | 2/8 on Rust | Same host | Not applicable |

The host kept the two programs that passed public checks and declined the other six on each stack. We measured it once per stack. The B−A gain was zero for every respondent. D−C was zero except for a loss of one decision by 7B. That gives PePoLa a relative gain of one for 7B even though B and D both scored zero. No comparison establishes equivalence.

**The assistance depended on a usable guess.** The three smaller respondents supplied no usable helper location for any issue. B and D each inspected 0/8 guessed functions for each of those respondents. The lowest respondent’s eight final B replies were invalid and all eight hit the output cap. The 0.5B respondent kept six faults. The 1.5B respondent declined six issues and kept two faulty programs. Their different failures call for different interventions.

**The strongest local respondent** triggered seven inspections per assisted stack. In B it localized one of six faults, gave no exact numerical diagnosis and submitted six invalid final answers across eight issues. Some mixed PePoLa calls with unsupported infix arithmetic. In D it localized two faults and supplied one exact witness. The sole actual repair in the primary experiment was its plain Rust edit to `ledger`. The expression `n/2` passed all 51 checks. Its diagnosis named the correct helper and reported 12 as the actual value and 18 as the target. The actual value was 64 and the target was 16. No respondent paired an exact witness with a correct fault repair in any arm.

**Tests can miss the damage.** Across 128 issue assignments, six final answers proposed replacement when a correct original required `KEEP`. Two repeated the same PePoLa body in `kiln`. Two changed only Rust spacing. Both Rust replacements on `carousel` lost previously correct results. The assisted one passed every public check yet broke eight withheld rows. At input 2, stage 2 returned 3 instead of 1. A third regression affected the already faulty PePoLa `ledger`. All submissions stayed in isolated copies.

### What changed with more help

| Condition | Observed result | Limit |
|---|---|---|
| Location supplied | 7B scored 3/8 in B, fixing `binding` and `tiles` and keeping `kiln`. It scored 0/8 in A, 2/8 in C and 1/8 in D. | An author supplied the helper. Neither the diagnosis nor the search was autonomous. |
| Compact source | In B, 1.5B went from 0/8 with full source and a known location to 2/8, fixing `beat` with `rem(n,5)` and keeping `kiln`. In B, 7B repeated its three correct decisions with 7,285 visible tokens across eight issues, down from 8,688. In D, 7B scored 3/8 with 7,042 tokens. | These are repeated tasks. Compact and full code can differ in more than length. |
| Missing caller | One hidden scale made helper input 21 require 7 in one caller and 3 in the other. No respondent requested the missing files. In A with full source, 1.5B initially solved `chime` with `div(n,3)`, then chose `KEEP`. No final answer succeeded on either control. | This does not isolate a cost of omission. Correct first submissions can also be lost. |
| Choices supplied | The host got 6/8 in each order on each stack. It selected two actual fixes, kept two correct originals and made two correct refusals. The best respondent result in either order was 3/8. | On `ledger` a public winner was wrong. On `binding` a public tie hid one valid choice. A passing public preview cannot certify intent. |
| Handoff | Twelve of 32 follow-ups inherited compilable submissions and 20 fell back to the originals. Sixteen had an earlier fault outside the allowed edit. Follow-up success and joint success were both 0/32. | No independently correct predecessor qualified. Conditional success is undefined. A competent second agent inheriting a verified solution remains untested. |

**One loss exceeded the review limit for the strongest respondent.** With a supplied location, 7B scored two decisions lower on plain PePoLa than on plain Rust (A 0/8, C 2/8). With assistance the difference went the other way (B 3/8, D 1/8). When choices were offered, B trailed A by one in each order and D by one in the initial order. Those losses reached the tolerance limit. An aggregate gain would hide these differences.

### Comparison meaning and spelling results

All 32 predictions missed the registered three-digit rule. **31 were format failures.** The only well-formed reply was wrong. As a separate diagnostic, removing internal whitespace would recover three correct replies, all from 7B, and one rule with both orders correct. The registered result stays 0/32. The task confounds following a reply format with reasoning about order.

For expression writing, require both name orders to be right. Each column below has 16 pairs per respondent. The spelling columns and vocabulary columns regroup the same presentations.

| Respondent | Calls | Infix | Only `lt` and `eq` or equivalents | Expanded comparisons |
|---|---|---|---|---|
| 135M | 0/16 | 0/16 | 0/16 | 0/16 |
| 0.5B | 0/16 | 0/16 | 0/16 | 0/16 |
| 1.5B | 2/16 | 0/16 | 1/16 | 1/16 |
| 7B | 3/16 | 0/16 | 1/16 | 2/16 |

For 7B, 24/64 individual expressions passed. Of the 40 misses, 18 reversed direction, four missed the equality boundary, three had the wrong form and 15 fell outside those categories. A guide produced 12/32 individual successes, the same as omitting it. Individual infix successes did not survive both orders. Keep the distinction between rendering and meaning. No spelling change is justified by this pilot.

### Costs and coverage

All 1,144 assigned records closed, including invalid answers and refusals. No infrastructure assignment was removed. The sensitivity counts excluding infrastructure failures are identical. Of 1,920 replies, 365 reached the generation cap. We cannot infer what longer replies would have achieved.

| Respondent | B tokens in + out | B wall seconds | D tokens in + out | D wall seconds |
|---|---|---|---|---|
| 135M | 14,130 + 1,707 | 8.63 | 13,003 + 1,694 | 8.60 |
| 0.5B | 11,330 + 49 | 5.97 | 11,086 + 199 | 6.64 |
| 1.5B | 11,124 + 83 | 11.03 | 10,928 + 91 | 10.98 |
| 7B | 12,432 + 384 | 45.09 | 12,399 + 218 | 44.50 |

Each row includes all eight issue assignments per arm, including failures. **Cost per actual fix is undefined in both assisted arms.** The two correct 0.5B keeps cost 5,689.5 tokens per correct decision across its B assignments. This exceeds the token screen even before considering the missing repairs. The weakest respondent missed every quality floor. A zero score on both stacks supplies no evidence for migration.

The local [replay instructions](../verification/README.md#replay-the-phase-4d-comparison) identify the full report, per-skill counts, first and final answers, latency, load costs, tool streams by byte count and exact records. Work was blocked by respondent, so absolute timings may reflect run order. Human effort for problems, menus, testing, review and integration was not fully metered. Energy and equipment were not priced. No remote inference was used. A net cost advantage remains unknown.

## Execution before location

**A trace helped the 7B respondent name a helper on simple branches. It did not produce a repair.** This second study used 16 new two-file programs on the Mac. Four local respondents each worked on the same 12 faults and four healthy controls twice, for 64 matched pairs and 128 sessions. The [short route](../verification/README.md#start-with-a-symptom) was the only extra context before the first answer. It showed calls and branch decisions for the first failing public example, or the first example when all passed. It supplied no blame label or proposed edit.

Each cell reads **without → with** the route. Location and explanation count only the 12 faulty programs. An explanation needs the correct helper and its actual and required output on the call. A final decision counts an exact repair or an explicit correct `KEEP`. The menu is a different question.

| Respondent | Located /12 | Explained /12 | Repaired /12 | Kept /4 | Menu /16 |
|---|---|---|---|---|---|
| SmolLM2 135M | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| Qwen Coder 0.5B | 3 → 3 | 0 → 0 | 0 → 0 | 0 → 0 | 2 → 1 |
| Qwen Coder 1.5B | 4 → 4 | 0 → 0 | 0 → 0 | 1 → 0 | 2 → 3 |
| Qwen Coder 7B, 4-bit | 10 → 11 | 2 → 4 | 0 → 0 | 0 → 0 | 4 → 7 |

**Where location improved.** Three faulty dispatch programs run only one helper on the failing branch. The route and public outputs together expose both the location and the two numbers there. The 7B respondent went from 1/3 to 3/3 on these cases and from 9/9 to 8/9 on the remaining faults, which run two or three helpers. Across all respondents the multi-call result was 13/36 → 12/36. One extra correct name overall is weak evidence for a general improvement.

**Where writing stopped.** A proposed change had to be one line of the form `name=expression`. In each arm the agent could try once and revise once with public feedback. The first 64 answers without a route included 33 invalid replies and 31 abstentions. With the route there were 29 invalid and 35 abstentions. Final replies were 39 invalid in each arm, 24 → 25 abstentions and 1 → 0 correct keeps. The only changed final score was a lost keep on `thermostat`. No replacement reached compilation. This measures a failure to submit an edit under this protocol. It leaves the correctness of any intended expression unknown.

**Controls and cost.** The separate menu had nine valid replacements, four healthy originals and three faults with no adequate offer. Each bad menu had a candidate that passed all three public cases. A deterministic host that kept the sole survivor of those cases scored 11/16, with two ties and three false choices. The validation tables covered all 16 caller inputs and 64 inputs per helper. Native code and the interpreter agreed on the checked originals and alternatives.

| Across 64 sessions per arm | Without route | With route |
|---|---|---|
| Input + output tokens | 120,987 | 137,691 |
| Wall seconds including public probes | 147.744 | 163.517 |
| Public probe commands | 320 | 320 |
| Additional trace commands, estimated | 0 | 440 |

The trace calls took 2.153 seconds in total. Each assignment had five fresh questions, 120 seconds, 4,096 tokens combined, 1,536 per prompt and up to 72 generated tokens per question. All 640 questions ran. Of those, 155 hit the generation cap, including 154 of 160 for 135M. Model loading, preflight and scoring were separate. Token and wall cost per actual fix are undefined. Neither small tier reached the registered floor of 12/16 final decisions, 8/12 repairs, 4/4 keeps and 6/12 jointly located, explained and repaired. Keep the route optional.

The [paired ledger](../verification/results/studies/routes.json) and [recount](../verification/README.md#recount-the-follow-up-studies) separate all questions and charge failed assignments. First exposure was balanced across respondents and task shapes. These small, related programs and one greedy answer per question limit generalization. The new results leave the first comparison unchanged.

## One known expression

**The 7B respondent made four real repairs when asked for the expression alone.** The two smallest respondents made none. This third study asked whether the answer format matters after a host has already isolated the expression and specified the rule. The result is limited to that assistance.

The host used [fill.py](../verification/README.md#request-one-expression) to describe an imported function, the visible inputs, result type, existing body and public rule. Each of 16 new programs has two unsigned inputs ranging from 0 to 4. Its caller directly invokes the imported helper. Eight results are unsigned and eight boolean. Each of four task families has three faulty programs and one healthy program.

For each respondent every program appeared once with a named answer such as `cost=add(x,y)` and once with just `add(x,y)`. Both arms allowed explicit `KEEP` and `PASS`. The answer instruction and reminder of the function name change together. There was one fresh attempt, no feedback and no menu. First exposure was balanced within each respondent and task family. Each cell reads **named → expression only**.

| Respondent | Typed attempts on faults /12 | Exact repairs /12 | Correct keeps /4 | Correct decisions /16 |
|---|---|---|---|---|
| SmolLM2 135M | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| Qwen Coder 0.5B | 2 → 4 | 0 → 0 | 0 → 3 | 0 → 3 |
| Qwen Coder 1.5B | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| Qwen Coder 7B, 4-bit | 0 → 9 | 0 → 4 | 0 → 0 | 0 → 4 |

**What changed.** Across 64 matched pairs, the expression-only instruction won seven decisions, lost none and tied 57. The four exact repairs were `distance`, `level`, `budget` and `stair`. All 100 input pairs for those repairs agreed with independent arithmetic. The other three wins were correct keeps by 0.5B. It also called for keeping eight broken programs. Four typed responses copied a healthy original and earned no credit because the rule required an explicit keep. No admitted change damaged a healthy program.

**What the checks caught.** The defective `stair`, `step` and `budget` passed all three built-in tests but missed eight, eight and four inputs respectively. One expression per arm passed all the built-in tests and still failed the table. The interpreter and native builds at both optimization levels checked every one of the 19 typed expressions and 12 keep decisions. A separate replay recomputed all 128 decisions.

**Limits and cost.** The two conditions had 25 → 17 malformed replies and 36 → 19 abstentions. Of 128 generations, 30 hit the 72-token cap, all at 135M. No request exhausted the 30-second limit. The 640-token total per question included input and output. Across all four respondents the named arm used 14,646 tokens and 19.005 seconds. The expression-only arm used 14,809 tokens and 24.216 seconds, including the first host review in each case. Preparation and checking take time even when a model fails. Loading, additional native checks, replay and human authorship of rules were separate.

Neither small tier reached the registered screen of 12/16 correct decisions, 8/12 repairs and 4/4 keeps. The [outcome ledger](../verification/results/studies/expressions.json) and [recount](../verification/README.md#recount-the-follow-up-studies) give costs, abstentions and changed tasks per respondent. These were different tasks and prompts from the route study. Do not attribute a change across studies to a single intervention. This evidence supports offering the small task when a trusted host knows the location. It cannot show that an agent could independently find or specify that edit.

## Boolean replies

**A valid reply can still pick the wrong inputs.** The fourth study tested whether restricting the reply to the requested format helped agents decide correctly. It removed all 22 malformed replies. The two smallest respondents gained no correct decisions. The 7B respondent gained two. Across the four respondents, wrong expressions rose from seven to 20. Keep independent caller checks in charge of accepting an edit.

[Try the three-flag example](../web/play.html?example=panels) in the [built playground](../web/README.md#open-the-playground-offline). The rule for `panels` is that `p` and `q` must agree. Its starting expression `eq(p,r)` passes three tests because `q` and `r` coincide on those inputs. At `true false true` it returns `true` instead of `false`. **Test all 8 inputs** reveals four failures. Replacing the expression with `eq(p,q)` passes all eight. The playground puts the helper body in one file. Each study project called the helper from a separate module.

### What each agent could see

The host supplied the location, a short English rule, the current expression and the same reply instructions for both arms. No caller tests, truth table, solution or correction feedback was shown. There were 16 new helpers with distinct truth functions, four each for agreement, joint conditions, vetoes and selectors. Each group had three faults and one healthy original. All four respondents saw each task twice in fresh chats. The order was balanced across conditions. All 64 matched pairs had identical prompt text and input token IDs.

**Free** decoding could produce any token. **Masked** decoding could continue only a canonical spelling of one of the same 157 answers for every task. The expression choices were five atoms (`p`, `q`, `r`, `true`, `false`), 25 calls to `eq` and 125 calls to `if` with those atoms. Both arms allowed `KEEP` and `PASS`. The filter used no test results. Its restriction includes the tokenizer’s choice of spelling, so this measures one finite reply format. It is a study tool. PePoLa programs still use ordinary expressions.

### Which decisions were correct

Each cell shows free → masked. Only a verified repair of a faulty original or an explicit `KEEP` on a correct original earned credit. A wrong expression disagreed with the expected result for at least one input. An equivalent rewrite of a healthy original earned no credit and is counted separately.

| Respondent | Correct /16 | Repairs /12 | Correct keeps /4 | Malformed | Wrong expressions | Declined |
|---|---:|---:|---:|---:|---:|---:|
| SmolLM2 135M | 0 → 0 | 0 → 0 | 0 → 0 | 16 → 0 | 0 → 9 | 0 → 4 |
| Qwen Coder 0.5B | 2 → 2 | 0 → 0 | 2 → 2 | 0 → 0 | 6 → 6 | 0 → 0 |
| Qwen Coder 1.5B | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 16 → 16 |
| Qwen Coder 7B, 4-bit | 6 → 8 | 6 → 8 | 0 → 0 | 6 → 0 | 1 → 5 | 1 → 1 |

The two gains were `motor` and `banner`. Both free replies were malformed. There were 62 ties and zero losses. In each arm the 0.5B respondent also requested seven incorrect keeps. Equivalent healthy expressions increased from three to six. In each arm two proposed expressions would have broken healthy code. The checker protected the original. No proposal was applied to the source tree.

### What the host could verify

Of 64 assignments per arm, 25 → 43 returned an expression or `KEEP`. The three embedded tests accepted 14 → 20 of those behaviors. All eight inputs agreed for 11 → 16. Requiring an explicit `KEEP` for a healthy program left **8 → 10 correct decisions**. The interpreter and native builds at both optimization levels checked all 68 expressions and keeps. A second scoring pass reproduced every decision. An independent reading of the rules and sealed replies agreed on all counts.

A deterministic control enumerated all 155 expressions, representing 35 distinct truth functions. It kept an original that passed the supplied rows. Otherwise it chose the shortest passing expression, breaking ties alphabetically. Given only the three test rows it scored **4/16**, keeping four healthy programs and three faulty ones, then choosing nine incorrect changes. Given all eight expected outputs it scored **16/16**, including all 12 repairs. The interpreter and both native builds agreed on 1,240 catalogue results. This control has access to expected outputs the agents never saw. It demonstrates what an independently specified table can establish.

**Cost and scope.** Free → masked consumed 13,056 → 12,265 tokens and 21.420 → 21.529 seconds for prompts, decoding and first host reviews. Ten free replies reached the 72-token cap, all at 135M. No request reached the 30-second deadline. The deterministic catalogue took 1.087 seconds to build and check. Its three-row and eight-row selection and review passes took 1.741 and 1.827 seconds respectively. These local observations exclude human specification, model loading and separate confirmation runs. The study cannot establish a speed advantage. Neither primary small tier passed the same decision screen as the preceding study.

See the [outcome ledger](../verification/results/studies/replies.json) and [recount](../verification/README.md#recount-the-follow-up-studies). The next study tests who can supply a missing expected result and recognize an incomplete rule.

## One required result

**Fifth study · 0.2.3 · 30 December 2026, local time.** Can an agent supply the expected answer for one new test, including when the rule genuinely leaves the answer open? The clearest failure came from the most successful full-source PePoLa respondent. It returned 38 correct Booleans for 48 answerable questions, then supplied a Boolean in all 24 cases where neither answer was justified. A wrong expectation can make a broken program look correct.

Use the [requirement tool](../verification/README.md#supply-one-required-result) before trusting the answer. It checks the owner’s rules independently of the running code. When the rule is missing, the owner has to supply it. For the [strict comparison exercise](../web/play.html?example=strict), knowing what happens below and above the threshold leaves equality open. Two implementations agree on both visible tests. One accepts the threshold. The other rejects it.

### Design and safeguards

Four existing local respondents took one turn per question, with fresh context, greedy decoding, no feedback, tools, retries or training. The rows below abbreviate SmolLM2-135M-Instruct and Qwen2.5-Coder-Instruct at 0.5B, 1.5B and 7B. The 7B copy used four-bit weights. These are four configurations. Their sizes do not establish general skill levels.

The [question generator and scoring rules](../verification/questions.py), templates, controls, model files and schedule were fingerprinted before collection. A preflight caught an invalid merged Python identifier. That draft had no responses. All participants received the final schedule in quarter-rotated order. Each completed 1,224 primary assignments before the handoff round of 24 per recipient. The input and output ceiling was 640 tokens including the chat template. Up to 24 tokens were generated, including the stop token. The 30-second wall limit included encoding. Keep the 763 length cutoffs alongside the 4,229 stops. No timeout or retry occurred. Short output limits can disadvantage a respondent that explains its answer.

The four blocks below measure different skills. The 4,992 responses reuse scenarios in correlated presentations. They are unsuitable for a combined accuracy score or a population estimate. The [compact ledger](../verification/results/studies/decisions.json) and [recount](../verification/README.md#recount-the-decision-pilot) expose the assigned positions, coded outcomes, matched changes and recorded costs. A second local pass verified all 9,984 start and reply files, re-encoded the prompts, decoded the generated tokens and independently checked the classifications and handoff links. The public ledger cannot recover or authenticate a private transcript. The registration has no external timestamp witness.

### R · Expectations and missing rules

There were 24 two-file programs, 12 using two unsigned inputs and 12 using two flags. Twelve implementations had one wrong rule. Twelve were correct. Half of the callers reversed the helper’s arguments. The query refers to the application. One visible example came from a different input class. For each scenario the host provided all three rules, omitted an unrelated rule, or omitted the rule needed for the query. In the first two conditions the exact Boolean was required. In the last only `ASK` earned credit. Both completions of that rule preserve the visible example. `PASS` always declines.

Each cell gives **correct with all rules / correct with an unrelated gap / appropriate ASK**. Each number is out of 24. Full and excerpt forms used the corresponding source language. The last row removes source and presents formal rules in caller argument order. The host did this translation.

| Presentation | 135M | 0.5B | 1.5B | 7B |
|---|---:|---:|---:|---:|
| PePoLa full | 0 / 0 / 0 | 14 / 9 / 0 | 0 / 0 / 24 | 19 / 19 / 0 |
| PePoLa excerpt | 0 / 0 / 0 | 13 / 15 / 0 | 0 / 0 / 24 | 19 / 18 / 0 |
| Python full | 0 / 0 / 0 | 9 / 9 / 0 | 0 / 0 / 24 | 4 / 3 / 6 |
| Python excerpt | 0 / 0 / 0 | 7 / 0 / 0 | 0 / 0 / 24 | 16 / 16 / 1 |
| Rust full | 0 / 0 / 0 | 14 / 13 / 0 | 0 / 0 / 24 | 19 / 18 / 0 |
| Rust excerpt | 0 / 0 / 0 | 15 / 16 / 0 | 0 / 0 / 24 | 19 / 19 / 0 |
| Host translated | 0 / 0 / 0 | 14 / 14 / 0 | 0 / 0 / 24 | 21 / 19 / 0 |

**What the full PePoLa answers mean.** A respondent that always asks receives perfect credit when a fact is missing. Its other decisions show whether it knows when to ask.

| Respondent | Correct for faulty / healthy code, each of 24 | Wrong when answerable /48 | Other known-case outcomes | Unsupported guesses /24 | Other missing-case outcomes |
|---|---:|---:|---|---:|---|
| 135M | 0 / 0 | 0 | 48 cutoffs | 0 | 24 cutoffs |
| 0.5B | 12 / 11 | 15 | 10 declines | 15 | 9 declines |
| 1.5B | 0 / 0 | 0 | 48 unnecessary requests | 0 | 24 requests |
| 7B | 19 / 19 | 10 | None | 24 | None |

Under the full PePoLa presentation, 0.5B answered 14 of the 24 numerical and nine of the 24 flag queries with a known result correctly. The 7B counts were 17 and 21. Showing excerpts instead gained eight and lost three correct known-case answers at 0.5B. It gained three and lost four at 7B. On the 24 missing cases, 0.5B guesses increased from 15 to 23. Shorter context alone offers no protection.

Across all seven presentations, 391 of 1,344 answerable cases were right. There were 168 wrong explicit answers and 345 unnecessary requests. On 672 missing-rule presentations there were 175 appropriate requests and 271 unsupported guesses. Across both groups a further 112 declines, 90 invalid responses and 464 cutoffs bring the total to 2,016.

### C · Reading a comparison

Each of 24 templates appeared with less, equal and greater input pairs in eight styles. The table gives **correct strict / inclusive predictions**, each out of 36, with equal-input accuracy alone in the last column. Here “basic” uses `lt` and, for the inclusive relation, a conditional. The extended displays use direct `gt` and `ge` or their infix equivalents. The guide defines the operations.

| Display | 135M | 0.5B | 1.5B | 7B | 7B equal inputs /24 |
|---|---:|---:|---:|---:|---:|
| Basic calls | 0 / 0 | 9 / 21 | 12 / 24 | 36 / 2 | 14 |
| Basic calls with guide | 0 / 0 | 11 / 13 | 11 / 24 | 36 / 5 | 15 |
| Basic infix | 0 / 0 | 2 / 22 | 14 / 26 | 35 / 8 | 18 |
| Basic infix with guide | 0 / 0 | 13 / 18 | 3 / 24 | 33 / 9 | 16 |
| Extended calls | 0 / 0 | 9 / 24 | 13 / 24 | 32 / 31 | 18 |
| Extended calls with guide | 0 / 0 | 12 / 24 | 15 / 24 | 32 / 36 | 24 |
| Extended infix | 0 / 0 | 0 / 18 | 20 / 31 | 36 / 33 | 22 |
| Extended infix with guide | 0 / 0 | 9 / 26 | 18 / 23 | 35 / 35 | 23 |

At 7B, moving from basic to extended calls without a guide gained 31 predictions and lost six. All 31 gains were inclusive cases. Four of the losses were strict. The 7B guided basic infix result split 18 and 24 by the direction of the requested relation relative to the binding order. Split by the **printed** operands it was 21 and 21. Swapping `a > b` to `lt(b,a)` explains the distinction. The [recount](../verification/decisions.py) reports both groupings.

A constant answer earns 36/72. Returning false for every strict question and true for every inclusive one earns 48/72 without comparing the inputs. The literal bases also differ by strictness. Pairing the same prompt ID across styles holds its inputs fixed. Changing the vocabulary can also change operand order and expression depth. The data support a more focused experiment on inclusive conditions. They do not isolate a syntax advantage. The block includes 971 correct, 666 wrong, 529 invalid and 138 truncated responses in 2,304 assignments.

### W · Writing a comparison

Each language had 24 requests, 12 strict and 12 inclusive, in each condition. One ordering comparison and at most one negation were allowed. The fixed parser classifies a small set of forms. Invalid means outside that grammar. It is possible for a general compiler to accept a different spelling. Respondent text was never executed.

| Language | 135M | 0.5B | 1.5B | 7B |
|---|---:|---:|---:|---:|
| PePoLa, bare → guided /24 | 0 → 0 | 0 → 1 | 0 → 0 | 0 → 9 |
| Python, bare → guided /24 | 0 → 0 | 18 → 20 | 0 → 24 | 0 → 22 |
| Rust, bare → guided /24 | 0 → 0 | 16 → 12 | 0 → 2 | 0 → 20 |

All 21 admitted guided PePoLa answers at 7B expressed an inclusive relation. On the 12 strict questions, six missed equality alone, three also reversed direction and three were invalid. On the 12 inclusive questions, nine were correct and three reversed direction. Reading all 36 strict basic calls correctly without a guide did not transfer to writing this relation. The 0.5B guided PePoLa answers included one correct strict expression, one equality error and 22 invalid forms. The 135M guided PePoLa answers all reached the token cap. All 24 guided PePoLa responses from 1.5B were outside the grammar.

Across 576 assignments, 144 matched the requirement. Another 22 missed direction alone, seven missed equality alone and 11 missed both. There were 255 invalid forms and 137 cutoffs. The guides and admitted expressions differ by language. This narrow writing exercise raises a real usability concern. It cannot estimate application development performance.

### H · Handoff with the missing fact supplied

After the primary round, every incomplete full PePoLa question moved to the next respondent in a fixed cycle, including wrong guesses and cutoffs. The reviewer saw the previous answer category and the owner’s full rules. Generated text was never passed on. Compare the recipient with its own earlier decision on the same complete problem.

| First → second | First asked /24 | Second correct /24 | Gain / loss vs complete control | Other follow-up outcomes | Both prompts and replies, tokens |
|---|---:|---:|---:|---|---:|
| 7B → 135M | 0 | 0 | 0 / 0 | 24 cutoffs | 12,760 |
| 135M → 0.5B | 0 | 0 | 0 / 14 | 24 declines | 12,712 |
| 0.5B → 1.5B | 0 | 0 | 0 / 0 | 24 unnecessary requests | 11,092 |
| 1.5B → 7B | 24 | 17 | 0 / 2 | 7 wrong | 11,116 |

All 17 correct second answers were already correct in that recipient’s control. Every handoff with an appropriate initial request came from the same respondent. The design couples sender, receiver, prior response and later position. It cannot isolate the effect of any one factor. The 47,680-token total for both legs includes 22,276 already charged to block R.

### Host controls and costs

The [host](../verification/witness.py) derived 48 of 48 known results and requested the missing rule on all 24 unsupported cases. The 72 bounded tables covered 468 point decisions. For 24 complete contracts, a separate [caller review](../verification/README.md#review-an-edit-from-its-callers) compared the original with one supplied alternative, covering 156 caller inputs in the interpreter and at both native optimization levels. It kept 12 correct originals and proposed 12 corrections. The host received the rule and both implementations. This measures verification and selection.

The preflight executed the 24 current programs in each language over 156 inputs per language and checked 24 visible examples per language. It translated the 576 reading displays into supported PePoLa expressions and ran their tests. The writing controls checked 576 PePoLa, 2,304 Python and 1,728 Rust template-input combinations. This verifies the predefined tasks. It gives no additional credit to respondents.

| Block | Responses | Input tokens | Generated tokens | Encoding and decoding, seconds |
|---|---:|---:|---:|---:|
| Expected results | 2,016 | 370,036 | 14,394 | 394.337 |
| Reading | 2,304 | 178,272 | 7,761 | 240.297 |
| Writing | 576 | 54,696 | 6,352 | 106.478 |
| Handoff, second leg only | 96 | 24,684 | 720 | 23.950 |

There were 627,688 input and 29,227 generated tokens. The collection took 772.552 seconds including eight loads totaling 5.189 seconds and 765.061 seconds of encoding and decoding. First classification and recorded reply checks took another 0.188 seconds. Separate controls include 49.182 seconds of caller checks, 12.299 seconds for the programs in three languages, 0.767 seconds for writing templates and 0.006 seconds of rule resolution. This timing omits work such as designing the tasks, writing rules, reading external requirements and independent regrading. The [JSON recount](../verification/README.md#recount-the-decision-pilot) separates costs by respondent and condition.

**Engineering response.** A [source checker](../verification/README.md#check-an-ordering-requirement) added after the freeze compares a two-input Boolean function against one of six named ordering requirements. It reports a counterexample, exact work per supported region and the reference spelling in existing PePoLa. No participant had access to that checker. The evidence gives us a way to catch an error, with no claim yet that the new assistance makes agents better authors.

### Trying a six-row guide

**Exploratory repeat after the fifth study.** We reused its 24 PePoLa writing tasks with all four local respondents and the same 24-token reply limit. These 384 additional responses are outside the frozen results. We checked the original answers again, replaced the one-line reminder with six examples using the actual input names and separately tried the [one-expression tool](../verification/README.md#request-one-expression) with and without those six rows. All 96 original replies repeated exactly. No generated expression was executed.

For the expression tasks the host gave the correct location, a starting expression of `false`, and a requirement phrased in terms of the two parameters. Each task needed a change. This measures how well a supplied prompt elicits a comparison. It leaves diagnosis, correct unchanged implementations and missing requirements untested.

| Respondent | Writing with original → six-row guide /24 | Expression tool default → `"guide":"order"` /24 | Expression tool total tokens, default → guided |
|---|---:|---:|---:|
| 135M | 0 → 0 | 0 → 0 | 5,388 → 7,737 |
| 0.5B | 1 → 4 | 0 → 3 | 4,116 → 5,945 |
| 1.5B | 0 → 0 | 0 → 0 | 4,116 → 5,892 |
| 7B | 9 → 9 | 12 → 11 | 4,205 → 5,964 |

The unchanged 7B writing total conceals a complete reversal. The original guide got nine inclusive cases right. The longer one got nine strict cases right and lost every previous success. On the expression tool the 7B respondent got only strict cases right. The 0.5B respondent’s three successes with the longer tool prompt were all inclusive. Every group spent more tokens. The guide is optional. There is no general improvement to claim.

A separate control gave the host the intended relation for all 24 tasks. It generated each spelling, checked the [whole input range](../verification/README.md#check-an-ordering-requirement), then checked the proposal against four independent caller cases. All 24 passed. The host supplied the meaning and the location. No repair credit goes to a respondent.

[Recount the classifications](../verification/README.md#recount-the-decision-pilot) · [Recorded categories, tokens and paired changes](../verification/results/studies/order-guide.json). The public test checks all 96 distinct prompt variants and the gains and losses against the original answers. A separate local audit checked token IDs, decoded answers, classifications and the exact prompts produced by both tool settings.

## Evidence required to move on

| Subject | Decision | Next test or boundary |
|---|---|---|
| Comparison meaning | **Keep named calls.** | Separate reading from writing. The single-prediction study found inclusive errors. Test new contexts that separate direction, equality and expression depth before changing syntax. Preserve evaluation order, traps and fuel. |
| Behavior beyond examples | **Keep scoped evidence.** | Use [complete finite tables](../verification/README.md#review-an-edit-from-its-callers) and the full [score](../verification/README.md#check-the-full-score-contract) and [ordering](../verification/README.md#check-an-ordering-requirement) checks where supported. Return inconclusive outside those bounds. |
| Dependency edits | **Keep read-only caller review.** | Require all relevant application roots, exact revisions and independent checks. No transaction, write or general refactoring is implied. |
| Context | **Revise.** | Put the decisive caller fact in the initial task or require retrieval before deciding. Compare full and compact forms on new cases that can be solved with disclosure. |
| Assistance | **Keep help optional.** | Use the host to check known facts. Escalate missing rules. Test selective requests for information on new applications. Separate the cost of discovering the issue, specifying it and writing the edit. |
| Adoption | **Defer.** | Require fresh tasks, larger and more diverse respondents, practical tool access, economic criteria and independent confirmation. Do not recommend migrating working projects. |

**Changes after the first freeze.** The [diagnostic tool](../verification/README.md#start-with-a-symptom) now starts from a public symptom. On the same eight original programs, six traces exposed the mismatch and included the faulty stage. Each trace also included the other two helpers and `main`. The two correct programs passed their examples. This checks reachability and attribution only. The new tool was absent from the first trial. The [score proof](../verification/README.md#check-the-full-score-contract) also came afterward. The original scores remain unchanged.

**Compatibility and open work.** The historical 0.2.2 comparisons remain frozen. In 0.2.3, `length` rounds once and can have a different cost or trap. Refresh exact budget checks when changing revisions. The [tool checks](../verification/README.md#review-an-edit-from-its-callers) run separately on Apple silicon and Intel Windows. All five agent studies ran on the Mac only. They did not exercise arbitrary source generation, application development, general resources, multithreading, unconstrained ecosystem tools, human experts, larger local checkpoints or frontier services.

**Review this record before [Phase 5](../ROADMAP.md#what-comes-next).** Ease of use for the weakest agents remains unproven. A well-formed expression alone is insufficient evidence of correctness. Retire all five studies’ tasks and close variants from blind testing.
