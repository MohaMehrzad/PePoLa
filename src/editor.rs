//! Read-only views into a checked module. A preview never updates a file,
//! accepts a transaction, grants authority, or proves a behavioral property.
use crate::data::Data;
use crate::lang::{Expr, Function, MAX_DEPTH, Op, Program, Type};
use crate::report::{Outcome, issue, json, site_fields};
use crate::value;
use std::collections::BTreeMap;

pub fn parse_path(arg: &str) -> Outcome<Vec<u16>> {
    let bad = || {
        issue(
            "usage",
            "cli",
            "expected --path '[0,1]' or --path '[]' for a root",
        )
    };
    let inner = arg
        .trim_ascii()
        .strip_prefix('[')
        .and_then(|s| s.strip_suffix(']'))
        .ok_or_else(bad)?;
    if inner.trim_ascii().is_empty() {
        return Ok(Vec::new());
    }
    let mut result = Vec::new();
    for part in inner.split(',') {
        if result.len() == MAX_DEPTH - 1 {
            return Err(issue("L001", "slot", "a path can have at most 63 indices"));
        }
        let index = value::decimal(part.trim_ascii())
            .and_then(|n| n.try_into().ok())
            .ok_or_else(bad)?;
        result.push(index);
    }
    Ok(result)
}

pub struct Slot<'a> {
    pub expr: &'a Expr,
    visible: Vec<(&'a str, &'a Type)>,
    parent: Option<&'a Expr>,
    access: BTreeMap<&'a str, (&'static str, &'a Type)>,
    effects: crate::lang::Effects,
}

fn child(node: &Expr, index: u16) -> Option<&Expr> {
    node.children
        .iter()
        .find(|e| e.site.path.last() == Some(&index))
}

pub fn locate<'a>(p: &'a Program, f: &'a Function, path: &[u16]) -> Outcome<Slot<'a>> {
    let mut expr = f.body.as_ref();
    let mut parent = None;
    let mut resources: BTreeMap<&str, (&str, &Type)> = BTreeMap::new();
    let mut visible = Vec::new();
    for (n, t) in &f.sig.params {
        visible.push((n.text.as_str(), t));
        if p.package.types.is_owned(t) {
            resources.insert(n.text.as_str(), ("owner", t));
        }
    }
    for &i in path {
        let next = child(expr, i).ok_or_else(|| {
            issue(
                "V001",
                "slot",
                format!("no expression at child {i}. Binders, binding references, labels and literal payloads have no slots"),
            )
            .in_node(&f.sig.name.text, &expr.site)
        })?;
        let parts = &expr.children;
        // Earlier strict operands can consume an outer owner. A branch sees
        // only its selector's effects. Checked alternatives agree at the join.
        let preceding = match expr.op {
            Op::If | Op::Opt(..) | Op::Res(..) | Op::Data(Data::Match) => usize::from(i != 0),
            _ => parts
                .iter()
                .take_while(|e| e.site.path.last() != Some(&i))
                .count(),
        };
        let mut done: Vec<&Expr> = parts[..preceding].iter().collect();
        while let Some(earlier) = done.pop() {
            if let Op::Data(Data::Freeze(owner) | Data::Take(owner) | Data::Move(owner, _, _)) =
                earlier.op
                && let Some((state, _)) = resources.get_mut(f.slots[owner].as_str())
            {
                *state = "moved";
            }
            done.extend(&earlier.children);
        }
        match (expr.op, i, &parts[0].ty) {
            (Op::Data(Data::Var(x)), 2, t) => {
                visible.push((&f.slots[x], t));
                resources.insert(&f.slots[x], ("var", t));
            }
            (Op::Data(Data::Own(x)), 2, t) => {
                resources.insert(&f.slots[x], ("owner", t));
            }
            (Op::Data(Data::Move(old, new, _)), 2, _) => {
                resources.insert(&f.slots[old], ("moved", &f.slot_types[old]));
                resources.insert(&f.slots[new], ("owner", &f.slot_types[new]));
            }
            (Op::Data(Data::Loan(old, view, writable)), 2, _) => {
                resources.insert(&f.slots[old], ("locked", &f.slot_types[old]));
                resources.insert(
                    &f.slots[view],
                    (
                        if writable { "edit" } else { "borrow" },
                        &f.slot_types[view],
                    ),
                );
            }
            (Op::Data(Data::UsingFile(file_slot, _)), 2, _) => {
                resources.insert(&f.slots[file_slot], ("scoped", &f.slot_types[file_slot]));
            }
            (Op::Let(x, _), 2, t) => {
                if p.package.types.is_owned(t) {
                    resources.insert(&f.slots[x], ("owner", t));
                } else {
                    visible.push((&f.slots[x], t));
                }
            }
            (Op::Opt(x, _), 3, Type::Option(t)) => {
                if p.package.types.is_owned(t) {
                    resources.insert(&f.slots[x], ("owner", t));
                } else {
                    visible.push((&f.slots[x], t));
                }
            }
            (Op::Res(x, _, _, _), 2, Type::Result(t, _)) => {
                if p.package.types.is_owned(t) {
                    resources.insert(&f.slots[x], ("owner", t));
                } else {
                    visible.push((&f.slots[x], t));
                }
            }
            (Op::Res(_, _, e, _), 4, Type::Result(_, t)) => {
                if p.package.types.is_owned(t) {
                    resources.insert(&f.slots[e], ("owner", t));
                } else {
                    visible.push((&f.slots[e], t));
                }
            }
            (Op::Fold(index, acc, _), 4, _) => {
                visible.push((&f.slots[index], &Type::U32));
                if p.package.types.is_owned(&parts[1].ty) {
                    resources.insert(&f.slots[acc], ("owner", &parts[1].ty));
                } else {
                    visible.push((&f.slots[acc], &parts[1].ty));
                }
            }
            _ => (),
        }
        parent = Some(expr);
        expr = next;
    }
    Ok(Slot {
        expr,
        visible,
        parent,
        access: resources,
        effects: f.sig.effects,
    })
}

