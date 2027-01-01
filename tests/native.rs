use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

const TOOL: &str = env!("CARGO_BIN_EXE_pepola");

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "pepola tests {} {}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        let builder = &mut fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(&path).unwrap();
        Self(path)
    }
    fn source(&self, s: &str) {
        fs::write(self.0.join("test.pep"), s).unwrap();
    }
    fn command(&self, args: &[&str]) -> Command {
        let mut c = Command::new(std::env::current_dir().unwrap().join(TOOL));
        c.current_dir(&self.0).args(args);
        c
    }
    fn pep(&self, args: &[&str], code: i32) -> Output {
        let out = self.command(args).output().unwrap();
        assert_eq!(out.status.code(), Some(code), "{args:?} {out:?}");
        out
    }
    fn build(&self, level: &str, name: &str) -> PathBuf {
        let name = format!("{name}{}", std::env::consts::EXE_SUFFIX);
        self.pep(&["build", "test.pep", "-o", &name, "--opt", level], 0);
        self.0.join(name)
    }
    fn compare(&self, bin: &Path, args: &[&str], code: i32) -> String {
        let mut run = vec!["run", "test.pep", "--json"];
        run.extend_from_slice(args);
        let reference = self.pep(&run, code);
        let out = Command::new(bin).arg("--json").args(args).output().unwrap();
        assert_eq!(out.status.code(), Some(code), "{args:?} {out:?}");
        assert!(out.stderr.is_empty());
        let actual = String::from_utf8(out.stdout).unwrap();
        let reference = String::from_utf8(reference.stdout).unwrap();
        if code == 0 {
            assert_eq!(reference, actual, "{args:?}");
        } else {
            // Compare complete scalar fields and numeric arrays. Native errors
            // omit source files and line information and may use shorter prose.
            fn field<'a>(record: &'a str, name: &str) -> &'a str {
                let key = format!("\"{name}\":");
                let (prefix, tail) = record
                    .split_once(&key)
                    .unwrap_or_else(|| panic!("missing {key} in {record}"));
                assert!(prefix.ends_with(['{', ',']) && !tail.contains(&key));
                let end = if tail.starts_with('[') {
                    tail.find(']').unwrap() + 1
                } else {
                    tail.find([',', '}']).unwrap()
                };
                assert!(tail[end..].starts_with([',', '}']));
                &tail[..end]
            }
            let common = ["v", "tool_version", "source_id", "ok", "code", "stage"];
            let eval: &[&str] = if matches!(code, 3 | 4) {
                &["symbol", "path", "span", "source_span", "steps"]
            } else {
                &[]
            };
            let mut fields: Vec<_> = common
                .iter()
                .chain(eval)
                .map(|key| format!("\"{key}\":{}", field(&reference, key)))
                .collect();
            if code == 2 {
                // Both native readers end an argument error with a plain,
                // nonempty description. Its wording can differ from Rust's.
                let (_, suffix) = actual.split_once(",\"message\":\"").unwrap();
                let message = suffix.strip_suffix("\"}\n").unwrap();
                assert!(!message.is_empty() && !message.contains(['"', '\\', '\n', '\r']));
                fields.push(format!("\"message\":\"{message}\""));
            }
            assert_eq!(format!("{{{}}}\n", fields.join(",")), actual, "{args:?}");
        }
        actual
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn vector_length_rounds_once_across_ties_and_overflow() {
    let work = Scratch::new();
    work.source("module demo\nuse geometry\nfn main(v:vec3)->f32!{}=length(v)");
    for level in ["0", "2"] {
        let bin = work.build(level, &format!("length{level}"));
        for (vector, status, expected) in [
            ("vec3(3.4028235e38,1.0e35,0.0)", 3, "trap.nonfinite"),
            ("vec3(-8.0e34,0.0,3.4028235e38)", 0, "3.40282347e38"),
            ("vec3(2.72225918e38,2.04169367e38,0.0)", 0, "3.40282347e38"),
            ("vec3(12000003.0,16000004.0,0.0)", 0, "2.0000004e7"),
            ("vec3(1.0e-45,-16000004.0,12000003.0)", 0, "2.0000006e7"),
            ("vec3(12000009.0,0.0,16000012.0)", 0, "2.0000016e7"),
            ("vec3(1.0e-45,-1.0e-45,1.0e-45)", 0, "2.80259693e-45"),
            ("vec3(-0.0,0.0,0.0)", 0, "0.0"),
        ] {
            let result = work.compare(&bin, &["--", vector], status);
            assert!(
                result.contains(&format!("\"{expected}\"")),
                "{vector} {result}"
            );
            assert!(result.contains("\"steps\":9"), "{result}");
            assert!(
                work.compare(&bin, &["--fuel", "8", "--", vector], 4)
                    .contains("L001")
            );
        }
    }
}

