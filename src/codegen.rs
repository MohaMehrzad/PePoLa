//! Lower checked K expressions to sequenced C11. No source text is evaluated by C.
//! The only names carried into string literals are validated K identifiers.
use crate::lang::{DEFAULT_FUEL, Expr, Function, Op, Prim, Program, Signature, Type};
use crate::report::{Outcome, issue};
use std::fmt::Write as _;

const ABI: &str = include_str!("../native/pepola.h");
const RUNTIME: &str = include_str!("../native/runtime.c");
const HOST: &str = include_str!("../native/host.c");
pub const ARGUMENTS: &str = include_str!("../native/arguments.c");

pub const MAX_CALL_DEPTH: usize = 128;
pub const MAX_NODES: usize = 4096;

pub enum Target {
    Freestanding,
    Host,
}

pub(crate) fn nodes(root: &Expr) -> impl Iterator<Item = &Expr> {
    let mut pending = vec![root];
    std::iter::from_fn(move || {
        let e = pending.pop()?;
        pending.extend(e.children.iter().rev());
        Some(e)
    })
}

/// Direct edges through all expressions, including unselected branches.
pub(crate) fn callees(f: &Function) -> impl Iterator<Item = usize> {
    nodes(&f.body).filter_map(|e| match e.op {
        Op::Call(id) => Some(id),
        _ => None,
    })
}

// Return dependencies before callers. Resolution has already rejected cycles.
// The longest reachable call path is independent of the order of declarations.
fn order(p: &Program, entry: usize) -> Outcome<Vec<usize>> {
    let mut depths = vec![0; p.functions.len()];
    let mut visited = Vec::new();
    let mut stack = vec![(entry, false)];
    let mut count = 0;
    while let Some((id, exit)) = stack.pop() {
        if depths[id] != 0 {
            continue;
        }
        let f = &p.functions[id];
        let callees = callees(f);
        if exit {
            let depth = 1 + callees.map(|to| depths[to]).max().unwrap_or(0);
            if depth > MAX_CALL_DEPTH {
                let err = issue(
                    "L001",
                    "native",
                    format!("call depth {depth} exceeds {MAX_CALL_DEPTH}"),
                )
                .in_node(&f.sig.name.text, &f.body.site);
                return Err(p.package.in_function(id, err));
            }
            depths[id] = depth;
            visited.push(id);
        } else {
            count += nodes(&f.body).count();
            if count > MAX_NODES {
                let err = issue(
                    "L001",
                    "native",
                    format!("{count} or more reachable nodes exceed {MAX_NODES}"),
                )
                .in_node(&f.sig.name.text, &f.body.site);
                return Err(p.package.in_function(id, err));
            }
            stack.push((id, true));
            stack.extend(callees.map(|to| (to, false)));
        }
    }
    Ok(visited)
}

// Only the entry ABI needs external type descriptors. Internal values are typed
// by the checked tree. Each value has at most one active leaf (scalar or array).
#[derive(Default)]
struct Types {
    entries: Vec<(&'static str, u16, usize, usize)>,
}

impl Types {
    fn add(&mut self, t: &Type) -> usize {
        let desc = match t {
            Type::U8 => ("PP_BYTE", 0, 0, 0),
            Type::U32 => ("PP_WORD", 0, 0, 0),
            Type::Bool => ("PP_BOOL", 0, 0, 0),
            Type::Unit => ("PP_UNIT", 0, 0, 0),
            Type::Array(n) => ("PP_ARRAY", *n, 0, 0),
            Type::Option(t) => ("PP_OPTION", 0, self.add(t), 0),
            Type::Result(t, e) => ("PP_RESULT", 0, self.add(t), self.add(e)),
            _ => unreachable!("module type in K emitter"),
        };
        let id = self.entries.len();
        self.entries.push(desc);
        id
    }

