//! The small offline reference used by both the CLI and repair engine.
use crate::codegen::{MAX_CALL_DEPTH, MAX_NODES};
use crate::data::{MAX_ITEMS, MAX_TEXT, MAX_TYPE_DEPTH, MAX_WORDS};
use crate::inputs::MAX_VALUE;
use crate::lang::{DEFAULT_FUEL, MAX_BYTES, MAX_DEPTH, MAX_NAME, MAX_PARAMS};
use crate::module_c::{MAX_C, MAX_CELLS};
use crate::package::{MAX_FILES, MAX_PACKAGE, STANDARD};
use crate::report::{Outcome, issue, json};

type Rule = (&'static str, &'static str, &'static str, &'static str);
pub const CORE: &[Rule] = &[
    (
        "fn",
        "fn name(p:T)->U!{}=body",
        "declaration",
        "Explicit result and empty external effects. Calls cannot form cycles.",
    ),
    ("true", "true", "bool", "Boolean truth value."),
    ("false", "false", "bool", "Boolean false value."),
    (
        "unit",
        "unit",
        "unit",
        "The only unit value. Used by set and seq in a module.",
    ),
    ("u8", "u8(n)", "u8", "Decimal literal from 0 through 255."),
    (
        "u32",
        "42",
        "u32",
        "Unadorned decimal from 0 through 4294967295. No leading zeroes.",
    ),
    (
        "bool",
        "bool",
        "type",
        "Values are true and false. Conditions require bool.",
    ),
    (
        "array",
        "array(u8,N)",
        "type",
        "Immutable byte array. Pass exactly N decimal bytes in brackets.",
    ),
    (
        "option",
        "option(T)",
        "type",
        "Use some(value) or none. Select with opt.",
    ),
    (
        "result",
        "result(T,E)",
        "type",
        "Use ok(value) or err(error). Select with res.",
    ),
    (
        "add",
        "add(a,b)",
        "T",
        "Same numeric type. Integer overflow raises trap.overflow. A nonfinite f32 result raises trap.nonfinite.",
    ),
    (
        "sub",
        "sub(a,b)",
        "T",
        "Same numeric type. Integer underflow or overflow raises trap.overflow. A nonfinite f32 result raises trap.nonfinite.",
    ),
    (
        "mul",
        "mul(a,b)",
        "T",
        "Same numeric type. Integer overflow raises trap.overflow. A nonfinite f32 result raises trap.nonfinite.",
    ),
    (
        "div",
        "div(a,b)",
        "T",
        "A zero divisor raises trap.divide_zero. Integer quotients truncate toward zero. i32(-2147483648) divided by i32(-1) raises trap.overflow. A nonfinite f32 result raises trap.nonfinite.",
    ),
    (
        "rem",
        "rem(a,b)",
        "T",
        "Integers only. Zero and signed minimum divided by minus one trap.",
    ),
    (
        "wrap_add",
        "wrap_add(a,b)",
        "T",
        "Unsigned addition modulo the type width.",
    ),
    (
        "lt",
        "lt(a,b)",
        "bool",
        "Same numeric type. True when a is smaller.",
    ),
    (
        "eq",
        "eq(a,b)",
        "bool",
        "K compares unsigned numbers and bool. Modules compare same-typed values structurally.",
    ),
    ("widen", "widen(b)", "u32", "Convert a u8 exactly."),
    (
        "let",
        "let(name,value,body)",
        "type of body",
        "Immutable binding visible only in body.",
    ),
    (
        "if",
        "if(condition,yes,no)",
        "T",
        "Boolean condition. Both arms have one type. Only one executes.",
    ),
    ("some", "some(value)", "option(T)", "Wrap a value."),
    (
        "none",
        "none",
        "option(T)",
        "Requires an expected option type.",
    ),
    (
        "opt",
        "opt(choice,absent,x,present)",
        "T",
        "Bind the payload to x only in present. Select exactly one arm.",
    ),
    (
        "ok",
        "ok(value)",
        "result(T,E)",
        "Construct a success with an expected result type.",
    ),
    (
        "err",
        "err(value)",
        "result(T,E)",
        "Construct an error with an expected result type.",
    ),
    (
        "res",
        "res(choice,x,good,e,bad)",
        "T",
        "Bind exactly one success or error payload.",
    ),
    (
        "len",
        "len(xs)",
        "u32",
        "Number of items. For text this counts UTF-8 bytes.",
    ),
    (
        "at",
        "at(xs,i)",
        "option(T)",
        "Zero-based u32 index. Text uses scalar indices and returns a u32 code point.",
    ),
    (
        "fold",
        "fold(n,i,a,seed,step)",
        "T",
        "Run step n times with a zero-based index and accumulator. Zero iterations return seed.",
    ),
];
pub const MODULE: &[Rule] = &[
    (
        "module",
        "module name",
        "header",
        "First declaration. A package directory uses main.pep. Declaration keywords fn, module, use, struct and enum are reserved here.",
    ),
    (
        "use",
        "use name",
        "import",
        "Import a sibling or embedded library directly. Local declarations cannot conflict with direct imports. A shared name from multiple imports is ambiguous at use.",
    ),
    (
        "struct",
        "struct pair(left:u32,right:u32)",
        "nominal type",
        "Construct by field order using pair(1,2).",
    ),
    (
        "field",
        "field(pair(1,2),right)",
        "field type",
        "Select a declared field by name.",
    ),
    (
        "enum",
        "enum mode(idle,play)",
        "nominal type",
        "Construct with a declared label such as mode(play).",
    ),
    (
        "match",
        "match(state,idle,0,play,1)",
        "T",
        "Every label once in declaration order. Only the selected arm runs.",
    ),
    (
        "i32",
        "i32(-7)",
        "i32",
        "Signed 32-bit literal. No implicit mixing of integer widths.",
    ),
    (
        "f32",
        "1.25e-2",
        "f32",
        "Finite binary32. Use a decimal point. Nonfinite results trap and zero is normalized.",
    ),
    (
        "sqrt",
        "sqrt(x)",
        "f32",
        "A negative operand traps with trap.domain.",
    ),
    (
        "hypot3",
        "hypot3(x,y,z)",
        "f32",
        "Euclidean length of three f32 inputs, rounded once to nearest, ties to even. Overflow traps with trap.nonfinite. A visible declaration named hypot3 takes priority.",
    ),
    (
        "to_f32",
        "to_f32(n)",
        "f32",
        "Convert a signed or unsigned integer. Rounding can lose precision.",
    ),
    (
        "text",
        "\"hello\"",
        "text",
        "Up to 255 UTF-8 bytes. Escape quote, backslash, newline, carriage return and tab.",
    ),
    (
        "concat",
        "concat(a,b)",
        "text",
        "Concatenate text. Excess capacity traps. Import strings and call try_concat(a,b) for an option.",
    ),
    (
        "chars",
        "chars(s)",
        "u32",
        "Count Unicode scalar values. Grapheme grouping is separate.",
    ),
    (
        "list",
        "list(a,b)",
        "list(T,2)",
        "One to 256 same-typed values. Length is part of the type.",
    ),
    (
        "updated",
        "updated(xs,i,value)",
        "option(list(T,N))",
        "Return a changed value or none. The input remains unchanged.",
    ),
    (
        "var",
        "var(name,initial,body)",
        "type of body",
        "Local mutable value. Its type is fixed by initial.",
    ),
    (
        "set",
        "set(name,value)",
        "unit",
        "Evaluate value once and replace the var named by the binding reference name.",
    ),
    (
        "seq",
        "seq(effect,body)",
        "type of body",
        "Two to 64 expressions. All before the last must yield unit.",
    ),
    (
        "own",
        "own(buf,list(1,2),body)",
        "type of body",
        "Introduce a local unique buffer. No owner can escape the body.",
    ),
    (
        "move",
        "move(buf,next,body)",
        "type of body",
        "Invalidate buf. Transfer its storage to next for this scope.",
    ),
    (
        "borrow",
        "borrow(buf,view,body)",
        "type of body",
        "One scoped read loan. Use len and at. The owner is locked.",
    ),
    (
        "edit",
        "edit(buf,view,body)",
        "type of body",
        "Lock the owner for this exclusive loan. Use len, at or write on the view. The view cannot escape.",
    ),
    (
        "write",
        "write(view,i,value)",
        "bool",
        "Requires edit. Out-of-bounds writes return false and preserve the buffer.",
    ),
    (
        "freeze",
        "freeze(buf)",
        "list(T,N)",
        "Consume the owner and return its immutable list.",
    ),
    (
        "byte_buf",
        "byte_buf",
        "owned type",
        "Unique bounded heap byte buffer. Created with buf_new, transferred with move or move_out, and released deterministically on managed scope exit.",
    ),
    (
        "file",
        "file",
        "scoped type",
        "Scoped read-only file handle bound by using_file. Cannot be stored, moved or returned.",
    ),
    (
        "io_error",
        "io_error(read_failed)",
        "enum",
        "Built-in resource error with variants open_denied, open_failed, read_failed, close_failed, close_uncertain, cancelled, alloc_failed and quota_exceeded.",
    ),
    (
        "io_failure",
        "io_failure(primary,secondary,omitted)",
        "struct",
        "Structured managed failure returned by using_file preserving primary io_error, optional secondary close io_error and omitted secondary count.",
    ),
    (
        "move_out",
        "move_out(owner)",
        "T",
        "Consume a live owned binding (such as byte_buf) and yield its value for return, call or aggregate construction.",
    ),
    (
        "buf_new",
        "buf_new(cap)",
        "result(byte_buf,io_error)",
        "Requires !{alloc}. Allocate a zero-initialized bounded byte_buf up to cap bytes within the active byte quota.",
    ),
    (
        "buf_len",
        "buf_len(view)",
        "u32",
        "Initialized byte count of a borrowed or edited byte_buf view.",
    ),
    (
        "buf_cap",
        "buf_cap(view)",
        "u32",
        "Allocated byte capacity of a borrowed or edited byte_buf view.",
    ),
    (
        "buf_at",
        "buf_at(view,i)",
        "option(u8)",
        "Checked read of initialized byte i from a borrowed or edited byte_buf view.",
    ),
    (
        "buf_push",
        "buf_push(view,byte)",
        "bool",
        "Requires an edit loan of byte_buf. Append one u8 if len < cap; otherwise return false.",
    ),
    (
        "buf_set",
        "buf_set(view,i,byte)",
        "bool",
        "Requires an edit loan of byte_buf. Overwrite initialized byte i; out-of-bounds returns false.",
    ),
    (
        "using_file",
        "using_file(slot,f,body)",
        "result(T,io_failure)",
        "Requires !{io}. Acquire authorized capability slot, expose scoped handle f in body, and run exactly one managed close (spending zero language steps) on managed exit.",
    ),
    (
        "file_read",
        "file_read(f,view,max)",
        "result(u32,io_error)",
        "Requires !{io}. Read up to max bytes from scoped file f into an edit loan of byte_buf, checking cooperative cancellation.",
    ),
    (
        "cancelled",
        "cancelled()",
        "bool",
        "Requires !{cancel}. Return whether cooperative cancellation has been requested.",
    ),
];

