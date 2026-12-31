# K · The first semantic contract

[Agent card](card.md) · [Agent protocol](agent.md) · [Resource extension](resources.md) · [Arithmetic and grammar checks](checks.md) · [Paper argument and cross-checks](semantics.md)

**K design and current implementation.** This chapter records the original paper contract. PePoLa 0.2.3 implements K and a [named-module language](../LANGUAGE.md). Use the [running K rules](../IMPLEMENTATION.md#original-k-program-rules) for accepted forms, diagnostic names, traps and limits. In [Phase 4D](phase-4d.md#comparison-meaning) any experimental rendering must preserve the same values, left-to-right evaluation, first trap and work budget. The examples below describe the K design unless explicitly tied to a compiler test.

## One example that distinguishes two implementations

```text
fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))
```

The function asks whether a predecessor exists. At zero the value is `none`. At one the value is `some(0)`. At 4,294,967,295 the value is `some(4294967294)`. A compiler that eagerly evaluates both branches will trap at zero. A compiler that wraps subtraction and ignores the unused result can hide the same lowering mistake. Also test `sub(0,1)` in the **selected** branch, which must trap.

## Representation

A module is an ordered list of named declarations. A declaration contains its exact parameter types, result type, effect set and a single expression tree. The tree is the semantic object. A canonical byte rendering supports offline agents. A structured edit targets the same tree. Neither an agent model, a natural-language comment nor a decoder belongs to the trusted semantics.

The input grammar below uses quotes for terminals, `*` for zero or more repetitions and `?` for optional parts. A lexical name followed by a left parenthesis always opens a node. The arities and binder positions below refine this grammar.

```text
module = decl decl*
decl   = "fn" id "(" params? ")" "->" type "!" "{" "}" "=" expr
params = param ("," param)*
param  = id ":" type
type   = "u8" | "u32" | "bool" | "unit"
       | "option" "(" type ")"
       | "result" "(" type "," type ")"
       | "array" "(" "u8" "," nat ")"
expr   = nat | id | id "(" args? ")"
args   = expr ("," expr)*
id     = [a-z] [a-z0-9_]*
nat    = "0" | [1-9] [0-9]*
```

- Accept valid UTF-8 with ASCII tokens only. Outside tokens ignore space, tab, LF and CR. Read the longest token. Require a separator between adjacent word or number tokens. Reject leading zeroes, signs, non-ASCII identifiers, comments, trailing commas and trailing material. `fn` is reserved. All type words, literal names and built-ins below are reserved for their defined roles. Read `u8` in expression-head position as the byte literal form.
- A word includes its digits and underscores. `fn f` contains two words, `fnf` contains one. A decimal followed immediately by a letter or underscore is a lexical error. `0fn` cannot end one declaration and start another. `)fn` has a punctuation boundary and is allowed. The separator after `fn` is mandatory. Reject a byte order mark and ASCII control characters other than the four accepted whitespace characters.
- Format using one space after `fn`, no other spaces, one LF after every declaration including the last. Preserve declaration and argument order. Erase input whitespace. No comments or spans belong to tree equality. For valid resolved trees, require `parse(print(tree)) = tree` up to derived identities. Distinct expressions with the same behavior may have different trees.
- Use one module namespace, one binding per parameter or local name across the whole function, even across disjoint branches, no shadowing of module names, no overloads, no recursion or cycles in the call graph. Calls may target later declarations. Every ordinary name resolves to a bound value, and only a declared function or built-in may head a call.
- Proposed portable limits are 64 bytes per name, 64 parameters per function, 64 nested expression or type nodes per path, 65,535 bytes per module and array lengths 0 through 65,535. Count raw and canonical module bytes separately and require both to fit. A root node has depth 1. Reject violations before constructing unbounded structures. Target storage and work budgets can be tighter and must report a separate limit failure.

### From input to a resolved tree

1. Collect all signatures in source order. Reject duplicate names and reserved spellings. Check form, arity and binder positions before treating identifiers as operand expressions. Bare `true`, `false`, `unit` and `none` are atoms. A bare ordinary name denotes a value only. A zero-argument function named `zero` requires `zero()`. Reject `none()`, bare `zero`, calls on values and type names used as values except in their specified roles. No reserved name may bind a parameter or local.
2. Resolve `u8(n)` only from one literal decimal token. It becomes an atomic byte node, with n as data and no children. Reject `u8(add(1,2))`. In `fn f()->u8!{}=u8(7)` the only editable path is `[]`. Replacing `[0]` must fail. Other heads retain the listed argument positions. A binder occupies one index, has no expression children and cannot itself be replaced. For `let(x,0,x)` the initializer is `[1]` and the use is `[2]`.
3. Count expression depth on the normalized tree. Atoms have depth 1. Add one to the maximum expression-child depth for each compound form, using zero for an empty maximum. Binder labels and source positions do not contribute. Allow at most 64 simultaneously open delimiter pairs while scanning, counting the lexical parentheses of a normalized byte atom at depth 64. See the [derivation](semantics.md). Callee bodies start a fresh path. Call-chain and storage limits remain independent.
4. Count every type, **including synthesized intermediates**, before admitting it. Scalars have depth 1, `array(u8,N)` has depth 2, `option(T)` adds one to T, and `result(T,E)` adds one to the larger child depth. N is data. Do not expand or copy an unbounded type tree to count it. With x of type 62 nested options around u32, `let(y,some(x),unit)` just fits. With 63 nested options the input fits and the intermediate type has depth 65, so reject it even though y is unused.

The input grammar deliberately admits structurally well-formed but invalid terms. The role checks, static typing and limits are parts of acceptance. A parser accepting `none()` alone supplies no conformance evidence.

## Values and evaluation

K has immutable value semantics. `u8` and `u32` have exactly 8 and 32 unsigned bits. `bool` has values `true` and `false`. `unit` has one value, `unit`. `array(u8,N)` denotes exactly N ordered bytes, supplied by a caller, including N = 0. An implementation can pass a read-only address while retaining value semantics. No address identity, uninitialized byte or observable padding exists in K.

`option(T)` has two disjoint cases, `none` and `some(T)`. `result(T,E)` has `ok(T)` and `err(E)`. A returned error is an ordinary tagged value. Traps have no value and terminate the current execution domain. K never converts a trap to a success. There are no implicit exceptions, dynamic dispatch, global state or operator precedence rules.

1. Resolve and type-check **all** branches before execution. Check arity before operands. Reject unused type ambiguity. There are no implicit casts, truthiness rules or null values.
2. Evaluate ordinary call arguments strictly from left to right, then enter the callee. Stop at the first trap. An empty effect set `!{}` denies external effects. It does not promise absence of traps or cheap computation.
3. The special forms below control evaluation. A binder introduces a fresh identifier in the indicated position. Evaluation skips the identifier itself. Only the selected branch of a conditional or case runs.
4. For identical validated inputs and sufficient resources, K has a single intended observable outcome, a value or a trap with its source node. Resource limits are a distinct host outcome. Hardware faults and invalid host encodings are outside K.

### Primitive operations

| Form | Static rule | Dynamic result |
|---|---|---|
| Decimal literal, `u8(n)` | Plain decimal is always u32. Byte syntax requires one decimal token in 0…255. Reject out-of-range literals. | Exact value. |
| `add(a,b)`, `sub(a,b)`, `mul(a,b)` | Same unsigned type on both sides, same result type. | Exact mathematical result or `overflow` if outside that width, including underflow. |
| `div(a,b)`, `rem(a,b)` | Same unsigned type. | Floor quotient or remainder. A zero divisor traps with `divide_zero`. |
| `wrap_add(a,b)` | Same unsigned type. | Sum modulo 2 to the power of the width. All other arithmetic stays checked. |
| `lt(a,b)`, `eq(a,b)` | Equal unsigned types. Equality also allows two booleans. | Boolean comparison. |
| `widen(b)` | u8 only. | Same magnitude as u32. |
| `len(a)`, `at(a,i)` | Byte array, with u32 index for `at`. | Length as u32. Lookup returns `some(byte)` if i is less than N, otherwise `none`. |
| `none`, `some(v)`, `ok(v)`, `err(e)` | Match the expected option or result. | Construct the indicated case, evaluating any payload first. |

### Control forms

| Form | Binding and result |
|---|---|
| `if(c,t,f)` | c is bool. Evaluate exactly t when true or f when false. Branches have the same type. |
| `let(x,v,body)` | Evaluate v once. Bind x only inside body. Return body's value. |
| `opt(v,absent,x,present)` | Evaluate v of type option(T) once. Evaluate absent or bind the payload as x in present. Both branches have the same type. |
| `res(v,x,success,e,failure)` | Evaluate v of type result(T,E) once. Bind x only on success and e only on failure. Both branches have the same type. |
| `fold(n,i,a,seed,step)` | Evaluate u32 n, then seed, exactly once each. Bind i and a only in step. For i from 0 through n−1, use the previous accumulator and replace it with step's value. Zero iterations return seed. |

### Checking and synthesis

Write `check(e,T)` when T is supplied and `synth(e)` when e must determine a type unaided. Check the body against the declared return type. Type equality is exact, including array length and both tag payloads. If no checking rule below applies, synthesize and require equality. When a form synthesizes in a checking context, retain its prescribed **child** modes. Every successful result must fit the type limits. Resolve every branch and binder even if validation can prove it unreachable.

| Form | Required child modes |
|---|---|
| Literal, value name or ordinary call | Synthesize from the literal, binding or signature. Check each argument against its declared parameter type in order. |
| Arithmetic, wrapping, comparison | Synthesize the left child, validate its domain, then check the right against that type. An enclosing u8 result does not type a decimal operand as a byte. |
| `widen`, `len` and `at` | Check the widening operand as u8. Synthesize the array to learn N. Check any index as u32. `at` returns `option(u8)`. |
| `some`, `none`, `ok`, `err` | In checking mode require the matching tag family and check the payload against its designated child type. In synthesis only `some(v)` works, by synthesizing v. |
| `let` | Synthesize the initializer. Bind its type only in the body. Pass the enclosing mode and expected type, if any, to the body. |
| `if`, `opt` and `res` | Check a condition as bool. Synthesize an option or result selector and require the right family. Bind payloads in the designated arms. When checking, check both arms against the expectation. When synthesizing, synthesize the first result arm, then check the second against it. First means true, absent or success respectively. |
| `fold` | Check the count as u32. Give the seed the enclosing mode. Use its resolved type for the accumulator and to check the step. The counter is u32. Both binders exist only in the step. |

Do not infer from later uses or the second result arm. The frozen [A1 slot](agent.md) records its incoming mode before any fallback to synthesis. Thus in `eq(n,1)` the left operand synthesizes u32 and the right is checked as u32. A replacement must retain the type even in synthesis mode.

With expected `option(u32)` accept `let(x,0,none)`. With expected `option(option(u32))` accept `some(none)`. In a synthesizing initializer reject `some(none)`. With expected `result(option(u32),u8)` accept `ok(none)`. Reject `let(x,if(true,none,some(1)),x)` because the first result arm cannot synthesize. Reversing only the two arms lets the type synthesize, while changing the program's value.

This makes `let(x,none,x)` invalid even when the result is declared `option(u32)`. A typed function returning `none` supplies a usable boundary. K trades some convenience for a small deterministic checker. If this becomes a common repair category, test explicitly typed bindings.

## Worked contracts

```text
fn cap(x:u32,limit:u32)->u32!{}=if(lt(x,limit),x,limit)
fn total(data:array(u8,4))->u32!{}=fold(len(data),i,a,0,opt(at(data,i),a,b,add(a,widen(b))))
fn quotient(x:u32,d:u32)->result(u32,u8)!{}=if(eq(d,0),err(u8(1)),ok(div(x,d)))
fn fallback(x:u32,d:u32)->u32!{}=res(quotient(x,d),q,q,e,0)
```

In `total` with input bytes [2, 0, 255, 1], the accumulator after each step is 2, 2, 257 and 258. The bound is 4 × 255 = 1,020, so this particular sum fits u32. The absent arm still needs a valid type even though `i` is in range. In `fallback(9,0)` the checked division never runs. If inputs can change between the check and the division, that reasoning requires a new contract in a later extension.

### Conformance examples

Every row describes a function body checked against the specified expected type in an otherwise valid, empty environment.

| Body | Expected | Verdict |
|---|---|---|
| `if(true,7,div(1,0))` | u32 | 7 |
| `if(false,7,div(1,0))` | u32 | Trap at div |
| `if(true,7,false)` | u32 | Reject the false arm, even when unreachable |
| `add(sub(0,1),div(1,0))` | u32 | Trap at sub first |
| `wrap_add(u8(255),u8(1))` | u8 | Byte 0 |
| `add(u8(1),1)` | u8 | Reject mixed widths |
| `fold(0,i,a,9,div(a,i))` | u32 | 9 |
| `opt(some(7),0,x,x)` | u32 | 7 |
| `let(x,x,x)` | u32 | Reject use outside binding |
| `4294967296` | u32 | Reject literal before execution |

## A paper bound on evaluation work

A small, finite program can be too expensive to run safely. Use a target-independent work counter in the reference runner so an agent can reason about an edit before trying it. This is a proposed accounting rule for K. It cannot predict processor cycles, physical stack use or operating-system deadlines.

**Unit.** Charge one unit on entry to each evaluated expression node, including variables, literals and calls. An operation head is part of the node. Binder positions and an unchosen arm cost zero. Treat `u8(n)` as one literal node. A user call pays for the call, its arguments and its body. Measuring a function body starts with already-bound inputs and excludes an outer call node. With no remaining units, stop before the next node and report a host limit. An operation whose final operand just consumed the last unit finishes or traps without another charge unless a further node must be entered. For `div(u8(1),u8(0))` a budget of two exhausts before the second literal. Three reaches `divide_zero`. Zero fuel at a literal is exhaustion. No host may speculate a later trap ahead of an earlier exhaustion.

Let W bound the work of an expression with inputs inside a stated domain. Compute bounds bottom up and summarize callees in reverse dependency order. Use mathematical nonnegative integers or saturate above the budget when checking the bound, so a large estimate cannot wrap to a small one.

| Form | Conservative work bound |
|---|---|
| Literal or use of a binding | 1 |
| Strict primitive | 1 plus the sum of the operand bounds |
| Named function call | 1 plus the argument bounds and the callee body bound |
| Conditional or case | 1 plus the selector bound and the larger arm bound |
| Local binding | 1 plus the initializer and body bounds |
| Fold with at most N steps | 1 plus the count bound, the seed bound and N times a uniform step bound |

If a smaller iteration bound is unavailable, the u32 maximum is conservative. For a fixed budget B saturate at B + 1 in a representable wider type, treating zero times any bound as zero. A fold step bound must hold across all reachable accumulator values. An early trap may reduce actual work. An overly large static upper bound means that this analysis cannot certify the requested budget. It does not prove that every run exceeds it.

**Check the arithmetic.** For `previous`, the conditional costs one and its comparison costs three. The absent branch costs one, so zero takes five units. The other branch costs four, so any positive input takes eight. A budget of seven on input one must report exhaustion, while eight suffices. For `total` the fold, length query, array reference and seed cost four units in all. Each present step costs eight, counting the case, lookup, two lookup arguments, addition, accumulator, widening and byte. The four-byte body therefore takes 36 units.

**Why the bound is finite.** First consider functions with no user calls. Induct on the expression tree. Each ordinary node has finitely many children. A case evaluates one selected arm. A fold repeats a structurally smaller step at most the finite count. Now assume all callees earlier in the dependency order have finite bounds. Adding their bounds at each call gives the same property for the caller. The argument presumes well-typed K, terminating primitives on finite values and ideal storage. It does not cover later open-ended loops or blocking operations.

## What K can and cannot establish

Nested loops and repeated calls can still take impractical time. A host must meter work, cap memory and distinguish exhaustion from a program result. Bare targets must account for stack and intermediate values separately. K intentionally cannot open files, spawn tasks, express arbitrary loops or represent a complete application. Adding those capabilities changes the proof obligations. See [admission gates](roadmap.md).
