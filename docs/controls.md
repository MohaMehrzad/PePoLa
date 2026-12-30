# Which parts have worked on a real machine?

[Workload contracts](workloads.md) · [Core and lifecycle checks](checks.md) · [Evidence files](evidence.md)

**Independent controls, 30 December 2026.** Each experiment asks whether a particular example can run and distinguish a plausible failure. None executes PePoLa. The controls ran locally on Apple M4 Pro, arm64, macOS 27.2.1. CPU emulation used models of other instruction sets. Repeated tests establish agreement on these inputs. They cannot certify an entire platform.

**Current scope.** The original embedded label below identifies the experiment. For the [working native program](../examples/frame.pep) use the [two-computer receipts](../verification/README.md#native-computers). Apple silicon macOS and Intel Windows are the active targets. [Phase 4D](phase-4d.md) uses these public failures to design independent checks and excludes their answers from the blind study. A successful control in another language never counts as an implemented application.

| Case | Direct observation | An apparently successful implementation still fails if… |
|---|---|---|
| E1 · Embedded | C on two emulated targets agreed on 11,276 rows per reserved layout. Both links caught a one-byte overlap. | It omits the payload ceiling, needs an unseen runtime helper or loses events on real hardware. |
| B1 · Backend | Four process-exit placements recovered. All 24 pairs of writers left balances 20 and 120. | A restart forgets the original ID or a second writer checks a stale balance. |
| I1 · Infrastructure | Both legal graph orders identified. Old and new versions appeared on opposite sides of replacement. | The cycle blocks other test paths or cleanup removes a valid published file. |
| APP1 · Applications | 5,000 events on a 100,000-note fixture matched their expected dispositions. | The app drops every reply, accepts an old revision after undo or applies a duplicate. |
| D1 · 3D | 10 million object and camera pairs checked. Exactly 9,384,000 were visible. | It assumes coordinates start at zero, changes the winner of a tie or frees a resource still in flight. |
| G1 · Games | Three complete runs with matching digests and per-tick mathematical checks. | The same incorrect world is reproduced perfectly at every worker count. |

## E1 · From the paper contract to two control images

A physical driver would supply a frame length and storage. For this paper contract the trusted caller supplies an initialized `array(u8,34)` containing the first min(n,34) bytes, zero-filled after a short input, plus the **original** length n as u32. Reject lengths unrepresentable in u32 at the boundary. Do not clamp n to 34. A malformed frame may have a valid prefix. The pure function answers 0 for accepted, 1 for checksum failure and 2 for bad length. Driver counters and ring overflow are separate responsibilities.

```text
fn frame(data:array(u8,34),n:u32)->u32!{}=if(lt(n,2),2,if(lt(34,n),2,opt(at(data,0),2,b,let(k,widen(b),if(eq(n,add(k,2)),let(sum,fold(k,i,a,0,opt(at(data,add(i,1)),a,u,add(a,widen(u)))),opt(at(data,add(k,1)),2,c,if(eq(rem(sum,256),widen(c)),0,1))),2)))))
```

The line occupies 255 bytes including LF. It uses full [K](kernel.md), including `fold`, `rem` and array lookup. The numeric agent card alone cannot author it. Two parsing strategies agreed on structure. The following argument checks meaning by hand.

1. If n is below 2 or above 34 return 2. Otherwise the length byte k must satisfy n = k + 2. Widening the byte before adding 2 is essential. This implies k ≤ 32.
2. Fold from 0 over k payload bytes at indices i + 1. Every used index is between 1 and 32. The checksum index is k + 1 = n − 1 ≤ 33. Index zero for the header also fits the fixed array. All three absent lookup arms are unreachable for a well-formed caller.
3. The partial sum after i steps is at most 255i. The final maximum is 8,160. Reduction modulo 256 therefore agrees with byte-sum comparison. Five solver queries found no violation of the size, index, accumulator, remainder and work bounds. The induction relating each step to the source expression remains a review argument.
4. The structural counts for an input of compatible size are 21 through the length comparison, 4 to enter the local binding and initialize the fold, 10 per step, then 14 for checksum lookup and comparison. The exact expression charge is **39 + 10k**, up to **359**. Counts for n < 2, n > 34 and a mismatched length byte are 5, 9 and 22 respectively. At k = 32 a budget of 358 must exhaust before returning the result. No native timing is inferred.

### Independent inputs

Use the six repeated cases and the six distinct checks specified in [E1](workloads.md). Add four rows for each declared length L from 0 through 255. At zero-based payload position j choose the byte (5j + 3L) mod 256. Append a correct sum, then separately flip its low bit, remove it, and append one zero to the correct frame. That gives 1,036 **rows**, counting deliberately repeated values. Derive the expected length decision from actual size and the sliced payload. Derive the checksum decision from whether the difference between the payload sum and received byte is divisible by 256.

For each build the expected totals were **37 accepted, 35 checksum failures and 964 length failures**. The C comparator checks the minimum size, the length ceiling and exact count, then traverses the payload with a 32-bit accumulator. It needs no dynamic allocation. It uses a pointer and length directly, so it also differs from K's padded representation. The caller supplied real length even when storing only a bounded prefix.

### What ran

First, Apple Clang 21.0.0 compiled a freestanding C11 Thumb object for `thumbv7em-none-eabi`, Cortex-M4, soft-float calling convention. The corpus ran at `-O0`, `-Oz` and `-O2`. The instruction sections measured 118, 56 and 146 bytes respectively. These counts exclude image startup and metadata. No unresolved named symbol or text relocation was required. The input ended immediately before an unmapped page. Each call returned to a sentinel with restored stack pointer and checked callee-saved registers at corpus boundaries. The `-Oz` run additionally executed the original 60,000 frames and counted 20,000 accepted, 10,000 bad checksums and 30,000 bad lengths.

**Negative control.** Removing only the maximum-length comparison still passed all six original cases. It accepted the complete 33-byte payload. A truncated frame had hidden the bug. The added case rejected that implementation.

Second, [Zig's C toolchain](https://ziglang.org/learn/overview/) 0.15.2 linked two freestanding C images at `-Oz` using a [linker script](https://lld.llvm.org/ELF/linker_script.html). Both use synthetic flash at `0x08000000` and RAM at `0x20000000`. Budgets are 64 KiB and 32 KiB. Each image has an explicit entry and a fixed 48-byte exchange area in RAM. The host writes length at offset 0, the input at offset 4 and sentinel words at offsets 40 and 44. The test stops after the target writes a verdict and completion marker 90. Reset CPU context for each row and initialize the exchange area. Enforce an instruction ceiling of 5,000 per invocation.

| Image | Startup | Flash extent | What occupied flash |
|---|---|---:|---|
| Cortex-M4 | Read initial SP and Thumb entry from 16 vector words. Verified emulator CPU model 9 before use. | 196 B | 64 B vector table, 98 B instructions, 2 B alignment and 32 B exception index |
| RV32IMAC | Start at image base, set SP and branch to the C entry. Verified the ELF architecture attributes. | 130 B | 12 B startup and 118 B instructions |

[Unicorn](https://www.unicorn-engine.org/docs/tutorial.html) 2.1.4 and pyelftools 0.33 were used for instruction execution and object inspection. The initial M-class mode reported CPU ID 11, Cortex-M33. That configuration failed the precondition and contributed no results. The accepted M4 run selected Thumb plus explicit Cortex-M4. The first stripped link also lacked inspectable symbols and reported a zero ELF entry. Relinking with symbols and explicit entry selection fixed both checks. The final images had no unresolved named symbols. The linked image corpus passed twice with identical load bytes and verdicts. The deepest observed stack write in these images was eight bytes below the initial stack pointer in emulated RAM. That observation does **not** bound total stack use. We counted the loaded flash range including gaps, excluding debug information and file padding.

### Rebuild and challenge the memory map

**Why repeat the test?** The first record kept one verdict array per target. To make repeated runs directly checkable, two new builds per architecture used fresh directories with a shared Zig global cache. The input source, linker script and flags were those of the recorded linked control. Loadable flash bytes matched within each target, including the original image. Full ELF files differed between the fresh paths. The byte claim is limited to the loaded flash image.

**New rows.** Vary the length byte k through 0…255. Construct a 34-byte prefix starting with k, then 32 bytes (k + 31j) mod 256 for j = 0…31. At k ≤ 32 insert the checksum of the first k payload bytes at position k + 1. Otherwise append zero. Supply the first min(n,34) bytes with n taking 0 through 35, 255, 256, 4,294,967,294 and 4,294,967,295. This gives 10,240 rows per run. At n = 0 no header byte is present, so those rows repeat an input. Set other RAM bytes to zero in one build and 165 in the next, then initialize verdict and completion words to all ones. Nonzero fill tests the C control's independence from unused bytes. K's specified input adapter still requires zero padding.

Each fresh build returned 33 accepted frames and 10,207 length failures on the additional rows, and agreed again on all 1,036 original inputs. Memory hooks checked data accesses. The observed non-stack reads stayed within the length word and supplied prefix. Each invocation wrote the verdict then the marker at offsets 40 and 44. The deepest observed stack access remained eight bytes from the top. Repeated builds, padding patterns and rows are **not** independent trials.

**A real layout gap.** The original ELF files had 48 bytes of loadable RAM and no separately reserved stack section. Their `PT_GNU_STACK` headers carried 16,777,216 bytes. The emulator mapped 32 KiB of RAM and used the explicit startup stack pointer. The [ELF loadable segments](https://man7.org/linux/man-pages/man5/elf.5.html) and [stack-size header](https://sourceware.org/binutils/docs/ld/Options.html) describe different things. That header neither allocated 16 MiB in this harness nor protected the top of RAM from growth in static data.

For a separate layout check, reserve the last 1,024 bytes in their own linker region, from `0x20007c00` up to but excluding `0x20008000`. Limit other RAM to 31 KiB. Require the reserve in the ELF memory map with no file payload. Pass `-Wl,-z,stack-size=1024` through Zig's C driver. Check that the header reports 1,024 as well. This 1 KiB is a **test reservation**, with no claim that it suffices on a real board.

| Layout challenge on both architectures | Observed |
|---|---|
| Ordinary data | Separate 48 B exchange area and 1,024 B reserved region. Same flash bytes. |
| Add 31,696 B of test data after the 48 B exchange area | Link succeeds exactly at the 31 KiB boundary. |
| Add one more byte | Both links fail, reporting one byte of overflow and overlap. |
| Replay both corpora on the ordinary reserved layout with fill 172 | Per target, 11,276 responses with 70 accepted, 35 checksum errors, 11,171 length errors. |

The SHA-256 of the one-byte verdicts in original then additional row order is `e35d4c6309f3dd0906463b9e298cc7ee11356346d1df5be9585be7046cacb56f` on both targets. A linker region detects static overlap. It cannot stop a growing runtime stack. Prove or instrument worst-case stack depth, interrupt nesting and handler paths separately. A further instrumented replay kept the highest exclusive input-read offset per row, both overlap diagnostics and per-architecture invalid-read counts. These counts were zero. The memory hooks covered observed emulator data accesses. They cannot establish native behavior on other inputs.

**Evidence limit.** This is a reset-entry exercise in a CPU emulator with a fabricated memory map and no actual peripherals. The interrupt bridge, hardware reset domains, DMA, caches, fault vector coverage, physical traffic, stack reserve, startup RAM initialization for real globals and timing still need an exact board. PePoLa has no emitter or ABI implementation. The results cannot establish that a future emitted image fits.

## B1 · Commit failure and replay

The local control used SQLite 3.50.4, a new private database per scenario, one process per attempt, a rollback journal in DELETE mode, synchronous FULL and [BEGIN IMMEDIATE](https://www.sqlite.org/lang_transaction.html) before reading the receipt and balances. A single hard-coded partition and direction make the amount the variable part of the payload. There was no network, authentication or actual partition service.

| Abrupt exit location | Observed on fresh connection before retry | Result after retry sequence |
|---|---|---|
| After debit | 100, 40, no receipt | One committed transfer |
| After credit | 100, 40, no receipt | One committed transfer |
| After inserting the receipt before commit | 100, 40, no receipt | One committed transfer |
| After commit before replying | 70, 70, original success receipt | Original success returned |

Every case was followed by the same six requests, consisting of two rounds of `t1/30`, `t1/31` and `t2/90`. All ended at 70 and 70, one success row and one insufficient-funds row. Every reopened database passed the SQLite integrity check. Twelve pairs launched identical spending requests of 80. Twelve more used distinct IDs for the same amount. The two processes in each pair were launched behind a shared start gate. One transfer committed per pair. The other response was a replay or refusal respectively. This does not guarantee that every possible internal overlap occurred.

In a deliberately split transaction, committing just the debit before process exit exposed 70 and 40 with no receipt. Counting successful calls would miss this broken state. These are process-crash tests. [Atomic commit assumptions](https://www.sqlite.org/atomiccommit.html) and [synchronous modes](https://www.sqlite.org/pragma.html#pragma_synchronous) matter for actual storage failures. No power cut, disk corruption, remote replica or production load was tested.

**Test the admission boundary.** The first child process assumed a prevalidated positive integer. Calling it directly with −1 gave a success and balances **101 and 39**. The sum still equaled 140. This is a negative control on a missing caller obligation. The follow-up checked for canonical positive ASCII decimal through 4,294,967,295 before opening the store and separated insufficient funds from destination overflow. Neither invalid spelling nor an out-of-domain value reserves an ID.

In each of 160 fresh stores, submit the same amount twice with the same ID. Cross source balances {0, 1, 100, maximum}, destination balances {0, 40, maximum − 1, maximum} and amounts {−1, 0, 1, 39, 40, 41, 100, 101, maximum, maximum + 1}. Validate the replay and both account fields and receipts independently. For simultaneous business failures check funds first.

| Original outcome | Stores | Required second attempt |
|---|---:|---|
| Invalid amount | 48 | Rejected before any receipt |
| Insufficient funds | 60 | Same refusal |
| Destination full | 24 | Same refusal |
| Accepted | 28 | Same success without another posting |

A separate series of 12 bad strings, including leading zeros, non-ASCII digits, exponent notation and whitespace, left the ID free. A final valid request under that ID transferred the full available 100. A repeat recorded each rejection and state followed by the success and its replay. These conditions specify the test adapter. They do not decide every production transport's numeric encoding.

**Reopening the original fixtures.** During the first run integrity was asserted on each inspection. A later read-only audit retained the final integrity results. All 29 completed fixture states matched as a multiset, including the deliberately split transaction. One extra initialized debit fixture had no postings and no completed result record. It was excluded from the completed cases and retained separately in the audit counts. Database integrity alone would pass even the split case.

## I1 and APP1 · Protecting visible state

**Build graph.** Enumerating the four tasks produced exactly two legal orders. Python [graphlib](https://docs.python.org/3.14/library/graphlib.html) detected the introduced cycle and, on a separate graph, kept D unavailable when C never completed. The 500-node construction produced the expected ordered IDs in both traversals below. The publication test used a private directory per case. After writing and flushing a private staging file, terminating a process immediately before [replacement](https://docs.python.org/3.14/library/os.html#os.replace) left the old bytes and one abandoned private file. Exiting immediately after exposed only the new bytes. Ordinary publication agreed. Cleanup removed only the known test staging file. This checks process-visible results on the local filesystem. Linux [rename](https://man7.org/linux/man-pages/man2/rename.2.html) and [fsync](https://man7.org/linux/man-pages/man2/fsync.2.html) also illustrate why namespace replacement and durable directory updates are different questions. No running worker cancellation, damaged manifest, permission fault or 10,000-file load was exercised.

**A graph where the obvious answer is wrong.** With A → B and independent C, choosing one smallest currently ready ID at a time yields ABC. Sorting the initial ready layer yields ACB. To check this beyond one example, enumerate all simple directed graphs with labeled vertices A through the first n letters, for n = 1…4. Omit self-loops and allow both directions. Enumerate all vertex permutations and keep the first legal one in lexical order, or reject the graph if none are legal.

| Vertices | Graphs | Acyclic | Layer order differs from minimum |
|---:|---:|---:|---:|
| 1 | 1 | 1 | 0 |
| 2 | 4 | 3 | 0 |
| 3 | 64 | 25 | 2 |
| 4 | 4,096 | 543 | 78 |

A min-heap of ready IDs, updated after **each** completion using `TopologicalSorter`, matched all 4,165 decisions, including cycle rejection. Layer sorting gave a legal order on all 572 acyclic graphs and still gave the wrong manifest in 80. Both rules passed the original two diamond fixtures. Keep the three-node counterexample in [I1](workloads.md).

**Application.** A separate in-memory SQLite fixture guarded updates by note ID and revision, and claimed a response key once. The expected state table was independent of the SQL update. All 5,000 events agreed. We saw 625 applications, 1,250 stale responses and 625 duplicate deliveries. Exactly 99,375 notes were unaffected. A separate decoder check rejected malformed UTF-8. This does not cover real search, history eviction, cancellation of in-flight I/O, localization, accessibility, UI rendering or peak memory.

## D1 and G1 · Numerical controls

**Geometry.** Eight box cases covered the origin, translated bounds, inversion, nonfinite values and signed zero. Exact rational ray calculations gave all five expected results in both triangle orders. For the scale case, an independent integer cell calculation selected IDs. A binary32 coverage check considered all four candidate centers inside each triangle's bounding rectangle. Three lay on or inside each fully visible triangle. Over 100 cameras, the test checked every object and found 9,384,000 visible object-camera pairs with 28,152,000 covered samples. Distances agreed exactly for the flat layers. No GPU, general occlusion, real perspective, asset upload or graphics lifetime was tested.

**Simulation.** Python 3.14 and NumPy 2.4.2 used 1, 2 and 4 worker threads on disjoint contiguous slices. A start barrier confirmed distinct available worker threads. Each tick joined all slice jobs before checking all positions and velocities against the closed form. Every run checked 180 million entity-ticks. The three serialized streams had the same SHA-256 digest. Each stream is exactly 2,880,014,400 bytes covering ticks 1 through 3,600. Concatenate the little-endian tick, dense positions and dense velocities for each tick, with no other framing. The initial state is in the reference table only.

```text
27074a32b561eef7096e26e59701742b049408f27c9d194b361de7aeec7ab82e
```

Across the scale run and initial state, position ranged from −2,149,790 to 50,022 and velocity from −1,198 to 3. Final positions ranged from −2,149,790 through −2,099,791. The key test separately rejected a removed slot, a replaced generation and a foreign pool. A frozen world and an update using the previous velocity fail at tick 1. The matching digest is secondary evidence. The formula catches common bugs across every worker count. No worker speedup, hardware-level simultaneous execution, frame deadline, rendering, cross-architecture agreement or replay system is claimed.

A separate replay recorded anonymous thread ranks for each slice of every tick, alongside independently checked state. The start barrier saw 1, 2 and 4 distinct workers respectively. Every tick of this replay also used that many distinct worker identities and yielded the expected fields. All three digests matched the original. Participation does not show simultaneous execution on different cores. One further replay retained the two mismatch counts per tick per configuration. Every entry was zero, and the stream digests were unchanged. The records omit the large uncompressed streams.
