# PePoLa

**One programming language for agents, from a single decision to a whole system.**

[Current compiler](README.md) · [Roadmap](ROADMAP.md) · [Phase 4D findings](docs/phase-4d.md) · [Adoption evidence](docs/agent-adoption.md) · [Reading routes](PePoLa.html#overview-reading-routes)

Research edition 01 · Revision 4 · 30 December 2026 · Aligned with PePoLa 0.2.3

## One language for every agent

A small agent might choose which value to write. A more capable agent might implement the function, find its callers or coordinate a larger change. Both work with the same typed source, evaluation order, ownership checks and diagnostics. Keep assistance optional and measure the work required to supply it. PePoLa is a programming language. A self-contained program checks, builds and runs offline with its installed toolchain and no model.

**Today.** The [0.2.3 manual](LANGUAGE.md) describes working K and named modules. The [toolchain](IMPLEMENTATION.md) interprets programs and emits C11 for native execution on Apple silicon macOS and Intel Windows. The [hardening report](HARDENING.md) covers Phases 4A–4D. The original freestanding board proposal is retired.

**Phase 4D.** The [adoption review](docs/agent-adoption.md) showed that a legal edit could win the supplied tests and still return the wrong answer. The [first repair comparison](docs/phase-4d.md#first-blind-comparison) examines that problem with an independent specification, local respondents and a deterministic host. The [review companion](verification/README.md#review-an-edit-from-its-callers) tests changes at the application root. The [fifth study](docs/phase-4d.md#one-required-result) asks for one expected result at a time, including inputs that need a new requirement.

### What an agent writes

This [working program](examples/previous.pep) computes the previous unsigned integer when one exists.

```text
fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))
```

At zero it returns `none` and never evaluates the subtraction. At one it returns `some(0)`. Under the [running K rules](IMPLEMENTATION.md#original-k-program-rules) these paths cost five and eight expression entries. An edit that changes the guard to compare with one may look right at eight, while failing at both boundary values. That is why a useful [task description](docs/authoring.md) says what must stay true.

## How far each goal reached

| Goal | Evidence available | What remains to establish |
|---|---|---|
| Usable by the least capable through the most advanced | [Writing, reading and refusal](docs/experiments.md) vary sharply. In [matched choices](docs/relations.md), the smallest respondent always chose the first operation name. | Test comprehension, diagnosis, repair and independent generation on fresh problems, with equivalent help. |
| Lightweight native code | [102 hardware checks and 16 local builds per computer](verification/README.md#native-computers) on Apple M4 Pro and Intel Core i9-14900. Earlier [C controls](docs/controls.md) used emulators. | Establish comparable native latency, footprint and throughput for each workload. |
| Memory and resource protection | Local [fixed-list ownership](LANGUAGE.md#variables-and-owned-lists) and bounded allocation checks. The [R proposal](docs/resources.md) covers wider lifetimes. | Phase 5 must account for allocation, cleanup, failed release, retained memory and OS resources. |
| Fast iteration | Open sessions reuse checked work. [Current measurements](HARDENING.md#iteration-and-agent-usability) separate startup, direct checks and an edited leaf. | Measure discovery, tests, retries and time to a correct change against a supported alternative. |
| Debugging and multithreading | Diagnostics and traces exist. [Native controls](docs/baselines.md) and [modeled states](docs/checks.md) inform [T](docs/parallel.md). | Phase 6 must show actual parallel progress, safe transfer and diagnosis of blocked work. Source debugging remains later work. |
| Applications, backends, infrastructure, 3D and games | [Six workload designs](docs/workloads.md) and several executable kernels give specific failure cases. | Phase 7 requires actual persistence, requests, operational recovery, rendering and play. Phase 8 revisits usability and compatibility. |

## Reading routes

Use the [manual](LANGUAGE.md) for valid source, [roadmap](ROADMAP.md) for priority and [verification guide](verification/README.md) for measured results. Research proposals such as A1, R and T describe possible extensions. Older studies describe what the experiment tested at the time.

For a single numeric expression use the [1,032-byte K card](PePoLa-card.txt) with a separate task. For selective retrieval the [section index](PePoLa-index.txt) covers these 25 research chapters and their 208 sections. It excludes the product guides, adoption assessment and Phase 4D findings. Do not use any of these public answers as blind tasks.

| Decision | Chapters |
|---|---|
| Which design choices serve agents? | [Alternatives](docs/decisions.md) · [Prior research](docs/research.md) · [Review findings](docs/review.md) |
| How much should the agent do? | [Task assignment](docs/authoring.md) · [Completion card](docs/card.md) · [Paper trial](docs/trial.md) · [Edit protocol proposal](docs/agent.md) |
| Which representation helps? | [Model results](docs/experiments.md) · [Comparison logic](docs/relations.md) · [Notation costs](docs/notation.md) |
| What must implementations preserve? | [K design](docs/kernel.md) · [Conformance](docs/semantics.md) · [R resources](docs/resources.md) · [T threads](docs/parallel.md) |
| How do we check the toolchain? | [Targets](docs/targets.md) · [Workloads](docs/workloads.md) · [Specification checks](docs/checks.md) · [Controls](docs/controls.md) · [Baselines](docs/baselines.md) |
| How will decisions be made? | [Evaluation design](docs/validation.md) · [Milestone mapping](docs/roadmap.md) · [Sources](docs/sources.md) · [Fingerprints](docs/snapshots.md) · [Evidence](docs/evidence.md) |

## What comes first

First expose wrong answers that look successful. Test interpretation of strict and inclusive comparisons, independent behavioral obligations and edits that pass locally but break their callers. Then compare compact context and different levels of assistance. Charge discovery, candidate construction, test writing, failures and maintenance. [The decision rule](docs/validation.md#a-decision-rule-that-can-fail) requires a fair comparison and can return an inconclusive result.

Revision 4 links the [omitted-rule study](docs/phase-4d.md#one-required-result), current compiler measurements and caller checks. The [original observations](PePoLa-observations.txt) and numeric card are unchanged. The original 0.2.2 source archive retains its own earlier text and index. Always pair an index with its matching Markdown and reader.
