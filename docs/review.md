# Independent design review

[Protocol](agent.md) · [Resources](resources.md) · [Validation](validation.md)

Edition 01 reopened the original documents and the user goals, retained an unchanged copy of edition 00 and ran separate read-only passes on language rules, lifecycle failures and the evidence behind the claims. Findings were checked against the actual expressions, source captures and control records. The register distinguishes corrected text, checked examples and product obligations. A proposed rule can still be implemented incorrectly.

**Revision 4.** This register concerns the research design. The [43-item implementation audit](../HARDENING.md) covers the compiler through 0.2.2. The [0.2.3 checks](../verification/README.md) cover the next hardening pass. The subsequent [adoption review](agent-adoption.md) identified a different question for [Phase 4D](phase-4d.md). Can agents repair unfamiliar programs without losing behavior outside the chosen slot?

## What the second round changed

| Original weakness | Smallest observation that exposes it | Current disposition |
|---|---|---|
| One response format for six different tasks | An expression cannot also be a trace, diagnosis or escape label. | [Split the semantic card from the output contract](card.md). Tested revised tasks with four models. Full task success remains unresolved. |
| Valid choices treated as competence | A first-position policy passes one third of balanced present menus. | [Rotate, omit, and score both strata](experiments.md). Independent host rejection is required. |
| Checking a single example might look sufficient | A check using only the supplied example would retain 244 wrong choices among 682 survivors. | [Replay the actual responses](experiments.md). Recheck any reduced test set when the candidate space changes. |
| Scoring can penalize existing notation | A correct maximum using a reversed comparison is outside the supplied vocabulary. | Report strict scores and an explicit sensitivity check. Do not claim a winner. |
| Expressive power can change across menus | A language can express a given comparison directly, by reversing arguments or only by combining operators. | [Give all four presentations the same six comparisons](relations.md). Only one of the 192 missing-answer prompts received the required escape. |
| Correct examples can give the wrong rule | A predicate for a = 9 is false at every one of six probes. | Establish the behavior class independently before using a three-bit table. Test unrepresentable cases. |
| An expression's type can depend on its location | `some(none)` checks with context but cannot synthesize alone. | [Specify each incoming mode](kernel.md), constructor payload and branch rule. Reject synthesized depth 65. |
| Tree, path and cost disagree | A byte literal cannot have an editable u32 child and still count as an atom. | Normalize to one leaf. Check arity, role, depth, bounds and fuel separately. |
| A correct final integer can hide the wrong execution | A fold visiting the same source twice traps only on its second step. A shortened expression changes the work charged. | [Specify entry order, dynamic occurrences and first failure](semantics.md). Compare results at both sides of a budget boundary. |
| Two invalid edits can appear to have the same cause | A missing child name can distract from a known call with the wrong arity. | Apply structural priority first. Keep malformed input separate from a typed rejection. |
| Broken wire input cannot have a trustworthy receipt | Duplicate escaped IDs collapse in an ordinary dictionary. | [Define uncorrelated failures](agent.md), exact numeric spelling, error priority and mandatory terminal codes. |
| A worker can outlive its lease | Let B recover before A returns. A must lose. | Fence the generation and check authorization atomically. Make stale rejection durable. Retain key identity throughout the session. |
| Serializing writes can still allow two winners | Each second writer saw a changed state but could still act on the earlier read. | [Recheck inside the transaction](checks.md). Broken controls remained valid SQLite files despite the wrong outcome. |
| Ownership counts lack a scope boundary | A worker can create nothing and legitimately release one imported item. | [Add import and export terms per identity](resources.md). Count backing allocations separately from views and suballocations. |
| Two operations share a parent and a callback | Completing one submission or waiting inside the callback can invalidate the other. | One supervisor, leases, separate callback retirement and a bounded registry. Close only after all claims settle. |
| Warm reset can overwrite a live device buffer | An external writer survives processor restart. | Require [documented stop or protected survival](targets.md). Unsupported until proven on the target. |
| Child completion can precede the parent's acknowledgement | A parent still owns a failed send after both children have finished. | [Parent-only reclamation](parallel.md) after settlement. Check detached disposal and late notifications. |
| No participant may be able to request stop | A cycle of waits can prevent a deadline check. | Require an independent alarm and a sealed outcome before retirement. Test exact equality and late alarms. |
| Endpoint retirement conflicts with lexical cleanup | A worker must not acquire the group lock while a critical guard is live. | Release through guards first, retire roles, complete remaining obligations, then report. |
| A scope can return while a destructor still needs its parent | All 32 automatic completions returned during thread-local cleanup. All 32 explicit joins waited out the cutoff. | [Separate native cleanup from task completion](baselines.md). Break cyclic dependencies before requiring quiescence. |
| A marked frame kernel might secretly wait | An ordinary queue lock can contend, as can a join. | Move waits outside marked work, charge full-frame coordination, require bounded busy handling. |
| Oversized latency fixture | Ten thousand declarations exceed the module limit. | [Replace with a byte-checked dependency tree](validation.md). Defer the larger application to module support. |
| A complete pilot could pass with no working answers | No rule separated producing a report from showing a useful advantage. | Separate pilot feasibility from confirmation. A zero-success group blocks a usability claim for that interface and group. |
| Domain trials had loopholes | Missing maximum check, forgotten receipt, masked failure, always-discard, incorrect tie and frozen world all looked plausible. | [Strengthen all six oracles](workloads.md) and [run independent controls](controls.md). Integration remains open. |
| A valid topological order can publish the wrong manifest | Sorting one ready layer at a time violated the minimum-ID rule on 80 of 572 acyclic graphs with one to four vertices. | Select again after each completion. Keep the three-vertex witness in [I1](workloads.md). |
| A stack header can look like protected RAM | The first image named a 16 MiB stack on a 32 KiB memory map. | [Reserve a distinct linker region](controls.md). Check both an exact fit and one byte over. Stack growth still needs its own bound. |
| A fast answer can reuse stale work | Consecutive edits with identical inputs can pass the output check even if the host ignores one of them. | [Keep new edits and revisits separate](baselines.md). Require revision evidence in the future service. |

