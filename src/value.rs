use crate::lang::Type;
use crate::report::{Outcome, issue};
use std::{fmt, rc::Rc};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Value {
    Signed(i32),
    Float(u32),
    Text(Rc<str>),
    ByteBuf(u64),
    File(u64),
    Group(Rc<str>, Rc<[Value]>),
    Variant(Rc<str>, Rc<str>, usize),
    Word(u32),
    Byte(u8),
    Bool(bool),
    Unit,
    Array(Rc<[u8]>),
    None,
    Some(Rc<Value>),
    Ok(Rc<Value>),
    Err(Rc<Value>),
}

impl Value {
    pub fn number(&self) -> u32 {
        match self {
            Self::Word(n) => *n,
            Self::Byte(n) => u32::from(*n),
            _ => unreachable!("checked numeric expression"),
        }
    }
}

impl fmt::Display for Value {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Signed(n) => write!(f, "i32({n})"),
            Self::Float(bits) => f.write_str(&crate::data::print_float(*bits)),
            Self::Text(s) => f.write_str(&crate::report::json(s)),
            Self::ByteBuf(id) => write!(f, "byte_buf({id})"),
            Self::File(id) => write!(f, "file({id})"),
            Self::Variant(name, variant, _) => {
                write!(f, "{}({variant})", crate::lang::spelling(name))
            }
            Self::Group(name, values) => {
                write!(f, "{}(", crate::lang::spelling(name))?;
                for (i, item) in values.iter().enumerate() {
                    if i > 0 {
                        f.write_str(",")?;
                    }
                    item.fmt(f)?;
                }
                f.write_str(")")
            }
            Self::Word(n) => write!(f, "{n}"),
            Self::Byte(n) => write!(f, "u8({n})"),
            Self::Bool(v) => write!(f, "{v}"),
            Self::Unit => f.write_str("unit"),
            Self::None => f.write_str("none"),
            Self::Some(v) => write!(f, "some({v})"),
            Self::Ok(v) => write!(f, "ok({v})"),
            Self::Err(e) => write!(f, "err({e})"),
            Self::Array(bytes) => {
                f.write_str("[")?;
                for (i, b) in bytes.iter().enumerate() {
                    if i > 0 {
                        f.write_str(",")?;
                    }
                    write!(f, "{b}")?;
                }
                f.write_str("]")
            }
        }
    }
}

pub fn decimal(s: &str) -> Option<u32> {
    if s.is_empty() || s.len() > 1 && s.starts_with('0') || !s.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    s.parse().ok()
}

fn trim(s: &str) -> &str {
    s.trim_matches([' ', '\t', '\r', '\n'])
}

fn argument(ty: &Type, s: &str) -> Option<Value> {
    let text = trim(s);
    let payload = |tag: &str| {
        trim(text.strip_prefix(tag)?)
            .strip_prefix('(')?
            .strip_suffix(')')
            .map(trim)
    };
    Some(match ty {
        Type::U8 => Value::Byte(
            decimal(trim(payload("u8").unwrap_or(text)))?
                .try_into()
                .ok()?,
        ),
        Type::U32 => Value::Word(decimal(text)?),
        Type::I32 => Value::Signed(crate::data::signed(payload("i32").unwrap_or(text))?),
        Type::F32 => Value::Float(crate::data::float(text)?),
        Type::Text => Value::Text(crate::data::text_literal(text)?),
        Type::Bool => Value::Bool(match text {
            "true" => true,
            "false" => false,
            _ => return None,
        }),
        Type::Unit if text == "unit" => Value::Unit,
        Type::Array(n) => {
            let body = trim(text.strip_prefix('[')?.strip_suffix(']')?);
            let mut result = Vec::with_capacity(*n as usize);
            if !body.is_empty() {
                for part in body.split(',') {
                    if result.len() >= *n as usize {
                        return None;
                    }
                    result.push(decimal(trim(part))?.try_into().ok()?);
                }
            }
            if result.len() != *n as usize {
                return None;
            }
            Value::Array(result.into())
        }
        Type::Option(_) if text == "none" => Value::None,
        Type::Option(t) => Value::Some(argument(t, payload("some")?)?.into()),
        Type::Result(good, bad) => {
            if let Some(p) = payload("ok") {
                Value::Ok(argument(good, p)?.into())
            } else {
                Value::Err(argument(bad, payload("err")?)?.into())
            }
        }
        _ => return None,
    })
}

pub fn decode(ty: &Type, s: &str, name: &str) -> Outcome<Value> {
    argument(ty, s)
        .ok_or_else(|| issue("input", "arguments", format!("expected {ty} for '{name}'")))
}
