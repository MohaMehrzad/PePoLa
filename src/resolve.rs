use crate::data::{self, Shape};
use crate::lang::{MAX_DEPTH, Prim, Site, Span};
use crate::package::Package;
use crate::report::{Failure, Outcome, issue};
use crate::syntax::{Parsed, Raw};
use std::collections::{HashMap, HashSet};

pub type Names = HashMap<String, usize>;

pub struct Resolution {
    pub functions: Names,
    pub slots: Vec<Names>,
}

fn atom(name: &str) -> bool {
    matches!(name, "none" | "unit" | "false" | "true")
}

fn built_in_arity(name: &str) -> Option<usize> {
    Some(match name {
        "u8" | "some" | "ok" | "err" => 1,
        "if" | "let" => 3,
        "opt" => 4,
        "res" | "fold" => 5,
        _ => match Prim::parse(name)? {
            Prim::Widen | Prim::Len => 1,
            _ => 2,
        },
    })
}

pub fn reserved(name: &str) -> bool {
    matches!(name, "fn" | "bool" | "u32" | "option" | "array" | "result")
        || atom(name)
        || built_in_arity(name).is_some()
}

// Argument positions in the source, including the binder tokens.
fn binders(name: &str, extended: bool) -> &'static [usize] {
    match name {
        "var" | "own" if extended => &[0],
        "move" | "borrow" | "edit" | "using_file" if extended => &[1],
        "let" => &[0],
        "opt" => &[2],
        "res" => &[1, 3],
        "fold" => &[1, 2],
        _ => &[],
    }
}

fn binding_refs(name: &str, extended: bool) -> &'static [usize] {
    if !extended {
        return &[];
    }
    match name {
        "set" | "move" | "borrow" | "edit" | "freeze" | "write" | "move_out" | "buf_len"
        | "buf_cap" | "buf_at" | "buf_push" | "buf_set" => &[0],
        "file_read" => &[0, 1],
        _ => &[],
    }
}

fn label(pkg: &Package, name: &str, i: usize) -> bool {
    pkg.extended()
        && match name {
            "field" => i == 1,
            "io_error" => i == 0,
            "match" => i % 2 == 1,
            n => pkg
                .types
                .find(n)
                .is_some_and(|id| matches!(pkg.types.definitions[id].shape, Shape::Enum(_))),
        }
}

fn special(pkg: &Package, name: &str) -> bool {
    reserved(name) || pkg.extended() && (data::is_builtin(name) || pkg.types.find(name).is_some())
}

