# One meaning from edit to machine

[Kernel](kernel.md) · [Resource model](resources.md) · [Workloads](workloads.md)

**The two targets.** PePoLa 0.2.2 runs natively on Apple silicon macOS and Intel x86-64 Windows. See [implementation and ABI](../IMPLEMENTATION.md#native-execution-on-the-two-computers) and [hardware checks](../verification/README.md#native-computers). A source check alone cannot show that a program builds or behaves correctly. [Phase 4D](phase-4d.md) asks whether an agent can change a dependency and keep the native program’s behavior intact.

**Author independence.** Source text is sufficient input to the front end given the declared dependencies and target settings. Resolve an optional structured edit into source and check it by the same rules. The same compiler version, inputs, configuration and target must give the same verdict and program meaning across authors. No inference, learned weights or account is required to build or debug a self-contained program.

## Proposed compiler organization

```text
 ordinary source files      optional structured edit
             \                 /
              resolved typed tree
                       |
        ownership, effect and policy checks
                       |
      control flow with explicit checks and cleanup
                 /              \
    reference evaluator        native lowering
       local examples          objects and link map
                 \              /
          compare observable outcomes
```

The [running toolchain](../IMPLEMENTATION.md#execution-paths) has a reference evaluator and a native path. The diagram also includes proposed effect, policy and cleanup checks. Keep an independent direct account of critical behavior. Two backends using the same faulty lowering can agree on the wrong answer.

| Boundary | Information retained | Gate |
|---|---|---|
| Parser to typed tree | Raw and canonical spans, declaration identity, arity and binding sites | Round-trip valid trees. Reject excessive depth and malformed bytes. |
| Tree to checked function | Exact signatures, expected and synthesized types, modes, effects, policy and resource obligations | Validate every branch. List unresolved capabilities and any dependence on an untrusted adapter. |
| Function to control flow | Basic blocks, value edges, first-trap order, loan end, transfer point and cleanup edges | Check every exit independently. Reject a capture that outlives its owner. |
| Flow to evaluator | Target widths, layout, budget counters, deterministic test effects | Compare result, first trap, effect order and final ownership state with independent cases. |
| Flow to native | Target triple, data layout, calling convention, features, stack, debug locations | Inspect object symbols, disassembly and maps. Cross-check unoptimized and optimized paths against the oracle. |

Version 0.2.2 emits C11 and uses Apple Clang or Zig’s C compiler. The emitter must preserve operand order and avoid undefined arithmetic. Direct [LLVM](https://releases.llvm.org/18.1.8/docs/LangRef.html) or [Cranelift](https://cranelift.dev/) integration remains an alternative only if measurements justify another equivalence obligation.

### Example lowering that must survive optimization

For `if(eq(n,0),none,some(sub(n,1)))` branch on the comparison **before** evaluating the checked subtraction. Lower unsigned subtraction through an overflow-reporting primitive or a preceding bounds check and a trapping edge. Do not attach no-wrap flags to an unchecked operation as a substitute for the language check. An overflowing flagged operation can create [LLVM poison](https://releases.llvm.org/18.1.8/docs/LangRef.html#poison-values). Preserve which checked operation fails first. Dead branches may be simplified only if all observable results, effects and traps are preserved.

An optimizer can eliminate a redundant check after proving a bound. Its proof must account for aliasing, target widths and foreign mutations. A diagnostic suggestion or a public test is never proof of a bound. Audit alignment, pointer provenance, signedness and alias assumptions separately.

## Fast feedback without a different language

Today [open sessions](../IMPLEMENTATION.md#live-sessions) reuse unchanged work within a process. Test invalidation follows reverse call edges in the loaded graph. Editing an imported file in isolation omits callers above that entry. The [review companion](../verification/README.md#review-an-edit-from-its-callers) uses private copies and checks every declared validation root. The following cache design describes a wider system.

For future caches, include compiler and edition ID, options, dependencies, target layout, CPU features, profile, relevant policy, tool versions, source content and fixture identity in the appropriate keys. Persist only complete results and validate cached dependencies. Rebuild malformed or incompatible entries. The [rustc incremental guide](https://rustc-dev-guide.rust-lang.org/queries/incremental-compilation-in-detail.html) illustrates dependency-driven revalidation.

| Change | Expected work | Plausible false success |
|---|---|---|
| Change an arithmetic body only | Recheck the body and downstream code that embedded it. Retest affected behavior, including callers. | A caller with the old inlined version passes stale tests. |
| Change a public type or effect | Re-resolve dependents and recheck callers, capabilities, layout and applicable tests. | A hot cache permits a file operation in a bare build. |
| Change target width, allocator or feature flag | Recompute affected layouts, objects, resource budgets and link assumptions. | A simulator uses host-width arithmetic. |
| Change only whitespace | Reuse semantics where justified. Refresh raw source mappings and edit base. | A valid suggestion points into yesterday's text. |
| Interrupt a build or lose dependency history | Ignore incomplete entries. Compare with a clean rebuild. | A partially written object is treated as final. |

The first interactive experience can be a typed scratch declaration plus an example. Recompute only justified dependencies and return a bounded diagnostic to the agent. Compare cold startup, warm decision, edit-to-test and complete rebuild separately. A warm “no changes” check must never be sold as the edit loop. Interactive sessions do not persist open device state across code changes.

## Profiles and capabilities

These profiles are research proposals. The working compiler supports a bounded hosted subset with empty external effects. No general capability grants or frame scheduler ship in 0.2.2. The original Bare proposal is retained here to interpret the control experiments. It has no active hardware milestone.

| Profile | Available when explicitly granted | Absent by default | First evidence |
|---|---|---|---|
| Bare · historical | Frames, fixed buffers, immutable tables, approved hardware adapters, bounded scratch | Heap, OS, threads, collector, reflection, unwinder, live model, dynamic loader | The original proposal required boot evidence. Only emulation informed the design. |
| Hosted | Explicit allocator, allowed filesystem or networking handles, bounded worker groups, diagnostics | Ambient access to all devices, secrets, network and executable imports | A cancellable pipeline with a matched resource ledger |
| Frame | Preallocated working sets, bounded scratch reuse, disjoint compute on ready snapshots, approved graphics or audio bindings | Growth and blocking in designated tick paths | Measured full-frame distribution, missed deadlines and outstanding GPU work |

Effects are a static upper bound. Future operation signatures name applicable effects from `alloc` (dynamic storage acquisition), `io` (external operations), `wait` (potential blocking or suspension), `spawn` (task admission) and `device` (hardware access). Time and randomness enter through explicit inputs or effectful adapters. Compute each function's allowed set from declarations, require each called set to fit, and count implicit cleanup operations too. A fixed-buffer reservation still has a capacity check. Forbid `alloc` and `wait` transitively on marked hot paths. Unknown foreign effects disqualify a hot path. Analyze stack growth and hidden helper calls separately.

A frame coordinator may dispatch, acquire a normal group lock and join **outside** the marked kernel. Charge them, queue waits, upload and synchronization to the full frame. Marked work may consume a ready snapshot or perform one reviewed bounded try operation. Busy must return ownership and select a declared outcome such as reuse of a still-valid previous render snapshot or skipping rendering. Never skip a required simulation update unnoticed. An ordinary send that takes a contended lock has `wait` even if the queue has space. Reject that call and every join on the no-wait path. Prestarting workers by itself solves neither problem.

An effect describes what could happen. An unforgeable scoped capability describes which object it can happen to. A host policy governs which module can receive that capability. For example a file-reading function may declare `io` but possess only a read handle to a particular input. A dependency may request rights. Only the host grants them. Neither effect labels nor an ownership checker provide isolation for arbitrary native code.

## First physical path

The accepted path runs the compiler and generated programs on an Apple M4 Pro and an Intel Core i9-14900 under their own operating systems. Each completed 102 hardware checks and 16 local builds. Use the [current procedure](../verification/README.md#native-computers) to interpret those counts. Inspect the CPU and OS, compare the same corpus at both optimization levels and record exact program identities. A cross-build alone cannot establish execution.

**Retired board proposal.** The original Cortex-M4 and RV32IMAC research considered the separate questions below. They explain the [C controls](controls.md) and the following reset analysis. They impose no board, board package or boot requirement on Phase 4D or later product phases.

1. Supply a linker map of flash, initialized and zeroed RAM, stacks, interrupt reserve and fixed pools. Define reset entry, vector table, RAM initialization, hardware setup, entry call and terminal fault policy in an audited target package. [CMSIS startup](https://arm-software.github.io/CMSIS_6/latest/Core/startup_c_pg.html) documents the target-specific responsibilities. Verify loadable segments, declared stack metadata and the region actually reserved against each other. Make a test section end at the last free byte before each reserve, then exceed it by one. The [two C images](controls.md) show why a small flash range alone is insufficient.
2. Generate a freestanding object. Review all undefined and linked symbols, including compiler helpers, division, memory copies and initialization. Reject accidental allocator, host, unwind, TLS, thread or model dependencies. Linker success alone does not prove correct startup.
3. Select and pin a compatible [Arm calling convention](https://raw.githubusercontent.com/ARM-software/abi-aa/2025Q1/aapcs32/aapcs32.rst), including float variant and stack alignment. Test both directions with known register and stack values, small and large records, and a deliberate mismatched-layout rejection.
4. Introduce no mutable globals in safe application code. Give a peripheral one owner. An interrupt bridge transfers events through a verified fixed ring or short critical section. Volatile operations alone do not establish atomicity or ordering. Specify lost-event behavior, memory barriers, nesting, cache maintenance and whether another core can access memory. See [embedded concurrency](https://docs.rust-embedded.org/book/concurrency/index.html).
5. Boot, inject fixed inputs, measure stack high-water marks and timing, inspect the fault record, reset and repeat. Report emulator and physical results separately. A measured high-water mark cannot establish a worst-case proof.

### Reset while a device is still active

Before a warm reset handler writes any possibly shared RAM, establish the specific reset domains for CPU, DMA engine, peripherals and memory. A watchdog or core reset can be treated as quiescence only when the exact target documentation and test evidence guarantee it. Either prove device access has ceased before reuse, or reserve a protected supervisor region excluded from startup zeroing, data copy, stack setup, allocator initialization and competing access. The retained set includes buffers, descriptors, control metadata, backing storage, pins and any recovery path needed to finish. If reset destroys the supervisor's ability to validate that set, the second approach fails.

Boot from independent storage, reject stale operation epochs, synchronize outstanding transfers and callbacks under the device contract, then release pins and allow reuse. Require memory visibility and cache maintenance evidence for that device. Inject a final device write after reset entry in the target model and on a controlled board when admitted. Without an effective stop or survival guarantee, exclude this adapter. A CPU-only emulator cannot validate this condition.

## Foreign boundaries

Start with reviewed C shims taking explicit-width integer scalars, validated pointer/length pairs and out-parameters. Layout is private by default. Generate a target-specific layout manifest and check size, alignment, offsets, endianness, calling convention, nullability and length units on both sides. Specify whether memory is borrowed for the call, consumed, returned or retained. Never expose the private layout of an option, result, vector or generic type. Do not map an arbitrary byte buffer directly onto a packed record.

**Example.** A driver fills up to N bytes. Prove the range writable and disjoint from live loans. Grant initialized status only to the reported prefix after checking that the count is within N. An invalid count is an adapter fault. Checking the returned count cannot undo an earlier out-of-bounds foreign write. Isolate untrusted drivers or deny the call. No exception or foreign unwinding may cross the boundary. Defer callbacks until lifetime, thread affinity, reentrancy and unregister completion are specified.

The trusted target package also owns raw address operations, memory-mapped registers, assembly, interrupt entry and allocator or synchronization internals. Require a small declared contract and a reviewer for each one. The safe agent task protocol has no operation to authorize new trusted packages. Disable package installation hooks, arbitrary build scripts and dynamic plugin loading in untrusted trials.

## Portability after the first target

Portability beyond the two computers is unscheduled. [WebAssembly Core 1.0](https://www.w3.org/TR/2019/REC-wasm-core-1-20191205/) remains a reference for validation, linear memory and host imports. A future experiment could compare a no-import numerical module’s traps with K. Any hosted trial needs separate limits on imports, memory, work and external effects. [Wasmtime’s security model](https://docs.wasmtime.dev/security.html) is a reference for that design. Keep untrusted programs in an independently controlled environment with bounded time, memory and private scratch space.
