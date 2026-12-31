# Evidence for the second round

[Model results](experiments.md) · [Comparison study](relations.md) · [Systems controls](controls.md) · [Timings and cleanup](baselines.md) · [Original register](sources.md)

**30 December 2026.** This chapter records the original research. Published work motivates a question, a local experiment answers a restricted version and a proposed rule says what an implementation would have to do. These controls predate the compiler. The [0.2.3 receipts](../verification/README.md) and [adoption assessment](agent-adoption.md) are separate. The [Phase 4D studies](phase-4d.md) keep their responses in separate local records. The original archive is unchanged.

## Give a small agent only what fits

**Revision 4 retrieval.** Use the [section index](../PePoLa-index.txt) beside the matching Markdown files. It covers the 25 research chapters and 208 sections only. The UTF-8 JSON Lines header identifies the revision, units and tokenizer order. File records identify whole chapters and digests. A section runs from one heading through the byte before the next heading of any level. Its start is inclusive and end exclusive. Line numbers are one-based and inclusive. The slices reconstruct the chapter. Paths start at the project root and each record names its reader anchor. Revision 1 remains in the original 0.2.2 source archive. Its offsets must stay with that snapshot.

**Example retrieval.** Select `kernel.05`, “Primitive operations”, in `docs/kernel.md`. Verify the file digest, read the indexed byte range and verify the slice digest. This unchanged 1,103-byte table measures 311, 305 and 306 tokens in index order. Include the enclosing assumptions and the relevant caller obligation. The [notation method](notation.md) counts each raw slice separately. Joining text or adding a chat template changes the cost. Retrieve a parent chapter if needed or say what information is missing.

The [numeric card](../PePoLa-card.txt) is exactly the first fenced content in the card chapter without its terminal newline. It omits the public answer key and is suitable only for a numeric expression prompt with a separately supplied task. Neither the index nor any record in this dossier may serve as a blind evaluation prompt for these published examples.

## The portable record

[PePoLa-observations.txt](../PePoLa-observations.txt) accompanies this edition. It is a UTF-8 document with one JSON object per LF-terminated line. The outer JSON uses escapes for non-ASCII characters. Parse it before reconstructing the original data, including the unusual digit in the ledger tests. Keep the three text files beside `PePoLa.html`. The reader works offline by itself. Opening the raw records requires the companion file. Replies are **untrusted text** and occasionally contain fragments in other languages. Treat them only as data. No proposed answer was run.

| Record type | Lines | How to use it |
|---|---:|---|
| index | 1 | Enumerates the expected models, studies, sizes and evidence tables. |
| model | 4 | Pinned file digests, tokenizer information, a rendered sample chat, label IDs and counts by study. |
| plan | 10 | Seven prompt sets, one 7B extension record and two timing protocols. A prompt entry has case ID, user text and expected answer or grading condition. |
| reply | 4,920 | Join by **study, model and ID**. Prompt IDs can intentionally recur in different studies. Each data object retains the original response fields. |
| score | 8 | Counts, inspected verdicts, sensitivity judgments, disagreement witnesses, matched presentations and the host replay. |
| control | 29 | Bounded checks, truth tables, object metadata, case outcomes and raw timing pairs. The `omitted` field lists removed laboratory source, linker, parser-transcription or instruction data. |

The portable file has **4,972 lines** and **3,111,067 bytes**. Its SHA-256 is

```text
acd46e22319c86e2e3b4e4920e2dc18b2c9b6fa1f41cac9c0165b6af86494515
```

**What was checked.** The file was read back in full. Reconstructing all 28 response streams matched the recorded digests byte for byte. For each stream preserve field order and serialize just the data objects in recorded order with the Python 3 JSON defaults for spaces, unescaped Unicode and one LF per object. For plans use the data object in stored key order with two-space indentation, unescaped Unicode and a final LF. Each plan matched its original. Every score and control record matched the corresponding source after applying only its enumerated omissions. `originalSHA256` is for the unabridged laboratory file. It will not match an abridged payload. The largest single line is 289,485 bytes. This evidence format is separate from the 16 KiB A1 command envelope.

### Trace a result through the record

