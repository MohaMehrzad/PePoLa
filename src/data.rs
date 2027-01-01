//! Values available in a named PePoLa module. Anonymous K files keep their
//! original vocabulary, including user functions named "set", "list", etc.
use crate::lang::{Ident, Type};
use crate::report::{Outcome, issue};
use std::rc::Rc;

pub const MAX_TEXT: usize = 255;
pub const MAX_ITEMS: usize = 256;
pub const MAX_WORDS: usize = 4096;
pub const MAX_TYPE_DEPTH: usize = 32;
pub const MAX_BUF_BYTES: usize = 1_048_576;
pub const DEFAULT_MAX_BYTES: usize = 1_048_576;
// A call-only fallback, never a reserved source name.
pub const HYPOT3: &str = "$hypot3";

pub const IO_ERRORS: &[&str] = &[
    "open_denied",
    "open_failed",
    "read_failed",
    "close_failed",
    "close_uncertain",
    "cancelled",
    "alloc_failed",
    "quota_exceeded",
];

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Shape {
    Struct(Vec<(Ident, Type)>),
    Enum(Vec<Ident>),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Definition {
    pub name: Ident,
    pub shape: Shape,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Header {
    pub name: Ident,
    pub imports: Vec<Ident>,
    pub types: Vec<Definition>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Data {
    Signed(i32),
    Float(u32),
    Text(usize),
    Struct(usize),
    Variant(usize, usize),
    Field(usize),
    Match,
    List,
    Updated,
    Concat,
    Chars,
    Sqrt,
    Hypot3,
    AsFloat,
    Var(usize),
    Set(usize),
    Seq,
    Own(usize),
    Move(usize, usize, bool),
    Take(usize),
    Loan(usize, usize, bool),
    Write(usize),
    Freeze(usize),
    BufNew,
    BufLen(usize),
    BufCap(usize),
    BufAt(usize),
    BufPush(usize),
    BufSet(usize),
    UsingFile(usize, bool),
    FileRead(usize, usize),
    Cancelled,
    IoErrVariant(usize),
    IoFailureVal,
}

pub fn is_builtin(name: &str) -> bool {
    arity(name).is_some()
        || matches!(
            name,
            "module"
                | "use"
                | "struct"
                | "enum"
                | "f32"
                | "text"
                | "byte_buf"
                | "file"
                | "io_error"
                | "io_failure"
                | "list"
                | "seq"
                | "match"
        )
}

pub fn arity(name: &str) -> Option<usize> {
    Some(match name {
        "cancelled" => 0,
        "i32" | "chars" | "sqrt" | "to_f32" | "freeze" | "move_out" | "buf_new" | "buf_len"
        | "buf_cap" | "io_error" => 1,
        "field" | "concat" | "set" | "buf_at" | "buf_push" => 2,
        HYPOT3 | "updated" | "var" | "own" | "move" | "borrow" | "edit" | "write" | "buf_set"
        | "using_file" | "file_read" | "io_failure" => 3,
        _ => return None,
    })
}

pub fn text_literal(token: &str) -> Option<Rc<str>> {
    let mut result = String::new();
    let mut chars = token.strip_prefix('"')?.strip_suffix('"')?.chars();
    while let Some(ch) = chars.next() {
        result.push(match ch {
            '\\' => match chars.next()? {
                '\\' => '\\',
                '"' => '"',
                'n' => '\n',
                'r' => '\r',
                't' => '\t',
                _ => return None,
            },
            '\0'..='\x1f' | '"' => return None,
            _ => ch,
        });
        if result.len() > MAX_TEXT {
            return None;
        }
    }
    Some(result.into())
}

pub fn signed(s: &str) -> Option<i32> {
    let n = s.parse::<i32>().ok()?;
    (n.to_string() == s).then_some(n)
}

pub fn float(s: &str) -> Option<u32> {
    let raw = s.strip_prefix('-').unwrap_or(s);
    let (mantissa, exp) = raw
        .split_once('e')
        .map_or((raw, None), |(m, e)| (m, Some(e)));
    let digits = |x: &str| !x.is_empty() && x.bytes().all(|b| b.is_ascii_digit());
    let number = |x: &str| digits(x) && (x.len() == 1 || !x.starts_with('0'));
    let (whole, fraction) = mantissa.split_once('.')?;
    if s.len() > 64
        || !number(whole)
        || !digits(fraction)
        || exp.is_some_and(|e| !number(e.strip_prefix('-').unwrap_or(e)))
    {
        return None;
    }
    finite(s.parse().ok()?).ok()
}

// One zero representation makes equality and printing agree across backends.
pub fn finite(n: f32) -> Result<u32, &'static str> {
    if !n.is_finite() {
        return Err("trap.nonfinite");
    }
    Ok(if n == 0.0 { 0 } else { n.to_bits() })
}

pub fn print_float(bits: u32) -> String {
    let n = f32::from_bits(bits);
    if n.fract() == 0.0 && n.abs() <= 16_777_216.0 {
        return format!("{n:.1}");
    }
    let scientific = format!("{n:.8e}");
    let (mantissa, exponent) = scientific.split_once('e').unwrap();
    let mut result = mantissa.trim_end_matches('0').to_owned();
    if result.ends_with('.') {
        result.push('0');
    }
    if exponent != "0" {
        result.push('e');
        result.push_str(exponent);
    }
    result
}

#[derive(Clone, Debug, Default)]
pub struct Types {
    pub definitions: Vec<Definition>,
    pub layouts: Vec<(usize, usize)>,
    names: std::collections::HashMap<String, usize>,
}

impl Types {
    pub fn find(&self, name: &str) -> Option<usize> {
        self.names.get(name).copied()
    }

    pub fn is_owned(&self, ty: &Type) -> bool {
        match ty {
            Type::ByteBuf => true,
            Type::Option(t) | Type::List(t, _) => self.is_owned(t),
            Type::Result(a, b) => self.is_owned(a) || self.is_owned(b),
            Type::Named(name) => self.find(name).is_some_and(|id| {
                matches!(
                    &self.definitions[id].shape,
                    Shape::Struct(fields) if fields.iter().any(|(_, t)| self.is_owned(t))
                )
            }),
            _ => false,
        }
    }

    pub fn contains_scoped(&self, ty: &Type) -> bool {
        match ty {
            Type::File => true,
            Type::Option(t) | Type::List(t, _) => self.contains_scoped(t),
            Type::Result(a, b) => self.contains_scoped(a) || self.contains_scoped(b),
            Type::Named(name) => self.find(name).is_some_and(|id| {
                matches!(
                    &self.definitions[id].shape,
                    Shape::Struct(fields) if fields.iter().any(|(_, t)| self.contains_scoped(t))
                )
            }),
            _ => false,
        }
    }

    pub fn uses_resources(&self, ty: &Type) -> bool {
        match ty {
            Type::ByteBuf | Type::File | Type::IoError | Type::IoFailure => true,
            Type::Option(t) | Type::List(t, _) => self.uses_resources(t),
            Type::Result(a, b) => self.uses_resources(a) || self.uses_resources(b),
            Type::Named(name) => self.find(name).is_some_and(|id| {
                matches!(
                    &self.definitions[id].shape,
                    Shape::Struct(fields) if fields.iter().any(|(_, t)| self.uses_resources(t))
                )
            }),
            _ => false,
        }
    }

    // Both the number of cells and the nesting depth of by-value layouts are bounded.
    pub fn layout(&self, ty: &Type) -> Outcome<(usize, usize)> {
        let (words, depth) = match ty {
            Type::Named(name) => {
                let id = self
                    .find(name)
                    .ok_or_else(|| issue("T001", "types", format!("unknown type '{name}'")))?;
                *self.layouts.get(id).ok_or_else(|| {
                    issue(
                        "T001",
                        "types",
                        format!("type '{name}' must be defined before use in a field"),
                    )
                })?
            }
            Type::List(t, n) => {
                if self.contains_scoped(t) {
                    return Err(issue(
                        "R001",
                        "ownership",
                        "scoped file handles cannot be stored in a list",
                    ));
                }
                if self.is_owned(t) {
                    return Err(issue(
                        "R001",
                        "ownership",
                        "fixed lists hold copyable values; owned buffers cannot be stored in a list",
                    ));
                }
                let (width, depth) = self.layout(t)?;
                (width * usize::from(*n), depth + 1)
            }
            Type::Option(t) => {
                if self.contains_scoped(t) {
                    return Err(issue(
                        "R001",
                        "ownership",
                        "scoped file handles cannot be stored in an option",
                    ));
                }
                let (width, depth) = self.layout(t)?;
                (width + 1, depth + 1)
            }
            Type::Result(good, bad) => {
                if self.contains_scoped(good) || self.contains_scoped(bad) {
                    return Err(issue(
                        "R001",
                        "ownership",
                        "scoped file handles cannot be stored in a result",
                    ));
                }
                let (w1, d1) = self.layout(good)?;
                let (w2, d2) = self.layout(bad)?;
                (1 + w1.max(w2), 1 + d1.max(d2))
            }
            Type::Array(n) => (usize::from(*n).max(1), 2),
            Type::Text => (1 + MAX_TEXT, 1),
            Type::IoFailure => (4, 3),
            Type::ByteBuf | Type::File | Type::IoError => (1, 1),
            _ => (1, 1),
        };
        Self::limit(words, depth)
    }

    fn limit(words: usize, depth: usize) -> Outcome<(usize, usize)> {
        if words > MAX_WORDS || depth > MAX_TYPE_DEPTH {
            return Err(issue(
                "L001",
                "types",
                "module values support up to 4096 words and 32 levels",
            ));
        }
        Ok((words, depth))
    }

    pub fn declare(&mut self, name: &str) {
        let index = self.names.len();
        let previous = self.names.insert(name.to_owned(), index);
        debug_assert!(previous.is_none());
    }

    pub fn define(&mut self, d: &Definition) -> Outcome<()> {
        debug_assert_eq!(self.find(&d.name.text), Some(self.definitions.len()));
        let mut names = std::collections::HashSet::new();
        let mut unique = |id: &Ident| {
            if !names.insert(id.text.clone()) {
                Err(issue("N001", "names", format!("duplicate label '{}'", id.text)).at(id.span))
            } else {
                Ok(())
            }
        };
        let mut depth = 1;
        let mut width = 0;
        match &d.shape {
            Shape::Struct(fields) => {
                for (field, ty) in fields {
                    unique(field)?;
                    if self.contains_scoped(ty) {
                        return Err(issue(
                            "R001",
                            "ownership",
                            "scoped file handles cannot be stored in a struct",
                        )
                        .at(field.span));
                    }
                    let (w, h) = self.layout(ty).map_err(|e| e.at(field.span))?;
                    width += w;
                    depth = depth.max(1 + h);
                }
            }
            Shape::Enum(tags) => {
                width = 1;
                for tag in tags {
                    unique(tag)?;
                }
            }
        }
        self.layouts
            .push(Self::limit(width, depth).map_err(|e| e.at(d.name.span))?);
        self.definitions.push(d.clone());
        Ok(())
    }
}
