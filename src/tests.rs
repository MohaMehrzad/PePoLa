use crate::{
    check, eval,
    lang::{MAX_BYTES, Op, Program, Type},
    report::Diagnostic,
    value::{self, Value},
};

const PREVIOUS: &str = include_str!("../examples/previous.pep");
const CORE: &str = include_str!("../examples/core.pep");
const FRAME: &str = include_str!("../examples/frame.pep");

fn checked(source: &str) -> Program {
    check::compile(source.as_bytes()).unwrap_or_else(|err| panic!("{err:?} in {source:.160}"))
}

fn reject(source: &str, code: &str) -> Box<Diagnostic> {
    let err = check::compile(source.as_bytes()).unwrap_err();
    assert_eq!(err.code, code, "{err:?} in {source:.160}");
    err
}

fn body(ty: &str, expr: &str) -> String {
    format!("fn f()->{ty}!{{}}={expr}")
}

fn run(
    p: &Program,
    name: &str,
    inputs: Vec<Value>,
    budget: u32,
) -> crate::report::Outcome<eval::Execution> {
    eval::run(p, p.find(name).unwrap(), inputs, budget, None)
}

#[test]
fn published_examples_and_canonical_round_trip() {
    let paper = include_str!("../docs/kernel.md");
    assert!(paper.contains(PREVIOUS));
    assert!(paper.contains(CORE.split("fn main").next().unwrap()));
    assert!(include_str!("../docs/controls.md").contains(FRAME));
    for source in [
        PREVIOUS,
        CORE,
        FRAME,
        include_str!("../examples/transfer.pep"),
        include_str!("../examples/ticks.pep"),
    ] {
        let noisy = source
            .replace("fn ", "\r\nfn\t")
            .replace('(', " ( ")
            .replace(')', " ) ")
            .replace("!{}", " ! { } ");
        let p = checked(&noisy);
        assert_eq!(p.canonical, source);
        assert_eq!(checked(&p.canonical).canonical, source);
    }
    checked("fn fn1()->u8!{}=u8(3)fn b2()->u8!{}=fn1()");
}

#[test]
fn rejects_bad_bytes_token_boundaries_and_trailing_input() {
    for s in [
        "",
        "   \r\n",
        "fnf()->u32!{}=0",
        "fn f()->u32!{}=0fn g()->u32!{}=1",
        "fn f()->u32!{}=0x1",
        "fn f()->u32!{}=1_000",
        "fn f()->u32!{}=01",
        "fn f()->u32!{}=+1",
        "fn f()->u32!{}=-1",
        "fn f()->u32!{}=1 # foo",
        "fn f()->u32!{}=1 2",
        "fn f(,)->u32!{}=1",
        "fn f(x:u32,)->u32!{}=1",
        "fn f()->u32!{}=add(0,,1)",
        "fn f()->u32!{}=add(0,1,)",
        "fn F()->u32!{}=0",
        "fn föö()->u32!{}=1",
        "fn f()->u32!{io}=1",
        "fn f()->u32!{}=0\u{000b}",
        "\u{feff}fn f()->u32!{}=0",
        "fn f(x:array(u32,4))->u32!{}=x",
        "fn f()->u32!{}=0\0",
        "fn f()->u32!{}=add(1,1",
        "fn f()->u32!{}=1)",
    ] {
        reject(s, "P001");
    }
    for n in 128..=255 {
        let mut s = PREVIOUS.as_bytes().to_vec();
        s[3] = n;
        assert_eq!(check::compile(&s).unwrap_err().code, "P001");
    }
}

#[test]
fn structural_checks_precede_name_resolution_and_typing() {
    for (expr, code) in [
        ("add(missing)", "S001"),
        ("add(missing,1)", "N001"),
        ("none()", "S001"),
        ("add(1,false)", "T001"),
        ("let(0,1,2)", "S001"),
        ("u8(add(1,2))", "S001"),
        ("u8()", "S001"),
        ("if(false,1,missing())", "N001"),
        ("u32", "S001"),
        ("if(true,7,false)", "T001"),
        ("let(x,x,x)", "N001"),
        ("true()", "S001"),
        ("add(1,1,2)", "S001"),
        ("other(1)", "N001"),
        ("unit()", "S001"),
        ("let(x,1,x())", "N001"),
        ("let(lt,1,0)", "N001"),
        ("let(lt,1,lt)", "S001"),
        ("if(true,let(x,0,x),let(x,1,x))", "N001"),
        ("let(f,3,f)", "N001"),
        ("opt(some(3),x,x,x)", "N001"),
        ("fold(0,i,a,i,a)", "N001"),
        ("fold(1,i,i,0,i)", "N001"),
        ("if(true,0,f())", "N001"),
        ("f", "N001"),
        ("4294967296", "T001"),
        ("u8(256)", "T001"),
        ("add(u8(1),1)", "T001"),
        ("lt(true,false)", "T001"),
        ("eq(unit,unit)", "T001"),
        ("len(0)", "T001"),
        ("at(0,1)", "T001"),
        ("widen(1)", "T001"),
        ("if(0,1,0)", "T001"),
        ("fold(u8(0),i,a,0,a)", "T001"),
        ("res(1,x,x,e,e)", "T001"),
    ] {
        reject(&body("u32", expr), code);
    }
    reject("fn f()->u32!{}=g(missing) fn g()->u32!{}=3", "S001");
    reject("fn f()->u32!{}=let(x,1,g()) fn g()->u32!{}=x", "N001");
    reject("fn f()->u32!{}=g() fn g()->u32!{}=if(false,f(),0)", "N001");
    reject("fn f(g:u32)->u32!{}=g fn g()->u32!{}=3", "N001");
    reject("fn f(x:u32,x:u32)->u32!{}=x", "N001");
    reject("fn f()->u32!{}=1 fn f()->u32!{}=0", "N001");
    reject("fn u8()->u32!{}=2", "N001");
    reject("fn f(x:u32,x:u32)->u32!{}=add()", "N001");
    reject("fn g()->u32!{}=add() fn f(g:u32)->u32!{}=1", "N001");
    checked("fn f()->u32!{}=g() fn g()->u32!{}=3");
    checked("fn f(x:u32)->u32!{}=g(x) fn g(x:u32)->u32!{}=x");
}

#[test]
fn branch_modes_fresh_bindings_and_constructor_rules() {
    for (ty, expr, value) in [
        ("option(u32)", "let(x,0,none)", "none"),
        ("option(option(u32))", "some(none)", "some(none)"),
        ("result(option(u32),u8)", "ok(none)", "ok(none)"),
        ("result(option(u32),u8)", "err(u8(1))", "err(u8(1))"),
        ("option(u32)", "let(x,if(true,some(1),none),x)", "some(1)"),
        ("option(u32)", "fold(2,i,a,none,some(i))", "some(1)"),
        (
            "option(u32)",
            "let(x,opt(some(1),some(3),y,none),x)",
            "none",
        ),
        ("u32", "opt(some(7),0,x,x)", "7"),
        ("bool", "eq(false,false)", "true"),
        ("unit", "let(x,unit,x)", "unit"),
    ] {
        let p = checked(&body(ty, expr));
        assert_eq!(run(&p, "f", vec![], 100).unwrap().value.to_string(), value);
    }
    for expr in [
        "let(x,some(none),x)",
        "let(x,none,x)",
        "let(x,if(true,none,some(1)),x)",
        "let(x,ok(3),x)",
        "let(x,err(0),x)",
        "opt(none,none,x,x)",
        "let(x,fold(1,i,a,none,some(i)),x)",
        "let(x,opt(some(1),none,y,some(y)),x)",
    ] {
        reject(&body("option(u32)", expr), "T001");
    }
    let p = checked("fn f(x:result(u32,u8))->u32!{}=res(x,a,a,b,widen(b))");
    for (text, n) in [("ok(42)", 42), ("err(u8(255))", 255)] {
        let v = value::decode(&p.functions[0].sig.params[0].1, text, "x").unwrap();
        assert_eq!(run(&p, "f", vec![v], 4).unwrap().value, Value::Word(n));
    }
    reject("fn f(x:result(u32,u32))->u32!{}=res(x,a,b,b,a)", "N001");
    reject("fn f(x:array(u8,3))->array(u8,4)!{}=x", "T001");
    let p = checked(PREVIOUS);
    let guard = &p.functions[0].body.children[0];
    assert!(guard.checking && !guard.children[0].checking && guard.children[1].checking);
}

