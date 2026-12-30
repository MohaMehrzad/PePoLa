# Practical reference points for the toolchain

[Systems controls](controls.md) · [Targets](targets.md) · [Decision protocol](validation.md) · [Evidence files](evidence.md)

**Historical comparison.** Which cleanup paths actually ran? Could a runtime identify a blocked participant? How long did an ordinary edit take to yield a checked result? Each observation here came from an existing language under recorded conditions. Keep them separate from [0.2.2 timings](../HARDENING.md#iteration-and-agent-usability) and [Phase 4D](phase-4d.md#first-blind-comparison). An open-session check excludes discovery, test writing, retries and code review.

## Rust · Destructor counts and a cycle

The control used Rust 1.92.0, edition 2021, with optimization levels 0 and 3. A test owner increments a shared counter in [Drop](https://doc.rust-lang.org/std/ops/trait.Drop.html). No unsafe application code was needed. Both builds produced the same observations.

| Step | Cumulative owner drops | What distinguishes the path |
|---|---:|---|
| Move an owner to a new binding and drop that binding | 1 | Moving did not release the original and the new binding separately. |
| Acquire two locals and return an error value | 3 | Both locals were released on this ordinary error path. |
| Pass a boxed test owner to [forget](https://doc.rust-lang.org/std/mem/fn.forget.html) | 3 | No destructor ran for that owner. |
| Give two [reference-counted](https://doc.rust-lang.org/std/rc/struct.Rc.html) nodes strong edges to each other, leave their lexical scope | 3 | A weak observation still upgraded. Neither member had been released. |
| Break the cycle using the observer | 5 | Both test members dropped and the weak observer stopped upgrading. |
| Acquire and drop one million further ordinary test values | 1,000,005 | The forgotten object still had no cleanup event. |

This is a destructor count with a deliberately omitted release in a short-lived process. The final loop does not imply one million heap allocations. No allocator high-water mark, resident-set recovery or general leak property was tested. The ownership proposal must separately address language-level forgetting, owner cycles, retained caches, device quarantine, failed cleanup, double release and nontermination.

**A diagnosis that leads to an edit.** In a separate vector test, an element was borrowed on line 3, the vector was extended on line 4, and the borrowed value was read on line 5. Both builds rejected the program with [E0502](https://doc.rust-lang.org/error_codes/E0502.html). The diagnostic identified the later use, the previous loan and the intervening mutation. Reading the byte by value first instead passed both builds and printed 1. For PePoLa keep those three related locations in an ownership diagnostic even when the primary span is only the mutation.

### Ownership with real senders

A second Rust 1.92.0 control used two scoped worker threads, a three-party [barrier](https://doc.rust-lang.org/std/sync/struct.Barrier.html), a [synchronous channel](https://doc.rust-lang.org/std/sync/mpsc/fn.sync_channel.html) with capacity one, and a distinct destructor counter per message. No unsafe application code. Each sender made exactly one [try_send](https://doc.rust-lang.org/std/sync/mpsc/struct.SyncSender.html#method.try_send). The parent waited for both handles before receiving. One message had to be queued and the other returned as full.

1. After both joins, require the two counts to be 0 and 0. Joining the children does not discharge either owner.
2. Receive and drop the queued message. Require only its own count to become 1.
3. Drop the receiver. Retry the returned message. Require disconnection and recover the same owner. Drop the sender and verify the second message is still live.
4. Explicitly release that final owner. Require 1 and 1 for the two identities. A second release fails the counter check.

Both unoptimized and optimized builds passed 256 trials each. Identity 1 won every unoptimized trial and 245 of 256 optimized trials. Both outcomes occurred overall, with very uneven coverage. These 512 trials exercised real ownership transfers and failures. They supply no estimate of scheduler fairness, wait-free behavior or general termination. The [finite channel model](checks.md) explores different cases, including shutdown.

### Thread-local cleanup after apparent completion

An independent fixture installed one thread-local owner per scoped child. Its destructor marked entry, then waited for a parent signal or a 50 ms test cutoff. The parent signalled only **after** returning from the scope. Alternate whether the parent explicitly joined the child inside that scope. Track state with sequentially consistent atomics. Record the state immediately after return, before signalling and after the destructor's last observation. The time bound exists solely to prevent a permanent wait in this deliberately circular arrangement.

| Path | Trials across two builds | Immediately after scope return | Final recorded phase |
|---|---:|---|---|
| Automatic scope completion | 32 | In the destructor in all 32 | All 32 observed the parent signal |
| Explicit handle join | 32 | Cutoff already reached in all 32 | All 32 recorded no signal before cutoff |

The current [scope documentation](https://doc.rust-lang.org/std/thread/fn.scope.html) distinguishes completion of the body from thread-local destruction. The [explicit join documentation](https://doc.rust-lang.org/std/thread/struct.ScopedJoinHandle.html#method.join) describes the stronger wait. The installed 1.92.0 pages used less specific wording. The table reports local observations on that installed compiler. The final phase indicates the last event inside the test destructor. It cannot certify all possible native cleanup.

**Implication for T.** Reclaim only after the [full quiescence check](parallel.md). A simple switch to waiting longer can turn early reclamation into a deadlock when cleanup needs the waiting parent. A real adapter must eliminate that dependency. Do not extrapolate to a language guarantee or assume that arbitrary thread-local cleanup will run on abort.

## Go · A wait location is only the beginning

The control used Go 1.26.0 on darwin/arm64, four logical execution slots, CGO disabled. A queue of capacity one already contained 17. A sender tried to send 18. A bounded observer used [runtime.Stack](https://pkg.go.dev/runtime#Stack) with all goroutines enabled and required the named worker and wait state together. It rejected a full trace buffer and timed out if no matching state appeared in two seconds.

In 30 separate processes the ordinary sender was observed in `chan send`. Draining yielded 17 then 18. A second sender used a selectable cancellation path on the emptied and refilled queue. The observed worker was in `select`. Cancelling while capacity was unavailable returned 18 to the caller and left 17 queued. Neither branch lost the pending value in these cases.

Names in a runtime stack are version-specific observations. We did not measure real agent diagnosis time. The causal contract for PePoLa should record a stable wait code, operation identity, queue occupancy, cancellation generation and the current holder of the message. Capture values only when authorized. An observed stack alone cannot prove that an arbitrary schedule makes progress.

## Python and Go · Time to a checked result

**Question.** What changes when the edit is new, the process is cold or another workload just ran? The observations below are specific to one arm64 Mac running macOS 27.2.1, Python 3.14.2 and Go 1.26.0. The workload is small. There is no server, UI, network, source analyzer or project discovery. It is narrower than the [proposed latency test](validation.md).

**Fixture.** Generate 256 functions numbered 000 to 255. Function zero returns zero. Each other function calls the function at floor((index − 1)/2) with the same input and adds one, with unsigned 32-bit behavior. Python uses a mask and Go uses uint32. Only the increment in function 255 changes to k. Restore the source with k = 1 outside each measurement, without rebuilding it. Start the [nanosecond timer](https://docs.python.org/3.14/library/time.html#time.perf_counter_ns) before writing a complete precomputed source file. Stop after verifying the process status, empty standard error and exact standard output, including its line ending. Require `7 + k` from function 255 and **7** from its unchanged neighbor, each called with zero. Output for a different increment fails. A stale answer for the same increment can still pass. Within blocks there were 132 adjacent pairs of revisits in the mixed run and 148 in the follow-up. The checks establish visible output. A future revision-aware service must additionally attest which request produced it.

### Mixed run

Launch [isolated Python](https://docs.python.org/3.14/using/cmdline.html) with `-I -B` or [go run](https://pkg.go.dev/cmd/go) with `-trimpath`, a private build cache, `GOMAXPROCS=4`, local toolchain and `CGO_ENABLED=0`. The original plan's “CGO_DISABLED” described the intended condition. The actual variable was `CGO_ENABLED`. A fresh process can reuse build artifacts. The Go command includes build checks, linking when required, launch and execution.

Prime each with k = 1 and 2. Use 30 blocks with three additional warmup pairs per block at 1, 2 and 1,100 plus the zero-based block number. Each measured block contains ten distinct new increments and ten revisits of k = 2. The 300 new values are 3 through 302. Balance first arm five times each per condition per block and shuffle the 20 pairs with seed 118043. Exclude the four priming and 180 warmup measurements. No retries or dropped measured outcomes.

| Process and edit | p50 ms | p95 ms | Max ms | Range of block medians in ms |
|---|---:|---:|---:|---:|
| Python, new | 28.519 | 41.126 | 48.620 | 16.616–39.917 |
| Python, revisit | 17.075 | 39.012 | 41.350 | 15.171–18.418 |
| Go, new | 491.131 | 558.073 | 742.992 | 476.496–511.727 |
| Go, revisit | 39.435 | 66.008 | 76.783 | 35.994–44.254 |

The mixing mattered. For new edits Python's median was 17.056 ms when first and 38.434 ms when second in the pair. The matching Go medians were 494.637 ms when first and 489.3055 ms when second. These are order associations. The measurements do not establish a mechanism such as power management or contention.

### Follow-up without Go

After seeing that split, repeat the balanced design using seed 200912, with 180 warmup measurements and no initial priming run. Compare a fresh Python process to the same language in a resident isolated interpreter. The resident path writes and rereads the file, recompiles the full source, executes it in a new namespace, captures both streams and validates them. It does not cache the changed program. Process isolation and startup are different across the two arms.

| Python path and edit | p50 ms | p95 ms | Max ms | Range of block medians in ms |
|---|---:|---:|---:|---:|
| Fresh, new | 16.358 | 17.096 | 19.615 | 16.140–16.658 |
| Fresh, revisit | 16.368 | 17.184 | 19.182 | 16.128–16.690 |
| Resident, new | 2.219 | 2.610 | 4.241 | 2.104–2.312 |
| Resident, revisit | 2.218 | 2.522 | 4.112 | 2.121–2.291 |

**Reading the tables.** Each row has 300 successful observations. Order statistics are ranks 150, 285 and 300 in ascending order. A block median uses rank 5 of ten. The two runs totaled 2,400 measured outcomes and 364 priming or warmup observations. Blocks share machine and cache state. They are not independent installations or fresh sessions. No model inference ran during the timed series. Clock frequency, ambient load and thermal state were uncontrolled. The [observations](../PePoLa-observations.txt) retain each paired measurement in nanoseconds.

**Design implication.** Budget startup, checking, code generation and test execution separately. Include deliberately wrong edits and stale-cache hazards. Existing PePoLa measurements compare versions on a bounded program. Only a matched end-to-end comparison could establish a practical iteration advantage.