const DIAGNOSTICS: &[(&str, &str)] = &[
    (
        "P001",
        "Check the token and delimiters at source_span. Try fix for a local correction.",
    ),
    (
        "S001",
        "Check argument count, binder positions and literal spelling with doc NAME.",
    ),
    (
        "N001",
        "Check visible names, direct imports, duplicate bindings and call cycles.",
    ),
    (
        "M001",
        "Use a regular sibling name.pep declaring module name. Remove duplicate or cyclic imports.",
    ),
    (
        "T001",
        "Compare expected_type and actual_type when present. Check both arms, even the inactive one.",
    ),
    (
        "E001",
        "Declare the required effect in the function signature (!{alloc}, !{cancel}, !{io}).",
    ),
    (
        "E002",
        "Effect !{io} requires a hosted desktop target and is rejected on WebAssembly and freestanding C.",
    ),
    (
        "R001",
        "Inspect bindings. End an active loan before moving the owner and preserve its state across arms.",
    ),
    (
        "FMT001",
        "Run fmt without --check and review the canonical output.",
    ),
    (
        "V001",
        "Inspect the current package again. Refresh the entry, path, --before text and --base label.",
    ),
    (
        "V002",
        "Check verdicts. Add a test that reaches the slot and distinguishes its alternatives.",
    ),
    (
        "usage",
        "Check the command and flags. Put -- before a negative positional argument.",
    ),
    (
        "input",
        "Inspect the signature and pass typed values. For --stdin send one UTF-8 line per argument.",
    ),
    (
        "trap.overflow",
        "Check integer range and the signed minimum divided by minus one. Guard before evaluating.",
    ),
    (
        "trap.divide_zero",
        "Guard the divisor in a lazy if, opt or res before division or remainder.",
    ),
    ("trap.domain", "Only evaluate sqrt for nonnegative values."),
    (
        "trap.nonfinite",
        "Scale the operands to keep intermediate f32 values finite.",
    ),
    (
        "trap.capacity",
        "Check the total UTF-8 byte count or use try_concat from strings.",
    ),
    (
        "L001",
        "Read stage. For evaluation inspect the interrupted expression and steps. Structural limits are fixed.",
    ),
    (
        "H001",
        "Check the input stream, file paths, compiler availability and write access. Use a new build destination.",
    ),
];