    fn emit(sig: &Signature, output: &mut String, hosted: bool) {
        let mut types = Self::default();
        let mut params = sig
            .params
            .iter()
            .map(|(_, t)| types.add(t).to_string())
            .collect::<Vec<_>>();
        writeln!(output, "enum {{ PP_ARITY = {} }};", params.len()).unwrap();
        // Keep both arrays nonempty even for a parameterless freestanding function.
        params.push("0".to_owned());
        writeln!(
            output,
            "static const uint32_t pp_inputs[] = {{ {} }};",
            params.join(", ")
        )
        .unwrap();
        if hosted {
            writeln!(output, "enum {{ PP_RETURN = {} }};", types.add(&sig.result)).unwrap();
        } else if types.entries.is_empty() {
            types.add(&Type::Unit);
        }
        writeln!(output, "static const pp_type pp_types[] = {{").unwrap();
        for (kind, size, left, right) in types.entries {
            writeln!(output, "    {{ {kind}, {size}, {left}, {right} }},").unwrap();
        }
        writeln!(output, "}};").unwrap();
    }
}

fn storage(ty: &Type) -> usize {
    match ty {
        Type::Array(n) => usize::from(*n),
        Type::Result(t, e) => storage(t).max(storage(e)),
        Type::Option(t) => storage(t),
        _ => 0,
    }
}

fn adapter(output: &mut String, p: &Program, sig: &Signature, ids: &[usize]) {
    let fields = crate::report::metadata(Some(&p.source_id));
    writeln!(output, "#define PP_META {}", crate::report::json(&fields)).unwrap();
    let bytes = sig
        .params
        .iter()
        .map(|(_, t)| storage(t))
        .sum::<usize>()
        .max(1);
    writeln!(output, "static uint8_t pp_storage[{bytes}];").unwrap();
    writeln!(output, "#define PP_DEFAULT_FUEL UINT32_C({DEFAULT_FUEL})").unwrap();
    writeln!(
        output,
        "static const char pp_symbol[] = \"{}\";",
        sig.name.text
    )
    .unwrap();
    writeln!(output,"typedef struct {{ uint32_t begin, end, raw, raw_end; const char *symbol, *path; }} pp_point;").unwrap();
    writeln!(output, "static const pp_point pp_points[] = {{").unwrap();
    for &id in ids {
        let f = &p.functions[id];
        for node in nodes(&f.body) {
            let s = &node.site;
            writeln!(
                output,
                "    {{ {}, {}, {}, {}, \"{}\", \"{:?}\" }},",
                s.canonical.start,
                s.canonical.end,
                s.source.start,
                s.source.end,
                f.sig.name.text,
                s.path
            )
            .unwrap();
        }
    }
    writeln!(output, "}};\n{HOST}\n{ARGUMENTS}").unwrap();
}

#[derive(Default)]
struct Emitter {
    c: String,
    indent: usize,
}

impl Emitter {
    fn line(&mut self, s: impl AsRef<str>) {
        for _ in 0..self.indent {
            self.c.push_str("    ");
        }
        self.c.push_str(s.as_ref());
        self.c.push('\n');
    }

    fn bind(&mut self, slot: usize, val: &str) {
        self.line(format!("pp_value s{slot} = {val};"));
        self.line(format!("(void)s{slot};"));
    }