#[test]
fn paths_spans_and_atomic_bytes_match_the_source() {
    let p = checked("\n fn f( ) -> u8 !{}= let(x, u8( 23 ), x ) \n");
    let b = &p.functions[0].body;
    assert_eq!(b.site.path, Vec::<u16>::new());
    assert_eq!(b.children[0].site.path, [1]);
    assert_eq!(b.children[1].site.path, [2]);
    assert_eq!(b.children[0].op, Op::Byte(23));
    assert!(b.children[0].children.is_empty());
    let span = b.children[0].site.canonical;
    assert_eq!(&p.canonical[span.start..span.end], "u8(23)");
    let bad = PREVIOUS.replace("eq(n,0)", "eq(n,1)");
    let p = checked(&bad);
    let err = run(&p, "previous", vec![Value::Word(0)], 8).unwrap_err();
    let site = err.site.unwrap();
    assert_eq!(err.code, "trap.overflow");
    assert_eq!(site.path, [2, 0]);
    assert_eq!((site.canonical.start, site.canonical.end), (56, 64));
    let mut fixed = bad;
    let literal = p.functions[0].body.children[0].children[1].site.canonical;
    assert_eq!((literal.start, literal.end), (43, 44));
    fixed.replace_range(literal.start..literal.end, "0");
    assert_eq!(fixed, PREVIOUS);
    checked(&fixed);
}

#[test]
fn bounded_input_and_printing_are_checked_separately() {
    let mut raw = PREVIOUS.to_owned();
    raw.push_str(&" ".repeat(MAX_BYTES - raw.len()));
    checked(&raw);
    raw.push(' ');
    reject(&raw, "L001");
    // Without the LF, a source exactly at the limit prints one byte too many.
    let mut dense = String::new();
    for i in 0.. {
        let decl = format!("fn k{i}()->u32!{{}}=0\n");
        if dense.len() + decl.len() + 20 > MAX_BYTES {
            break;
        }
        dense.push_str(&decl);
    }
    let mut tail = "fn a()->u32!{}=0".to_string();
    let padding = MAX_BYTES - dense.len() - tail.len();
    tail.insert_str(4, &"z".repeat(padding));
    dense.push_str(&tail);
    assert_eq!(dense.len(), MAX_BYTES);
    assert!(reject(&dense, "L001").message.contains("canonical"));
    dense.remove(dense.len() - tail.len() + 4);
    assert_eq!(checked(&dense).canonical.len(), MAX_BYTES);
    let name = "b".repeat(64);
    checked(&format!("fn {name}()->u32!{{}}=0"));
    reject(&format!("fn {name}b()->u32!{{}}=0"), "L001");
    for n in [64, 65] {
        let params = (0..n)
            .map(|i| format!("x{i}:u32"))
            .collect::<Vec<_>>()
            .join(",");
        let source = format!("fn f({params})->u32!{{}}=x0");
        if n == 65 {
            reject(&source, "L001");
        } else {
            checked(&source);
        }
    }
    checked("fn f(y:array(u8,65535))->u32!{}=len(y)");
    reject("fn f(y:array(u8,65536))->u32!{}=len(y)", "L001");
}

fn options(d: usize, base: &str) -> String {
    format!("{}{base}{}", "option(".repeat(d), ")".repeat(d))
}

#[test]
fn normalized_depth_including_inferred_intermediates() {
    for depth in [62, 63, 64] {
        let src = body(
            "u8",
            &format!(
                "{}u8(1){}",
                "if(true,u8(2),".repeat(depth),
                ")".repeat(depth)
            ),
        );
        if depth < 64 {
            checked(&src);
        } else {
            reject(&src, "L001");
        }
        let src = body(
            "u32",
            &format!("{}1{}", "add(1,".repeat(depth), ")".repeat(depth)),
        );
        if depth < 64 {
            checked(&src);
        } else {
            reject(&src, "L001");
        }
    }
    for (base, n) in [("u32", 63), ("array(u8,1)", 62)] {
        let valid = options(n, base);
        checked(&format!("fn f(x:{valid})->{valid}!{{}}=x"));
        reject(&format!("fn f(x:option({valid}))->unit!{{}}=unit"), "L001");
    }
    for n in [62, 63] {
        let ty = options(n, "u32");
        let src = format!("fn f(x:{ty})->unit!{{}}=let(y,some(x),unit)");
        if n == 62 {
            checked(&src);
        } else {
            assert_eq!(reject(&src, "L001").stage, "types");
        }
    }
}

struct Case<'a> {
    source: &'a str,
    name: &'a str,
    args: Vec<Value>,
    cost: u32,
    outcome: &'a str,
    fault: &'a [u16],
    unpaid: &'a [u16],
}

fn assert_meter(case: Case<'_>) {
    let p = checked(case.source);
    for limit in [0, case.cost - 1, case.cost, case.cost + 1] {
        let result = run(&p, case.name, case.args.clone(), limit);
        if limit < case.cost {
            let err = result.unwrap_err();
            assert_eq!(err.code, "L001");
            assert_eq!(err.steps, Some(limit));
            assert_eq!(
                err.site.unwrap().path,
                if limit == 0 { &[] } else { case.unpaid },
                "{}",
                case.source
            );
        } else if case.outcome.starts_with("trap.") {
            let err = result.unwrap_err();
            assert_eq!(err.code, case.outcome);
            assert_eq!(err.steps, Some(case.cost));
            assert_eq!(err.site.unwrap().path, case.fault);
        } else {
            let done = result.unwrap();
            assert_eq!(done.value.to_string(), case.outcome);
            assert_eq!(done.steps, case.cost);
        }
    }
}

