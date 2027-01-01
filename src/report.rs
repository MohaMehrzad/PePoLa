use crate::lang::{Site, Span, Type};
use std::fmt::Write;

pub type Failure = Box<Diagnostic>;
pub type Outcome<T> = Result<T, Failure>;

#[derive(Debug)]
pub struct Diagnostic {
    pub code: &'static str,
    pub stage: &'static str,
    pub message: String,
    pub symbol: Option<String>,
    pub source: Option<Span>,
    pub site: Option<Site>,
    pub steps: Option<u32>,
    pub mismatch: Option<(Type, Type)>,
    pub moved_at: Option<Span>,
    pub aborted_identities: Vec<u64>,
    pub cause: Option<Failure>,
    pub edits: Vec<crate::repair::Edit>,
    pub origin: Option<(String, std::rc::Rc<[u8]>)>,
}

pub fn issue(code: &'static str, stage: &'static str, message: impl Into<String>) -> Failure {
    Box::new(Diagnostic {
        code,
        stage,
        message: message.into(),
        symbol: None,
        source: None,
        site: None,
        steps: None,
        mismatch: None,
        moved_at: None,
        aborted_identities: Vec::new(),
        cause: None,
        edits: Vec::new(),
        origin: None,
    })
}

pub fn json(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\0'..='\x1f' => write!(out, "\\u{:04x}", ch as u32).unwrap(),
            _ => out.push(ch),
        }
    }
    out.push('"');
    out
}

pub fn site_fields(s: &Site) -> String {
    format!(
        r#""path":{:?},"span":[{},{}],"source_span":[{},{}]"#,
        s.path, s.canonical.start, s.canonical.end, s.source.start, s.source.end
    )
}

fn location(source: &[u8], span: Span) -> (usize, usize) {
    let (mut line, mut col) = (1, 1);
    let mut cr = false;
    for &c in source.iter().take(span.start) {
        match c {
            b'\n' if cr => (),
            b'\n' | b'\r' => {
                line += 1;
                col = 1;
            }
            _ => col += 1,
        }
        cr = c == b'\r';
    }
    (line, col)
}

impl Diagnostic {
    pub fn in_file(mut self: Box<Self>, name: &str, bytes: std::rc::Rc<[u8]>) -> Failure {
        if self.origin.is_none() {
            self.origin = Some((name.to_owned(), bytes));
        }
        self
    }

    pub fn at(mut self: Box<Self>, source: Span) -> Failure {
        self.source = Some(source);
        self
    }

    pub fn in_node(mut self: Box<Self>, symbol: &str, site: &Site) -> Failure {
        self.symbol = Some(symbol.to_owned());
        self.site = Some(site.clone());
        self.at(site.source)
    }

    pub fn exit_code(&self) -> u8 {
        match self.code {
            "usage" | "input" => 2,
            "trap.overflow" | "trap.divide_zero" | "trap.nonfinite" | "trap.domain"
            | "trap.capacity" => 3,
            "L001" => 4,
            "H001" => 5,
            _ => 1,
        }
    }

    pub fn render(&self, file: &str, src: &[u8], as_json: bool) -> String {
        let (file, src) = self
            .origin
            .as_ref()
            .map_or((file, src), |(path, data)| (path.as_str(), data.as_ref()));
        let loc = self.source.map(|s| location(src, s));
        if as_json {
            let mut out = format!(
                r#"{{"ok":false,"code":{},"stage":{},"message":{},"file":{}"#,
                json(self.code),
                json(self.stage),
                json(&self.message),
                json(file)
            );
            if let Some(sym) = &self.symbol {
                write!(out, r#","symbol":{}"#, json(sym)).unwrap();
            }
            if let Some(site) = &self.site {
                write!(out, ",{}", site_fields(site)).unwrap();
            } else if let Some(span) = self.source {
                write!(out, r#","source_span":[{},{}]"#, span.start, span.end).unwrap();
            }
            if let Some((line, col)) = loc {
                write!(out, r#","line":{line},"column":{col}"#).unwrap();
            }
            if let Some(n) = self.steps {
                write!(out, r#","steps":{n}"#).unwrap();
            }
            if let Some((expected, actual)) = &self.mismatch {
                write!(
                    out,
                    r#","expected_type":{},"actual_type":{}"#,
                    json(&expected.to_string()),
                    json(&actual.to_string())
                )
                .unwrap();
            }
            if let Some(span) = self.moved_at {
                write!(out, r#","moved_at":[{},{}]"#, span.start, span.end).unwrap();
            }
            if !self.aborted_identities.is_empty() {
                let ids = self
                    .aborted_identities
                    .iter()
                    .map(u64::to_string)
                    .collect::<Vec<_>>()
                    .join(",");
                write!(out, r#","aborted":true,"aborted_identities":[{ids}]"#).unwrap();
            }
            if let Some(cause) = &self.cause {
                write!(out, ",\"cause\":{}", cause.render(file, src, true)).unwrap();
            }
            if !self.edits.is_empty() {
                let list = self
                    .edits
                    .iter()
                    .map(|e| e.object())
                    .collect::<Vec<_>>()
                    .join(",");
                write!(out, r#","suggestions":[{list}]"#).unwrap();
            }
            out.push('}');
            return out;
        }
        let mut out = String::new();
        if let Some((line, col)) = loc {
            write!(out, "{file}:{line}:{col}: ").unwrap();
        }
        write!(out, "{} [{}] {}", self.code, self.stage, self.message).unwrap();
        if let (Some(sym), Some(site)) = (&self.symbol, &self.site) {
            write!(out, " in {sym} at {:?}", site.path).unwrap();
        }
        if let Some(n) = self.steps {
            write!(out, " after {n} steps").unwrap();
        }
        if let Some(cause) = &self.cause {
            write!(out, "\n{}", cause.render(file, src, false)).unwrap();
        }
        if let Some(span) = self.source {
            let at = span.start.min(src.len());
            let start = src[..at]
                .iter()
                .rposition(|b| matches!(b, b'\n' | b'\r'))
                .map_or(0, |x| x + 1)
                .max(at.saturating_sub(48));
            let text: String = src[start..]
                .iter()
                .take(112)
                .take_while(|&&b| !matches!(b, b'\n' | b'\r'))
                .map(|&b| if b.is_ascii_graphic() { b as char } else { ' ' })
                .collect();
            let offset = at - start;
            let width = span
                .end
                .saturating_sub(span.start)
                .min(text.len().saturating_sub(offset))
                .max(1);
            write!(
                out,
                "\n  {text}\n  {}{}",
                " ".repeat(offset),
                "^".repeat(width)
            )
            .unwrap();
        }
        for edit in &self.edits {
            write!(
                out,
                "\n  Rechecked edit at {}..{}  {} → {}",
                edit.span.start,
                edit.span.end,
                json(&edit.before),
                json(&edit.after)
            )
            .unwrap();
        }
        out
    }
}

pub fn metadata(source_id: Option<&str>) -> String {
    let version = env!("CARGO_PKG_VERSION");
    let mut fields = format!(r#""v":1,"tool_version":"{version}","#);
    if let Some(id) = source_id {
        write!(fields, r#""source_id":{},"#, json(id)).unwrap();
    }
    fields
}

pub fn stamp(mut object: String, source_id: Option<&str>) -> String {
    debug_assert!(object.starts_with('{') && object.ends_with('}'));
    object.insert_str(1, &metadata(source_id));
    object
}