#[test]
fn compiled_values_errors_and_work_agree_at_both_optimization_levels() {
    let work = Scratch::new();
    work.source("fn main(n:u32,d:u32)->result(option(u32),u8)!{}=if(eq(n,0),ok(none),if(eq(d,0),err(u8(1)),ok(some(calc(n,d)))))\nfn calc(n:u32,d:u32)->u32!{}=div(mul(n,2),d)");
    for level in ["0", "2"] {
        let bin = work.build(level, &format!("standalone {level}"));
        for (args, code, expected) in [
            (&["0", "0"][..], 0, "ok(none)"),
            (&["4294967295", "0"], 0, "err(u8(1))"),
            (&["10", "3"], 0, "ok(some(6))"),
            (&["4294967295", "1"], 3, "trap.overflow"),
            (&["0", "0", "--fuel", "0"], 4, "L001"),
            (&["10", "3", "--fuel", "10"], 4, "L001"),
            (&["10", "3", "--fuel", "4294967295"], 0, "ok(some(6))"),
        ] {
            assert!(work.compare(&bin, args, code).contains(expected));
        }
        for args in [
            &["0", "1", "2"][..],
            &["4294967296", "1"],
            &["01", "1"],
            &[],
            &["--fuel", "01"],
        ] {
            let result = Command::new(&bin)
                .arg("--json")
                .args(args)
                .output()
                .unwrap();
            assert_eq!(result.status.code(), Some(2));
        }
    }
}

#[test]
fn compiled_unselected_branches_and_strict_calls_preserve_first_trap() {
    let work = Scratch::new();
    work.source(
        "fn main(t:bool)->u32!{}=if(t,add(sub(0,1),div(1,0)),fold(2,i,a,0,div(a,sub(1,i))))",
    );
    for level in ["0", "2"] {
        let bin = work.build(level, level);
        for (arg, steps, kind) in [
            ("true", 6, "trap.overflow"),
            ("false", 15, "trap.divide_zero"),
        ] {
            let one_short = (steps - 1).to_string();
            let full = steps.to_string();
            assert!(
                work.compare(&bin, &[arg, "--fuel", &one_short], 4)
                    .contains("L001")
            );
            assert!(
                work.compare(&bin, &[arg, "--fuel", &full], 3)
                    .contains(kind)
            );
        }
    }
}

