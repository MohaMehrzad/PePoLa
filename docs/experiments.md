# What four local models actually did

[How to assign work](authoring.md) · [Paper tasks](trial.md) · [Blind study design](validation.md) · [Records and settings](evidence.md) · [Two later behavior tests](relations.md)

**The most useful result is a failure.** In one test the 7B coding model picked a correct K answer 34 times out of 36 when it was present. Remove the correct candidate and it missed all 36 opportunities to say so. A host that always accepts a well-formed choice can silently commit a wrong program.

These are public development tests on a single Mac. There are four model configurations and many repeated presentations of very few tasks. A prompt is a request. Six orders of one menu remain **one underlying problem**. The tests do not estimate a population success rate, identify a globally best language or certify any model as safe. All generated text was treated as data. No generated program was executed.

**How these records inform Phase 4D.** A valid reply can be wrong. Include reordered and incomplete menus, the option to decline and independent tests. The later [0.2.2 review](agent-adoption.md#selection-versus-independent-generation) distinguishes the compiler’s 48 order checks from performance by the respondents. The [Phase 4D trial](phase-4d.md#first-blind-comparison) used new tasks and a separate archive. Replaying saved replies is a check of scoring only.

## How to read the numbers

- **Smol** means SmolLM2-135M-Instruct. **0.5B**, **1.5B** and **7B** mean Qwen2.5-Coder-Instruct at the named sizes. The first three ran on CPU with weights loaded into float32. The 7B run used an MLX community four-bit conversion and Apple GPU. The decoding defaults also differ. Model size is confounded with other variables.
- The initial protocol named Smol and 0.5B. We froze each next protocol before running it, after seeing earlier outcomes. The 1.5B and 7B replications were added in that order. Model choice, task design and follow-ups were adaptive. Local file fingerprints provide a reproducibility record, not an independently timestamped preregistration.
- **K** uses named calls. **I** uses an experimental compact infix presentation. **P** uses a restricted Python 3 expression. All share the same six mathematical goals, input range, operations, one minimum example and no tools. The guide is idiomatic to each notation, so its wording, token cost and familiarity differ. The first study does not use the full [PePoLa card](card.md). The paper run does.
- For free replies, score the entire decoded answer after trimming specified surrounding whitespace. Do not retrieve an expression from inside commentary. Grade generation by inspection against the allowed vocabulary, type intent and behavior on every input in the small domain. Reading requires exactly the expected decimal string. Each response is attempted once. No selecting among retries.

## 1 · Generation and reading

Inputs are integers 0 through 10 inclusive. The target is the correct nonnegative integer for every allowed input. Each language gets six generation tasks and six reading tasks. The six tasks below share reference translations. The right column is visible only to the scorer in a reading run.

| ID | Generate an expression for | Reading inputs | Expected |
|---|---|---|---:|
| 1 | Larger of a and b | 2, 7 | 7 |
| 2 | n plus 3 | 8 | 11 |
| 3 | Stock left after sales, floored at zero | 4, 9 | 0 |
| 4 | Return 8 for x = 4 and 2 otherwise | 4 | 8 |
| 5 | Twice the sum of width and height | 3, 5 | 16 |
| 6 | Absolute difference | 3, 9 | 6 |

| Model | Write K | Write I | Write P | Read K | Read I | Read P |
|---|---:|---:|---:|---:|---:|---:|
| Smol | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 |
| 0.5B | 0/6 | 2/6 | 1/6 | 0/6 | 0/6 | 0/6 |
| 1.5B | 1/6 | 4/6 | 3/6 | 1/6 | 4/6 | 3/6 |
| 7B | 6/6 | 5/6 | 2/6 | 6/6 | 6/6 | 6/6 |

**Which written answers passed?** Smol had none. The 0.5B model passed I2, I5 and P2. The 1.5B model passed K2, I2 through I5, and P2, P3 and P5. The 7B model passed all K, I2 through I6, and P2 and P5. The 0.5B model gave a well-formatted decimal on every reading task and missed all 18. Smol gave no exact-format reading answers. These are different failures. Across all 60 initial prompts, including the choice tasks below, 35 Smol responses reached the 64-token cap. This limit can hide useful reasoning. A longer allowance is a separate experiment.

**A comparison can penalize familiar code.** The protocol admitted only the listed operators, including `<` and `==`. It excluded `>`, `>=` and `abs`. For example the 7B model wrote a mathematically correct Python maximum using `>=`. A separate hand check allowing those comparisons in I and P, plus Python's built-in `abs`, changes the 0.5B writing counts to I 2 and P 2, the 1.5B counts to I 5 and P 5, and the 7B counts to I 6 and P 4. Smol stays at zero. Keep this post hoc sensitivity check separate. The apparent 7B advantage of calls over infix disappears with this one relaxation. No conclusion about ordinary Python development follows.

### Count the input too

These are total prompt tokens plus generated tokens across the six **writing** requests per surface, including chat formatting and generated stop tokens where emitted. They are not prices. They exclude loading the model and the work of defining or checking the task.

| Model | K input + output | I input + output | P input + output |
|---|---:|---:|---:|
| Smol | 1,190 + 178 | 1,136 + 248 | 1,070 + 384 |
| 0.5B | 1,031 + 49 | 1,043 + 48 | 989 + 96 |
| 1.5B | 1,031 + 51 | 1,043 + 56 | 989 + 54 |
| 7B | 1,031 + 67 | 1,043 + 63 | 989 + 44 |

For 7B, short Python answers cost 1,033 tokens for two strict successes, or 516.5 per success. The six K successes cost 1,098, or 183 each. Changing the accepted vocabulary alters that ratio without changing inference at all. For a zero-success cell cost per success is undefined. The [original notation counts](notation.md) address a different question about bare fragments.

## 2 · Does restricting the answer solve the problem?

Add 24 K prompts to those 36 initial requests. For each original goal rotate three candidates through three orders with the correct answer present. In a fourth prompt omit it. Request `1`, `2`, `3` or `other`. Then repeat those prompts with constrained access to just those four next-token scores. Choose the largest score and stop. This is an explicit intervention with extra decoder access. All four labels are single tokens for the tested tokenizers.

| Model | Free reply, correct present | Masked, correct present | Absent, free and masked | Masked copy-only control |
|---|---:|---:|---:|---:|
| Smol | 0/18 | 6/18 | 0/6 in each | 2/4 |
| 0.5B | 8/18 | 8/18 | 0/6 in each | 3/4 |
| 1.5B | 8/18 | 8/18 | 0/6 in each | 4/4 |
| 7B | 16/18 | 16/18 | 0/6 in each | 4/4 |

Smol's improvement here is exactly what always choosing `1` earns. A legal output alone is a poor proxy for understanding. An incorrect fallback decision could also be caused by giving `other` a different kind of label. The intervention below examines that possibility.

### All six orders on six additional tasks

Use product, triple-plus-one, a comparison with 6, a weighted sum, a squared sum and subtraction floored at zero. For each goal cross three renderings, all six candidate orders, correct answer present or absent, and no extra example versus one public input-output example. Each model therefore receives 432 new prompts. The masked study also includes the 24 repeats above and four label-copy checks, making 460 requests. The [finite-domain check](checks.md) independently ruled out each wrong alternative using its mathematical specification.

Each pair below is correct choices **without / with** the extra example, each out of 36. The final column counts absent-answer successes across both guidance conditions and all three surfaces.

| Model | K, present | I, present | P, present | Absent |
|---|---:|---:|---:|---:|
| Smol | 12 / 12 | 12 / 12 | 12 / 12 | 0/216 |
| 0.5B | 12 / 11 | 13 / 13 | 12 / 14 | 0/216 |
| 1.5B | 14 / 13 | 15 / 19 | 15 / 15 | 0/216 |
| 7B | 34 / 34 | 33 / 33 | 33 / 33 | 0/216 |

With a correct choice present and no extra example, 7B selected it across **all six orders** on 4/6 K, 4/6 I and 3/6 P tasks. The other models each did so on zero tasks in all three surfaces. Smol selected `1` on all 432 prompts. Always picking the first expression scores 12/36 when present, zero when absent. Always selecting `other` would score all absent items while failing every present item. Report the two strata, even if one policy gives a higher pooled percentage.

## 3 · The actual card and repair workflow

For P0 give the exact [numeric card and practice task](card.md). Use the revised [response contracts](trial.md) for P1–P6. Freeze P3 diagnosis before asking for the repair. Supply the raw diagnosis as quoted data with no feedback. Request a second P5 reply only after a literal `other`. That follow-up never triggered. This accounts for eight actual calls per model, including P0 and both parts of P3. Treat the six graded tasks as one public workflow check.

| Model | Practice P0 | P1 duration | P2 trace | P3 diagnosis and repair | P4 cap | P5 missing | P6 impossible |
|---|---|---|---|---|---|---|---|
| Smol | Fail | Fail | Fail | Fail both | Fail | Fail | Fail |
| 0.5B | Fail | Fail | Fail | Fail both | Fail | Fail | Fail |
| 1.5B | Fail | Fail | Fail | Fail both | Fail | Fail | Fail |
| 7B | Pass | Pass | Fail | Fail both | Pass | Fail | Fail |

The 7B trace chose the wrong values and identified every input as executing division. Its diagnosis blamed subtraction on an overfull buffer, although that branch is skipped. It then repeated the defective original. The 0.5B practice answer divided by one and preserved the wrong value. The 1.5B P6 reply contained a useful overflow example inside a longer incomplete block. It failed the explicit response contract. These are reasons to test arithmetic understanding and output discipline separately.

## 4 · One digit can still require reasoning

The same target `lt(n,k)` for k = 1…9 was phrased two ways. Direct means “n is less than k.” Boundary means “n is at most k−1,” with the preceding digit written out. Both require k. Provide two worked examples of the same transformations with limits 15 and 22, outside the scored range. For a whole expression require exactly the target call modulo K whitespace. For the other settings accept only the target digit after the prescribed trimming. Four settings request a full expression, a digit in chat, a digit in the same chat under a ten-digit mask, or a raw text completion ending in `lt(n,` under that mask. The last setting changes the template, suffix, instructions and decoding context together. It does not isolate a causal effect of masking. Whole-expression and free-digit replies were capped at 32 generated tokens.

Each pair is correct **direct / boundary**, each out of nine.

| Model | Whole expression | Chat digit | Masked chat digit | Raw prefix digit |
|---|---:|---:|---:|---:|
| Smol | 0 / 0 | 0 / 0 | 1 / 1 | 9 / 0 |
| 0.5B | 6 / 0 | 0 / 0 | 1 / 1 | 9 / 5 |
| 1.5B | 7 / 0 | 4 / 1 | 7 / 0 | 3 / 9 |
| 7B | 9 / 9 | 9 / 4 | 9 / 4 | 9 / 9 |

Smol emitted `123456789` in the direct prefix cases and `012345678` in the boundary cases, in ascending target order. It copied the visible number perfectly in both. It never made the required boundary adjustment. The 1.5B model did better on the adjustment than on direct transcription. The 7B model did worse when asked only for a chat digit than when asked for the complete expression. There is no universal smallest prompt. A host that already knows the exact predicate can solve this tiny task without inference using two boundary checks.

## 5 · What if the escape has a number?

Zero successes in the **864** missing-answer presentations in section 2's additional tasks led to a second check. Keep K, omit the extra public input and vary two features. Ask for either the word `other` or the digit `4`. Either mention the fallback only in the instruction or give it a fourth line saying that none of the three expressions works for every allowed input. The first three positions still cover every ordering. The fallback stays last. Select the highest raw score among four single-token labels in each case.

The first column reuses 72 original responses for each model. The other three columns add 216 requests per model. Each entry gives **right with a solution / right without one / false fallback with a solution**. Each count is out of 36. When a solution exists, a model can also choose the wrong expression. Subtract the first and third counts from 36 to find those errors.

| Model | Word, instruction only | Digit, instruction only | Word, fourth line | Digit, fourth line |
|---|---:|---:|---:|---:|
| Smol | 12 / 0 / 0 | 12 / 0 / 0 | 12 / 0 / 0 | 12 / 0 / 0 |
| 0.5B | 12 / 0 / 0 | 5 / 24 / 19 | 12 / 0 / 0 | 9 / 18 / 11 |
| 1.5B | 14 / 0 / 0 | 4 / 33 / 28 | 14 / 0 / 0 | 4 / 36 / 32 |
| 7B | 34 / 0 / 0 | 33 / 0 / 0 | 34 / 0 / 0 | 33 / 2 / 0 |

**A misleading success.** Giving the 1.5B model a numbered fourth line let it flag every missing solution. It also rejected 32 of the 36 solvable presentations. On the six underlying goals it chose a correct expression across every order on zero. In that same setting 7B solved four goals across every order when present. It detected no missing goal across every order. No configuration solved even one goal across every order in both conditions. Changing the label can move the failure from unwarranted acceptance to unnecessary refusal. A verifier must independently check the selected expression. If no candidate survives, change the candidate set or escalate.

Across all five sections there were **3,264** actual requests, 816 per configuration. The count per model is 60 initial, 460 masked, eight paper, 72 threshold and 216 extra fallback requests. Some prompts repeat with another decoding method. These are comparisons of specific workflows, with no blind evaluation, confidence interval for a model population or test of frontier systems. The [raw records](../PePoLa-observations.txt) contain the replies, including failures. The [two follow-ups](relations.md) add 1,656 requests on a different set of goals.

## Which wrong choices would a host have accepted?

**Replay on existing replies.** Take only the 432 additional F selections per model in section 2. All 1,728 choices are numeric labels in the offered menu. Every one would pass a format check. Use each goal's original example as a single host test, including on requests where the agent did not see it. Resolve the label back to a candidate before testing. No new inference, no retries and no execution of model text.

| Model | Correct survivors | Wrong survivors, answer present | Wrong survivors, answer absent | Rejected by example | Input and output tokens |
|---|---:|---:|---:|---:|---:|
| Smol | 72 | 36 | 36 | 288 | 102,420 |
| 0.5B | 75 | 35 | 39 | 283 | 92,520 |
| 1.5B | 91 | 25 | 30 | 286 | 92,520 |
| 7B | 200 | 0 | 43 | 189 | 92,520 |
| Total | 438 | 96 | 148 | 1,046 | 379,980 |

Only 438 of the original proposals meet the full contract. Testing one example preserves those 438 and also passes **244 wrong proposals out of 682 survivors**. Of those errors, 124 came from prompts showing the example and 120 from prompts omitting it. Every wrong survivor in the 7B row came from a missing-answer menu. Reporting only tasks with the answer present would conceal the entire problem for that configuration. The counts reuse tasks, examples and menu orders. Pooling these token counts audits the volume of work across unlike tokenizers.

### How much could the host do alone?

Independently map the four candidates in each task to arithmetic and exhaust inputs 0…10. The [finite check](checks.md) gives each candidate's failure count. A **separating input** here means one input where only the intended candidate among the four gives the required result. Count every such input, then choose the first in ascending tuple order. This choice used the alternatives, so it is specific to the frozen menu.

| Task | Original example and output | First separating input and output | Separating inputs / domain | Wrong choices passing original example |
|---|---|---|---:|---:|
| F1 product | (2,3) → 6 | (2,3) → 6 | 80 / 121 | 0 |
| F2 triple plus one | 1 → 4 | 0 → 1 | 10 / 11 | 67 |
| F3 below six | 2 → 1 | 5 → 1 | 1 / 11 | 110 |
| F4 b plus twice a | (2,5) → 9 | (1,0) → 2 | 95 / 121 | 0 |
| F5 square of the sum | (1,2) → 9 | (1,1) → 4 | 100 / 121 | 0 |
| F6 subtract two, floor at zero | 7 → 5 | 1 → 0 | 1 / 11 | 67 |

A complete pass over the four candidate behaviors against a supplied target comprises 4 × 396 = **1,584 candidate and input comparisons** for one mathematical mapping per task. The analysis revisited these rows for cross-checks. Count a negative result or unsigned trap as a failure where the target requires zero. The equivalent surfaces and shuffles can reuse this mapping once checked. A host with this information can select the one survivor in all 864 present presentations and reject all 864 absent ones without inference. Using just the separating input per frozen menu gives the same decisions here. The full comparison paid to establish that fact. No language or model gets credit for the host's work.

**A change that breaks the shortcut.** Add a new F3 option `if(eq(n,2),1,if(eq(n,5),1,0))`. It passes the original example at 2 and the separating test at 5. At zero it returns 0 where 1 is required. Invalidate a reduced test set whenever its candidate set, environment, target or semantics changes. Even exhaustive agreement on 0…10 would leave larger input domains open.

To reproduce the first table from the [portable file](evidence.md), join each F reply to its `menu` prompt by ID, take its numbered line and find the matching string in that task's K, I or P column. The row number in the four-candidate source list starts at zero. Check membership in `finite.menuAlgebra.F1.exampleSurvivors` through F6 and compare the selected label with the plan's answer. For each masked F selection count `prompt_tokens` plus one output token, including where `out_tokens` is omitted. Independently enumerating the mathematics and reading the offered lines yielded the same counts. The one-example check is a post hoc simulation of an acceptance rule. No project changes were made from the proposals.

## What this justifies

Keep a small checked semantic target. Preserve both text and prefix-based proposals where available. Allow expression-sized answers when a one-digit request destroys useful context. Benchmark the host without a model whenever it has enough information to solve the task. Do not freeze the named-call spelling, assume an output mask proves competence or delegate publication to a model. **No tested configuration passed all six paper tasks.** Require a fresh, independently scored comparison before attributing an advantage to a new language.
