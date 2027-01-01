//! Acyclic calls give each reachable function its own range of words. Inside it,
//! keep an expression's result live in its parent and recycle its scratch space.
//! All actual arguments are evaluated before any callee parameter is replaced.
use crate::data::{Data, MAX_TEXT, Shape, Types};
use crate::lang::{DEFAULT_FUEL, Expr, Op, Prim, Program, Type};
use crate::report::{Outcome, issue, json, metadata};
use std::fmt::Write;

pub const MAX_CELLS: usize = 1_048_576;
pub const MAX_C: usize = 8 * 1024 * 1024;

fn width(types: &Types, ty: &Type) -> usize {
    types.layout(ty).expect("validated module layout").0
}

#[derive(Default)]
struct Descriptors {
    by_type: std::collections::HashMap<Type, usize>,
    rows: Vec<String>,
    refs: Vec<usize>,
    labels: Vec<String>,
}

impl Descriptors {
    fn register(&mut self, types: &Types, ty: &Type) -> usize {
        // Shared type graphs may have exponentially many routes to a leaf.
        if let Some(&id) = self.by_type.get(ty) {
            return id;
        }
        let mut children = Vec::new();
        let (tag, name, n) = match ty {
            Type::U32 => ("PPM_U32", "", 0),
            Type::I32 => ("PPM_I32", "", 0),
            Type::F32 => ("PPM_F32", "", 0),
            Type::U8 => ("PPM_U8", "", 0),
            Type::Unit => ("PPM_UNIT", "", 0),
            Type::Bool => ("PPM_BOOL_VALUE", "", 0),
            Type::Text => ("PPM_TEXT", "", 0),
            Type::ByteBuf => ("PPM_BUF", "", 0),
            Type::File => ("PPM_U32", "", 0),
            Type::IoError => {
                for &v in crate::data::IO_ERRORS {
                    self.labels.push(json(v));
                }
                ("PPM_VARIANT", "io_error", crate::data::IO_ERRORS.len())
            }
            Type::IoFailure => {
                children.push(self.register(types, &Type::IoError));
                children.push(self.register(types, &Type::Option(Type::IoError.into())));
                children.push(self.register(types, &Type::U32));
                ("PPM_RECORD", "io_failure", 3)
            }
            Type::Array(n) => ("PPM_BYTES", "", usize::from(*n)),
            Type::List(t, n) => {
                children.push(self.register(types, t));
                ("PPM_LIST", "list", usize::from(*n))
            }
            Type::Option(t) => {
                children.push(self.register(types, t));
                ("PPM_OPTION", "", 1)
            }
            Type::Result(t, e) => {
                children.push(self.register(types, t));
                children.push(self.register(types, e));
                ("PPM_RESULT", "", 2)
            }
            Type::Named(name) => {
                let d = &types.definitions[types.find(name).unwrap()];
                match &d.shape {
                    Shape::Struct(fields) => {
                        for (_, field) in fields {
                            children.push(self.register(types, field));
                        }
                        ("PPM_RECORD", crate::lang::spelling(name), fields.len())
                    }
                    Shape::Enum(variants) => {
                        for v in variants {
                            self.labels.push(json(&v.text));
                        }
                        ("PPM_VARIANT", crate::lang::spelling(name), variants.len())
                    }
                }
            }
        };
        let base = if tag == "PPM_VARIANT" {
            self.labels.len() - n
        } else {
            self.refs.len()
        };
        self.refs.extend(children);
        let row = self.rows.len();
        self.by_type.insert(ty.clone(), row);
        self.rows.push(format!(
            "{{{tag},{},{n},{base},{}}}",
            width(types, ty),
            json(name)
        ));
        row
    }

    fn write(mut self, out: &mut String) {
        writeln!(
            out,
            "static const descriptor types[]={{\n{}\n}};",
            self.rows.join(",\n")
        )
        .unwrap();
        table(out, "refs", &self.refs);
        self.labels.push("\"\"".into());
        writeln!(
            out,
            "static const char *const labels[]={{ {} }};",
            self.labels.join(",")
        )
        .unwrap();
    }
}

fn table(out: &mut String, name: &str, items: &[usize]) {
    write!(out, "static const word {name}[]={{").unwrap();
    for i in items {
        write!(out, "{i},").unwrap();
    }
    writeln!(out, "0}};").unwrap();
}

