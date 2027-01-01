#[path = "session.rs"]
pub mod session;
use crate::lang::{DEFAULT_FUEL, Expr, Function, MAX_BYTES, Op, Program, Type};
use crate::report::{Failure, Outcome, issue, json, site_fields};
use crate::{build, check, codegen, editor, eval, syntax, value};
use std::fmt::Write as _;
use std::fs::File;
use std::io::{self, Read, Write as _};

const HELP: &str = r#"PePoLa · offline language tools

  pepola doc      [NAME] [--json]
  pepola check    FILE [--native [--entry NAME]] [--json]
  pepola fix      FILE [--json]       preview one rechecked correction
  pepola fmt      FILE [--check] [--json]
  pepola inspect  FILE [--entry NAME] [--path '[0,1]'] [--json]
  pepola preview  FILE [--entry NAME] --path PATH --before OLD --expr NEW
                       [--base SOURCE_ID] [--json]
  pepola choose   FILE --path PATH --before OLD --candidate EXPR --candidate EXPR
                       [--entry NAME] [--base SOURCE_ID] [--fuel N] [--json]
  pepola run      FILE [--entry NAME] [--fuel N] [--max-bytes N]
                       [--read-file SLOT=PATH ...] [--io-fixture PATH]
                       [--trace] [--resource-trace] [--json] [--stdin | ARG ...]
  pepola test     FILE [--fuel N] [--max-bytes N] [--read-file SLOT=PATH ...]
                       [--io-fixture PATH] [--json]
  pepola build    FILE -o OUTPUT [--entry NAME] [--opt 0|2] [--json]
                       [--target host|mac-arm64|linux-arm64|linux-x86_64|windows-x86_64]
  pepola emit-c   FILE [--entry NAME] [--json]
  pepola session  FILE [--json]     read check, test, run, inspect or build requests

Use - for source on stdin except in session or with run --stdin.
Run selects root main or the sole root function by default.
check --native checks hosted C generation without invoking a C compiler.
Arguments are values such as 7, true, '[2,0,255,1]', 'some(7)' or none.
Tests are zero-argument functions named test_* that return bool.
The default budget is 1000000 expression entries per run or test suite.
--max-bytes sets the byte_buf allocation cap (default 1048576). --read-file binds
a read-only regular file to a numeric slot; --io-fixture loads deterministic I/O
faults; --resource-trace writes resource lifecycle JSON Lines to standard error.
Formatting and previews write to standard output. --check compares without edits.
Use [] for a body and zero-based paths such as [0,1] for a child expression.
Build creates a new executable. Use Apple Clang for mac-arm64, cc for matching
linux-arm64 or linux-x86_64 hosts, and Zig for windows-x86_64. Host selects Zig
on Windows x64 and cc elsewhere. emit-c writes C11.
Legacy K object targets cortex-m4 and rv32imac remain available outside desktop checks.
Use --json for one result record. run --trace writes JSON Lines to standard error.
"#;

#[derive(Default)]
pub struct Context {
    pub file: String,
    pub source: Vec<u8>,
    pub source_id: Option<String>,
    streamed: bool,
}

pub struct Reply {
    pub text: String,
    pub exit: u8,
}

impl Reply {
    fn ok(text: impl Into<String>) -> Self {
        Self {
            text: text.into(),
            exit: 0,
        }
    }
}

fn usage(message: impl Into<String>) -> Failure {
    issue("usage", "cli", message)
}
fn io_error(e: io::Error) -> Failure {
    issue("H001", "io", e.to_string())
}

#[derive(Default)]
struct Options<'a> {
    command: &'a str,
    file: &'a str,
    args: Vec<&'a str>,
    entry: Option<&'a str>,
    fuel: Option<u32>,
    max_bytes: Option<u32>,
    read_files: Vec<(u32, String)>,
    io_fixture: Option<&'a str>,
    resource_trace: bool,
    path: Option<Vec<u16>>,
    before: Option<&'a str>,
    base: Option<&'a str>,
    expr: Option<&'a str>,
    candidates: Vec<&'a str>,
    output: Option<&'a str>,
    optimized: Option<bool>,
    target: Option<build::Target>,
    trace: bool,
    stdin: bool,
    check: bool,
    native: bool,
    json: bool,
}