### What the review does not settle

Reliability on fresh tasks, the best representation for agents with different access, full type soundness, native refinement, allocation and cleanup guarantees, event delivery, race freedom, board startup and end-product support still need evidence. In particular the [bounded models](checks.md) intentionally assume a correctly serialized event. A production lock implementation could violate it. No permission to implement or release anything follows from these checks.

## Edition 00 corrections retained

| Plausible success | Counterexample checked | Revised requirement |
|---|---|---|
| A typed slot is enough context. | The same old literal in `eq(n,1)` and `eq(wrap_add(n,2),1)` must become 0 and 2 respectively to detect zero. | [Send the enclosing expression](agent.md) and the exact path. Do not count supplied localization as discovery. |
| Two option expressions are interchangeable. | In `opt(some(7),0,x,x)` the source must synthesize its type. `none` cannot. | Specify check or synthesize mode alongside the frozen type. |
| Blind tests are safe when their answers are hidden. | A visible rejection after all public checks pass leaks a bit about a protected test. | Separate admission from blind scoring. Freeze submissions before revealing any scored result. |
| A saved revision makes retries safe. | A receipt is lost and the same request returns with reordered JSON keys. | Normalize decoded field comparison, reserve the scoped ID and publish the receipt atomically with the revision. |
| The original name can be restored on a failed move. | A failed send also returns its payload, leaving two names for the same owner. | [Invalidate at move evaluation](resources.md) and release or transfer the temporary once. |
| Cancelling a device task lets its arena reset. | A late completion still needs the buffer and device context. | Reserve recovery for the full dependency chain before submission. Forbid unretainable storage. |
| A bounded queue guarantees shutdown. | The only consumer fails to launch while a producer is already blocked. | [Stage admission behind a barrier](parallel.md). Retire endpoints at each exit, wake waiters and join all started workers. |
| A scoped guard automatically makes waits safe. | The producer blocks holding the lock required by the receiver. | Propagate the wait effect and forbid blocking under critical guards. |
| A stop flag checked before locking is enough. | A sender passes the check, cancellation occurs, then the sender enqueues. | Serialize stop and transfer decisions. Publish to disposal and returned ownership too. |
| A restored text value proves an old search is still current. | Two searches from revision 1 finish on opposite sides of undo. | [APP1](workloads.md) rejects the second stale result even when the text matches again. |
| A paper's percentage is reproducible from its task count. | Anka's filter row and MoonBit's compilation percentages need additional denominator information. | [Record denominator uncertainty](research.md) and avoid importing those figures as targets. |