    fn primitive(&mut self, e: &Expr, op: Prim, operands: &[String]) -> String {
        let site = e.site.canonical.start;
        let max = if e.ty == Type::U8 {
            "UINT8_MAX"
        } else {
            "UINT32_MAX"
        };
        let lhs = &operands[0];
        let a = format!("{lhs}.n");
        let b = operands
            .get(1)
            .map(|s| format!("{s}.n"))
            .unwrap_or_default();
        match op {
            Prim::Eq => format!("pp_num({a} == {b})"),
            Prim::Lt => format!("pp_num({a} < {b})"),
            Prim::Widen | Prim::Len => format!("pp_num({a})"),
            Prim::At => format!("({b} < {a} ? pp_push(pp_num({lhs}.data[{b}]), 1) : pp_num(0))"),
            Prim::WrapAdd => format!("pp_num((uint32_t)(((uint64_t){a} + {b}) & {max}))"),
            Prim::Add | Prim::Mul => {
                let operator = if op == Prim::Add { "+" } else { "*" };
                self.line(format!("uint64_t w{site} = (uint64_t){a} {operator} {b};"));
                self.line(format!(
                    "if (w{site} > {max}) return pp_fail(ctx, PP_OVERFLOW, {site});"
                ));
                format!("pp_num((uint32_t)w{site})")
            }
            Prim::Sub => {
                self.line(format!(
                    "if ({a} < {b}) return pp_fail(ctx, PP_OVERFLOW, {site});"
                ));
                format!("pp_num({a} - {b})")
            }
            Prim::Div | Prim::Rem => {
                let operator = if op == Prim::Div { "/" } else { "%" };
                self.line(format!(
                    "if ({b} == 0) return pp_fail(ctx, PP_DIVIDE_ZERO, {site});"
                ));
                format!("pp_num({a} {operator} {b})")
            }
        }
    }

    fn branch(&mut self, e: &Expr, v: &str) {
        let cond = self.expr(&e.children[0]);
        let test = match e.op {
            Op::If => format!("{cond}.n"),
            Op::Opt(..) => format!("!({cond}.tags & 1u)"),
            Op::Res(..) => format!("{cond}.tags & 1u"),
            _ => unreachable!(),
        };
        self.line(format!("pp_value {v};"));
        self.line(format!("if ({test}) {{"));
        self.indent += 1;
        if let Op::Res(x, _, _, _) = e.op {
            self.bind(x, &format!("pp_pop({cond})"));
        }
        let left = self.expr(&e.children[1]);
        self.line(format!("{v} = {left};"));
        self.indent -= 1;
        self.line("} else {");
        self.indent += 1;
        if let Op::Res(_, _, b, _) | Op::Opt(b, _) = e.op {
            self.bind(b, &format!("pp_pop({cond})"));
        }
        let right = self.expr(&e.children[2]);
        self.line(format!("{v} = {right};"));
        self.indent -= 1;
        self.line("}");
    }

    fn expr(&mut self, e: &Expr) -> String {
        let site = e.site.canonical.start;
        let v = format!("v{site}");
        self.line(format!("if (!pp_charge(ctx, {site})) return pp_num(0);"));
        let init = match e.op {
            Op::Data(_) => unreachable!("module expression in K emitter"),
            Op::Let(slot, _) => {
                let lhs = self.expr(&e.children[0]);
                self.bind(slot, &lhs);
                self.expr(&e.children[1])
            }
            Op::If | Op::Opt(..) | Op::Res(..) => {
                self.branch(e, &v);
                return v;
            }
            Op::Fold(i, a, _) => {
                let n = self.expr(&e.children[0]);
                let seed = self.expr(&e.children[1]);
                self.line(format!("pp_value {v} = {seed};"));
                let j = format!("j{site}");
                self.line(format!("for (uint32_t {j} = 0; {j} < {n}.n; ++{j}) {{"));
                self.indent += 1;
                self.bind(i, &format!("pp_num({j})"));
                self.bind(a, &v);
                let step = self.expr(&e.children[2]);
                self.line(format!("{v} = {step};"));
                self.indent -= 1;
                self.line("}");
                return v;
            }
            Op::Word(n) => format!("pp_num(UINT32_C({n}))"),
            Op::Byte(n) => format!("pp_num({n})"),
            Op::Bool(flag) => format!("pp_num({})", u8::from(flag)),
            Op::None | Op::Unit => "pp_num(0)".to_string(),
            Op::View(_) => unreachable!("loans require a named module"),
            Op::Local(slot) => format!("s{slot}"),
            Op::Some | Op::Ok | Op::Err => {
                let payload = self.expr(&e.children[0]);
                format!("pp_push({payload}, {})", u8::from(e.op != Op::Err))
            }
            Op::Call(id) => {
                // All argument computations are finished before C sees the call.
                let mut args = "ctx".to_string();
                for child in &e.children {
                    write!(args, ", {}", self.expr(child)).unwrap();
                }
                format!("pp_f{id}({args})")
            }
            Op::Prim(op) => {
                let operands = e.children.iter().map(|x| self.expr(x)).collect::<Vec<_>>();
                self.primitive(e, op, &operands)
            }
        };
        self.line(format!("pp_value {v} = {init};"));
        if matches!(e.op, Op::Call(_)) {
            self.line("if (ctx->status != PP_OK) return pp_num(0);");
        }
        v
    }

