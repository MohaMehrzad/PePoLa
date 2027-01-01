mod build;
mod check;
mod cli;
mod codegen;
mod data;
mod editor;
mod eval;
mod eval_data;
mod guide;
mod inputs;
mod lang;
mod module_c;
mod package;
mod repair;
mod report;
mod resolve;
mod resources;
mod syntax;
mod value;

use report::{Outcome, issue};
use std::{
    env,
    io::{self, Write},
    process::ExitCode,
};

fn arguments() -> Outcome<Vec<String>> {
    env::args_os()
        .skip(1)
        .map(|a| {
            a.into_string()
                .map_err(|_| issue("usage", "cli", "expected UTF-8 arguments"))
        })
        .collect()
}

fn main() -> ExitCode {
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("session")) {
        match arguments().and_then(|args| cli::session::serve(&args)) {
            Ok(()) => return ExitCode::SUCCESS,
            Err(e) => {
                let reason = cli::session::terminal_failure(&e);
                let mut out = io::stdout().lock();
                if writeln!(out, "{reason}").and_then(|_| out.flush()).is_err() {
                    return ExitCode::from(5);
                }
                return ExitCode::from(e.exit_code());
            }
        }
    }
    let as_json = env::args_os()
        .skip(1)
        .take_while(|s| s != "--")
        .any(|s| s == "--json");
    let tracing = env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("run"))
        && env::args_os()
            .skip(1)
            .take_while(|s| s != "--")
            .any(|s| s == "--trace");
    let mut context = cli::Context::default();
    let result = arguments().and_then(|args| cli::execute(&args, &mut context));
    let (text, exit) = match result {
        Ok(reply) => (reply.text, reply.exit),
        Err(error) => (
            error.render(&context.file, &context.source, as_json || tracing),
            error.exit_code(),
        ),
    };
    let text = if as_json || (tracing && exit != 0) {
        report::stamp(text, context.source_id.as_deref())
    } else {
        text
    };
    let mut sink: Box<dyn Write> = if exit != 0 && !as_json {
        Box::new(io::stderr().lock())
    } else {
        Box::new(io::stdout().lock())
    };
    let raw_fix = !as_json
        && exit == 0
        && env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("fix"));
    let result = sink
        .write_all(text.as_bytes())
        .and_then(|_| {
            if raw_fix || text.ends_with('\n') {
                Ok(())
            } else {
                sink.write_all(b"\n")
            }
        })
        .and_then(|_| sink.flush());
    if result.is_err() {
        return ExitCode::from(5);
    }
    ExitCode::from(exit)
}

#[cfg(test)]
mod tests;
