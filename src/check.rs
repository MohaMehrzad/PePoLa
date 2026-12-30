use crate::data::{self, Data, Shape};
use crate::lang::{Expr, Function, MAX_DEPTH, Op, Prim, Program, Type};
use crate::package::{self, Package, ParseCache};
use crate::report::{Failure, Outcome, issue};
use crate::resolve::{self, Names};
use crate::syntax::{Parsed, Raw};
use std::rc::Rc;

#[path = "check_data.rs"]
mod check_data;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
enum Access {
    #[default]
    Value,
    Variable,
    Owner,
    Moved,
    Locked,
    View(usize, bool),
}

struct Checker<'a> {
    package: &'a Package,
    id: usize,
    access: Vec<Access>,
    literals: Vec<Rc<str>>,
    symbol: &'a str,
    module: &'a Parsed,
    functions: &'a Names,
    slots: &'a Names,
    bindings: Vec<Option<Type>>,
}

impl Checker<'_> {
    fn error(&self, raw: &Raw, message: impl Into<String>) -> Failure {
        issue("T001", "types", message).in_node(self.symbol, &raw.site)
    }

    fn bind(&mut self, name: &Raw, ty: Type) -> usize {
        let index = self.slots[&name.head];
        self.bindings[index] = Some(ty);
        index
    }

    fn primitive(&mut self, p: Prim, args: &[Raw]) -> Outcome<(Op, Type, Vec<Expr>)> {
        let left = if matches!(p, Prim::At | Prim::Len)
            && args[0].is_label()
            && let Some(&i) = self.slots.get(&args[0].head)
            && let Access::View(owner, _) = self.access[i]
        {
            Expr {
                op: Op::View(owner),
                ty: self.bindings[i].clone().unwrap(),
                checking: false,
                children: vec![],
                site: args[0].site.clone(),
            }
        } else {
            self.expression(&args[0], (p == Prim::Widen).then_some(&Type::U8))?
        };
        let (ty, other) = match p {
            Prim::Widen => (Type::U32, None),
            Prim::Len | Prim::At => {
                let elem = match &left.ty {
                    Type::Array(_) => Type::U8,
                    Type::List(t, _) => t.as_ref().clone(),
                    Type::Text => Type::U32,
                    _ => {
                        return Err(self.error(
                            &args[0],
                            if self.package.extended() {
                                "expected a list, text or fixed byte array"
                            } else {
                                "expected a fixed byte array"
                            },
                        ));
                    }
                };
                if p == Prim::Len {
                    (Type::U32, None)
                } else {
                    (Type::Option(elem.into()), Some(Type::U32))
                }
            }
            _ => {
                if !(matches!(left.ty, Type::U8 | Type::U32)
                    || left.ty == Type::I32 && p != Prim::WrapAdd
                    || left.ty == Type::F32 && !matches!(p, Prim::WrapAdd | Prim::Rem)
                    || p == Prim::Eq && (left.ty == Type::Bool || self.package.extended()))
                {
                    return Err(self.error(
                        &args[0],
                        if self.package.extended() {
                            "operation is not defined for this type or numeric width"
                        } else if p == Prim::Eq {
                            "expected u8, u32 or bool"
                        } else {
                            "expected u8 or u32"
                        },
                    ));
                }
                let result = if matches!(p, Prim::Lt | Prim::Eq) {
                    Type::Bool
                } else {
                    left.ty.clone()
                };
                (result, Some(left.ty.clone()))
            }
        };
        let mut children = vec![left];
        if let Some(t) = other {
            children.push(self.expression(&args[1], Some(&t))?);
        }
        Ok((Op::Prim(p), ty, children))
    }

    fn branches(&mut self, a: &Raw, b: &Raw, expected: Option<&Type>) -> Outcome<(Expr, Expr)> {
        let before = self.access.clone();
        let first = self.expression(a, expected)?;
        let after = std::mem::replace(&mut self.access, before);
        let second = self.expression(b, Some(&first.ty))?;
        if self.access != after {
            return Err(self.ownership(b, "all arms must leave owners in the same state"));
        }
        Ok((first, second))
    }

    fn tag(
        &mut self,
        raw: &Raw,
        args: &[Raw],
        expected: Option<&Type>,
    ) -> Outcome<(Op, Type, Vec<Expr>)> {
        let head = raw.head.as_str();
        match (head, expected) {
            ("none", Some(t @ Type::Option(_))) => Ok((Op::None, t.clone(), vec![])),
            ("some", Some(t @ Type::Option(inner))) => {
                let child = self.expression(&args[0], Some(inner))?;
                Ok((Op::Some, t.clone(), vec![child]))
            }
            ("some", None) => {
                let child = self.expression(&args[0], None)?;
                if child.ty.depth() >= MAX_DEPTH {
                    return Err(
                        issue("L001", "types", "inferred option exceeds type depth 64")
                            .in_node(self.symbol, &raw.site),
                    );
                }
                Ok((Op::Some, Type::Option(child.ty.clone().into()), vec![child]))
            }
            ("ok" | "err", Some(t @ Type::Result(good, bad))) => {
                let (op, inner) = if head == "ok" {
                    (Op::Ok, good)
                } else {
                    (Op::Err, bad)
                };
                let child = self.expression(&args[0], Some(inner))?;
                Ok((op, t.clone(), vec![child]))
            }
            (_, None) => Err(self.error(
                raw,
                format!(
                    "'{head}' needs an expected type. Use a typed parameter or return position"
                ),
            )),
            (_, Some(t)) => Err(self.error(raw, format!("'{head}' cannot construct {t}"))),
        }
    }

    fn expression(&mut self, raw: &Raw, expected: Option<&Type>) -> Outcome<Expr> {
        let name = if raw.args.is_some() {
            self.package.bound(self.id, &raw.head)
        } else {
            &raw.head
        };
        let args = raw.args.as_deref().unwrap_or_default();
        let (op, ty, children) = match name {
            "true" | "false" => (Op::Bool(name == "true"), Type::Bool, vec![]),
            "unit" => (Op::Unit, Type::Unit, vec![]),
            "u8" => {
                let byte = args[0]
                    .head
                    .parse()
                    .map_err(|_| self.error(raw, "byte literal must be in 0..255"))?;
                (Op::Byte(byte), Type::U8, vec![])
            }
            "some" | "none" | "ok" | "err" => self.tag(raw, args, expected)?,
            "if" => {
                let c = self.expression(&args[0], Some(&Type::Bool))?;
                let (yes, no) = self.branches(&args[1], &args[2], expected)?;
                (Op::If, yes.ty.clone(), vec![c, yes, no])
            }
            "let" => {
                let value = self.expression(&args[1], None)?;
                let slot = self.bind(&args[0], value.ty.clone());
                let body = self.expression(&args[2], expected)?;
                (Op::Let(slot), body.ty.clone(), vec![value, body])
            }
            "opt" => {
                let selector = self.expression(&args[0], None)?;
                let Type::Option(inner) = &selector.ty else {
                    return Err(self.error(&args[0], "opt requires an option selector"));
                };
                let slot = self.bind(&args[2], inner.as_ref().clone());
                let (absent, present) = self.branches(&args[1], &args[3], expected)?;
                (
                    Op::Opt(slot),
                    absent.ty.clone(),
                    vec![selector, absent, present],
                )
            }
            "res" => {
                let selector = self.expression(&args[0], None)?;
                let Type::Result(ok, err) = &selector.ty else {
                    return Err(self.error(&args[0], "res requires a result selector"));
                };
                let x = self.bind(&args[1], ok.as_ref().clone());
                let e = self.bind(&args[3], err.as_ref().clone());
                let (yes, no) = self.branches(&args[2], &args[4], expected)?;
                (Op::Res(x, e), yes.ty.clone(), vec![selector, yes, no])
            }
            "fold" => {
                let n = self.expression(&args[0], Some(&Type::U32))?;
                let seed = self.expression(&args[3], expected)?;
                let i = self.bind(&args[1], Type::U32);
                let a = self.bind(&args[2], seed.ty.clone());
                let before = self.access.clone();
                let step = self.expression(&args[4], Some(&seed.ty))?;
                if self.access != before {
                    return Err(
                        self.ownership(&args[4], "a fold step must preserve every outer owner")
                    );
                }
                (Op::Fold(i, a), seed.ty.clone(), vec![n, seed, step])
            }
            _ if raw.is_decimal() => {
                let n = name
                    .parse()
                    .map_err(|_| self.error(raw, "u32 literal must be in 0..4294967295"))?;
                (Op::Word(n), Type::U32, vec![])
            }
            _ if self.package.extended()
                && (raw.literal()
                    || data::is_builtin(name)
                    || raw.args.is_some() && self.package.types.find(name).is_some()) =>
            {
                self.data(raw, args, expected)?
            }
            _ if raw.args.is_none() => {
                let slot = self.slots[name];
                match self.access[slot] {
                    Access::Value | Access::Variable => (),
                    Access::Moved => return Err(self.ownership(raw, "use after move or freeze")),
                    Access::Locked => return Err(self.ownership(raw, "owner is already on loan")),
                    Access::Owner => {
                        return Err(self.ownership(
                            raw,
                            "owners cannot be copied. Use borrow, edit, move or freeze",
                        ));
                    }
                    Access::View(..) => {
                        return Err(
                            self.ownership(raw, "a loan cannot escape. Use at, len or write")
                        );
                    }
                }
                let ty = self.bindings[slot].clone().expect("resolved local");
                (Op::Local(slot), ty, vec![])
            }
            _ => {
                if let Some(p) = Prim::parse(name) {
                    self.primitive(p, args)?
                } else {
                    let id = self.functions[name];
                    let sig = &self.module.declarations[id].0;
                    let mut children = Vec::with_capacity(args.len());
                    for (arg, (_, t)) in args.iter().zip(&sig.params) {
                        children.push(self.expression(arg, Some(t))?);
                    }
                    (Op::Call(id), sig.result.clone(), children)
                }
            }
        };
        // Signatures, fields and binding sites already have validated layouts.
        // Only these operations can synthesize a wider or deeper type.
        if self.package.extended()
            && matches!(
                op,
                Op::Some | Op::Prim(Prim::At) | Op::Data(Data::List | Data::Updated)
            )
        {
            self.package
                .types
                .layout(&ty)
                .map_err(|e| e.in_node(self.symbol, &raw.site))?;
        }
        if let Some(t) = expected
            && *t != ty
        {
            let hint = if *t == Type::U8 && raw.is_decimal() {
                " (byte literals use u8(n))"
            } else {
                ""
            };
            let mut error = self.error(raw, format!("expected {t}, found {ty}{hint}"));
            error.mismatch = Some((t.clone(), ty));
            return Err(error);
        }
        Ok(Expr {
            op,
            ty,
            checking: expected.is_some(),
            children,
            site: raw.site.clone(),
        })
    }
}