    fn function(&mut self, id: usize, f: &Function) {
        let mut params = "pp_context *ctx".to_string();
        for i in 0..f.sig.params.len() {
            write!(params, ", pp_value s{i}").unwrap();
        }
        self.line(format!("static pp_value pp_f{id}({params}) {{"));
        self.indent += 1;
        for i in 0..f.sig.params.len() {
            self.line(format!("(void)s{i};"));
        }
        let result = self.expr(&f.body);
        self.line(format!("return {result};"));
        self.indent -= 1;
        self.line("}");
    }

    fn entry(&mut self, entry: usize, sig: &Signature) {
        let mut args = "&ctx".to_string();
        for i in 0..sig.params.len() {
            write!(args, ", args[{i}]").unwrap();
        }
        writeln!(
            self.c,
            r#"
uint32_t pepola_run(const pp_value *args, uint32_t argc, uint32_t fuel, pp_result *out) {{
    if (!out) return PP_INVALID;
    pp_context ctx = {{PP_INVALID, 0, UINT32_MAX, fuel}};
    pp_value result = pp_num(0);
    if (argc != PP_ARITY || (argc && !args)) goto finish;
    for (uint32_t i = 0; i != argc; ++i) {{
        if (!pp_valid(pp_types, pp_inputs[i], args[i])) goto finish;
    }}
    ctx.status = PP_OK;
    result = pp_f{entry}({args});
finish:
    out->value = result;
    out->status = ctx.status;
    out->steps = ctx.steps;
    out->site = ctx.site;
    return ctx.status;
}}"#
        )
        .unwrap();
    }
}

pub fn emit(p: &Program, entry: usize, target: Target) -> Outcome<String> {
    let ids = order(p, entry)?;
    if matches!(target, Target::Freestanding)
        && ids.iter().any(|&id| p.functions[id].sig.effects.io)
    {
        return Err(issue(
            "E002",
            "target",
            "effect !{io} requires a hosted target and is not supported by freestanding C",
        ));
    }
    if p.package.extended() {
        return crate::module_c::emit(p, entry, &ids);
    }
    let mut output = Emitter::default();
    let sig = &p.functions[entry].sig;
    let hosted = matches!(target, Target::Host);
    let tags = hosted
        || ids.iter().any(|&id| {
            nodes(&p.functions[id].body)
                .any(|e| matches!(e.op, Op::Some | Op::Ok | Op::Err | Op::Prim(Prim::At)))
        });
    let posix = if hosted {
        "#if !defined(_WIN32) && !defined(__APPLE__) && !defined(_POSIX_C_SOURCE)\n#define _POSIX_C_SOURCE 200809L\n#endif\n"
    } else {
        ""
    };
    writeln!(
        output.c,
        "/* PePoLa K {} generated C11, entry {}, source {} */\n{posix}{ABI}\n#define PP_CONSTRUCT_TAGS {}\n{RUNTIME}",
        env!("CARGO_PKG_VERSION"),
        sig.name.text,
        p.source_id,
        u8::from(tags)
    )
    .unwrap();
    Types::emit(sig, &mut output.c, hosted);
    for &id in &ids {
        output.function(id, &p.functions[id]);
    }
    output.entry(entry, sig);
    if hosted {
        adapter(&mut output.c, p, sig, &ids);
    }
    Ok(output.c)
}
