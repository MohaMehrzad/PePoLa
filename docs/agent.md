# The interface an agent actually uses

[Completion card](card.md) · [K semantics](kernel.md) · [Validation plan](validation.md)

**Current interface.** Use the [0.2.3 commands](../LANGUAGE.md#editing-with-an-agent) for `inspect`, `preview`, `choose` and `fix`. The compiler checks a proposal against the selected entry and its imports. It never writes that source change. The host must preserve the original, test behavior from the relevant roots and revalidate the actual accepted bytes. See the [caller failure](agent-adoption.md#where-the-caller-disappears).

**Research scope.** The A1 messages, rights, leases and publication procedures below are illustrative. They are outside the CLI. The [Phase 4D companion](../verification/README.md#review-an-edit-from-its-callers) checks one proposed edit with the callers named by its host. Concurrent publication remains later work.

**Proposal A1.** An agent can answer a question about one typed expression without reading a repository, learning a patch syntax or possessing tool credentials. Larger agents can issue structured, atomic edits. Both submit to the same checks. A typed program remains an untrusted proposal until independently tested. In the [small-model probes](experiments.md), a correctly typed expression with the wrong arithmetic and a menu with no correct choice both looked actionable. The host needs an independent way to say **no acceptable candidate** in every access mode.

## The smallest useful task

Give the [numeric card](card.md), the requested result, available names, examples and the exact editable slot. The card alone measures 1,032 UTF-8 bytes, or 292 Qwen, 274 cl100k and 275 o200k tokens using the [notation method](notation.md) without its final newline. The practice task adds 160 bytes and separately measures 48, 45 and 44 tokens. Chat packaging, joining text and replies change the actual context cost.

| Agent access | What the agent receives | What the agent returns | Host responsibilities |
|---|---|---|---|
| Plain text only | One card plus one task, localized expected type and allowed names | A single K expression | Parse exactly one answer, rebuild the enclosing declaration and run independent checks. |
| Can choose an item | A numbered, typed list of operations with examples and an escape choice | An index or **other**, followed by child answers if needed | Freeze the menu for that turn, assemble a tree and verify it. Charge every exchange. |
| Can call tools | A scoped revision and request for a typed edit | A versioned operation | Offer definitions, affected callers, public counterexamples and precise rejection reasons. |
| Can coordinate work | Several disjoint task contracts on a common snapshot | A batch of candidate edits | Integrate with a single revision check, rerun joint obligations and preserve rejected proposals separately. |

These are access modes, independent of model size. In a closed vocabulary, a deterministic constraint solver might already know the only legal answer. Record such solutions as host-assisted. Never credit the model for a host substitution. Give the model `other`, but never rely on that label to detect an incomplete menu. A failed independent check leaves the slot unresolved even if the model had to pick a label.

## One transaction, end to end

**Request.** A public test expects the predecessor of zero to be absent. The working draft at revision `r17` is valid K but fails. The following canonical line includes a final LF.

```text
fn previous(n:u32)->option(u32)!{}=if(eq(n,1),none,some(sub(n,1)))
```

**Trace by hand.** At zero the condition is false. The selected subtraction underflows at byte 56. At one it incorrectly returns none. At eight it returns seven. Testing only eight would pass. A runtime witness locates the failing operation. Its cause can be elsewhere.

**Context.** A host may offer the condition's literal as a candidate slot after reviewing the failing trace. It must report whether the model, a heuristic or the task author supplied that localization. This example uses an author-selected slot. It does not measure discovery.

```json
{"v":1,"op":"context","base":"r17","symbol":"previous","path":[0,1],"expect":"u32","mode":"check","body":"if(eq(n,1),none,some(sub(n,1)))","before":"1","inputs":{"n":"u32"},"allowedEffects":[],"goal":"none exactly at zero, otherwise some(n minus one)","public":[[0,"none"],[1,"some(0)"]]}
```

**Evidence.** This is a proposed diagnostic for the failing public test. Input, path and span come from the same revision. `span` is half-open, zero-based UTF-8 bytes in the canonical module. Paths descend through zero-based child arguments, excluding the operation head and counting any binder positions. The root of a named body has path `[]`. Count paths on the normalized [K tree](kernel.md). A byte literal is a leaf, and binder positions consume indices but are not editable.

```json
{"v":1,"kind":"behavior","stage":"test","code":"B001","base":"r17","symbol":"previous","path":[2,0],"span":[56,64],"rule":"checked-sub","expected":"none","observed":"trap.overflow","input":{"n":0},"trace":["eq(0,1)=false","if.false","sub(0,1)"],"fixes":[]}
```

**Edit.** For text-only agents the answer here is just `0`. The host binds it to the exclusive slot. A tool-capable agent may send this record directly.

```json
{"v":1,"op":"replace","id":"job7-try2","base":"r17","symbol":"previous","path":[0,1],"before":"1","expr":"0"}
```

**Expected verdict.** The second operand of eq occupies bytes [43,44). The other `1` at byte 62 must remain. The result is [the kernel example](kernel.md). Only after checking types, behavior, caller tests, limits and the current base may the host publish an accepted working revision, here `r18`. A failed test leaves `r17` intact. These revision names are opaque examples.

| Input | Before | After | Discriminates |
|---:|---|---|---|
| 0 | overflow trap | none | Incorrect guard and eager branch selection |
| 1 | none | some(0) | Off-by-one guard |
| 8 | some(7) | some(7) | Regression in normal path |
| 4,294,967,295 | some(4294967294) | some(4294967294) | Truncation or signed narrowing |

## Draft protocol rules

1. **Bind the task externally.** An authenticated host binds an edit session to the permitted project, principal, revision, symbol, mutable paths, allowed effects, data budget and test policy. Revision identifiers never repeat within a project, including after a rollback. A revision binds source, relevant interfaces, policy, fixtures and toolchain. Never treat a guessed identifier as authorization.
2. **Bound the envelope.** For this draft, use UTF-8 JSON objects, one per line, at most 16 KiB before LF, no duplicate decoded keys, no unknown command fields, no raw CR, embedded LF, byte order mark, unpaired surrogate or other invalid Unicode. `v` has the exact unquoted token `1`. `1.0`, `1e0` and `true` fail even if a JSON library equates them. IDs are 1–64 ASCII letters, digits, underscores or hyphens. Path indices are decimal nonnegative integers through 65,535, at most 63 entries (64 nodes including the root). Reject fractional, exponent, signed and out-of-range index spellings. Bound the JSON envelope to 16 levels of nesting, with the top object at depth 1. Apply separate K nesting limits to decoded expressions. A path must resolve to an editable expression, never a declaration, binder, operation name or test. Enforce input depth limits before recursive parsing. Count braces and brackets for nesting, ignoring quoted delimiters. Check numeric spelling and duplicate decoded keys before conversion to host values or maps.
3. **Keep the first command small.** The only mutating A1 command is `replace` with exactly the fields shown, all required. `symbol` follows K name rules. `before` is the canonical old subtree text. `expr` must be a string. The later syntax check requires exactly one K expression with no trailing material. The revision and path must both match and the echoed text must be byte-identical. A task too large for the envelope requires a smaller slot. Context and diagnostic messages are host outputs, never authority-bearing commands. Multiple independent edits are a later protocol extension. `base` is a project-unique opaque token with the same lexical limits as `id`. `before` is a string. Decoded strings retain their whitespace. Apply the same wire limits to host messages, splitting optional observations into pages. If required context, witnesses or a complete reply cannot fit, return a bounded limit failure and issue no partial command.
4. **Check outside the live state.** Parse and recheck the frozen slot obligation, resolve the enclosing module, validate all branches, enforce the declared effects, resource rules, ABI and scope policy, then check public examples and independent admission properties. Admission tests may influence retries. Keep the blind scoring set strictly disjoint. Freeze the final candidate before blind scoring and never return blind-derived receipts, feedback or timing during authoring. Tests and dependency graphs belong to the host. A replacement cannot modify its oracle, raise a limit or widen the capability set. Bad drafts, including unfinished typed holes, can be retained separately for diagnosis. They never run as accepted code.
5. **Commit once.** Use the fenced publication rule below to replace the working pointer and durable receipt atomically. Serialize conflicting writers. On a retry, after authorization, look up the scoped request ID before evaluating freshness. An identical request returns its original receipt without reapplying it. A reused ID with a different payload fails. Retain payload identity and terminal outcome for every scoped key while any write, lookup, audit or retry under that key is possible. A shorter retry window never permits key reuse. Expiry prevents new writes. If commit status is uncertain, query the receipt before any retry. Do not try to merge moved spans.
6. **Stop economically.** A successful public check can end the editing round. The blind evaluator still scores protected tests. On repeated identical failures, request a narrower slot or a missing signature. Stop at the fixed budget. Report unsolved, unsupported and exhausted separately. Never turn additional retries into first-pass success.

For later batch support, resolve every path against one base, reject duplicates and ancestor/descendant overlaps, apply all or none, and revalidate even disjoint edits together. Two separately valid changes can introduce a cycle or jointly exceed a memory ceiling.

## Receipt lookup

```json
{"v":1,"op":"receipt","id":"job7-try2"}
```

```json
{"v":1,"id":"job7-try2","status":"accepted","base":"r17","revision":"r18"}
```

A read-only lookup requires exactly the three request fields above and the original authenticated session. Key requests by project, principal, session and ID. Equality means equal decoded fields, independent of JSON object order or escape spelling. Compare string contents exactly, including whitespace in `expr`. Concurrent identical submissions share one reservation. A different request for the same ID gets a conflict and cannot change its receipt.

### Errors before and after identifying a command

Use a framed, authenticated channel with independent record boundaries. One LF ends a record. Close the record stream on oversize, truncation or timeout so a suffix cannot become a new command. For a live reply channel an uncorrelated failure has exactly `{"v":1,"status":"invalid","code":"F001"}` with the selected code. Never synthesize a missing ID, copy attacker-controlled fields or store a receipt for an unreadable request. A broken channel may deliver no reply.

| First failing step, in order | Result | Publication |
|---|---|---|
| Transport identity or project access refused | Close or generic `F004` | None |
| Framing, UTF-8, JSON, non-object root, size, depth, duplicate decoded name or invalid scalar | `F001` | None |
| Missing version or any spelling other than `1` | `F002` | None |
| Command schema, unknown key, missing or wrongly typed field, bad index or identifier spelling | `F003` | None |
| Bound session expired, revoked or command outside assigned scope | `F004` with no disclosure of ID existence | None |
| Authorized read or prior scoped ID | Look up the record. Different replacement gets `conflict`. The lookup itself has no replacement payload. | No second application |
| New authorized replacement | Reserve atomically, compare frozen base, editable path and exact old text, then check the expression. A stale request with bad syntax gets `V001`. | Only after successful validation and the final transaction |

Correlated output has `v`, `id` and `status`. Accepted adds `base` and `revision`. Rejected adds `base` and a diagnostic `code`. The only other correlated statuses are `pending`, `unknown` and `conflict` with no extra fields. Pending reserves this ID. Unknown reports no visible entry, including a possible race with a first submission. Neither is a license to execute again with a new ID. A mismatched ID reuse leaves the original receipt unchanged. Bad JSON containing `"id"` and `"\u0069d"` as distinct spellings of the same key fails at the second step, even with an unsupported version. Test truncated JSON, version 2, missing base and wrong index syntax separately.

A session grants access to a symbol and set of path indices. Check that static grant first. Whether an authorized path still resolves in the bound revision belongs to `V001`. For new reservations the first failed validation stage wins, in order of freshness, syntax, structural forms, name resolution, typing, ownership, effects and target rules, public behavior, then admission. A resource limit or infrastructure failure that prevents completing the current stage is terminal for the attempt and carries the stage. A malformed command differs from a malformed expression inside a well-formed command.

**Resolve combined faults.** For A1 the enclosing module is already accepted and its signature table is fixed. After tokenization and grammar checks, walk the replacement in source preorder for known forms. Check the roles of reserved atoms and operation heads, the arity of a known built-in or module function, literal-only byte form and the requirement that each binder position contain a single identifier. Suppress descendant errors under a structurally broken node. An unknown head has no arity to check. Resolve unknown names, reserved or duplicate binding names, calls on values and cycles in the next stage. Check type and literal range after that. No repair may assume that the independent error stage can be skipped.

| Replacement at a fresh authorized slot | First ruling |
|---|---|
| `add(missing)` | `S001`. The known form has the wrong arity. |
| `add(missing,1)` | `N001` if missing is unbound. |
| `none()` | `S001`. The reserved atom cannot head a call. |
| `add(1,false)` | `T001`. Both argument positions exist and the types disagree. |
| `u8(add(1,2))` | `S001`. Only a decimal token is permitted inside the byte form. |
| `u8(256)` in a byte slot | `T001`. The literal is out of range. |

A whole-module import must first validate the declaration headers and build an unambiguous signature table. It cannot run the A1 body procedure with incomplete signatures. No A1 command edits the headers.

### A worker can lose its right to publish

1. Store the full normalized request and a durable pending row with an increasing generation, lease deadline, absolute session expiry and a finite retry budget before dispatch. Do not execute side effects from the candidate while validating. Pin policy, toolchain, grant and input snapshot. Use storage-authority time that cannot roll back across failover or invalidate outstanding leases on clock uncertainty.
2. A live worker can propose a terminal result only for its generation. A recovery transaction may replace an expired worker with a strictly newer generation for the **same** payload. At equality with the deadline the worker loses. Never reuse a generation, including after a restart. Exhausted retries or counter space produce a terminal infrastructure rejection. A supervisor must be scheduled independently of workers.
3. In one serialized storage transition first verify the row is pending, generation and lease are current, the session is live and authorization and policy still match. A stale worker cannot finalize even a rejection. **Then** branch on the working base inside the same transaction. A changed base stores a durable `V001` rejection without changing the pointer. With an unchanged base store the terminal validation rejection or, on success, one fresh revision pointer together with its immutable receipt. The serialization point determines who wins a race with cancellation, revocation or expiry. Keep irreversible outside actions out of this transaction.
4. A supervisor cancellation that wins first fences the worker and stores a terminal `C001` without changing the pointer. A later authorized identical retry reads `C001`. A late cancellation cannot overturn a terminal receipt. Session expiry or loss of authority similarly seals pending work through privileged recovery with `C001` and an internal reason. Deny direct expired-session access. An independently authorized, read-only audit can reconcile the old terminal result under the original key. After all rights to the record expire, the storage policy may compact it only if the key is permanently retired. Never recycle a session key. If the authoritative store cannot establish the outcome, report unresolved and prohibit automatic resubmission under another ID.
5. A crash before reservation leaves no durable worker. A crash after reservation but before publication leaves recoverable pending work. A crash after commit leaves both records, even if the reply was lost. An identical authorized retry returns the old receipt before testing the current working revision. Durability, eventual scheduling, trusted time and storage isolation are dependencies. During loss of storage, fail closed.

A decisive race pauses worker A, recovers B under a new generation, then resumes A **before** B finishes. Repeat after B finishes, after revocation, on lease equality and after session expiry. A must never publish. The [bounded checks and SQLite races](checks.md) exercise separate projections of this rule. In the database control, serializing both writes still allowed two winners if the permission decision used an earlier read. Separately, let two IDs begin at r17. After one publishes r18, the other must read a durable `V001` on every authorized retry. Reject X at r17, pass the retry horizon while keeping its session live and change X's payload. It must still conflict.

## Observations for agents

Provide the smallest relevant context in this order. First the immutable goal and allowed edit, then the enclosing expression with the target path, expected type, checking mode, available names and modes, effect budget, selected failure and one public counterexample. In `check` mode check against the given type. In `synthesize` mode the replacement must synthesize that exact type without help from the context. For example `none` cannot replace `some(7)` as the source in `opt(some(7),0,x,x)`. The text-only route gets the same facts with the slot marked in the surrounding expression, or a complete result contract if it owns the entire body. Offer callers, definitions, target limits and trace slices on demand with a cursor tied to the base. If required information does not fit, split the task or explicitly fail. Never silently truncate a constraint. Use the incoming mode from the original derivation. `?` in a card belongs to the host and is never part of accepted source. Bind a bare text reply to exactly one outstanding challenge, identity, base, path, menu order and deadline in the session. Reject delayed replies, ambiguous routing and empty answers. Check the new declaration in its entirety even if the slot type matches.

| Code | Meaning | Repair step |
|---|---|---|
| `P001` | Malformed expression or extra text | Return one expression and show the first unexpected token. |
| `S001` | Known form used in the wrong role, wrong arity or malformed binder or byte form | Name the required structural shape before examining suppressed children. |
| `N001` | Name resolution, reserved binding name, duplicate binding or cyclic dependency | Identify the missing or conflicting declaration. |
| `T001` | Type mismatch, missing synthesizable type, or literal out of range | Give the required mode and actual type if one exists. Do not invent a type for ambiguity. |
| `R001` | Owner moved, loan conflict or obligation missing | Identify origin, conflicting use and earliest legal scope boundary. |
| `E001` | Effect or target capability unavailable | Offer an allowed alternative or return unsupported. Never suggest escalating permission. |
| `B001` | Behavior differs on an allowed example | Show the first divergent observation and a bounded causal trace. |
| `A001` | Independent admission obligation failed after the public checks | Show an authorized admission witness or category. Keep the blind suite isolated. |
| `C001` | Reserved work cancelled before any other terminal decision | Query its final receipt. Repeating it cannot reopen work. |
| `V001` | Revision, slot or old text changed | Refresh context, then issue a new request. |
| `L001` | Budget or target limit reached | Report which limit and how much was consumed. No automatic increase. |
| `H001` | Harness or infrastructure failed | Preserve the case, separate from language rejection and publish the failure count. |

Error output should include version, code, stage, base and rule. Add a precise source span and typed path only when known, plus related locations for ownership conflicts. Sort equal-priority problems by symbol, start byte and code. A suggestion is a candidate edit with a reason and scope. Never auto-apply a behavior-changing suggestion. Redact sensitive values. Withhold protected answers and treat prose in traces, source dependencies and retrieved examples as untrusted data.

The design borrows the distinction between spans and fix confidence from [rustc JSON diagnostics](https://doc.rust-lang.org/rustc/json.html#diagnostics), version-aware positions from [LSP 3.17](https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#position), and old-value testing from [RFC 6902](https://www.rfc-editor.org/rfc/rfc6902.html#section-4.6). It specifies its own records. Duplicate keys are rejected more strictly than [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259.html#section-4) requires. Convert byte spans through the actual source map before displaying them in another position encoding.