#[cfg(test)]
pub fn compile(source: &[u8]) -> Outcome<Program> {
    compile_against(source, "-", &mut ParseCache::default(), None)
}

pub fn compile_at(source: &[u8], file: &str, cache: &mut ParseCache) -> Outcome<Program> {
    let (_, program) = diagnose(source, file, cache, None, &mut Vec::new())?;
    Ok(program)
}

// Suggestions must describe the exact graph that produced the error. Candidate
// checks use compile_against directly, so an invalid edit cannot invoke repairs.
fn diagnose(
    source: &[u8],
    file: &str,
    cache: &mut ParseCache,
    previous: Option<&Snapshot>,
    changed: &mut Vec<bool>,
) -> Outcome<(Parsed, Program)> {
    let (module, package) = package::load(source, file, cache)
        .map_err(|e| crate::repair::suggest(e, source, file, cache.streamed, None))?;
    let functions = typecheck(&module, &package, previous, changed).map_err(|e| {
        crate::repair::suggest(e, source, file, cache.streamed, Some((&module, &package)))
    })?;
    let program = Program {
        source_id: package.identity(source),
        canonical: module.canonical.clone(),
        functions,
        package,
    };
    Ok((module, program))
}

pub fn compile_against(
    source: &[u8],
    file: &str,
    cache: &mut ParseCache,
    snapshot: Option<&Package>,
) -> Outcome<Program> {
    let (module, package) = package::load_against(source, file, cache, snapshot)?;
    let functions = typecheck(&module, &package, None, &mut Vec::new())?;
    Ok(Program {
        source_id: package.identity(source),
        canonical: module.canonical,
        functions,
        package,
    })
}

