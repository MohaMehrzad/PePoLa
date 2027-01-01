//! One open checkout per session. Requests are tab-separated CLI tokens.
//! Each response is independently stamped JSON and flushed before the next read.
use super::*;
use std::io::BufRead;

#[derive(Default)]
pub(super) struct Reuse {
    pub artifact: build::Artifact,
    pub binary: bool,
    pub passed: Vec<Option<u32>>,
    pub tests: usize,
}

#[derive(Default)]
struct Session {
    compiler: check::Incremental,
    cache: Reuse,
}

impl Session {
    fn request(&mut self, entry: &str, line: &str, ctx: &mut Context) -> Outcome<Reply> {
        self.cache.binary = false;
        self.cache.tests = 0;
        self.compiler.parse.reused = 0;
        self.compiler.reused = 0;
        let mut args = line.split('\t');
        let command = args.next().unwrap_or_default();
        if !matches!(command, "check" | "test" | "build" | "run" | "inspect") {
            return Err(usage("expected check, test, run, inspect, build or quit"));
        }
        let resolved = entry_path(entry);
        let file = resolved.as_str();
        let mut tokens = vec![command.to_owned(), ".".to_owned()];
        tokens.extend(args.map(str::to_owned));
        let mut opt = Options::parse(&tokens)?;
        opt.file = file;
        opt.json = true;
        if opt.stdin {
            return Err(usage("--stdin requires a standalone run"));
        }
        if opt.trace {
            return Err(usage("run --trace in a standalone process"));
        }
        if opt.resource_trace {
            return Err(usage("run --resource-trace in a standalone process"));
        }
        read(ctx, file, true)?;
        let dirty = self.compiler.update(&ctx.source, file)?;
        let p = &self
            .compiler
            .previous
            .as_ref()
            .expect("successful compilation")
            .program;
        ctx.source_id = Some(p.source_id.clone());
        self.cache.passed.resize(dirty.len(), None);
        for (cell, changed) in self.cache.passed.iter_mut().zip(dirty) {
            if changed {
                *cell = None;
            }
        }
        dispatch(p, &opt, ctx, Some(&mut self.cache))
    }

    fn line(&mut self, file: &str, raw: &str) -> String {
        let mut ctx = Context::default();
        let (body, code) = match self.request(file, raw, &mut ctx) {
            Ok(r) => (r.text, r.exit),
            Err(err) => (err.render(&ctx.file, &ctx.source, true), err.exit_code()),
        };
        self.envelope(body, code, ctx.source_id.as_deref())
    }

    fn envelope(&self, mut body: String, code: u8, source_id: Option<&str>) -> String {
        let prefix = format!(
            r#""exit":{code},"reused":{{"parsed":{},"checked":{},"tests":{},"binary":{}}},"#,
            self.compiler.parse.reused, self.compiler.reused, self.cache.tests, self.cache.binary
        );
        body.insert_str(1, &prefix);
        crate::report::stamp(body, source_id)
    }
}

// A framing or startup failure has no checked file and must never inherit
// counters or the source identity from the last completed request.
pub fn terminal_failure(error: &crate::report::Diagnostic) -> String {
    Session::default().envelope(error.render("", &[], true), error.exit_code(), None)
}

pub fn serve(args: &[String]) -> Outcome<()> {
    let file = Options::parse(args)?.file;
    if file == "-" {
        return Err(usage("session requires a file or package directory"));
    }
    let mut session = Session::default();
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut buf = Vec::new();
    loop {
        buf.clear();
        let count = input
            .by_ref()
            .take((MAX_BYTES + 2) as u64)
            .read_until(b'\n', &mut buf)
            .map_err(io_error)?;
        if count == 0 {
            break;
        }
        if buf.last() == Some(&b'\n') {
            buf.pop();
            if buf.last() == Some(&b'\r') {
                buf.pop();
            }
        }
        if buf.len() > MAX_BYTES {
            return Err(usage("session request exceeds 65535 bytes"));
        }
        let line =
            std::str::from_utf8(&buf).map_err(|_| usage("session requests must be UTF-8"))?;
        if line == "quit" {
            break;
        }
        let response = session.line(file, line);
        writeln!(output, "{response}")
            .and_then(|_| output.flush())
            .map_err(io_error)?;
    }
    Ok(())
}