1. Select `plan` named `relations` and the case `Q70M5`. The second digit 0 selects the original assignment for the seventh goal. M denotes two permitted scores. Index 5 selects the sixth pair, (2,1). The stock before removal exceeds the stock after by exactly one. Expect 1.
2. Select the `reply` with study `relations`, model `Qwen2.5-Coder-7B-Instruct-4bit` and that same ID. The chosen digit is 0. Compare the two stored scores in order 0, 1. In this case the wrong choice still satisfies the format.
3. Join the five other M replies for that mapping. Read `point-witnesses` for Q70. The model gave `000100` and the reference is `000001`. Its two answers in the greater-than class agree with each other even though the required results differ. A separate inconsistency in the less-than class comes from a model error.
4. Repeat with `forms` and the final character indicating forward or reversed guide order. The forms IDs are different. Compare the complete answer with its listed spelling, then require all four variants to pass before recording a robust goal.

## What ran on each model

Pipelines ran locally on an Apple M4 Pro with 24 GiB memory. The workloads used no remote inference or uploaded project material. Each configuration answered 1,230 requests, 410 by free generation and 820 by constrained one-token selection. Models in this table are the only tested configurations. “7B” always refers to the four-bit community conversion.

| Configuration | Revision | Input tokens | Output tokens |
|---|---|---:|---:|
| SmolLM2-135M-Instruct | `12fd25f77366fa6b3b4b768ec3050bf629380bac` | 251,961 | 16,533 |
| Qwen2.5-Coder-0.5B-Instruct | `ea3f2471cf1b1f0db85067f1ef93848e38e88c25` | 226,128 | 7,578 |
| Qwen2.5-Coder-1.5B-Instruct | `2e1fd397ee46e1388853d2af2c993145b0f1098a` | 226,174 | 8,454 |
| mlx-community/Qwen2.5-Coder-7B-Instruct-4bit | `019cc73c45c770444708a6dd8690c66243cc5c80` | 226,145 | 2,441 |

The file totals are 930,408 input tokens and 35,006 output tokens. Tokenizers differ. Adding these counts audits bookkeeping only. The totals cannot determine prices, efficiency across families or task independence.

- **Weights and files.** Check the repository revision and model-file size and SHA-256 against the saved distribution manifest. For ordinary repository blobs check the corresponding Git object identity. The model records also retain SHA-256 for each local file used. No model weights or credential data are in the documentation.
- **First three configurations.** Python 3.13.12, PyTorch 2.9.1 CPU, Transformers 4.57.3, tokenizers 0.22.1, float32 eager attention, evaluation and inference mode, deterministic algorithms, seed zero, four compute threads, one interop thread. Greedy free generation, one beam, no sampling. Inherited repetition penalties were default 1, 1.05 and 1.10 respectively. Sampling-only settings can produce warnings under greedy decoding. Constrained runs took raw next-token scores before any such penalty.
- **7B configuration.** Python 3.13.12, MLX 0.33.0, MLX LM 0.32.2 on Apple GPU, four-bit weights in groups of 64, Transformers 5.27.1, tokenizers 0.23.3. New attention cache per prompt. Seed zero. Plain greedy selection without a repetition penalty. Stop IDs 151643 and 151645. There was no model-size-only intervention.
- **Input.** Fresh single user message with the local chat template, its default system text and generation prompt. The raw threshold C setting used tokenization without extra special tokens. No persistent conversation, tools or external retrieval. The P3 repair receives the exact prior diagnosis inserted at `{DIAG}` as a JSON string. P5r was conditional on the trimmed literal `other` and never triggered. Charge repeated context in every case.
- **Output.** Maximum 64 new tokens, except 32 on the threshold study. For free replies, decode the recorded output IDs with special tokens skipped and automatic space cleanup disabled. Count all emitted IDs including stops. For constrained replies select the first maximum of the recorded scores and stop after one token. The menu order is `1,2,3,other`, with 4 replacing the last label in numbered fallback cells. Threshold labels run from 0 through 9. Point labels are 0 and 1. An omitted `out_tokens` field in a masked record means one. `unmasked` is a raw top vocabulary ID. It is not a full free response.
- **Verification.** Reconstructed every request in the order actually sent with the pinned tokenizer. All recorded prompt lengths matched. Decoding all 1,640 free outputs matched the retained replies. All 3,280 constrained replies matched the first largest recorded label score and every designated label was one token. This checks serialization, selection and record integrity. It does not recompute the model weights' predictions. Concurrent jobs, backend differences and warmup make per-request elapsed fields unsuitable for comparing model speed.

