# PePoLa language and compiler roadmap

[Current roadmap](../ROADMAP.md) · [Phase 4D](phase-4d.md) · [Adoption evidence](agent-adoption.md) · [Running manual](../LANGUAGE.md)

**Research edition 01 · Revision 4.** This chapter maps the design milestones to the working language. The root [roadmap](../ROADMAP.md) owns the schedule. PePoLa 0.2.3 provides an offline compiler, interpreter, test runner, formatter, standard modules and agent tools. Phase 4D adds independent requirements, caller review and five bounded studies. Phase 5 has not started.

An agent may contribute as little as one choice or as much as a complete program. Adapt the help and the size of the assignment. Preserve the same program meaning, source files and safety checks. The toolchain must work independently of any model, account or network.

## Language milestones and acceptance tests

| Stage | Status and scope | Evidence or next decision |
|---|---|---|
| 1 · Specify the language | The original [K design](kernel.md) and [conformance argument](semantics.md) define the paper baseline. | Use the [running rules](../IMPLEMENTATION.md#original-k-program-rules) for 0.2.3 diagnostics and limits. |
| 2 · Reference toolchain | Implemented for the bounded subset. | [Manual examples](../README.md#working-examples), typed results, diagnostic cases and clean versus reused work. |
| 3 · Native lowering | Implemented through C11. | Compare values, first failures and exact budgets. Type correctness alone cannot establish native capacity. |
| 4A · Native execution | Verified on Apple silicon macOS and Intel x86-64 Windows. Both run under their operating systems. | [102 hardware checks plus 16 local builds per machine](../verification/README.md#native-computers). The former board milestone is retired. |
| 4B · Language and libraries | Implemented for named packages, data types, local mutation, fixed-list ownership and bounded libraries. | [0.2.3 corrections and limits](../HARDENING.md). Wider resource safety remains open. |
| 4C · Agent tools | Implemented for inspection, previews, candidate tests, local fixes and session reuse. | [Eight authored menus](agent-adoption.md#selection-versus-independent-generation) test selection. They leave generation and discovery unanswered. |
| 4D · AI-native language validation | Tools for small agent decisions, caller discovery and [full ordering checks](../verification/README.md#check-an-ordering-requirement) on a restricted subset. [Five studies](phase-4d.md) examine repairs, requirements and expression accuracy. | [Review the decisions](phase-4d.md#evidence-required-to-move-on) before expanding to resources. |
| 5 · Resources | Future. Start with one handle and one owned buffer. | [R](resources.md) must account for moves, loans, failed acquisition and cleanup across every managed exit. |
| 6 · Parallel programs | Future. Depends on resource and synchronization rules. | [T](parallel.md) must show simultaneous progress, ownership transfer, bounded communication and diagnosis of blocked work on both computers. |
| 7 · Application paths | Future. Build on libraries, debugging, packages and the target systems. | Require actual [applications](workloads.md), persistent state, concurrent services, recoverable operations, a rendered scene and a playable loop. |
| 8 · Edition and usability | Future. Stabilize the tested language and tools. | Check backward compatibility and repeat independent usability comparisons on the expanded language and realistic tasks. |

**Review boundary.** Use the [decision record](phase-4d.md#evidence-required-to-move-on) to inspect what worked and what remains open. A trial may lead to keeping the current spelling, improving assistance or withholding an adoption claim. A comparative win cannot excuse an incorrect compiler. A negative finding can still guide later engineering. Phase 5 needs a separate decision after review.

## First specification milestone

The predecessor program remains a useful regression example for the first three milestones. Keep it out of the blind evaluation.

1. For [`previous`](../examples/previous.pep), require `none` at zero, `some(0)` at one and `some(4294967294)` at the largest `u32`. Require five, eight and eight expression entries respectively.
2. Change the guard to compare with one. The program traps on subtraction at zero and returns the wrong variant at one. The bug is invisible at eight.
3. Reject a wrong type in an unselected branch before execution. A valid division by zero in an unselected branch stays unevaluated. Check that source positions refer to the inspected revision.
4. Compare fresh, warm and native results. Keep startup time, test time and logical work separate.

### How agent usability changes the language

The [comparison study](relations.md) motivates asking an agent to predict a result before writing a relation. Preserve first-trap order when trying alternative renderings. The [score and buffer failures](agent-adoption.md#3-a-repair-that-passes-and-is-still-wrong) motivate explicit behavior checks. The scene case requires testing callers even when a dependency can be edited in isolation.

Measure source alone, assisted editing and the deterministic contribution of a host. Charge the cost of finding the slot and constructing candidates, tests and context. The [five levels of help](phase-4d.md#one-language-at-five-levels-of-help) are task assignments. None grants publication rights. Do not choose a dialect by agent size.

## How later features enter

| Existing starting point | Extension to evaluate | Failure to expose |
|---|---|---|
| Records, enums and fixed-size lists | Resource-bearing fields and richer collections | A copy operation duplicates an owner. |
| Direct imports and three embedded modules | Versioned packages, interface contracts and finite specialization | A dependency changes the ABI, hides an effect or grows without bound. |
| Bounded UTF-8 text | Platform text, byte streams and paths | A multibyte scalar crosses a chunk boundary or a platform path cannot be represented. |
| Mutable locals and bounded folds | Richer control flow and cancellation | An exit skips a cleanup obligation. |
| Checked integers and binary32 | Wider numerical operations and explicit optimization policies | An endpoint or a fused operation changes a result or first trap. |
| Native value programs | Platform libraries with callback and shutdown contracts | A callback outlives its owner or acts on an obsolete revision. |
| Local revisions and read-only proposals | Coordinated changes and migration | A stale write survives a retry or a reader observes half a change. |

## Rules for revising this dossier

Promote a proposal only with a named artifact, version, target, test conditions, exclusions and reproducible observation. A token count describes a particular encoding. A passing example supports that example. A proof supports its precise statement and assumptions. Keep the rejected alternatives and unanswered questions beside the decision they inform.
