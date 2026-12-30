# T · Multithreading and debugging

[Ownership](resources.md) · [Compilation](targets.md) · [Validation](validation.md)

**Phase 6 proposal.** PePoLa 0.2.2 has no language-level worker groups. [Phase 4D](phase-4d.md) concerns agents editing programs. Threads executing a program require [Phase 5 resource rules](resources.md) and separate synchronization evidence on Apple silicon macOS and Intel Windows. The controls and models here do not establish parallel PePoLa execution.

Start with a scoped parallel loop over disjoint data for compute and a bounded group of workers with single-owner messages for services. Keep implicit global executors, public atomics, unrestricted shared mutation, detached tasks and general async functions out of the first concurrency experiment.

## What a task group promises

A parent opens a scope with explicit thread, queue, byte and time budgets. It starts named child functions with owned inputs. Declare the entire child set, queue topology and role assignments before launch. The runtime checks available capacity before evaluating any move, then stages all inputs and worker reservations behind a common start barrier. A child sees only its parameters, restricted endpoints and a cancellation capability. The parent alone can reclaim the group after the quiescence test below. An external supervisor may observe an unresolved group. It cannot free it. Waiting is part of the cost. A scope cannot guarantee a time bound on uncooperative work.

| State | Event | Action and next state |
|---|---|---|
| Opening | All participants ready | Publish staged arguments, open the barrier once and enter running. No later admission. |
| Opening | Admission fails, parent fails or cancellation wins before launch | Keep the barrier closed to user work. Wake staged workers to exit, retire unused roles and join all started workers. Preflight failure leaves inputs live. After staging, return the tuple once, then apply the quiescence test. |
| Running, draining or stopping | One child finishes | Follow [task cleanup phases](resources.md). Release critical guards, publish any fatal stop, retire roles and wake waiters, then complete remaining cleanup and publish its result. Do not wait for siblings before retirement. |
| Running | Parent body succeeds | After nonblocking guard release enter draining, settle the parent's operations, retire its roles, finish its cleanup and collect. A stop may still intervene. |
| Running or draining | Parent fails or cancels, deadline expires or a child reports a fatal error | Enter stopping once. Deny new transfers, mark cancellation, wake blocked operations and claim queued disposal. Other tasks retain pending acknowledgements and result storage. |
| Draining or stopping | Last child exits | Wake the parent. Keep all unclaimed outcomes, notifications and disposal records live. After work settlement the parent seals the outcome under the lock. |
| Sealed | Late alarm, then timer and notification retirement | Acknowledge the alarm without changing the outcome. The parent's final quiescence test permits collection and entry to joined. |
| Stopping | Child ignores cancellation | Remain unresolved. Emit the last progress site and wait graph. Do not reuse its memory or synthesize a successful join. |
| Any live state | Trap | Abort the isolation domain. Only a supervisor outside it may attempt recovery. |
| Joined | Late notification | Reject by non-reused identity in an outer registry. A late callback cannot dereference reclaimed group storage. |

Staging is restricted to an already evaluated tuple of owners whose individual moves cannot fail. The start, cancellation and failure decisions serialize at the barrier. A preflight error is associated with a separate reservation request, before the consuming launch operation. After staging, failure returns the tuple once and never restores the old names. Late errors while stopping are recorded without starting another shutdown. A zero-child scope still needs its parent to leave the body, settle operations, clean up and pass the same exit test.

For a child failure, decide whether to stop the group before any potentially blocking cleanup. A newly discovered fatal cleanup error also requests stop. Cancellation never interrupts managed cleanup itself. A fatal group error is a child result classified by the scope interface as terminal. Domain errors, such as a rejected request, can be returned as ordinary data. On competing failures keep a bounded summary in child creation order, marking the actual first observed event separately. Cancellation never erases an earlier failure. Return an owned result only if the caller receives it, otherwise dispose of it. A worker that is stuck inside a blocking foreign call needs isolation or a cancellable adapter. There is no safe forced thread kill in this design.

### Parent collection and quiescence

A stop closes permission to create transfers. It does not certify that any participant has taken a failed send back. If the parent is blocked sending A when a child fails, the failure wakes the parent and keeps A reserved. Even after the last child exits, the parent must take and release or transfer A. It then leaves the body and follows the [exit phases](resources.md). To avoid a circular wait, a participant settles already completed or failed calls before its terminal acknowledgement. Coordination cleanup may never depend on a sibling that needs a retired role.

The parent closes admission of new work, joins every started native worker outside the lock, claims or disposes of each result exactly once and waits for detached disposal and worker acknowledgements. It then seals the logical result under the lock, closes registration of new references, disarms the timer and waits outside the lock for remaining notifications to retire. **Quiescent** means the parent body and cleanup are done, all starts and worker joins accounted for, no live roles, queued items, unclaimed return owners, callbacks, waiters, pending acknowledgements, disposal claims or references to group storage, apart from the parent's final reclamation right. A transfer to a separately supervised recovery owner can discharge a group claim only if it retains no group storage. An unsuccessful quiescence check leaves storage live. A native join alone never certifies this condition.