impl<'a> Options<'a> {
    fn parse(args: &'a [String]) -> Outcome<Self> {
        let mut it = args.iter().map(String::as_str);
        let command = it.next().ok_or_else(|| usage("expected a command"))?;
        if !matches!(
            command,
            "check"
                | "session"
                | "fix"
                | "fmt"
                | "inspect"
                | "test"
                | "run"
                | "build"
                | "emit-c"
                | "preview"
                | "choose"
        ) {
            return Err(usage("unknown command. See pepola --help"));
        }
        let mut opt = Self {
            command,
            ..Self::default()
        };
        let mut positional = false;
        let mut file = None;
        while let Some(arg) = it.next() {
            if !positional && arg.starts_with('-') && arg != "-" {
                match arg {
                    "--" => positional = true,
                    "--json" if !opt.json => opt.json = true,
                    "--native" if command == "check" && !opt.native => opt.native = true,
                    "--check" if command == "fmt" && !opt.check => opt.check = true,
                    "--stdin" if command == "run" && !opt.stdin => opt.stdin = true,
                    "--trace" if command == "run" && !opt.trace => opt.trace = true,
                    "--resource-trace" if command == "run" && !opt.resource_trace => {
                        opt.resource_trace = true;
                    }
                    "--max-bytes"
                        if matches!(command, "run" | "test") && opt.max_bytes.is_none() =>
                    {
                        opt.max_bytes =
                            Some(it.next().and_then(value::decimal).ok_or_else(|| {
                                usage("--max-bytes requires a decimal u32 count")
                            })?);
                    }
                    "--read-file"
                        if matches!(command, "run" | "test")
                            && opt.read_files.len() < crate::resources::MAX_FILES =>
                    {
                        let spec = it
                            .next()
                            .ok_or_else(|| usage("--read-file requires SLOT=PATH"))?;
                        let (slot_s, path_s) = spec
                            .split_once('=')
                            .filter(|(_, p)| !p.is_empty())
                            .ok_or_else(|| usage("--read-file requires SLOT=PATH"))?;
                        let slot = value::decimal(slot_s)
                            .filter(|&n| (n as usize) < crate::resources::MAX_FILES)
                            .ok_or_else(|| usage("--read-file slot must be in 0..7"))?;
                        opt.read_files.push((slot, path_s.to_owned()));
                    }
                    "--io-fixture"
                        if matches!(command, "run" | "test") && opt.io_fixture.is_none() =>
                    {
                        opt.io_fixture = Some(
                            it.next()
                                .filter(|s| !s.is_empty())
                                .ok_or_else(|| usage("--io-fixture requires a file path"))?,
                        );
                    }
                    "--path"
                        if matches!(command, "inspect" | "preview" | "choose")
                            && opt.path.is_none() =>
                    {
                        opt.path = Some(editor::parse_path(
                            it.next()
                                .ok_or_else(|| usage("--path requires an index list"))?,
                        )?);
                    }
                    "--candidate" if command == "choose" && opt.candidates.len() < 16 => {
                        opt.candidates.push(
                            it.next()
                                .filter(|s| !s.starts_with("--") && !s.is_empty())
                                .ok_or_else(|| usage("--candidate requires an expression"))?,
                        );
                    }
                    "--before" | "--base" | "--expr"
                        if command == "preview" || (command == "choose" && arg != "--expr") =>
                    {
                        let field = match arg {
                            "--before" => &mut opt.before,
                            "--base" => &mut opt.base,
                            _ => &mut opt.expr,
                        };
                        if field.is_some() {
                            return Err(usage(format!("repeated option {arg}")));
                        }
                        *field = Some(
                            it.next()
                                .filter(|s| !s.starts_with("--"))
                                .ok_or_else(|| usage(format!("{arg} requires a value")))?,
                        );
                    }
                    "-o" if command == "build" && opt.output.is_none() => {
                        opt.output = Some(
                            it.next()
                                .filter(|s| !s.starts_with('-') && !s.is_empty())
                                .ok_or_else(|| usage("-o requires a new output path"))?,
                        );
                    }
                    "--target" if command == "build" && opt.target.is_none() => {
                        opt.target = Some(match it.next() {
                            Some("host") => build::Target::Host,
                            Some("mac-arm64") => build::Target::MacArm64,
                            Some("linux-arm64") => build::Target::LinuxArm64,
                            Some("linux-x86_64") => build::Target::LinuxX64,
                            Some("windows-x86_64") => build::Target::WindowsX64,
                            Some("cortex-m4") => build::Target::CortexM4,
                            Some("rv32imac") => build::Target::Rv32imac,
                            _ => {
                                return Err(usage(
                                    "expected --target host, mac-arm64, linux-arm64, linux-x86_64, windows-x86_64 or legacy K object cortex-m4, rv32imac",
                                ));
                            }
                        });
                    }
                    "--opt" if command == "build" && opt.optimized.is_none() => {
                        opt.optimized = Some(match it.next() {
                            Some("0") => false,
                            Some("2") => true,
                            _ => return Err(usage("--opt requires 0 or 2")),
                        });
                    }
                    "--entry"
                        if matches!(
                            command,
                            "inspect" | "run" | "build" | "emit-c" | "preview" | "choose" | "check"
                        ) && opt.entry.is_none() =>
                    {
                        opt.entry = Some(
                            it.next()
                                .filter(|s| !s.starts_with('-') && !s.is_empty())
                                .ok_or_else(|| usage("--entry requires a function name"))?,
                        );
                    }
                    "--fuel"
                        if matches!(command, "run" | "test" | "choose") && opt.fuel.is_none() =>
                    {
                        opt.fuel = Some(
                            it.next()
                                .and_then(value::decimal)
                                .ok_or_else(|| usage("--fuel requires a decimal u32 count"))?,
                        );
                    }
                    _ => {
                        return Err(usage(format!(
                            "invalid or repeated option {arg:?} for {command}"
                        )));
                    }
                }
            } else if file.is_none() {
                file = Some(arg);
            } else if command == "run" {
                opt.args.push(arg);
            } else {
                return Err(usage("expected one source file"));
            }
        }
        if command == "preview"
            && (opt.path.is_none() || opt.expr.is_none() || opt.before.is_none())
        {
            return Err(usage("preview requires --path, --before and --expr"));
        }
        if command == "choose"
            && (opt.path.is_none() || opt.before.is_none() || opt.candidates.len() < 2)
        {
            return Err(usage(
                "choose requires --path, --before and 2 to 16 --candidate options",
            ));
        }
        if command == "check" && opt.entry.is_some() && !opt.native {
            return Err(usage("check --entry requires --native"));
        }
        if command == "build" && opt.output.is_none() {
            return Err(usage("build requires -o OUTPUT"));
        }
        opt.file = file.ok_or_else(|| usage("missing source file. Use - for standard input"))?;
        Ok(opt)
    }

