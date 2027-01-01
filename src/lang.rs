use std::fmt;
use std::rc::Rc;

pub const MAX_BYTES: usize = 65_535;
pub const MAX_DEPTH: usize = 64;
pub const MAX_NAME: usize = 64;
pub const MAX_PARAMS: usize = 64;
pub const DEFAULT_FUEL: u32 = 1_000_000;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Span {
    pub start: usize,
    pub end: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Site {
    pub source: Span,
    pub canonical: Span,
    pub path: Vec<u16>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct Effects {
    pub alloc: bool,
    pub cancel: bool,
    pub io: bool,
}

impl Effects {
    pub fn is_empty(self) -> bool {
        !self.alloc && !self.cancel && !self.io
    }

    pub fn contains(self, required: Self) -> bool {
        (!required.alloc || self.alloc)
            && (!required.cancel || self.cancel)
            && (!required.io || self.io)
    }

    pub fn missing(self, required: Self) -> Vec<&'static str> {
        let mut out = Vec::new();
        if required.alloc && !self.alloc {
            out.push("alloc");
        }
        if required.cancel && !self.cancel {
            out.push("cancel");
        }
        if required.io && !self.io {
            out.push("io");
        }
        out
    }

    pub fn names(self) -> Vec<&'static str> {
        let mut out = Vec::new();
        if self.alloc {
            out.push("alloc");
        }
        if self.cancel {
            out.push("cancel");
        }
        if self.io {
            out.push("io");
        }
        out
    }

    pub fn json_array(self) -> String {
        let items = self
            .names()
            .into_iter()
            .map(|n| format!(r#""{n}""#))
            .collect::<Vec<_>>()
            .join(",");
        format!("[{items}]")
    }
}

impl fmt::Display for Effects {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.names().join(","))
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub enum Type {
    U8,
    U32,
    I32,
    F32,
    Text,
    ByteBuf,
    File,
    IoError,
    IoFailure,
    Named(Rc<str>),
    List(Rc<Type>, u16),
    Bool,
    Unit,
    Array(u16),
    Option(Rc<Type>),
    Result(Rc<Type>, Rc<Type>),
}

impl Type {
    pub fn depth(&self) -> usize {
        match self {
            Self::Array(_) => 2,
            Self::Option(t) | Self::List(t, _) => 1 + t.depth(),
            Self::Result(t, e) => 1 + t.depth().max(e.depth()),
            _ => 1,
        }
    }
}

impl fmt::Display for Type {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::U8 => f.write_str("u8"),
            Self::U32 => f.write_str("u32"),
            Self::I32 => f.write_str("i32"),
            Self::F32 => f.write_str("f32"),
            Self::Text => f.write_str("text"),
            Self::ByteBuf => f.write_str("byte_buf"),
            Self::File => f.write_str("file"),
            Self::IoError => f.write_str("io_error"),
            Self::IoFailure => f.write_str("io_failure"),
            Self::Named(name) => f.write_str(name),
            Self::List(t, n) => write!(f, "list({t},{n})"),
            Self::Bool => f.write_str("bool"),
            Self::Unit => f.write_str("unit"),
            Self::Array(n) => write!(f, "array(u8,{n})"),
            Self::Option(t) => write!(f, "option({t})"),
            Self::Result(t, e) => write!(f, "result({t},{e})"),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Ident {
    pub text: String,
    pub span: Span,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Signature {
    pub name: Ident,
    pub params: Vec<(Ident, Type)>,
    pub result: Type,
    pub effects: Effects,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Prim {
    Add,
    Sub,
    Mul,
    Div,
    Rem,
    WrapAdd,
    Eq,
    Lt,
    Widen,
    Len,
    At,
}

impl Prim {
    pub fn parse(head: &str) -> Option<Self> {
        Some(match head {
            "add" => Self::Add,
            "sub" => Self::Sub,
            "mul" => Self::Mul,
            "div" => Self::Div,
            "rem" => Self::Rem,
            "wrap_add" => Self::WrapAdd,
            "eq" => Self::Eq,
            "lt" => Self::Lt,
            "widen" => Self::Widen,
            "len" => Self::Len,
            "at" => Self::At,
            _ => return None,
        })
    }
}

// Slots are local to a function. A binder has a source index but no executable node.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Op {
    Data(crate::data::Data),
    Word(u32),
    Byte(u8),
    Bool(bool),
    Unit,
    None,
    Local(usize),
    View(usize),
    Call(usize),
    Prim(Prim),
    Some,
    Ok,
    Err,
    If,
    Let(usize, bool),
    Opt(usize, bool),
    Res(usize, bool, usize, bool),
    Fold(usize, usize, bool),
}

#[derive(Clone, Debug)]
pub struct Expr {
    pub site: Site,
    pub ty: Type,
    pub checking: bool,
    pub op: Op,
    pub children: Vec<Expr>,
}

impl Expr {
    pub fn mode(&self) -> &'static str {
        if matches!(self.op, Op::View(_)) {
            "view"
        } else if self.checking {
            "check"
        } else {
            "synthesize"
        }
    }
}

#[derive(Clone, Debug)]
pub struct Function {
    pub sig: Signature,
    pub body: Rc<Expr>,
    pub slots: Vec<String>,
    pub slot_types: Vec<Type>,
    pub literals: Vec<Rc<str>>,
    pub exit_releases: Vec<usize>,
}

#[derive(Clone, Debug)]
pub struct Program {
    pub source_id: String,
    pub canonical: String,
    pub functions: Vec<Function>,
    pub package: crate::package::Package,
}

impl Program {
    pub fn canonical_of(&self, name: &str) -> &str {
        if self.package.extended() {
            let id = self.find(name).expect("checked function");
            &self.package.units[self.package.origins[id]].canonical
        } else {
            &self.canonical
        }
    }
    pub fn find(&self, name: &str) -> Option<usize> {
        if let Some((unit, bare)) = name.rsplit_once("::") {
            let index = self
                .package
                .units
                .iter()
                .position(|u| u.qualifier() == unit)?;
            return self.functions.iter().enumerate().position(|(id, f)| {
                self.package.origins[id] == index && spelling(&f.sig.name.text) == bare
            });
        }
        let name = self.package.lookup(0, name).ok()?;
        self.functions.iter().position(|f| f.sig.name.text == name)
    }
}

pub fn spelling(name: &str) -> &str {
    name.rsplit("::").next().unwrap()
}

// Stable raw-source label for correlating diagnostics (FNV-1a, RFC 9923).
// This is neither authentication nor a unique editor transaction revision.
pub fn source_id(bytes: &[u8]) -> String {
    let hash = bytes
        .iter()
        .fold(14_695_981_039_346_656_037u64, |state, b| {
            (state ^ u64::from(*b)).wrapping_mul(1_099_511_628_211)
        });
    format!("k-{}-{hash:016x}", bytes.len())
}