struct Emitter<'a> {
    p: &'a Program,
    registry: Descriptors,
    code: String,
    cells: usize,
    peak: usize,
    params: Vec<Vec<usize>>,
    slots: Vec<Option<usize>>,
    returns: Vec<usize>,
    points: Vec<String>,
    id: usize,
    indent: usize,
}

impl Emitter<'_> {
    fn width(&self, ty: &Type) -> usize {
        width(&self.p.package.types, ty)
    }

    fn release_slot(&mut self, slot: usize) {
        let ty = &self.p.functions[self.id].slot_types[slot];
        let ty_id = self.registry.register(&self.p.package.types, ty);
        let cell = self.slot(slot);
        self.line(format!("pp_release_value(s,{ty_id},s->m+{cell});"));
    }

    fn reserve(&mut self, ty: &Type, at: &Expr) -> Outcome<usize> {
        let start = self.cells;
        self.cells += self.width(ty);
        if self.cells > MAX_CELLS {
            let error = issue("L001", "native", "module needs over 4 MiB of value storage")
                .in_node(&self.p.functions[self.id].sig.name.text, &at.site);
            return Err(self.p.package.in_function(self.id, error));
        }
        self.peak = self.peak.max(self.cells);
        Ok(start)
    }

    fn line(&mut self, statement: impl AsRef<str>) {
        for _ in 0..self.indent {
            self.code.push_str("    ");
        }
        self.code.push_str(statement.as_ref());
        self.code.push('\n');
    }

    fn copy(&mut self, to: usize, from: usize, n: usize) {
        self.line(if n == 1 {
            format!("s->m[{to}] = s->m[{from}];")
        } else {
            format!("copy_words(s->m+{to},s->m+{from},{n});")
        });
    }

    fn slot(&self, i: usize) -> usize {
        self.slots[i].expect("checked local has a live binding")
    }

    fn bind(&mut self, i: usize, start: usize) {
        debug_assert!(self.slots[i].is_none());
        debug_assert!(start + self.width(&self.p.functions[self.id].slot_types[i]) <= self.cells);
        self.slots[i] = Some(start);
    }

    fn site(&mut self, e: &Expr) -> usize {
        let id = self.points.len();
        let x = &e.site;
        let name = &self.p.functions[self.id].sig.name.text;
        self.points.push(format!(
            r#"{{"{name}","{:?}",{},{},{},{}}}"#,
            x.path, x.canonical.start, x.canonical.end, x.source.start, x.source.end
        ));
        self.line(format!("PPM_CHARGE({id});"));
        id
    }

    fn branch(&mut self, e: &Expr, dst: usize) -> Outcome<()> {
        let selector = self.expr(&e.children[0])?;
        let arm_start = self.cells;
        let variant = matches!(e.op, Op::Data(Data::Match));
        for (i, arm) in e.children[1..].iter().enumerate() {
            let last = i + 2 == e.children.len();
            if last {
                self.line(if i == 0 { "{" } else { "else {" });
            } else if variant {
                let prefix = if i == 0 { "" } else { "else " };
                self.line(format!("{prefix}if (s->m[{selector}] == {i}) {{"));
            } else {
                let test = if matches!(e.op, Op::Opt(..)) { "!" } else { "" };
                self.line(format!("if ({test}s->m[{selector}]) {{"));
            }
            self.indent += 1;
            let binding = match (e.op, i) {
                (Op::Opt(x, rel), 1) | (Op::Res(x, rel, _, _), 0) | (Op::Res(_, _, x, rel), 1) => {
                    Some((x, rel))
                }
                _ => None,
            };
            if let Some((x, _)) = binding {
                self.bind(x, selector + 1);
            }
            let value = self.expr(arm)?;
            self.copy(dst, value, self.width(&e.ty));
            if let Some((x, true)) = binding {
                self.release_slot(x);
            }
            self.cells = arm_start;
            self.indent -= 1;
            self.line("}");
        }
        Ok(())
    }

    fn fold(
        &mut self,
        e: &Expr,
        dst: usize,
        index: usize,
        acc: usize,
        release: bool,
    ) -> Outcome<()> {
        let n = self.expr(&e.children[0])?;
        let init = self.expr(&e.children[1])?;
        let w = self.width(&e.ty);
        self.copy(dst, init, w);
        let i = self.reserve(&Type::U32, e)?;
        self.bind(index, i);
        self.bind(acc, init);
        self.line(format!(
            "for (s->m[{i}]=0; s->m[{i}]<s->m[{n}]; ++s->m[{i}]) {{"
        ));
        self.indent += 1;
        self.copy(self.slot(acc), dst, w);
        let next = self.expr(&e.children[2])?;
        self.copy(dst, next, w);
        if release {
            self.release_slot(acc);
        }
        self.indent -= 1;
        self.line("}");
        Ok(())
    }

    fn items(&self, ty: &Type) -> (usize, usize) {
        match ty {
            Type::Array(n) => (usize::from(*n), 1),
            Type::List(t, n) => (usize::from(*n), self.width(t)),
            _ => unreachable!(),
        }
    }

    fn primitive(&mut self, e: &Expr, dst: usize, id: usize, op: Prim, args: &[usize]) {
        let ty = &e.children[0].ty;
        let a = args[0];
        match op {
            Prim::Eq => self.line(format!(
                "s->m[{dst}]=!memcmp(s->m+{a},s->m+{},{}*sizeof(word));",
                args[1],
                self.width(ty)
            )),
            Prim::Widen => self.copy(dst, a, 1),
            Prim::Len if *ty == Type::Text => self.copy(dst, a, 1),
            Prim::Len => self.line(format!("s->m[{dst}]={};", self.items(ty).0)),
            Prim::At if *ty == Type::Text => {
                self.line(format!("text_at(s->m+{dst},s->m+{a},s->m[{}]);", args[1]))
            }
            Prim::At => {
                let (n, w) = self.items(ty);
                self.line(format!(
                    "select_item(s->m+{dst},s->m+{a},{n},{w},s->m[{}]);",
                    args[1]
                ));
            }
            _ => {
                let k = match ty {
                    Type::I32 => "PPM_I32",
                    Type::F32 => "PPM_F32",
                    Type::U8 => "PPM_U8",
                    Type::U32 => "PPM_U32",
                    _ => unreachable!(),
                };
                let operation = match op {
                    Prim::Add => "PPM_PLUS",
                    Prim::Sub => "PPM_MINUS",
                    Prim::Mul => "PPM_TIMES",
                    Prim::Div => "PPM_QUOTIENT",
                    Prim::Rem => "PPM_REMAINDER",
                    Prim::Lt => "PPM_LESS",
                    Prim::WrapAdd => "PPM_WRAPPING",
                    _ => unreachable!(),
                };
                self.line(format!(
                    "PPM_TRY({id},arithmetic(s->m+{dst},{k},{operation},s->m[{a}],s->m[{}]));",
                    args[1]
                ));
            }
        }
    }

    fn data(&mut self, e: &Expr, dst: usize, id: usize, op: Data, args: &[usize]) {
        let n = self.width(&e.ty);
        match op {
            Data::Signed(v) => self.line(format!("s->m[{dst}]={}u;", v as u32)),
            Data::Float(v) => self.line(format!("s->m[{dst}]={v}u;")),
            Data::Variant(_, tag) | Data::IoErrVariant(tag) => {
                self.line(format!("s->m[{dst}]={tag};"))
            }
            Data::Text(index) => {
                let text = &self.p.functions[self.id].literals[index];
                let mut values = text.len().to_string();
                for byte in text.bytes() {
                    write!(values, ",{byte}").unwrap();
                }
                self.line(format!("static const word literal{id}[{n}]={{{values}}};"));
                self.line(format!("copy_words(s->m+{dst},literal{id},{n});"));
            }
            Data::List | Data::Struct(_) | Data::IoFailureVal => {
                let mut start = dst;
                for (&arg, child) in args.iter().zip(&e.children) {
                    let w = self.width(&child.ty);
                    self.copy(start, arg, w);
                    start += w;
                }
            }
            Data::Field(index) => {
                let offset = if e.children[0].ty == Type::IoFailure {
                    [0usize, 1, 3][index]
                } else {
                    let types = &self.p.package.types;
                    let Type::Named(name) = &e.children[0].ty else {
                        unreachable!()
                    };
                    let Shape::Struct(fields) = &types.definitions[types.find(name).unwrap()].shape
                    else {
                        unreachable!()
                    };
                    fields[..index]
                        .iter()
                        .map(|(_, t)| self.width(t))
                        .sum::<usize>()
                };
                self.copy(dst, args[0] + offset, n);
            }
            Data::Loan(..) => self.copy(dst, args[0], n),
            Data::Set(slot) => {
                self.copy(self.slot(slot), args[0], self.width(&e.children[0].ty));
                self.line(format!("s->m[{dst}]=0;"));
            }
            Data::Freeze(slot) | Data::Take(slot) => self.copy(dst, self.slot(slot), n),
            Data::BufNew => {
                self.line(format!("clear_words(s->m+{dst},{n});"));
                self.line(format!(
                    "if (pp_buf_new(s,s->m[{}],s->m+{dst}+1,s->m+{dst}+1)) s->m[{dst}]=1;",
                    args[0]
                ));
            }
            Data::BufLen(owner) => self.line(format!(
                "s->m[{dst}]=pp_buf_len(s,s->m[{}]);",
                self.slot(owner)
            )),
            Data::BufCap(owner) => self.line(format!(
                "s->m[{dst}]=pp_buf_cap(s,s->m[{}]);",
                self.slot(owner)
            )),
            Data::BufAt(owner) => self.line(format!(
                "pp_buf_at(s,s->m[{}],s->m[{}],s->m+{dst});",
                self.slot(owner),
                args[0]
            )),
            Data::BufPush(owner) => self.line(format!(
                "s->m[{dst}]=pp_buf_push(s,s->m[{}],s->m[{}]);",
                self.slot(owner),
                args[0]
            )),
            Data::BufSet(owner) => self.line(format!(
                "s->m[{dst}]=pp_buf_set(s,s->m[{}],s->m[{}],s->m[{}]);",
                self.slot(owner),
                args[0],
                args[1]
            )),
            Data::FileRead(file_slot, owner) => {
                self.line(format!("clear_words(s->m+{dst},{n});"));
                self.line(format!(
                    "pp_file_read(s,s->m[{}],s->m[{}],s->m[{}],s->m+{dst});",
                    self.slot(file_slot),
                    self.slot(owner),
                    args[0]
                ));
            }
            Data::Cancelled => self.line(format!("s->m[{dst}]=(word)(s->res.cancelled!=0);")),
            Data::Write(slot) => {
                let (count, w) = self.items(&self.p.functions[self.id].slot_types[slot]);
                self.line(format!(
                    "s->m[{dst}]=put_item(s->m+{},{count},{w},s->m[{}],s->m+{});",
                    self.slot(slot),
                    args[0],
                    args[1]
                ));
            }
            Data::Updated => {
                let (count, w) = self.items(&e.children[0].ty);
                self.line(format!("clear_words(s->m+{dst},{n});"));
                self.line(format!("if (s->m[{}] < {count}) {{", args[1]));
                self.indent += 1;
                self.copy(dst + 1, args[0], n - 1);
                self.line(format!(
                    "s->m[{dst}]=put_item(s->m+{},{count},{w},s->m[{}],s->m+{});",
                    dst + 1,
                    args[1],
                    args[2]
                ));
                self.indent -= 1;
                self.line("}");
            }
            Data::Concat => self.line(format!(
                "PPM_TRY({id},join_text(s->m+{dst},s->m+{},s->m+{}));",
                args[0], args[1]
            )),
            Data::Chars => self.line(format!("s->m[{dst}]=count_scalars(s->m+{});", args[0])),
            Data::Sqrt => self.line(format!(
                "PPM_TRY({id},root_real(s->m+{dst},s->m[{}]));",
                args[0]
            )),
            Data::Hypot3 => self.line(format!(
                "PPM_TRY({id},hypot3_real(s->m+{dst},s->m[{}],s->m[{}],s->m[{}]));",
                args[0], args[1], args[2]
            )),
            Data::AsFloat => {
                let conversion = if e.children[0].ty == Type::I32 {
                    "signed_value"
                } else {
                    ""
                };
                self.line(format!(
                    "PPM_TRY({id},store_real(s->m+{dst},(float){conversion}(s->m[{}])));",
                    args[0]
                ));
            }
            _ => unreachable!("binding and control forms are emitted separately"),
        }
    }

    fn expr(&mut self, e: &Expr) -> Outcome<usize> {
        let dst = self.reserve(&e.ty, e)?;
        let mark = self.cells;
        let site = self.site(e);
        let w = self.width(&e.ty);
        match e.op {
            Op::If | Op::Opt(..) | Op::Res(..) | Op::Data(Data::Match) => self.branch(e, dst)?,
            Op::Fold(i, a, rel) => self.fold(e, dst, i, a, rel)?,
            Op::Data(Data::Seq) => {
                let (last, discarded) = e.children.split_last().expect("nonempty sequence");
                for child in discarded {
                    self.expr(child)?;
                    self.cells = mark;
                }
                let value = self.expr(last)?;
                self.copy(dst, value, w);
            }
            Op::Let(slot, rel) => {
                let init = self.expr(&e.children[0])?;
                self.bind(slot, init);
                let body = self.expr(&e.children[1])?;
                self.copy(dst, body, w);
                if rel {
                    self.release_slot(slot);
                }
            }
            Op::Data(Data::Var(slot) | Data::Own(slot)) => {
                let init = self.expr(&e.children[0])?;
                self.bind(slot, init);
                let body = self.expr(&e.children[1])?;
                self.copy(dst, body, w);
            }
            Op::Data(Data::Move(from, to, rel)) => {
                // The ownership checker prevents all further reads of the source.
                self.bind(to, self.slot(from));
                let value = self.expr(&e.children[0])?;
                self.copy(dst, value, w);
                if rel {
                    self.release_slot(to);
                }
            }
            Op::Data(Data::UsingFile(file_slot, body_is_failure)) => {
                let cap_cell = self.expr(&e.children[0])?;
                let fcell = self.reserve(&Type::File, e)?;
                self.bind(file_slot, fcell);
                let Type::Result(ok_ty, _) = &e.children[1].ty else {
                    unreachable!("checked using_file body result")
                };
                let ok_ty_id = self.registry.register(&self.p.package.types, ok_ty);
                self.line("{");
                self.indent += 1;
                self.line("word pp_fslot = 0, pp_oerr = 0;");
                self.line(format!(
                    "if (!pp_file_open(s, s->m[{cap_cell}], &pp_fslot, &pp_oerr)) {{"
                ));
                self.indent += 1;
                self.line(format!("clear_words(s->m+{dst},{w});"));
                self.line(format!("s->m[{dst}+1]=pp_oerr;"));
                self.indent -= 1;
                self.line("} else {");
                self.indent += 1;
                self.line(format!("s->m[{fcell}] = pp_fslot;"));
                let body_cell = self.expr(&e.children[1])?;
                self.line(format!(
                    "pp_finish_using_file(s, pp_fslot, {}, {ok_ty_id}, s->m+{body_cell}, s->m+{dst}, {w});",
                    u8::from(body_is_failure)
                ));
                self.indent -= 1;
                self.line("}");
                self.indent -= 1;
                self.line("}");
            }
            Op::Prim(p @ (Prim::At | Prim::Len)) if matches!(e.children[0].op, Op::View(_)) => {
                let view = &e.children[0];
                let Op::View(slot) = view.op else {
                    unreachable!()
                };
                // The view is evaluated before the index. If the index can
                // write this owner, preserve the original snapshot until at().
                let writes = e.children.get(1).is_some_and(|index| {
                    crate::codegen::nodes(index).any(|x| x.op == Op::Data(Data::Write(slot)))
                });
                let source = if writes {
                    self.expr(view)?
                } else {
                    self.site(view);
                    self.slot(slot)
                };
                let index = if p == Prim::At {
                    self.expr(&e.children[1])?
                } else {
                    0
                };
                self.primitive(e, dst, site, p, &[source, index]);
            }
            Op::Local(slot) | Op::View(slot) => self.copy(dst, self.slot(slot), w),
            Op::Byte(n) => self.line(format!("s->m[{dst}]={n};")),
            Op::Word(n) => self.line(format!("s->m[{dst}]={n}u;")),
            Op::Bool(v) => self.line(format!("s->m[{dst}]={};", u8::from(v))),
            Op::None | Op::Unit => self.line(format!("clear_words(s->m+{dst},{w});")),
            Op::Some | Op::Ok | Op::Err => {
                let child = self.expr(&e.children[0])?;
                self.line(format!("clear_words(s->m+{dst},{w});"));
                self.line(format!("s->m[{dst}]={};", u8::from(e.op != Op::Err)));
                self.copy(dst + 1, child, self.width(&e.children[0].ty));
            }
            op => {
                let args = e
                    .children
                    .iter()
                    .map(|child| self.expr(child))
                    .collect::<Outcome<Vec<_>>>()?;
                match op {
                    Op::Call(callee) => {
                        for (i, &arg) in args.iter().enumerate() {
                            self.copy(self.params[callee][i], arg, self.width(&e.children[i].ty));
                        }
                        self.line(format!("fn{callee}(s);"));
                        self.line("if (s->error) return;");
                        self.copy(dst, self.returns[callee], w);
                    }
                    Op::Prim(p) => self.primitive(e, dst, site, p, &args),
                    Op::Data(data) => self.data(e, dst, site, data, &args),
                    _ => unreachable!(),
                }
            }
        }
        self.cells = mark;
        Ok(dst)
    }
}

