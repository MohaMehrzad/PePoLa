# How far does the evidence reach?

[Kernel](kernel.md) · [Edit protocol](agent.md) · [Ownership](resources.md) · [Threads](parallel.md) · [Control runs](controls.md)

**Local specification checks.** The units below are grammar inputs, mathematical propositions, discrete states and event sequences. These research controls ran in disposable tools outside the language implementation. Use [0.2.3 verification](../verification/README.md) for compiler behavior. For [Phase 4D](phase-4d.md#behavior-beyond-examples) preserve the distinction between a proof under assumptions, a failing witness, samples and an unresolved question. A modeled state count cannot establish actual thread or editor behavior.

| Test | Result | Most important exclusion |
|---|---|---|
| Input syntax | Two parsing algorithms agreed on 32 accepted and 28 rejected inputs, then six timing-fixture variants and the frame example. | Shared transcription and lexer. No general uniqueness result or type validation. |
| Arithmetic | 20 negated properties unsatisfiable. All 12 deliberate bad variants produced witnesses. Five additional E1 properties held. | A solver checks formulas as entered. This cannot prove the translation from PePoLa. |
| Finite candidate lists | 902 input tuples across twelve tasks, four hand-mapped candidates per task. Every distractor failed somewhere. | Tiny finite domains with independently supplied intent. |
| Edit authority | 78 reachable states, 177 transitions. Removing the generation check allowed a stale worker to publish. | One ID, one retry, idealized atomic storage. |
| Storage for competing writes | One winner in each of 48 races checking inside the transaction. Two recorded winners in each of 48 races using a stale check. | Fixed SQLite rows and ordinary process exits. No live editor, distributed store, failover, authenticated A1 service or power-loss test. |
| Shared device | 161,280 admissible orders with two submissions and one context. | Callback synchronization, device behavior and reset are assumptions. |
| Channel | 753 states, 2,450 directed transitions, 5,459,016 paths ending in collection. Two dead ends in a lost-wakeup variant. | One item per producer, capacity one, serialized operations, no weak memory or scheduler fairness proof. |

## K · Distinguish syntax, meaning and execution

The [Lark strict-mode guide](https://lark-parser.readthedocs.io/en/stable/how_to_use.html) motivated a conflict check. Lark 1.3.1 with interegular 0.3.3 ran strict LALR and Earley with explicit ambiguity detection against one transcription. Both used the same longest-token basic lexer, explicit reserved type tokens with word boundaries and a nonnegative-integer token that cannot swallow or precede an adjacent identifier. Whitespace was the four specified ASCII characters. Retained terminal sequences and trees agreed, with no ambiguous parse in this sample. Some role restrictions, including a reserved type word in a declaration name, were expressed in the lexer.

The 32 positive **syntax rows** include combined and separate declarations, worked examples, body rows, whitespace, keyword prefixes, a legal zero literal and deliberately ill-typed cases. They include repeated fragments. The 28 negative rows include malformed separators, missing words, signs, leading zeroes, decimal adjacency, comments, invalid identifiers, unsupported type forms and trailing material. An unresolved `null()`, `u8(add(1,2))`, `none()` and `4294967296` can be structurally parsed. K rejects each in the tested empty context. A parser verdict alone is insufficient. The [edit fixture](validation.md) likewise includes a syntactically valid type error. The [evidence record](evidence.md) identifies the raw cases. The local `checks/grammar.json` also retains the exact laboratory transcription, which is omitted from the portable record.

### Conformance additions for a future checker

Rows here state the expected ruling. They were derived from the rules. A future checker must actually make each ruling.

| Context | Input or boundary | Expected observation |
|---|---|---|
| Return `option(u32)` | `let(x,0,none)` | Accept. The body receives the declared type. |
| Return `option(option(u32))` | `some(none)` | Accept in checking mode. Reject as a synthesizing initializer. |
| Return `result(option(u32),u8)` | `ok(none)` | Accept by payload checking. |
| First result branch synthesizes | `let(y,if(true,none,some(0)),y)` | Reject. The second arm cannot supply the first arm's type. |
| Parameter x wraps u32 in 62 or 63 options | `let(y,some(x),unit)` | Accept at resolved depth 64. Reject the 65th level. |
| Body `u8(7)` | Edit path `[0]` | Reject. Only the root is an expression. One work unit. |
| Body `div(u8(1),u8(0))` | Two or three units | Exhaustion before second byte, then divide-by-zero with three. |
| Two zero-parameter declarations | End first body in `0fn`, then in `0 fn` | Reject adjacency. Parse the separated words if the rest is valid. |
| Before is `some(7)` in selector position | Replace with `none` | Reject because the selector must synthesize. |
| Input declaration with the wrong predecessor guard | Patch byte 43 to `0` | Preserve byte 62. At zero the failing span [56,64) is no longer entered. |

### Solver queries

Use mathematical integers in 0…4,294,967,295 unless declared otherwise. The solver was Z3 4.15.4. For each condition, assert its assumptions and the **negation** of the intended property. Unsatisfiable excludes a counterexample in that model. A satisfiable negative control must exhibit an actual assignment. No solver timeout or unknown answer is a pass.

| Group | Intended checks | Broken controls | Representative witness or rule |
|---|---:|---:|---|
| Predecessor | 2 | 1 | At zero, guarding only against 1 allows underflow. For positive n, n−1 is representable and adding one recovers n. |
| P1–P6 | 6 | 8 | Duration and free space include equality. A strict gate fails at (0,0). At (1,2) forcing zero in the true arm of cap fails. The value 2³² cannot inhabit u32. |
| Ledger | 3 | 1 | Check insufficient funds, destination headroom, both post-balances and sum conservation. An amount equal to available funds is legal if credit fits. |
| Division and sum bounds | 3 | 0 | A positive divisor bounds the quotient. Payload length 32 and the four-byte example cap sums at 8,160 and 1,020. |
| Fixed-width cross-check | 6 | 2 | At 8 and 32 bits compare underflow, addition overflow and low-bit addition against doubled-width intermediates. Testing the already wrapped sum against its own maximum misses overflow. |
| Additional E1 | 5 | 0 | Size equivalence, array index validity, one-step accumulator bound, modulo equivalence and maximum work. See the [frame derivation](controls.md). |

Check the [Z3 fixed-size semantics](https://microsoft.github.io/z3guide/docs/theories/Bitvectors/) carefully. The subtraction comparison uses unsigned order. An in-width result cannot be greater than its maximum. Division facts are guarded by nonzero denominators. These checks leave general multiplication lowering, short-circuit implementation, exact trap origin, initialization and backend behavior as separate obligations.

### Why a verifier must own the final decision

The six direct tasks used four two-input and two one-input domains of eleven integers per input, totaling 506 tuples. The six new choice tasks used three of each, totaling 396. For each task a reviewer mapped the intended expression and three alternatives to elementary mathematical functions. Enumeration compared each against a separate target equation on every tuple. No model reply was executed. Each intended expression was correct throughout its stated finite domain. Every distractor had a failing input. In three of the six new tasks, one incorrect alternative also passed the single public example.

For example, return 1 when n is below 6 and 0 otherwise. The condition `lt(n,5)` passes the public n = 2 case and 10 of 11 inputs. At n = 5 only `lt(n,6)` among those two works. For the separate digit experiment, any candidate `lt(n,d)` matching the target `lt(n,k)` must pass n = k−1 and n = k. These imply d ≥ k and d ≤ k. Exhausting all ten possible digits for each k from 1 through 9 gave exactly one surviving digit per task. A host given that oracle can solve the restricted problem itself. Record a host solution as such.

## A1 · A stale worker with a valid-looking answer

The finite projection starts after reserving one correct edit for worker A. Its state records time, current holder or terminal status, grant, base freshness, count of pointer publications by this request and last publishing worker. The discrete clock advances from 0 through 3. A may publish at 0. At 1 only recovery can grant B the new lease, valid until 2. At 2 the finite retry budget is spent. At 3 the session is expired. The projection fixes this recovery window for testing.

Explore every enabled clock step, grant revocation, independent base change, cancellation, seal, recovery and worker decision. Removing an expired worker's ability to change anything is represented by no transition. A terminal status remains immutable even if authorization or the working revision changes later. Assert after every transition that success means exactly one publication, that only the current holder wins while authorized and fresh, and that every terminal cut has a closed reservation. The 78 states and 177 transitions met those checks. There is one storage transition for the pointer and receipt. Losing that atomicity is outside this model. The [SQLite control](controls.md) tests a related transactional pattern on a different fixture.

**Failure witness.** Tick to A's expiry, recover B, resume A while B's lease is current. Testing only that a lease is current lets A publish under B's lease. Comparing the unique generation prevents it. This result assumes progress of the independent supervisor. A hung clock or failed storage requires an unresolved outcome.

**Envelope pitfall.** A standard JSON decoder that keeps the last decoded key turned `"id":"A"` and `"\u0069d":"B"` into just B. Preserving pairs exposed two occurrences. In the tested Python host, parsed `1`, `1e0`, `1.0` and `true` even collapse to one set element. Verify the actual token spelling before host coercion. These observations concern the decoder. The A1 protocol itself has no implementation.

### Two writers can both believe they succeeded

**Question.** Does serializing writers protect a decision made before taking the write lock? Test only the storage mechanism. Use SQLite 3.50.4, Python 3.14.2 and one new local database for each scenario. The database holds a head with revision 17 and value 41, and two distinct observations with keys 1 and 2, generation 1 and status open. Use DELETE journaling and [synchronous FULL](https://www.sqlite.org/pragma.html#pragma_synchronous). This is a generic storage experiment. It contains no PePoLa parser, source tree, server, session, real clock or credential.

Each of two threads opens its own connection, observes revision 17 and waits at a barrier until both have observed it. Each then obtains a [BEGIN IMMEDIATE write transaction](https://www.sqlite.org/lang_transaction.html), rereads the revision and either publishes its own distinct revision 100 + key and value 40 − key, or declines. It records the decision under its own key before committing. Both controls therefore serialize all writes. The only difference is **which read governs permission**.

| Decision used | Races | Final observations | Which key entered first |
|---|---:|---|---|
| Require revision 17 on the in-transaction read | 48 | One success and one stale in every case. The head agrees with the lone success. | 24 key 1, 24 key 2 |
| Require revision 17 only on the earlier read | 48 | Two successes in every case. The second replaced the first even though both claimed the same base. | 31 key 1, 17 key 2 |

In all 96 pairs the second writer **saw** the changed revision inside the transaction. The broken rule ignored that observation. Each stored result was read twice through fresh connections. The first-writer counts describe these runs only.

**Four additional checks.** Change the value from 41 to 37, then back to 41 while the revision advances through 18 to 19. A stale writer testing the original revision affected zero rows. Testing only the original value let it publish. In a separate pair, reassign generation 1 to generation 2 while leaving the reservation open. A check for generation 1 protected the new worker. Checking only that the row was open let the old worker publish. These are separate fixtures for revision identity and worker authority.

**Crash boundary.** In a fresh database per exit point and repetition, terminate a child process without orderly connection cleanup. Reopen and compare both the head and the first observation. The second observation must remain open. A process exit after commit models loss of an acknowledgement.

| Exit point | Runs | Reopened revision and first observation |
|---|---:|---|
| First write only, before commit | 8 | 17 and open |
| Both writes, before commit | 8 | 17 and open |
| Both writes committed together | 8 | 101 and success |
| Broken control commits only the head, then exits | 8 | 101 and open |

A separate read-only pass reopened all 132 databases and matched their final rows to the stored observations. All passed integrity checks, **including** the cases with two winners and a missing receipt. Database integrity cannot substitute for the application invariant. [SQLite atomic commit](https://www.sqlite.org/atomiccommit.html) concerns the transaction actually requested. It cannot unite two independent commits. Inspect `publication` in the [portable record](evidence.md) for each pair, predicate and process exit. The separate `storage-audit` entry gives a fresh read-only snapshot, database digest and integrity result for each fixture. Match `duel` plus the trial ID, the four predicate names and `exit` plus the zero-based exit record index. The digest identifies a disposable test file. The recorded rows allow comparison after those files are removed. Worker scheduling, distributed leases, fairness, authorization, failover, power loss, long-term receipt retention and an actual A1 host remain outside these results.

## R · Owners at a boundary

Use the order opening, created, imported, released, exported, closing. The [V, A, B example](resources.md) balances in each row and across the paired transfers.

| Identity | Caller | Worker |
|---|---|---|
| V | 0,1,1,1,1,0 | 0,0,1,0,1,0 |
| A | 0,1,0,0,1,0 | 0,0,1,1,0,0 |
| B | 0,1,1,1,1,0 | 0,0,1,0,1,0 |

A deliberately corrupted history releases A, A and B. The aggregate still reads three. Comparing identities reveals the repeated A and missing V. The check covers this ledger example only.

**Two leases.** Both operations begin active. For each, include one possible timeout, two separately labelled notifications of quiescence and one finish event. Add one request to close the parent. That is nine distinct events. A timeout moves only an active operation to recovery. The first notification moves active or recovering work to finishing. The second cannot acquire another release. Finish is admissible only after a notification and retires the lease. Closing waits for both finishes. Of 9! orders, each operation's finish must follow at least one of its two notifications. The independent ordering fractions are each 2/3, giving 161,280 admissible orders. Enumeration matched the count. Each valid run closed both operations once and kept the context until both were done. Releasing the parent at the first completed lease failed when closure was requested and A finished before B. The registry, positive completion, exclusive buffers and callback safety are assumed. This is an order check, not evidence of real hardware quiescence.

**Callback refinement.** A second check began with one active callback. Interleave cancellation, parent close request, recording evidence, callback return, disarm and release. Require evidence before return and disarm, and both return and disarm before release. Sixty of the 720 orders satisfy those prerequisites. In this projection cancellation cannot erase the evidence or release a resource. The caller's close request waits for the lease. Every permitted order completed without releasing under the active callback. This exercises the consequences of imposing the causal constraints. It cannot establish that a driver enforces them.

## T · What the channel graph contains

One parent and a child each hold one message. One additional child receives. The queue capacity is one. At each node record both sender phases, receiver phase, two distinct owner locations and a group flag. Initial values are two ready senders, a ready receiver, two locally owned values and an open group. Explore all enabled transitions, retaining a state once and each distinct edge.

| Participant | Events represented |
|---|---|
| Sender | Submit one owner, wait when full, wake and recheck, commit to the queue or receive a failure owner, acknowledge and release that owner, retire and finish. A stopped sender may release an unsubmitted item. |
| Receiver | Wait, wake and recheck, dequeue, release, retire early or finish. Closure detaches queued disposal. |
| Coordinator | A stop may win at any open state. It denies transfers, detaches the queued item and wakes waiters. A disposer releases detached ownership. Join requires all three participants done and both identities released. |

All queue decisions serialize. A notification moves a waiter to a state that still requires acknowledgement. Assert one queue slot, at most one receiver-held message, legal sender-owner correspondence, no reactivation of a released identity and no new commit or dequeue after stop. Each location field represents **exactly one** holder by construction. The model cannot express a hidden alias. Queue disposal and returned owners must still reach the released state before collection.

Forward counting over a topological order and recursion from the start both yielded 5,459,016 paths. No nonterminal state lacked a successor. This finite graph omits idle steps, spurious wakeup loops, repeated messages, contention inside the lock, allocation, memory reordering and native scheduling. Hence the count says nothing about progress under an unfair scheduler.

**Two discriminating traces.** After parent submission, stop and a failed return, allow both children to retire. Their completion still leaves the returned owner unclaimed by the parent. Child-only reclamation would free live state. In a second variant let the parent fill the queue and finish, park the second sender, then stop and dispose without waking that sender. Even after the receiver finishes the remaining sender cannot retire. Omitting closure wakeups produced two distinct dead ends.

A separate decision table covered current time 9, 10 and 11 at deadline 10, previously stopped or open, transfer available or unavailable. All 12 combinations gave priority to a prior stop or an expired clock over a new transfer. This tests decision ordering only. A real alarm service, wait graph, replay recorder and native race tests remain necessary. A further eight order checks placed the seal sample at 9, 10 or 11, the alarm at 10 and timer retirement after the sample. They included late notification after disarm. An outcome sealed at 9 remained successful. At equality the decision was always stop. Only the modeled sample and retirement order were checked.
