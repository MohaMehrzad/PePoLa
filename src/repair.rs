//! Suggest small repairs only after rechecking the entire candidate. A proposal
//! is never applied to disk and cannot certify the user's intended semantics.
use crate::lang::{MAX_BYTES, Span, Type};
use crate::report::{Failure, json};
use crate::{check, guide, package::Package, syntax::Parsed, value};
use std::collections::BTreeSet;

#[derive(Debug)]
pub struct Edit {
    pub span: Span,
    pub before: String,
    pub after: String,
    pub result_id: String,
}

impl Edit {
    pub fn object(&self) -> String {
        format!(
            r#"{{"source_span":[{},{}],"before":{},"replacement":{},"result_id":{},"checked":true}}"#,
            self.span.start,
            self.span.end,
            json(&self.before),
            json(&self.after),
            json(&self.result_id)
        )
    }

    pub fn preview(&self, src: &str) -> String {
        let mut text = src.to_owned();
        text.replace_range(self.span.start..self.span.end, &self.after);
        text
    }
}

// A single insertion, deletion, substitution or transposition in an ASCII name.
fn near(a: &str, b: &str) -> bool {
    if a.len().abs_diff(b.len()) > 1 || a == b {
        return false;
    }
    let (a, b) = if a.len() <= b.len() {
        (a.as_bytes(), b.as_bytes())
    } else {
        (b.as_bytes(), a.as_bytes())
    };
    let i = a.iter().zip(b).take_while(|(l, r)| l == r).count();
    if a.len() != b.len() {
        a[i..] == b[i + 1..]
    } else {
        a[i + 1..] == b[i + 1..]
            || i + 1 < a.len() && a[i] == b[i + 1] && a[i + 1] == b[i] && a[i + 2..] == b[i + 2..]
    }
}

pub fn suggest(
    mut error: Failure,
    src: &[u8],
    file: &str,
    streamed: bool,
    baseline: Option<(&Parsed, &Package)>,
) -> Failure {
    if error.origin.is_some() || src.len() > MAX_BYTES {
        return error;
    }
    let Some(mut span) = error.source else {
        return error;
    };
    let Ok(source) = std::str::from_utf8(src) else {
        return error;
    };
    let Some(raw) = source.get(span.start..span.end) else {
        return error;
    };
    let mut cache = crate::package::ParseCache::for_input(streamed);
    if baseline.is_none() && error.code != "P001" {
        return error;
    }
    let mut options = BTreeSet::new();
    let extended = crate::syntax::named(src);
    match error.code {
        "T001" => {
            if matches!(error.mismatch, Some((Type::U8, Type::U32)))
                && value::decimal(raw).is_some_and(|n| n <= 255)
            {
                options.insert(format!("u8({raw})"));
            } else if matches!(error.mismatch, Some((Type::U32, Type::U8))) {
                options.insert(format!("widen({raw})"));
            } else if extended
                && matches!(error.mismatch, Some((Type::I32, Type::U32)))
                && value::decimal(raw).is_some_and(|n| n <= i32::MAX as u32)
            {
                options.insert(format!("i32({raw})"));
            } else if extended
                && matches!(
                    error.mismatch,
                    Some((Type::F32, Type::U8 | Type::U32 | Type::I32))
                )
            {
                options.insert(format!("to_f32({raw})"));
            } else if extended && raw.starts_with('-') && crate::data::signed(raw).is_some() {
                options.insert(format!("i32({raw})"));
            }
        }
        "N001" if error.stage == "names" && error.site.is_some() => {
            let word = raw
                .split(|ch: char| !ch.is_ascii_alphanumeric() && ch != '_')
                .next()
                .unwrap_or("");
            if word.is_empty() {
                return error;
            }
            span.end = span.start + word.len();
            let mut candidates = guide::CORE
                .iter()
                .map(|t| t.0.to_owned())
                .collect::<Vec<_>>();
            if extended {
                candidates.extend(guide::MODULE.iter().map(|t| t.0.to_owned()));
            }
            if let Some((module, package)) = baseline {
                let visible = |name: &str, unit: usize| {
                    let bare = crate::lang::spelling(name);
                    (package.visible(0, unit)
                        && package.lookup(0, bare).is_ok_and(|key| key == name))
                    .then(|| bare.to_owned())
                };
                for (i, (sig, body)) in module.declarations.iter().enumerate() {
                    candidates.extend(visible(&sig.name.text, package.origins[i]));
                    if Some(&sig.name.text) == error.symbol.as_ref() {
                        candidates.extend(sig.params.iter().map(|(n, _)| n.text.clone()));
                        let mut pending = vec![body.as_ref()];
                        while let Some(expr) = pending.pop() {
                            if let Some(args) = &expr.args {
                                pending.extend(args);
                            } else if expr.is_label() {
                                candidates.push(expr.head.clone());
                            }
                        }
                    }
                }
                candidates.extend(
                    package
                        .types
                        .definitions
                        .iter()
                        .enumerate()
                        .filter_map(|(i, d)| visible(&d.name.text, package.type_units[i])),
                );
            }
            options.extend(candidates.into_iter().filter(|other| near(word, other)));
        }
        "P001" => {
            if span.start == src.len()
                && matches!(error.message.as_str(), "expected ','" | "expected ')'")
            {
                options.insert(")".into());
            } else if error.message == "expected ','" {
                span.end = span.start;
                options.insert(",".into());
            }
        }
        _ => return error,
    }
    let before = &source[span.start..span.end];
    // Never select a unique winner from a truncated set of alternatives.
    if options.len() > 12 {
        return error;
    }
    let snapshot = baseline.map(|(_, package)| package);
    let mut checked_package = None;
    for after in options {
        let mut candidate = source.to_owned();
        candidate.replace_range(span.start..span.end, &after);
        if let Ok(program) =
            check::compile_against(candidate.as_bytes(), file, &mut cache, snapshot)
        {
            // A delimiter correction can be the first version that even parses.
            // Keep its actual dependency bytes for the final validation.
            checked_package = Some(program.package);
            error.edits.push(Edit {
                span,
                before: before.to_owned(),
                after,
                result_id: program.source_id,
            });
        }
    }
    if checked_package.is_some_and(|package| package.confirm_sources(file, src).is_err()) {
        error.edits.clear();
    }
    error
}
