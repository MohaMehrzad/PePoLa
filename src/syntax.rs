use crate::data::{Definition, Header, MAX_ITEMS, Shape};
use crate::lang::{Ident, MAX_BYTES, MAX_DEPTH, MAX_NAME, MAX_PARAMS, Signature, Site, Span, Type};
use crate::report::{Failure, Outcome, issue};
use std::rc::Rc;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Raw {
    pub head: String,
    pub args: Option<Vec<Raw>>,
    pub site: Site,
}

fn unsigned(text: &str) -> bool {
    !text.is_empty() && text.bytes().all(|b| b.is_ascii_digit())
}

impl Raw {
    pub fn is_decimal(&self) -> bool {
        self.args.is_none() && unsigned(&self.head)
    }

    pub fn is_label(&self) -> bool {
        self.args.is_none() && self.head.as_bytes()[0].is_ascii_lowercase()
    }

    pub fn literal(&self) -> bool {
        !self.is_label() && self.args.is_none()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Parsed {
    pub header: Option<Header>,
    pub canonical: String,
    // Completed bodies are immutable and shared with the session's file cache.
    pub declarations: Vec<(Signature, Rc<Raw>)>,
}

#[derive(Clone, Copy)]
struct Token<'a> {
    text: &'a str,
    span: Span,
}

fn syntax(span: Span, what: impl Into<String>) -> Failure {
    issue("P001", "syntax", what).at(span)
}
fn limit(span: Span, what: &str) -> Failure {
    issue("L001", "syntax", what).at(span)
}

fn lex(src: &[u8], extended: bool) -> Outcome<Vec<Token<'_>>> {
    if src.len() > MAX_BYTES {
        return Err(limit(
            Span {
                start: MAX_BYTES,
                end: MAX_BYTES + 1,
            },
            "source exceeds 65535 bytes",
        ));
    }
    let mut tokens = Vec::new();
    let mut i = 0;
    let mut depth = 0usize;
    while let Some(&c) = src.get(i) {
        let start = i;
        i += 1;
        let first = Span { start, end: i };
        match c {
            b' ' | b'\r' | b'\n' | b'\t' => continue,
            b'a'..=b'z' => {
                while src
                    .get(i)
                    .is_some_and(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'_')
                {
                    i += 1;
                }
                if i - start > MAX_NAME {
                    return Err(limit(Span { start, end: i }, "name exceeds 64 bytes"));
                }
            }
            b'"' if extended => loop {
                let Some(&byte) = src.get(i) else {
                    return Err(syntax(first, "unterminated string literal"));
                };
                i += 1;
                if byte == b'"' {
                    break;
                }
                if byte == b'\\' {
                    if !matches!(src.get(i), Some(b'"' | b'\\' | b'n' | b'r' | b't')) {
                        return Err(syntax(
                            Span {
                                start: i - 1,
                                end: i,
                            },
                            "unknown string escape",
                        ));
                    }
                    i += 1;
                } else if byte < 32 {
                    return Err(syntax(
                        Span {
                            start: i - 1,
                            end: i,
                        },
                        "escape control characters in strings",
                    ));
                }
            },
            b'0'..=b'9' | b'-'
                if c != b'-' || extended && src.get(i).is_some_and(u8::is_ascii_digit) =>
            {
                let first_digit = if c == b'-' { i } else { start };
                while src.get(i).is_some_and(u8::is_ascii_digit) {
                    i += 1;
                }
                if src[first_digit] == b'0' && i > first_digit + 1 {
                    return Err(syntax(
                        Span { start, end: i },
                        "a decimal cannot have leading zeroes",
                    ));
                }
                if extended && src.get(i) == Some(&b'.') {
                    i += 1;
                    while src.get(i).is_some_and(u8::is_ascii_digit) {
                        i += 1;
                    }
                    if src.get(i) == Some(&b'e') {
                        i += 1;
                        if src.get(i) == Some(&b'-') {
                            i += 1;
                        }
                        while src.get(i).is_some_and(u8::is_ascii_digit) {
                            i += 1;
                        }
                    }
                    let spelling = std::str::from_utf8(&src[start..i]).expect("decimal is ASCII");
                    if spelling.len() > 64 {
                        return Err(syntax(
                            Span { start, end: i },
                            "f32 literal exceeds 64 bytes",
                        ));
                    }
                    if crate::data::float(spelling).is_none() {
                        return Err(syntax(
                            Span { start, end: i },
                            "expected a finite decimal f32, such as 1.0",
                        ));
                    }
                }
                if src
                    .get(i)
                    .is_some_and(|b| b.is_ascii_alphabetic() || *b == b'_')
                {
                    return Err(syntax(
                        Span { start, end: i + 1 },
                        "separate the decimal and the next word",
                    ));
                }
            }
            b'-' if src.get(i) == Some(&b'>') => i += 1,
            b'(' | b'{' => {
                depth += 1;
                if depth > MAX_DEPTH {
                    return Err(limit(first, "more than 64 open delimiters"));
                }
            }
            b')' | b'}' => {
                depth = depth
                    .checked_sub(1)
                    .ok_or_else(|| syntax(first, "unmatched closing delimiter"))?
            }
            b'=' | b':' | b'!' | b',' => (),
            _ => {
                return Err(syntax(
                    first,
                    format!("unexpected byte 0x{c:02x}. Use lowercase ASCII tokens"),
                ));
            }
        }
        let text = std::str::from_utf8(&src[start..i])
            .map_err(|_| syntax(Span { start, end: i }, "expected valid UTF-8"))?;
        tokens.push(Token {
            text,
            span: Span { start, end: i },
        });
    }
    tokens.push(Token {
        text: "",
        span: Span { start: i, end: i },
    });
    Ok(tokens)
}

