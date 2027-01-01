<a href="index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa 0.2.3 language manual

[Run the examples](README.md) · [Toolchain and ABI](IMPLEMENTATION.md) · [Checks](verification/README.md)

PePoLa programs compute typed results from typed inputs. A calling process supplies arguments, limits work and reads the result. Files use UTF-8 with the extension `.pep`. Use `pepola doc --json` for the installed compiler’s forms, embedded libraries, diagnostic codes and limits.

**Scope.** This manual describes the named-module and K language accepted on Apple silicon macOS, Linux (Ubuntu 24.04 LTS ARM64 and x86-64) and 64-bit Windows (x86-64), including Phase 5 bounded buffers, scoped read-only files, explicit effect sets and resource accounting. Source has the same meaning whether an agent writes it directly or proposes one replacement. [Phase 4D](docs/phase-4d.md) adds optional diagnostic and review tools in the source checkout. The JSON protocol version stays the same.

## First read

```pepola
module fare
enum kind(child,adult)
struct ticket(price:u32,paid:bool)
fn fare_for(k:kind)->u32!{}=match(k,child,3,adult,7)
fn main(k:kind,cash:u32)->ticket!{}=let(cost,fare_for(k),ticket(cost,if(lt(cash,cost),false,true)))
fn test_exact()->bool!{}=eq(main(kind(adult),7),ticket(7,true))
fn test_short()->bool!{}=eq(main(kind(child),2),ticket(3,false))
```

Save as `fare.pep`. Calling `./pepola run fare.pep 'kind(adult)' 7` returns `ticket(7,true)`. The `!{}` declares an empty set of external effects. Functions may use local variables and can trap. Each body consists of one expression. A test is a function beginning with `test_` that takes zero arguments and returns `bool`.

## Files and packages