fn structure(
    raw: &Raw,
    caller: usize,
    module: &Parsed,
    names: &Names,
    pkg: &Package,
) -> Outcome<()> {
    let sym = &module.declarations[caller].0.name.text;
    let err = |msg: String| issue("S001", "forms", msg).in_node(sym, &raw.site);
    if raw.site.path.len() >= MAX_DEPTH {
        return Err(issue("L001", "forms", "expression exceeds depth 64").in_node(sym, &raw.site));
    }
    let name = raw.head.as_str();
    let Some(args) = &raw.args else {
        if (reserved(name) || pkg.extended() && data::is_builtin(name)) && !atom(name) {
            return Err(err(format!("'{name}' cannot be used as a value")));
        }
        return Ok(());
    };
    let name = pkg
        .call_name(pkg.origins[caller], name)
        .map_err(|e| e.in_node(sym, &raw.site))?;
    if names.get(name).is_some_and(|&i| !pkg.can_call(caller, i))
        || pkg
            .types
            .find(name)
            .is_some_and(|i| !pkg.can_construct(caller, i))
    {
        return Err(issue(
            "N001",
            "imports",
            format!("'{name}' requires a direct import"),
        )
        .in_node(sym, &raw.site));
    }
    let arity = built_in_arity(name).or_else(|| {
        names
            .get(name)
            .map(|&i| module.declarations[i].0.params.len())
    });
    let arity = if pkg.extended() {
        if matches!(name, "seq" | "list" | "match") {
            let valid = match name {
                "seq" => (2..=64).contains(&args.len()),
                "match" => args.len() >= 3 && args.len() <= 129 && args.len() % 2 == 1,
                _ => (1..=data::MAX_ITEMS).contains(&args.len()),
            };
            if !valid {
                return Err(err(format!("invalid argument count for '{name}'")));
            }
            Some(args.len())
        } else {
            arity.or_else(|| data::arity(name)).or_else(|| {
                pkg.types
                    .find(name)
                    .map(|id| match &pkg.types.definitions[id].shape {
                        Shape::Enum(_) => 1,
                        Shape::Struct(f) => f.len(),
                    })
            })
        }
    } else {
        arity
    };
    if let Some(n) = arity {
        if n != args.len() {
            return Err(err(format!(
                "'{}' expects {n} arguments, found {}",
                raw.head,
                args.len()
            )));
        }
    } else if special(pkg, name) {
        return Err(err(format!("'{name}' cannot be called")));
    }
    // A byte's decimal is literal data, not a second expression.
    if name == "u8" {
        if !args[0].is_decimal() {
            return Err(err("u8 requires one decimal literal".into()));
        }
        return Ok(());
    }
    if pkg.extended() && name == "i32" {
        if !args[0].literal() || data::signed(&args[0].head).is_none() {
            return Err(err(
                "i32 requires a canonical signed decimal in range".into()
            ));
        }
        return Ok(());
    }
    let refs = binding_refs(name, pkg.extended());
    for (i, arg) in args.iter().enumerate() {
        let reference = refs.contains(&i);
        if reference && (reserved(&arg.head) || data::is_builtin(&arg.head)) {
            return Err(err(format!("'{name}' requires a binding as argument {i}")));
        }
        if (reference || label(pkg, name, i) || binders(name, pkg.extended()).contains(&i))
            && !arg.is_label()
        {
            return Err(err(format!(
                "argument {i} of '{name}' must be a single binding name"
            )));
        }
    }
    // Binding references have a scope check but no expression or fuel cost.
    for (i, arg) in args.iter().enumerate() {
        if !refs.contains(&i) && !binders(name, pkg.extended()).contains(&i) && !label(pkg, name, i)
        {
            structure(arg, caller, module, names, pkg)?;
        }
    }
    Ok(())
}

struct Scope<'a> {
    pkg: &'a Package,
    id: usize,
    symbol: &'a str,
    functions: &'a Names,
    locals: Names,
    visible: HashSet<String>,
    edges: Vec<(usize, &'a Site)>,
}

impl<'a> Scope<'a> {
    fn error(&self, message: String, span: Span) -> Failure {
        let mut err = issue("N001", "names", message).at(span);
        err.symbol = Some(self.symbol.to_owned());
        err
    }

    fn reserve(&mut self, name: &str, span: Span) -> Outcome<()> {
        if reserved(name)
            || self.pkg.extended() && data::is_builtin(name)
            || self.pkg.visible_shared(self.id, name)
            || self
                .pkg
                .types
                .find(name)
                .is_some_and(|ty| self.pkg.can_construct(self.id, ty))
            || self
                .functions
                .get(name)
                .is_some_and(|&id| self.pkg.can_call(self.id, id))
            || self.locals.contains_key(name)
        {
            return Err(self.error(
                format!("'{name}' is reserved or already declared. Choose a fresh name"),
                span,
            ));
        }
        self.locals.insert(name.to_owned(), self.locals.len());
        Ok(())
    }