#[test]
fn the_paper_semantics_at_four_budgets() {
    for (n, expected, cost, unpaid) in [
        (0, "none", 5, &[1][..]),
        (1, "some(0)", 8, &[2, 0, 1]),
        (u32::MAX, "some(4294967294)", 8, &[2, 0, 1]),
    ] {
        assert_meter(Case {
            source: PREVIOUS,
            name: "previous",
            args: vec![Value::Word(n)],
            cost,
            outcome: expected,
            fault: &[],
            unpaid,
        });
    }
    for (expr, cost, outcome, fault, unpaid) in [
        (
            "add(sub(0,1),div(1,0))",
            4,
            "trap.overflow",
            &[0][..],
            &[0, 1][..],
        ),
        (
            "add(div(1,0),sub(0,1))",
            4,
            "trap.divide_zero",
            &[0],
            &[0, 1],
        ),
        ("let(x,div(1,0),7)", 4, "trap.divide_zero", &[1], &[1, 1]),
        (
            "fold(0,i,a,div(1,0),a)",
            5,
            "trap.divide_zero",
            &[3],
            &[3, 1],
        ),
        ("fold(0,i,a,9,div(a,i))", 3, "9", &[], &[3]),
        (
            "fold(2,i,a,0,div(a,sub(1,i)))",
            13,
            "trap.divide_zero",
            &[4],
            &[4, 1, 1],
        ),
        ("if(true,7,div(1,0))", 3, "7", &[], &[1]),
        ("if(false,7,div(1,0))", 5, "trap.divide_zero", &[2], &[2, 1]),
    ] {
        assert_meter(Case {
            source: &body("u32", expr),
            name: "f",
            args: vec![],
            cost,
            outcome,
            fault,
            unpaid,
        });
    }
    for (d, cost, expected, unpaid) in [(0, 11, "0", &[4][..]), (2, 13, "4", &[2])] {
        assert_meter(Case {
            source: CORE,
            name: "fallback",
            args: vec![Value::Word(9), Value::Word(d)],
            cost,
            outcome: expected,
            fault: &[],
            unpaid,
        });
    }
    for (n, index, bytes) in [(0, u32::MAX, vec![]), (1, 65536, vec![7])] {
        let src = format!("fn f(data:array(u8,{n}))->option(u8)!{{}}=at(data,{index})");
        assert_meter(Case {
            source: &src,
            name: "f",
            args: vec![Value::Array(bytes.into())],
            cost: 3,
            outcome: "none",
            fault: &[],
            unpaid: &[1],
        });
    }
    assert_meter(Case {
        source: CORE,
        name: "total",
        args: vec![Value::Array(vec![2, 0, 255, 1].into())],
        cost: 36,
        outcome: "258",
        fault: &[],
        unpaid: &[4, 3, 1, 0],
    });
}

#[test]
fn numeric_boundaries_and_strict_argument_order() {
    for (ty, expr, expected) in [
        ("u8", "add(u8(128),u8(128))", "trap.overflow"),
        ("u8", "mul(u8(32),u8(8))", "trap.overflow"),
        ("u8", "sub(u8(0),u8(1))", "trap.overflow"),
        ("u8", "div(u8(1),u8(0))", "trap.divide_zero"),
        ("u8", "rem(u8(0),u8(0))", "trap.divide_zero"),
        ("u8", "rem(u8(255),u8(7))", "u8(3)"),
        ("u8", "wrap_add(u8(255),u8(1))", "u8(0)"),
        ("u32", "add(4294967295,1)", "trap.overflow"),
        ("u32", "mul(4294967295,4294967295)", "trap.overflow"),
        ("u32", "mul(65535,65537)", "4294967295"),
        ("u32", "wrap_add(4294967295,4294967295)", "4294967294"),
        ("u32", "div(4294967295,2)", "2147483647"),
        ("bool", "lt(1,4294967295)", "true"),
    ] {
        assert_meter(Case {
            source: &body(ty, expr),
            name: "f",
            args: vec![],
            cost: 3,
            outcome: expected,
            fault: &[],
            unpaid: &[1],
        });
    }
    assert_meter(Case {
        source: "fn f()->u32!{}=g(sub(0,1),div(1,0)) fn g(x:u32,y:u32)->u32!{}=y",
        name: "f",
        args: vec![],
        cost: 4,
        outcome: "trap.overflow",
        fault: &[0],
        unpaid: &[0, 1],
    });
}

#[test]
fn cli_value_boundary_validates_every_active_payload() {
    let ty = Type::Result(Type::Option(Type::Array(2).into()).into(), Type::U8.into());
    for (raw, want) in [
        (" ok( some([ 0, 255 ])) ", "ok(some([0,255]))"),
        ("err(1)", "err(u8(1))"),
        ("ok(none)", "ok(none)"),
    ] {
        assert_eq!(value::decode(&ty, raw, "x").unwrap().to_string(), want);
    }
    for bad in [
        "ok(some([0,256]))",
        "ok(some([0]))",
        "ok(some([]))",
        "ok(some([0,0,0]))",
        "ok(some([,1]))",
        "ok(some([1,2,]))",
        "err(u8(256))",
        "err(01)",
        "err(-1)",
        "err(+1)",
        "err()",
        "ok(true)",
        "none",
        "err(1)x",
    ] {
        assert_eq!(value::decode(&ty, bad, "x").unwrap_err().code, "input");
    }
    for bad in ["", " 1", "+0", "01", "1e3", "-1", "1.00", "4294967296", "٤"] {
        assert_eq!(value::decimal(bad), None);
    }
    assert_eq!(value::decimal("4294967295"), Some(u32::MAX));
}

