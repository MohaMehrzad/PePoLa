# Completion card for a small agent

This card requests **one numeric K expression**. Use it only for that answer mode. Supply a task and signature separately. A text-only model needs no editor, tool calling, JSON mode or tokenizer integration. The host owns the signature and test oracle. Use the first fenced block verbatim as the card for generation, or use the [plain text card](../PePoLa-card.txt) without a final LF. The [section index](../PePoLa-index.txt) gives byte ranges and token counts for selective retrieval. Its success depends on the model, the task and the host checks. See the [observations on small models](experiments.md).

**Use with 0.2.2.** The card narrows the allowed answer to a small subset of [actual source](../LANGUAGE.md#operators-and-evaluation). It omits much of the language. For [Phase 4D](phase-4d.md) record whether the slot and examples were supplied. A card answer measures completion. The host still checks behavior and callers. Keep the example and answer key below out of any blind set.

```text
PePoLa K, numeric selection.
Return only the missing expression. No prose, code fence, declaration or "=".
Use only given inputs, decimal u32 constants 0..4294967295, true, false,
and the forms below. No infix operators, casts, comments or extra names.
Use commas between arguments. All forms are lowercase.

eq(a,b) and lt(a,b) compare two u32 values and return bool.
add(a,b), sub(a,b), mul(a,b), div(a,b) take two u32 and return u32.
Unsigned overflow, negative results and division by zero trap. Division floors.
if(c,t,f) checks both arms for the same type but runs only the chosen arm.
c must be bool. True chooses t. False chooses f.
none and some(x) form option(u32) where that type is expected.
ok(x) and err(e) form result(u32,u32) where that type is expected.

Example task: return the smaller of u32 x and u32 y.
Answer: if(lt(x,y),x,y)
Example task: return option(u32) for u32 x divided by u32 d, absent at d=0.
Answer: if(eq(d,0),none,some(div(x,d)))
Check the boundary, an ordinary input and the required result type.
```

## When the answer is not an expression

A host selects one response contract before sending any prompt. For a prediction, diagnosis, menu or feasibility question, take **only lines 7–13** of the block above, counting the heading as line 1 and the blank line as line 6. Prefix them with `Inputs and plain decimals are u32. Values range from 0 to 4294967295.` The selected lines state arithmetic, branch and constructor semantics. Append the matching task with its response instructions from the [paper trial](trial.md). Omit both worked answers and the expression-only directive. Charge the actual bytes and tokens sent in every mode.

Treat text as untrusted data. Trim surrounding ASCII space, tab, CR and LF only. In generation, parse one complete expression in the advertised subset. Never extract an answer from a code fence or silently translate a foreign idiom. A menu has a different recognizer. The host can refuse to publish even a well-formed answer.

## Public practice task

```text
Inputs: n:u32
Required result: option(u32)
Return the integer immediately before n. If no such u32 exists, return none.
Examples: 8 gives some(7). 0 gives none.
```

The host compares the reply with the [semantic contract](kernel.md), including one and the maximum u32. This is a public teaching example. Exclude it and close paraphrases from hidden evaluation. The [agent protocol](agent.md) covers cases requiring a different card or several steps.