## Reproduction map

Use study names exactly as stored. Early plans name their original models. The paper and extension records add later replications. The latest configurations did not become part of the earlier study design retroactively.

| Plan | Actual requests per model | Reconstruction key |
|---|---:|---|
| `study` | 60 | G generation, R reading, M menu. First six task families. The original surrounding ASCII whitespace rule includes vertical tab and form feed. |
| `menu` | 460 | 24 repeated M prompts under a mask, four copy controls and 432 F rows. F IDs encode task number, surface, absence bit, example bit and permutation. |
| `paper` | 8 | P0, P1, P2, P3d, P3r, P4, P5, P6. P5r is in the plan only. See the inspected adjudications. |
| `threshold` | 72 | D direct or B boundary, digit k, G expression, S free digit, M masked digit or C masked raw prefix. |
| `escape` | 216 | Append D for digit 4 or W for the word other and 0 or 1 for an explicit fourth line absent or present. W0 reuses the matching `menu` record. |
| `relations` | 270 | Q, goal 1…9, mapping, K or P expression, T table, or F or M point with an index. Match order behavior, not stylistic preference. |
| `forms` | 144 | Same nine goals and two assignments with N name, S symbol, C call or I infix. Last digit chooses guide order. |

Free generation and paper answers required judgment about format and meaning. The adjudication table records an inspected reason for each writing and paper reply. It does not automatically recognize every semantically equivalent program. A second reading checked the accepted lists and a relaxed-vocabulary sensitivity analysis. These reviewed labels remain open to dispute. Neither the scorer nor an independent reviewer executed model text.

### Controls and their limits

| Group | Saved records | What remains out of scope |
|---|---|---|
| Core | `grammar`, `arithmetic`, `finite`, `truth`, `frame-proof` | Syntax classifications and check formulas cannot certify a checker, lowering or soundness theorem. The baseline graph is a textual fixture. |
| A1, R and T | `revision-checks`, `publication`, `storage-audit`, `scope`, `channel`, `native-threads` | Finite transitions assume serialized decisions. The storage race used fixed local rows. Native counters observe particular events. There is no memory model proof. |
| Embedded | `frame`, `linked`, `image-repeat`, `stack-region`, `image-access` | The initial linked record has one array per architecture. Rebuilds preserve separate arrays. The read audit records high offsets, violation counts and access digests, without full instruction histories. |
| Backend | `ledger`, `ledger-guard`, `ledger-text` | Original integrity checks were run-time assertions. Later read-only inspection retained the final states, and an extra run retained every invalid text outcome. No power-loss evidence. |
| Application and graph | `applications`, `graph-order` | State tables and graph decisions. No user-facing application or infrastructure deployment. |
| Geometry and simulation | `geometry`, `world`, `world-repeat`, `world-mismatches` | Reference states, visibility counts, stream digests, anonymous worker ranks and per-tick errors. No captured GPU frames or raw multi-gigabyte world streams. |
| Developer workflow | `go`, `rust`, `iteration`, `python-only` | Native control summaries and nanosecond measurements. No implementation or performance estimate for PePoLa. |

**Where raw material lives on the research Mac.** All paths here are relative to the user's home. The original sources are under `Library/Caches/PePoLa/research-20261230/`. The sibling `round2-20261230/` contains an unmodified `edition00/`, its starting manifest, the additional `sources/`, `checks/` and selected plain-text laboratory methods in `methods/`. The latter preserve analysis details for inspection, including scoring logic, timing, emulation and local model procedures. The derived menu replay in `checks/host-filter.json` uses existing `menu` prompts, `reply` rows and the `finite` record. Its two counting methods are `hostfilter.txt` and `recountHost.txt`. It adds no prompts to the portable data. The `publication` study is recorded in `checks/publication.json`, with `dbRace.txt`, `verifyRace.txt` and `readStorage.txt` in the methods folder. The read-only snapshots in `storage-audit` let a reader compare the observed rows with the primary study. Original databases were disposable. The methods are research notes. They do not constitute a packaged runner or a complete environment. Some early work is represented by inputs, formulae and observations only. Raw records also include superseded intermediate scoring files. Use the eight score tables named by the portable index for the issued edition. For the final file-level check use `verifyEdition01.txt`. Two earlier checks, `verifyPortable.txt` and `verifyIssued.txt`, correspond to superseded exports.