fn typecheck(
    module: &Parsed,
    package: &Package,
    previous: Option<&Snapshot>,
    changed: &mut Vec<bool>,
) -> Outcome<Vec<Function>> {
    let names = resolve::resolve(module, package)?;
    let previous = previous.filter(|old| old.compatible(module, package));
    let mut functions = Vec::new();
    for (id, ((sig, raw), locals)) in module.declarations.iter().zip(&names.slots).enumerate() {
        if let Some(old) = previous
            && &old.parsed.declarations[id].1 == raw
        {
            let mut cached = old.program.functions[id].clone();
            cached.sig = sig.clone();
            functions.push(cached);
            changed.push(false);
            continue;
        }
        changed.push(true);
        let mut checker = Checker {
            symbol: &sig.name.text,
            module,
            package,
            id,
            functions: &names.functions,
            slots: locals,
            bindings: vec![None; locals.len()],
            access: vec![Access::Value; locals.len()],
            literals: Vec::new(),
        };
        for (i, (_, t)) in sig.params.iter().enumerate() {
            checker.bindings[i] = Some(t.clone());
        }
        let body = checker
            .expression(raw, Some(&sig.result))
            .map_err(|e| package.in_function(id, e))?;
        let mut slots = vec![String::new(); locals.len()];
        for (name, &slot) in locals {
            slots[slot] = name.clone();
        }
        functions.push(Function {
            sig: sig.clone(),
            body: body.into(),
            slots,
            literals: checker.literals,
            slot_types: checker
                .bindings
                .into_iter()
                .map(|t| t.expect("checked binding type"))
                .collect(),
        });
    }
    Ok(functions)
}