    fn visit(&mut self, raw: &'a Raw) -> Outcome<()> {
        let name = raw.head.as_str();
        let Some(args) = &raw.args else {
            if !atom(name) && !raw.literal() && !self.visible.contains(name) {
                let msg = if self
                    .pkg
                    .lookup(self.pkg.origins[self.id], name)
                    .ok()
                    .and_then(|n| self.functions.get(n))
                    .is_some_and(|&id| self.pkg.can_call(self.id, id))
                {
                    format!("function '{name}' must be called with parentheses")
                } else {
                    format!("unbound value '{name}'")
                };
                return Err(issue("N001", "names", msg).in_node(self.symbol, &raw.site));
            }
            return Ok(());
        };
        if name == "u8" || self.pkg.extended() && name == "i32" {
            return Ok(());
        }
        let name = self.pkg.bound(self.id, name);
        if let Some(&callee) = self.functions.get(name) {
            self.edges.push((callee, &raw.site));
        } else if !special(self.pkg, name) {
            return Err(
                issue("N001", "names", format!("no function named '{name}'"))
                    .in_node(self.symbol, &raw.site),
            );
        }
        for &i in binders(name, self.pkg.extended()) {
            self.reserve(&args[i].head, args[i].site.source)?;
        }
        for (i, arg) in args.iter().enumerate() {
            if binders(name, self.pkg.extended()).contains(&i) || label(self.pkg, name, i) {
                continue;
            }
            let in_scope: &[usize] = match (name, i) {
                ("var" | "own", 2) if self.pkg.extended() => &[0],
                ("borrow" | "move" | "edit" | "using_file", 2) if self.pkg.extended() => &[1],
                ("let", 2) => &[0],
                ("opt", 3) => &[2],
                ("res", 2) => &[1],
                ("res", 4) => &[3],
                ("fold", 4) => &[1, 2],
                _ => &[],
            };
            for &b in in_scope {
                self.visible.insert(args[b].head.clone());
            }
            self.visit(arg)?;
            for &b in in_scope {
                self.visible.remove(&args[b].head);
            }
        }
        Ok(())
    }
}

// A legal module can contain thousands of calls in a chain. Keep traversal off the host call stack.
fn reject_cycles(module: &Parsed, pkg: &Package, edges: &[Vec<(usize, &Site)>]) -> Outcome<()> {
    let mut active = vec![false; edges.len()];
    let mut finished = active.clone();
    for start in 0..edges.len() {
        if finished[start] {
            continue;
        }
        let mut stack = vec![(start, 0)];
        active[start] = true;
        while let Some((id, next)) = stack.last_mut() {
            let here = *id;
            if let Some(&(to, site)) = edges[here].get(*next) {
                *next += 1;
                if active[to] {
                    let callee = &module.declarations[to].0.name.text;
                    let caller = &module.declarations[here].0.name.text;
                    return Err(pkg.in_function(
                        here,
                        issue(
                            "N001",
                            "names",
                            format!("call to '{callee}' creates a cycle"),
                        )
                        .in_node(caller, site),
                    ));
                }
                if !finished[to] {
                    active[to] = true;
                    stack.push((to, 0));
                }
            } else {
                finished[here] = true;
                active[here] = false;
                stack.pop();
            }
        }
    }
    Ok(())
}

pub fn resolve(module: &Parsed, pkg: &Package) -> Outcome<Resolution> {
    let mut functions = Names::new();
    for (id, (sig, _)) in module.declarations.iter().enumerate() {
        let name = &sig.name;
        if special(pkg, &name.text) || functions.insert(name.text.clone(), id).is_some() {
            return Err(pkg.in_function(
                id,
                issue(
                    "N001",
                    "names",
                    format!("reserved or duplicate function '{}'", name.text),
                )
                .at(name.span),
            ));
        }
    }
    // Validate every header before examining any body. A conflicting parameter
    // must not be hidden by an unrelated structural error in a declaration.
    let mut scopes = Vec::with_capacity(module.declarations.len());
    for (id, (sig, _)) in module.declarations.iter().enumerate() {
        let mut scope = Scope {
            id,
            pkg,
            symbol: &sig.name.text,
            functions: &functions,
            locals: Names::new(),
            visible: HashSet::new(),
            edges: Vec::new(),
        };
        for (param, _) in &sig.params {
            scope
                .reserve(&param.text, param.span)
                .map_err(|e| pkg.in_function(id, e))?;
            scope.visible.insert(param.text.clone());
        }
        scopes.push(scope);
    }
    for (id, (_, raw)) in module.declarations.iter().enumerate() {
        structure(raw, id, module, &functions, pkg).map_err(|e| pkg.in_function(id, e))?;
    }
    let mut slots = Vec::new();
    let mut edges = Vec::new();
    for ((_, raw), mut scope) in module.declarations.iter().zip(scopes) {
        scope.visit(raw).map_err(|e| pkg.in_function(scope.id, e))?;
        slots.push(scope.locals);
        edges.push(scope.edges);
    }
    reject_cycles(module, pkg, &edges)?;
    Ok(Resolution { functions, slots })
}
