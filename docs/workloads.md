# Can the same language serve all six domains?

[Profiles](targets.md) · [Verification protocol](validation.md) · [Roadmap](roadmap.md)

**Six design workloads.** The [control results](controls.md) used emulated C, SQLite, real process exits, numerical experiments and finite-state analysis. The [0.2.2 examples](../README.md#working-examples) run bounded computations on Apple silicon macOS and Intel Windows. None of these observations establishes a complete application. The budgets below are proposed experiment settings.

## What is shared

| Domain | First unit of agent work | Additional facilities before a real product |
|---|---|---|
| Bounded frame processing (E1) | Validate a byte frame and update a counter | Host input, bounded buffering, error reporting and recovery |
| Backend | Decide and apply one authorized transfer | Networking, deadlines, durable storage, bounded workers, telemetry |
| Infrastructure | Compute a valid execution order | Process and file capabilities, platform adapters, cancellation, reproducible packaging |
| Application | Update a versioned view model | Persistent state, broader collections, accessibility, localization, native UI bindings and lifecycle |
| 3D | Classify a point against a box | Numeric profiles, vector math, memory layout, graphics calls, GPU completion |
| Game | Advance a deterministic tick | Fixed-step engine loop, audio, input, resource streaming and replay |

[Phase 4D](phase-4d.md) used one two-file repair format. The wider exploratory pilot proposes three unseen families per skill and domain. Use these six public contracts to identify risks, then create independent problems. Exclude earlier tasks and their close variants. Phase 7 needs actual platform integration for each claimed application.

### E1 · Embedded frame decoder

Use a byte-counted message with one length byte L, L payload bytes and one byte equal to the payload sum modulo 256. Permit L from 0 to 32. Supply frame boundaries externally. This checksum is a simple test fixture. The decoder reports invalid length before checking the checksum and updates the accepted count only for a valid frame.

| Input bytes, decimal | Expected |
|---|---|
| [0, 0] | Accepted empty payload |
| [2, 255, 2, 1] | Accepted, modular carry exercised |
| [2, 255, 2, 2] | Bad checksum |
| [2, 255, 1] or [33] | Bad length |
| Empty input | Bad length, no read past end |

Repeat these six frames, in table order with the two bad lengths separate, 10,000 times. Expect 20,000 accepted, 10,000 checksum failures and 30,000 length failures. Test interrupted input and overflow of the receive ring separately. Overflow must become an event. Never silently count a truncated frame as valid.

**Test the maximum independently.** Outside the repeated block, supply `[32] + 33 zero bytes` and `[33] + 34 zero bytes`. Both have a correct payload sum and exact declared size. Accept only the first. A truncated `[33]` alone misses an absent ceiling. Also check `[0]` and `[0,0,0]` as bad length, `[0,1]` as bad checksum, and 32 bytes of 255 followed by 224 as a valid payload and checksum after the length byte. A corrupt size takes priority even with a bad checksum. The stream counter belongs to the driver. Use checked u32 counters and return an explicit exhaustion event before a counter would overflow.

**Active mapping.** The [native frame program](../examples/frame.pep) uses a bounded buffer and a separate original length. Both computers run a [decoder suite](../verification/README.md#native-computers). Measure memory, failure behavior and throughput on those computers under equivalent checks. The E1 name preserves the original embedded problem. Its 64 KiB flash and 32 KiB SRAM slice, startup, interrupt and ring-overflow considerations describe the historical [emulation controls](controls.md). Physical boards are outside the product roadmap.

### B1 · Backend ledger with retries

One authorized principal and partition own two different accounts initially A = 100 and B = 40. Use positive u32 amounts, checked before subtraction and addition. In this test only A to B is allowed. Normalize direction, account IDs and amount into a request payload. Scope each request ID by principal and partition. In one serialized transaction check previous ID and payload, validate balances, then store either the committed balances with their success receipt or a durable business refusal with no balance change. Conflicting ID reuse returns conflict without altering the previous receipt.

**Boundary cases.** Reject zero, negative and out-of-range input before reserving a request. For a decimal-text test adapter require canonical positive ASCII decimal with no leading zero. An invalid request must leave its ID available for the next valid request. Distinguish insufficient funds from destination capacity. If both fail, give insufficient funds priority. Persist the chosen business refusal. Independently compare both balances, direction and amount on every attempt. Checking only conservation misses a reverse posting caused by a negative amount.

Submit `t1` for 30. Lose its reply after commit. Retry the same request, then change 30 to 31 under the same ID. Expect the prior success, then conflict. Submit `t2` for 90. Expect insufficient funds. Restart, retry all three in the same order, and demand the original success, conflict and refusal. Require A = 70, B = 70, **one committed transfer**, two terminal ID records and no extra posting. Kill separate fresh runs between debit and credit, after both, after receipt but before commit, and after commit before acknowledgement. Each pre-commit interruption must expose the original state upon recovery. Reset to A = 100, B = 40 for each concurrent pair spending 80 each. For identical IDs require a single posting and one success record returned twice. With different IDs require one posting and two records, success and refusal. Either order ends at A = 20, B = 120.

Scale to 100,000 accounts across independently owned partitions. Initially restrict transfers to one partition. Generate a fixed corpus of 70% reads and 30% transfer requests including duplicate IDs and insufficient funds. Specify the order per partition. Use a bounded client ramp, a steady 60-second window, a burst and a shutdown during writes. Freeze offered load before comparison. Record completed work, rejected overload, queue delay, end-to-end p50 and p99, high-water bytes and lost acknowledgements. Report offered, completed, successful, refused, conflicted, rejected, timed-out and unresolved counts. Define throughput as completed responses received in the timed window per second, split by outcome. Separate unique committed transfers per second from duplicate replies. Give each transport attempt its own ID linked to its logical operation ID. At cutoff assign one mutually exclusive transport disposition per attempt. For responses that arrived, record business outcome separately. Link later replies without changing the frozen window. Three attempts for `t1` remain three records even when they correspond to one posting.

Match durability, serialization, persistence and connection reuse. A memory-only variant needs its own label. Compare Go, Rust, C, Zig and Python services only for the same guarantees. Failure to recover after a committed write is a functional failure regardless of throughput. Cross-partition transactions require a separate protocol.

### I1 · Infrastructure build graph

A precedes B and C. Both precede D. The only legal finish lists for a sequential schedule are ABCD and ACBD. An independent canonical topological traversal always selects the lexically smallest ready ID, irrespective of worker completion. Publish the UTF-8 bytes `A\nB\nC\nD\n` with LF for each escape. Add D → A in a fresh copy and reject the cycle before scheduling or side effects. Separately supply a malformed manifest and reject it before dispatch. Restore the original acyclic graph before failing C, and verify D never starts.

**Discriminating case.** Use A → B and an independent C. A and C are initially ready. Once A finishes, choose between B and C again. Require `A\nB\nC\n`. Sorting each layer once produces `A\nC\nB\n`, a legal finish order that violates the publication rule. Keep the canonical traversal independent of the actual worker schedule.

Reset once more for each publication test. Begin with `old\n`. Stage a complete file in the destination directory before a single documented atomic replacement. Cancellation before that decision preserves the old bytes. After it, the new bytes must remain visible even when the acknowledgement is lost. On ordinary cancellation remove private staging files. After a crash, identify and reclaim only abandoned files that belong to this publication after excluding a live writer. Atomic visibility and post-power-loss durability need separate evidence.

For 125 independent diamonds, number the A, B, C and D layers 0–124, 125–249, 250–374 and 375–499, pairing equal offsets. Use zero-padded three-digit IDs. Each depends only on the corresponding predecessors. The canonical order is 000 through 499. Separately stress 500 nodes with a fixed 10,000-file corpus and a 2 GiB byte budget for the corpus. Inject corrupt lines, missing files, duplicate IDs and denied permissions. Use synthetic files in isolated storage. Trigger cancellation at a named publication event and separately under timed load. Check the manifest, exit outcome, leftover temporary files, maximum live descriptors, worker shutdown, artifact size and wall time. Pin storage medium and cache state. Compare the five hosted languages on equivalent output and failure semantics. Treat filesystem atomicity and power-loss durability as different tests.

### APP1 · Local-first application

Start with a note containing “red”, revision 1 and no displayed search result. Use immutable note ID, revision and distinct one-use request IDs. Run eight events per note in order.

| Event | Action | Required state after the event |
|---:|---|---|
| 1 | Queue A and B against revision 1 | Red, revision 1, empty result |
| 2 | Edit to “blue” | Blue, revision 2, empty result |
| 3 | Deliver A | Stale, unchanged |
| 4 | Undo | Red, **revision 3**, empty result |
| 5 | Queue C against revision 3 | Red, revision 3, empty result |
| 6 | Deliver C | Applied, display C |
| 7 | Deliver B from revision 1 | Stale even though the text matches, keep C |
| 8 | Deliver C again | Duplicate, keep C, no second notification |

Each search label is its response marker. Require at most one result application per issued key. Deny unknown and mismatched request IDs. Content equality alone fails event 7. Dropping every result fails event 6.

Start 100,000 synthetic notes with IDs 0 through 99,999. Apply all eight events to each ID 0 through 624 in ascending order, for 5,000 events. Require 625 applied, 1,250 stale and 625 duplicate deliveries and 99,375 unchanged notes. Separately test bounded undo history, invalid UTF-8 at import, multi-script text and cancellation of outstanding work. Compare a serialized state oracle after each event, live allocation count after eviction, input-to-state latency and the complete edit-to-test time over ten prescribed changes. Use a proposed 256 MiB limit for the headless state engine. Compare like-for-like storage and indexing. Measure real accessibility, rendering, native event routing and frame delivery separately for each toolkit and platform. A headless result cannot certify a usable app.

### D1 · 3D visibility and GPU lifetime

For an axis-aligned closed box with minima [0, 0, 0] and maxima [2, 2, 2], [2, 1, 0] is inside and [3, 1, 0] is outside. Inverted bounds are invalid. Reject nonfinite input at the future floating-point boundary. Translate by [10, −6, 4]. Require [12, −5, 4] inside and [13, −5, 4] outside. Signed zeros are equal for all fixture comparisons.

**Ray test.** Use double-sided closed triangles with vertices (0,0,5), (2,0,5), (0,2,5) for ID 11 and (2,0,5), (2,2,5), (0,2,5) for ID 7. ID 3 copies triangle 11 at z = 9. Shoot unit +Z rays. Pick the smallest nonnegative distance, breaking exact ties by lowest ID. Input order cannot decide the answer.

| Origin | Hit ID | Distance |
|---|---:|---:|
| (1,1,0) | 7 | 5 |
| (0.5,0.5,0) | 11 | 5 |
| (3,1,0) | Miss | — |
| (−0,0,0) | 11 | 5 |
| (0.5,0.5,6) | 3 | 3 |

**Fixed visibility corpus.** Put 500 columns by 200 rows of nonoverlapping right triangles on a four-unit grid. For column c and row r, ID = 500r + c. The first vertex is (4c,4r,1 + ID mod 31). The other two add (2,0,0) and (0,2,0). Use a 1,920 × 1,080 orthographic viewport, one world unit per pixel, no rotation or face culling. For camera k = 0…99 take origin (8(k mod 10),4 floor(k/10),0). Shoot +Z through each half-integer pixel center, positive x and y, depth interval [1,31] inclusive. A visible object has at least one covered sample. Use closed edges for this ray oracle. A raster pipeline's shared-edge conventions require a separately matched test.

Exactly three centers per visible triangle lie inside. The column must be in [2(k mod 10),2(k mod 10) + 480), the row at least floor(k/10). Expect 480 × (200 − floor(k/10)) IDs at their specified depths per camera. These integer and half-integer inputs use exact ID and distance comparisons, with zero tolerance. Freeze new tolerances against a high-precision reference before adding oblique geometry, occlusion or nonrepresentable coordinates.

Measure CPU culling, upload, GPU time and synchronization separately. Run one case that deletes an object while its old buffer is in flight. The old asset cannot be reused until the matching completion signal. See the [Vulkan synchronization model](https://raw.githubusercontent.com/KhronosGroup/Vulkan-Docs/v1.3.296/chapters/synchronization.adoc).

Compare CPU kernels with C, Rust and Zig on the same data layout and instruction features. Treat Python plus a native array library as a separate implementation. For GPU runs use the same device, shaders, driver, pipeline cache and presentation settings. Do not attribute shader changes to the host language.

### G1 · Deterministic 60 Hz simulation

Start an entity at integer position 10 with velocity 2. On each tick update velocity by the input, then add velocity to position. Inputs [1, 0, −2] produce positions [13, 16, 17]. Remove the entity after tick 3 and create another in the same slot. Replaying an event with the old identity must fail. This requires signed arithmetic or a defined representation in a later extension.

Use a separate no-removal scale run with dense IDs 0…49,999, signed 64-bit position 10 + ID and velocity 2, and [1, 0, −2] repeated exactly 1,200 times for every entity. No randomness or conflicting writes. For W workers split at floor(j × 50000/W) for j = 0…W. Join outside the nonblocking compute kernel before taking each immutable snapshot. Serialize tick as little-endian u32 followed by all positions in ID order and then all velocities as little-endian signed 64-bit integers. For a stream fingerprint, hash the concatenation of snapshots for ticks 1 through 3,600 in ascending order with SHA-256. Omit tick zero, padding, separators, lengths and any header. This is 800,004 bytes per tick and 2,880,014,400 bytes per run.

After t ticks let k = floor(t/3) and r = t mod 3. The base position is `ID + 10 + 7k − 3k(k−1)/2`. Add 0, 3 − k or 6 − 2k for r = 0, 1 or 2. Velocity is 2 − k plus 0, 1 or 1 respectively. Each complete block starting at k advances by 7 − 3k and reduces velocity by one. At tick 3,600 require position ID − 2,149,790 and velocity −1,198. Compare both fields against the independent formula at every tick, including runs with 1, 2 and 4 workers. On a defined integer profile require matching state on x86-64 and AArch64. Cross-device bit equality for floating-point rendering is a separate, unproven goal.

For a 60 Hz target use the exact window 1,000/60 ms per tick. Report p50, p99, p99.9, maximum, number of overruns, stalled jobs and dynamic allocations after warmup. A fast average hides a missed deadline. Charge dispatch, waits and join to the tick. Separate simulation time from rendering and display pacing. Compare C, Rust, Zig and Go under identical work. Use Python as an iteration reference. Changing behavior during play requires state migration, outstanding-handle checks and rollback at a safe point. Defer live replacement until those checks exist.

## The route beyond demonstrations

A language needs library discovery as much as syntax. For each admitted API supply a stable identity, type and mode signature, effect and capability set, allocation behavior, target support, error cases, cancellation semantics, one ordinary example and one boundary case. Let an agent retrieve these as data under the current revision. Generate platform bindings only from reviewed contracts. A dependency without a reliable ownership contract is restricted to the trusted integration layer.

For ML and data work, start with checked tensor shapes, strides, element types and buffer lifetimes over an existing runtime. Test an empty dimension, a noncontiguous view, product overflow and an asynchronous read after cancellation. Measure host overhead separately from accelerator work. This is an expansion candidate beyond the six primary fixtures.
