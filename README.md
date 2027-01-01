<a href="#build-from-source"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa 0.2.3

PePoLa is an experimental systems programming language for AI agents. An agent can inspect one expression, compare proposed changes, run tests and build native code with the same compiler. Everything runs offline on Apple silicon Macs, Linux (Ubuntu 24.04 LTS ARM64 and x86-64) and Intel Windows PCs. No model, API key or training is required.

[**Download the published playground**](https://github.com/MohaMehrzad/PePoLa/archive/refs/heads/site-preview.zip) · [Agent quick start](AGENTS.md) · [Language manual](LANGUAGE.md) · [Working examples](#working-examples) · [Phase 4D results](docs/phase-4d.md) · [0-Compiler](docs/0-compiler.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [MIT License](LICENSE)

```text
fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))
```

Give [previous.pep](examples/previous.pep) the input `42` and it returns `some(41)`. At `0` it returns `none`. The program has to account for the boundary before subtracting.

To try it without installing a compiler, extract the [website ZIP](https://github.com/MohaMehrzad/PePoLa/archive/refs/heads/site-preview.zip), open `index.html` and choose **Try PePoLa**. Run, check, test and trace code directly in your browser. The published build can lag this checkout. Check the version in the header or [build the matching playground](web/README.md#open-the-playground-offline). The source you type stays in the tab.

## Build from source

Clone this repository with [Git](https://git-scm.com/downloads) and open the project directory. Use [Rust and Cargo](https://rustup.rs/) 1.92 or newer with a working host linker. The compiler has no third-party crate dependencies. Once installed, the tools below need no network connection.

```sh
git clone https://github.com/MohaMehrzad/PePoLa.git
cd PePoLa
```

Open `index.html` directly to browse the guides offline. Build the playground to edit and run code [on a local server](web/README.md#run-the-playground-locally) or [directly from disk](web/README.md#open-the-playground-offline).

## From a source checkout on the Mac

Install the Apple Command Line Tools. The first invocation builds PePoLa locally. The launcher checks the compiler and its inputs, builds a private snapshot when needed and stops on an inconsistent build. Run `target/release/pepola` directly to skip the launcher between compiler changes.

```sh
./pepola --version
./pepola run examples/previous.pep 42
./pepola check examples/scene --native
./pepola test examples/scene
./pepola run examples/scene 4 0.5 --json
./pepola build examples/scene --target mac-arm64 -o my-scene
./my-scene 4 0.5 --json
```

`check --native` also verifies that the selected entry can generate hosted C. It requires no C compiler and writes no executable. Both runs produce `vec3(5.0,2.0,1.0)` in 245 expression entries. The [scene](examples/scene/main.pep) advances a body by four half-second steps using [motion](examples/scene/motion.pep), [geometry](stdlib/geometry.pep) and [math](stdlib/math.pep). Use a fresh output name for each build. The executable runs independently.

To cross-compile from the Mac, put Zig 0.15.2 on `PATH` or set `ZIG` to its executable. An empty `ZIG` allows the normal search. If neither supplies Zig, the source launcher also looks for `$HOME/Library/Caches/PePoLa/tools-0.1.0/ziglang/zig`. A standalone compiler has no cache-directory fallback. Local Windows x64 builds also use Zig. Existing programs and the interpreter run without it.

```sh
./pepola build examples/scene --target windows-x86_64 -o my-scene.exe
```

## From a source checkout on Linux (Ubuntu 24.04 LTS)

Install Rust and Cargo 1.92.0 (with `rustfmt` and `clippy`), Python 3.12+, GCC or Clang with `libc6-dev` and `libm`, `binutils` (`readelf`), `util-linux` (`flock`) and GNU `time` (plus `libclang-rt-18-dev` for ASan/UBSan checks). Use `linux-arm64` on `aarch64` or `linux-x86_64` on `x86_64`.

```sh
cargo build --release --locked --offline
./pepola --version
./pepola run examples/previous.pep 42
./pepola check examples/scene --native
./pepola test examples/scene
./pepola run examples/scene 4 0.5 --json
./pepola build examples/scene --target host -o my-scene
./my-scene 4 0.5 --json
```

Both `host` and the matching explicit target (`--target linux-arm64` or `--target linux-x86_64`) compile C11 with `cc` and `-lm` and validate the resulting ELF64 executable before publication. Requesting an explicit target for a different OS or CPU architecture fails cleanly without writing output.

## From a source checkout on Windows

Open PowerShell in the project folder. The Intel PC source build was checked with Rust 1.92.0 for `x86_64-pc-windows-gnu`. Use a Windows Rust toolchain with its matching linker. The [Rust Windows setup guide](https://rust-lang.github.io/rustup/installation/windows.html) describes the options.

```powershell
cargo build --release --locked --offline
.\target\release\pepola.exe --version
.\target\release\pepola.exe run examples/previous.pep 42
.\target\release\pepola.exe check examples/scene --native
.\target\release\pepola.exe test examples/scene
.\target\release\pepola.exe run examples/scene 4 0.5 --json
```

To compile the scene into a separate Windows executable, install [Zig 0.15.2](https://ziglang.org/download/) and put `zig.exe` on `PATH` or set `$env:ZIG` to the executable path. Choose an unused output name.

```powershell
.\target\release\pepola.exe build examples/scene --target windows-x86_64 -o my-scene.exe
.\my-scene.exe 4 0.5 --json
```

The interpreter and standalone scene should both give `vec3(5.0,2.0,1.0)` in 245 steps. For later examples in this guide, substitute `.\target\release\pepola.exe` for `./pepola`.

## What agents can do today

**Check one requirement.** Should equal inputs count as greater? [Try the equality case](web/play.html?example=strict). The starting program passes both visible tests. Adding `main(5,5)` exposes the mistake. If the requirement says nothing about equality, the [witness tool](verification/README.md#supply-one-required-result) leaves it open. Once the rule is known, the [order checker](verification/README.md#check-an-ordering-requirement) can check a simple function for every pair of unsigned inputs.

**Find a failure.** Start with an input and an expected result. [See the visited functions](verification/README.md#start-with-a-symptom), [check callers after a change](verification/README.md#review-an-edit-from-its-callers) and [verify a complete score contract](verification/README.md#check-the-full-score-contract). These optional offline tools leave the original source intact.

**Ask for one expression.** When the location is known, [give an agent a short task](verification/README.md#request-one-expression) and keep the independent checks with the host. A [worked example](docs/agent-adoption.md#when-leaving-the-original-alone-is-better) shows a wrong edit that passes all four built-in tests.

**What agents could do.** None of four local respondents fixed a faulty PePoLa program from the issue alone in the [first comparison](docs/phase-4d.md#first-blind-comparison). With the [location supplied](docs/phase-4d.md#one-known-expression), the largest repaired four of 12 faults. The [fifth study](docs/phase-4d.md#one-required-result) found that it guessed on all 24 incomplete full PePoLa questions. The host can check known rules and flag the missing ones. [All five studies](docs/phase-4d.md) report the limits of that help.

[Hardening report](HARDENING.md) · [Implementation and ABI](IMPLEMENTATION.md) · [Reproduce the evidence](verification/README.md) · [File icons](integrations/README.md)

## Your first program

Save as `score.pep`. For every unsigned input up to and including 100, return that input. Above 100, return 100. A program that always returns zero would meet the upper bound and still fail the task.

```pepola
module score
fn main(points:u32)->u32!{}=if(lt(points,100),points,100)
fn test_under()->bool!{}=eq(main(19),19)
fn test_edge()->bool!{}=eq(main(100),100)
fn test_above()->bool!{}=eq(main(101),100)
```

```sh
./pepola check score.pep
./pepola test score.pep
./pepola run score.pep 125
./pepola inspect score.pep --path '[2]' --json
./pepola choose score.pep --path '[2]' --before 100 --candidate 99 --candidate 100 --json
```

The run returns `100`. The last command selects candidate `1`, the second alternative, and prints a preview. That candidate is already in the file. **No edit is needed or written.** Change the last `100` of `main` to `99` in a copy and rerun the tests to expose the boundary error. Use `--before 99` to try the repair. A shortcut that handles only `101` can satisfy all three examples. Keep the independent `125` check. [Compare six outcomes](docs/agent-adoption.md#3-a-repair-that-passes-and-is-still-wrong).

From a source checkout, check this rule over the entire `u32` input range with `python3 -B verification/cap.py score.pep --limit 100`. The [score contract checker](verification/README.md#check-the-full-score-contract) supports a narrow set of expressions and reports when it cannot establish the result.

## Working examples

Use the following arguments after `./pepola` in a POSIX shell. Quote parentheses, square brackets and text values.

| Program | Command | Result |
|---|---|---|
| [K basics](examples/core.pep) | `run examples/core.pep` | `42` |
| [Optional predecessor](examples/previous.pep) | `run examples/previous.pep 0` | `none` |
| [Movement with a wall](examples/ticks.pep) | `run examples/ticks.pep 5 2 8 40` | `40` |
| [Transfer guard](examples/transfer.pep) | `run examples/transfer.pep 100 40 30` | `ok(70)` |
| [Mutable signed counter](examples/counter.pep) | `run examples/counter.pep 'i32(42)' 'i32(-1)'` | `i32(42)` |
| [Owned list](examples/buffer.pep) | `run examples/buffer.pep 1 38` | `42` |
| [UTF-8 record](examples/message.pep) | `run examples/message.pep '"世界"'` | `greeting("Hi, 世界",10,6)` |
| [Binary32 rounding](examples/real.pep) | `run examples/real.pep 1.001953125` | `1.00195312` |
| [3D movement](examples/scene/main.pep) | `run examples/scene 4 0.5` | `vec3(5.0,2.0,1.0)` |

The [frame decoder](examples/frame.pep) takes 34 initialized bytes and a separate original length. The kit exercises 11,276 inputs at their exact budgets, repeats them one unit short and then checks another 60,000 calls. The transfer and movement examples compute values. Persistent transactions and a renderer would require application libraries.

## Give an agent a small task

```sh
./pepola doc borrow --json
./pepola doc R001 --json
./pepola inspect examples/buffer.pep --entry replace --path '[2,1,2]' --json
./pepola run examples/previous.pep 1 --trace --json
./pepola preview examples/previous.pep --path '[0,1]' --before 0 --expr 'add(0,0)' --json
printf 'check\ntest\ntest\nrun\t4\t0.5\nquit\n' | ./pepola session examples/scene
```

1. State the required behavior and what must stay unchanged. Run the original tests. If the original already satisfies the task, keep it.
2. Use `inspect` to find a function, then the expression, readable values and ownership state. Pass the inspected `source_id` as `--base` to `preview` or `choose`. Use `fix` for a rechecked spelling, delimiter or conversion suggestion on broken source.
3. Ask for one small decision. Use `preview` for one expression or `choose` for 2–16 supplied alternatives. A unique winner has passed the visible suite and reached the edited expression. It can still compute the wrong answer. Decline or request more evidence if the choices or tests are inadequate.
4. Compare the original bytes again. Stage the proposed result separately and run independent cases from the application root. Test the callers of an edited dependency. For native work, also check generation, build and run on the required target.

The session reuses unchanged work while re-reading source content. Its JSON results expose reuse counts, program labels, errors and fuel. See the [editing protocol](LANGUAGE.md#editing-with-an-agent), [task guide](docs/authoring.md) and [numeric card](PePoLa-card.txt). The card covers one constrained K expression only.

## Run it on the target platforms

Here, **native** means machine code running directly under macOS, Linux (Ubuntu 24.04 glibc) or 64-bit Windows. The published 0.2.3 kit receipts below come from physical Mac and Windows hardware runs; frozen Phase 5 reference revision `5ec213a` ([R1](docs/compiler-readiness.md#r1-progress)) passed all 148 reference cases across all four native targets (including hosted Linux ARM64/x86-64 and two independent hosted Windows x86-64 runs). Stage 0 [R2](docs/compiler-readiness.md#r2-progress) and [R3](docs/compiler-readiness.md#r3-progress) matrices are verified on Apple silicon macOS, with non-macOS R2/R3 frozen-B matrices tracked openly for R6 while GitHub Actions checks compiler, native and Python unit suites on macOS, Ubuntu x86-64 and Windows x86-64.

| Target | Status | Start in the extracted kit |
|---|---|---|
| Apple silicon · `mac-arm64` | Published 0.2.3: Apple M4 Pro passed [102 hardware checks](verification/results/v0.2.3/chips.json) and [16 local builds](verification/results/v0.2.3/kits.json). Frozen Phase 5 R1 (`148/148`) plus Stage 0 R2 and R3 verified locally; GitHub Actions checks `macos-26`. | `./pepola run examples/scene 4 0.5` |
| Linux ARM64 · `linux-arm64` | Ubuntu 24.04 LTS glibc: 102 native checks, GCC + Clang builds, ASan/UBSan/LSan, standalone kit verification, and hosted R1 reference (`148/148`). Non-macOS R2/R3 frozen-B matrices open for R6. | `./pepola run examples/scene 4 0.5` |
| Linux x86-64 · `linux-x86_64` | Ubuntu 24.04 LTS glibc: 102 native checks, GCC + Clang builds, ASan/UBSan/LSan, standalone kit verification, and hosted R1 reference (`148/148`); GitHub Actions checks release, WebAssembly and site builds on `ubuntu-24.04`. Non-macOS R2/R3 frozen-B matrices open for R6. | `./pepola run examples/scene 4 0.5` |
| Intel PC · `windows-x86_64` | Published 0.2.3: Intel Core i9-14900 passed [102 hardware checks](verification/results/v0.2.3/chips.json) and [16 Windows-local builds](verification/results/v0.2.3/windows-kit.json). Frozen Phase 5 R1 passed `148/148` on two independent hosted Windows x86-64 jobs; GitHub Actions checks `windows-2025`. Physical PC re-runs and Windows R2/R3 frozen-B matrices remain tracked separately. | `.\pepola.exe run examples/scene 4 0.5` |

If you have the local build collection, find the kits under `pepola-out/v0.2.3`. The kits are local verification artifacts. A Git clone contains the [buildable source](#build-from-source). Both kits include the compiler, ten native executables, their sources, the approved PePoLa artwork, optional file icons, checksums and `START.md`. Extract a kit into a fresh folder. The ordinary checks run offline without build tools. Use `./verify.sh` on macOS or `.\verify.ps1` in Windows PowerShell where script policy permits.

To test compilation as well, run `pwsh -NoProfile -File ./verify.ps1 -Build` on the Mac with Apple Clang or `.\verify.ps1 -Build` on the PC with Zig. Each compiles eight entry points at `-O0` and `-O2` in temporary storage and compares them with the interpreter. The [102-case comparison](verification/README.md#native-computers) is a separate test. The [Intel check archive](verification/README.md#full-run-without-ssh) also works offline.

**Upgrading from 0.2.2** — Rebuild native programs that use `geometry`. Its [length calculation](LANGUAGE.md#embedded-modules) rounds once and can change the last digit, whether overflow traps and the number of steps. A [halfway example](web/play.html?example=length) shows the effect of the smallest positive component. Refresh source IDs, budget expectations and agent tasks. `inspect` and `preview` add JSON fields. The grammar stays the same.

**Upgrading from 0.2.1** — Recheck saved code and refresh edit IDs and fuel budgets. Module names and function selection now distinguish unrelated declarations. A loan read has its own `view` mode. The embedded [math](stdlib/math.pep) and [geometry](stdlib/geometry.pep) sources changed. Read the [audit results](HARDENING.md) before reusing old expectations.

## Scope

**Next milestone after Phase 5 · [0-Compiler](docs/0-compiler.md).** Stage 0 prepares the language and tools. Stage 0.5 builds a compiler written in PePoLa. The [current compiler](IMPLEMENTATION.md) is written in Rust and emits C11.

The verified subset covers bounded value programs, named packages, three small standard modules, controlled local mutation, scoped ownership of fixed lists, and the Phase 5 bounded buffer (`byte_buf`), capability-slot read-only file (`using_file`) and explicit effect (`!{alloc,cancel,io}`) slice. Generational pools/arenas, writable file/network I/O, safe threads and a source debugger remain future work. An [agent trial](verification/README.md#agent-usability) found substantial differences between existing agents. Universal success and language-wide leak freedom remain open goals.

Use the [current roadmap](ROADMAP.md) for sequencing and the [language manual](LANGUAGE.md) for accepted source. The [research guide](RESEARCH.md), [offline reader](PePoLa.html) and [chapter index](PePoLa-index.txt) connect the original studies to the current decisions. Their public examples and answers are unsuitable for blind evaluation.
