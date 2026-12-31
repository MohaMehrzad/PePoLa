# How an agent should work in PePoLa

[Measured behavior](experiments.md) · [Completion card](card.md) · [Edit protocol](agent.md) · [K rules](kernel.md)

**Start with a decision the agent can make.** An author can edit [ordinary 0.2.3 source](../LANGUAGE.md) or ask the compiler about one expression. The host supplies the task, protects the independent checks and controls whether anything is saved. [Phase 4D](phase-4d.md#one-language-at-five-levels-of-help) describes five levels of help. Only bounded assignments have been tested. They do not change the language.

**For a small context**, send the requirement, the exact slot and current expression, the expected type and mode, usable inputs, ownership restrictions, one relevant caller obligation and one boundary case. Add a way to ask for a missing fact. Specify whether the reply should be a choice, an expression, a diagnosis or an explicit decline. Keep the validation root and exact revision in the host.

**For an issue with no known location**, begin with the symptom and the behavior to preserve. The [diagnostic tool](../verification/README.md#start-with-a-symptom) takes a public caller example and shows which functions ran. A visit is evidence of reachability. It does not identify a cause. Count this as location assistance, distinguish it from independent diagnosis and record who picked the final slot. Request the caller’s source before proposing a fix if its behavior matters. Retest from each application root, including a case the original examples missed.

## Pick the unit of work by evidence

| What the host already knows | Smallest useful next step | What the host must still verify |
|---|---|---|
| An exact predicate and a finite set of candidates | Compute the surviving set without a model. | Check the specification independently. A single survivor is automatic work. With zero, revisit the candidate set or specification. For several, check whether they have equivalent observable behavior before asking for more intent. |
| A typed slot, a complete local goal and support for raw prefix completion | Offer a partial expression and request the missing piece. | Rebuild the full tree, check the allowed slot and test behavior. Record the supplied prefix and suffix. |
| A complete result type and no known location | Ask for an entire expression, or a separate fault localization before repair. | Account for context, missing names and every hint. Preserve valid behavior outside the edit. |
| A repository task spanning functions | Assign dependency discovery, contracts, proposed changes, independent checks and integration as separate responsibilities. | Require joint validation against one base. The planner cannot change the test policy or give itself privileges. |
| Conflicting intent, unavailable context, absent authority or uncertain external state | Return an explicit unresolved outcome with the smallest missing fact. | Preserve accepted state and a replayable explanation. A larger model cannot silently supply missing permission or evidence. |

**A measured limit.** Replaying 1,728 [recorded selections](experiments.md) with a one-example check would leave 244 wrong choices in the accepted set. For those same six closed tasks, checking the full candidate set suffices to make every decision without a model. Ask for a proposal only when the agent can add something the host lacks.

Avoid assigning a tier by parameter count alone. Test literal transcription, boundary reasoning, prediction, fault localization and repair independently. A deployment manifest should name the measured configuration, task family, available context, access mode, allowed effects, abstention path and expiry of the evidence. Recheck on a model, template, tokenizer, library or decoder change. Unknown capability defaults to proposal-only access in a shared editor. This restriction concerns publication rights. It places no limit on the language or on writing complete source files.

**What to offer first.** The [matched comparison study](relations.md) gives a caution for the next prototype. It favors testing a compact infix answer for the 7B configuration and short operator labels for some smaller configurations. Neither approach met a general reliability standard. Labels can map to different canonical trees only under a checked adapter. For a comparison between two already-bound values, all six relations have a direct table mapping. Require an individual test of switching operand order, handling equality and identifying an unrepresentable goal. Never apply these substitutions to unevaluated expressions without preserving order, trap identity and any applicable budget.

## A small case that changes the decision

Suppose a public function must return true exactly for unsigned n **at most five**. The current expression is `lt(n,5)`. The granularity of the task can change without changing what the program means.

| Host action | Model contribution | Evidence |
|---|---|---|
| Supply only the goal, `n:u32` and result `bool` | `lt(n,6)` | A complete proposed expression. The model chose the operation and the boundary. |
| Supply `lt(n,?)` and freeze path `[1]` to the right operand | `6` | A proposed literal. The host already selected the comparison and edit site. |
| Provide prefix `lt(n,`, own the closing parenthesis and constrain the next token to one decimal digit | One selected digit | A different interface. Some chat-only agents cannot do this. Tokenizer support must be checked. |
| Evaluate every permitted digit against n = 5 and n = 6 | None | A deterministic host solution. No model credit. |

For the last row, n = 5 requires the digit to exceed 5. At n = 6 it cannot exceed 6. Only 6 remains. The proof uses the known structure `lt(n,d)`. The two examples do **not** establish correctness of arbitrary expressions. For instance, `eq(n,5)` also passes both examples and fails at zero. If d may need to be 10, a one-digit mask removes the answer. At the maximum u32 a “less than the next value” strategy is impossible in that type. The entire predicate can still be `true`, so the host must be able to reopen the parent slot.

### A real incorrect answer

The 0.5B coding model returned the following for the [predecessor practice task](card.md).

```text
if(eq(n,0),none,some(div(n,1)))
```

It is well-shaped. It protects zero and produces an option. At n = 1 it returns some(1) instead of some(0). The error is the operation. Changing one digit at the comparison cannot fix it. In the proposed tree, path `[2,0]` covers `div(n,1)`. Give that subtree a checked u32 obligation and supply the enclosing context, including the fact that only positive n reaches it. Replace the complete subtree with `sub(n,1)`. At n = 0 the guard still returns none. For any positive n the mathematical predecessor is representable. This is an **author-derived repair**. The trial did not show that the model could discover it.

## A rival presentation for the next experiment

Keep a single typed semantic tree while testing a different input notation. The rival below is a proposed **experimental subset** for matched tasks, distinct from accepted K source. Do not infer support for every K control form from a trial of arithmetic.

| Surface form | Tree or rule |
|---|---|
| Unsigned decimal, bound variable, true, false | Same atoms as K. |
| Parenthesized expression | Grouping only. Drop grouping after parsing and preserve source mapping. |
| `a*b`, `a/b`, `a%b` | `mul`, `div`, `rem` with left association. |
| `a+b`, `a-b` | `add`, `sub` with left association, below multiplicative precedence. |
| `a<b`, `a==b` | `lt`, `eq`, below addition. No chained comparisons. |
| `if c {t} else {f}` | The same typed, selective `if` node. Mandatory alternative and braces. |
| `none`, `some(e)`, `ok(e)`, `err(e)` | Same checked constructors when listed on the task card. |

Use the same ASCII tokens and literal restrictions where applicable. Lex `==` as one operator. Conditional expressions are allowed as complete expressions and in branches. Require parentheses around a conditional used as an arithmetic operand or condition. Do not reorder operands to introduce a new spelling during a measured run. In particular, `a>b` is outside this pilot vocabulary even though a pure numerical comparison may be expressible by reversing arguments. With checked subexpressions, reversal can change the first trap. The [experiment report](experiments.md) also counts how the conclusion changes when familiar operations are permitted.

**Fairness check.** Match signatures, data representation, answer forms, examples and host capabilities on all arms. Use the same independent oracle. Keep an existing-language control with its natural library in a separate arm. Distinguish a correct idea expressed outside the permitted vocabulary from a wrong algorithm. Never repair the answer silently.

## Composing a project

**Proposed coordination.** For changes across modules, the host assigns stable identities to declarations, dependencies, effect grants and validation contracts. Give the planning agent a graph of outputs with evidence for each dependency. Include the base, goal, permitted changes, behavior to preserve, local facts and one public counterexample. Add cleanup or cancellation obligations only for profiles that support them. Keep hidden checks outside agent-visible storage.

A backend transfer illustrates the handoff. A numeric agent can propose the insufficient-funds predicate. The coordinator owns authorization and the partition choice. A trusted transaction checks balances, request identity and payload together. An independent observer checks replay after restart. Success on the predicate alone grants no access to the store. The same separation applies to a game worker updating one entity while an outer coordinator owns the frame barrier and device leases.

When an edit fails, preserve its earliest relevant observation and the last accepted revision. Offer a smaller obligation only if it remains complete. If a larger slot or an escalation to another model is needed, create a new attributed work item. Count discovery, retries and help in the total cost. The end product is judged by its complete external behavior.