The first token selects the grammar. `fn` selects K. `module name` enables the extensions below. A K function named `set` retains its original meaning. The [K program rules](IMPLEMENTATION.md#original-k-program-rules) describe the running compiler. [Research Edition 01](docs/kernel.md) preserves the earlier design, including historical status and trap names.

```text
file         = function+ | module
module       = "module" name import* definition* function*
import       = "use" name
definition   = "struct" name "(" field ("," field)* ")"
             | "enum" name "(" name ("," name)* ")"
field        = name ":" type
function     = "fn" name "(" [field ("," field)*] ")" "->" type "!" "{" [effect ("," effect)*] "}" "=" expression
effect       = "alloc" | "cancel" | "io"
type         = "u8" | "u32" | "i32" | "f32" | "bool" | "unit" | "text"
             | "byte_buf" | "file" | "io_error" | "io_failure" | name
             | "array" "(" "u8" "," unsigned ")"
             | "list" "(" type "," unsigned ")"
             | "option" "(" type ")" | "result" "(" type "," type ")"
expression   = literal | name | name "(" [expression ("," expression)*] ")"
```

This describes the outer syntax of a named module. The checker gives each form its arity, binder positions, labels and types. A name starts with `a` through `z` and continues with lowercase ASCII letters, digits or underscore. Use spaces, tabs, CR or LF between tokens as needed. There are no comments, infix operators, implicit returns from blocks or trailing commas. The canonical formatter writes one declaration per line with LF and retains literal spelling. Formatting a package prints the entry file only.

- A directory resolves to `main.pep`. The root module’s name can differ from its file name. `fn`, `module`, `use`, `enum` and `struct` cannot be module names. A package contains the root and its reachable imports.
- `use motion` resolves a regular, non-symlink sibling `motion.pep` declaring `module motion`. Local imports require a file entry. `use math`, `use geometry` and `use strings` always load embedded source, even if the root has the same name. `inspect` identifies embedded source with `embedded: true`. There is no registry or search path.
- Import a module directly to spell its types, call its functions, construct its data or select its fields and variants. A transitive import does not grant that access. A shared dependency is loaded once. Duplicate imports and cycles fail.
- Define a field’s named type before using it. Types are nominal. Two sibling modules may both define `state` and `helper`. Their records are distinct even with identical fields. Each module rejects duplicate or reserved declarations and declarations that conflict with a direct import. Duplicate field or variant labels also fail. Function parameters and local bindings are distinct across the whole function, including different arms. They cannot shadow visible functions or types.
- If two direct imports supply `helper`, both imports can coexist. A reference to `helper()` in that module fails with `N001` and names both modules. Use a distinct exported name or remove an import. A dependency’s indirect import does not reserve the spelling.
- Forward calls are allowed. The entire call graph must be acyclic, including dead arms. The runner defaults to the root `main` or the sole root function. `test` runs all loaded tests, including imported ones.

For tools, `--entry motion::advance` selects an exact function in the loaded graph. Use a qualified selector when a short name is shared. If the root is named `math`, its selector is `root::math::NAME` and the embedded library owns `math::NAME`. This also applies to `geometry` and `strings`. These selectors belong to the command line. Calls and constructor values in PePoLa keep their short spelling. Printed types and test or diagnostic symbols can be qualified to distinguish declarations.

## Values

| Type | Source example | Rule |
|---|---|---|
| `u32` | `42` | 0 through 4,294,967,295 |
| `u8` | `u8(255)` | 0 through 255, literal payload only |
| `i32` | `i32(-7)` | −2,147,483,648 through 2,147,483,647, literal payload only |
| `f32` | `-1.25e-3` | Finite binary32 with a decimal point |
| `bool`, `unit` | `true`, `false`, `unit` | Conditions require booleans |
| `text` | `"世界"` | At most 255 UTF-8 bytes after decoding |
| `array(u8,N)` | Parameter supplied as `[1,2,3]` for N = 3 | Immutable caller-provided bytes, exact length |
| `list(T,N)` | `list(1,2,3)` | One through 256 elements, all one type, length is part of the type |
| `option(T)` | `none`, `some(7)` | Absence or one payload |
| `result(T,E)` | `ok(7)`, `err(u8(1))` | Success or domain error, both ordinary values |
| `byte_buf` | `buf_new(64)` | Owned heap-backed byte buffer (max 1 MiB); linear ownership, not copyable |
| `file` | Bound by `using_file(slot,f,body)` | Scoped read-only host file view; cannot be stored, copied or returned |
| `io_error` | `io_error(read_failed)` | Built-in resource/I/O error tag (`open_denied`, `open_failed`, `read_failed`, `close_failed`, `close_uncertain`, `cancelled`, `alloc_failed`, `quota_exceeded`) |
| `io_failure` | `io_failure(primary,secondary,omitted)` | Built-in structured failure record with primary `io_error`, optional first cleanup `io_error` and `u32` omitted count |
| Record | `ticket(7,true)` | Positional construction in field order. `field(t,price)` reads by label. A record holding an owned field is itself owned. |
| Enum | `kind(adult)` | One label, no associated payload. `match(k,child,3,adult,7)` covers every variant in order. |

Use an unsigned decimal for a list or array length. A name or fractional length is a syntax error (`P001`, exit 1). A valid integer outside the allowed range gives `L001`, exit 4. K arrays accept 0 through 65,535 bytes. A named module must also fit the 4,096-cell layout limit. A field or variant from an indirect import requires a direct `use` of its defining module (`N001`).

Unsigned decimal spellings have no sign or leading zeroes, except `0` itself. Signed integer source uses `i32(n)` with a canonical signed decimal. `i32(-0)` is invalid. A float has an optional minus, an integer part with no redundant leading zeroes, a point and at least one fractional digit. An optional lowercase `e` takes an optional minus and an unsigned decimal exponent. No plus sign, NaN or infinity is accepted. Float literals are at most 64 bytes. A nonzero decimal may round to zero. Signed floating zero is normalized to positive zero.

The printer uses `.0` for integral floats of magnitude at most 16,777,216. Otherwise it prints up to nine significant decimal digits with a decimal point, dropping redundant trailing fractional zeroes and omitting exponent zero. A valid spelling may change when printed as a value. `1.0e-45` prints `1.40129846e-45`.

### Operators and evaluation

| Form | Meaning |
|---|---|
| `add(a,b)`, `sub(a,b)`, `mul(a,b)`, `div(a,b)` | Equal numeric types. Integer arithmetic is checked. Integer division truncates toward zero. |
| `rem(a,b)`, `wrap_add(a,b)` | Integer remainder with the sign of the dividend. Wrapping addition is unsigned only. |
| `lt(a,b)`, `eq(a,b)` | Numeric ordering. Named modules support structural equality of any two values of one type. K equality accepts unsigned integers or booleans. |
| `widen(b)`, `to_f32(n)`, `sqrt(x)` | Exact byte-to-word widening, possibly rounded integer-to-binary32 conversion and nonnegative binary32 square root |
| `let(x,a,b)` | Evaluate `a` once and bind its value to `x` for `b`. The initializer must establish its own type. |
| `if(c,a,b)` | Evaluate the condition once. Execute exactly one arm. |
| `opt(o,absent,x,present)` | Choose the absent arm or bind the payload as `x` in the present arm. |
| `res(r,x,good,e,bad)` | Choose one arm and bind only its payload. |
| `fold(n,i,a,seed,step)` | Evaluate the `u32` count then seed once. For each index from zero to `n-1`, replace the accumulator with `step`. Zero iterations return the seed. |

All declarations and branches must check. A known result type can supply the type of `none`, `ok` or `err`. In a position that must infer a type, `some(x)` needs an independently typed payload. For example, `let(x,none,...)` supplies no type for `x`. Put the absence in a typed function result or argument. When a branch expression has no surrounding type, its first arm determines the type for later arms.

Ordinary operands and calls evaluate left to right. The first reached trap stops execution. An unchosen arm cannot trap at runtime. Any division or remainder by zero traps. Dividing or taking the remainder of the signed minimum by −1 traps as overflow. A negative square root traps with `trap.domain`. A nonfinite result traps with `trap.nonfinite`. Use a result or option and an explicit guard to handle expected failures in the program.

### Read a comparison at the boundary

For already-bound `u32` values `a` and `b`, use the following expressions. Check the equal case first when the requirement says “at least”, “at most” or “exceeds”.

| Required result | Current expression | `a < b` | `a = b` | `a > b` |
|---|---|---|---|---|
| Less than | `lt(a,b)` | true | false | false |
| At most | `if(lt(b,a),false,true)` | true | true | false |
| Equal | `eq(a,b)` | false | true | false |
| Different | `if(eq(a,b),false,true)` | true | false | true |
| Greater than | `lt(b,a)` | false | false | true |
| At least | `if(lt(a,b),false,true)` | false | true | true |

In `fare_for`’s caller, paying exactly the fare succeeds. A requirement for **more** than the fare would exclude equality. The relation columns describe inputs. Use named calls in source. Reversing two arbitrary expressions can change the first trap or the order of mutation. Evaluate each operand once in the required order before comparing the bound values. Include any new `let` and expression entries in the fuel budget.

For a two-parameter `main` in the supported subset, the [order checker](verification/README.md#check-an-ordering-requirement) can verify one row for every possible pair of `u32` inputs. A failing result includes a specific counterexample. [Try the equality mistake](web/play.html?example=strict).

### Text and collections

The five string escapes are `\"`, `\\`, `\n`, `\r` and `\t`. Raw control characters below U+0020 are forbidden inside a literal. There is no Unicode normalization. `len(s)` counts bytes, `chars(s)` counts Unicode scalars, and `at(s,i)` returns the scalar at index `i` as `option(u32)`. For `"A🌍"` the three answers at index 1 are `5`, `2` and `some(127757)`. A displayed grapheme can contain several scalars.

`concat(a,b)` traps with `trap.capacity` above 255 combined bytes. Import `strings` and call `try_concat(a,b)` to obtain `none` on overflow. For arrays and lists `len` counts elements and `at` returns an optional element. All indices are zero-based `u32`. `updated(xs,i,v)` produces an optional new list. Out-of-range indices give `none` and the original list stays unchanged.

### Variables and owned lists

```pepola
module sample
fn main(i:u32)->list(u32,2)!{}=own(buf,list(1,2),let(changed,edit(buf,v,write(v,i,42)),move(buf,next,freeze(next))))
fn test_written()->bool!{}=eq(main(1),list(1,42))
fn test_no_write()->bool!{}=eq(main(2),list(1,2))
```

- `var(x,init,body)` creates a local mutable value. `set(x,value)` preserves its type and returns `unit`. `seq(a,b,...)` takes 2 through 64 expressions. All but the last yield `unit`. The result is the final value.
- `own(buf,list(...),body)` gives a local name exclusive control of a fixed list. The owner is separate from ordinary, copyable value expressions. It expires at scope exit.
- `borrow(buf,v,body)` locks the owner for reading while `v` allows read operations (`len`/`at` on fixed lists; `buf_len`/`buf_cap`/`buf_at` on `byte_buf`). Multiple nested read-only `borrow`s on the same owner may coexist. `edit` requires exclusive ownership (no active reader or writer) and also allows mutation (`write(v,i,value)` on fixed lists; `buf_push`/`buf_set`/`file_read` on `byte_buf`). A view cannot be copied, passed as an ordinary value or returned.
- `at(v,i)` observes the list before evaluating `i`. Inside an edit of `list(10,20)`, `at(v,if(write(v,0,99),0,1))` returns `some(10)` and leaves element 0 equal to `99`. Reading `v` in `at` or `len` costs one expression entry and one depth level. The binding targeted by `write` or `freeze` is a label with no separate cost. The [snapshot regression](verification/boundaries.pep) pins the order.
- `move(buf,next,body)` consumes an owned binding (`own` list or owned value such as `byte_buf`) and introduces the new owner `next`. `move_out(buf)` consumes an owned value in an expression position (such as passing to a callee, storing in an owned record/option/result or returning). `freeze(buf)` consumes an owned fixed list and returns an immutable list value. A subsequent use of the old name fails with `R001` and reports the `moved_at` span of the move.
- Every arm of an expression must leave outer owners in the same state. A fold step must preserve the incoming state of every outer owner. The checker applies these rules even to a branch that seems unreachable.

To try a rejected case, replace `write(v,i,42)` with `eq(freeze(buf),list(1,2))` in the sample. The owner is locked during `edit`, so checking fails with `R001`.

### Bounded buffers, scoped files and effects

Named modules support explicit capability effects in function signatures: `!{alloc}` (bounded `byte_buf` allocation), `!{cancel}` (cooperative cancellation queries) and `!{io}` (scoped host file I/O). Canonical formatting sorts declared effects as `alloc,cancel,io` and rejects duplicates or unknown names. Anonymous K files remain strictly `!{}`. Calling a function or primitive whose effects are not declared by the caller fails with `E001`. Targets without a host filesystem interface (such as browser WebAssembly and freestanding builds) reject `!{io}` at check time with `E002`.

```pepola
module sum4
fn main(slot:u32)->result(u32,io_failure)!{alloc,io}=using_file(slot,f,res(buf_new(4),b,res(edit(b,v,file_read(f,v,4)),n,ok(borrow(b,r,add(opt(buf_at(r,0),0,x0,widen(x0)),opt(buf_at(r,1),0,x1,widen(x1))))),e2,err(e2)),e1,err(e1)))
```

| Form | Effect | Meaning |
|---|---|---|
| `buf_new(cap)` | `alloc` | Allocate an owned `byte_buf` with capacity `cap` (0..1,048,576) within `--max-bytes`. Returns `result(byte_buf,io_error)`. |
| `buf_len(v)`, `buf_cap(v)`, `buf_at(v,i)` | none | Read length, capacity or `option(u8)` byte at index `i` through a `borrow` or `edit` view of a `byte_buf`. |
| `buf_push(v,b)`, `buf_set(v,i,b)` | none | Append byte `b` (returns `false` when full) or overwrite byte at `i` (returns `false` out of bounds) through an `edit` view. |
| `move_out(x)` | none | Move an owned value (`byte_buf` or record/option/result containing one) out of an unborrowed owner binding. |
| `using_file(slot,f,body)` | `io` | Open host capability `slot` (`u32`), bind scoped view `f:file` for `body` (`result(T,io_error)` or `result(T,io_failure)`), close once on every managed exit (spending zero language steps) and return `result(T,io_failure)`. |
| `file_read(f,v,max)` | `io` | Read up to `max` bytes from scoped file `f` into editable `byte_buf` view `v`, capped by remaining buffer capacity. Returns `result(u32,io_error)`. |
| `cancelled()` | `cancel` | Return `true` when the host has signalled cooperative cancellation. |
| `io_error(tag)`, `io_failure(p,s,o)` | none | Construct built-in error values; inspect `io_failure` fields via `field(err,primary)`, `field(err,secondary)` and `field(err,omitted)`. |

- **Ownership and lifetime rules:** `byte_buf` (and any `struct`, `option` or `result` containing one) is owned: it cannot be used with `eq`, `var`, `list`, partial `field` extraction or after being moved. Unmoved owned values are released deterministically in LIFO order when their binding, fold iteration or function exits. A `file` view is strictly scoped to its `using_file` body and cannot be stored in any record, option, result or list, nor returned.
- **Host-bound capability slots:** Programs never pass OS path strings. The host binds read-only regular, non-symlink files explicitly with `--read-file SLOT=PATH`. Unbound slots return `io_error(open_denied)`.
- **Single-close and double-failure semantics:** `using_file` calls close at most once on every managed exit. If the body returned `ok(val)` and close fails, any unreturned owned value is released and `err(io_failure(close_err,none,0))` is returned. If the body returned `err(primary)` and close fails, `primary` is preserved and close becomes `secondary` (nested extra failures increment `omitted`). An uncertain close (`close_uncertain`) transfers the obligation into a pre-reserved recovery slot rather than retrying close.
- **Traps and fuel exhaustion (Two-Layer Abort):** If a trap (`trap.*`) or fuel exhaustion (`L001`) fires while owned buffers or open files are live, language execution halts immediately at the offending site without running managed `using_file` cleanup. The JSON diagnostic records `"aborted":true` and `"aborted_identities":[...]` listing every live resource ID. Once the diagnostic is finalized, the host boundary immediately reclaims those handles and buffers (`supervisor_reclaim_after_abort`) so repeated runs and open sessions leak zero OS descriptors or heap allocations while never reporting an abort as a managed close.
- **Accounting:** Pass `--resource-trace` to write per-identity resource lifecycle events (`buf_alloc`, `buf_free`, `file_open`, `file_close`, `file_close_fail`, `file_close_uncertain`, `recovery_transfer`, `supervisor_reclaim`, etc.) as JSON Lines on stderr. Every managed run satisfies per-identity conservation (`opening + created + imported = released + exported + closing`).

## Embedded modules

| Import | Definitions |
|---|---|
| [math](stdlib/math.pep) | `abs_f32`, `clamp_f32`, `lerp`, `min_u32`, `max_u32`. `clamp_f32(x,low,high)` requires `low <= high`. The caller must check that precondition. |
| [geometry](stdlib/geometry.pep) | `vec3`, `dot`, `length`, `scale`, `translate`, `normalize`. `normalize` gives `none` for the zero vector and an approximate unit direction otherwise. |
| [strings](stdlib/strings.pep) | `is_empty`, `is_ascii`, `try_concat` |

`lerp(a,b,t)` returns the exact input at `t = 0.0` or `1.0`. Between them it keeps the result in the closed interval. Opposite signs use a weighted sum so the difference need not fit in a float. For equal signs the expression starts at the nearer endpoint. Extrapolation can trap with `trap.nonfinite`.

`length(v)` returns the Euclidean length of the three stored `f32` values, rounded once to binary32, nearest with ties to even. A result that rounds beyond the largest finite value traps with `trap.nonfinite`. In the [halfway example](verification/length.pep), the length at `0.0` is exactly 20,000,005 before rounding. The two representable neighbors are 20,000,004 and 20,000,006. The lower neighbor is even. Adding the smallest positive third component moves the result just above the midpoint. [Run both cases](web/play.html?example=length).

In named modules `hypot3(x,y,z)` is the underlying three-`f32` operation. Arguments are evaluated once, left to right. A visible declaration of `hypot3` in the same module or a direct import takes priority, including its normal type and arity checks. A transitive import cannot hide the operation. The name remains available to user code in K, which has no built-in `hypot3`. The embedded definition of `length` does not import caller declarations.

`normalize` scales by the largest absolute component before computing a direction. It returns `none` for the zero vector and an approximate unit vector for nonzero inputs, even when `length` would overflow. `dot`, `translate` and `scale` use ordinary binary32 operations. Small components can round to zero.

Run `pepola doc geometry` for the installed source and guidance. Checkout edits take effect after rebuilding the compiler. Existing executables keep the code they were built with.

## Command and data protocol

```text
pepola check FILE [--native [--entry NAME]]
pepola fmt FILE [--check]
pepola run FILE [--entry NAME] [--fuel N] [--max-bytes N] [--read-file SLOT=PATH ...] [--io-fixture PATH] [--trace] [--resource-trace] [--stdin | ARG ...]
pepola test FILE [--fuel N] [--max-bytes N] [--read-file SLOT=PATH ...] [--io-fixture PATH]
pepola inspect FILE [--entry NAME] [--path PATH]
pepola preview FILE [--entry NAME] --path PATH --before OLD --expr NEW [--base ID]
pepola choose FILE [--entry NAME] --path PATH --before OLD --candidate A --candidate B [--base ID] [--fuel N]
pepola fix FILE
pepola doc [NAME]
pepola session FILE [--json]
pepola emit-c FILE [--entry NAME]
pepola build FILE -o OUTPUT [--entry NAME] [--opt 0|2] [--target host|mac-arm64|linux-arm64|linux-x86_64|windows-x86_64]
```

Append `--json` for one versioned record. Session output is always JSON Lines. `check` validates a whole program. `check --native` also generates hosted C in memory for the selected entry and reports its symbol and C byte count. It runs no external compiler or linker. `--entry` on `check` requires `--native`. The original K-only `build` targets `cortex-m4` and `rv32imac` remain legacy object selectors outside current testing.

Use `-` for source on stdin in one-shot commands. `session -` and `run - --stdin` are invalid because stdin already has another job. Supply values in data notation, including plain decimal for a parameter already typed `u8` or `i32`. Whitespace around constructor parentheses and inner values is allowed, as in `ok (some (u8 (5)))`. Use `--` before negative positional arguments and quote punctuation in a shell. Passing `add(1,2)` to a `u32` parameter fails.

For a named module from disk, `run FILE --stdin` reads one UTF-8 value per line, in parameter order. Use LF or CRLF and EOF after the last value. The final line can omit its terminator. Blank or extra records, embedded NUL, malformed UTF-8 and values over 16 MiB per line fail. The native module executable supports the same mode. It accommodates values that exceed the operating system's command-line length.

```sh
printf '"世界"\n' | ./pepola run examples/message.pep --stdin --json
./pepola run examples/real.pep --json -- -3.45678
```

Expect `greeting("Hi, 世界",10,6)` and `-3.45677996`. In JSON the `value` field contains the complete PePoLa spelling as a string. An ordinary `err(...)` value returns successfully. A trapped program has no value. Exit statuses and byte ranges are explained in [the implementation notes](IMPLEMENTATION.md#diagnostics-and-traces).

## Editing with an agent

`inspect FILE --json` without a path returns `signatures` and parallel `functions` arrays. Each function row gives its `symbol`, `unit` (zero-based module index or `null` in K) and `calls` (sorted unique zero-based function indices). Indices refer to this inspection only. The graph includes calls in untaken alternatives and excludes built-in operations. It describes possible direct calls. A [trace](IMPLEMENTATION.md#diagnostics-and-traces) records what ran.

1. Give the agent the goal, examples, a few relevant `doc NAME` entries and the selected `inspect FILE --path PATH --json` result. `[]` is the body. Child indices include label and binder positions. Only expression positions can be edited. Use `--entry` to select the enclosing function.
2. `before` contains the canonical spelling. `mode` is `check` when context supplies a type, `synthesize` when the expression establishes its own, or `view` for a loan read. A view slot must remain a permitted view of the same type. `inputs` lists readable values. `bindings` records variable, owner, locked, moved, borrow and edit states. Pass the package `source_id` as `--base`.
3. Use `preview` for one complete expression. The replacement must preserve the selected type and mode. The command rechecks the package and prints the canonical entry source. It does not run tests or write files. A dependency needs its own entry, as described below. On success `submitted` retains the expression as sent. When validation of a located replacement fails, `base`, `submitted`, `requested_symbol` and `requested_path` distinguish the request from the site of the diagnostic. Earlier failures can omit them.
4. Use `choose` for 2 through 16 supplied expressions. A unique winner must pass the checker and the entire available interpreted suite. Those tests must execute the edit at least once. The command refuses ties, no passing candidate, tests missing the slot and any incomplete comparison due to test fuel. The `choice` index is zero-based. `result_id` labels the proposed source. It cannot edit a `test_` function. Even the only covered winner can [break untested behavior](docs/agent-adoption.md#when-leaving-the-original-alone-is-better).
5. For broken source, read `code`, `stage`, `file`, `symbol`, `path`, byte spans and `expected_type` or `actual_type` when available. Run `doc CODE` for targeted guidance. `fix` prints the original source for valid input. For an error it previews one rechecked local correction if unique among its suggestions. It tries some delimiter insertions, explicit numeric conversions and single-edit names. Above 12 spelling alternatives it declines to choose. It does not infer intent or run tests.
6. For `fix --json` on broken source, `source_id` labels the original raw entry (`k-`). `edit.result_id` labels the checked candidate, including imports for a named module (`m-`). For unchanged valid input, `source_id` already labels the checked program. Recheck the returned source in the same package to compare identities.
7. `inspect`, `preview`, `choose` and `fix` on valid source can report `V001` if disk bytes change during validation. For invalid source, `fix` withholds stale suggestions. One-shot stdin, descriptor and pipe entries keep their original bytes and still recheck any regular local imports. Refresh `source_id` and compare original bytes before applying an edit. Recheck and retest the resulting package. A preview holds no write lock.

### Editing an imported file

Start at the root that owns the behavior. If you have a failing example but no location, the [diagnostic tool](verification/README.md#start-with-a-symptom) lists which functions ran and checks whether a requested slot was visited. If you already know the location, use `inspect`. For example, `./pepola inspect examples/scene --entry motion::advance --path '[0]' --json` finds `state`. A preview or choice targeting that imported function from the scene entry returns `V001`. Open `examples/scene/motion.pep` directly with `--entry advance` for a preview. This changes the scope of the check. The five caller tests in `examples/scene/main.pep` are outside that entry. A `choose` request with no tests is an error.

Preserve the layout in an isolated copy, place the proposal in its original relative location, then run `./pepola test examples/scene` and `./pepola check examples/scene --native` from that copy’s project root. Check independent cases and any other callers. If an input changed, start from fresh bytes. [The paused-state example](docs/agent-adoption.md#where-the-caller-disappears) passes native preflight and fails two caller tests. The optional [review companion](verification/README.md#review-an-edit-from-its-callers) coordinates these checks in private copies, returns a proposal or an explicit decision to withhold one, and leaves your source intact. When the host already knows the location, [request just the replacement expression](verification/README.md#request-one-expression). The host retains responsibility for the rule, location and caller checks. The [finite requirement tool](verification/README.md#supply-one-required-result) checks proposed Boolean results without reading the program. Use `scope` set to `all` in the review companion to include other affected sibling callers.

### Reuse an open session

For repeated requests, run `pepola session FILE` on a repeatable file or directory. `session --json FILE`, `session FILE --json` and `session -- -name.pep` are also accepted. Send `check`, `test`, `run`, `inspect` or `build`, then tab-separated option and argument tokens on the same line. Omit the file. One explicit `--json` is optional. No shell quoting is involved. Each reply adds `exit` and `reused`. Send `quit` or EOF to finish.

Use LF or CRLF for requests. A final unterminated line is accepted. A bare CR is data and counts against the 65,535-byte limit. Invalid UTF-8 or an oversized request emits one terminal `usage` record with `exit: 2` and zero reuse counts, then ends the session. An ordinary command error lets it continue. Use standalone commands for tracing, piped source or streamed values. The session resolves the entry on every request, including after a missing path becomes a directory containing `main.pep`.

## Limits

| Resource | Limit |
|---|---|
| Raw and canonical source | 65,535 UTF-8 bytes each, per file |
| Named package | 32 modules, 256 KiB combined raw source, including embedded imports |
| Names and shapes | 64 bytes per name, 64 parameters, 1–64 fields or labels per definition |
| Expressions and types | 64 open delimiters and 64 expression levels. Binding names are labels and add no expression level. K type depth 64. Named module value layout depth 32. |
| Module value | Up to 4,096 32-bit cells. Text uses 256, arrays use at least one and otherwise their length, and tagged types use one plus the largest payload. |
| Native entry | At most 128 active functions and 4,096 reachable expression nodes. Named modules also cap value cells at 4 MiB and generated C at 8 MiB. |
| Work and trace | Default 1,000,000 expression entries per run or suite. `--fuel` accepts 0 through 4,294,967,295. One candidate gets one suite budget. Traces retain 1,024 events plus a truncation marker when needed. |
| Phase 5 resources | Single `byte_buf` capacity up to 1,048,576 bytes (1 MiB); default `--max-bytes` quota 1,048,576 bytes; at most 64 live buffers, 8 open files and 8 recovery slots per run. Managed cleanup (including `using_file` close) spends zero language steps and cannot exhaust fuel once the body completes. |

A valid source can exceed native limits. Use `check --native` before building. Each nested binder adds depth. A flat `seq` can reduce nesting but still consumes nodes. The [capacity example](verification/results/corrective.json) runs 1,100 assignments in 4,448 steps and fails native generation at the 4,096-node ceiling. Split or simplify the expression, or use `fold` for repeated work. A fuel budget counts expression entries, including selected function bodies. It cannot bound physical execution time or compiler memory.

Use the diagnostic stage to choose a repair. A malformed or overlong float gives `P001`. A 65-operand `seq`, a 257-element `list` expression and an invalid `i32(...)` payload give `S001`. Overlong decoded text and out-of-range unsigned literals give `T001`. These source errors exit 1. A well-formed length outside the type limit, excess nesting, exhausted fuel and excessive native code size give `L001` and exit 4.