#[test]
fn freestanding_abi_validates_tags_and_allows_descriptor_reuse() {
    let work = Scratch::new();
    let ty = "result(option(array(u8,3)),result(u8,bool))";
    work.source(&format!("fn main(x:{ty})->{ty}!{{}}=x"));
    let c = work.pep(&["emit-c", "test.pep"], 0).stdout;
    assert_eq!(c, work.pep(&["emit-c", "test.pep"], 0).stdout);
    assert!(!String::from_utf8_lossy(&c).contains("stdio.h"));
    fs::write(work.0.join("generated.c"), c).unwrap();
    let root = std::env::current_dir()
        .unwrap()
        .join(env!("CARGO_MANIFEST_DIR"));
    for opt in ["-O0", "-O2"] {
        let mut compiler = if cfg!(windows) {
            let mut cc = Command::new(
                std::env::var_os("ZIG")
                    .filter(|p| !p.is_empty())
                    .unwrap_or_else(|| "zig".into()),
            );
            cc.arg("cc");
            cc
        } else {
            Command::new("cc")
        };
        let file = format!("abi{}", std::env::consts::EXE_SUFFIX);
        let built = compiler
            .current_dir(&work.0)
            .args([
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic",
                opt,
                "-I",
            ])
            .arg(root.join("native"))
            .arg(root.join("tests/abi.c"))
            .args(["generated.c", "-o", &file])
            .output()
            .unwrap();
        assert!(built.status.success(), "{built:?}");
        let test = Command::new(work.0.join(&file)).output().unwrap();
        assert!(test.status.success(), "{test:?}");
    }
}

#[test]
fn reachable_limits_are_distinct_from_language_rejection() {
    let work = Scratch::new();
    let mut source = "fn main()->u32!{}=7\n".to_string();
    for i in 0..128 {
        source.push_str(&format!("fn f{i}()->u32!{{}}=f{}()\n", i + 1));
    }
    source.push_str("fn f128()->u32!{}=1");
    work.source(&source);
    work.pep(&["check", "test.pep"], 0);
    work.pep(&["check", "test.pep", "--native"], 0);
    work.pep(&["check", "test.pep", "--native", "--entry", "f0"], 4);
    work.pep(&["check", "test.pep", "--native", "--entry", "f1"], 0);
    work.pep(&["emit-c", "test.pep"], 0);
    work.pep(&["emit-c", "test.pep", "--entry", "f1"], 0);
    let out = work.pep(&["emit-c", "test.pep", "--entry", "f0", "--json"], 4);
    assert!(String::from_utf8_lossy(&out.stdout).contains("call depth 129"));
    let mut expr = "1".to_string();
    for _ in 0..12 {
        expr = format!("add({expr},{expr})");
    }
    work.source(&format!("fn main()->u32!{{}}={expr}"));
    assert_eq!(work.pep(&["run", "test.pep"], 0).stdout, b"4096\n");
    let out = work.pep(&["build", "test.pep", "-o", "bad", "--json"], 4);
    assert!(String::from_utf8_lossy(&out.stdout).contains("reachable nodes"));
    assert!(!work.0.join("bad").exists());
}

#[test]
fn no_overwrites_or_partial_publication() {
    let work = Scratch::new();
    let source = include_str!("../examples/previous.pep");
    work.source(source);
    work.pep(&["build", "test.pep", "-o", "test.pep"], 5);
    assert_eq!(fs::read_to_string(work.0.join("test.pep")).unwrap(), source);
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink("absent", work.0.join("dangling")).unwrap();
        work.pep(&["build", "test.pep", "-o", "dangling"], 5);
        assert!(work.0.join("dangling").is_symlink());
        assert!(!work.0.join("absent").exists());
    }
    for bad in ["ended/.", "ended\\."] {
        work.pep(&["build", "test.pep", "-o", bad, "--json"], 2);
        assert!(!work.0.join("ended").exists());
    }
    let file = format!("out; echo never{}", std::env::consts::EXE_SUFFIX);
    let args = ["build", "test.pep", "-o", &file, "--json"];
    let failed = work
        .command(&args)
        .env_remove("ZIG")
        .env("PATH", &work.0)
        .output()
        .unwrap();
    assert_eq!(failed.status.code(), Some(5));
    assert!(!work.0.join(args[3]).exists());
    let command = || {
        work.command(&args)
            .stdout(std::process::Stdio::piped())
            .spawn()
            .unwrap()
    };
    let a = command();
    let b = command();
    let mut codes = [
        a.wait_with_output().unwrap().status.code().unwrap(),
        b.wait_with_output().unwrap().status.code().unwrap(),
    ];
    codes.sort();
    assert_eq!(codes, [0, 5]);
    assert!(
        work.compare(&work.0.join(args[3]), &["8"], 0)
            .contains("some(7)")
    );
    assert!(!work.0.join("out").exists());
    for item in fs::read_dir(&work.0).unwrap() {
        assert!(
            !item
                .unwrap()
                .file_name()
                .to_string_lossy()
                .starts_with(".pepola-")
        );
    }
}

