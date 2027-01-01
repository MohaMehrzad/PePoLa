# PePoLa · 0-Compiler handoff for Gemini xHigh

**Historical R1 → R2/R3 handoff record (1 January 2027).** For current Stage 0 status—including verified Apple silicon R2 and R3 results and openly tracked deferred findings—see [the milestone checklist](0-compiler.md#stage-0-checklist) and [Stage 0 progress](compiler-readiness.md#r2-progress).

**1 January 2027 · Start with R2.** R1 is complete. The first deliverable is a small compiled PePoLa program that preserves bytes and locations when an input arrives in pieces. Use the frozen compiler to check each observation. Keep R3 independent until its tables are ready to consume the same source.

The owner wants a compiler written in PePoLa before Phase 6. Stage 0 proves the necessary capabilities. Stage 0.5 implements the compiler. The working compiler remains Rust and emits C11. The language version stays 0.2.3. The older [Phase 4 handoff](gemini-xhigh-neon-handoff.md) is historical.

## First ten minutes

1. Read [AGENTS.md](../AGENTS.md), [Contributing](../CONTRIBUTING.md), [the milestone checklist](0-compiler.md#stage-0-checklist) and [R2](compiler-readiness.md#r2-read-source-and-preserve-locations). Check for later owner instructions. Decide which checkout and evidence you have before changing any file.
2. On the original Mac, start from the PePoLa project root. Record the following in a new local work log. The working branch was `main` at `3dfba4ef245f68dc7d285d8b2f6e3bd68f3dca4c` with important uncommitted files. Preserve them. Never reset, clean, replace or stage the entire tree. A fresh clone of main omits this work.
3. For the portable bundle, follow its `START-HERE.md` once. **If setup already passed, reuse that run.** The working source, evidence, reference and optional compiled binary must come from the same fresh directory. Another invocation creates a separate copy. An extracted source archive has no Git history. Skip Git-only commands in that copy. Use the original checkout for edits if working on the original Mac, or the printed working source when operating independently.
4. Read the [frozen result](../verification/results/reference-r1.json) and [the rules for interpreting it](compiler-validation.md#r1-coverage-and-exceptions). Run the offline check below. Distinguish reading prior results from running new work. Never overwrite the accepted record or reuse a failed attempt directory.

For the original Git checkout only, inspect the state first.

```sh
git status --short --branch
git rev-parse HEAD
git worktree list
git diff --stat
git ls-files --others --exclude-standard
```

For the original Mac layout, run these checks from the project root. In a prepared portable copy, use the absolute evidence path printed by the helper in place of the local path.

```sh
python3 -B verification/reference_freeze.py pepola-out/0-Compiler/R1-completion/evidence
python3 -B -m unittest discover -s verification -p 'test_reference*.py'
```

Expect the exact revision below, 148 cases, four targets, two Windows jobs and 43 focused tests passing at handoff. If evidence is missing, preserve the working files and say exactly which proof is unavailable. If it fails verification, stop using those results. Identify the first mismatch and recover the original bytes from the reviewed ZIP. Do not bless a new digest. Other independent work can continue.

## Keep the three builds separate

| Name | Identity and use |
|---|---|
| B | Unchanged Phase 5 commit `5ec213aad9e322932cee98390b799a825b1adc6a`. Its 289-input source ZIP is under `evidence/archive/PePoLa-0.2.3-source.zip`. Preserve it. Use an independent extraction for every rebuild. |
| Working source | Contains the preparation guides, R1 verification tools, corrected pipe test and earlier work. The working `src/images.rs`, `tests/native.rs` and `tests/resources.rs` differ from B. Keep B's image validation and platform coverage when designing the seed. Review and port each justified delta separately. |
| R | The future Rust seed starts from B. Use B directly while it suffices. Record the smallest failing input, a representation tried, measurements, the change and affected callers before extending R. Freeze R at R6 and repeat V1. |
| P | A snapshot of the compiler written in PePoLa. It does not exist yet. A successful R2 trial cannot establish self-hosting. |

The approved historical source SHA-256 is `566ff143de1743fd2eaee075eedc04016c3a4d7b8b8d4bc41033ac3b26e565ae`. Its input manifest is `5bbd490d40983ec1d8eec02777f0d772b18b17403a4b4f00007845a6276a8bd0`. The proof archive is `PePoLa-R1-5ec213a-evidence.zip`, SHA-256 `a9e7629bb5f1ba336abd86d538a3acd1a5f89e954b1e48fbdeb1205520219691`. The comparison record SHA-256 is `fc0cf784691442fbb00dfecc684cdca341d3bbb69e42bf140c6442754b39d431`.

Do not use the same version string as evidence of identity. Check [the exact kit hashes](../verification/reference_host.py) and record the executed path, digest, target, toolchain and flags. The Mac and Linux launchers use an explicit Rust host target. Ordinary Cargo builds can produce different bytes. Windows PE timestamps and checksums are accounted for in the [PE verifier](../verification/reference_pe.py).

## First assignment · R2 source bytes and locations

**Start with a failure you can see.** A reader that measures characters can pass ASCII tests. A reader that counts CR and LF as two lines can pass Unix tests. A reader that accepts a full buffer can silently drop the next byte. The first trial must expose all three.

Use Python 3.11 or newer for orchestration. B used Rust 1.92.0 with the lockfile and offline builds. On Apple silicon use Xcode Command Line Tools. If `prepare.py --smoke` passed, set the shell variable `B` to the absolute executable path printed after `Built compiler`, excluding the digest. Quote the path. Skip the manual rebuild below. Read the six results in `smoke.jsonl` and continue at the buffer example. For a separate manual rebuild, start inside a fresh B source extraction on Apple silicon.

```sh
export SDKROOT="$(xcrun --sdk macosx --show-sdk-path)"
cargo build --release --locked --offline --target aarch64-apple-darwin
B="$PWD/target/aarch64-apple-darwin/release/pepola"
shasum -a 256 "$B"
"$B" inspect examples/previous.pep --path '[2]' --json
"$B" run examples/previous.pep --json -- 42
"$B" run examples/previous.pep --json -- 0
```

Expect compiler digest `1642511e292ba72d3898b9e334ffea1c48d6f7300be533846ff362e8b61317e8` with the reviewed toolchain. The ordinary file has ID `k-67-b2b8715aa90b39ec`. Path `[2]` selects `some(sub(n,1))` with both ranges `[51,65)`. The two runs give `some(41)` in eight steps and `none` in five.

Use the following measured examples. Feed real CR and LF bytes, UTF-8 and straight quotes. Each range includes the start and excludes the end. Byte offsets start at zero. Lines and byte columns start at one.

| Exact input as a Python string encoded with UTF-8 | Ask B | Required result |
|---|---|---|
| `'fn previous(n:u32)->option(u32)!{} = if(eq(n,0), none, some(sub(n,1)))\r\n'` | `inspect - --path '[2]' --json` | Exit 0. Source ID `k-72-df0c25e85a96a577`. Raw `source_span` is `[55,69)`. Formatted `span` remains `[51,65)`. Both select the same expression in their respective streams. |
| `'module m\r\nfn main()->u32!{}=let(s,"€",bad(0))\r\n'` | `check - --json` | Exit 1. `N001` during `names`, line 2, byte column 31, raw `[40,46)`, formatted `[39,45)`, path `[2]`. Check that the original slice is exactly `bad(0)`. |
| `'fn main()->u32!{}=add(10,20)\n'` | `inspect - --path '[1]' --json` | Exit 0. Both ranges select `20` at `[25,27)`. The same token is at `[7,9)` when measured inside the isolated expression `add(10,20)`. |

### Check the build and run commands on a known buffer

From the chosen working source root on Apple silicon, keep `B` pointing to the verified compiler. Run this existing small buffer program before writing the reader. Save the output in your work log.

```sh
(
set -eu
shasum -a 256 "$B"
"$B" run examples/buffer.pep --json -- 1 38
"$B" run examples/buffer.pep --json -- 3 38
mkdir -p pepola-out/0-Compiler
trial=$(mktemp -d "$PWD/pepola-out/0-Compiler/buffer.XXXXXXXX")
for opt in 0 2; do
  "$B" build examples/buffer.pep --target host --opt "$opt" --json -o "$trial/buffer-$opt" || exit 1
  "$trial/buffer-$opt" --json -- 1 38 || exit 1
  "$trial/buffer-$opt" --json -- 3 38 || exit 1
done
)
```

All three routes must return `42` for the first input and `6` for the second, each in 41 steps with `ok` true and exit 0. Writing index 1 changes the sum. Index 3 is outside the three-element list and leaves it unchanged. This proves that the chosen compiler, C toolchain and generated program can run the example. It gives no credit toward R2. For file reads, follow the actual `--read-file` bindings and resource trace checks in [the resource tests](../tests/resources.rs).

### Build the smallest real trial

1. Start with [the actual read helper](../tests/resources.rs#L37), [ownership example](../examples/buffer.pep), [scanner](../src/syntax.rs#L52) and [byte column calculation](../src/report.rs#L67). Use existing named-module syntax, `byte_buf`, `using_file`, `edit`, `borrow` and the actual number of bytes read. Avoid a 255-byte text value for a whole source file.
2. A practical layout is `verification/r2_reader.pep`, `verification/r2_reader.py` and `verification/test_r2_reader.py`. These are proposed new files. Inspect current names first. Reuse an equivalent implementation if present. The PePoLa code must read, keep and locate the bytes. The harness supplies independent inputs and checks results. Do not let Python compute the result and pass it to a PePoLa program that merely echoes it.
3. Start with one immutable input, one file ID, a byte offset, a line counter and enough state to handle CRLF split across reads. Use preselected ranges. Token recognition starts at P1. Keep raw and formatted coordinates separate. Expose the bytes at each tested offset or an equivalent lossless observation. A length or checksum alone cannot prove byte preservation.
4. Build the trial with B. Run it through the interpreter and C11 output at both optimization levels where supported. Use a new output path per build. Record the exact result of each process, including failures and both streams. Compare real outputs, step counts and cleanup. Do not treat a successful build as execution evidence.
5. Start with `41 00 E2 82 AC` in hexadecimal and split after the first three bytes. Expect five transport bytes, including NUL. For a reader taking slot 0, bind a real binary file with `--read-file "0=$file" -- 0` on both routes. For a separate text fixture write `slot=0` and `bytes_hex=4100E282AC` on successive lines. A literal NUL is invalid in fixture text. Split after every byte, at zero and at the end. Drop, duplicate, reorder and replace part of a chunk with different bytes of equal length. Test a wrong request ID. Raw transport may carry bytes that a later source or fixture decoder must reject.
6. Repeat the three examples above with LF, CRLF, bare CR, multibyte text, escapes and a split arrow. Preserve original bytes, file labels and first diagnostic. Use B to check each revised input and independent slicing to verify its ranges. A character-indexed or CRLF-double-counting implementation must fail.
7. Test names of 64 and 65 bytes, decoded text of 255 and 256 bytes, files of 65,535 and 65,536 bytes, empty input, malformed UTF-8, an incomplete escape and a failed read following a valid prefix. Probe beyond capacity or obtain a proven end marker. A full read is inconclusive until end of input is known.
8. Exercise package size separately. A 262,144-byte package can check successfully while formatting adds one byte and fails. Remove one padding byte from a dependency and demand success. Include a shared dependency, an embedded module and stdin. Count the canonical entry and original imported bytes. Re-read successful formatted output.
9. Cover [all seven channels](compiler-contract.md#input-and-output-channels). Typed input accepts the legal 16 MiB line with CRLF and rejects one extra byte. The session limit is 65,535 bytes and bare CR is data there. Keep fixture, command argument, source, reply and trace rules distinct. Test early EOF and late failure. With `session examples/previous.pep --json`, the two lines `bad` and `check` gave replies with exits 2 and 0 in one process. Invalid UTF-8 or a 65,536-byte request ended the process with exit 2 and no second reply. Restart after a terminal failure and prove the next valid request succeeds. Never read consumed stdin twice.
10. Report the first capability B cannot express. Save the failing source and compare another bounded design before suggesting an extension. Leave that row open if only the host can pass it. R2 passes only when the [complete R2 criteria](compiler-readiness.md#r2-read-source-and-preserve-locations) hold on the same implementation.

## Second assignment · R3 working tables

Use [the complete R3 requirements](compiler-readiness.md#r3-store-names-and-nested-expressions). A separate worker can start after R1. Agree with R2 on file IDs and half-open ranges first. Keep one owner for each file.

- Start with the three rows for `add(10,20)`. Preserve argument order. Use explicit stacks and bounded row IDs because call cycles are rejected. Handle a second module with the same spelling, ambiguity, wide and deep calls, the last slot, overflow, underflow and stale IDs after reuse.
- Keep source, name table, node table and cursor live through a real PePoLa helper in a loop. Interrupt a write halfway. Undo it, check previous rows, live owners and next ID, then insert again. Try a packed owned buffer and a scalar cursor. Borrowed views cannot escape into ordinary parameters.
- Check 0, 255, 256 and 4,294,967,295 when splitting and reconstructing a computed word. A literal `u8(255)` does not prove computed conversion. Include the 4,096-cell page whose `updated` wrapper requires 4,097 cells. Protect invalid 257-argument input until the correct diagnostic wins.
- For `using_file` retries, restore moves, bindings and literal state while retaining work spent. Test 15, 16, 17 and a new function. The seventeenth eligible retry fails with `T001`. Check a different first error and a double failure. Reproduce source labels, decimal and binary32 boundaries, signed zero and vector lengths in compiled PePoLa. Use [independent arithmetic cases](../verification/norms.py).
- Measure scratch space, cells, live buffer capacity, fuel and the first rejected input. R3 stays open for any operation demonstrated only in Rust or Python.

## What follows and when to stop

| Stage | Completion evidence |
|---|---|
| [R4](compiler-readiness.md#r4-size-the-compiler-and-its-work) | Size restricted P5 and full P8 separately. Measure building the compiler and running it on user programs. Include unused bad helpers, combined branches, static storage and live resource peaks. Preserve the user's budget. |
| [R5](compiler-readiness.md#r5-connect-the-compiler-to-the-host) | Design with R2 and size after R4. Keep parsing, checks, diagnostics, budgets and C generation in PePoLa. Restrict the host to transport, execution support and platform work. Test 32 modules through eight slots, failed cleanup, relocation, cache invalidation and independent requests. |
| [R6](compiler-readiness.md#r6-prove-readiness-for-the-port) | Freeze R and repeat V1. Run one connected installed rehearsal without Rust or the checkout on all four targets. A late input must change early C output and behavior. Inject failures and verify fresh-state recovery. Close each A1–A10 check with evidence. |
| [Stage 0.5](compiler-port.md) | Only after R1–R6 and A1–A10 pass. P1–P5 establish a restricted self-build, P6–P8 restore the entire interpreter, tools and delivery surface. Compare generations, runtimes and exact C. Require the separate decision for a default switch. Phase 6 remains later. |

## Avoid repeating known mistakes

- The [closed-pipe test](../tests/native.rs#L398) must establish a broken reader before launch. Never retry a child status. Closed output still requires exit 5. The first recorded failure lacked the route name.
- [R1](compiler-readiness.md#r1-progress) covered 1,480 commands across ten captures. It also verified 60 generated program executions. The Linux and Windows jobs were hosted. Windows A and B had different runner IDs despite equal machine names. The [Linux launcher comparison](https://github.com/MohaMehrzad/PePoLa/actions/runs/53134868786) showed why explicit targets matter. Keep K object generation for Cortex-M4 and RV32IMAC. Hardware execution remains untested.
- [V1 passed for B](compiler-validation.md#verify-the-saved-reference). Repeat it on R at R6. The 17 browser controls verify the Rust-built module. A Rust browser cannot prove a self-hosted compiler. Preserve the limits of each recorded observation. Only the specifically documented output differences are allowed.
- Keep the existing public CI branch and the clean parity checkout intact. Local changes do not imply permission for pushes, CI runs, publication, external messages or a release. Use fresh task authorization for those actions. Keep raw artifacts, host paths and trial logs out of Git and external prompts.

## Review every work packet

Use a fresh folder below `pepola-out/0-Compiler/` for each local attempt. Write the plan and expected answers before running. Preserve failed attempts, even after a correction. A small evidence table should contain one row per case, target and route.

| Required entry | What to record |
|---|---|
| Identity | Attempt ID, source and tool digests, compiler role, original revision, host, target, toolchain, settings and command. |
| Observation | Original input bytes, expected result, actual streams, status, first diagnostic, selected ranges, steps, budgets, live resources, cleanup and artifacts. |
| Control | One plausible wrong implementation, the observed rejection, restored passing case and unchanged callers. |
| Decision | Verified, failed or blocked, the exact reason, next smallest action, evidence location and independent review. |

After each verified change, update [the readiness guide](compiler-readiness.md) and [the milestone checklist](0-compiler.md#stage-0-checklist). Keep A1–A10 open until the connected proof. Review the input list in [the packager](../verification/package.py) for new extensions or nested paths. Edit source Markdown, regenerate HTML, refresh the source inventory after review and package twice into fresh directories. Run the checks in [Contributing](../CONTRIBUTING.md#check-a-change), the focused tests above and the affected callers. Use the [browser checks](../web/README.md#run-the-playground-locally) for web changes. A generated page, an old passing run or a matching version alone cannot close a row.

Return a short report with the exact files changed, passing and failing counts, what was run versus inspected, the smallest counterexample, evidence paths and the next open item. If delegating, have another reviewer reproduce one valid case and one planted failure from the saved bytes before marking the item complete.