struct Parser<'a> {
    extended: bool,
    tokens: Vec<Token<'a>>,
    pos: usize,
    canonical: String,
}

impl<'a> Parser<'a> {
    fn peek(&self) -> Token<'a> {
        self.tokens[self.pos]
    }

    fn take(&mut self) -> Token<'a> {
        let token = self.peek();
        debug_assert!(!token.text.is_empty());
        self.pos += 1;
        self.canonical.push_str(token.text);
        token
    }

    fn accept(&mut self, text: &str) -> bool {
        if self.peek().text == text {
            self.take();
            true
        } else {
            false
        }
    }

    fn need(&mut self, text: &str) -> Outcome<()> {
        if self.accept(text) {
            Ok(())
        } else {
            Err(syntax(self.peek().span, format!("expected '{text}'")))
        }
    }

    fn ident(&mut self) -> Outcome<Ident> {
        let token = self.peek();
        if !token
            .text
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_lowercase)
        {
            return Err(syntax(token.span, "expected a name"));
        }
        self.take();
        Ok(Ident {
            text: token.text.to_owned(),
            span: token.span,
        })
    }

    fn ty(&mut self, depth: usize) -> Outcome<Type> {
        let token = self.peek();
        if depth > MAX_DEPTH {
            return Err(limit(token.span, "type exceeds depth 64"));
        }
        let result = match token.text {
            "i32" if self.extended => Type::I32,
            "f32" if self.extended => Type::F32,
            "text" if self.extended => Type::Text,
            "byte_buf" if self.extended => Type::ByteBuf,
            "file" if self.extended => Type::File,
            "io_error" if self.extended => Type::IoError,
            "io_failure" if self.extended => Type::IoFailure,
            "list" if self.extended => {
                self.take();
                self.need("(")?;
                let elem = self.ty(depth + 1)?;
                self.need(",")?;
                let count = self.peek();
                if !unsigned(count.text) {
                    return Err(syntax(count.span, "expected a fixed list length"));
                }
                let n = count
                    .text
                    .parse::<u16>()
                    .ok()
                    .filter(|n| (1..=MAX_ITEMS).contains(&usize::from(*n)))
                    .ok_or_else(|| limit(count.span, "list capacity must be in 1..256"))?;
                self.take();
                self.need(")")?;
                return Ok(Type::List(elem.into(), n));
            }
            "u8" => Type::U8,
            "u32" => Type::U32,
            "unit" => Type::Unit,
            "bool" => Type::Bool,
            "option" | "result" => {
                self.take();
                self.need("(")?;
                let first = self.ty(depth + 1)?.into();
                let result = if token.text == "option" {
                    Type::Option(first)
                } else {
                    self.need(",")?;
                    Type::Result(first, self.ty(depth + 1)?.into())
                };
                self.need(")")?;
                return Ok(result);
            }
            "array" => {
                if depth == MAX_DEPTH {
                    return Err(limit(token.span, "array element exceeds type depth 64"));
                }
                self.take();
                self.need("(")?;
                self.need("u8")?;
                self.need(",")?;
                let n = self.peek();
                if !unsigned(n.text) {
                    return Err(syntax(n.span, "expected a fixed array length"));
                }
                let size = n
                    .text
                    .parse()
                    .map_err(|_| limit(n.span, "array length exceeds 65535"))?;
                self.take();
                self.need(")")?;
                return Ok(Type::Array(size));
            }
            name if self.extended
                && name.as_bytes().first().is_some_and(u8::is_ascii_lowercase) =>
            {
                Type::Named(name.into())
            }
            _ => {
                return Err(syntax(
                    token.span,
                    "expected u8, u32, bool, unit, array, option or result",
                ));
            }
        };
        self.take();
        Ok(result)
    }

    fn expression(&mut self, path: &mut Vec<u16>) -> Outcome<Raw> {
        let token = self.peek();
        let literal = token
            .text
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_digit)
            || self.extended
                && (token.text.starts_with('"')
                    || token.text.starts_with('-')
                        && token.text.as_bytes().get(1).is_some_and(u8::is_ascii_digit));
        if !literal
            && !token
                .text
                .as_bytes()
                .first()
                .is_some_and(u8::is_ascii_lowercase)
        {
            return Err(syntax(token.span, "expected an expression"));
        }
        let canon_start = self.canonical.len();
        self.take();
        let args = if !literal && self.accept("(") {
            let mut args = Vec::new();
            if !self.accept(")") {
                loop {
                    // Each argument consumes at least one byte in a bounded module.
                    path.push(args.len() as u16);
                    args.push(self.expression(path)?);
                    path.pop();
                    if self.accept(")") {
                        break;
                    }
                    self.need(",")?;
                }
            }
            Some(args)
        } else {
            None
        };
        Ok(Raw {
            head: token.text.to_owned(),
            args,
            site: Site {
                source: Span {
                    start: token.span.start,
                    end: self.tokens[self.pos - 1].span.end,
                },
                canonical: Span {
                    start: canon_start,
                    end: self.canonical.len(),
                },
                path: path.clone(),
            },
        })
    }

    fn named_line(&mut self, keyword: &str) -> Outcome<Ident> {
        self.need(keyword)?;
        self.canonical.push(' ');
        let id = self.ident()?;
        if matches!(
            id.text.as_str(),
            "fn" | "module" | "use" | "enum" | "struct"
        ) {
            return Err(syntax(
                id.span,
                "expected a module name, found a declaration keyword",
            ));
        }
        self.canonical.push('\n');
        Ok(id)
    }

    fn header(&mut self) -> Outcome<Header> {
        let name = self.named_line("module")?;
        let mut imports = Vec::new();
        while self.peek().text == "use" {
            imports.push(self.named_line("use")?);
        }
        let mut types = Vec::new();
        while matches!(self.peek().text, "struct" | "enum") {
            let record = self.take().text == "struct";
            self.canonical.push(' ');
            let name = self.ident()?;
            self.need("(")?;
            let mut fields = Vec::new();
            let mut tags = Vec::new();
            loop {
                if fields.len() + tags.len() >= MAX_PARAMS {
                    return Err(limit(self.peek().span, "more than 64 fields or variants"));
                }
                let label = self.ident()?;
                if record {
                    self.need(":")?;
                    fields.push((label, self.ty(1)?));
                } else {
                    tags.push(label);
                }
                if self.accept(")") {
                    break;
                }
                self.need(",")?;
            }
            self.canonical.push('\n');
            let shape = if record {
                Shape::Struct(fields)
            } else {
                Shape::Enum(tags)
            };
            types.push(Definition { name, shape });
        }
        Ok(Header {
            name,
            imports,
            types,
        })
    }

    fn declaration(&mut self) -> Outcome<(Signature, Rc<Raw>)> {
        self.need("fn")?;
        self.canonical.push(' ');
        let name = self.ident()?;
        self.need("(")?;
        let mut params = Vec::new();
        if !self.accept(")") {
            loop {
                if params.len() >= MAX_PARAMS {
                    return Err(limit(self.peek().span, "more than 64 parameters"));
                }
                let parameter = self.ident()?;
                self.need(":")?;
                params.push((parameter, self.ty(1)?));
                if self.accept(")") {
                    break;
                }
                self.need(",")?;
            }
        }
        self.need("->")?;
        let result = self.ty(1)?;
        self.need("!")?;
        let before_effects = self.canonical.len();
        self.need("{")?;
        let mut effects = crate::lang::Effects::default();
        if !self.accept("}") {
            if !self.extended {
                return Err(syntax(self.peek().span, "expected '}'"));
            }
            loop {
                let eff = self.ident()?;
                let slot = match eff.text.as_str() {
                    "alloc" => &mut effects.alloc,
                    "cancel" => &mut effects.cancel,
                    "io" => &mut effects.io,
                    other => {
                        return Err(syntax(
                            eff.span,
                            format!("unknown effect '{other}'. Expected alloc, cancel or io"),
                        ));
                    }
                };
                if *slot {
                    return Err(syntax(eff.span, format!("duplicate effect '{}'", eff.text)));
                }
                *slot = true;
                if self.accept("}") {
                    break;
                }
                self.need(",")?;
            }
        }
        self.canonical.truncate(before_effects);
        self.canonical.push('{');
        self.canonical.push_str(&effects.to_string());
        self.canonical.push('}');
        self.need("=")?;
        let body = self.expression(&mut Vec::new())?;
        self.canonical.push('\n');
        if self.canonical.len() > MAX_BYTES {
            return Err(limit(name.span, "canonical module exceeds 65535 bytes"));
        }
        Ok((
            Signature {
                name,
                params,
                result,
                effects,
            },
            body.into(),
        ))
    }
}

