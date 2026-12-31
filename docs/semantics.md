# What a K implementation must preserve

[Core rules](kernel.md) · [Edit contract](agent.md) · [Checks already run](checks.md) · [Target strategy](targets.md)

**Paper argument.** The central implementation question is whether two teams could independently derive the same observable answer. This chapter specifies a comparison at the level of typed mathematical values. It gives an argument by cases and a compact validation corpus. It has no dependency on a particular programming language, compiler library or model. No proof assistant or PePoLa implementation has verified this argument.

**Use in Phase 4D.** Treat these cases as a public check on a candidate representation. Test operations on the equality boundary and evaluate both operands exactly once in source order. The [trial](phase-4d.md#comparison-meaning) must expose a change of trap site or fuel even if ordinary results agree. [0.2.3 observations](../verification/README.md#values-failures-and-memory) are empirical checks on the implementation. They leave this general argument open.

## What two implementations compare

Fix an accepted module, its entry declaration, a well-typed vector of immutable inputs and an optional reference work budget. A run begins **inside** the entry body. Each logical expression has a source identity made from the module revision, declaration name and [normalized argument path](agent.md). A particular evaluation also has an occurrence, determined by its calling sites and enclosing fold iteration numbers. Count iterations from zero. The same logical source can fail on its second visit.

| Outcome | Required comparison in the reference experiment |
|---|---|
| Value | Exact type and value. Compare arrays by length and contents, variants by case and active payload recursively. Ignore padding and addresses. |
| Trap | First reached trap kind and source identity. In trace mode also compare the dynamic occurrence, including the fold iteration. No ordinary return. |
| Reference work exhausted | First source identity that could not be entered, its occurrence in trace mode and units spent. Independent of native clock or instruction count. |
| Static rejection | No run. Report the failure stage and affected source when available. Separate invalid syntax, invalid meaning and unsupported budgets. |
| Environment failure | Contain and record the failed run. A host out of memory, invalid external encoding or watchdog reset cannot be counted as any of the three semantic outcomes. |

A trace can identify occurrences by an event sequence with explicit call and iteration boundaries. A production target can report less detail under a declared observability profile. Mark such a target unverified for any required field it cannot expose. Host input validation precedes the run, including external lengths and tag validity. A failed harness never becomes a valid counterexample to a pure expression.

## From bytes to one tree

The grammar in [K](kernel.md) describes token classes. Literal keywords win on an exact match. A longer legal word such as `fn1` stays one name. Digits inside a word stay in that word. Each token is maximal and consumes at least one byte. The raw-size limit is checked during intake, before expensive normalization.

- At a declaration boundary demand `fn` and its name. Each parameter and type constructor determines the required delimiters. A scalar type is complete immediately. A composite type has a fixed arity.
- A decimal in expression position is complete after that token. For a word, look ahead one token. An opening parenthesis starts the only possible argument list. Otherwise the word is an atom. A comma or closing parenthesis must end a contained argument. Adjacent declarations have a new `fn` token. Whitespace never separates a callee from its argument list semantically.
- Reject missing or doubled commas, unmatched delimiters and any unconsumed tail. A delimiter stack with **64** simultaneously open pairs suffices on valid K input. A deepest byte atom can be inside 63 compound expressions. A deepest scalar parameter type can be inside 63 type constructors plus the parameter list. Braces around the empty effect set do not overlap either stack. Enforce expression and type depth separately. Sixty-four nested calls around a scalar already exceed the expression limit even though the delimiter count alone fits.
- Resolve roles before assigning paths. A value name, a zero-argument call and a binder have distinct roles. A byte literal stores its own data. Body paths are independent of source whitespace. Each declaration is uniquely identified after duplicate rejection. Local variables occupy lexical positions and resolve to unique binding sites.

**Why canonical round trips are plausible.** In a resolved valid tree the operator fixes the arity and binder indices. Printing atoms and distinct zero-argument calls is unambiguous. Assume every child prints to an input resolving to that child. Each comma and parenthesis determines where the child ends. Each normalized byte literal reconstitutes exactly one node. Binder names and all declaration names are preserved, so resolving again selects the same sites. The mandatory gap after `fn` and the final LF on each declaration prevent token fusion. This inductive argument concerns valid trees inside the canonical byte bound. An implementation still needs tests for error recovery, reserved words, raw and normalized limits and source maps.

## Type checking terminates without guessing

Let Γ assign each in-scope binding its type. A signature table assigns parameter types and one result to each function. A synthesizing judgment finds a single type for an expression. A checking judgment receives one. The prescribed [incoming modes](kernel.md) determine every recursive request. When checking falls back to synthesis on the same expression, synthesis may call back into checking only on a **proper child**. Count the number of expression nodes first and the one pending fallback second. That pair strictly decreases on this dependency graph.

No type metavariable needs a search. A name has one binding, a declaration one signature, an operator one domain once its left operand resolves. A selector fixes its payload types. The first result arm in synthesis fixes the second arm's expectation. A fold's seed fixes its accumulator. Tagged forms without enough information fail. Reject size violations even in dead code. A syntactically valid call graph may still have a cycle. Reject every cycle, including a reference behind a constant false guard. For edits, use [A1 structural priority](agent.md) before resolving ordinary names. A known head with the wrong arity fails before a missing child name can be reported.

**Slot substitution has limits.** If the replacement runs through the same incoming judgment with the same type and free bindings at a given site, its parent can still be checked with the same local premises. Repeating this up the path preserves the local result type. This argument also requires global freshness, permitted references, limits and acyclic calls. A new `let` binder can collide with a binding in an untouched branch. A call with the required result can introduce a dependency cycle. Even a legal type-preserving edit from `1` to `0` can cause division by zero. Recheck all those obligations before publication.

## An evaluation rule with a first failure

Write ρ for the values bound to Γ. For a successful body judgment, each binding in Γ must have a corresponding value of the stated type in ρ. Define an entry as one expression visit. The entry happens **before** any of that expression's children. With no remaining unit, record exhaustion at that entry. Otherwise consume one unit, retaining any unused units as children return. A child trap or exhaustion propagates unchanged. No other child or enclosing primitive runs after that failure. Returning from an entry costs zero.

| Entered form | Order after charging entry | Result if no child fails |
|---|---|---|
| Atom or local | No child | Typed literal or value in ρ |
| Ordinary primitive or tag construction | Evaluate its expression children from left to right | Apply the mathematical operation in [K](kernel.md). The operation itself traps here on an invalid arithmetic result or a zero divisor. |
| User call | Evaluate actuals from left to right in the caller. Enter the named body with **only** the parameter bindings. | Body result |
| `let` | Evaluate the initializer. Add the value under the binder in the body only. | Body result |
| `if` | Evaluate the Boolean selector. Enter exactly one arm. | Selected result |
| `opt` or `res` | Evaluate the selector once. Extend the environment of the selected arm only when it binds a payload. | Selected result |
| `fold` | Evaluate count, then seed even at count zero. For each index, bind the index and current accumulator in the original outer environment and run the step. | Last successful accumulator, initially the seed |

A fold does not carry other bindings from one step to the next. The step index is a mathematical integer in [0,n) represented exactly as u32. The maximum count is 4,294,967,295. Its final **index** is 4,294,967,294. A lowering that increments through an inclusive upper bound can overflow or loop indefinitely. A zero count skips even a trapping step, but cannot hide a bad seed.

## Why a well-typed pure body has one result or a defined failure

**Claim under the paper rules.** For an accepted K module and well-typed inputs, assuming the primitive definitions, exact arithmetic in the specification and sufficient host storage, the unmetered run terminates with a value of the promised type or a specified trap. A finite reference budget also allows the specified first exhausted entry. There is no “choose any value” case. The claim excludes R, T, external code, invalid input encodings and faults in the machinery running the semantics.

1. Order declarations so every callee precedes its caller. This exists because the module is finite and the call graph has no cycle. Within a declaration use structural induction on the expression. When a call enters another body use the earlier declaration's induction hypothesis.
2. The typed environment supplies a unique value for every use. Literals and tagged constants have their declared interpretation. A constructor evaluates its typed payload or propagates that failure. Array length fits u32. Lookup returns either a stored byte in the specified index range or the absent tag. It never needs an invalid read.
3. For arithmetic the child types fix the width. Exact addition, subtraction and multiplication either fit or give the specified overflow. A positive divisor determines a unique floor quotient and remainder of that width. A zero divisor gives the specified trap. Modular addition reduces to one representative. Widening, equality and comparison have unique total results on their admitted domains. Left-to-right propagation fixes which failure is first.
4. A call that reaches its body has one actual of each required type. A local initializer provides its binder's type. The selector of a successfully reached case has exactly one applicable branch, with matching payload bindings by construction. The result of the chosen body or arm has the checked type unless evaluation fails there. Unchosen arms cannot contribute dynamic failures.
5. After evaluating the count and seed of a fold, induct on the steps that remain. At zero the accumulator has the seed type. At a positive remainder the index and current typed accumulator give the body its required environment. The structurally smaller step produces another value of that same type or terminates the run with a failure. Each successful step decreases the finite remainder by one.
6. A finite run visits a fixed ordered sequence of expression entries, ending in a value or first trap. The budget rule consumes exactly a prefix of this sequence. If a run would consume w entries, any budget at least w yields the same result, including a trap reached on the last paid entry. At budget b below w the next rejected entry is number b + 1. This follows by induction on the paid prefix because checking the counter never changes a value, branch or binding.

This explains why an early exit at the first trap is meaningful. It provides no general performance bound acceptable to a product. For example, let a chain of functions each call its predecessor twice and add the results, with a zero-returning first function. The mathematical result stays zero, while direct evaluation does exponentially many calls. A reference tool must still meter work. A native implementation may optimize when it preserves the obligations of its declared mode.

## Discriminating runs for an independent implementation

The following are **derived expectations**, separate from the [recorded experiments](checks.md). Count the entry body with already-bound inputs. For a complete run, “entries” includes the entry whose operation traps. Any referenced declaration is exactly the one in [K](kernel.md).

| Body or entry | Expected result | Entries | Failure exposed |
|---|---|---:|---|
| `previous` with n = 0 | none | 5 | Speculative subtraction must not become observable. |
| `previous` with n = 1 | some(0) | 8 | With seven units the missing entry is the final literal at [2,0,1]. |
| `add(sub(0,1),div(1,0))` | overflow at [0] | 4 | Budget three ends at [0,1]. The right operand is never entered. |
| `add(div(1,0),sub(0,1))` | divide_zero at [0] | 4 | Reordering operands changes the trap even on a commutative operation. |
| `let(x,div(1,0),7)` | divide_zero at [1] | 4 | A dead binding can still fail. |
| `fold(0,i,a,div(1,0),a)` | divide_zero at [3] | 5 | Seed evaluation is mandatory even without a step. |
| `fold(0,i,a,9,div(a,i))` | 9 | 3 | Step evaluation is forbidden here. |
| `fold(2,i,a,0,div(a,sub(1,i)))` | divide_zero at [4] on index 1 | 13 | With 12 units the missing entry is [4,1,1] on the second visit. |
| `fallback` with x = 9, d = 0 | 0 | 11 | The failure arm handles a returned error, with no divide trap. |
| `fallback` with x = 9, d = 2 | 4 | 13 | Enter the successful payload arm and round down. |
| `at(data,4294967295)` with an empty array | none | 3 | No element exists. Instrument any attempted element read. |
| `at(data,65536)` with one byte [7] | none | 3 | Narrowing the index to 16 or 8 bits would read byte 7. Budget two stops at [1]. |

**Recount the two longer cases.** The two-step fold pays three entries before starting, then five per step for division, the accumulator, subtraction, its literal and the index. The second denominator is zero. For `fallback` pay one for the result case, one for the user call and two for its arguments. The division function pays four for its conditional and comparison. Its selected arm costs two for the error or four for success. Add one for the case result. The totals are 4 + 4 + 2 + 1 and 4 + 4 + 4 + 1.

### Tests for a backend that looks correct

- **Unchecked speculation.** Returning the right value on a skipped branch does not make an invalid speculative instruction safe. Require a defined lowering on every reachable machine path. Separately force each bad operation to be selected.
- **Hidden static dependency.** Reject `fn f()->u32!{}=if(true,1,f())` before running it. Removing the dead branch before resolving names would accept a cycle.
- **Resource accounting.** Replacing `add(0,1)` by `1` preserves the value but changes work from three to one. A metered backend must reproduce logical charges or decline that profile. An unmetered native value comparison is a different test.
- **Wrong calling environment.** Use a callee referring to a name present only in its caller. Reject it statically. A dynamic name search can accidentally return a plausible value.
- **Truncated identity.** Visit the same fold step twice and fail only on the second visit. A line number alone cannot distinguish the two occurrences. Require the bounded trace to identify the second visit or signal that detail was lost.

An independent team should derive its own expected results from the written rules before reading this table. Compare disagreement by the first expression entry, not just the final integer. Expand each row with budgets 0, w − 1, w and w + 1, and retain disagreement records. No accepted proof here addresses a native optimizer, ownership, parallel scheduling, the transaction store, physical memory or the adequacy of the agent's goal.
