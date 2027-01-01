# Contributing to PePoLa

Follow the [community code of conduct](CODE_OF_CONDUCT.md). Start with a small program that shows a specific result. Explain what you expected and why. A test that fails on the current compiler makes a useful first contribution.

PePoLa is licensed under the [MIT License](LICENSE). Keep the copyright and permission notice with copies or substantial portions of the project.

## Choose the scope

- For compiler behavior, use the [language manual](LANGUAGE.md) and the actual `pepola --version` output. Include a minimal `.pep` file, input, expected value and the observed JSON or exit code.
- For agent workflows, show the task, the context an agent received and what it could verify independently. Count changes to already-correct programs as well as repairs. See the [Phase 4D evidence](docs/phase-4d.md).
- For a new language feature, explain what code becomes simpler or safer. Give an example that should work, one that should fail and a compatibility plan. Check the [roadmap](ROADMAP.md) first.
- For issues involving private data or potential security impact, follow the [reporting guidance](SECURITY.md).

[Choose an issue form](https://github.com/MohaMehrzad/PePoLa/issues/new/choose) to report a bug, describe an agent usability problem or propose a change. Replace private details with a small, invented case.

## Check a change

[Build from source](README.md#build-from-source) with Rust 1.92 or newer. Mac native tests use the Apple Command Line Tools; Linux native tests use Ubuntu 24.04 LTS (ARM64 or x86-64) with GCC or Clang, `libc6-dev`, `libm`, `libclang-rt-18-dev` and GNU `time`. Run the following from the project root on macOS or Linux with Python 3.11 or newer.

```sh
cargo fmt --all -- --check
cargo clippy --locked --offline --all-targets -- -D warnings
cargo test --locked --offline
cargo test --locked --offline --release
./pepola --version
python3 -B -m unittest discover -s verification -p 'test_*.py'
```

On Windows use [the Windows source instructions](README.md#from-a-source-checkout-on-windows), Rust 1.92.0 (`x86_64-pc-windows-gnu`) and Zig 0.15.2, and run `cargo test --locked --offline` and `cargo test --locked --offline --release` (or `python -B verification/hosted_parity.py verify-windows-a` for full parity). For native code generation, also verify a standalone executable against the interpreter on the affected platform. The [verification guide](verification/README.md) distinguishes compiler checks, native execution, hosted CI parity, local kits and historical physical runs.

## Keep source and outputs together

Edit the Markdown or generator, then [rebuild the site](web/README.md). Check the [editor package](integrations/editor/README.md) if its sources changed. A playground change also needs the [browser comparison](web/README.md#run-the-playground-locally). Keep the [original observations](PePoLa-observations.txt) and historical receipts intact.

Review the list of inputs in [the packager](verification/package.py). After reviewing your changes, refresh the source manifest once, then verify in another unused directory. These artifacts stay under `target/`.

```sh
python3 -B web/build.py --check
python3 -B verification/package.py source --output target/review --refresh-manifest
python3 -B verification/package.py source --output target/recheck
```

Inspect the changed file list and hashes before submitting. Keep build trees, local kits, credentials, model files, unpublished examples and private transcripts out of Git. Source archives from GitHub use a different enclosing directory from [PePoLa's replay archive](verification/README.md#archive-checks).

## Open a pull request

Keep one change per proposal. Include the smallest reproducer, the commands you ran, results on each platform and anything still untested. For a behavior change, include an independent case that a plausible wrong solution would fail. Credit any third-party material and identify its terms.
