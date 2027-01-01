use std::io::Write;
use std::process::{Command, Output, Stdio};

const TOOL: &str = env!("CARGO_BIN_EXE_pepola");
const PREVIOUS: &str = include_str!("../examples/previous.pep");
const CORE: &str = include_str!("../examples/core.pep");

fn pipe(args: &[&str], source: &[u8], expected: i32) -> Output {
    let mut child = Command::new(TOOL)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    if let Err(err) = child.stdin.take().unwrap().write_all(source) {
        assert_eq!(
            err.kind(),
            std::io::ErrorKind::BrokenPipe,
            "{args:?}: {err}"
        );
    }
    let out = child.wait_with_output().unwrap();
    assert_eq!(out.status.code(), Some(expected), "{args:?}: {out:?}");
    out
}

fn json(args: &[&str], src: &str, exit: i32) -> String {
    let mut argv = args.to_vec();
    argv.push("--json");
    let out = pipe(&argv, src.as_bytes(), exit);
    assert!(out.stderr.is_empty(), "unexpected stderr: {out:?}");
    let text = String::from_utf8(out.stdout).unwrap();
    assert_eq!(text.lines().count(), 1, "{text}");
    assert!(text.starts_with(r#"{"v":1,"tool_version":"#));
    text
}

#[test]
fn stdin_formatter_checker_and_usage_errors() {
    let noisy = PREVIOUS.replace("!{}", " ! { } ").replace("->", " -> ");
    assert_eq!(
        pipe(&["fmt", "-"], noisy.as_bytes(), 0).stdout,
        PREVIOUS.as_bytes()
    );
    assert!(json(&["fmt", "-", "--check"], &noisy, 1).contains("FMT001"));
    assert!(json(&["fmt", "-", "--check"], PREVIOUS, 0).contains("\"ok\":true"));
    assert!(json(&["check", "-"], PREVIOUS, 0).contains("\"bytes\":67"));
    assert!(
        json(&["check", "-"], "fn f()->u32!{}=\r\n  false", 1).contains(r#""line":2,"column":3"#)
    );
    for args in [
        &["run", "-", "--fuel", "-1"][..],
        &["run", "-", "--fuel", "01"],
        &["check", "-", "--trace"],
        &["run", "-", "--entry", "a"],
        &["run", "-", "--entry", "f", "--entry", "f"],
        &["build", "-"],
        &["run", "-", "--json"],
        &["test", "-"],
        &["inspect", "-", "--path", "[-1]"],
    ] {
        assert!(json(args, PREVIOUS, 2).contains("usage"));
    }
    for arg in ["-1", "+1", "01", "1.0", "0x1", "4294967296", "NaN", "0\n2"] {
        let out = pipe(&["run", "-", "--json", "--", arg], PREVIOUS.as_bytes(), 2);
        assert!(
            String::from_utf8(out.stdout)
                .unwrap()
                .contains("\"code\":\"input\"")
        );
    }
    let out = pipe(&["check", "-", "--json"], &[b' '; 65536], 4);
    assert!(String::from_utf8(out.stdout).unwrap().contains("L001"));
    assert!(json(&["run", "-", "42"], PREVIOUS, 0).contains(r#""value":"some(41)","steps":8"#));
    assert!(
        json(&["run", "-", "--entry", "total", "[2,0,255,1]"], CORE, 0)
            .contains(r#""value":"258","steps":36"#)
    );
}

#[test]
fn inspect_slot_exposes_only_lexically_visible_values() {
    let inspect = |path: &str, code| {
        json(
            &["inspect", "-", "--entry", "total", "--path", path],
            CORE,
            code,
        )
    };
    assert!(
        inspect("[4, 3, 1, 0]", 0)
            .contains(r#""inputs":{"data":"array(u8,4)","i":"u32","a":"u32","b":"u8"}"#)
    );
    assert!(
        inspect("[4, 1]", 0).contains(r#""inputs":{"data":"array(u8,4)","i":"u32","a":"u32"}"#)
    );
    assert!(inspect("[3]", 0).contains(r#""inputs":{"data":"array(u8,4)"}"#));
    for path in ["[1]", "[2]", "[4,2]", "[5]"] {
        assert!(inspect(path, 1).contains("V001"));
    }
    let byte = "fn f()->u8!{}=u8(7)";
    assert!(json(&["inspect", "-", "--entry", "f"], byte, 0).contains("\"head\":\"u8(7)\""));
    assert!(json(&["inspect", "-", "--path", "[0]"], byte, 1).contains("V001"));
    assert!(json(&["inspect", "-", "--path", "[]"], byte, 0).contains(r#""before":"u8(7)""#));
    assert!(
        json(&["inspect", "-", "--path", "[0,0]"], PREVIOUS, 0).contains("\"mode\":\"synthesize\"")
    );
}

#[test]
fn preview_repair_is_exact_and_stale_or_injected_edits_fail() {
    let old = PREVIOUS.replace("eq(n,0)", "eq(n,1)");
    let args = [
        "preview", "-", "--path", "[0,1]", "--before", "1", "--expr", "0",
    ];
    let failure = json(&["run", "-", "0"], &old, 3);
    assert!(failure.contains("trap.overflow") && failure.contains("\"span\":[56,64]"));
    assert_eq!(pipe(&args, old.as_bytes(), 0).stdout, PREVIOUS.as_bytes());
    assert!(json(&args, PREVIOUS, 1).contains("V001"));
    assert!(
        json(
            &[
                "preview", "-", "--path", "[0,1]", "--before", "1", "--expr", "0", "--base",
                "stale"
            ],
            &old,
            1
        )
        .contains("V001")
    );
    for (new, code) in [
        ("0 fn added()->u32!{}=1", "P001"),
        ("0)", "P001"),
        ("true", "T001"),
        ("previous(n)", "N001"),
    ] {
        let mut edit = args;
        edit[7] = new;
        assert!(json(&edit, &old, 1).contains(code));
    }
    let source = "fn f()->unit!{}=let(x,0,unit)";
    let edit = [
        "preview", "-", "--path", "[1]", "--before", "0", "--expr", "true",
    ];
    // The surrounding declaration would still type-check with a bool.
    assert!(json(&edit, source, 1).contains("slot must keep type u32"));
}

#[test]
fn test_driver_reports_pass_failure_and_interruption() {
    assert!(json(&["test", "-"], CORE, 0).contains("\"failed\":0"));
    let suite = "fn test_no()->bool!{}=false fn test_fault()->bool!{}=helper() fn helper()->bool!{}=eq(0,div(1,0)) fn test_good()->bool!{}=true";
    let done = json(&["test", "-"], suite, 1);
    assert!(
        done.contains("trap.divide_zero")
            && done.contains("\"failed\":2")
            && done.contains("test_good")
    );
    let partial = json(&["test", "-", "--fuel", "2"], suite, 4);
    for field in [
        "test_no",
        "\"failed\":1",
        "\"complete\":false",
        "\"steps\":2",
        "\"interrupted\":\"test_fault\"",
        "\"unstarted\":1",
        "\"symbol\":\"helper\"",
        "L001",
    ] {
        assert!(partial.contains(field), "{partial}");
    }
    let invalid = "fn test_good()->bool!{}=true fn test_bad(x:u32)->bool!{}=true";
    for fuel in ["0", "100"] {
        assert!(json(&["test", "-", "--fuel", fuel], invalid, 2).contains("test_bad"));
    }
}

#[test]
fn bounded_trace_distinguishes_occurrences_and_keeps_diagnostics_structured() {
    let source = b"fn main()->u32!{}=fold(2,i,a,0,div(a,sub(1,i)))";
    for (fuel, exit, code) in [("12", 4, "L001"), ("13", 3, "trap.divide_zero")] {
        let out = pipe(&["run", "-", "--trace", "--fuel", fuel], source, exit);
        assert!(out.stdout.is_empty());
        let trace = String::from_utf8(out.stderr).unwrap();
        assert!(
            trace
                .lines()
                .all(|s| s.starts_with('{') && s.ends_with('}'))
        );
        assert!(trace.contains("\"index\":1"));
        assert!(trace.lines().last().unwrap().contains(code));
    }
    let out = pipe(&["run", "-", "--trace", "--json"], source, 3);
    assert_eq!(String::from_utf8(out.stdout).unwrap().lines().count(), 1);
    let events = String::from_utf8(out.stderr).unwrap();
    assert_eq!(events.lines().count(), 15);
    for bad in [&b"fn bad"[..], PREVIOUS.as_bytes()] {
        let out = pipe(
            &["run", "-", "--trace"],
            bad,
            if bad.len() == 6 { 1 } else { 2 },
        );
        assert!(out.stderr.starts_with(b"{\"v\":1,"));
    }
}

#[test]
fn traces_mark_call_sites_and_actual_branch_positions_with_no_extra_fuel() {
    let args = [
        "run", "-", "--entry", "fallback", "9", "0", "--fuel", "11", "--json",
    ];
    let regular = pipe(&args, CORE.as_bytes(), 0);
    let mut traced = args.to_vec();
    traced.push("--trace");
    let out = pipe(&traced, CORE.as_bytes(), 0);
    assert_eq!(regular.stdout, out.stdout);
    let text = String::from_utf8(out.stderr).unwrap();
    let events = text
        .lines()
        .filter(|line| !line.contains(r#""event":"enter""#))
        .collect::<Vec<_>>();
    assert_eq!(events.len(), 4);
    assert!(events[0].contains(r#""event":"call","callee":"quotient""#));
    assert!(events[1].contains(r#""event":"branch","argument":1"#));
    assert!(events[2].contains(r#""event":"return","callee":"quotient""#));
    assert!(events[3].contains(r#""event":"branch","argument":4"#));
}

#[test]
fn local_reference_and_repairs_recheck_the_whole_candidate() {
    let doc = json(&["doc", "borrow"], "", 0);
    assert!(doc.contains("borrow(buf,view,body)") && doc.contains("The owner is locked"));
    let result = json(&["doc", "geometry"], "", 0);
    assert!(result.contains("fn dot(") && result.contains("struct vec3("));
    assert!(json(&["doc", "unknown"], "", 2).contains("\"code\":\"input\""));
    for (source, after) in [
        ("fn main()->u32!{}=ad(1,2)", "add(1,2)"),
        ("fn main()->u8!{}=42", "u8(42)"),
        ("module m\nfn main()->f32!{}=42", "to_f32(42)"),
        ("fn main()->u32!{}=add(19,23", "add(19,23)"),
        ("fn main(points:u32)->u32!{}=ponits", "points"),
    ] {
        let error = json(&["check", "-"], source, 1);
        assert!(
            error.contains("\"suggestions\":[{") && error.contains("\"checked\":true"),
            "{error}"
        );
        let fix = pipe(&["fix", "-"], source.as_bytes(), 0).stdout;
        let candidate = std::str::from_utf8(&fix).unwrap();
        assert!(candidate.contains(after), "{candidate}");
        assert!(json(&["check", "-"], candidate, 0).contains("\"ok\":true"));
    }
    let ambiguous = "fn main(cat:u32,cut:u32)->u32!{}=cot";
    let err = json(&["fix", "-"], ambiguous, 1);
    assert_eq!(err.matches("\"checked\":true").count(), 2);
    assert!(!json(&["fix", "-"], "fn main()->u8!{}=300", 1).contains("suggestions"));
    assert!(!json(&["fix", "-"], "fn main()->u32!{}=ad(20,true)", 1).contains("suggestions"));
}

#[test]
fn agent_context_distinguishes_mutation_and_ownership() {
    let var = json(
        &["inspect", "-", "--path", "[2,2]", "--entry", "main"],
        include_str!("../examples/counter.pep"),
        0,
    );
    assert!(var.contains(r#""n":"i32""#) && var.contains(r#""n":{"access":"var""#));
    let buf = json(
        &["inspect", "-", "--entry", "replace", "--path", "[2,1,2]"],
        include_str!("../examples/buffer.pep"),
        0,
    );
    assert!(buf.contains(r#""buf":{"access":"locked""#) && buf.contains(r#""v":{"access":"edit""#));
    let moved = json(
        &["inspect", "-", "--path", "[2,2]"],
        "module m\nfn main()->u32!{}=own(buf,list(1),let(xs,freeze(buf),len(xs)))",
        0,
    );
    assert!(moved.contains(r#""buf":{"access":"moved""#));
    let atom = json(
        &["inspect", "-", "--entry", "main"],
        r#"module m
fn main()->text!{}="a(b""#,
        0,
    );
    assert!(atom.contains(r#""head":"\"a(b\"""#));
}

#[test]
fn typed_module_input_is_data_only_and_round_trips() {
    let src = "module sample\nstruct entry(v:list(i32,2),name:text)\nfn main(x:entry)->entry!{}=x";
    let value = r#"entry(list(i32(-1),i32(2)),"hello,🌎")"#;
    let output = pipe(&["run", "-", value], src.as_bytes(), 0);
    assert_eq!(
        std::str::from_utf8(&output.stdout).unwrap().trim_end(),
        value
    );
    for invalid in [
        r#"entry(list(-1,2),concat("hello","!"))"#,
        r#"entry(list(-1,2),"a")junk"#,
        r#"entry(list(-1),"a")"#,
        r#"entry(list(-1,2147483648),"a")"#,
        r#"entry(list(-1,0),"\x")"#,
    ] {
        assert!(json(&["run", "-", invalid], src, 2).contains("\"code\":\"input\""));
    }
}

#[test]
fn module_preview_validates_ownership_and_does_not_accept_declarations() {
    let src = "module m\nfn main()->u32!{}=own(buf,list(7),borrow(buf,v,len(v)))";
    let args = [
        "preview", "-", "--path", "[2,2]", "--before", "len(v)", "--expr",
    ];
    for (expr, code) in [
        ("len(freeze(buf))", "R001"),
        ("7)fn other()->u32!{}=1", "P001"),
    ] {
        let mut request = args.to_vec();
        request.push(expr);
        assert!(json(&request, src, 1).contains(code));
    }
}

#[test]
fn fix_preserves_missing_newline_and_byte_limit() {
    let mut full = b"fn main()->u32!{}=0".to_vec();
    full.resize(65535, b' ');
    assert_eq!(pipe(&["fix", "-"], &full, 0).stdout, full);
    let mut one_short = b"fn main()->u32!{}=ad(1,2)".to_vec();
    one_short.resize(65534, b' ');
    let fixed = pipe(&["fix", "-"], &one_short, 0).stdout;
    assert_eq!(fixed.len(), 65535);
    pipe(&["check", "-"], &fixed, 0);
}

#[test]
fn test_guidance_never_chooses_by_order_or_partial_evidence() {
    let good = "fn main()->u32!{}=0\nfn test_answer()->bool!{}=eq(main(),42)\n";
    let choose = |src: &str, a: &str, b: &str, budget: &str, status: i32| {
        json(
            &[
                "choose",
                "-",
                "--path",
                "[]",
                "--before",
                "0",
                "--candidate",
                a,
                "--candidate",
                b,
                "--fuel",
                budget,
            ],
            src,
            status,
        )
    };
    for (a, b, result) in [
        ("7", "42", 1),
        ("42", "7", 0),
        ("true", "42", 1),
        ("42", "div(1,0)", 0),
    ] {
        let row = choose(good, a, b, "100", 0);
        assert!(
            row.contains(&format!("\"choice\":{result}")) && row.contains("\"expression\":\"42\"")
        );
    }
    assert!(choose(good, "42", "add(41,1)", "100", 1).contains("multiple candidates passed"));
    assert!(choose(good, "20", "41", "100", 1).contains("no covered candidate passed"));
    assert!(choose(good, "42", "add(41,1)", "4", 4).contains("\"exhausted\""));
    let unrelated = "fn main()->u32!{}=0\nfn test_other()->bool!{}=true\n";
    assert!(choose(unrelated, "42", "true", "100", 1).contains("\"uncovered\""));
    assert!(choose("fn main()->u32!{}=0", "42", "7", "100", 2).contains("no test_"));
    let protected = json(
        &[
            "choose",
            "-",
            "--entry",
            "test_answer",
            "--path",
            "[]",
            "--before",
            "eq(main(),42)",
            "--candidate",
            "true",
            "--candidate",
            "false",
        ],
        good,
        2,
    );
    assert!(protected.contains("cannot edit its own tests"));
}

#[test]
fn imported_inspection_identifies_the_original_file() {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/examples/scene");
    let valid = json(
        &["inspect", path, "--entry", "advance", "--path", "[0]"],
        "",
        0,
    );
    let bad = json(
        &["inspect", path, "--entry", "advance", "--path", "[99]"],
        "",
        1,
    );
    assert!(valid.contains("motion.pep") && valid.contains("\"module\":\"motion\""));
    assert!(bad.contains("motion.pep") && bad.contains("\"line\":5,"));
}

#[test]
fn repair_includes_constant_names_and_does_not_break_ties() {
    let src = "fn main(tree:bool)->bool!{}=trve\nfn test_true()->bool!{}=main(false)\n";
    let error = json(&["fix", "-"], src, 1);
    assert_eq!(error.matches("\"checked\":true").count(), 2);
    for candidate in ["true", "tree"] {
        assert!(error.contains(&format!("\"replacement\":\"{candidate}\"")));
    }
    for (ty, typo, expected) in [
        ("bool", "treu", "true"),
        ("bool", "flase", "false"),
        ("unit", "uint", "unit"),
    ] {
        let input = format!("fn main()->{ty}!{{}}={typo}");
        let repaired = pipe(&["fix", "-"], input.as_bytes(), 0).stdout;
        assert_eq!(repaired, input.replace(typo, expected).as_bytes());
    }
}

#[test]
fn choose_diagnoses_invalid_tests_before_considering_candidates() {
    let broken = "fn main()->u32!{}=0\nfn test_bad()->u32!{}=0\n";
    let expected = json(&["test", "-"], broken, 2);
    for (a, b) in [("add(1,2)", "42"), ("42", "add(1,2)"), ("true", "false")] {
        let args = [
            "choose",
            "-",
            "--before",
            "0",
            "--path",
            "[]",
            "--candidate",
            a,
            "--candidate",
            b,
        ];
        assert_eq!(json(&args, broken, 2), expected);
        assert!(json(&args, "fn main()->u32!{}=0", 2).contains("no test_*"));
    }
}

#[test]
fn structured_type_errors_and_offline_diagnostic_lookup() {
    let err = json(&["check", "-"], "module m\nfn main()->u32!{}=true", 1);
    assert!(err.contains(r#""expected_type":"u32","actual_type":"bool""#));
    let doc = json(&["doc", "T001"], "", 0);
    assert!(doc.contains(r#""code":"T001","exit":1"#));
    assert!(doc.contains("expected_type") && !doc.contains("trap.overflow"));
    let trap = json(&["doc", "trap.overflow"], "", 0);
    assert!(trap.contains(r#""code":"trap.overflow","exit":3"#));
    let all = json(&["doc"], "", 0);
    for name in [
        "bool", "true", "unit", "u32", "array", "option", "result", "move", "strings",
    ] {
        assert!(all.contains(&format!("\"name\":\"{name}\"")));
    }
    assert!(all.contains(r#""module_type_depth":32"#) && all.contains(r#""native_nodes":4096"#));
}

#[test]
fn choice_keeps_all_verdicts_and_never_accepts_an_unfinished_last_test() {
    let source = "module m\nfn main()->u32!{}=0\nfn test_answer()->bool!{}=eq(main(),42)\n";
    let compare = |items: &[&str], fuel: &str, exit| {
        let mut args = vec![
            "choose", "-", "--path", "[]", "--before", "0", "--fuel", fuel,
        ];
        for expr in items {
            args.extend(["--candidate", expr]);
        }
        json(&args, source, exit)
    };
    for index in [0, 7, 15] {
        let mut choices = ["41"; 16];
        choices[index] = "42";
        let reply = compare(&choices, "4", 0);
        assert!(reply.contains(&format!("\"choice\":{index},")));
        assert_eq!(reply.matches("\"failed\"").count(), 15);
        assert!(reply.contains("\"expression\":\"42\""));
        assert!(reply.contains("fn main()->u32!{}=42"));
    }
    let mut tied = ["42"; 16];
    let unresolved = compare(&tied, "4", 1);
    assert!(unresolved.contains("\"code\":\"V002\""));
    assert_eq!(unresolved.matches("\"pass\"").count(), 16);
    assert!(!unresolved.contains("\"choice\":"));
    tied[15] = "add(41,1)";
    let incomplete = compare(&tied, "4", 4);
    assert!(incomplete.contains("\"code\":\"L001\""));
    assert_eq!(incomplete.matches("\"pass\"").count(), 15);
    assert!(incomplete.contains("\"exhausted\""));
    assert!(!incomplete.contains("\"choice\":"));
    assert!(compare(&["42"; 17], "4", 2).contains("usage"));
}

#[test]
fn loan_reads_have_a_distinct_edit_mode() {
    let source = "module app\nfn main()->u32!{}=own(buf,list(1),borrow(buf,v,len(v)))";
    let info = json(&["inspect", "-", "--path", "[2,2,0]"], source, 0);
    assert!(info.contains(r#""mode":"view""#) && info.contains(r#""access":"borrow""#));
    let opts = [
        "preview", "-", "--path", "[2,2,0]", "--before", "v", "--expr", "list(2)",
    ];
    assert!(json(&opts, source, 1).contains("slot must keep mode view"));
}

#[test]
fn inspection_includes_the_full_static_call_graph() {
    let body =
        "fn main(p:bool)->u32!{}=if(p,b(),add(a(),a()))\nfn a()->u32!{}=1\nfn b()->u32!{}=a()";
    for (source, unit) in [
        (body.to_owned(), "null"),
        (format!("module demo\n{body}"), "0"),
    ] {
        let result = json(&["inspect", "-"], &source, 0);
        for (symbol, calls) in [("main", "[1,2]"), ("a", "[]"), ("b", "[1]")] {
            assert!(
                result.contains(&format!(
                    r#"{{"symbol":"{symbol}","unit":{unit},"calls":{calls}}}"#
                )),
                "{result}"
            );
        }
    }
}

#[test]
fn terminal_session_errors_include_a_fresh_envelope() {
    for bad in [b"\xff\n".to_vec(), vec![b'x'; 65536]] {
        let mut input = b"check\ncheck\n".to_vec();
        input.extend(bad);
        let out = pipe(&["session", "examples/previous.pep"], &input, 2);
        assert!(out.stderr.is_empty());
        let text = String::from_utf8(out.stdout).unwrap();
        let rows: Vec<_> = text.lines().collect();
        assert_eq!(rows.len(), 3);
        assert!(rows[1].contains(r#""exit":0"#));
        assert!(
            rows[2]
                .contains(r#""exit":2,"reused":{"parsed":0,"checked":0,"tests":0,"binary":false}"#),
            "{text}"
        );
        assert!(rows[2].contains(r#""ok":false"#) && !rows[2].contains("source_id"));
    }
}

#[test]
fn session_framing_flags_and_trace_errors_are_consistent() {
    let path = "examples/previous.pep";
    for args in [
        &["session", "--json", path][..],
        &["session", path, "--json"],
        &["session", "--", path],
    ] {
        let out = pipe(args, b"check\t--json\r\ncheck\r", 0);
        let text = String::from_utf8(out.stdout).unwrap();
        let rows = text.lines().collect::<Vec<_>>();
        assert_eq!(rows.len(), 2);
        assert!(rows[0].contains(r#""ok":true"#) && rows[1].contains(r#""exit":2"#));
    }
    let mut line = vec![b'x'; 65535];
    line.push(b'\r');
    let out = pipe(&["session", path], &line, 2);
    assert!(String::from_utf8_lossy(&out.stdout).contains("exceeds 65535 bytes"));
    for args in [&["doc", "--trace"][..], &["check", path, "--trace"]] {
        let out = pipe(args, b"", 2);
        assert!(out.stdout.is_empty() && !out.stderr.starts_with(b"{"));
    }
}

#[cfg(unix)]
#[test]
fn descriptor_edits_use_stream_bytes_and_keep_checked_identities() {
    for descriptor in ["/dev/stdin", "/dev/fd/0"] {
        let out = Command::new(TOOL)
            .args(["inspect", descriptor, "--json"])
            .stdin(std::fs::File::open("examples/previous.pep").unwrap())
            .output()
            .unwrap();
        assert!(out.status.success(), "{out:?}");
        let error = pipe(&["session", descriptor], b"check\nquit\n", 0);
        assert!(String::from_utf8_lossy(&error.stdout).contains("repeatable file"));
    }
    for cmd in ["inspect", "fix", "choose", "preview"] {
        let mut args = vec![cmd, "/dev/fd/0"];
        let source = if cmd == "fix" {
            "module app\nfn main()->u8!{}=1"
        } else {
            "module app\nfn main()->u32!{}=1\nfn test_goal()->bool!{}=eq(main(),2)"
        };
        if cmd == "choose" || cmd == "preview" {
            args.extend(["--path", "[]", "--before", "1"]);
            if cmd == "choose" {
                args.extend(["--candidate", "2", "--candidate", "3"]);
            } else {
                args.extend(["--expr", "2"]);
            }
        }
        let got = json(&args, source, 0);
        assert!(got.contains(r#""ok":true"#));
        if cmd == "fix" {
            assert!(got.contains(r#""source_id":"k-"#) && got.contains(r#""result_id":"m-"#));
        }
    }
}

#[test]
fn offline_reference_documents_arithmetic_loans_and_limits() {
    for op in ["div", "add", "mul", "sub"] {
        let info = json(&["doc", op], "", 0);
        assert!(info.contains("trap.nonfinite") && info.contains("trap.overflow"));
        if op == "div" {
            assert!(info.contains("2147483648") && info.contains("trap.divide_zero"));
        }
    }
    assert!(json(&["doc", "math"], "", 0).contains("low <= high"));
    assert!(json(&["doc", "edit"], "", 0).contains("len, at or write"));
    let help = pipe(&["doc"], b"", 0);
    assert!(String::from_utf8_lossy(&help.stdout).contains("native_nodes = 4096"));
}

#[test]
fn fmt_rejects_output_that_would_exceed_the_package_byte_limit() {
    use std::fs;
    let dir = std::env::temp_dir().join(format!("pepola-fmt-limit-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();

    // Local imports only: 262,143 grows to 262,144 and reloads; 262,144 rejects with L001.
    let root = b"module app\nuse a\nuse b\nuse c\nuse d\nfn main()->u32!{}=42";
    for (total, expect_ok) in [(262_143usize, true), (262_144usize, false)] {
        fs::write(dir.join("app.pep"), root).unwrap();
        for name in ["a", "b", "c", "d"] {
            let len = if name != "d" {
                65_535
            } else {
                total - 3 * 65_535 - root.len()
            };
            let mut body = format!("module {name}\n").into_bytes();
            body.resize(len, b' ');
            fs::write(dir.join(format!("{name}.pep")), body).unwrap();
        }
        let check = Command::new(TOOL)
            .current_dir(&dir)
            .args(["check", "app.pep", "--json"])
            .output()
            .unwrap();
        assert_eq!(check.status.code(), Some(0));
        let fmt = Command::new(TOOL)
            .current_dir(&dir)
            .args(["fmt", "app.pep", "--json"])
            .output()
            .unwrap();
        let text = String::from_utf8(fmt.stdout).unwrap();
        if expect_ok {
            assert_eq!(fmt.status.code(), Some(0), "{text}");
            let raw = Command::new(TOOL)
                .current_dir(&dir)
                .args(["fmt", "app.pep"])
                .output()
                .unwrap();
            assert_eq!(raw.status.code(), Some(0));
            fs::write(dir.join("app.pep"), raw.stdout).unwrap();
            let reload = Command::new(TOOL)
                .current_dir(&dir)
                .args(["check", "app.pep", "--json"])
                .output()
                .unwrap();
            assert_eq!(reload.status.code(), Some(0));
        } else {
            assert_eq!(fmt.status.code(), Some(4), "{text}");
            assert!(text.contains(r#""code":"L001""#) && text.contains(r#""stage":"format""#));
            let fmt_check = Command::new(TOOL)
                .current_dir(&dir)
                .args(["fmt", "app.pep", "--check", "--json"])
                .output()
                .unwrap();
            assert_eq!(fmt_check.status.code(), Some(4));
            assert!(
                String::from_utf8(fmt_check.stdout)
                    .unwrap()
                    .contains(r#""code":"L001""#)
            );
        }
    }

    // A 262,144-byte package with extra whitespace in the entry shrinks under fmt and must succeed.
    let padded_root = b"module app\nuse a\nuse b\nuse c\nuse d\nfn main()->u32!{}=   42";
    fs::write(dir.join("app.pep"), padded_root).unwrap();
    for name in ["a", "b", "c", "d"] {
        let len = if name != "d" {
            65_535
        } else {
            262_144 - 3 * 65_535 - padded_root.len()
        };
        let mut body = format!("module {name}\n").into_bytes();
        body.resize(len, b' ');
        fs::write(dir.join(format!("{name}.pep")), body).unwrap();
    }
    let shrink_check = Command::new(TOOL)
        .current_dir(&dir)
        .args(["fmt", "app.pep", "--check", "--json"])
        .output()
        .unwrap();
    assert_eq!(shrink_check.status.code(), Some(1));
    assert!(
        String::from_utf8(shrink_check.stdout)
            .unwrap()
            .contains(r#""code":"FMT001""#)
    );
    let shrink = Command::new(TOOL)
        .current_dir(&dir)
        .args(["fmt", "app.pep"])
        .output()
        .unwrap();
    assert_eq!(shrink.status.code(), Some(0));
    fs::write(dir.join("app.pep"), shrink.stdout).unwrap();
    let recheck = Command::new(TOOL)
        .current_dir(&dir)
        .args(["fmt", "app.pep", "--check"])
        .output()
        .unwrap();
    assert_eq!(recheck.status.code(), Some(0));

    // Embedded import (math) must also count toward the formatted package ceiling.
    let math_len = include_str!("../stdlib/math.pep").len();
    let root_embed =
        b"module app\nuse math\nuse a\nuse b\nuse c\nuse d\nfn main()->u32!{}=min_u32(1,2)";
    for (total, expect_ok) in [(262_143usize, true), (262_144usize, false)] {
        fs::write(dir.join("app.pep"), root_embed).unwrap();
        for name in ["a", "b", "c", "d"] {
            let len = if name != "d" {
                65_535
            } else {
                total - 3 * 65_535 - root_embed.len() - math_len
            };
            let mut body = format!("module {name}\n").into_bytes();
            body.resize(len, b' ');
            fs::write(dir.join(format!("{name}.pep")), body).unwrap();
        }
        let fmt = Command::new(TOOL)
            .current_dir(&dir)
            .args(["fmt", "app.pep", "--json"])
            .output()
            .unwrap();
        if expect_ok {
            assert_eq!(fmt.status.code(), Some(0));
        } else {
            assert_eq!(fmt.status.code(), Some(4));
            assert!(
                String::from_utf8(fmt.stdout)
                    .unwrap()
                    .contains(r#""code":"L001""#)
            );
        }
    }
    let _ = fs::remove_dir_all(&dir);
}