pub fn named(src: &[u8]) -> bool {
    let start = src
        .iter()
        .position(|b| !matches!(b, b' ' | b'\t' | b'\r' | b'\n'))
        .unwrap_or(src.len());
    src[start..].strip_prefix(b"module").is_some_and(|rest| {
        rest.first()
            .is_none_or(|b| !b.is_ascii_lowercase() && !b.is_ascii_digit() && *b != b'_')
    })
}

pub fn parse(src: &[u8]) -> Outcome<Parsed> {
    let extended = named(src);
    let mut p = Parser {
        extended,
        tokens: lex(src, extended)?,
        pos: 0,
        canonical: String::new(),
    };
    let header = if extended { Some(p.header()?) } else { None };
    let mut declarations = Vec::new();
    if !extended {
        declarations.push(p.declaration()?);
    }
    while !p.peek().text.is_empty() {
        declarations.push(p.declaration()?);
    }
    if p.canonical.len() > MAX_BYTES {
        return Err(limit(p.peek().span, "canonical module exceeds 65535 bytes"));
    }
    Ok(Parsed {
        header,
        canonical: p.canonical,
        declarations,
    })
}

// Parse the candidate alone so it cannot close a surrounding call or append
// a declaration. The enclosing module is still checked after substitution.
pub fn single_expression(source: &[u8]) -> Outcome<String> {
    expression_in(source, false)
}

pub fn expression_in(source: &[u8], extended: bool) -> Outcome<String> {
    let mut p = Parser {
        extended,
        tokens: lex(source, extended)?,
        pos: 0,
        canonical: String::new(),
    };
    p.expression(&mut Vec::new())?;
    if !p.peek().text.is_empty() {
        return Err(syntax(
            p.peek().span,
            "expected one expression without trailing input",
        ));
    }
    Ok(p.canonical)
}
