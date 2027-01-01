<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa website

Open [the homepage](../index.html) in a complete checkout or extracted source archive. Keep the folders together. The guides work offline. The [playground](play.html) runs in a [portable build](#open-the-playground-offline) or from a local HTTP server. External references require a connection.

## Which page answers which question

| Question | Source |
|---|---|
| What works in 0.2.3? | [Manual](../LANGUAGE.md), [implementation](../IMPLEMENTATION.md) and [verification](../verification/README.md) |
| Why study agent usability now? | [Adoption assessment](../docs/agent-adoption.md) with public examples and limits |
| What did the five agent studies show? | [Phase 4D findings](../docs/phase-4d.md), [review procedure](../verification/README.md#review-an-edit-from-its-callers) and [roadmap](../ROADMAP.md) |
| How will PePoLa compile itself? | [0-Compiler](../docs/0-compiler.md), [readiness](../docs/compiler-readiness.md), [host interface](../docs/compiler-contract.md), [implementation plan](../docs/compiler-port.md) and [validation](../docs/compiler-validation.md) |
| Where are the earlier studies? | [Research guide](../RESEARCH.md), [offline reader](../PePoLa.html) and [section index](../PePoLa-index.txt) |

## Edit and rebuild

Edit the Markdown sources. [build.py](build.py) reads the homepage example directly and uses [Pandoc](https://pandoc.org/MANUAL.html) to render the guides and chapters, and [research.py](research.py) assembles the edition. The homepage reads the version from `Cargo.toml` and the example from [previous.pep](../examples/previous.pep). If that program changes, check `./pepola run examples/previous.pep 42` and `./pepola run examples/previous.pep 0`. The expected results are `some(41)` and `none`.

Use the approved assets under `brand/PePoLa` and the styles in [site.css](site.css) and [reader.css](reader.css). The reader embeds both logo variants and the favicon. From the project root use Python 3.11 or later and Pandoc 3.9.0.2.

```sh
python3 -B web/build.py
python3 -B web/build.py --check
```

The build covers the homepage, the playground, the guides and the reader. The logo files are part of this checkout. The check compares generated content without writing files. It reuses token counts only for unchanged research bytes. Changing a product guide alone needs no tokenizer.

## Run the playground locally

The [editor](play.js) starts a new [worker](worker.mjs) for each request. Its [WASI adapter](runner.mjs) gives the ordinary Rust CLI arguments, standard input and two output streams. It has no preopened directories. The browser runs the PePoLa interpreter and displays the CLI’s JSON and trace events. A trace includes up to 1,024 events. The editor uses `inspect` to check which file owns each of the first 32 distinct module symbols. It offers source selection only for confirmed local spans. There is no model call, upload or remote compilation. Reloading clears edits.

Use Rust 1.92.0 with the standard documentation component, Node.js 24 and Python 3.11 or newer. Install the target once. Build the desktop and browser tools from the same source and compare them before staging. Run these commands from a clean checkout with a current [source manifest](../verification/results/inputs.sha256). Choose a fresh destination each time.

```sh
rustup target add wasm32-wasip1
cargo build --release --locked --offline
cargo build --release --locked --offline --target wasm32-wasip1
node --test web/runner.test.mjs
python3 -B web/build.py --check
python3 -B web/pages.py --output target/site/PePoLa
python3 -m http.server 8000 --bind 127.0.0.1 --directory target/site
```

Open `http://127.0.0.1:8000/PePoLa/web/play.html`. The browser accepts one file up to 65,535 UTF-8 bytes and 4,096 input characters. Runs and tests have a 100,000-step budget. Traces have 512 steps. The worker also stops after five seconds or 2 MiB of combined output. Use the desktop CLI to load files from disk or build native executables.

To try a change that fools a test suite, open the [buffer exercise](play.html?example=buffer-38) in a built playground. It changes `write(v,i,n)` to `write(v,i,38)` only in the editor. All four existing tests pass. Choose **Run** with `1 7` to see the wrong result, then **Add test for main(1,7) = 11**. Edit the expression yourself and run all five tests, or choose **Use n instead of 38 and retest**. The shortcut appears only for the unchanged exercise with the new test failing. The [original](../examples/buffer.pep) stays intact.

In [panels.pep](play.html?example=panels), the rule is for `p` and `q` to agree. The starting expression compares `p` with `r` and passes three tests. Choose **Test all 8 inputs** to see the four incorrect results, then **Compare p with q and retest**. This one-file exercise uses the [Boolean study’s](../docs/phase-4d.md#boolean-replies) original expression and complete truth table.

Switching examples keeps each draft in the tab. Where the browser allows it, the address tracks the example name. Opening that address again starts with the original program and example inputs. Your changes stay out of the link. The parity tests read the actual options from the generated page, including the extra tests and replacement text.

In [strict.pep](play.html?example=strict), the two unequal cases pass. Choose **Test equal inputs** to reveal the error at `5 5`. Choose **Use lt(b,a) and retest** to run all three checks. In [length.pep](play.html?example=length) switch the input between `0.0` and `1.0e-45` to see the result round to opposite sides of 20,000,005. Run **Trace** to see the call into the embedded module.

[Pages staging](pages.py) copies only reviewed public resources, links source listings to GitHub and adds the freshly compiled module. The WebAssembly output includes separate notices for the Rust standard library and [WASI components](wasi-notices.txt). GitHub Pages uses the `/PePoLa/` project path. Keep links relative so the same examples work under a local prefix. The [workflow](../.github/workflows/check.yml) verifies the native compiler on macOS and Windows, checks generated files, compares the interpreter with the WebAssembly build and stages links. Only a successful public build of the original repository’s `main` branch can deploy.

### Check loading and recovery

Staging runs the length example in Node.js on the exact WebAssembly bytes that will be bundled. A mismatched version, value or cost stops the build before the destination is created. The [browser check](check-ui.mjs) also holds back the editor script and compiler separately, interrupts one load, simulates a page with the wrong version, then tests recovery, drafts, repairs, URL changes and library spans. It opens a disposable tab. With the local server above and [Playwright CLI](https://github.com/microsoft/playwright-cli) available, run these commands from the source root.

```sh
playwright-cli -s:pepola-check open http://127.0.0.1:8000/PePoLa/web/play.html
playwright-cli -s:pepola-check run-code --filename=web/check-ui.mjs
playwright-cli -s:pepola-check close
```

## Open the playground offline

[Download the portable site](https://github.com/MohaMehrzad/PePoLa/archive/refs/heads/site-preview.zip), extract the whole ZIP and open `index.html`. The [preview branch](https://github.com/MohaMehrzad/PePoLa/tree/site-preview) is a generated snapshot. Check the compiler version shown in the header. To build a fresh copy, first compile the browser target and check the source manifest as above. Use a new directory.

```sh
python3 -B web/pages.py --portable --output target/portable/PePoLa
```

Open `target/portable/PePoLa/index.html` and choose **Try PePoLa**. Keep the folder together. The portable copy bundles the same compiler and worker in a local script. It needs no server or network for editing, tests or traces. The 0.2.3 portable build preserves linked source listings as plain text under `source/`. External references and GitHub navigation still need a connection. Use the regular Pages build for hosting.

## Rebuild the research index

Edition 01 revision 4 has 25 chapters and 208 indexed sections. The adoption assessment and Phase 4D findings are current guides outside that index. Keep the [numeric card](../PePoLa-card.txt) and [reply archive](../PePoLa-observations.txt) byte-identical to the original study. The build checks both. Store the chapter Markdown, reader and index from the same revision together.

For changes to indexed chapters, use an isolated Python environment with `tokenizers==0.22.1` and `tiktoken==0.12.0`. Put `qwen-tokenizer.json`, `cl100k_base.tiktoken` and `o200k_base.tiktoken` in one directory. Their [fingerprints](../docs/snapshots.md) are checked before use. Set `VOCAB_DIR` to that directory and run the following commands.

```sh
python3 -B web/build.py --vocab-dir "$VOCAB_DIR"
python3 -B web/build.py --vocab-dir "$VOCAB_DIR" --check
```

This recount measures raw UTF-8 text without chat templates or model inference. It checks token round trips, file and section hashes, offsets, line spans and heading anchors. The standard check alone cannot independently recount a cached measurement. Use one chapter title, keep subsequent headings at levels 2–5 on one plain-text line and preserve established anchors. Update the edition notes if the structure changes.

## Check the result

Follow the homepage through the adoption evidence to Phase 4D and the roadmap. Open a research chapter and return to the current compiler. Exercise section links, the mobile contents menu and keyboard focus. Check light and dark modes, narrow windows and enlarged text. Confirm the [file icon guide](../integrations/README.md) and the tab icon. Run the documentation check before [assembling a matching source archive](../verification/README.md#archive-checks). Keep previously issued snapshots intact.
