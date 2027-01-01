//! Read exactly one typed value. Calls and arbitrary expressions are never
//! evaluated in the argument reader, including inside a collection.
use crate::data::{self, Shape, Types};
use crate::lang::Type;
use crate::report::{Outcome, issue};
use crate::value::{self, Value};
use std::io::{BufRead, Read};

pub const MAX_VALUE: usize = 16 * 1024 * 1024;

struct Cursor<'a>(&'a str);

impl Cursor<'_> {
    fn trim(&mut self) {
        self.0 = self.0.trim_start_matches([' ', '\n', '\r', '\t']);
    }

    fn accept(&mut self, s: &str) -> bool {
        self.trim();
        if let Some(rest) = self.0.strip_prefix(s) {
            self.0 = rest;
            true
        } else {
            false
        }
    }

    fn need(&mut self, text: &str) -> Option<()> {
        self.accept(text).then_some(())
    }

    fn token(&mut self) -> &str {
        self.trim();
        let size = self
            .0
            .find([',', ')', ']', ' ', '\n', '\r', '\t'])
            .unwrap_or(self.0.len());
        let (word, rest) = self.0.split_at(size);
        self.0 = rest;
        word
    }

    fn text(&mut self) -> Option<Value> {
        self.trim();
        let body = self.0.strip_prefix('"')?;
        let mut escaped = false;
        for (i, ch) in body.char_indices() {
            if !escaped && ch == '"' {
                let v = data::text_literal(&self.0[..i + 2])?;
                self.0 = &body[i + 1..];
                return Some(Value::Text(v));
            }
            escaped = !escaped && ch == '\\';
        }
        None
    }

    fn read(&mut self, types: &Types, ty: &Type) -> Option<Value> {
        let v = match ty {
            Type::U32 => Value::Word(value::decimal(self.token())?),
            Type::U8 | Type::I32 => {
                let wrapped = self.accept(if *ty == Type::U8 { "u8" } else { "i32" });
                if wrapped {
                    self.need("(")?;
                }
                let result = if *ty == Type::U8 {
                    Value::Byte(value::decimal(self.token())?.try_into().ok()?)
                } else {
                    Value::Signed(data::signed(self.token())?)
                };
                if wrapped {
                    self.need(")")?;
                }
                result
            }
            Type::Bool => Value::Bool(match self.token() {
                "true" => true,
                "false" => false,
                _ => return None,
            }),
            Type::Unit => {
                self.need("unit")?;
                Value::Unit
            }
            Type::F32 => Value::Float(data::float(self.token())?),
            Type::Text => return self.text(),
            Type::Array(n) => {
                self.need("[")?;
                let mut bytes = Vec::new();
                for i in 0..*n {
                    if i != 0 {
                        self.need(",")?;
                    }
                    bytes.push(value::decimal(self.token())?.try_into().ok()?);
                }
                self.need("]")?;
                Value::Array(bytes.into())
            }
            Type::Option(t) => {
                if self.accept("none") {
                    return Some(Value::None);
                }
                self.need("some")?;
                self.need("(")?;
                let v = self.read(types, t)?;
                self.need(")")?;
                Value::Some(v.into())
            }
            Type::Result(a, b) => {
                let v = if self.accept("ok") {
                    self.need("(")?;
                    Value::Ok(self.read(types, a)?.into())
                } else {
                    self.need("err")?;
                    self.need("(")?;
                    Value::Err(self.read(types, b)?.into())
                };
                self.need(")")?;
                v
            }
            Type::List(t, n) => {
                self.need("list")?;
                self.need("(")?;
                let mut items = Vec::new();
                for i in 0..*n {
                    if i != 0 {
                        self.need(",")?;
                    }
                    items.push(self.read(types, t)?);
                }
                self.need(")")?;
                Value::Group("list".into(), items.into())
            }
            Type::IoError => {
                self.need("io_error")?;
                self.need("(")?;
                let key = self.token();
                let index = data::IO_ERRORS.iter().position(|&label| label == key)?;
                self.need(")")?;
                Value::Variant("io_error".into(), data::IO_ERRORS[index].into(), index)
            }
            Type::IoFailure => {
                self.need("io_failure")?;
                self.need("(")?;
                let primary = self.read(types, &Type::IoError)?;
                self.need(",")?;
                let secondary = self.read(types, &Type::Option(Type::IoError.into()))?;
                self.need(",")?;
                let omitted = self.read(types, &Type::U32)?;
                self.need(")")?;
                Value::Group(
                    "io_failure".into(),
                    vec![primary, secondary, omitted].into(),
                )
            }
            Type::ByteBuf | Type::File => return None,
            Type::Named(name) => {
                let def = &types.definitions[types.find(name)?];
                self.need(crate::lang::spelling(name))?;
                self.need("(")?;
                let value = match &def.shape {
                    Shape::Enum(variants) => {
                        let key = self.token();
                        let index = variants.iter().position(|label| label.text == key)?;
                        Value::Variant(name.clone(), key.into(), index)
                    }
                    Shape::Struct(fields) => {
                        let mut items = Vec::new();
                        for (i, (_, field)) in fields.iter().enumerate() {
                            if i != 0 {
                                self.need(",")?;
                            }
                            items.push(self.read(types, field)?);
                        }
                        Value::Group(name.clone(), items.into())
                    }
                };
                self.need(")")?;
                value
            }
        };
        Some(v)
    }
}

pub fn decode(types: &Types, ty: &Type, text: &str, name: &str) -> Outcome<Value> {
    let mut cursor = Cursor(text);
    if text.len() <= MAX_VALUE
        && let Some(value) = cursor.read(types, ty)
    {
        cursor.trim();
        if cursor.0.is_empty() {
            return Ok(value);
        }
    }
    Err(issue(
        "input",
        "arguments",
        format!("expected {ty} for '{name}'"),
    ))
}

pub fn stream(types: &Types, sig: &crate::lang::Signature) -> Outcome<Vec<Value>> {
    let mut input = std::io::stdin().lock();
    let invalid = || {
        issue(
            "input",
            "arguments",
            "expected one UTF-8 line per argument, each at most 16 MiB",
        )
    };
    let io = |e: std::io::Error| issue("H001", "io", e.to_string());
    let mut result = Vec::new();
    let mut bytes = Vec::new();
    for (name, ty) in &sig.params {
        bytes.clear();
        if input
            .by_ref()
            .take((MAX_VALUE + 2) as u64)
            .read_until(b'\n', &mut bytes)
            .map_err(io)?
            == 0
        {
            return Err(invalid());
        }
        if bytes.last() == Some(&b'\n') {
            bytes.pop();
            if bytes.last() == Some(&b'\r') {
                bytes.pop();
            }
        }
        if bytes.len() > MAX_VALUE || bytes.contains(&0) {
            return Err(invalid());
        }
        let value = std::str::from_utf8(&bytes).map_err(|_| invalid())?;
        result.push(decode(types, ty, value, &name.text)?);
    }
    if !input.fill_buf().map_err(io)?.is_empty() {
        return Err(invalid());
    }
    Ok(result)
}
