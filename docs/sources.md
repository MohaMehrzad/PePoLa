# Source records

[Research synthesis](research.md) · [Measurement method](notation.md) · [Snapshot digests](snapshots.md)

**Access date for every original record is 30 December 2026.** The 60 records include papers, specifications, manual versions, implementation precedents and tokenizer files. Several support the same study. A snapshot describes the retrieved page, with its content fingerprint in the [capture record](snapshots.md). Use the [0.2.3 verification guide](../verification/README.md#build-and-test) for the actual build tools.

The [adoption review](agent-adoption.md#6-what-alternatives-already-offer) links later comparison candidates separately. A documented capability helps choose a fair control for [Phase 4D](phase-4d.md). A project’s own documentation supplies no relative performance result.

## Review method

Searches covered unseen programming languages, semantic and grammar guidance, agent tooling, counterexamples to guided generation, translated tests, resource reclamation, task shutdown, incremental checking, compiler semantics and freestanding targets. Prefer specifications for contractual claims, original experiments for empirical claims and project documentation for stated features. Inspect the relevant table, the metric definition and failure cases together. Where observations conflict, preserve both and ask what controlled experiment could distinguish them.

The review is selective and mixes peer-reviewed work, arXiv revisions, standards drafts and implementation manuals. No pooled effect size, systematic completeness claim or independent replication of the papers is implied. The token study used local measurements. Project announcements establish design precedents only.

## Agents, generation and evaluation

| Primary source | Version and locator | Use and limit |
|---|---|---|
| [Al Mazrouei · Anka](https://arxiv.org/pdf/2512.23214v1) | 2025-12-29 v1 · sections 4–5, 7 and Tables 3–4 | Domain transformations and a ten-sample task threshold. Limited model and task range. |
| [Kumar et al. · PyLang](https://arxiv.org/pdf/2605.15607v2) | 2026-08-03 v2 · Tables 2, 4 and 8 | Syntax and semantic success can diverge. Training recipe and benchmark are specific. |
| [Sharma et al. · Unfamiliar languages](https://arxiv.org/pdf/2606.10933v1) | 2026-06-09 v1 · Table 3 and section 4 | Executable assistance helps unevenly. Esoteric languages differ from PePoLa. |
| [Mündler et al. · Type-constrained generation](https://arxiv.org/pdf/2504.09246v2) | 2025-05-08 v2 · Tables 2–4 and 6 | Type guidance can improve compilation and repair in a TypeScript fragment. Check excluded features. |
| [Biagiola et al. · When constraints backfire](https://arxiv.org/pdf/2606.21619v2) | 2026-12-10 v2 · Tables I, III, IV | Incomplete filters can reduce correct answers. Different setups preclude a direct effect estimate across studies. |
| [Shen et al. · Cangjie-bench](https://arxiv.org/pdf/2602.06976v1) | 2026-01-16 v1 · Tables 1–3 | Interactive acquisition compared with retrieval. Multi-turn budgets and tool choices matter. |
| [Wu et al. · Agent token costs](https://arxiv.org/pdf/2607.22807v2) | 2026-10-21 v2 · Tables 2–4 | Costs extend beyond final text. Model and language interact. |
| [Gu et al. · CRUXEval](https://arxiv.org/pdf/2401.03065v1) | 2024-01-05 v1 · sections 3–4 | Predicting inputs and outputs measures a different ability from writing code. Short Python functions. |
| [Cassano et al. · MultiPL-E](https://arxiv.org/pdf/2208.08227v4) | 2022-12-19 v4 · benchmark translation and language comparisons | Parallel tests and translated prompts across languages. Translation introduces design choices. |
| [Liu et al. · EvalPlus](https://arxiv.org/pdf/2305.01210v3) | 2023-10-30 v3 · sections 2–3, Table 3 | Extra tests expose plausible wrong programs. No finite suite proves correctness. |
| [Fei et al. · MoonBit](https://llm4code.github.io/2024/assets/pdf/papers/7.pdf) | LLM4Code 2024 · Table 1 | Compiler-aware sampling in a small sample. Compilation rate alone. |
| [MoonBit Pilot](https://www.moonbitlang.com/blog/intro-moonbit-pilot) | 2025-07-30 · navigation and refactoring demonstrations | Toolchain integration precedent. Authors' demonstrations. |
| [Sunholo AILANG](https://ailang.sunholo.com/docs) | Snapshot · introduction and effect rows | Explicit effects, budgets and contracts. Self-description, no independent success rate. |

## Language and memory precedents

| Primary source | Version and locator | Use and limit |
|---|---|---|
| [WG14 N1570](https://www.open-std.org/jtc1/sc22/wg14/www/docs/n1570.pdf) | 2011-04-12 · 5.1.2.1 and 5.1.2.4 ¶25 | Freestanding startup and data races. Public C11 committee draft. Final ISO text may differ. |
| [Zig language reference](https://ziglang.org/documentation/0.14.1/) | 0.14.1 · Memory, Heap Allocation Failure, errdefer, Freestanding | Explicit allocation choices and error cleanup. No automatic proof of correct ownership. |
| [Rust Reference · destructors](https://doc.rust-lang.org/reference/destructors.html) | Snapshot · Drop scopes, Process termination without unwinding | Drop ordering and excluded exits. Scope exit is conditional on execution. |
| [Rust Reference · undefined behavior](https://doc.rust-lang.org/reference/behavior-considered-undefined.html) | Snapshot · aliasing and dangling pointers | Unsafe operations still have obligations. Exact Rust alias rules are not fully settled. |
| [Rust core · forget](https://raw.githubusercontent.com/rust-lang/rust/1.85.0/library/core/src/mem/mod.rs) | 1.85.0 · core/mem, forget safety rationale | Pinned rationale for safe destructor suppression. Does not define PePoLa policy. |
| [Rust std · forget](https://doc.rust-lang.org/std/mem/fn.forget.html) | 1.101.0 captured · Safety | Leaks outside the safety guarantee. Rolling documentation URL. |
| [Rust Book · reference cycles](https://doc.rust-lang.org/book/ch15-06-reference-cycles.html) | Snapshot · chapter 15.6 | Strong back-edges can retain allocations. The example concerns reference counting. |
| [Embedded Rust Book](https://docs.rust-embedded.org/book/intro/no-std.html) | Snapshot · A no_std Rust Environment | Core facilities without a hosted standard library. An allocator is a separate choice. |
| [Austral specification](https://austral-lang.org/spec/spec.html) | Snapshot · Rationale, Linear Types, Borrowing | Linearity through containment. Does not establish agent usability. |
| [Hylo language tour](https://docs.hylo-lang.org/language-tour/bindings) | Snapshot · Bindings and consumption | Last use and explicit copy. A design precedent only. |
| [Pony reference capabilities](https://www.ponylang.io/learn/tutorial/reference-capabilities/reference-capabilities/) | Snapshot · Isolated data is safe | Isolation for transferring complex data. PePoLa proposes a different model. |
| [Grossman et al. · Cyclone](https://web.eecs.umich.edu/~bchandra/courses/papers/Grossman_Cyclone.pdf) | PLDI 2002 · sections 2–3 | Region checking and effects. General region polymorphism has a larger design surface. |
| [Jung et al. · RustBelt](https://people.mpi-sws.org/~dreyer/papers/rustbelt/paper.pdf) | POPL 2018 · abstract and section 1 | Mechanized subset and verification conditions for libraries. No PePoLa proof. |
| [Rust slotmap](https://docs.rs/slotmap/1.0.7/slotmap/) | 1.0.7 · Performance characteristics | Versioned keys, deletion and counter wrap. PePoLa's retirement rule adds cost. |
| [Go GC guide](https://go.dev/doc/gc-guide) | Snapshot · cost model and latency, model introduced for Go 1.19 | Space, CPU and latency trade-offs. No universal collector overhead ratio. |
| [Python language reference](https://docs.python.org/3.13/reference/executionmodel.html) | 3.13.18 captured · 4.1, 4.2 | Execution units and name binding. No comparative speed measurement. |
| [Python interpreter tutorial](https://docs.python.org/3.13/tutorial/interpreter.html) | 3.13.18 captured · 2.1.2 | Interactive evaluation precedent. End-to-end edit cost is unmeasured. |

## Concurrency and observability

| Primary source | Version and locator | Use and limit |
|---|---|---|
| [Go specification](https://go.dev/ref/spec) | go1.27 as displayed, 2026-05-26 · Go statements, Send statements, Receive operator | Concurrent calls and channel behavior. PePoLa proposes different cancellation and transfer semantics. |
| [Go memory model](https://go.dev/ref/mem) | 2022-06-06 · Channel communication and DRF-SC | Publication edges and sequential consistency under assumptions. PePoLa needs its own proof. |
| [Ajmani · Go pipelines](https://go.dev/blog/pipelines) | 2014-03-13 · Stopping short, Explicit cancellation | Blocked producers need a termination path. Example patterns. |
| [Rust thread scope](https://doc.rust-lang.org/std/thread/fn.scope.html) | 1.101.0 captured · Lifetimes and Panics | All scoped threads joined. No bound on an uncooperative task. |
| [Python asyncio tasks](https://docs.python.org/3.13/library/asyncio-task.html) | 3.13.18 captured · Task groups and Task cancellation | Cooperative cancellation and cleanup interaction. Event-loop precedent, separate from OS threads. |
| [Go diagnostics](https://go.dev/doc/diagnostics) | Snapshot · Profiling, Tracing and Debugging | Goroutine stacks, profiles, traces and observer interference. Tooling is a separate deliverable. |
| [Go race detector](https://go.dev/doc/articles/race_detector) | Snapshot · How To Use | Can only observe executed paths. Negative runs are inconclusive. |
| [Loom](https://docs.rs/loom/0.7.2/loom/) | 0.7.2 · Limitations and Caveats | Controlled concurrency exploration requires instrumentation. The model has limits. |
| [O’Callahan et al. · rr](https://www.usenix.org/conference/atc17/technical-sessions/presentation/ocallahan) | USENIX ATC 2017 · public abstract | Record/replay engineering under a specific environment. No basis for perfect native multithread replay. |

## Toolchain and wire formats

| Primary source | Version and locator | Use and limit |
|---|---|---|
| [rustc JSON source](https://raw.githubusercontent.com/rust-lang/rust/1.85.0/src/doc/rustc/src/json.md) | Rust 1.85.0 · Diagnostics | Pinned diagnostic fields, suggestions and forward compatibility. Output schema precedent only. |
| [rustc JSON guide](https://doc.rust-lang.org/rustc/json.html) | Snapshot · Diagnostics | Byte ranges and fix applicability. A fix can change behavior. |
| [Language Server Protocol](https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/) | 3.17 · Position and Diagnostic | Position encoding must be agreed. PePoLa operates on canonical bytes. |
| [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259.txt) | 2017-12 · sections 4, 6, 8 | Names, numbers, interoperable UTF-8. A1 requires stricter input rejection. |
| [RFC 6902](https://www.rfc-editor.org/rfc/rfc6902.txt) | 2013-04 · sections 4.6 and 5 | Precondition testing and patch failure. Request deduplication is an additional protocol. |
| [rustc incremental compilation](https://rustc-dev-guide.rust-lang.org/queries/incremental-compilation-in-detail.html) | Snapshot · red-green algorithm | Dependency-based reuse can avoid recomputation. No timing guarantee. |
| [LLVM Language Reference](https://releases.llvm.org/18.1.8/docs/LangRef.html) | 18.1.8 · Data Layout, Poison Values, add, arithmetic with overflow | Checked arithmetic and optimization contracts. Correct source lowering remains an obligation. |
| [LLVM undefined behavior manual](https://llvm.org/docs/UndefinedBehavior.html) | Snapshot · Poison Values and branching | Poison can become undefined behavior. Toolchain version matters. |
| [Cranelift project](https://cranelift.dev/) | Snapshot · introduction | Backend for JIT and ahead-of-time uses. Target coverage and actual latency need validation. |
| [W3C WebAssembly core](https://www.w3.org/TR/2019/REC-wasm-core-1-20191205/) | 1.0 Recommendation, 2019-12-05 · sections 3, 4.2.8, 4.4.7.3 | Validation, memory instances and host functions. No host services are supplied by these rules. |
| [Wasmtime security](https://docs.wasmtime.dev/security.html) | Snapshot · Security | Sandbox and host boundary considerations. Safe host configuration is an independent task. |

## Devices and resource boundaries

| Primary source | Version and locator | Use and limit |
|---|---|---|
| [Arm AAPCS32](https://raw.githubusercontent.com/ARM-software/abi-aa/2025Q1/aapcs32/aapcs32.rst) | 2025Q1, 2025-04-07 · Stack constraints, Parameter Passing, Composite Types | Public stack alignment and argument placement. A board also needs a platform ABI. |
| [CMSIS 6 Cortex-M](https://arm-software.github.io/CMSIS_6/latest/Core/startup_c_pg.html) | Snapshot · Startup File and vector table | Reset and device-specific interrupts. Template only. Board choice remains open. |
| [Embedded Rust Book](https://docs.rust-embedded.org/book/concurrency/index.html) | Snapshot · Concurrency | Interrupt race and critical sections. Target and multicore assumptions matter. |
| [Embedonomicon](https://docs.rust-embedded.org/embedonomicon/dma.html) | Snapshot · DMA and mem::forget | A forgotten transfer can outlive its buffer. Specific device contracts still required. |
| [Linux close(2)](https://man7.org/linux/man-pages/man2/close.2.html) | man-pages 6.20, 2026-02-08 · Notes and History | Descriptor reuse and failure semantics. Do not generalize to every OS. |
| [Vulkan synchronization](https://raw.githubusercontent.com/KhronosGroup/Vulkan-Docs/v1.3.296/chapters/synchronization.adoc) | Vulkan-Docs v1.3.296 · introduction and Fences | Explicit execution and memory dependencies. Device completion must be observed. |

## Measurement inputs

| Primary source | Version and locator | Use and limit |
|---|---|---|
| [Qwen2.5-Coder-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct) | Snapshot · model card | Identifies the reference tokenizer family. The original token count used no inference. [Round two](evidence.md) ran a separately pinned copy. |
| [Qwen tokenizer](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct/resolve/main/tokenizer.json) | Pinned by digest · tokenizer data | Loaded as data with tokenizers 0.22.1. Repository main can change. |
| [cl100k_base](https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken) | Pinned by digest · tiktoken 0.12.0 | Counts only, no chat template. |
| [o200k_base](https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken) | Pinned by digest · tiktoken 0.12.0 | Counts only. Agreement on ASCII does not establish model performance. |