#[test]
fn long_acyclic_chains_and_finite_but_costly_loops() {
    let mut source = String::new();
    for i in 0..2000 {
        source.push_str(&format!("fn f{i}()->u32!{{}}=f{}()\n", i + 1));
    }
    let p = checked(&format!("{source}fn f2000()->u32!{{}}=77"));
    assert_eq!(run(&p, "f0", vec![], 2001).unwrap().value, Value::Word(77));
    reject(&format!("{source}fn f2000()->u32!{{}}=f0()"), "N001");
    let p = checked(&body("u32", "fold(4294967295,i,a,0,i)"));
    let mut trace = Vec::new();
    let err = eval::run(&p, 0, vec![], 2000, Some(&mut trace)).unwrap_err();
    assert_eq!(err.steps, Some(2000));
    assert_eq!(err.code, "L001");
    assert_eq!(trace.len(), eval::MAX_EVENTS + 1);
    assert_eq!(trace.last().unwrap(), r#"{"event":"truncated"}"#);
}

#[test]
fn complete_module_edits_revalidate_dependents() {
    let mut baseline = String::from("fn f000(x:u32)->u32!{}=0\n");
    for i in 1..=255 {
        baseline.push_str(&format!(
            "fn f{i:03}(x:u32)->u32!{{}}=wrap_add(f{:03}(x),1)\n",
            (i - 1) / 2
        ));
    }
    assert_eq!(baseline.len(), 10_990);
    let value = |p: &Program, id: usize| {
        let name = format!("f{id:03}");
        run(p, &name, vec![Value::Word(0)], 100)
            .unwrap()
            .value
            .number()
    };
    let p = checked(&baseline);
    assert_eq!(value(&p, 255), 8);
    let leaf = &baseline[..baseline.len() - 3];
    let edited = checked(&format!("{leaf}2)\n"));
    assert_eq!(value(&edited, 255), 9);
    assert_eq!(value(&edited, 254), value(&p, 254));
    let bad = reject(&format!("{leaf}true)\n"), "T001");
    assert_eq!(bad.symbol.as_deref(), Some("f255"));
    assert_eq!(bad.site.unwrap().path, [1]);
    let bad = reject(&baseline.replacen("x:u32", "x:u8", 1), "T001");
    assert_eq!(bad.symbol.as_deref(), Some("f001"));
    let changed = baseline.replace("f127(x),1)", "f000(x),1)");
    assert_eq!(value(&checked(&changed), 255), 1);
    let root = checked(&baseline.replacen("=0", "=1", 1));
    for i in 0..=255 {
        assert_eq!(value(&root, i), value(&p, i) + 1);
    }
    assert_eq!(value(&checked(&baseline), 255), 8);
}

#[test]
fn frame_length_and_checksum_corpus() {
    let p = checked(FRAME);
    let mut totals = [0usize; 3];
    let mut exercise = |packet: &[u8], n: u32| {
        let mut data = [0u8; 34];
        let used = n.min(34) as usize;
        data[..used].copy_from_slice(&packet[..used]);
        let (expected, steps) = if n < 2 {
            (2, 5)
        } else if n > 34 {
            (2, 9)
        } else if u32::from(data[0]) != n - 2 {
            (2, 22)
        } else {
            let sum = data[1..used - 1]
                .iter()
                .fold(0u8, |a, &b| a.wrapping_add(b));
            (u32::from(sum != data[used - 1]), 39 + 10 * (n - 2))
        };
        let args = vec![Value::Array(data.into()), Value::Word(n)];
        let done = run(&p, "frame", args.clone(), steps).unwrap();
        assert_eq!(done.value, Value::Word(expected), "input={data:?}, n={n}");
        assert_eq!(done.steps, steps);
        let error = run(&p, "frame", args, steps - 1).unwrap_err();
        assert_eq!(error.code, "L001");
        assert_eq!(error.steps, Some(steps - 1));
        totals[expected as usize] += 1;
    };
    let mut initial = vec![
        vec![0, 0],
        vec![2, 255, 2, 1],
        vec![2, 255, 2, 2],
        vec![2, 255, 1],
        vec![33],
        vec![],
        [vec![32], vec![0; 33]].concat(),
        [vec![33], vec![0; 34]].concat(),
        vec![0],
        vec![0, 0, 0],
        vec![0, 1],
        [vec![32], vec![255; 32], vec![224]].concat(),
    ];
    for k in 0..=255usize {
        let mut v = vec![k as u8];
        v.extend((0..k).map(|j| (5 * j + 3 * k) as u8));
        let check = v[1..].iter().copied().fold(0u8, u8::wrapping_add);
        for suffix in [&[check][..], &[check ^ 1], &[], &[check, 0]] {
            initial.push([&v[..], suffix].concat());
        }
    }
    assert_eq!(initial.len(), 1036);
    for v in initial {
        exercise(&v, v.len() as u32);
    }
    for k in 0..=255usize {
        let mut v = vec![k as u8];
        v.extend((0..32).map(|j| (k + 31 * j) as u8));
        if k <= 32 {
            v.insert(
                k + 1,
                v[1..k + 1].iter().copied().fold(0u8, u8::wrapping_add),
            );
        } else {
            v.push(0);
        }
        for n in (0..=35).chain([255, 256, u32::MAX - 1, u32::MAX]) {
            exercise(&v, n);
        }
    }
    assert_eq!(totals, [70, 35, 11171]);
}

#[test]
fn every_byte_pair_for_all_eight_binary_operations() {
    for op in ["add", "sub", "mul", "div", "rem", "wrap_add", "eq", "lt"] {
        let ty = if matches!(op, "eq" | "lt") {
            "bool"
        } else {
            "u8"
        };
        let p = checked(&format!("fn f(x:u8,y:u8)->{ty}!{{}}={op}(x,y)"));
        for x in 0..=255i32 {
            for y in 0..=255i32 {
                let got = run(&p, "f", vec![Value::Byte(x as u8), Value::Byte(y as u8)], 3);
                let math = match op {
                    "add" => x + y,
                    "sub" => x - y,
                    "mul" => x * y,
                    "wrap_add" => (x + y) % 256,
                    "div" | "rem" if y == 0 => {
                        let e = got.unwrap_err();
                        assert_eq!((e.code, e.steps), ("trap.divide_zero", Some(3)));
                        continue;
                    }
                    "div" => x / y,
                    "rem" => x % y,
                    "eq" | "lt" => {
                        let expected = if op == "eq" { x == y } else { x < y };
                        let result = got.unwrap();
                        assert_eq!((result.value, result.steps), (Value::Bool(expected), 3));
                        continue;
                    }
                    _ => unreachable!(),
                };
                if !(0..256).contains(&math) {
                    let e = got.unwrap_err();
                    assert_eq!((e.code, e.steps), ("trap.overflow", Some(3)));
                } else {
                    let result = got.unwrap();
                    assert_eq!((result.value, result.steps), (Value::Byte(math as u8), 3));
                }
            }
        }
    }
}

fn module_value(ty: &str, expression: &str) -> String {
    let p = checked(&format!("module demo\n{}", body(ty, expression)));
    let full = run(&p, "f", vec![], 100_000).unwrap();
    let exact = run(&p, "f", vec![], full.steps).unwrap();
    assert_eq!(full.value, exact.value);
    let failure = run(&p, "f", vec![], exact.steps - 1).unwrap_err();
    assert_eq!(failure.code, "L001");
    assert_eq!(failure.steps, Some(exact.steps - 1));
    exact.value.to_string()
}

#[test]
fn named_modules_keep_k_vocabulary_local() {
    checked("fn var(s:u32)->u32!{}=s\nfn set(list:u32)->u32!{}=var(list)");
    reject("module demo\nfn var(s:u32)->u32!{}=s", "N001");
    checked("module demo\nuse math\nfn x()->u32!{}=0");
    checked("module demo\nuse math\nstruct x(a:u32)\nfn y()->x!{}=x(1)");
    reject("module demo\nuse math\nuse math", "M001");
    reject("module demo\nuse demo", "M001");
    reject("module demo\nuse ../escape", "P001");
    reject("module demo\nfn f()->u32!{}=->", "P001");
    for (_, src) in crate::package::STANDARD {
        assert_eq!(checked(src).canonical, *src);
    }
}

#[test]
fn numeric_domains_are_explicit_and_checked() {
    for (ty, expr, answer) in [
        ("i32", "div(i32(-7),i32(2))", "i32(-3)"),
        ("i32", "rem(i32(-7),i32(2))", "i32(-1)"),
        ("f32", "sqrt(25.0)", "5.0"),
        ("f32", "-0.0", "0.0"),
        ("f32", "1.0e-45", "1.40129846e-45"),
        ("f32", "to_f32(i32(-9))", "-9.0"),
        ("f32", "1.001953125", "1.00195312"),
        ("f32", "1.000000059604644775390625000000001", "1.00000012"),
    ] {
        assert_eq!(module_value(ty, expr), answer);
    }
    for (ty, expr, code) in [
        ("i32", "add(i32(2147483647),i32(1))", "trap.overflow"),
        ("i32", "div(i32(-2147483648),i32(-1))", "trap.overflow"),
        ("i32", "rem(i32(-2147483648),i32(-1))", "trap.overflow"),
        ("f32", "sqrt(-1.0)", "trap.domain"),
        ("f32", "mul(3.4028235e38,2.0)", "trap.nonfinite"),
        ("f32", "div(1.0,-0.0)", "trap.divide_zero"),
    ] {
        let p = checked(&format!("module demo\n{}", body(ty, expr)));
        assert_eq!(run(&p, "f", vec![], 100).unwrap_err().code, code);
    }
    for expr in [
        "div(1.0,1)",
        "wrap_add(1.0,1.0)",
        "rem(1.0,1.0)",
        "to_f32(true)",
    ] {
        reject(&format!("module demo\n{}", body("f32", expr)), "T001");
    }
    for bad in ["1.", ".1", "1.0e", "01.0", "1.0e01", "1.0e999", "1.0.0"] {
        reject(&format!("module demo\n{}", body("f32", bad)), "P001");
    }
    for bad in [
        "i32(2147483648)",
        "i32(-2147483649)",
        "i32(-0)",
        "i32(true)",
        "i32(1.0)",
    ] {
        reject(&format!("module demo\n{}", body("i32", bad)), "S001");
    }
}

#[test]
fn text_uses_byte_capacity_and_scalar_indices() {
    assert_eq!(module_value("u32", r#"len("a🌍Ω")"#), "7");
    assert_eq!(module_value("u32", r#"chars("a🌍Ω")"#), "3");
    assert_eq!(
        module_value("option(u32)", r#"at("a🌍Ω",1)"#),
        "some(127757)"
    );
    assert_eq!(module_value("option(u32)", r#"at("a🌍Ω",3)"#), "none");
    assert_eq!(module_value("option(u32)", r#"at("",4294967295)"#), "none");
    let input = "世".repeat(85);
    assert_eq!(module_value("u32", &format!("len(\"{input}\")")), "255");
    reject(&format!("module m\nfn f()->text!{{}}=\"{input}x\""), "T001");
    let p = checked(&format!(
        "module m\nfn f()->text!{{}}=concat(\"{input}\",\"!\")"
    ));
    assert_eq!(run(&p, "f", vec![], 8).unwrap_err().code, "trap.capacity");
    let escaped = r#""a(b\"\\\t\n\r""#;
    assert_eq!(module_value("text", escaped), escaped);
    for bad in [r#""\0""#, r#""\a""#, r#""open"#, "\"a\nb\""] {
        reject(&format!("module m\n{}", body("text", bad)), "P001");
    }
    let mut bad = b"module m\nfn f()->text!{}=\"ok\"".to_vec();
    let pos = bad.len() - 2;
    bad[pos] = 255;
    assert_eq!(check::compile(&bad).unwrap_err().code, "P001");
}

#[test]
fn enums_require_coverage_and_execute_one_arm() {
    let prefix = "module m\nenum mode(a,b,c)\nfn f()->u32!{}=";
    let p = checked(&format!(
        "{prefix}match(mode(b),a,div(1,0),b,42,c,sub(0,1))"
    ));
    let value = run(&p, "f", vec![], 3).unwrap();
    assert_eq!(value.value, Value::Word(42));
    for arms in ["a,1,c,3", "a,1,b,2,b,3", "a,1,c,3,b,2", "a,1,b,2,c,true"] {
        reject(&format!("{prefix}match(mode(a),{arms})"), "T001");
    }
    reject("module m\nenum state(a,a)", "N001");
    reject("module m\nstruct p(a:u32,a:u32)", "N001");
    reject("module m\nstruct p(a:p)", "T001");
    reject(
        "module m\nstruct a(x:u32)\nstruct b(x:u32)\nfn f()->a!{}=b(1)",
        "T001",
    );
}

#[test]
fn mutation_preserves_order_and_list_snapshot() {
    assert_eq!(module_value("u32", "var(x,1,add(x,seq(set(x,4),x)))"), "5");
    assert_eq!(
        module_value(
            "u32",
            "var(x,1,fold(4,i,a,0,seq(set(x,add(x,1)),add(a,x))))"
        ),
        "14"
    );
    assert_eq!(
        module_value(
            "list(u32,2)",
            "let(a,list(2,3),own(buf,a,let(done,edit(buf,v,write(v,0,9)),a)))"
        ),
        "list(2,3)"
    );
    assert_eq!(
        module_value(
            "list(u32,2)",
            "own(buf,list(1,2),let(done,edit(buf,v,write(v,0,9)),move(buf,fresh,freeze(fresh))))"
        ),
        "list(9,2)"
    );
    assert_eq!(
        module_value("bool", "own(buf,list(9),edit(buf,v,write(v,4294967295,2)))"),
        "false"
    );
    assert_eq!(
        module_value("option(list(u32,2))", "updated(list(1,2),2,1)"),
        "none"
    );
    reject("module m\nfn f()->unit!{}=let(v,1,set(v,2))", "R001");
    reject("module m\nfn f()->unit!{}=var(v,1,set(v,false))", "T001");
    reject("module m\nfn f()->unit!{}=set(true,unit)", "S001");
    reject("module m\nfn f()->unit!{}=seq(42,unit)", "T001");
}

#[test]
fn owner_and_loan_violations_fail_even_in_dead_code() {
    for expr in [
        "let(a,buf,unit)",
        "let(a,freeze(buf),let(b,freeze(buf),unit))",
        "move(buf,newbuf,let(a,freeze(buf),unit))",
        "edit(buf,v,borrow(buf,x,unit))",
        "borrow(buf,v,let(w,write(v,0,1),unit))",
        "borrow(buf,v,let(a,v,unit))",
        "borrow(buf,v,let(a,freeze(buf),unit))",
        "if(true,unit,let(copy,buf,unit))",
        "if(false,unit,let(a,freeze(buf),unit))",
        "fold(0,i,a,unit,let(b,freeze(buf),unit))",
        "let(a,freeze(buf),borrow(buf,v,unit))",
        "let(a,freeze(buf),move(buf,other,unit))",
    ] {
        reject(
            &format!("module m\nfn f()->unit!{{}}=own(buf,list(1),{expr})"),
            "R001",
        );
    }
    assert_eq!(
        module_value(
            "list(u32,1)",
            "own(buf,list(7),if(true,freeze(buf),freeze(buf)))"
        ),
        "list(7)"
    );
    assert_eq!(
        module_value(
            "u32",
            "own(buf,list(7),let(n,borrow(buf,v,len(v)),add(n,len(freeze(buf)))))"
        ),
        "2"
    );
}

#[test]
fn type_and_descriptor_bounds_are_checked_before_execution() {
    checked("module m\nfn f(xs:list(list(i32,64),64))->u32!{}=len(xs)");
    reject(
        "module m\nfn f(xs:list(list(i32,65),64))->u32!{}=len(xs)",
        "L001",
    );
    reject("module m\nfn f(xs:list(i32,0))->u32!{}=len(xs)", "L001");
    reject("module m\nfn f(xs:list(i32,257))->u32!{}=len(xs)", "L001");
    let mut src = "module layouts\nenum t0(a,b)\n".to_owned();
    for i in 1..=3 {
        let mut ty = format!("t{}", i - 1);
        for _ in 0..3 {
            ty = format!("result({ty},{ty})");
        }
        src += &format!("struct t{i}(f:{ty})\n");
    }
    src += "fn main(v:t3)->t3!{}=v\n";
    let p = checked(&src);
    let c = crate::codegen::emit(&p, 0, crate::codegen::Target::Host).unwrap();
    assert_eq!(c.matches("{PPM_VARIANT,").count(), 1);
    assert!(c.len() < 32 * 1024);
}

#[test]
fn comparing_alternatives_keeps_dependency_bytes_fixed_across_a_save() {
    use std::fs;
    let fixture = Fixture::new();
    let dir = &fixture.0;
    let dep = dir.join("dep.pep");
    let path = dir.join("main.pep");
    let file = path.to_str().unwrap();
    let src =
        "module app\nuse dep\nfn main()->u32!{}=0\nfn test_goal()->bool!{}=eq(main(),target())\n";
    let original = "module dep\nfn target()->u32!{}=1\nfn alt()->u32!{}=1\n";
    fs::write(&dep, original).unwrap();
    let first = check::compile_at(src.as_bytes(), file, &mut Default::default()).unwrap();
    fs::write(
        &dep,
        "module dep\nfn target()->u32!{}=2\nfn alt()->bool!{}=true\n",
    )
    .unwrap();
    let proposal = src.replace("=0", "=alt()");
    let live = check::compile_at(proposal.as_bytes(), file, &mut Default::default()).unwrap_err();
    assert_eq!(live.code, "T001");
    for expr in ["1", "alt()"] {
        let candidate = src.replace("=0", &format!("={expr}"));
        let pinned = check::compile_against(
            candidate.as_bytes(),
            file,
            &mut Default::default(),
            Some(&first.package),
        )
        .unwrap();
        assert_eq!(
            run(&pinned, "test_goal", vec![], 100).unwrap().value,
            Value::Bool(true)
        );
    }
    assert_eq!(first.package.confirm_imports().unwrap_err().code, "V001");
    fs::write(&dep, original).unwrap();
    first.package.confirm_imports().unwrap();
    fs::remove_file(dep).unwrap();
    assert_eq!(first.package.confirm_imports().unwrap_err().code, "V001");
}

#[test]
fn binding_references_do_not_add_expression_depth_or_consume_fuel() {
    let source = |n: usize, operation: &str| {
        format!(
            "module m\nfn main()->list(u32,1)!{{}}=own(buf,list(1),{}{operation}{})",
            "seq(unit,".repeat(n),
            ")".repeat(n)
        )
    };
    let p = checked(&source(62, "freeze(buf)"));
    let result = run(&p, "main", vec![], 128).unwrap();
    assert_eq!(result.value.to_string(), "list(1)");
    assert_eq!(result.steps, 128);
    assert_eq!(run(&p, "main", vec![], 127).unwrap_err().code, "L001");
    reject(&source(63, "freeze(buf)"), "L001");
    reject(&source(62, "freeze(other)"), "N001");
    for reference in ["true", "unit", "u8", "edit", "buf()", "1"] {
        reject(&source(0, &format!("freeze({reference})")), "S001");
    }
    // In K the same spelling still names an ordinary function with a real child.
    let k = "fn freeze(x:u32)->u32!{}=x\nfn main()->u32!{}=freeze(3)";
    assert_eq!(run(&checked(k), "main", vec![], 10).unwrap().steps, 3);
}

#[test]
fn collection_length_syntax_and_range_have_distinct_errors() {
    for prefix in ["array(u8,", "list(u32,"] {
        for bad in ["", "x", "1.0", "1.0e2", "-1", "true", "\"1\"", "01"] {
            let src = format!("module m\nfn f(v:{prefix}{bad}))->unit!{{}}=unit");
            assert_eq!(reject(&src, "P001").stage, "syntax");
        }
        for excessive in ["65536", "999999999999999999999999"] {
            let src = format!("module m\nfn f(v:{prefix}{excessive}))->unit!{{}}=unit");
            assert_eq!(reject(&src, "L001").stage, "syntax");
        }
    }
    checked("module m\nfn f(x:array(u8,0),y:list(u32,256))->unit!{}=unit");
    checked("fn f(x:array(u8,65535))->unit!{}=unit");
}

#[test]
fn native_storage_is_bounded_by_live_ranges_and_the_ceiling_is_inclusive() {
    use crate::codegen::{Target, emit};
    let repeated = |n: usize| {
        let scopes = (0..n)
            .map(|k| format!("own(buf{k},x,unit)"))
            .collect::<Vec<_>>()
            .join(",");
        let p = checked(&format!(
            "module m\nfn main(x:list(list(u32,256),16))->unit!{{}}=seq({scopes})"
        ));
        let generated = emit(&p, 0, Target::Host).unwrap();
        generated
            .lines()
            .find_map(|s| s.strip_prefix("#define PP_CELLS "))
            .unwrap()
            .parse::<usize>()
            .unwrap()
    };
    assert_eq!(repeated(2), repeated(64));
    assert!(repeated(64) < 3 * 4096);
    // 84 callers with a parameter, destination and argument, plus two
    // additional entry parameters and two blocks in the leaf = 256 blocks.
    let ty = "list(list(u32,256),16)";
    let mut src = format!("module tight\nfn main(x:{ty},y:{ty},z:{ty})->{ty}!{{}}=link1(x)\n");
    for i in 1..84 {
        src += &format!("fn link{i}(x:{ty})->{ty}!{{}}=link{}(x)\n", i + 1);
    }
    src += &format!("fn link84(x:{ty})->{ty}!{{}}=x");
    let exact = emit(&checked(&src), 0, Target::Host).unwrap();
    assert!(exact.contains("#define PP_CELLS 1048576\n"));
    let one_over = src.replacen("main(", "main(extra:u32,", 1);
    let error = emit(&checked(&one_over), 0, Target::Host).unwrap_err();
    assert_eq!((error.code, error.stage), ("L001", "native"));
    assert_eq!(error.symbol.as_deref(), Some("main"));
}

#[test]
fn repairs_compare_the_original_entry_and_their_checked_dependencies() {
    use std::fs;
    let fixture = Fixture::new();
    let dir = &fixture.0;
    let dep = dir.join("dep.pep");
    let path = dir.join("main.pep");
    let file = path.to_str().unwrap();
    let source = b"module app\nuse dep\nfn main()->u32!{}=add(one(),2";
    let fixed = b"module app\nuse dep\nfn main()->u32!{}=add(one(),2)";
    let original = b"module dep\nfn one()->u32!{}=1";
    fs::write(&dep, original).unwrap();
    fs::write(&path, source).unwrap();
    let suggest = || check::compile_at(source, file, &mut Default::default()).unwrap_err();
    let proposal = suggest();
    assert_eq!(proposal.edits.len(), 1);
    let first = check::compile_at(fixed, file, &mut Default::default()).unwrap();
    assert_eq!(proposal.edits[0].result_id, first.source_id);
    first.package.confirm_sources(file, source).unwrap();
    fs::write(&path, fixed).unwrap();
    assert!(suggest().edits.is_empty());
    assert_eq!(
        first
            .package
            .confirm_sources(file, source)
            .unwrap_err()
            .code,
        "V001"
    );
    fs::write(&path, source).unwrap();
    fs::write(&dep, b"module dep\nfn one()->u32!{}=2").unwrap();
    assert_eq!(
        first
            .package
            .confirm_sources(file, source)
            .unwrap_err()
            .code,
        "V001"
    );
    fs::write(&dep, original).unwrap();
    fs::remove_file(&path).unwrap();
    assert!(suggest().edits.is_empty());
    assert_eq!(
        first
            .package
            .confirm_sources(file, source)
            .unwrap_err()
            .code,
        "V001"
    );
    fs::remove_file(dep).unwrap();
}

#[test]
fn a_new_import_cannot_change_an_earlier_spelling_suggestion() {
    use std::fs;
    let fixture = Fixture::new();
    let dir = &fixture.0;
    let dep = dir.join("dep.pep");
    let path = dir.join("main.pep");
    let file = path.to_str().unwrap();
    let source = b"module app\nuse dep\nfn main()->u32!{}=count_up()\n";
    fs::write(&path, source).unwrap();
    fs::write(&dep, b"module dep\nfn other()->u32!{}=7").unwrap();
    let (module, package) = crate::package::load(source, file, &mut Default::default()).unwrap();
    let error =
        check::compile_against(source, file, &mut Default::default(), Some(&package)).unwrap_err();
    assert_eq!(error.code, "N001");
    fs::write(
        &dep,
        b"module dep\nfn count_up()->u32!{}=1\nfn count_us()->u32!{}=2\n",
    )
    .unwrap();
    let current = check::compile_at(source, file, &mut Default::default()).unwrap();
    assert_eq!(
        run(&current, "main", vec![], 10).unwrap().value,
        Value::Word(1)
    );
    let suggested = crate::repair::suggest(error, source, file, false, Some((&module, &package)));
    fs::remove_file(dep).unwrap();
    fs::remove_file(path).unwrap();
    assert!(suggested.edits.is_empty(), "{:?}", suggested.edits);
}

#[test]
fn branch_scratch_is_shared_while_the_selector_and_destination_stay_live() {
    use crate::codegen::{Target, emit};
    let ty = "list(list(u32,256),16)";
    let p = checked(&format!(
        "module branches\nfn main(x:{ty},b:bool)->{ty}!{{}}=if(b,x,x)"
    ));
    let generated = emit(&p, 0, Target::Host).unwrap();
    // Input and flag, result, selector, and space for just one arm.
    assert!(generated.contains("#define PP_CELLS 12290\n"));
    for (output, read) in [("u32", "len(v)"), ("option(list(u32,256))", "at(v,0)")] {
        let source =
            format!("module m\nfn main(xs:{ty})->{output}!{{}}=own(buf,xs,borrow(buf,v,{read}))");
        let p = checked(&source);
        let c = emit(&p, 0, Target::Host).unwrap();
        // Only the explicit copy into the new owner may copy all 4,096 cells.
        assert_eq!(c.matches(",4096);").count(), 1, "{read}");
    }
    let access = checked(
        "module m\nfn main()->option(u32)!{}=own(buf,list(1),edit(buf,v,at(v,let(done,write(v,0,2),0))))",
    );
    let result = run(&access, "main", vec![], 11).unwrap();
    assert_eq!(
        (result.value.to_string(), result.steps),
        ("some(1)".to_string(), 11)
    );
    let p = checked(include_str!("../verification/scopes.pep"));
    for (n, i, want, steps) in [
        (0, 0, "snapshot(list(1,2),list(1,2),\"seed\")", 36),
        (3, 1, "snapshot(list(1,2),list(1,42),\"edited\")", 82),
        (7, 2, "snapshot(list(1,2),list(1,2),\"edited\")", 154),
    ] {
        let args = vec![Value::Word(n), Value::Word(i)];
        let result = run(&p, "main", args.clone(), steps).unwrap();
        assert_eq!(result.value.to_string(), want);
        assert_eq!(result.steps, steps);
        let err = run(&p, "main", args, steps - 1).unwrap_err();
        assert_eq!((err.code, err.steps), ("L001", Some(steps - 1)));
    }
}

#[test]
fn reusing_an_immutable_caller_body_still_invalidates_its_test_closure() {
    use std::rc::Rc;
    let mut compiler = check::Incremental::default();
    let source =
        "module graph\nfn one()->u32!{}=1\nfn main()->u32!{}=one()\nfn other()->u32!{}=0\n";
    let before = compiler.update(source.as_bytes(), "graph.pep").unwrap();
    assert_eq!(before, [true, true, true]);
    let old = &compiler.previous.as_ref().unwrap().program;
    let caller = old.functions[1].body.clone();
    let leaf = old.functions[0].body.clone();
    let unchanged = compiler.update(source.as_bytes(), "graph.pep").unwrap();
    assert_eq!(unchanged, [false, false, false]);
    assert_eq!(compiler.parse.reused, 1);
    let after = source.replace("=1", "=2");
    let changed = compiler.update(after.as_bytes(), "graph.pep").unwrap();
    assert_eq!(changed, [true, true, false]);
    assert_eq!(compiler.parse.reused, 0);
    assert_eq!(compiler.reused, 2);
    let new = &compiler.previous.as_ref().unwrap().program;
    assert!(!Rc::ptr_eq(&leaf, &new.functions[0].body));
    assert!(Rc::ptr_eq(&caller, &new.functions[1].body));
    assert_eq!(run(new, "main", vec![], 2).unwrap().value, Value::Word(2));
}

#[test]
fn interpolation_handles_opposite_signs_and_exact_endpoints() {
    for (args, expected) in [
        ("-2.0e38,2.0e38,0.5", "0.0"),
        ("-2.0e38,2.0e38,0.0", "-1.99999994e38"),
        ("-2.0e38,2.0e38,1.0", "1.99999994e38"),
        ("1.0,1.0e-8,1.0", "9.99999994e-9"),
        ("33554432.0,1.0,1.0", "1.0"),
        ("-1.0,-1.0e-8,1.0", "-9.99999994e-9"),
        ("1.0,3.0,2.0", "5.0"),
    ] {
        let p = checked(&format!(
            "module demo\nuse math\nfn f()->f32!{{}}=lerp({args})"
        ));
        assert_eq!(
            run(&p, "f", vec![], 1000).unwrap().value.to_string(),
            expected,
            "{args}"
        );
    }
}

#[test]
fn norm_primitive_preserves_names_checks_types_and_charges_in_order() {
    let p = checked(
        "module demo\nuse geometry\nfn hypot3()->u32!{}=41\nfn f()->bool!{}=if(eq(hypot3(),41),eq(length(vec3(3.0,0.0,4.0)),5.0),false)",
    );
    assert_eq!(run(&p, "f", vec![], 100).unwrap().value, Value::Bool(true));
    let k = checked("fn hypot3()->u32!{}=1\nfn f()->u32!{}=hypot3()");
    assert_eq!(run(&k, "f", vec![], 100).unwrap().value, Value::Word(1));
    checked("module m\nstruct hypot3(n:u32)\nfn f()->hypot3!{}=hypot3(1)");
    checked("module m\nfn f(hypot3:f32)->f32!{}=hypot3");
    reject("module m\nfn f()->f32!{}=hypot3(1.0,2.0)", "S001");
    reject("module m\nfn f()->f32!{}=hypot3(1.0,2,3.0)", "T001");
    let ordered = checked("module m\nfn f()->f32!{}=hypot3(div(1.0,0.0),sqrt(-1.0),0.0)");
    assert_eq!(run(&ordered, "f", vec![], 3).unwrap_err().code, "L001");
    assert_eq!(
        run(&ordered, "f", vec![], 4).unwrap_err().code,
        "trap.divide_zero"
    );
}

#[test]
fn scaled_length_and_normalize_preserve_nonzero_axes() {
    for x in [
        "2.7e-23",
        "4.5e-23",
        "1.0e-23",
        "1.0e-45",
        "1.0e20",
        "3.4028235e38",
        "41.0",
    ] {
        let p = checked(&format!(
            "module demo\nuse geometry\nfn f()->option(vec3)!{{}}=normalize(vec3(0.0,-{x},0.0))\nfn g()->bool!{{}}=eq(length(vec3({x},0.0,0.0)),{x})"
        ));
        assert_eq!(
            run(&p, "f", vec![], 1000).unwrap().value.to_string(),
            "some(vec3(0.0,-1.0,0.0))",
            "{x}"
        );
        assert_eq!(
            run(&p, "g", vec![], 1000).unwrap().value.to_string(),
            "true",
            "{x}"
        );
    }
    let p = checked(
        "module demo\nuse geometry\nfn f()->option(vec3)!{}=normalize(vec3(0.0,0.0,0.0))\nfn g()->f32!{}=length(vec3(3.4028235e38,3.4028235e38,0.0))",
    );
    assert_eq!(
        run(&p, "f", vec![], 1000).unwrap().value.to_string(),
        "none"
    );
    assert_eq!(
        run(&p, "g", vec![], 1000).unwrap_err().code,
        "trap.nonfinite"
    );
}

struct Fixture(std::path::PathBuf);

impl Fixture {
    fn new() -> Self {
        use std::sync::atomic::{AtomicUsize, Ordering};
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let builder = &mut std::fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        loop {
            let path = std::env::temp_dir().join(format!(
                "pepola unit {} {}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            match builder.create(&path) {
                Ok(()) => return Self(path),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => panic!("{e}"),
            }
        }
    }
    fn put(&self, name: &str, source: &str) {
        std::fs::write(self.0.join(format!("{name}.pep")), source).unwrap();
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn imports_resolve_in_the_declaring_module_including_incremental_edits() {
    let dir = Fixture::new();
    let a = "module a\nstruct state(x:u32)\nfn helper()->state!{}=state(7)\nfn left()->u32!{}=field(helper(),x)\nfn test_value()->bool!{}=eq(left(),7)";
    dir.put("a", a);
    dir.put("b","module b\nenum state(slow,fast)\nfn helper()->state!{}=state(fast)\nfn right()->u32!{}=match(helper(),slow,0,fast,5)\nfn test_value()->bool!{}=eq(right(),5)");
    let path = dir.0.join("main.pep");
    let file = path.to_str().unwrap();
    let src = "module app\nuse a\nuse b\nfn main()->u32!{}=add(left(),right())\n";
    let mut inc = check::Incremental::default();
    let checked = |compiler: &check::Incremental| {
        let p = &compiler.previous.as_ref().unwrap().program;
        assert!(p.find("helper").is_none());
        assert!(p.find("a::helper").is_some());
        assert!(p.find("b::test_value").is_some());
        run(p, "main", vec![], 100).unwrap().value
    };
    inc.update(src.as_bytes(), file).unwrap();
    assert_eq!(checked(&inc), Value::Word(12));
    dir.put("a", &a.replace("state(7)", "state(9)"));
    let dirty = inc.update(src.as_bytes(), file).unwrap();
    assert_eq!(checked(&inc), Value::Word(14));
    assert_eq!(dirty, [true, true, true, true, false, false, false]);
    let fail = |decl: &str| {
        check::compile_at(
            format!("module app\nuse a\nuse b\n{decl}").as_bytes(),
            file,
            &mut Default::default(),
        )
        .unwrap_err()
    };
    assert_eq!(fail("fn main(helper:u32)->u32!{}=helper").code, "N001");
    for decl in [
        "fn main()->u32!{}=helper()",
        "fn main(x:state)->u32!{}=0",
        "fn main()->u32!{}=state(0)",
    ] {
        let err = fail(decl);
        assert_eq!(err.code, "N001", "{err:?}");
        assert!(
            err.message.contains("ambiguous")
                && err.message.contains("'a'")
                && err.message.contains("'b'"),
            "{err:?}"
        );
        assert!(err.origin.is_none());
    }
    dir.put(
        "b",
        "module b\nstruct state(x:u32)\nfn take(v:state)->u32!{}=field(v,x)",
    );
    assert_eq!(fail("fn main()->u32!{}=take(helper())").code, "T001");
}

#[test]
fn hidden_imports_do_not_leak_forms_or_reserve_names() {
    let dir = Fixture::new();
    dir.put(
        "a",
        "module a\nenum kind(sm,lg)\nstruct pt(x:u32,y:u32)\nfn helper(x:u32,y:u32)->u32!{}=x",
    );
    dir.put(
        "bridge",
        "module bridge\nuse a\nuse geometry\nuse math\nfn give()->u32!{}=min_u32(helper(7,9),9)",
    );
    let path = dir.0.join("main.pep");
    let check = |decl: &str| {
        check::compile_at(
            format!("module math\nuse bridge\n{decl}").as_bytes(),
            path.to_str().unwrap(),
            &mut Default::default(),
        )
    };
    for call in ["helper(1)", "pt(1)", "kind(1)", "length()"] {
        let err = check(&format!("fn main(pt:u32)->u32!{{}}={call}")).unwrap_err();
        assert_eq!((err.code, err.stage), ("N001", "imports"), "{err:?}");
    }
    let err = check("fn main()->u32!{}=helper").unwrap_err();
    assert!(err.message.contains("unbound value"), "{err:?}");
    let p=check("fn vec3()->u32!{}=give()\nfn length()->u32!{}=vec3()\nfn min_u32()->u32!{}=length()\nfn main()->u32!{}=min_u32()").unwrap();
    assert_eq!(run(&p, "main", vec![], 100).unwrap().value, Value::Word(7));
    assert_eq!(
        run(&p, "min_u32", vec![], 100).unwrap().value,
        Value::Word(7)
    );
}

#[test]
fn module_headers_and_conflicts_report_the_editable_declaration() {
    for decl in ["fn min_u32()->u32!{}=0", "struct min_u32(x:u32)"] {
        let s = format!("module app\nuse math\n{decl}");
        let err = reject(&s, "N001");
        assert!(err.origin.is_none());
        assert_eq!(err.source.unwrap().start, s.find("min_u32").unwrap());
        assert!(err.message.contains("math"));
    }
    for kw in ["module", "fn", "use", "struct", "enum"] {
        reject(&format!("module {kw}\nfn main()->u32!{{}}=0"), "P001");
    }
    checked("module math\nuse math\nfn main()->u32!{}=min_u32(9,10)");
    let err = reject("module m\nstruct a(x:b)\nstruct b(y:u32)", "T001");
    assert!(err.message.contains("defined before use"));
    let err = reject("module m\nstruct a(x:b)", "T001");
    assert!(err.message.contains("unknown type"));
}

#[test]
fn qualified_entry_names_survive_unrelated_import_changes() {
    let dir = Fixture::new();
    let path = dir.0.join("main.pep");
    dir.put("helper", "module helper\nfn min_u32(a:u32,b:u32)->u32!{}=7");
    for uses in ["", "use helper", "use math"] {
        dir.put("bridge", &format!("module bridge\n{uses}"));
        let p = check::compile_at(
            b"module math\nuse bridge\nfn min_u32(a:u32,b:u32)->u32!{}=42",
            path.to_str().unwrap(),
            &mut Default::default(),
        )
        .unwrap();
        assert_eq!(p.find("root::math::min_u32"), Some(0));
        assert_eq!(p.find("min_u32"), Some(0));
        if uses == "use math" {
            assert_eq!(
                run(
                    &p,
                    "math::min_u32",
                    vec![Value::Word(1), Value::Word(2)],
                    100
                )
                .unwrap()
                .value,
                Value::Word(1)
            );
        } else {
            assert!(p.find("math::min_u32").is_none());
        }
    }
    let mut inc = check::Incremental::default();
    let src = b"module local\nuse math\nfn main()->u32!{}=min_u32(1,2)";
    for _ in 0..2 {
        inc.update(src, "std/math.pep").unwrap();
    }
    assert_eq!(inc.parse.reused, 2);
    assert_eq!(
        inc.previous.as_ref().unwrap().program.find("local::main"),
        Some(0)
    );
}