pub fn emit(p: &Program, entry: usize, order: &[usize]) -> Outcome<String> {
    let has_resources = order.iter().any(|&id| {
        let f = &p.functions[id];
        !f.sig.effects.is_empty()
            || p.package.types.uses_resources(&f.sig.result)
            || f.sig
                .params
                .iter()
                .any(|(_, t)| p.package.types.uses_resources(t))
            || f.slot_types
                .iter()
                .any(|t| p.package.types.uses_resources(t))
    });
    let mut emitter = Emitter {
        p,
        registry: Descriptors::default(),
        code: String::new(),
        cells: 0,
        peak: 0,
        params: vec![Vec::new(); p.functions.len()],
        slots: Vec::new(),
        returns: vec![0; p.functions.len()],
        points: Vec::new(),
        id: 0,
        indent: 0,
    };
    for &id in order {
        let f = &p.functions[id];
        emitter.id = id;
        emitter.slots = vec![None; f.slot_types.len()];
        for (i, (_, ty)) in f.sig.params.iter().enumerate() {
            let offset = emitter.reserve(ty, &f.body)?;
            emitter.bind(i, offset);
            emitter.params[id].push(offset);
        }
        emitter.line(format!("static void fn{id}(state *s) {{"));
        emitter.indent = 1;
        emitter.returns[id] = emitter.expr(&f.body)?;
        for &slot in &f.exit_releases {
            emitter.release_slot(slot);
        }
        emitter.cells = emitter.peak;
        emitter.indent = 0;
        emitter.line("}");
    }
    let sig = &p.functions[entry].sig;
    let types = &p.package.types;
    let inputs = sig
        .params
        .iter()
        .map(|(_, ty)| emitter.registry.register(types, ty))
        .collect::<Vec<_>>();
    let result = emitter.registry.register(types, &sig.result);
    let mut out = format!(
        "/* PePoLa module, {} */\n#define PP_CELLS {}\n#define PP_TEXT_MAX {MAX_TEXT}\n",
        p.source_id, emitter.peak
    );
    if has_resources {
        out.push_str("#define PP_HAS_RESOURCES 1\n");
    }
    writeln!(
        out,
        "#define PP_META {}",
        json(&metadata(Some(&p.source_id)))
    )
    .unwrap();
    out.push_str(include_str!("../native/module.c"));
    emitter.registry.write(&mut out);
    if has_resources {
        out.push_str(include_str!("../native/resources.c"));
    }
    table(&mut out, "inputs", &inputs);
    table(&mut out, "locations", &emitter.params[entry]);
    out.push_str("static const char *const pp_expected[]={");
    for (name, ty) in &sig.params {
        write!(
            out,
            "{},",
            json(&format!("expected {ty} for '{}'", name.text))
        )
        .unwrap();
    }
    out.push_str("NULL};\n");
    writeln!(
        out,
        "static const point points[]={{\n{}\n}};",
        emitter.points.join(",\n")
    )
    .unwrap();
    out.push_str(&emitter.code);
    writeln!(out, "#define PP_NAME {}", json(&sig.name.text)).unwrap();
    writeln!(
        out,
        "#define PP_RETURN_NAME {}",
        json(&sig.result.to_string())
    )
    .unwrap();
    writeln!(
        out,
        "#define PP_RETURN {result}\n#define PP_ENTRY fn{entry}\n#define PP_FUEL {DEFAULT_FUEL}\n#define PP_VALUE_MAX {}u", crate::inputs::MAX_VALUE
    )
    .unwrap();
    writeln!(
        out,
        "#define PP_RESULT_CELL {}\n#define PP_ARITY {}",
        emitter.returns[entry],
        inputs.len()
    )
    .unwrap();
    out.push_str(include_str!("../native/module_host.c"));
    out.push_str(crate::codegen::ARGUMENTS);
    if out.len() > MAX_C {
        return Err(issue(
            "L001",
            "native",
            "generated translation unit exceeds 8 MiB",
        ));
    }
    Ok(out)
}