pub fn lookup(args: &[String]) -> Outcome<String> {
    let mut name = None;
    let mut machine = false;
    for a in args {
        match a.as_str() {
            "--json" if !machine => machine = true,
            s if name.is_none() && !s.starts_with('-') => name = Some(s),
            _ => return Err(issue("usage", "cli", "expected doc [NAME] [--json]")),
        }
    }
    let mut entries = Vec::new();
    let mut modules = Vec::new();
    for (profile, set) in [("core", CORE), ("module", MODULE)] {
        for &(key, syntax, result, rule) in set {
            if name.is_some_and(|n| n != key) {
                continue;
            }
            entries.push(if machine {
                format!(
                    r#"{{"name":{},"profile":"{profile}","syntax":{},"result":{},"rule":{}}}"#,
                    json(key),
                    json(syntax),
                    json(result),
                    json(rule)
                )
            } else {
                format!("{syntax}  →  {result}\n{rule}")
            });
        }
    }
    for &(key, source) in STANDARD {
        if name.is_some_and(|n| n != key) {
            continue;
        }
        let note = match key {
            "math" => {
                "Supply ordered clamp_f32 bounds (low <= high). lerp returns exact endpoints and stays between them for t in [0,1]. Extrapolation may trap."
            }
            "geometry" => {
                "normalize rescales before squaring and returns none only for a zero vector. length rounds once using hypot3 and traps on rounded overflow. dot uses ordinary checked f32 operations."
            }
            "strings" => {
                "Text capacity is 255 UTF-8 bytes. try_concat returns none on excess length."
            }
            _ => unreachable!(),
        };
        modules.push(if machine {
            format!(
                r#"{{"name":{},"source":{},"rule":{}}}"#,
                json(key),
                json(source),
                json(note)
            )
        } else {
            format!("{}\n\n{note}", source.trim_end())
        });
    }
    let mut diagnostics = Vec::new();
    for &(code, help) in DIAGNOSTICS {
        if name.is_some_and(|n| n != code) {
            continue;
        }
        let exit = issue(code, "doc", "").exit_code();
        diagnostics.push(if machine {
            format!(
                r#"{{"code":{},"exit":{exit},"help":{}}}"#,
                json(code),
                json(help)
            )
        } else {
            format!("{code}  (exit {exit})\n{help}")
        });
    }
    if entries.is_empty() && modules.is_empty() && diagnostics.is_empty() {
        return Err(issue(
            "input",
            "doc",
            "unknown topic. Run pepola doc to list forms, libraries and diagnostics",
        ));
    }
    let limits = [
        ("source_bytes", MAX_BYTES),
        ("depth", MAX_DEPTH),
        ("parameters", MAX_PARAMS),
        ("name_bytes", MAX_NAME),
        ("default_fuel", DEFAULT_FUEL as usize),
        ("text_bytes", MAX_TEXT),
        ("list_items", MAX_ITEMS),
        ("value_words", MAX_WORDS),
        ("module_type_depth", MAX_TYPE_DEPTH),
        ("package_files", MAX_FILES),
        ("package_bytes", MAX_PACKAGE),
        ("input_line_bytes", MAX_VALUE),
        ("native_call_depth", MAX_CALL_DEPTH),
        ("native_nodes", MAX_NODES),
        ("module_native_cells", MAX_CELLS),
        ("module_c_bytes", MAX_C),
        ("max_buf_bytes", crate::data::MAX_BUF_BYTES),
    ];
    Ok(if machine {
        let limits = limits
            .into_iter()
            .map(|(key, n)| format!(r#""{key}":{n}"#))
            .collect::<Vec<_>>()
            .join(",");
        format!(
            r#"{{"ok":true,"language":"PePoLa","forms":[{}],"standard":[{}],"diagnostics":[{}],"limits":{{{limits}}}}}"#,
            entries.join(","),
            modules.join(","),
            diagnostics.join(",")
        )
    } else {
        entries.extend(modules);
        entries.extend(diagnostics);
        if name.is_none() {
            let list = limits
                .into_iter()
                .map(|(key, n)| format!("{key} = {n}"))
                .collect::<Vec<_>>()
                .join("\n");
            entries.push(format!(
                "Limits\n{list}\nUse check --native to verify hosted C generation for an entry."
            ));
        }
        entries.join("\n\n")
    })
}