**What counts as joining a native worker?** A report that the worker body returned is insufficient. An adapter must identify any thread-local destructors, queued finalizers or foreign callbacks that can still reach the group. Require full native termination for dedicated workers plus the separate resource and notification checks. Do not place group obligations in thread-local storage that survives a task. For any future reusable pool, establish a distinct task-retirement boundary with explicit cleanup and no remaining access from the live worker before reusing the slot. A finalizer that needs the parent to progress while the parent is blocked in join can deadlock. Move that obligation to an independent supervisor before joining or reject the adapter. The [native control](baselines.md) distinguishes scope exit from destructor completion.

### Who notices a deadline?

Each timed group pre-reserves a monotonic alarm serviced independently of the worker and parent execution slots. The alarm acquires the group lock and requests stop, including when every participant is asleep. A stalled timer service is a runtime failure. Wait on a protected predicate in a loop, including after a timed or spurious wakeup. The [POSIX condition-wait specification](https://man7.org/linux/man-pages/man3/pthread_cond_wait.3p.html) describes why waking alone is insufficient.

Under the group lock, sample the same monotonic clock immediately at the decision for launch, transfer or terminal success. This sample defines the logical decision time. If no earlier stop won and `now >= deadline`, stop wins **before** the proposed success. A committed transfer before that point stands. Record the first stop cause and append late failures until sealing. The parent seals only after every potentially outcome-changing worker and cleanup operation is accounted for. A successful seal sampled at 9 for deadline 10 stands if the alarm arrives at 10 before timer retirement. The alarm only acknowledges retirement in the sealed state. If it takes the lock first at 10, the group stops. The deadline measures logical completion. Report later timer drain and physical return time separately. The lock holder may not make a blocking call. Require representable deadlines, bounded critical sections and a progressing timer for eventual observation. This is cooperative time control. It supplies no hard upper bound on cleanup or foreign work.

Test two participants each waiting for a message the other has yet to send. With both producers still open and the parent joining, advance the injected clock to the deadline without a queue event. Require one stop, wakeups, no later successful transfer and either accountable collection or an explicit unresolved state. Separately pause an awakened parent, finish all children and check that reclamation is still blocked.

## Transport and ordering

Use positive-capacity, typed FIFO channels with fixed producer and consumer roles. The scope owns each channel. Endpoints are restricted, non-copyable roles handed out only at creation. They cannot travel inside payloads. Multiple producers may target one receiver through distinct roles. Explicit admission limits cover pending senders, reserved result slots and queue contents.

A value is transferable only if all fields are transferable and its backing allocator and destruction policy allow cross-thread release. Numbers and fully owned buffers can qualify. A file view, borrowed slice, task-local allocation, pool access capability, device token or UI-thread-bound object cannot. A checked key alone can travel as inert data.

### A send racing cancellation

| Last event before the decision | Who owns the frame? | Required outcome |
|---|---|---|
| Sender submits to a full queue | Pending operation | Wait with cancellation enabled, or immediately return the owner on a nonblocking full result. |
| Cancel or close wins before enqueue | Sender receives the owner back in a failure result | Release or reuse it exactly once. Receiver cannot observe it. |
| Enqueue commits first | Queue | Return sent, even if cancellation is seen immediately afterward. Sender never retries this transfer blindly. |
| Dequeue commits | Receiver | A later cancellation is handled by the receiver's cleanup. |
| Receiver disappears with queued frames | Scope under the group lock | Reject future sends, wake pending operations with their owners, detach queued items for disposal outside the lock. |

Initially protect all group queues, stop state, endpoint retirement, waiter registration and transfer decisions with one group lock. Linearize stop, close, enqueue, dequeue, failure return and disposal claims under it. Check the predicate and register the waiter atomically with releasing that lock. Reacquire and recheck after waking. Detach each cleanup claim exactly once. Run user-independent disposal and joins outside the lock. Reject operations carrying the `wait` effect under a scoped guard, including calls through wrappers. Never sleep or execute a foreign callback while holding the runtime lock. A normal acquisition can contend and carries `wait` even for a queue operation that never waits for capacity. A true nonblocking variant needs one bounded try-acquire, bounded local work and release, and a distinct busy outcome returning the moved owner. No retry loop, implicit allocation or deferred blocking cleanup is allowed on a marked path.

Each transition has one indivisible ownership change. A waiting send holds an owned payload and a runtime reservation. A waiting receive reserves a result slot only. Ordinary mutable loans cannot survive suspension. A send confirmation means the queue accepted a value. It says nothing about durable processing. A service still needs its own request IDs and acknowledgement policy.

When the last producer retires, the receiver drains queued values then observes end-of-stream. Cancellation instead stops new transfers and selects the disposal path for unclaimed items. After the stop decision a dequeue cannot newly succeed. A blocked receiver wakes with cancellation. A notification or spurious wakeup always rechecks the protected predicate.

### Memory model to formalize

1. Program order within one task is sequenced. Successful start publishes initial state before the child's first action. Child completion publishes writes before the corresponding join returns.
2. Releasing the group lock publishes protected writes to the next successful acquisition. An enqueue publishes all prior writes to the matching successful dequeue or disposal claim. Publishing a failure result likewise precedes the caller taking the returned owner. A final close publishes to observation of the drained end state. Scope cancellation publishes the stop decision to a task that observes it. Specify the synchronized operations in each backend, including failed and wakeup paths.
3. The transitive closure of per-task program order and the specific synchronizes-with edges above defines happens-before. Require this relation to be acyclic. Two ordinary accesses in different tasks conflict when they overlap the same memory and at least one writes, ends a lifetime or reuses the storage. Every such pair must be ordered. An unrelated notification, clock observation or scheduling order supplies no publication edge. Reject unsafe sharing through task inputs, callbacks, capabilities or globals. Runtime internals must separately establish the synchronization they promise.
4. Target sequentially consistent observations for safe, data-race-free code. This is a proof goal. A legal schedule can still reorder independent events. No promise of fairness, determinism, deadlock freedom or bounded latency follows.

The [Go memory model](https://go.dev/ref/mem) is a reference for publication edges and [Go pipelines](https://go.dev/blog/pipelines) for blocked senders. [Rust scoped threads](https://doc.rust-lang.org/std/thread/fn.scope.html) give a joining precedent. PePoLa starts more restrictively by omitting general captured borrows.

## Parallel compute

A reviewed partition operation temporarily consumes exclusive access to an entire array. It creates nonoverlapping index ranges with one private output owner per child. No raw subview is sent by user code. The first version may transfer whole owned chunks, then reassemble in range order. A zero-copy partition is a later trusted primitive with a proof of disjointness, lifetime and rejoin on every exit. Empty input spawns no workers. More workers than items must not duplicate work.

For an integer example, split [3, 1, 4, 1, 5] at positions 2 and 4. Child sums 4, 5 and 5 combine to 14 in chunk order, even if the third child finishes first. With checked arithmetic, a different grouping can change which operation traps. Specify the reduction tree and failure order per operation. Floating-point reductions require a separate numerical contract.

**Scheduler rule.** Start with a bounded set of dedicated blocking workers for channel tasks. Reject a group if its simultaneous blocking roles cannot obtain execution slots. A pool that schedules producers first and fills every thread with blocked sends can starve consumers forever. Separate a compute pool that cannot block on these queues. Measure thread stacks and oversubscription before adding a multiplexed executor. Admission, blocking dispatch and join belong outside a no-wait compute kernel. Charge all of them to the enclosing job or frame when reporting latency.

## Debugging by cause

A diagnosis should answer what is blocked, who can wake it and who still owns the bytes. Preserve a source map from tree paths to executable locations, including generated cleanup edges. A debug request yields a bounded record of scope and task identities, worker, last progress location, queue occupancy and capacity, outstanding owners, wait targets, cancellation reason and recent event IDs. Include the exact build and policy IDs. Payloads are redacted by default.

For a frozen pipeline, inspect one snapshot before changing the program.

| Task | Observation | Next check |
|---|---|---|
| Reader | Waiting to send to full queue Q, owns frame 18 pending admission | Find Q's consumer and its last state. |
| Decoder | Exited on malformed frame 11 | Check that retirement closed the receiver role and woke senders. |
| Parent | Joining Reader, cancellation already recorded | Compare event order for receiver retirement, wake, owner return and join. |

If the decoder retired before the sender slept, a lost wakeup is plausible. Test that schedule and the reverse. A logger that shows only “timeout” cannot distinguish this bug from a worker still doing useful work.

### Trace versus replay

The reference runner may offer single-scheduler replay under a fixed target model. Record initial state, scheduler choices, external read values, clock and randomness, allocation failures, cancellation points, event order and build identity. A replay substitutes recorded effects and forbids real writes. An unrecorded input, foreign call, divergent event, redacted required value or truncated buffer must end with an explicit incomplete verdict. Never replay a live transaction.

Native threads, interrupts and GPU completion are observation-only until a stronger recorder is validated. A replayable simulation does not establish a hardware timing property. [The rr paper](https://www.usenix.org/conference/atc17/technical-sessions/presentation/ocallahan) is useful precisely because the environment and nondeterminism matter. Use [Go-style profiling and tracing](https://go.dev/doc/diagnostics) for live investigation, and measure the observer effect with tracing disabled and enabled.
