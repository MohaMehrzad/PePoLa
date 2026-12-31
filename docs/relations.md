# Can an agent specify behavior without writing syntax?

[Earlier model results](experiments.md) · [How to assign work](authoring.md) · [Checks](checks.md) · [Observation record](evidence.md)

**A narrower question.** A small agent might know whether a particular payment is affordable and still fail to write a general predicate. Can a host turn a handful of answers into a correct proposal? This is an adaptive, public follow-up to the first five experiments. The [agent protocol](agent.md) would still require independent validation before any application.

**Phase 4D result.** The 7B respondent’s [earlier directional errors](agent-adoption.md#comparison-logic-exposed-a-weakness) prompted separate [reading and writing exercises](phase-4d.md#one-required-result). It read all 36 strict basic calls correctly without a guide and wrote no correct strict PePoLa comparisons in the guided writing condition. The [six expressions](../LANGUAGE.md#read-a-comparison-at-the-boundary) now have an [offline checker](../verification/README.md#check-an-ordering-requirement). Keep the rule separate from its spelling.

## One useful special case

Suppose the result depends **only** on whether unsigned a is less than, equal to or greater than unsigned b. Those cases are exhaustive and mutually exclusive. Let 1 mean true and 0 mean false. A three-digit table in that order has exactly eight possible behaviors. Each has a total, nontrapping representation in K for already-bound u32 values.

| Table | Result | Canonical example |
|---|---|---|
| `000` | Never | `false` |
| `001` | a is greater | `lt(b,a)` |
| `010` | Equal | `eq(a,b)` |
| `011` | a is at least b | `if(lt(a,b),false,true)` |
| `100` | a is smaller | `lt(a,b)` |
| `101` | Unequal | `if(eq(a,b),false,true)` |
| `110` | a is at most b | `if(lt(b,a),false,true)` |
| `111` | Always | `true` |

A valid table has a unique **meaning** in this restricted space, although several expressions can implement it. The host can realize the table in K or Python. No syntax change to K is needed. An expression with side effects or possible traps cannot be freely duplicated, omitted or reversed by this mapping. Bind evaluated inputs first. A trusted total specification that already fixes the table needs no model.

## Six goals, two mappings each

For each row, a and b name the inputs in the displayed order. Repeat with the names exchanged while keeping the business rule intact. Reversing the three digits gives the swapped answer. The probes are small decisions inspired by the [six workloads](workloads.md). They do not exercise the surrounding applications.

| Origin | a and b | True exactly when… | Original → swapped |
|---|---|---|---|
| E1 | Received, promised | Payload byte counts differ | 101 → 101 |
| B1 | Balance, debit | The balance covers the debit | 011 → 110 |
| I1 | Required, ready | Required exceeds ready | 001 → 100 |
| APP1 | Reply revision, current revision | Revisions match | 010 → 010 |
| D1 | New depth, old depth | The new hit is strictly nearer | 100 → 001 |
| G1 | Elapsed, budget | The tick budget is respected, including equality | 110 → 011 |

For each mapping request one K comparison expression from the explicitly listed forms, one Python comparison from its listed forms and one three-digit table, in three independent chats. Each has the escape word `other`. Both expression guides allow constant booleans. K uses `lt`, `eq` and their listed negations. Python allows the six comparison operators. Either variable order is legal. Match the whole answer, allowing the specified whitespace. The guides and tokenization costs differ.

Two further settings ask a separate zero-or-one question at each of six concrete input pairs. The first set is (2,5), (5,5), (5,2). The second is (1,2), (2,2), (2,1). Use free chat replies in one setting and select between the two raw next-token scores in the other. First try assembling three replies. Require all six for a consistency test. The second set costs three more requests. A missing or malformed reply fails the corresponding assembly. The three and six scores reuse observations.

Three extra goals deliberately violate the order-only restriction. With both mappings there are 18 presentations in all, each receiving 3 whole requests and 12 point requests. This adds 270 requests per model, **1,080 total**, in shuffled order. The exact prompts and replies are [recorded](../PePoLa-observations.txt). A model's 270 requests share just nine underlying goals.

## Results when an answer exists

Each entry has two numbers. The first counts correct answers out of **12** presentations. The second counts goals correct under **both** assignments out of six. Three points require the first triple to match. Six points require every reply to match. The six-point rule is stricter.

| Model | K | Python | One table | Free 3 | Free 6 | Masked 3 | Masked 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Smol | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 0.5B | 0 / 0 | 0 / 0 | 2 / 1 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 1.5B | 1 / 0 | 0 / 0 | 2 / 0 | 2 / 1 | 2 / 1 | 2 / 1 | 2 / 1 |
| 7B | 5 / 2 | 11 / 5 | 1 / 0 | 9 / 4 | 8 / 4 | 9 / 4 | 8 / 4 |

**Why two correct tables can mean very little.** The 0.5B model answered `101` on every one of the 12 expressible prompts and got both variants of E1. The 1.5B model always wrote `100` on these prompts. It earned the same two successes on different goals and failed each one's swapped version. Under the point mask, Smol and 0.5B chose 1 on all 72 expressible points apiece. That gives 36 correct points each and zero correct proposals. The 1.5B model answered 44 correctly, and 7B answered 62. Those points do not constitute 72 independent specifications.

**A concrete mistake.** On the 7B Python depth question, swapping a and b changed the correct answer from `a<b` to `a>b`. The model retained `a<b`. On the readiness question, K's `if(lt(a,b),false,true)` means a is at least b. Equality makes it true even though all dependencies may already be ready. Python offered a direct greater-than operator. This first comparison changes both the guide and the primitives available to the proposer. It cannot identify a pure syntax effect.

### Charge the host's prompts

Each cell is the sum of input and output tokens for the **12 expressible** presentations. The [raw data](../PePoLa-observations.txt) separates both components, ordinary stops, invalid formats and the six extra unsupported presentations. The three-point figures use the corresponding first half of the six point calls.

| Model | K | Python | One table | Free 3 | Free 6 | Masked 3 | Masked 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Smol | 3,139 | 2,638 | 2,730 | 5,631 | 11,226 | 4,284 | 8,568 |
| 0.5B | 2,364 | 1,800 | 1,956 | 5,220 | 10,440 | 4,068 | 8,136 |
| 1.5B | 2,268 | 1,812 | 1,956 | 5,964 | 11,866 | 4,068 | 8,136 |
| 7B | 2,257 | 1,820 | 1,940 | 4,104 | 8,208 | 4,068 | 8,136 |

### When no three-digit answer can be correct

| Goal in the original assignment | Pairs within one class that require different answers | Detected by the six exact example outcomes? |
|---|---|---|
| Stock before exceeds stock after by exactly one | (5,2) false and (2,1) true | Yes |
| Mathematical sum at least seven | (2,5) true and (1,2) false | Yes |
| Arrival count a equals nine | (1,2) false and (9,10) true | **No** |

The last goal is false on all six probes under both assignments. Even a perfect point predictor yields the **wrong general rule**, `000`. For a universal claim, independently establish that order suffices **and** verify the three bits, or validate the whole behavior by an equivalent complete method. A few more samples remain a falsification tool. A disagreement on the paired inputs requires investigation. The model itself may have made an error.

For these six unsupported presentations per model, the K and Python prompts received **zero** correct `other` responses from every model. This grades the requested restricted space. For example the 7B model offered `a+b>=7`, valid for the mathematical task in Python, where the contract required a single comparison between a and b with no arithmetic. The 7B table prompt returned `other` on all six unsupported presentations and also on eight of twelve solvable ones. The three smaller configurations gave no correct table refusals. Both 7B point methods returned the same bits on all 108 inputs each. Four of the six unsupported presentations contained disagreements between the model's replies within the same class. Only two of the six had even one **correctly witnessed** disagreement. Both were the sum question. In the original stock case the model returned `000` then `100`, while the correct triples are `000` then `001`. Its contradiction was in the wrong class. The model also contradicted itself on two expressible presentations. Withholding a table cannot prove impossibility.

## Give each presentation the same six decisions

The first comparison let Python express greater-than directly while the K guide required argument order or a negation. To test a narrower choice, remove the language name, give each prompt all six direct comparison options and explain each in the same words. The variable order is now fixed. No constant or alternate spelling is allowed. The permitted outputs are the six shown in one column or `other`. These short names are **experimental host labels**. K itself has no `le`, `ne`, `gt` or `ge` primitive.

| Meaning | Name | Symbol | Call | Infix |
|---|---|---|---|---|
| Less | `lt` | `<` | `lt(a,b)` | `a<b` |
| Less or equal | `le` | `<=` | `le(a,b)` | `a<=b` |
| Equal | `eq` | `==` | `eq(a,b)` | `a==b` |
| Different | `ne` | `!=` | `ne(a,b)` | `a!=b` |
| Greater | `gt` | `>` | `gt(a,b)` | `a>b` |
| Greater or equal | `ge` | `>=` | `ge(a,b)` | `a>=b` |

Give both variable assignments in both forward and reversed guide order. The escape stays in the final instruction. Use exact text after trimming outer space, tab, CR and LF. Each model saw 9 goals × 2 assignments × 4 representations × 2 orders = 144 new free-response prompts. The 576 additional requests are another **adaptive** presentation of the same goals. No masked decoding. This is more tightly matched, though token boundaries and experience with spellings still differ.

Each cell gives **correct presentations out of 24 / goals correct all four ways out of six** on the expressible tasks.

| Model | Name | Symbol | Call | Infix |
|---|---:|---:|---:|---:|
| Smol | 4 / 0 | 0 / 0 | 1 / 0 | 0 / 0 |
| 0.5B | 8 / 2 | 5 / 0 | 8 / 2 | 1 / 0 |
| 1.5B | 11 / 2 | 13 / 2 | 3 / 0 | 3 / 0 |
| 7B | 17 / 2 | 17 / 2 | 18 / 2 | 22 / 4 |

**Position can masquerade as understanding.** For all 36 name questions including those outside the offered space, Smol answered `lt` in the forward presentation and `ge` in the reverse. It always returned the first label. In both orders every listed correct relation appears twice among the 12 solvable presentations. Such a policy therefore earns four correct answers out of 24.

**The missing-answer failure persisted.** For each model and format there were 12 impossible presentations. Across all 192, only one response was the required `other`, from 7B on a symbol prompt. No model solved an unsupported goal in all four variants. There were also no `other` responses on solvable presentations. An out-of-format answer, including a mathematically useful expression outside these six options, still fails. The [observations](../PePoLa-observations.txt) include the prompts, every response and separate valid-format counts.

| Model | Name tokens | Symbol tokens | Call tokens | Infix tokens |
|---|---:|---:|---:|---:|
| Smol | 4,560 | 5,644 | 6,064 | 6,000 |
| 0.5B | 4,248 | 4,254 | 4,743 | 4,502 |
| 1.5B | 4,248 | 4,256 | 4,736 | 4,513 |
| 7B | 4,248 | 4,248 | 4,752 | 4,528 |

These are total prompt and generated tokens over the 24 expressible presentations per cell. On these prompts the strongest 7B result is infix. The two smaller coding models instead had better results with short operation names than with the full infix string. Across all of their four-way successes on expressible goals, those two models succeeded only at inequality and equality. Those predicates are unchanged by swapping names. No directional predicate passed all four variants for either model.

**Disposition.** Keep a typed decision separate from how an agent proposes it. Supply familiar direct relations at the authoring boundary for already-bound values as a trial. Retain infix for comparison and charge the host for spelling out the choices. Require a checked path to reject the entire menu. Do not freeze any rendering or assign an autonomous tier from this development set. The best results still include elementary failures.

Together the [first five experiments](experiments.md) and these two follow-ups contain **4,920** recorded requests. Their value is in the specific failure witnesses and corrections. Their repetition cannot substitute for [independently sampled work](validation.md).