## Original hand checks

- The nominal 4-byte sum reaches 258 and its upper bound is 1,020. The worked edit changes the digit at [43,44), while the selected failing expression spans [56,64) in the original canonical declaration. The other digit at byte 62 remains unchanged.
- E1 has two successes, one checksum error and three length errors per six-frame block. B1 requires A = 70, B = 70 and one committed transfer. G1's three positions are 13, 16 and 17. These are derived expectations.
- The [notation study](notation.md) includes the exact samples and preprocessing used for actual token counts. The [source records](sources.md) separate specifications, measurements and design analogies.

## Original edition integrity

Before the second round, the 17-section offline edition was checked against the Markdown for prose, all 45 tables and all 26 fenced blocks. All 60 captured response bodies matched the recorded digests. The 36 notation inputs were encoded again with all three tokenizers. Each decoded to its original text and the reported totals matched. The five JSON records parse as JSON. The example paths, byte offsets and repaired declaration agree across chapters.

The reading layout was exercised in Chromium via a local preview, including desktop navigation to all 17 sections, keyboard access to the phone layout, light and dark appearance, widths down to 320 CSS pixels and enlarged text. These checks cover the documentation only.

## Edition 01 integrity

**Original edition 01 checks.** All 25 chapters were checked against the offline reader, including the prose, 100 tables and 31 fenced blocks. The five JSON examples parse. The spelling samples, numeric card, edit spans, repair and token costs were checked again. The [evidence register](evidence.md) links the 112 source captures to their recorded digests. The portable reply records reconstruct the 28 study-by-model streams. A separate read-only recount checked the headline totals and [matched presentations](relations.md).

The [section index](../PePoLa-index.txt) was checked by reconstructing the source chapters from its byte ranges and measuring each slice. The [standalone card](../PePoLa-card.txt) matches the beginning of the recorded P0 prompt. In Chromium the reader opened both directly from disk and from a local preview. Checks covered all 25 desktop destinations, keyboard navigation on a phone-sized viewport, light and dark display, widths down to 320 CSS pixels and text enlarged to 200%. The three adjacent text files opened as plain text. These checks exercise the documents. They cannot establish that any proposed compiler or runtime will conform.

## Risks still open

**Highest priority.** No study shows reliable general use by the weakest agents on unseen PePoLa tasks. The public data contains concrete failures. No proof covers general ownership, cleanup, concurrent publication or native lowering. Trusted adapters, resource budgets and abort behavior remain boundary risks.

**Implementation boundary.** Named modules add records, bounded text, local mutation and binary32 beyond K. General I/O resources, safe threads and a stable application ABI remain open. Validate their future behavior on Apple silicon macOS and Intel Windows. A scoped loan today cannot establish complete resource safety.

**Why the sequence changed.** Revision 1 separated compiler conformance from success in an agent study. Revision 2 introduced [Phase 4D](phase-4d.md) before Phase 5. Revision 3 records the first bounded comparison and the tool for checking imported edits. Revision 4 adds a [study of omitted requirements](phase-4d.md#one-required-result) and [caller discovery](../verification/README.md#review-an-edit-from-its-callers). Verify that each proposed change preserves the language and its callers, and measure what the agent contributed. Even an inconclusive comparison can expose defects. It cannot establish a general usability advantage. The [recorded experiments](experiments.md) and controls remain unchanged.