#[cfg(unix)]
#[test]
fn malformed_command_line_encoding_precedes_typed_input_validation() {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;
    let work = Scratch::new();
    for (name, source) in [
        ("plain", "fn main(n:u32)->u32!{}=n"),
        ("named", "module echo\nfn main(t:text)->text!{}=t"),
    ] {
        work.source(source);
        let bin = work.build("2", name);
        for bad in [
            b"\xff".as_slice(),
            b"\xf0\x80\x80\x80",
            b"\xc0\x80",
            b"\xed\xa0\x80",
            b"\xf4\x90\x80\x80",
            b"\xe2\x82",
            b"\x80",
        ] {
            let arg = OsStr::from_bytes(bad);
            for mut cli in [work.command(&["run", "test.pep"]), Command::new(&bin)] {
                let output = cli.arg(arg).arg("--json").output().unwrap();
                assert_eq!(output.status.code(), Some(2));
                assert!(output.stderr.is_empty());
                assert!(
                    String::from_utf8(output.stdout)
                        .unwrap()
                        .contains(r#""code":"usage","stage":"cli""#)
                );
            }
        }
        if name == "named" {
            work.compare(
                &bin,
                &["\"\u{7f}\u{80}\u{7ff}\u{800}\u{d7ff}\u{e000}\u{ffff}\u{10000}\u{10ffff}\""],
                0,
            );
            work.compare(&bin, &["\"bad\\x\""], 2);
        }
    }
}

#[cfg(unix)]
#[test]
fn broken_stdout_is_a_host_error_in_both_execution_paths() {
    let work = Scratch::new();
    for (name, source) in [
        ("plain", "fn main()->u32!{}=42"),
        ("named", "module named\nfn main()->text!{}=\"hello\""),
    ] {
        work.source(source);
        let bin = work.build("2", name);
        work.compare(&bin, &[], 0);
        for (route, mut cli) in execution_paths(&work, &bin) {
            let status = cli.arg("--json").stdout(closed_pipe()).status().unwrap();
            assert_eq!(status.code(), Some(5), "{name} {route} stdout: {status}");
        }
    }
}

#[cfg(unix)]
fn execution_paths(work: &Scratch, bin: &Path) -> [(&'static str, Command); 2] {
    [
        ("interpreter", work.command(&["run", "test.pep"])),
        ("native", Command::new(bin)),
    ]
}

#[cfg(unix)]
fn closed_pipe() -> std::io::PipeWriter {
    use std::io::{self, ErrorKind, Write};

    // On macOS a parallel spawn can inherit the reader between pipe() and
    // close-on-exec setup. Prove the fixture is broken before launching the
    // program. Only discard writable fixtures, never retry a child result.
    const MAX_SETUP_ATTEMPTS: usize = 16;
    for _ in 0..MAX_SETUP_ATTEMPTS {
        let (reader, mut writer) = io::pipe().unwrap();
        drop(reader);
        match writer.write_all(b"x") {
            Err(e) if e.kind() == ErrorKind::BrokenPipe => return writer,
            Err(e) => panic!("unexpected pipe setup error: {e}"),
            Ok(()) => continue,
        }
    }
    panic!("pipe still had a reader after {MAX_SETUP_ATTEMPTS} setup attempts")
}

#[test]
fn imported_native_limits_point_to_the_dependency_on_disk() {
    let work = Scratch::new();
    work.source("module app\nuse chain\nfn main()->u32!{}=link0()\n");
    let path = work.0.join("chain.pep");
    let mut chain = "module chain\n".to_owned();
    for i in 0..128 {
        chain += &format!("fn link{i}()->u32!{{}}=link{}()\n", i + 1);
    }
    chain += "fn link128()->u32!{}=1\n";
    fs::write(&path, chain).unwrap();
    let reply = String::from_utf8(work.pep(&["emit-c", "test.pep", "--json"], 4).stdout).unwrap();
    for field in [
        r#""code":"L001""#,
        r#""stage":"native""#,
        r#""file":"chain.pep""#,
        r#""symbol":"link0""#,
        r#""line":2"#,
    ] {
        assert!(reply.contains(field), "{reply}");
    }
    let block = format!("seq({})", ["unit"; 64].join(","));
    let chain = format!(
        "module chain\nfn link0()->u32!{{}}=seq({},1)\n",
        vec![block; 63].join(",")
    );
    fs::write(&path, chain).unwrap();
    let reply = String::from_utf8(
        work.pep(&["build", "test.pep", "-o", "unused", "--json"], 4)
            .stdout,
    )
    .unwrap();
    assert!(
        reply.contains("reachable nodes")
            && reply.contains("chain.pep")
            && reply.contains("\"line\":2"),
        "{reply}"
    );
    assert!(!work.0.join("unused").exists());
}

#[test]
fn external_constructor_spacing_agrees_in_both_backends() {
    let work = Scratch::new();
    for (name, decl, ty, good, bad) in [
        (
            "anonymous",
            "",
            "result(option(u8),u32)",
            "ok ( some ( u8 ( 5 ) ) )",
            "ok (some (u8 5))",
        ),
        (
            "wrapped",
            "module m\n",
            "list(result(i32,unit),2)",
            "list (ok (i32 ( -5 )),err ( unit ))",
            "list (ok(i32 -5),err(unit))",
        ),
    ] {
        work.source(&format!("{decl}fn main(x:{ty})->{ty}!{{}}=x"));
        let bin = work.build("2", name);
        work.compare(&bin, &[good], 0);
        work.compare(&bin, &[bad], 2);
    }
}

#[test]
fn separate_modules_keep_types_and_tests_distinct_in_native_code() {
    let work = Scratch::new();
    work.source("module demo\nuse red\nuse blue\nfn main()->u32!{}=add(red_value(),blue_value())");
    for (unit, n) in [("red", 7), ("blue", 12)] {
        fs::write(work.0.join(format!("{unit}.pep")),format!("module {unit}\nstruct state(x:u32)\nfn helper()->state!{{}}=state({n})\nfn {unit}_value()->u32!{{}}=field(helper(),x)\nfn test_ok()->bool!{{}}=eq({unit}_value(),{n})")).unwrap();
    }
    let result = work.pep(&["test", "test.pep", "--json"], 0);
    for name in ["red::test_ok", "blue::test_ok"] {
        assert!(String::from_utf8_lossy(&result.stdout).contains(name));
    }
    for opt in ["0", "2"] {
        let bin = work.build(opt, opt);
        assert!(work.compare(&bin, &[], 0).contains(r#""value":"19""#));
        work.compare(&bin, &["--fuel", "3"], 4);
    }
}

#[cfg(unix)]
#[test]
fn closed_diagnostic_pipes_return_host_errors() {
    let work = Scratch::new();
    assert_eq!(
        work.command(&["session", "-"])
            .stdout(closed_pipe())
            .status()
            .unwrap()
            .code(),
        Some(5),
        "session stdout"
    );
    for (name, source) in [
        ("k", "fn main()->u32!{}=div(1,0)"),
        ("m", "module m\nfn main()->u32!{}=div(1,0)"),
    ] {
        work.source(source);
        let bin = work.build("2", name);
        for (route, mut cli) in execution_paths(&work, &bin) {
            let status = cli.stderr(closed_pipe()).status().unwrap();
            assert_eq!(status.code(), Some(5), "{name} {route} stderr: {status}");
        }
    }
}
