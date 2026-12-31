# How expensive is the notation?

[Evidence review](research.md) · [Kernel](kernel.md) · [Agent card](card.md)

**Local measurement, 30 December 2026.** Six expression fragments, six renderings and three tokenizers. The smallest representation in this sample was compact infix. Named calls provide a uniform tree representation. The [behavior study](experiments.md) keeps compact infix in active comparison. This section measures costs alone.

**Phase 4D interpretation.** The [working manual](../LANGUAGE.md#read-a-comparison-at-the-boundary) uses named calls. In the [7B comparison](agent-adoption.md#comparison-logic-exposed-a-weakness), prompts accounted for 384 of 437 extra K tokens. The [later spelling trial](phase-4d.md#comparison-meaning) varies the operation set, rendering and guide independently in prompts. In a [repeat exercise](phase-4d.md#trying-a-six-row-guide), six examples changed which comparisons the 7B respondent wrote correctly while its total stayed at nine of 24. Charge all input, output, retrieval, tool feedback and retries per independently correct result. The six fragments below measure only spelling.

| Rendering | UTF-8 bytes | Qwen | cl100k | o200k |
|---|---:|---:|---:|---:|
| Spaced infix | 185 | 69 | 69 | 69 |
| Compact infix | 150 | 56 | 56 | 56 |
| Calls | 160 | 62 | 62 | 62 |
| Prefix lists | 179 | 68 | 68 | 68 |
| JSON arrays | 255 | 100 | 100 | 103 |
| Spaced calls | 175 | 66 | 66 | 66 |

For the cap expression alone the prefix list and compact infix used **9** Qwen tokens each, while the call form used **11**. For the last fragment the call form used **11** and the prefix list **15**. A single example would have given a different impression. Even the ranking of the two infix styles against calls changes with whitespace.

## Method and limits

Each line below is one independent input. Preserve interior spaces, omit the line terminator, use UTF-8, encode without special tokens or chat templates, decode and compare exact bytes. Sum lengths of six encodings per rendering. No cross-line merges. Columns use [Qwen2.5-Coder-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct) tokenizer data with Hugging Face tokenizers 0.22.1, and [tiktoken](https://github.com/openai/tiktoken) 0.12.0 with cl100k_base and o200k_base. [Source records](sources.md) identify the vocabulary files by digest.

The experiment counts **written fragments only**. Each row expresses the same intended operations by inspection, including lazy branches. These are notation candidates, including future library calls. No language implementation ran. No prompt examples, tool envelopes, diagnostics, verifier state or retries were charged. No model generated these lines. These tokenizers share many splits on this ASCII sample. Their agreement is weak evidence for other vocabularies.

### Per-fragment check

| Operation | Spaced infix | Compact infix | Calls | Lists | JSON arrays | Spaced calls |
|---|---:|---:|---:|---:|---:|---:|
| Cap | 11 | 9 | 11 | 9 | 14 | 11 |
| Multiply then add | 7 | 5 | 7 | 7 | 12 | 8 |
| Predecessor | 17 | 13 | 14 | 16 | 23 | 16 |
| Transfer | 7 | 7 | 7 | 9 | 12 | 7 |
| Conditional load | 15 | 13 | 12 | 12 | 19 | 12 |
| Nested access | 12 | 9 | 11 | 15 | 20 | 12 |

Counts in this table use the Qwen tokenizer. Treat each line as one record, even in the JSON block.

### Spaced infix

```text
if x < limit { x } else { limit }
a + (b * c)
if n == 0 { none } else { some(n - 1) }
send(mut out, move frame)
if ready { load(ref src) } else { err(busy) }
put(mut dst, i, get(ref src, j))
```

### Compact infix

```text
if x<limit{x}else{limit}
a+(b*c)
if n==0{none}else{some(n-1)}
send(mut out,move frame)
if ready{load(ref src)}else{err(busy)}
put(mut dst,i,get(ref src,j))
```

### Calls

```text
if(lt(x,limit),x,limit)
add(a,mul(b,c))
if(eq(n,0),none,some(sub(n,1)))
send(mut(out),move(frame))
if(ready,load(ref(src)),err(busy))
put(mut(dst),i,get(ref(src),j))
```

### Prefix lists

```text
(if (lt x limit) x limit)
(add a (mul b c))
(if (eq n 0) none (some (sub n 1)))
(send (mut out) (move frame))
(if ready (load (ref src)) (err busy))
(put (mut dst) i (get (ref src) j))
```

### JSON arrays

```text
["if",["lt","x","limit"],"x","limit"]
["add","a",["mul","b","c"]]
["if",["eq","n",0],"none",["some",["sub","n",1]]]
["send",["mut","out"],["move","frame"]]
["if","ready",["load",["ref","src"]],["err","busy"]]
["put",["mut","dst"],"i",["get",["ref","src"],"j"]]
```

### Spaced calls

```text
if(lt(x, limit), x, limit)
add(a, mul(b, c))
if(eq(n, 0), none, some(sub(n, 1)))
send(mut(out), move(frame))
if(ready, load(ref(src)), err(busy))
put(mut(dst), i, get(ref(src), j))
```

## Cost of one real edit record

In the [predecessor repair](agent.md) both forms ultimately change one digit. These are separate encodings of the exact inline strings or JSON lines from the worked transaction, excluding line terminators and transport framing.

| Unit | Bytes | Qwen | cl100k | o200k |
|---|---:|---:|---:|---:|
| Literal answer `0` | 1 | 1 | 1 | 1 |
| Complete corrected body | 31 | 14 | 14 | 14 |
| Complete corrected declaration | 66 | 29 | 27 | 26 |
| Structured context record | 288 | 97 | 94 | 96 |
| Public diagnostic | 256 | 89 | 84 | 86 |
| Structured replacement command | 109 | 41 | 40 | 40 |

For this short function, asking the model to spell out the replacement command costs **more** output than regenerating the declaration. Having a trusted host bind the one-token answer to the offered slot avoids that output cost. It still requires the host or another agent to find the correct slot, explain it and count the context. This is a reason to put bookkeeping in the tool and test total cost in both modes.

## The next comparison

Use the same typed tree, API names, task, examples, budget and hidden oracle in each treatment. Measure total visible input and output, tool overhead, median attempts, truncation, invalid choices and **verified solutions per budget**. Also test a single typed replacement against regenerating the whole function. If a menu saves five output tokens but costs two hundred input tokens, charge both. A byte-level win can lose the task.