    fn entry(&self, p: &Program) -> Outcome<usize> {
        if let Some(name) = self.entry {
            if !name.contains("::")
                && let Err(e) = p.package.lookup(0, name)
            {
                return Err(usage(format!("{}. Select --entry MODULE::NAME", e.message)));
            }
            return p
                .find(name)
                .ok_or_else(|| usage(format!("no entry function {name:?}")));
        }
        p.find("main")
            .filter(|&i| p.package.origins[i] == 0)
            .or_else(|| (p.package.root_count() == 1).then_some(0))
            .ok_or_else(|| usage("select a function with --entry NAME or declare main"))
    }
}

fn entry_path(file: &str) -> String {
    if file != "-" && std::path::Path::new(file).is_dir() {
        std::path::Path::new(file)
            .join("main.pep")
            .to_string_lossy()
            .into_owned()
    } else {
        file.to_owned()
    }
}

fn read(context: &mut Context, path: &str, session: bool) -> Outcome<()> {
    context.file = path.to_owned();
    let reader: Box<dyn Read> = if path == "-" {
        Box::new(io::stdin().lock())
    } else {
        let descriptor = cfg!(unix)
            && (matches!(path, "/dev/stdin" | "/dev/stdout" | "/dev/stderr")
                || path
                    .strip_prefix("/dev/fd/")
                    .or_else(|| path.strip_prefix("/proc/self/fd/"))
                    .is_some_and(|fd| !fd.is_empty() && fd.bytes().all(|b| b.is_ascii_digit())));
        if session && descriptor {
            return Err(usage(
                "session requires a repeatable file, not a descriptor",
            ));
        }
        let file = if session {
            crate::package::open_regular(std::path::Path::new(path), true)
        } else {
            File::open(path)
        }
        .map_err(|e| issue("H001", "io", format!("cannot open {path:?}: {e}")))?;
        // Record the descriptor kind now. A regular file replaced by a pipe
        // during validation must still fail its byte-for-byte recheck.
        context.streamed = descriptor || !file.metadata().map_err(io_error)?.is_file();
        Box::new(file)
    };
    reader
        .take((MAX_BYTES + 1) as u64)
        .read_to_end(&mut context.source)
        .map_err(io_error)?;
    if context.source.len() <= MAX_BYTES {
        context.source_id = Some(crate::lang::source_id(&context.source));
    }
    Ok(())
}

pub fn execute(args: &[String], context: &mut Context) -> Outcome<Reply> {
    match args.first().map(String::as_str) {
        None | Some("-h" | "--help" | "help") if args.len() <= 1 => return Ok(Reply::ok(HELP)),
        Some("doc") => return crate::guide::lookup(&args[1..]).map(Reply::ok),
        Some("--version" | "-V") if args.len() == 1 => {
            return Ok(Reply::ok(concat!(
                "pepola ",
                env!("CARGO_PKG_VERSION"),
                " (K + modules)"
            )));
        }
        _ => (),
    }
    let mut opt = Options::parse(args)?;
    if opt.command == "session" {
        return Err(usage("use session as the first argument"));
    }
    let path = entry_path(opt.file);
    opt.file = &path;
    read(context, opt.file, false)?;
    let p = match check::compile_at(
        &context.source,
        opt.file,
        &mut crate::package::ParseCache::for_input(context.streamed),
    ) {
        Ok(p) => p,
        Err(err) => {
            if opt.command == "fix" && err.edits.len() == 1 {
                let edit = &err.edits[0];
                let source =
                    edit.preview(std::str::from_utf8(&context.source).expect("checked candidate"));
                return Ok(Reply::ok(if opt.json {
                    format!(
                        r#"{{"ok":true,"changed":true,"edit":{},"source":{}}}"#,
                        edit.object(),
                        json(&source)
                    )
                } else {
                    source
                }));
            }
            return Err(err);
        }
    };
    context.source_id = Some(p.source_id.clone());
    dispatch(&p, &opt, context, None)
}