pub struct Snapshot {
    pub program: Program,
    parsed: Parsed,
}

impl Snapshot {
    // Compare actual declarations and the import graph, never a timestamp or
    // short revision label. An interface change invalidates all checked bodies.
    fn compatible(&self, next: &Parsed, pkg: &Package) -> bool {
        let old = &self.program.package;
        old.origins == pkg.origins
            && old.type_units == pkg.type_units
            && old.types.definitions == pkg.types.definitions
            && old.units.len() == pkg.units.len()
            && old
                .units
                .iter()
                .zip(&pkg.units)
                .all(|(a, b)| a.name == b.name && a.imports == b.imports)
            && self
                .parsed
                .declarations
                .iter()
                .zip(&next.declarations)
                .all(|((a, _), (b, _))| {
                    a.name.text == b.name.text
                        && a.result == b.result
                        && a.params.len() == b.params.len()
                        && a.params
                            .iter()
                            .zip(&b.params)
                            .all(|((an, at), (bn, bt))| an.text == bn.text && at == bt)
                })
    }
}

pub struct Incremental {
    pub parse: ParseCache,
    pub previous: Option<Snapshot>,
    pub reused: usize,
}

impl Default for Incremental {
    fn default() -> Self {
        Self {
            parse: ParseCache::for_session(),
            previous: None,
            reused: 0,
        }
    }
}

impl Incremental {
    pub fn update(&mut self, source: &[u8], file: &str) -> Outcome<Vec<bool>> {
        self.reused = 0;
        let mut dirty = Vec::new();
        let (parsed, program) = diagnose(
            source,
            file,
            &mut self.parse,
            self.previous.as_ref(),
            &mut dirty,
        )?;
        self.parse.retain_graph(file, &program.package);
        self.reused = dirty.iter().filter(|&&changed| !changed).count();

        // Successful executions are reusable only when their entire call
        // closure is unchanged, including unselected branches and dependencies.
        let mut callers = vec![Vec::new(); program.functions.len()];
        let mut work = Vec::new();
        for (id, f) in program.functions.iter().enumerate() {
            if dirty[id] {
                work.push(id);
            }
            for expr in crate::codegen::nodes(&f.body) {
                if let Op::Call(to) = expr.op {
                    callers[to].push(id);
                }
            }
        }
        while let Some(changed) = work.pop() {
            for &parent in &callers[changed] {
                if !dirty[parent] {
                    dirty[parent] = true;
                    work.push(parent);
                }
            }
        }
        self.previous = Some(Snapshot { program, parsed });
        Ok(dirty)
    }
}