Each raw reply stream is named by the configuration key, a dot and the study name with a `.jsonl` extension. Omit the study name and the preceding dot for `study`. Local disk caches can be removed by the operating system. Keep the portable file for the audit trail. Source URLs, versions and digests let another reader check a fresh capture. Live documents can change. No external timestamp service, model inference provider or publishing operation was used.

## Additional source register

The [original 60](sources.md) and the 52 additional response bodies below cover 112 distinct URLs. They include model directories, manuals, tool references and related papers. They are not 112 independent scientific studies. Captures were selected for the design questions, not sampled as a systematic review. The 52 bodies were checked against the file-name and digest list. Model weight files and the individual laboratory results are separate from these counts. A challenge page for a distribution site was excluded. The release metadata is recorded instead.

| Source | Local capture | Use and limit |
|---|---|---|
| [Pezeshkpour and Hruschka · NAACL Findings 2024](https://aclanthology.org/2024.findings-naacl.130.pdf) | `choice.pdf` | Option ordering in multiple choice. Motivates permutation controls. |
| [Hasan et al. · Small language models, v4](https://arxiv.org/pdf/2507.03160v4) | `small.pdf` | Twenty models and five code benchmarks. No transfer of success rates. |
| [Rashid et al. · SWE-PolyBench v3](https://arxiv.org/pdf/2504.08703v3) | `bench.pdf` | Repository tasks and execution-based evaluation. |
| [Qwen2.5-Coder 0.5B · model tree](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct/tree/ea3f2471cf1b1f0db85067f1ef93848e38e88c25) | `qwenmodel.html` | Pinned files for the first coding model. |
| [SmolLM2 135M · model tree](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/tree/12fd25f77366fa6b3b4b768ec3050bf629380bac) | `smolmodel.html` | Pinned files for the small general instruction model. |
| [Transformers 4.57.3 · Chat templates](https://huggingface.co/docs/transformers/v4.57.3/en/chat_templating) | `chat.html` | Role serialization and generation prompt. |
| [Transformers 4.57.3 · Generation](https://huggingface.co/docs/transformers/v4.57.3/en/main_classes/text_generation) | `generate.html` | Sampling settings, token limits and decoding configuration. |
| [Lark · How to use Lark](https://lark-parser.readthedocs.io/en/stable/how_to_use.html) | `guide.html` | Strict mode checks. A shared grammar can contain the same mistake under two algorithms. |
| [Z3 Guide · Bitvectors](https://microsoft.github.io/z3guide/docs/theories/Bitvectors/) | `z3.html` | Width and signedness of comparisons. |
| [Clang 18.1.8 · Cross compilation](https://releases.llvm.org/18.1.8/tools/clang/docs/CrossCompilation.html) | `cross.html` | Target selection precedent. Actual object test used Apple Clang 21. |
| [SQLite · Atomic commit](https://www.sqlite.org/atomiccommit.html) | `atomic.html` | Rollback-journal sequence and storage assumptions. |
| [Linux 6.6 · DMA controller API](https://docs.kernel.org/6.6/driver-api/dmaengine/provider.html) | `dmaengine.html` | Controller-side completion responsibilities. Device specific. |
| [Khronos Vulkan 1.3.296 · Resources](https://raw.githubusercontent.com/KhronosGroup/Vulkan-Docs/v1.3.296/chapters/resources.adoc) | `vklife.adoc` | VUID-vkDestroyBuffer-buffer-00922. The direct reference page denied capture, so the pinned source is used. |
| [Linux · DMA Engine API Guide](https://docs.kernel.org/driver-api/dmaengine/client.html) | `dmaclient.html` | Asynchronous termination, synchronization and lifetime. |
| [POSIX · Timed wait](https://man7.org/linux/man-pages/man3/pthread_cond_wait.3p.html) | `timed.html` | Atomic release and wait, predicate checks and clock semantics. Manual mirror. |
| [Linux · rename(2)](https://man7.org/linux/man-pages/man2/rename.2.html) | `rename.html` | Namespace replacement. No portability claim for other operating systems. |
| [Linux · fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html) | `fsync.html` | Persistence of data and directory entries. |
| [SQLite · Transactions](https://www.sqlite.org/lang_transaction.html) | `transact.html` | When an immediate transaction starts and how it contends. |
| [SQLite · PRAGMAs](https://www.sqlite.org/pragma.html) | `pragma.html` | Journal and synchronous setting definitions. |
| [Unicorn · CPU emulation](https://www.unicorn-engine.org/docs/tutorial.html) | `unicorn.html` | Instruction execution, memory mappings and register access. Hardware peripherals excluded. |
| [Transformers 4.57.3 · Qwen2](https://huggingface.co/docs/transformers/v4.57.3/en/model_doc/qwen2) | `qwen2.html` | Model call and final logits. |
| [Transformers 4.57.3 · Llama](https://huggingface.co/docs/transformers/v4.57.3/en/model_doc/llama) | `llama.html` | Architecture interface for SmolLM2. |
| [PyTorch 2.9 · argmax](https://docs.pytorch.org/docs/2.9/generated/torch.argmax.html) | `argmax.html` | Single-label selection and tie behavior. |
| [Qwen2.5-Coder 1.5B · model tree](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct/tree/2e1fd397ee46e1388853d2af2c993145b0f1098a) | `medium.html` | Pinned files for the first exploratory replication. |
| [Zig · C toolchain](https://ziglang.org/learn/overview/) | `zigcc.html` | Cross-compiling C. The language precedent in edition 00 uses a separate reference version. |
| [LLD · Linker scripts](https://lld.llvm.org/ELF/linker_script.html) | `lld.html` | Reference for section placement. Actual ELF segments were inspected. |
| [Python 3.14 · graphlib](https://docs.python.org/3.14/library/graphlib.html) | `graph.html` | Cycle detection and a task that never becomes ready. |
| [Python 3.14 · os](https://docs.python.org/3.14/library/os.html) | `os.html` | Replacement and process exit controls. |
| [PyPI · ziglang 0.15.2 release metadata](https://pypi.org/pypi/ziglang/0.15.2/json) | `zigpkg.json` | Distribution record for the tool used in the second C control. Package-page challenge excluded. |
| [Solar-Lezama · MIT synthesis lecture 17](https://people.csail.mit.edu/asolar/SynthesisCourse/Lecture17.htm) | `cegis.html` | Candidate separation and counterexample-guided synthesis. |
| [MLX community · Qwen2.5-Coder 7B four-bit](https://huggingface.co/mlx-community/Qwen2.5-Coder-7B-Instruct-4bit/tree/019cc73c45c770444708a6dd8690c66243cc5c80) | `mlxsnap.html` | Pinned derivative weights. Separate runtime, distinct evidence. |
| [MLX LM 0.32.2](https://raw.githubusercontent.com/ml-explore/mlx-lm/v0.32.2/README.md) | `mlxlm.md` | Local inference package. No hosted inference. |
| [MLX · argmax](https://ml-explore.github.io/mlx/build/html/python/_autosummary/mlx.core.argmax.html) | `mlxarg.html` | Single-token greedy selection. |
| [Hoeffding · 1963](https://userpages.cs.umbc.edu/lomonaco/f08/643/hwk643/Hoeffding.pdf) | `hoeffding.pdf` | Theorem 2, page 16, equation 2.6. Independent bounded observations. |
| [NIST · Bonferroni method](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm) | `bonf.html` | Simultaneous interval error control. |
| [statsmodels · McNemar](https://www.statsmodels.org/stable/generated/statsmodels.stats.contingency_tables.mcnemar.html) | `paired.html` | Exact paired test under its null. No score significance claim in this edition. |
| [Go · runtime](https://pkg.go.dev/runtime) | `goruntime.html` | Stack capture and scheduling primitives. Stack labels are observed behavior. |
| [Go · cmd/go](https://pkg.go.dev/cmd/go) | `gocmd.html` | Build, run and cache controls. |
| [Python 3.14 · time](https://docs.python.org/3.14/library/time.html) | `pytime.html` | Nanosecond performance timer for iteration controls. |
| [Python 3.14 · command line](https://docs.python.org/3.14/using/cmdline.html) | `pycmd.html` | Isolated script execution and bytecode-write control. |
| [Rust · E0502](https://doc.rust-lang.org/error_codes/E0502.html) | `rerr.html` | Incompatible borrows. Actual diagnostic locations checked separately. |
| [Rust · Rc](https://doc.rust-lang.org/std/rc/struct.Rc.html) | `rc.html` | Reference-counted ownership and weak handles. |
| [Rust · Drop](https://doc.rust-lang.org/std/ops/trait.Drop.html) | `rtrait.html` | Resource destruction on ordinary exits. Forgetting is documented separately in the original register. |
| [ELF · Program headers](https://man7.org/linux/man-pages/man5/elf.5.html) | `elf.html` | Distinguish loadable segments from other header records. |
| [GNU ld · Options](https://sourceware.org/binutils/docs/ld/Options.html) | `gnuld.html` | Meaning of the stack-size header. A reference for the format only. The observed linker came with Zig. |
| [Rust · ScopedJoinHandle](https://doc.rust-lang.org/std/thread/struct.ScopedJoinHandle.html) | `join.html` | Explicit native join and thread-local destructors. Compare with the version installed for the control. |
| [Rust · SyncSender](https://doc.rust-lang.org/std/sync/mpsc/struct.SyncSender.html) | `sender.html` | Full and disconnected send outcomes. |
| [Rust · Barrier](https://doc.rust-lang.org/std/sync/struct.Barrier.html) | `barrier.html` | Rendezvous for the two producers and a coordinator. |
| [Rust · sync_channel](https://doc.rust-lang.org/std/sync/mpsc/fn.sync_channel.html) | `syncchan.html` | One receiver and bounded capacity. |
| [IETF · RFC 6902, HTML](https://www.rfc-editor.org/rfc/rfc6902.html) | `patch.html` | Anchor for the test operation. Same specification as the original plain text capture. |
| [IETF · RFC 8259, HTML](https://www.rfc-editor.org/rfc/rfc8259.html) | `json.html` | Anchor for the object member rule. Same specification as the original plain text capture. |
| [OpenAI · tiktoken](https://github.com/openai/tiktoken) | `tiktoken.html` | Reference for the tokenizer package used in the notation study. The two vocabularies are in the original register. |

## Source fingerprints

SHA-256 of the saved response bodies in table order. These fingerprints cover the bytes received, not text extracted for reading.

```text
4d0fecf2b1da9544112c286a699f8873b0c7a4ce2f38f400bf09db5f10659624  choice.pdf
36b71268ecc67b6271bdb7064f007cf35bf46ecc38685d5561dd69231198fe4f  small.pdf
0aa5166d646f0e74eb4e9c5118bdd44dc9da59f59c6dd93899512b3159ddef23  bench.pdf
00f250b925a8b9997a526e181d8499c15d097e8c54a4935f667e3be1a7431773  qwenmodel.html
e79150dfda5199344ee16c4b1a2a28c9cdaf9b3cac6fc5d49e41542422432edb  smolmodel.html
7e05d5be31c5a41234bb7f2ac0388fd7fbe2b6d6af2a7834a314713c7d504c84  chat.html
fc0c103926d78b58f621d441cda9fecbe3309e7e32531527ee37af3a62ef583c  generate.html
b8ac0c0a80a47b0dbf91a25f913d8dc56a6d2aebada453e5bbfa34f10849118d  guide.html
218d41d12aef67ad2f7564d52002cafb2f8505f0347c2a846a02693e6b8f9e6e  z3.html
8c6bfa9a9b77035435584223c77e5f701ad52b87616ba2c95c2eeee5f86ebed5  cross.html
5a5be7b660217c9408c8a81eaf2faa2d08832ed3790f895a0a713916ad856ea1  atomic.html
b79ced25e24c1bce0d236532368ff270d5b8e470810bc8edd9defc84418b3716  dmaengine.html
bfd654066ec2d7aeb61ba66a87dc0237b6259d80335dec9ea2836a5aeef237e6  vklife.adoc
a31ea33c7e4ac5ed82398b18bb3972d901cf916b12e370c276ff7d1d532651be  dmaclient.html
29b103b6ae3c08c4ae01c5aaf2cb8e1599e85b6d3322af2047f423ed2a500f6c  timed.html
25ba7e2df88033d1865eb5b0310ba626f900b3c86b342c74b930ac7d36dfd444  rename.html
a86bdf2f34ded7148beca122e99d07715702bbf167a481e8162ec66ea52c82ab  fsync.html
b65dc308fd9e0ce471844c97366a4f5ad3a1f42833a3b19486ad7d6555a8e24e  transact.html
131d64abf397899fcc94275e3f0715627c4a14c1b04414b631058ee7f59b31fd  pragma.html
99989f641d921f03ba5f422633516a4522ecc90715b2aef4e377ffdf5edd833d  unicorn.html
7c2aaf7dc244ad2de2f16ad55b261024a680129a15438e1eacf47eca33616c69  qwen2.html
49d6b96380bad33da760245fb22bfc9672f497fbb602429b5ef58afe402c5c28  llama.html
1174dcd7c2e2e589acc309ab8144569742ade8f8060cb4cc155fa40b7fe943a1  argmax.html
6decfe1d783d87d753ee982317caafea69557178955cc75ebc31ac6f10eb1ce1  medium.html
aa155623b376368ea4bd98acf0a244c5da6926c3c6a2690cc84a5c14c496bd96  zigcc.html
c5fc7635f2d5bc52eeac67e11fa0c6097cad32f5e88f9ab08e9211dfd967fbad  lld.html
23cbd463c22f54909921ceaa9e3466120b94d558ab9b75ed7b7eb52e6511409a  graph.html
4b6e18098250815ce9032dbecb681e92e841cda98dca6da1baf4128edca93bb3  os.html
3745935a7ba4a35a902cb5f40f411ff1849fdba2b5a8843fad29937ee4b3af62  zigpkg.json
043d13e1dd5180e31badd7d08fa31c0f6c60dc98ef94a35758ef878d2939d6a8  cegis.html
6db13a3d3d31b0d4a7dc50b191a9ada00a162e7465a3e669b67239bff1d36d66  mlxsnap.html
fc4dc67d70ca364ef8c2f94e84d170072d3c5f4fdfd2aa7a7be7a38a6b3d0008  mlxlm.md
ae2263ebbafd8860bab26c1584b1684e78abe8406181b2bfc45a12ace45c030f  mlxarg.html
66d9e9caff3dbc403f80dbd6304feb93cf2eb7d2d7f50e5abfa49413feccf8bd  hoeffding.pdf
bc4dd93d8a9eb78bde259473ce04ba80f2cc821eb7b6da2676979c621a7ee863  bonf.html
03c61c14cd07c492bb35f87dca5fe4899f2e9a0fac500ff90ce914dd48ed0560  paired.html
1b5aa2c5a10be61d28abba739d388d3a8a4b826b08fd6b1e9f5c049493e4d140  goruntime.html
4ad935affa9211843e3a9ea59620121ae4b44ec0821f5c1586af85a743167298  gocmd.html
997266e83441e5b965034df4254d97c6867c493ff55b8fc042a5ce41cf2466a8  pytime.html
99f527afa4fcae111c49a725219be372a12ac4f747cbbba74ad4d3d8f1d21001  pycmd.html
addbf6c746a0be3c096a13bb08b485ce74b46c58dbf1a588a4fc76a1046f61fc  rerr.html
6bdc911e41067d97b376742b18b8e3ef79fad07e8eccdde1c422fae2f8eeb061  rc.html
0dc091bbd4f6193c50105012ede52e4515b6ad1d708039f2c126ff2df28bee12  rtrait.html
d802fd6820b97061b61b45653e7af95b52f620e09dc6890f38e3eeec5c69c2a9  elf.html
0f235ad961de9aaddadb042818b2187f3b6c17960631d0c86c4f27d18c79f136  gnuld.html
abf81624a35d14e991d3e916c6f0ca5c44a113642d7ac26bd20ea7ed859ef836  join.html
dd024f66c851d73a26cc9079646c9c72dc44fa649a30556232fb535b245fabec  sender.html
511a9574d3a807c6c851d350eb0e349f6ce68da59e52427a9a8be1ea6b970f8b  barrier.html
b8760632fe9fed19ce9329c063bbc0beb14667aac771e0a691e04eaec1f480a9  syncchan.html
1b29294d08470db81223324debb8298d4dfa26ceb1e40a555a1c402338134db7  patch.html
5302d6ccb6cf221817bdd1f8cd7221661d4519372e0ac0b4cf641e11e8037de7  json.html
9b9655fc1eaa761b43726e79dae3a15bdb0e26a695586697741b7b8bee6b1ec2  tiktoken.html
```