pub fn snippet<'a>(p: &'a Program, e: &Expr, symbol: &str) -> &'a str {
    let span = e.site.canonical;
    &p.canonical_of(symbol)[span.start..span.end]
}

impl Slot<'_> {
    pub fn describe(&self, p: &Program, symbol: &str, as_json: bool) -> Outcome<String> {
        let e = self.expr;
        let mode = e.mode();
        let before = snippet(p, e, symbol);
        let enclosing = self.parent.map(|parent| snippet(p, parent, symbol));
        let names = self
            .visible
            .iter()
            .map(|(n, t)| {
                if as_json {
                    format!("{}:{}", json(n), json(&t.to_string()))
                } else {
                    format!("{n}:{t}")
                }
            })
            .collect::<Vec<_>>()
            .join(",");
        let access = self
            .access
            .iter()
            .map(|(n, (a, t))| {
                if as_json {
                    format!(
                        r#"{}:{{"access":{},"type":{}}}"#,
                        json(n),
                        json(a),
                        json(&t.to_string())
                    )
                } else {
                    format!("{n}:{t} ({a})")
                }
            })
            .collect::<Vec<_>>()
            .join(",");
        let effects = self.effects.json_array();
        let text = if as_json {
            format!(
                r#"{{"ok":true,"symbol":{},{},"before":{},"type":{},"mode":"{mode}","inputs":{{{names}}},"bindings":{{{access}}},"effects":{effects},"parent":{}}}"#,
                json(symbol),
                site_fields(&e.site),
                json(before),
                json(&e.ty.to_string()),
                enclosing.map(json).unwrap_or_else(|| "null".into())
            )
        } else {
            format!(
                "{symbol} {:?}  {mode} {}\n{before}\ninputs [{names}]\nbindings [{access}]\nparent {}\nbase {}",
                e.site.path,
                e.ty,
                enclosing.unwrap_or("(root)"),
                p.source_id
            )
        };
        if text.len() > 4 * 1024 * 1024 {
            return Err(issue("L001", "slot", "slot context exceeds 4 MiB"));
        }
        Ok(text)
    }
}