fn dispatch(
    p: &Program,
    opt: &Options<'_>,
    context: &mut Context,
    mut cache: Option<&mut session::Reuse>,
) -> Outcome<Reply> {
    match opt.command {
        "fix" => {
            p.package.confirm_sources(opt.file, &context.source)?;
            let source = std::str::from_utf8(&context.source).expect("checked source");
            Ok(Reply::ok(if opt.json {
                format!(r#"{{"ok":true,"changed":false,"source":{}}}"#, json(source))
            } else {
                source.to_owned()
            }))
        }
        "check" => {
            let n = p.functions.len();
            let generation = if opt.native {
                let entry = opt.entry(p)?;
                let c = codegen::emit(p, entry, codegen::Target::Host)?;
                let symbol = &p.functions[entry].sig.name.text;
                if opt.json {
                    format!(
                        r#","native":{{"symbol":{},"c_bytes":{}}}"#,
                        json(symbol),
                        c.len()
                    )
                } else {
                    format!("  native C for {symbol} ({} bytes)", c.len())
                }
            } else {
                String::new()
            };
            Ok(Reply::ok(if opt.json {
                format!(
                    r#"{{"ok":true,"functions":{n},"modules":[{}],"bytes":{}{generation}}}"#,
                    p.package.inventory(),
                    p.canonical.len()
                )
            } else {
                format!("OK  {n} function(s){generation}")
            }))
        }
        "fmt" => {
            if p.package.extended() {
                let imported: usize = p.package.units.iter().skip(1).map(|u| u.bytes.len()).sum();
                if p.canonical.len() + imported > crate::package::MAX_PACKAGE {
                    return Err(issue(
                        "L001",
                        "format",
                        "formatted package exceeds 256 KiB of source",
                    ));
                }
            }
            if opt.check {
                if p.canonical.as_bytes() != context.source {
                    return Err(issue(
                        "FMT001",
                        "format",
                        "source differs from the canonical form",
                    ));
                }
                return Ok(Reply::ok(if opt.json { r#"{"ok":true}"# } else { "OK" }));
            }
            Ok(Reply::ok(if opt.json {
                format!(r#"{{"ok":true,"source":{}}}"#, json(&p.canonical))
            } else {
                p.canonical.clone()
            }))
        }
        "inspect" | "preview" | "choose" => {
            let mut proposed = Context::default();
            let outcome = match opt.command {
                "inspect" => inspect(p, opt),
                "preview" => preview(p, opt, &mut proposed),
                _ => choose(p, opt),
            };
            p.package.confirm_sources(opt.file, &context.source)?;
            if !proposed.file.is_empty() {
                *context = proposed;
            }
            outcome
        }
        "test" => test(p, opt, context, cache, None),
        "run" => run(p, opt),
        "emit-c" => {
            let entry = opt.entry(p)?;
            let profile = if p.package.extended() {
                codegen::Target::Host
            } else {
                codegen::Target::Freestanding
            };
            let source = codegen::emit(p, entry, profile)?;
            Ok(Reply::ok(if opt.json {
                format!(r#"{{"ok":true,"source":{}}}"#, json(&source))
            } else {
                source
            }))
        }
        "build" => {
            let entry = opt.entry(p)?;
            let output = opt.output.expect("validated build destination");
            let target = opt.target.unwrap_or_default();
            if !target.hosted() {
                let mut todo = vec![entry];
                let mut seen = vec![false; p.functions.len()];
                while let Some(id) = todo.pop() {
                    if std::mem::replace(&mut seen[id], true) {
                        continue;
                    }
                    let f = &p.functions[id];
                    if f.sig.effects.io {
                        return Err(p.package.in_function(
                            id,
                            issue(
                                "E002",
                                "target",
                                format!(
                                    "effect !{{io}} is not supported for target {}",
                                    target.name()
                                ),
                            )
                            .in_node(&f.sig.name.text, &f.body.site),
                        ));
                    }
                    todo.extend(codegen::callees(f));
                }
            }
            if p.package.extended() && !target.hosted() {
                return Err(usage("modules require a hosted executable target"));
            }
            let profile = if target.hosted() {
                codegen::Target::Host
            } else {
                codegen::Target::Freestanding
            };
            let source = codegen::emit(p, entry, profile)?;
            if let Some(cache) = cache.as_mut() {
                cache.binary = build::publish(
                    &source,
                    output,
                    target,
                    opt.optimized,
                    Some(&mut cache.artifact),
                )?;
            } else {
                build::native(&source, output, target, opt.optimized)?;
            }
            let symbol = &p.functions[entry].sig.name.text;
            Ok(Reply::ok(if opt.json {
                format!(
                    r#"{{"ok":true,"symbol":{},"target":{},"output":{}}}"#,
                    json(symbol),
                    json(target.name()),
                    json(output)
                )
            } else {
                format!("Built {output}  ({symbol}, {})", target.name())
            }))
        }
        _ => unreachable!(),
    }
}

fn run(p: &Program, opt: &Options<'_>) -> Outcome<Reply> {
    let id = opt.entry(p)?;
    let sig = &p.functions[id].sig;
    let inputs = if opt.stdin {
        if !p.package.extended() || opt.file == "-" || !opt.args.is_empty() {
            return Err(usage(
                "--stdin needs a named module file and no positional arguments",
            ));
        }
        crate::inputs::stream(&p.package.types, sig)?
    } else {
        if sig.params.len() != opt.args.len() {
            return Err(issue(
                "input",
                "arguments",
                format!(
                    "{} expects {} arguments, found {}",
                    sig.name.text,
                    sig.params.len(),
                    opt.args.len()
                ),
            ));
        }
        sig.params
            .iter()
            .zip(&opt.args)
            .map(|((n, t), s)| {
                if p.package.extended() {
                    crate::inputs::decode(&p.package.types, t, s, &n.text)
                } else {
                    value::decode(t, s, &n.text)
                }
            })
            .collect::<Outcome<Vec<_>>>()?
    };
    let host = crate::resources::HostConfig {
        max_bytes: opt
            .max_bytes
            .unwrap_or(crate::data::DEFAULT_MAX_BYTES as u32),
        read_files: opt.read_files.clone(),
        io_fixture: opt.io_fixture.map(str::to_owned),
        resource_trace: opt.resource_trace,
    };
    let mut events = Vec::new();
    let mut res_events = Vec::new();
    let result = eval::run_with(
        p,
        id,
        inputs,
        opt.fuel.unwrap_or(DEFAULT_FUEL),
        opt.trace.then_some(&mut events),
        &host,
        opt.resource_trace.then_some(&mut res_events),
    );
    if opt.trace || opt.resource_trace {
        let mut stderr = io::stderr().lock();
        let mut all = events.into_iter().chain(res_events);
        if let Err(e) = all
            .try_for_each(|event| {
                writeln!(
                    stderr,
                    "{}",
                    crate::report::stamp(event, Some(&p.source_id))
                )
            })
            .and_then(|_| stderr.flush())
        {
            let mut error = issue("H001", "trace", format!("trace output failed: {e}"));
            error.cause = result.err();
            return Err(error);
        }
    }
    let result = result?;
    Ok(Reply::ok(if opt.json {
        format!(
            r#"{{"ok":true,"symbol":{},"type":{},"value":{},"steps":{}}}"#,
            json(&sig.name.text),
            json(&sig.result.to_string()),
            json(&result.value.to_string()),
            result.steps
        )
    } else {
        result.value.to_string()
    }))
}

fn signature(f: &Function) -> String {
    let params = f
        .sig
        .params
        .iter()
        .map(|(n, t)| format!("{}:{t}", n.text))
        .collect::<Vec<_>>()
        .join(",");
    format!(
        "fn {}({params})->{}!{{{}}}",
        f.sig.name.text, f.sig.result, f.sig.effects
    )
}

fn inspect(p: &Program, opt: &Options<'_>) -> Outcome<Reply> {
    let mut text = String::new();
    let attributed = |id: usize, mut text: String| {
        if p.package.extended() {
            let unit = &p.package.units[p.package.origins[id]];
            if opt.json {
                text.insert_str(
                    1,
                    &format!(
                        r#""module":{},"embedded":{},"file":{},"module_source_id":{},"#,
                        json(&unit.name),
                        unit.embedded,
                        json(&unit.file),
                        json(&crate::lang::source_id(&unit.bytes))
                    ),
                );
            } else {
                text.insert_str(
                    0,
                    &format!(
                        "{}  {}{}\n",
                        unit.name,
                        if unit.embedded { "embedded " } else { "" },
                        unit.file
                    ),
                );
            }
        }
        Reply::ok(text)
    };
    if let Some(path) = &opt.path {
        let id = opt.entry(p)?;
        let f = &p.functions[id];
        return editor::locate(p, f, path)
            .and_then(|slot| slot.describe(p, &f.sig.name.text, opt.json))
            .map_err(|e| p.package.in_function(id, e))
            .map(|text| attributed(id, text));
    }
    if opt.entry.is_none() {
        let signatures = p.functions.iter().map(signature).collect::<Vec<_>>();
        return Ok(Reply::ok(if opt.json {
            let list = signatures
                .iter()
                .map(|s| json(s))
                .collect::<Vec<_>>()
                .join(",");
            // Indices refer to this revision only. A numeric edge keeps the
            // output bounded even for many calls to a long qualified name.
            let functions = p
                .functions
                .iter()
                .enumerate()
                .map(|(id, f)| {
                    let unit = if p.package.extended() {
                        p.package.origins[id].to_string()
                    } else {
                        "null".to_owned()
                    };
                    let mut calls = codegen::callees(f).collect::<Vec<_>>();
                    calls.sort_unstable();
                    calls.dedup();
                    let edges = calls
                        .iter()
                        .map(usize::to_string)
                        .collect::<Vec<_>>()
                        .join(",");
                    format!(
                        r#"{{"symbol":{},"unit":{unit},"calls":[{edges}]}}"#,
                        json(&f.sig.name.text)
                    )
                })
                .collect::<Vec<_>>()
                .join(",");
            format!(r#"{{"ok":true,"signatures":[{list}],"functions":[{functions}]}}"#)
        } else {
            signatures.join("\n")
        }));
    }
    let id = opt.entry(p)?;
    let f = &p.functions[id];
    let sig = signature(f);
    if opt.json {
        write!(text, r#"{{"ok":true,"signature":{},"nodes":["#, json(&sig)).unwrap();
    } else {
        writeln!(text, "{sig}").unwrap();
    }
    let mut todo: Vec<&Expr> = vec![&f.body];
    while let Some(e) = todo.pop() {
        let mode = e.mode();
        let span = e.site.canonical;
        let snippet = &p.canonical_of(&f.sig.name.text)[span.start..span.end];
        let head = if matches!(
            e.op,
            Op::Byte(_) | Op::Data(crate::data::Data::Text(_) | crate::data::Data::Signed(_))
        ) {
            snippet
        } else {
            snippet.split('(').next().unwrap()
        };
        if opt.json {
            if !e.site.path.is_empty() {
                text.push(',');
            }
            write!(
                text,
                r#"{{{},"head":{},"type":{},"mode":"{mode}"}}"#,
                site_fields(&e.site),
                json(head),
                json(&e.ty.to_string())
            )
            .unwrap();
        } else {
            writeln!(
                text,
                "{:?} {head} → {} ({mode}) [{}..{})",
                e.site.path, e.ty, span.start, span.end
            )
            .unwrap();
        }
        if text.len() > 4 * 1024 * 1024 {
            return Err(issue("L001", "inspect", "inspection exceeds 4 MiB"));
        }
        todo.extend(e.children.iter().rev());
    }
    if opt.json {
        text.push_str("]}");
    }
    Ok(attributed(id, text))
}

fn suite(p: &Program) -> Outcome<Vec<(usize, &Function)>> {
    let tests: Vec<_> = p
        .functions
        .iter()
        .enumerate()
        .filter(|(_, f)| crate::lang::spelling(&f.sig.name.text).starts_with("test_"))
        .collect();
    if tests.is_empty() {
        return Err(usage("no test_* functions declared"));
    }
    for (id, f) in &tests {
        if f.sig.result != Type::Bool || !f.sig.params.is_empty() {
            let name = &f.sig.name;
            return Err(p.package.in_function(
                *id,
                issue(
                    "input",
                    "test",
                    format!("{} must take no arguments and return bool", name.text),
                )
                .at(name.span),
            ));
        }
    }
    Ok(tests)
}

fn test(
    p: &Program,
    opt: &Options<'_>,
    context: &Context,
    mut cache: Option<&mut session::Reuse>,
    mut coverage: Option<&mut eval::Coverage<'_>>,
) -> Outcome<Reply> {
    let tests = suite(p)?;
    let fuel = opt.fuel.unwrap_or(DEFAULT_FUEL);
    let mut remaining = fuel;
    let mut rows = Vec::new();
    let mut failed = 0;
    let host = crate::resources::HostConfig {
        max_bytes: opt
            .max_bytes
            .unwrap_or(crate::data::DEFAULT_MAX_BYTES as u32),
        read_files: opt.read_files.clone(),
        io_fixture: opt.io_fixture.map(str::to_owned),
        resource_trace: false,
    };
    let prepared = crate::resources::PreparedHost::from_config(&host)?;
    let custom_host =
        opt.max_bytes.is_some() || !opt.read_files.is_empty() || opt.io_fixture.is_some();
    for (id, f) in &tests {
        let name = &f.sig.name.text;
        let result = if let Some(cache) = cache.as_mut()
            && !custom_host
            && !f.sig.effects.io
            && !f.sig.effects.cancel
            && let Some(steps) = cache.passed[*id]
            && steps <= remaining
        {
            cache.tests += 1;
            Ok(eval::Execution {
                value: value::Value::Bool(true),
                steps,
            })
        } else {
            eval::observed_prepared(
                p,
                *id,
                vec![],
                remaining,
                None,
                coverage.as_deref_mut(),
                &prepared,
                None,
            )
        };
        let (pass, steps, why) = match result {
            Ok(done) => (done.value == value::Value::Bool(true), done.steps, None),
            Err(err) => {
                if err.stage != "eval" {
                    return Err(err);
                }
                let steps = err.steps.unwrap_or(0);
                let diagnostic = err.render(&context.file, &context.source, opt.json);
                if err.code == "L001" {
                    let spent = fuel - remaining + steps;
                    let unstarted = tests.len() - rows.len() - 1;
                    let text = if opt.json {
                        format!(
                            r#"{{"ok":false,"complete":false,"code":"L001","tests":[{}],"failed":{failed},"steps":{spent},"interrupted":{},"unstarted":{unstarted},"failure":{diagnostic}}}"#,
                            rows.join(","),
                            json(name)
                        )
                    } else {
                        rows.push(format!("STOP  {name}\n{diagnostic}\nIncomplete suite, {failed} failed, {unstarted} unstarted, {spent} total steps"));
                        rows.join("\n")
                    };
                    return Ok(Reply { text, exit: 4 });
                }
                (false, steps, Some(diagnostic))
            }
        };
        if pass
            && !custom_host
            && !f.sig.effects.io
            && !f.sig.effects.cancel
            && let Some(cache) = cache.as_mut()
        {
            cache.passed[*id] = Some(steps);
        }
        remaining -= steps;
        if !pass {
            failed += 1;
        }
        rows.push(if opt.json {
            format!(
                r#"{{"symbol":{},"ok":{pass},"steps":{steps},"failure":{}}}"#,
                json(name),
                why.as_deref()
                    .unwrap_or(if pass { "null" } else { r#"{"code":"false"}"# })
            )
        } else {
            format!(
                "{}  {name}{}",
                if pass { "PASS" } else { "FAIL" },
                why.map_or(String::new(), |msg| format!("\n{msg}"))
            )
        });
    }
    let text = if opt.json {
        format!(
            r#"{{"ok":{},"complete":true,"tests":[{}],"failed":{failed},"steps":{}}}"#,
            failed == 0,
            rows.join(","),
            fuel - remaining
        )
    } else {
        format!(
            "{}\n{} passed, {failed} failed",
            rows.join("\n"),
            rows.len() - failed
        )
    };
    Ok(Reply {
        text,
        exit: u8::from(failed > 0),
    })
}

fn validate_slot<'p>(p: &'p Program, opt: &Options<'_>) -> Outcome<(usize, &'p Expr)> {
    if let Some(base) = opt.base
        && base != p.source_id
    {
        return Err(issue(
            "V001",
            "slot",
            "source changed. Inspect the current file before retrying",
        ));
    }
    let id = opt.entry(p)?;
    let f = &p.functions[id];
    if p.package.origins[id] != 0 {
        return Err(issue(
            "V001",
            "slot",
            "open the imported module directly to preview its edits",
        ));
    }
    let path = opt.path.as_deref().expect("validated preview path");
    let slot = editor::locate(p, f, path)?;
    let e = slot.expr;
    if Some(editor::snippet(p, e, &f.sig.name.text)) != opt.before {
        return Err(issue("V001", "slot", "the slot differs from --before")
            .in_node(&f.sig.name.text, &e.site));
    }
    Ok((id, e))
}

fn revised_program(
    p: &Program,
    opt: &Options<'_>,
    context: &mut Context,
    expr: &str,
    id: usize,
    e: &Expr,
) -> Outcome<Program> {
    let path = &e.site.path;
    let edit = if p.package.extended() {
        syntax::expression_in(expr.as_bytes(), true)
    } else {
        syntax::single_expression(expr.as_bytes())
    };
    let replacement = edit.inspect_err(|_| {
        context.file = "<expression>".to_string();
        context.source = expr.as_bytes().to_vec();
        context.source_id =
            (expr.len() <= MAX_BYTES).then(|| crate::lang::source_id(&context.source));
    })?;
    let span = e.site.canonical;
    let mut source = p.canonical.clone();
    source.replace_range(span.start..span.end, &replacement);
    context.file = "<preview>".to_string();
    context.source = source.into_bytes();
    context.source_id =
        (context.source.len() <= MAX_BYTES).then(|| crate::lang::source_id(&context.source));
    let revised = check::compile_against(
        &context.source,
        opt.file,
        &mut Default::default(),
        Some(&p.package),
    )?;
    context.source_id = Some(revised.source_id.clone());
    let target = editor::locate(&revised, &revised.functions[id], path)?.expr;
    if target.mode() != e.mode() {
        return Err(issue(
            "T001",
            "slot",
            format!("slot must keep mode {}, found {}", e.mode(), target.mode()),
        )
        .in_node(&p.functions[id].sig.name.text, &target.site));
    }
    if target.ty != e.ty {
        return Err(issue(
            "T001",
            "slot",
            format!("slot must keep type {}, found {}", e.ty, target.ty),
        )
        .in_node(&p.functions[id].sig.name.text, &target.site));
    }
    Ok(revised)
}

fn preview(p: &Program, opt: &Options<'_>, context: &mut Context) -> Outcome<Reply> {
    let (id, e) = validate_slot(p, opt)?;
    let expr = opt.expr.expect("validated expression");
    let f = &p.functions[id];
    let path = &e.site.path;
    let revised =
        match revised_program(p, opt, context, expr, id, e) {
            Ok(revised) => revised,
            Err(error) if opt.json => {
                // The failure site may differ from the edit target. Preserve
                // both so a stale rejection cannot silently break a candidate tie.
                let mut text = error.render(&context.file, &context.source, true);
                text.insert_str(1, &format!(
                r#""base":{},"submitted":{},"requested_symbol":{},"requested_path":{path:?},"#,
                json(&p.source_id), json(expr), json(&f.sig.name.text)
            ));
                return Ok(Reply {
                    text,
                    exit: error.exit_code(),
                });
            }
            Err(error) => return Err(error),
        };
    Ok(Reply::ok(if opt.json {
        format!(
            r#"{{"ok":true,"base":{},"symbol":{},"path":{path:?},"submitted":{},"source":{}}}"#,
            json(&p.source_id),
            json(&f.sig.name.text),
            json(expr),
            json(&revised.canonical)
        )
    } else {
        revised.canonical
    }))
}

// Candidate order must never break a tie. A passing test must have entered
// the selected expression, and exhaustion leaves the comparison unresolved.
fn choose(p: &Program, opt: &Options<'_>) -> Outcome<Reply> {
    let (id, e) = validate_slot(p, opt)?;
    if crate::lang::spelling(&p.functions[id].sig.name.text).starts_with("test_") {
        return Err(usage("choose cannot edit its own tests"));
    }
    // Diagnose a missing or invalid test suite at the original byte ranges.
    suite(p)?;
    let mut passing = 0;
    let mut winner = None;
    let mut verdicts = Vec::new();
    let mut exhausted = false;
    for (i, expr) in opt.candidates.iter().enumerate() {
        let mut ctx = Context::default();
        let verdict = match revised_program(p, opt, &mut ctx, expr, id, e) {
            Ok(candidate) => {
                let mut coverage = eval::Coverage {
                    function: id,
                    path: &e.site.path,
                    reached: false,
                };
                let result = test(&candidate, opt, &ctx, None, Some(&mut coverage))?;
                match result.exit {
                    4 => {
                        exhausted = true;
                        "exhausted"
                    }
                    0 if coverage.reached => {
                        passing += 1;
                        winner =
                            (passing == 1).then_some((i, candidate.source_id, candidate.canonical));
                        "pass"
                    }
                    0 => "uncovered",
                    _ => "failed",
                }
            }
            Err(err)
                if matches!(
                    err.code,
                    "P001" | "T001" | "N001" | "R001" | "S001" | "L001" | "E001" | "E002"
                ) && err.origin.is_none() =>
            {
                err.code
            }
            Err(err) => return Err(err),
        };
        verdicts.push(verdict);
    }
    let list = verdicts
        .iter()
        .map(|s| json(s))
        .collect::<Vec<_>>()
        .join(",");
    if exhausted || passing != 1 {
        let (code, exit, why) = if exhausted {
            ("L001", 4, "incomplete candidate tests")
        } else if passing == 0 {
            ("V002", 1, "no covered candidate passed")
        } else {
            ("V002", 1, "multiple candidates passed")
        };
        return Ok(Reply {
            exit,
            text: if opt.json {
                format!(
                    r#"{{"ok":false,"code":"{code}","stage":"choose","message":{},"verdicts":[{list}]}}"#,
                    json(why)
                )
            } else {
                format!("{code} {why}  {}", verdicts.join(", "))
            },
        });
    }
    let (index, result_id, source) = winner.expect("one covered winner");
    Ok(Reply::ok(if opt.json {
        format!(
            r#"{{"ok":true,"choice":{index},"verdicts":[{list}],"expression":{},"result_id":{},"source":{}}}"#,
            json(opt.candidates[index]),
            json(&result_id),
            json(&source)
        )
    } else {
        source
    }))
}
