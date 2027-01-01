# PePoLa for coding agents

PePoLa 0.2.3 compiles bounded `.pep` programs. Start with the [build instructions](README.md#build-from-source). No model, account or online service is required to run the compiler.

## Check one program

Run from the repository root on macOS or Linux (Ubuntu 24.04 ARM64 / x86-64). On 64-bit Windows use `.\target\release\pepola.exe` in place of `./pepola` after the [Windows build](README.md#from-a-source-checkout-on-windows). Use `--target host` or explicit `--target mac-arm64`, `linux-arm64`, `linux-x86_64`, or `windows-x86_64` when building native executables.

```sh
./pepola check examples/previous.pep --json
./pepola inspect examples/previous.pep --path '[2]' --json
./pepola run examples/previous.pep --json -- 42
./pepola run examples/previous.pep --json -- 0
```

The selected expression is `some(sub(n,1))`. The two runs return `some(41)` and `none`. Paths count arguments from zero. Read `ok` and the process exit code. For tests, also check `complete`, `failed` and the individual results.

## Write an expression

Use named calls. `lt(a,b)` means a is strictly less than b. `eq(a,b)` tests equality. `if(c,t,f)` evaluates only the chosen branch. Unsigned subtraction below zero traps. Guard the boundary before subtracting.

```pepola
fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))
```

For a [single-expression assignment](verification/README.md#request-one-expression), return the expression alone. Use `KEEP` for a correct original or `PASS` to decline. The host retains the rule, task ID and independent caller checks. A whole file uses the normal [language syntax](LANGUAGE.md).

## Check the requirement

If the task asks for one Boolean result, return `true` or `false`. On a [witness task](verification/README.md#supply-one-required-result), use `ASK` when the rules leave the input open and `PASS` to decline. A missing rule for another input need not block this answer. Never infer a missing rule from the program being checked.

For two bound unsigned inputs, `lt(b,a)` means a is greater than b. Equal inputs return `false`. Use `if(lt(a,b),false,true)` to include equality. A host can request the [six spellings](LANGUAGE.md#read-a-comparison-at-the-boundary) with `"guide":"order"` on an eligible expression task. For a complete pure comparison, run `python3 -B verification/order.py verification/strict.pep --relation greater`. Read [the scope](verification/README.md#check-an-ordering-requirement) and the returned `status`.

## Verify the caller

- With a failing input and no location, [trace the symptom](verification/README.md#start-with-a-symptom). A visit shows execution. It does not assign blame.
- Run `inspect FILE --json` without a path for callable signatures and static call edges. Follow `calls` by zero-based index into `functions` within this exact result. An edge can be in an untaken branch. Use a trace for actual execution.
- For a flat project, start the [caller review](verification/README.md#review-an-edit-from-its-callers) with `"scope":"all","roots":[]` to discover missing callers. Give every affected application independent cases before comparing edits. Pin expected traps and steps when they matter.
- After changing an import, test the application that uses it. For [motion.pep](examples/scene/motion.pep), run `./pepola test examples/scene --json` and expect five tests. Run `./pepola run examples/scene --json -- 4 0.5` and expect `vec3(5.0,2.0,1.0)` in 245 steps.
- When all input combinations are known, check the whole [caller table](verification/README.md#review-an-edit-from-its-callers). For `main(p:bool,q:bool,r:bool)`, `"domain":["bool","bool","bool"]` requires eight independently specified rows.
- Check an independent case that would fail a plausible wrong edit. [Compare against the unchanged source](verification/README.md#review-an-edit-from-its-callers) before applying a proposal. Refresh stale inspections after any source or settings change.

For changes to this repository, follow [Contributing](CONTRIBUTING.md). Edit site sources and regenerate HTML. Keep build products, private inputs and local trial transcripts out of the source inventory.
