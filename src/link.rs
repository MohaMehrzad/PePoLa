//! Resolve exported names in their declaring unit. A shared spelling needs a
//! stable internal key, while the parsed source, slots and labels stay verbatim.
use super::{Loader, Package};
use crate::data::{self, Shape};
use crate::lang::{Ident, Type};
use crate::report::{Outcome, issue};
use crate::syntax::Parsed;
use std::collections::HashMap;
use std::rc::Rc;

#[derive(Clone, Debug)]
pub(super) struct Binding {
    unit: usize,
    key: String,
}

fn declarations(parsed: &Parsed) -> impl Iterator<Item = &Ident> {
    parsed
        .header
        .as_ref()
        .unwrap()
        .types
        .iter()
        .map(|d| &d.name)
        .chain(parsed.declarations.iter().map(|(sig, _)| &sig.name))
}

impl Package {
    pub fn visible_shared(&self, caller: usize, name: &str) -> bool {
        self.shared.get(name).is_some_and(|group| {
            group
                .iter()
                .any(|b| self.visible(self.origins[caller], b.unit))
        })
    }

    pub fn lookup<'a>(&'a self, unit: usize, name: &'a str) -> Outcome<&'a str> {
        let Some(group) = self.shared.get(name) else {
            return Ok(name);
        };
        let mut visible = group.iter().filter(|b| self.visible(unit, b.unit));
        let Some(first) = visible.next() else {
            return Err(issue(
                "N001",
                "imports",
                format!("'{name}' requires a direct import"),
            ));
        };
        if let Some(second) = visible.next() {
            return Err(issue(
                "N001",
                "imports",
                format!(
                    "ambiguous '{name}' imported from '{}' and '{}'. Rename a declaration or remove an import",
                    self.units[first.unit].name, self.units[second.unit].name
                ),
            ));
        }
        Ok(&first.key)
    }

    pub fn call_name<'a>(&'a self, unit: usize, name: &'a str) -> Outcome<&'a str> {
        // Previously legal declarations, including constructors and direct
        // imports, take precedence. Transitive imports cannot capture a call.
        if self.extended()
            && name == "hypot3"
            && !self
                .hypot3_declarations
                .iter()
                .any(|&id| self.visible(unit, id))
        {
            return Ok(data::HYPOT3);
        }
        self.lookup(unit, name)
    }

    // Only for calls that have already passed structural resolution.
    pub fn bound<'a>(&'a self, caller: usize, name: &'a str) -> &'a str {
        self.call_name(self.origins[caller], name)
            .expect("resolved call")
    }

    fn bind_type(&self, unit: usize, ty: &mut Type) -> Outcome<()> {
        match ty {
            Type::Named(name) => {
                let key = self.lookup(unit, name)?;
                if key != name.as_ref() {
                    *name = key.into();
                }
            }
            Type::List(t, _) | Type::Option(t) => self.bind_type(unit, Rc::make_mut(t))?,
            Type::Result(t, e) => {
                self.bind_type(unit, Rc::make_mut(t))?;
                self.bind_type(unit, Rc::make_mut(e))?;
            }
            _ => (),
        }
        Ok(())
    }
}

impl Loader<'_> {
    pub(super) fn link(&mut self) -> Outcome<()> {
        let pkg = &mut self.package;
        let mut owners: HashMap<&str, Vec<usize>> = HashMap::new();
        for (unit, module) in self.parsed.iter().enumerate() {
            for id in declarations(module) {
                let group = owners.entry(&id.text).or_default();
                if group.last() == Some(&unit)
                    || data::is_builtin(&id.text)
                    || crate::resolve::reserved(&id.text)
                {
                    return Err(pkg.diagnostic(
                        unit,
                        issue(
                            "N001",
                            "names",
                            format!("reserved or duplicate declaration '{}'", id.text),
                        )
                        .at(id.span),
                    ));
                }
                group.push(unit);
            }
        }
        // Check conflicts in source order so diagnosis never depends on hash order.
        pkg.hypot3_declarations = owners.get("hypot3").cloned().unwrap_or_default();
        for (unit, module) in self.parsed.iter().enumerate() {
            for id in declarations(module) {
                let group = &owners[id.text.as_str()];
                if group.len() == 1 {
                    continue;
                }
                if let Some(&other) = pkg.units[unit].imports.iter().find(|i| group.contains(i)) {
                    return Err(pkg.diagnostic(unit, issue("N001","names",format!(
                        "'{}' conflicts with a direct import from '{}'. Rename this declaration",
                        id.text, pkg.units[other].name)).at(id.span)));
                }
                let prefix = pkg.units[unit].qualifier();
                pkg.shared
                    .entry(id.text.clone())
                    .or_default()
                    .push(Binding {
                        unit,
                        key: format!("{prefix}::{}", id.text),
                    });
            }
        }
        if !pkg.shared.is_empty() {
            for (unit, module) in self.parsed.iter_mut().enumerate() {
                let annotate =
                    |e: crate::report::Failure, id: &Ident| pkg.diagnostic(unit, e.at(id.span));
                for def in &mut module.header.as_mut().unwrap().types {
                    def.name.text = pkg.lookup(unit, &def.name.text)?.to_owned();
                    if let Shape::Struct(fields) = &mut def.shape {
                        for (label, ty) in fields {
                            pkg.bind_type(unit, ty).map_err(|e| annotate(e, label))?;
                        }
                    }
                }
                for (sig, _) in &mut module.declarations {
                    sig.name.text = pkg.lookup(unit, &sig.name.text)?.to_owned();
                    for (param, ty) in &mut sig.params {
                        pkg.bind_type(unit, ty).map_err(|e| annotate(e, param))?;
                    }
                    pkg.bind_type(unit, &mut sig.result)
                        .map_err(|e| annotate(e, &sig.name))?;
                }
            }
        }
        // Register names before layout so forward references differ from unknown
        // names. Only earlier fields and completed imports have a usable layout.
        for &unit in &self.order {
            for def in &self.parsed[unit].header.as_ref().unwrap().types {
                pkg.types.declare(&def.name.text);
                pkg.type_units.push(unit);
            }
        }
        for &unit in &self.order {
            for def in &self.parsed[unit].header.as_ref().unwrap().types {
                if let Shape::Struct(fields) = &def.shape {
                    for (label, ty) in fields {
                        pkg.check_type(unit, ty)
                            .map_err(|e| pkg.diagnostic(unit, e.at(label.span)))?;
                    }
                }
                pkg.types.define(def).map_err(|e| pkg.diagnostic(unit, e))?;
            }
        }
        Ok(())
    }
}
