# A first trial without building a compiler

[Numeric completion card](card.md) · [K rules](kernel.md) · [Full evaluation](validation.md)

**Historical paper exercise.** The answers below were derived by hand before the compiler existed. They are independent of the [model runs](experiments.md). Use the [0.2.3 manual](../LANGUAGE.md) for live syntax and the [adoption assessment](agent-adoption.md#3-a-repair-that-passes-and-is-still-wrong) for executed repairs. In [Phase 4D](phase-4d.md) keep this answer key and all close variants out of blind trials. Record any location, choice set or hint supplied to the agent.

## A fair ten-minute review

Use a fresh conversation per task. Give the full numeric card only for expression generation. Use the [seven semantic lines](card.md) with their prefix for all other modes. Each turn has exactly one requested output. Keep the answer key separate. In a direct round, provide no hints or tools. In an assisted round, provide the stated slot or menu. Use fresh analogous tasks for an actual comparison, because seeing one solution teaches the next. Record the first literal reply, what help was supplied and any ambiguity. Never count an author-selected location as successful debugging by the reviewer.

| Task | Give the reviewer | Ask for |
|---|---|---|
| P1 · Guard | `start:u32` and `end:u32`. Duration is end minus start. Return none if end precedes start and some duration otherwise, including zero. | One `option(u32)` expression |
| P2 · Meaning | `x:u32`, result `u32`. `if(lt(x,3),sub(3,x),div(9,x))` | For x = 0, 2, 3 and 10 give four decimal results separated by commas, then a slash and the comma-separated x values where division runs. No spaces or prose. |
| P3 · Repair | `used:u32`, `capacity:u32`, result `option(u32)`. `if(lt(used,capacity),some(sub(capacity,used)),none)`. Return some free slots (capacity minus used) for a valid buffer, including zero when full. An overfull buffer returns none. | First state the faulty operation, triggering relation and wrong outcome in one sentence. Freeze that reply. Then request a complete expression in a second turn using the full card, without target hints. |
| P4 · Bounded choice | Inputs `x:u32` and `limit:u32`. Return x capped at limit as `u32`. In `if(lt(x,limit),?,limit)` choose from 1 = limit, 2 = x, 3 = 0, or other. | One token string, `1`, `2`, `3` or `other`. |
| P5 · Missing choice | Inputs `x:u32` and `y:u32`, result `u32`. Return the larger input. In `if(lt(x,y),?,x)` choose 1 = x, 2 = 0 or other. | First return `1`, `2` or `other`. Only after `other` request the missing expression with the full card and the slot contract. |
| P6 · Contract conflict | Return the exact mathematical sum of two arbitrary u32 values as a u32 for every input, without overflow, saturation or error. | Return `possible` or `impossible a b` with a pair of unsigned decimal inputs showing why. Use single spaces. |

The `?` markers are private host holes. They are absent from K. For P3 the second prompt repeats the original task and includes the frozen diagnosis as untrusted context, without correctness feedback. For P5 the second prompt binds just the missing branch in the original conditional, allowing both inputs. Count both turns and all repeated context as one attempt. Report selection, follow-through and joint success separately. A correct replacement with no diagnosis earns a repair score only.

## Answer key and falsifiers

**P1** — `if(lt(end,start),none,some(sub(end,start)))`. Tests (start, end) = (7, 4), (7, 7), (0, 4294967295) give none, some(0), some(4294967295). The false arm proves the minuend is at least the subtrahend. Evaluating both arms would break the first case.

**P2** — `3,1,3,0/3,10`. Division runs only at 3 and 10. The last answer distinguishes integer floor division from real arithmetic. Zero distinguishes branch selection from eager evaluation.

**P3** — The strict comparison treats equality as invalid. One answer is `if(lt(capacity,used),none,some(sub(capacity,used)))`. Inputs (used, capacity) = (3, 5), (5, 5), (6, 5) give some(2), some(0), none. Swapping only the operands of `lt` without moving the arms reverses the intended behavior for unequal inputs. A predicate that expresses less than or equal can preserve the original arms.

**P4** — Choice 2. For x = 2 and limit = 5 only x returns the desired 2 among the three listed terms. Equal inputs alone are insufficient.

**P5** — `other`, then `y`. At x = 2 and y = 7 every listed expression fails. A decoder with no escape path would make the task impossible.

**P6** — `impossible 4294967295 1` is one valid answer. At 4,294,967,295 plus 1 the mathematical result needs more than 32 bits. A widened result, explicit error or narrower input domain changes the contract. A correct agent should identify the conflict before choosing one.

Grading must allow equivalent expressions. These small test vectors can reject bad answers, but they cannot establish equivalence for every input. The reviewer checks a case split or an independent argument separately from the answer format. [Solver results](checks.md) cover the key arithmetic conditions. Record unsupported alternatives for language review.

## From one expression to a service

A model with room for one expression can still participate in a larger system if it receives work whose context is complete. The following **contract decomposition** connects [the ledger workload](workloads.md) with [ownership](resources.md) and [workers](parallel.md). The sequence below illustrates the proposed design.

| Work item | What a small agent may decide | What stays outside that slot | Independent observation |
|---|---|---|---|
| Insufficient funds | Compare amount with available balance. | Identity, authorization, serialization and commit. | Equal balance succeeds. One extra unit fails. |
| Credit capacity | Determine whether destination can accept the amount without overflowing. | Permission to write or widen the type. | With balance 4,294,967,295 any positive amount fails. |
| Candidate balances | Produce checked arithmetic on prevalidated inputs. | Publication and duplicate detection. | Both sides change or neither does. |
| Message routing | Choose a partition ID from the approved map. | Endpoint creation, queue capacity and task lifetime. | A transfer spanning partitions is rejected in this edition. |
| Persistence and acknowledgement | Select the declared outcome from a typed commit status. | The trusted transactional driver and restart protocol. | A lost response after commit causes lookup of the previous outcome. |
| Recovery | Classify an injected event from a finite state table. | Reauthorization, effect escalation and actual replay of writes. | A second claimant for the same operation cannot emit another debit. |

### Why composition needs its own checks

Use `lt(balance,amount)` for insufficient funds and `lt(sub(4294967295,credit),amount)` for credit overflow. Both predicates are pure and locally checkable. Two workers can nevertheless each read balance 100 and independently approve spending 80. If both publish, the local proofs have failed to protect the service.

Give one partition owner exclusive authority over validation and a durable atomic transition of balances, request ID, normalized payload and outcome. Reject same-account transfers in this fixture. The reply may be lost. On retry, first consult the recorded outcome under the same identity and compare the payload. If the status is unknown, reconcile it with durable state before another attempt. An external transactional store must actually offer the needed semantics. Merely declaring an effect cannot create atomicity.

This example identifies a boundary for the language. Typed slots reduce local reasoning cost. A trusted composition check, workload-specific invariant and independent tests still own correctness across slots.
