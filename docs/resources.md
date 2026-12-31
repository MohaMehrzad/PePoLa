# R · Memory, ownership and cleanup

[Kernel](kernel.md) · [Concurrency](parallel.md) · [Target boundaries](targets.md)

**Phase 5 proposal.** The [0.2.3 manual](../LANGUAGE.md#variables-and-owned-lists) covers fixed lists, moves, scoped views and checked access. The [Phase 4D companion](../verification/README.md#review-an-edit-from-its-callers) reports these binding rights. The repair comparison used unsigned arithmetic and cannot establish agent performance on ownership or resource management. Phase 5 awaits review. The R design and its notation remain provisional.

Start with an owned buffer and one OS handle. Ask who owns each resource on each exit, including failed acquisition, cleanup and cancellation. The answer must distinguish a lost resource from retained but reachable data. [Bounded allocation checks](../HARDENING.md#correctness-and-memory) do not establish universal leak freedom.

## Four different promises

| Question | Proposed control | Limit |
|---|---|---|
| Can a program read freed storage or step outside an allocation? | Initialized values, exclusive mutation, bounded views and checked indexing. | Requires a sound checker and correct backend, allocator and foreign adapters. |
| Can an owner disappear without transferring or reclaiming its allocation? | Unique ownership, no safe forgetting, deterministic cleanup on every managed exit, explicit accounting for queues. | Targets finite, cooperative, safe executions. Traps, power loss and termination bypass the exit theorem. |
| Can a file, GPU buffer or transaction be abandoned? | Scope-bound obligations and an explicit release result, with unresolved obligations transferred to an accountable recovery owner. | Calling a device API does not establish completion. A failed cleanup may remain unresolved. |
| Can a cache, arena, mailbox or registry grow forever? | Capacity, eviction, quotas per owner, high-water telemetry and backpressure. | A reachable but useless entry can satisfy the type checker. Retention is a workload property. |

The [Rust standard library](https://doc.rust-lang.org/std/mem/fn.forget.html) documents safe forgetting, and [the Rust book](https://doc.rust-lang.org/book/ch15-06-reference-cycles.html) shows a cycle. PePoLa should deliberately exclude both paths from its initial safe subset. That choice alone cannot establish leak freedom.

## Resource classes

| Class | Example | Copy, transfer and end of scope |
|---|---|---|
| Copy | K integer, immutable small record, checked key | Copy by value. No cleanup. A key confers no permission to use a pool. |
| Own | Unique buffer, vector, pool or region owner | Move explicitly. End a still-live owner with compiler-inserted total, non-failing release. No user-defined finalizers initially. |
| Scoped | File session, transaction, lock guard, device submission | An acquiring form registers one type-specific completion obligation before exposing a restricted view. The view cannot escape or be dropped to discharge the obligation. |
| Loan | `ref(x)` or `mut(x)` at a call boundary | Ephemeral read or exclusive write access. No storage, return, send, capture, pointer conversion or suspension while live. |

A record, option or result containing an owner is itself owned. No generic operation can duplicate it. Initially disallow stored loans and scoped values inside ordinary records, arrays, containers, tasks and results. A scoped manager owns its private state. If a later language adds general linear records it must propagate that obligation through every field and generic instantiation, as motivated by [Austral's linear types](https://austral-lang.org/spec/spec.html#rationale-linear-types).

### Local rules for a checker

A function is checked against explicit signatures of imported operations and validated type layouts. Whole-program checks still enforce effect propagation, target restrictions, interface coherence and trusted boundaries. At each control-flow edge track each root's state and active loans.

| Operation | Required state | Result |
|---|---|---|
| Acquire owner | Successful allocation and fresh binding | Live on success. Failure creates no owner. |
| Read loan | Live root, no active writer | Add one reader until the entire call returns. |
| Write loan | Live mutable root, no reader or writer | One writer. Release on call completion. |
| Move | Movable owner with no loans | Source moved. Destination becomes sole owner at the defined transfer point. |
| Managed exit | No escaping loans | Apply scope phases below. Within an ordinary phase release active obligations newest first, skipping moved roots. |
| Branch merge | Same live/moved state for surviving roots on all continuing paths | Reject disagreement. A path that exited has its own cleanup. |
| Loop back edge | Same outer ownership and loan state as at entry | Consume, return or clean iteration-local owners before repeating. |

Start with root-level exclusivity and whole-value moves only. No partial moves or direct overwrite of a live owner. Read-only loans can coexist. Evaluate arguments left to right. A loan starts when its argument is prepared and lasts through return. A moved argument enters a temporary owner until callee entry. If a later argument fails with a managed error, release prepared temporaries and end loans in reverse preparation order. Evaluating a move irrevocably invalidates its source, including when later argument evaluation, send or admission fails. On a managed failure a temporary must either release the value or transfer it into the declared failure result exactly once. A failure payload requires a new binding. Only a preflight check before evaluating the move leaves the source live.

An ordinary function taking `mut` may update the referent while maintaining its invariant. It cannot deinitialize, replace the owner identity, stash an address, reenter through an alias or suspend. Initially prohibit nested same-root argument access when an earlier write loan is live. A read and write to provably different indices still conflict in this first checker. Offer a reviewed operation for overlap-safe copy or disjoint partitioning. Never disable checks as a repair.

A scoped lock or unfinished critical transaction is non-suspendable. Reject transitively any `wait` effect, including a potentially blocking send, join, recovery operation or foreign call inside it. Ordinary file sessions may bracket waiting only under a defined cancellation and release contract. A blocking adapter must take owned in-flight state, never retain an ordinary call loan across a suspension. Any uncertain completion follows the recovery rule below. An ordinary lock acquisition may block. A reviewed try operation makes one bounded attempt and returns busy with all rights accounted for. Constructing a guard cannot hide a wait.

### Cleanup order at a task boundary

Ordinary lexical scopes unwind active obligations in reverse acquisition order. The runtime's endpoint roles and result slots are group state, separate from ordinary lexical owners. A task-level exit uses the following stricter phases across still-open scopes.

1. Preserve the primary outcome and any return owner in reserved storage. End call loans. Unwind inner nonblocking obligations through the outermost live non-suspendable guard in reverse order. Reject acquisition of a possibly blocking obligation inside such a guard. Never bypass a dependency to unlock early.
2. With guards gone, publish any known group stop, settle already committed or failed transfers, acknowledge pending results, retire this participant's runtime roles and wake affected waiters under the group lock. Do not run user cleanup under that lock. A sibling may already have closed grant of new transfers.
3. Run remaining lexical cleanup newest first, then publish the final result. Later fatal cleanup errors also request group stop. A cleanup cannot require an already retired endpoint. If this cannot be checked, reject the composition or place that operation in a separately managed outer scope.

For a failure under a lock inside a file session the trace must show unlock, stop and role retirement, then exactly one file completion. The parent later collects all children. See [group quiescence](parallel.md) for the full barrier.

### Worked alias example

A loader passes a vector for growth and a reference to its first element as two arguments. If growth reallocates the vector, that reference may point to reclaimed memory. Reject both argument orders. For a byte, read it by value first, let the read end and then grow. For a large object, use an index and a library operation that verifies the index before mutation and defines behavior on allocation failure. Take the cost of any copy into the performance comparison.

## Storage choices

| Location | Provision | Reclamation | Required failure behavior |
|---|---|---|---|
| Frame or static buffer | Statically laid out, no ambient heap | Call return or deployment lifetime | Reject an image whose proven budget exceeds the target. Expose unknown stack bounds. |
| Scratch region | Explicit bounded backing storage, aligned bump pointer | Reset only after loans end. Initially allow trivially reclaimable values only. | Check size, alignment, padding and arithmetic before advancing. Failure leaves the old cursor intact. |
| Pool | A single owner plus slots holding Copy or Own values | Delete consumes or returns the value. Closing a pool visits all live owners. | Full, retired, missing, stale and foreign keys are distinct outcomes. No reuse after identity exhaustion. |
| General heap | Explicit allocator capability in an enabled profile | Return bytes to the owning allocator when the owner ends. | Allocation and growth return a result. A failed resize leaves prior contents and ownership unchanged. |

A reset of a simple scratch cursor can be constant work. Sweeping owned elements, clearing sensitive data or waiting on a device cannot be priced as a cursor reset. Require allocator identity and backing storage to outlive every owner. Initially restrict transferable heap owners to an approved process-lifetime allocator safe for transfer. Local arenas produce no movable owner that outlives them. A region view exists only inside its lexical operation. A copied integer offset cannot recover a reference without checking the correct region and epoch.

### Cyclic graph without cyclic ownership

A scene owns one node pool. Node A stores a key to B. B stores a key to A. Neither edge owns a node. Mesh assets have a separate owner. Deleting a node removes it from the pool and releases or returns its owned fields. A stale edge resolves to a checked error. Closing the pool destroys the remaining values regardless of graph connectivity. Semantic cleanup, such as removing a stale parent edge from a search index, is still application work.

Require a key to include pool identity, slot and generation. Validate identity, bounds, occupancy and generation before granting access. At deletion invalidate the occupied slot before exposing the returned owner. Advance generation before reuse. On counter exhaustion retire the slot. Pool identities must not recur while old keys might exist. Use a checked monotonic identity source with failure on exhaustion or a non-escaping lexical brand. Do not serialize live keys across process or module restarts. Keep persistent application IDs separate and remap on load. [Slotmap's documented wraparound](https://docs.rs/slotmap/1.0.7/slotmap/) is a useful regression case.

## A file that fails twice

Prefer a single acquiring expression over optional paired cleanup statements. In the proposed `using` form, the manager registers release immediately on success and exposes only a restricted view. The operation returns a typed outcome. The body may return early, propagate an error or encounter cooperative cancellation. Each managed route passes through the same finalization step. The finalizer is trusted, cannot recursively cancel, and uses space reserved before acquisition.

| Open | Body | Release | Report and resource state |
|---|---|---|---|
| Fails | Skipped | Skipped | Acquisition error. No live obligation. |
| Success | Returns value | Success | Return value. Discharged once. |
| Success | Returns value | Fails after consuming handle | Return cleanup failure. Dispose of any unreturned owned result. Never claim durability. |
| Success | Read error | Fails after consuming handle | Preserve read as primary and close as secondary. No second close. |
| Success | Cancelled | Success | Return cancelled after releasing the file. |
| Success | Any managed outcome | Completion uncertain | Transfer the outstanding obligation to pre-reserved recovery storage. Deny reuse. Return unresolved status. |

For a nested file and GPU mapping, a read error first finalizes the mapping and then the file. Preserve the original failure, then cleanup failures in execution order. With no original failure the first release failure becomes primary. Bound the diagnostic record independently of resource accounting. If the secondary list fills, count omissions while continuing every release. A diagnostic truncation can never erase an outstanding owner.

Release policy belongs to the adapter. [Linux close(2)](https://man7.org/linux/man-pages/man2/close.2.html) explains why retrying can close a different descriptor. A device that still owns memory instead needs positive completion, a documented reset protocol or quarantine. Reserve a recovery slot before starting such work. Reject new acquisition when the registry is full. A permanent quarantine fails a reclamation test even if it prevents invalid reuse.

**A timeout cannot shorten a device's lifetime.** Before submission reserve enough recovery capacity for every exclusive dependency and every share of a longer-lived dependency. Reject stack views and short-lived arenas if completion might be outstanding on any return. Keep the full chain valid through device and callback quiescence. If work can survive a trap, supervision starts **before submission**. Linux's [DMA client guide](https://docs.kernel.org/driver-api/dmaengine/client.html) distinguishes requesting termination from synchronizing it. Vulkan's [buffer lifetime rule](https://raw.githubusercontent.com/KhronosGroup/Vulkan-Docs/v1.3.296/chapters/resources.adoc) requires submitted uses to finish. Neither contract supplies a portable CPU-reset guarantee.

### One context, two submissions

Let a supervisor own device context C, backing allocator and registry. Operations A and B have disjoint, pinned buffers and distinct **leases** on C. A lease is a private, non-copyable manager obligation that prevents C from closing. It never creates a second owner of C. Reserve a bounded slot, parent lease, epoch, generation and all required pins atomically before exposing work. Reject overlapping exclusive ranges, dependency cycles, exhausted counters or missing reset isolation. On submission error discharge only after definitive proof the device never accepted, or enter recovery.

Serialize callbacks, recovery and closure per registry. Keys include supervisor epoch, device, slot and generation. Active may become recovering on uncertainty. Completion evidence is a separate flag. A callback takes a protected registry reference, records evidence for its live key, signals a supervisor and **returns**. It cannot wait for its own retirement or release the underlying storage. Private lifetime accounting must keep the registration valid even for a callback entering during shutdown.

The supervisor first proves the device has stopped accessing the chain, disarms future callbacks and waits for all existing callback references to retire, outside any lock needed by a callback. A failed disarm or missing evidence keeps the chain live. Only then may active or recovering become finishing once. Issue one cleanup ticket. Release exclusive dependencies outside the registry lock, keeping the parent lease through the last release. Reenter to close the slot and retire the lease. Ignore duplicates in finishing or closed and stale keys at every phase. A late cancellation cannot reset evidence. A handoff and completion affecting the same key share one live obligation.

Test a sole callback paused immediately after it records completion. Cancel and close while it is paused. Neither release nor synchronous self-wait is allowed. Let the callback return. The supervisor can now claim exactly one finalization if the other conditions hold.

Close request on C denies new submissions. Destroy C exactly once when every lease, callback and disposal is finished. If A times out and B completes, B releases only B. A late A completion can allow C to close. A duplicate cannot free C twice. If A never resolves, C stays charged and reclamation fails. A supervisor that may itself be reset must satisfy the [physical restart rule](targets.md).

## Proposed proof obligation

Represent a live allocation by its identity and a single incoming ownership edge rooted at a live frame, temporary, container, queue, runtime operation or accountable recovery registry. A loan or checked key contributes **zero** ownership edges. No operation may create an owner cycle, including inserting a container into itself. Forbid self-containing transfers, ownership-bearing channel endpoints in messages and reentrant mutable access to an ancestor. Validate library primitives against the same rule.

For a global history starting empty, classify each physical identity under one ultimate location. A returned owner awaiting pickup counts only in transit to its caller, then only at its new location. A live supervisor is a root. A detached cleanup claim is in transfer until it actually releases. At each consistent cut require

```text
created = released + live
live = local + in_transfer + queued + returned_to_caller + recovery
```

For one scope over a measured interval require, **per identity**, `opening + created + imported = released + exported + closing`. Count entries and exits as events, including multiple trips across the boundary. A cross-scope handoff is a paired export and import with one event ID. If a queue intervenes, account for it as a separate scope. Opening and closing are live bits at the two cuts. A transfer within one scope is neither an import nor an export. Test exactly one active root after each transition, no release from a moved state and no release twice.

A worker starts empty and imports a vector allocation V with owned buffers A and B, releases A, and exports V with B. Its aggregate row reads `0 + 0 + 3 = 1 + 2 + 0`. Globally, after the caller finishes V and B, all three created identities have exactly one release. During out-of-place growth, the replacement allocation is a fresh identity, the moved elements keep their identities, and peak bytes include both allocations until the old one is freed. A failed growth leaves the original live and closes any scratch allocation. Record in-place resizing with old and new byte counts.

Keep separate ledgers for backing allocations, pool or arena slots, logical owner bindings, external obligations and leases. Never add suballocation bytes to their parent's physical bytes a second time. Track reserved capacity, live bytes, allocator-retained bytes and high-water marks separately. A live cache can respect ownership and still exhaust its quota.

Count each identity once under the ultimate root and maintain byte counts separately. This shows conservation. Reclamation needs a further argument. To claim reclamation at a closed boundary, require every non-exported root to finish and both queue and recovery counts to reach zero. Prove disjointness and uniqueness by induction over transitions, including allocation failure, unwinding of a managed result, task shutdown and pool retirement. A counter that happens to balance can conceal a double release of one ID and a leak of another. Compare identity histories.

**Excluded paths.** A trap aborts the entire isolation domain without language cleanup. A panic crossing a foreign boundary, a halted processor, a nonterminating task and a lying foreign adapter are outside this argument. If external work can survive abort, its owner must live in a supervising domain or the profile must forbid that work. A fresh process alone is insufficient evidence of device safety.
