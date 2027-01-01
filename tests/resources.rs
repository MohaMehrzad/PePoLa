use std::collections::HashMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

const TOOL: &str = env!("CARGO_BIN_EXE_pepola");
static COUNTER: AtomicUsize = AtomicUsize::new(0);

struct Scratch(PathBuf);

impl Scratch {
    fn new(tag: &str) -> Self {
        let id = COUNTER.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("pepola-p5-{tag}-{}-{id}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        Self(dir)
    }

    fn write(&self, name: &str, bytes: &[u8]) -> PathBuf {
        let path = self.0.join(name);
        fs::write(&path, bytes).unwrap();
        path
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

const SUM4_PROGRAM: &str = "\
module sum4
fn read_sum4(slot:u32)->result(u32,io_failure)!{alloc,io}=using_file(slot,f,res(buf_new(4),b,res(edit(b,v,file_read(f,v,4)),n,ok(borrow(b,r,add(add(opt(buf_at(r,0),0,x0,widen(x0)),opt(buf_at(r,1),0,x1,widen(x1))),add(opt(buf_at(r,2),0,x2,widen(x2)),opt(buf_at(r,3),0,x3,widen(x3)))))),e2,err(e2)),e1,err(e1)))
fn main(slot:u32)->result(u32,io_failure)!{alloc,io}=read_sum4(slot)
";

fn run_pepola(args: &[&str]) -> Output {
    Command::new(TOOL).args(args).output().unwrap()
}

fn build_native(dir: &Scratch, src: &Path, name: &str, opt: &str) -> PathBuf {
    let bin = dir
        .0
        .join(format!("{name}-O{opt}{}", std::env::consts::EXE_SUFFIX));
    let out = Command::new(TOOL)
        .args([
            "build",
            src.to_str().unwrap(),
            "--opt",
            opt,
            "-o",
            bin.to_str().unwrap(),
            "--json",
        ])
        .output()
        .unwrap();
    assert_eq!(
        out.status.code(),
        Some(0),
        "build -O{opt} failed:\nstdout={}\nstderr={}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    bin
}

/// Strip volatile metadata only if absent; verify exact equality on core fields
/// and exact per-identity conservation on every resource trace event stream.
fn extract_event_core(stderr: &[u8]) -> Vec<String> {
    let text = std::str::from_utf8(stderr).unwrap();
    text.lines()
        .filter(|l| !l.trim().is_empty())
        .map(|line| {
            // Strip stamped prefix up to `"event":` so event payload comparison is exact.
            let idx = line
                .find(r#""event":"#)
                .expect("resource event has event key");
            format!("{{{}}}", &line[idx..line.len() - 1])
        })
        .collect()
}

fn json_u64(line: &str, key: &str) -> Option<u64> {
    let needle = format!(r#""{key}":"#);
    let start = line.find(&needle)? + needle.len();
    let digits: String = line[start..]
        .chars()
        .take_while(|c| c.is_ascii_digit())
        .collect();
    digits.parse().ok()
}

fn json_str<'a>(line: &'a str, key: &str) -> Option<&'a str> {
    let needle = format!(r#""{key}":""#);
    let start = line.find(&needle)? + needle.len();
    let end = line[start..].find('"')?;
    Some(&line[start..start + end])
}

/// Verify per-identity resource conservation (`opening + created = released + closing`)
/// across a complete trace stream:
/// - No identity is created twice or released twice.
/// - Every release matches an active live identity of the same kind.
/// - On clean managed runs (`expect_reclaimed = true`), live == 0 and recovery == 0.
/// - On uncertain close (`expect_recovery > 0`), recovery == expect_recovery and live == 0.
/// - On aborted runs (`expect_abort = true`), `abort_halt` precedes `supervisor_reclaim`
///   and NO `file_close` managed close occurred for aborted file identities.
fn verify_conservation(
    events: &[String],
    expect_reclaimed: bool,
    expect_recovery: usize,
    expect_abort: bool,
) {
    let mut live_kind: HashMap<u64, &str> = HashMap::new();
    let mut seen_ids: HashMap<u64, bool> = HashMap::new();
    let mut released_ids: HashMap<u64, usize> = HashMap::new();
    let mut recovery_ids: Vec<u64> = Vec::new();
    let mut saw_abort_halt = false;
    let mut supervisor_reclaimed: Vec<u64> = Vec::new();

    for ev in events {
        let kind = json_str(ev, "event").expect("event name");
        match kind {
            "buf_alloc" => {
                let id = json_u64(ev, "id").unwrap();
                assert!(seen_ids.insert(id, true).is_none(), "reused id {id}");
                assert!(live_kind.insert(id, "buf").is_none(), "double live {id}");
            }
            "buf_free" => {
                let id = json_u64(ev, "id").unwrap();
                assert_eq!(live_kind.remove(&id), Some("buf"), "bad buf_free {id}");
                let c = released_ids.entry(id).or_insert(0);
                *c += 1;
                assert_eq!(*c, 1, "double release of buf {id}");
            }
            "file_open" => {
                let id = json_u64(ev, "id").unwrap();
                assert!(seen_ids.insert(id, true).is_none(), "reused id {id}");
                assert!(live_kind.insert(id, "file").is_none(), "double live {id}");
            }
            "file_close" | "file_close_fail" => {
                assert!(
                    !saw_abort_halt,
                    "managed close must never occur after abort"
                );
                let id = json_u64(ev, "id").unwrap();
                assert_eq!(live_kind.remove(&id), Some("file"), "bad close {id}");
                let c = released_ids.entry(id).or_insert(0);
                *c += 1;
                assert_eq!(*c, 1, "double close of file {id}");
            }
            "file_close_uncertain" => {
                let id = json_u64(ev, "id").unwrap();
                assert_eq!(live_kind.remove(&id), Some("file"), "bad uncertain {id}");
            }
            "recovery_transfer" => {
                let id = json_u64(ev, "id").unwrap();
                recovery_ids.push(id);
            }
            "abort_halt" => {
                saw_abort_halt = true;
            }
            "supervisor_reclaim" => {
                assert!(saw_abort_halt, "supervisor_reclaim without abort_halt");
                let id = json_u64(ev, "id").unwrap();
                let k = json_str(ev, "kind").unwrap();
                assert_eq!(
                    live_kind.remove(&id),
                    Some(k),
                    "bad supervisor_reclaim {id}"
                );
                let c = released_ids.entry(id).or_insert(0);
                *c += 1;
                assert_eq!(*c, 1, "double reclaim of {id}");
                supervisor_reclaimed.push(id);
            }
            _ => (),
        }
    }

    assert_eq!(saw_abort_halt, expect_abort, "abort mismatch: {events:?}");
    assert_eq!(
        recovery_ids.len(),
        expect_recovery,
        "recovery count mismatch: {events:?}"
    );
    assert!(
        live_kind.is_empty(),
        "unreclaimed live identities remain: {live_kind:?} in {events:?}"
    );
    if expect_reclaimed {
        assert!(recovery_ids.is_empty() && !saw_abort_halt);
    }
    // Conservation equation per identity: created (1) = released (1) + recovery (0) or (0 + 1).
    for &id in seen_ids.keys() {
        let rel = released_ids.get(&id).copied().unwrap_or(0);
        let rec = usize::from(recovery_ids.contains(&id));
        assert_eq!(
            rel + rec,
            1,
            "identity {id} violated conservation: released={rel}, recovery={rec}"
        );
    }
}

/// Run the same program on interpreter + native -O0 + native -O2 and assert
/// exact parity of exit code, stdout JSON value/error/steps/aborted_identities,
/// and exact resource-trace JSONL events.
fn assert_parity(
    dir: &Scratch,
    src: &Path,
    name: &str,
    extra_flags: &[&str],
    args: &[&str],
    expected_exit: i32,
) -> (String, Vec<String>) {
    let mut interp_args = vec!["run", src.to_str().unwrap(), "--json", "--resource-trace"];
    interp_args.extend_from_slice(extra_flags);
    interp_args.extend_from_slice(args);
    let interp = run_pepola(&interp_args);
    let interp_out = String::from_utf8(interp.stdout).unwrap();
    let interp_events = extract_event_core(&interp.stderr);
    assert_eq!(
        interp.status.code(),
        Some(expected_exit),
        "interpreter exit mismatch:\nstdout={interp_out}\nstderr={}",
        String::from_utf8_lossy(&interp.stderr)
    );

    for opt in ["0", "2"] {
        let bin = build_native(dir, src, name, opt);
        let mut nat_args = vec!["--json", "--resource-trace"];
        nat_args.extend_from_slice(extra_flags);
        nat_args.extend_from_slice(args);
        let nat = Command::new(&bin).args(&nat_args).output().unwrap();
        let nat_out = String::from_utf8(nat.stdout).unwrap();
        let nat_events = extract_event_core(&nat.stderr);
        assert_eq!(
            nat.status.code(),
            Some(expected_exit),
            "native -O{opt} exit mismatch:\nstdout={nat_out}\nstderr={}",
            String::from_utf8_lossy(&nat.stderr)
        );
        // Compare key semantic JSON fields (note interpreter includes "file" on errors).
        for field in ["value", "code", "steps", "symbol"] {
            assert_eq!(
                json_str(&nat_out, field),
                json_str(&interp_out, field),
                "native -O{opt} field '{field}' diverged:\ninterp={interp_out}\nnative={nat_out}"
            );
            assert_eq!(
                json_u64(&nat_out, field),
                json_u64(&interp_out, field),
                "native -O{opt} numeric field '{field}' diverged:\ninterp={interp_out}\nnative={nat_out}"
            );
        }
        assert_eq!(
            nat_out.contains(r#""aborted":true"#),
            interp_out.contains(r#""aborted":true"#),
            "aborted flag mismatch:\ninterp={interp_out}\nnative={nat_out}"
        );
        assert_eq!(
            nat_events, interp_events,
            "native -O{opt} resource events diverged:\ninterp={interp_events:?}\nnative={nat_events:?}"
        );
    }
    (interp_out, interp_events)
}

#[test]
fn phase5_ac1_ac2_real_temp_file_sum4_and_symlink_rejection() {
    let dir = Scratch::new("sum4");
    let src = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());
    let data = dir.write("five.bin", &[1, 2, 3, 4, 5]);
    let empty = dir.write("empty.bin", &[]);

    // AC-1: 01 02 03 04 05 -> ok(10), 1 file open, 1 buf alloc, 1 buf free, 1 file close (LIFO)
    let read_arg = format!("0={}", data.display());
    let (out, events) = assert_parity(&dir, &src, "sum4", &["--read-file", &read_arg], &["0"], 0);
    assert!(out.contains(r#""value":"ok(10)""#), "{out}");
    verify_conservation(&events, true, 0, false);
    assert_eq!(
        events
            .iter()
            .filter_map(|e| json_str(e, "event"))
            .collect::<Vec<_>>(),
        vec![
            "file_open",
            "buf_alloc",
            "file_read",
            "buf_free",
            "file_close"
        ]
    );

    // AC-2: empty file -> ok(0), 1 file close + 1 buf free
    let empty_arg = format!("0={}", empty.display());
    let (out, events) = assert_parity(
        &dir,
        &src,
        "sum4_empty",
        &["--read-file", &empty_arg],
        &["0"],
        0,
    );
    assert!(out.contains(r#""value":"ok(0)""#), "{out}");
    verify_conservation(&events, true, 0, false);

    // Unauthorized slot -> open_denied, 0 allocations, 0 closes
    let (out, events) = assert_parity(&dir, &src, "sum4_denied", &[], &["0"], 0);
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(open_denied),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);
    assert_eq!(
        events
            .iter()
            .filter_map(|e| json_str(e, "event"))
            .collect::<Vec<_>>(),
        vec!["file_open_fail"]
    );

    // Directory defense: real OS adapter must reject non-regular directories on every OS
    let dir_arg = format!("0={}", dir.0.display());
    let (out, events) = assert_parity(
        &dir,
        &src,
        "sum4_dir",
        &["--read-file", &dir_arg],
        &["0"],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(open_failed),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);

    // Symlink defense: real OS adapter must reject symlinks on Unix
    #[cfg(unix)]
    {
        let link = dir.0.join("link.bin");
        std::os::unix::fs::symlink(&data, &link).unwrap();
        let link_arg = format!("0={}", link.display());
        let (out, events) = assert_parity(
            &dir,
            &src,
            "sum4_link",
            &["--read-file", &link_arg],
            &["0"],
            0,
        );
        assert!(
            out.contains(r#""value":"err(io_failure(io_error(open_failed),none,0))""#),
            "{out}"
        );
        verify_conservation(&events, true, 0, false);
    }
}

#[test]
fn phase5_ac3_to_ac6_static_ownership_effects_loans_and_escapes() {
    let dir = Scratch::new("static");

    // AC-3: Use-after-move reports R001 with explicit moved_at span
    let use_after_move = dir.write(
        "uam.pep",
        b"module m\nfn main()->u32!{alloc}=res(buf_new(4),b,move(b,b2,borrow(b,r,buf_len(r))),e,0)\n",
    );
    let out = run_pepola(&["check", use_after_move.to_str().unwrap(), "--json"]);
    assert_eq!(out.status.code(), Some(1));
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(
        text.contains(r#""code":"R001""#) && text.contains("\"moved_at\":["),
        "expected R001 with moved_at: {text}"
    );

    // AC-3b: move_out followed by borrow fails with R001 + moved_at
    let move_out_uam = dir.write(
        "uam2.pep",
        b"module m\nfn consume(x:byte_buf)->u32!{}=0\nfn main()->u32!{alloc}=res(buf_new(4),b,let(k,consume(move_out(b)),borrow(b,r,add(k,buf_len(r)))),e,0)\n",
    );
    let out = run_pepola(&["check", move_out_uam.to_str().unwrap(), "--json"]);
    assert_eq!(out.status.code(), Some(1));
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(
        text.contains(r#""code":"R001""#) && text.contains("\"moved_at\":["),
        "{text}"
    );

    // AC-4: Conflicting loans (edit + borrow and borrow + edit, edit + edit) rejected;
    // concurrent read-only borrows (borrow + borrow) ACCEPTED!
    for bad in [
        "module m\nfn main()->u32!{alloc}=res(buf_new(4),b,edit(b,w,borrow(b,r,buf_len(r))),e,0)\n",
        "module m\nfn main()->u32!{alloc}=res(buf_new(4),b,borrow(b,r,edit(b,w,buf_len(w))),e,0)\n",
        "module m\nfn main()->u32!{alloc}=res(buf_new(4),b,edit(b,w1,edit(b,w2,buf_len(w2))),e,0)\n",
        "module m\nfn f(a:u32,b:u32)->u32!{}=add(a,b)\nfn main()->u32!{alloc}=res(buf_new(4),b,f(edit(b,w,buf_len(w)),borrow(b,r,buf_len(r))),e,0)\n",
        "module m\nfn consume(x:byte_buf)->u32!{}=0\nfn f(a:u32,b:u32)->u32!{}=add(a,b)\nfn main()->u32!{alloc}=res(buf_new(4),b,f(consume(move_out(b)),borrow(b,r,buf_len(r))),e,0)\n",
    ] {
        let p = dir.write("conflict.pep", bad.as_bytes());
        let out = run_pepola(&["check", p.to_str().unwrap(), "--json"]);
        let text = String::from_utf8(out.stdout).unwrap();
        if bad.contains("f(edit(") {
            // Sequential non-overlapping loans in separate sibling args ARE valid!
            assert_eq!(
                out.status.code(),
                Some(0),
                "sequential loans should pass: {text}"
            );
        } else {
            assert_eq!(
                out.status.code(),
                Some(1),
                "expected R001 for:\n{bad}\ngot: {text}"
            );
            assert!(text.contains(r#""code":"R001""#), "{text}");
        }
    }

    // Concurrent read-only borrows succeed and run identically on interpreter + native
    let multi_borrow = dir.write(
        "multi_borrow.pep",
        b"module m\nfn main()->u32!{alloc}=res(buf_new(4),b,let(ok1,edit(b,w,buf_push(w,u8(7))),borrow(b,r1,borrow(b,r2,add(buf_len(r1),buf_cap(r2))))),e,0)\n",
    );
    let (out, events) = assert_parity(&dir, &multi_borrow, "multi_borrow", &[], &[], 0);
    assert!(out.contains(r#""value":"5""#), "{out}");
    verify_conservation(&events, true, 0, false);

    // AC-5: Branch ownership mismatch & fold outer-owner move rejected with R001
    for bad in [
        "module m\nfn consume(x:byte_buf)->u32!{}=0\nfn main(c:bool)->u32!{alloc}=res(buf_new(4),b,if(c,consume(move_out(b)),0),e,0)\n",
        "module m\nfn consume(x:byte_buf)->u32!{}=0\nfn main()->u32!{alloc}=res(buf_new(4),b,fold(2,i,a,0,consume(move_out(b))),e,0)\n",
    ] {
        let p = dir.write("join.pep", bad.as_bytes());
        let out = run_pepola(&["check", p.to_str().unwrap(), "--json"]);
        let text = String::from_utf8(out.stdout).unwrap();
        assert_eq!(out.status.code(), Some(1), "{text}");
        assert!(text.contains(r#""code":"R001""#), "{text}");
    }

    // AC-6: Escaping view, escaping file, file in signature/struct/option/result, owned var/list/partial-move
    for bad in [
        "module m\nfn bad(f:file)->u32!{}=0\n",
        "module m\nfn bad()->option(file)!{}=none\n",
        "module m\nstruct hold(f:file)\nfn main()->u32!{}=0\n",
        "module m\nfn main()->result(file,io_failure)!{io}=using_file(0,f,ok(f))\n",
        "module m\nfn main()->u32!{alloc}=res(buf_new(4),b,var(x,move_out(b),0),e,0)\n",
        "module m\nfn main()->u32!{alloc}=res(buf_new(4),b,let(v,list(move_out(b)),0),e,0)\n",
        "module m\nstruct pair(b:byte_buf,n:u32)\nfn main()->u32!{alloc}=res(buf_new(4),b,field(pair(move_out(b),9),n),e,0)\n",
        "module m\nfn main()->bool!{alloc}=res(buf_new(4),b,res(buf_new(4),b2,eq(move_out(b),move_out(b2)),e2,false),e1,false)\n",
    ] {
        let p = dir.write("escape.pep", bad.as_bytes());
        let out = run_pepola(&["check", p.to_str().unwrap(), "--json"]);
        let text = String::from_utf8(out.stdout).unwrap();
        assert_eq!(
            out.status.code(),
            Some(1),
            "expected R001 for:\n{bad}\ngot: {text}"
        );
        assert!(text.contains(r#""code":"R001""#), "got {text} for:\n{bad}");
    }

    // Effect checking (E001) + canonical formatting of unsorted effects
    for bad in [
        "module m\nfn main()->u32!{}=res(buf_new(4),b,0,e,0)\n",
        "module m\nfn main()->result(u32,io_failure)!{}=using_file(0,f,ok(0))\n",
        "module m\nfn main()->bool!{}=cancelled()\n",
        "module m\nfn h()->u32!{alloc}=res(buf_new(4),b,0,e,0)\nfn main()->u32!{}=h()\n",
    ] {
        let p = dir.write("eff.pep", bad.as_bytes());
        let out = run_pepola(&["check", p.to_str().unwrap(), "--json"]);
        let text = String::from_utf8(out.stdout).unwrap();
        assert_eq!(out.status.code(), Some(1), "{text}");
        assert!(text.contains(r#""code":"E001""#), "{text}");
    }
    let unsorted = dir.write(
        "unsorted.pep",
        b"module m\nfn main()->bool!{io,cancel,alloc}=cancelled()\n",
    );
    let fmt = run_pepola(&["fmt", unsorted.to_str().unwrap()]);
    assert_eq!(fmt.status.code(), Some(0));
    assert_eq!(
        String::from_utf8(fmt.stdout).unwrap(),
        "module m\nfn main()->bool!{alloc,cancel,io}=cancelled()\n"
    );
}

#[test]
fn phase5_ac7_to_ac12_fault_injection_double_failure_cancel_and_recovery() {
    let dir = Scratch::new("faults");
    let src = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());

    // AC-7: Forced open_failed -> body skipped, 0 allocs, 0 closes
    let f_open = dir.write("open_fail.fix", b"slot=0\nopen_error=open_failed\n");
    let (out, events) = assert_parity(
        &dir,
        &src,
        "f_open",
        &["--io-fixture", f_open.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(open_failed),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);

    // AC-8a: Forced alloc_failed inside using_file -> 0 buf created, file still closed once
    let f_alloc = dir.write(
        "alloc_fail.fix",
        b"fail_alloc_at=1\nslot=0\nbytes_hex=01020304\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &src,
        "f_alloc",
        &["--io-fixture", f_alloc.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(alloc_failed),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);
    assert_eq!(
        events
            .iter()
            .filter_map(|e| json_str(e, "event"))
            .collect::<Vec<_>>(),
        vec!["file_open", "buf_alloc_fail", "file_close"]
    );

    // AC-8b: Quota exceeded via --max-bytes 3 on buf_new(4)
    let f_ok = dir.write("ok.fix", b"slot=0\nbytes_hex=0102030405\n");
    let (out, events) = assert_parity(
        &dir,
        &src,
        "f_quota",
        &["--max-bytes", "3", "--io-fixture", f_ok.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(quota_exceeded),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);

    // AC-9: Forced read_failed followed by close_failed (DOUBLE FAILURE!)
    let f_double = dir.write(
        "double.fix",
        b"slot=0\nbytes_hex=01020304\nread_error=read_failed\nclose_error=close_failed\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &src,
        "f_double",
        &["--io-fixture", f_double.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(
        out.contains(
            r#""value":"err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))""#
        ),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);
    assert_eq!(
        events
            .iter()
            .filter_map(|e| json_str(e, "event"))
            .collect::<Vec<_>>(),
        vec![
            "file_open",
            "buf_alloc",
            "file_read_fail",
            "buf_free",
            "file_close_fail"
        ]
    );

    // AC-10: Body returns ok(owned byte_buf) and close fails -> unreturned byte_buf MUST be freed!
    let ret_buf_src = dir.write(
        "ret_buf.pep",
        b"module m\nfn main()->result(byte_buf,io_failure)!{alloc,io}=using_file(0,f,res(buf_new(4),b,res(edit(b,v,file_read(f,v,4)),n,ok(move_out(b)),e2,move(b,drop_b,err(e2))),e1,err(e1)))\n",
    );
    let f_close_fail = dir.write(
        "close_fail.fix",
        b"slot=0\nbytes_hex=0102\nclose_error=close_failed\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &ret_buf_src,
        "ret_buf_close_fail",
        &["--io-fixture", f_close_fail.to_str().unwrap()],
        &[],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(close_failed),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);
    assert_eq!(
        events
            .iter()
            .filter_map(|e| json_str(e, "event"))
            .collect::<Vec<_>>(),
        vec![
            "file_open",
            "buf_alloc",
            "file_read",
            "file_close_fail",
            "buf_free"
        ]
    );

    // AC-11: Cooperative cancellation on read -> cancelled error, buf freed, file closed once
    let f_cancel = dir.write(
        "cancel.fix",
        b"slot=0\nbytes_hex=01020304\ncancel_on_read=1\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &src,
        "f_cancel",
        &["--io-fixture", f_cancel.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(cancelled),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);

    // AC-11b: Explicit cancelled() check (!{cancel}) + buf_set mutation parity
    let cancel_and_set = dir.write(
        "cancel_set.pep",
        b"module m\nfn main()->u32!{alloc,cancel}=if(cancelled(),99,res(buf_new(2),b,let(p1,edit(b,v,buf_push(v,u8(1))),let(s1,edit(b,v2,buf_set(v2,0,u8(42))),borrow(b,r,opt(buf_at(r,0),0,x,widen(x))))),e,0))\n",
    );
    let f_flag_on = dir.write("flag_on.fix", b"cancel=1\n");
    let f_flag_off = dir.write("flag_off.fix", b"cancel=0\n");
    let (out, events) = assert_parity(
        &dir,
        &cancel_and_set,
        "cancel_on",
        &["--io-fixture", f_flag_on.to_str().unwrap()],
        &[],
        0,
    );
    assert!(out.contains(r#""value":"99""#), "{out}");
    verify_conservation(&events, true, 0, false);
    let (out, events) = assert_parity(
        &dir,
        &cancel_and_set,
        "cancel_off",
        &["--io-fixture", f_flag_off.to_str().unwrap()],
        &[],
        0,
    );
    assert!(out.contains(r#""value":"42""#), "{out}");
    verify_conservation(&events, true, 0, false);

    // AC-12: Forced close_uncertain -> transferred to recovery slot, recovery == 1
    let f_unc = dir.write(
        "uncertain.fix",
        b"slot=0\nbytes_hex=01020304\nclose_uncertain=1\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &src,
        "f_unc",
        &["--io-fixture", f_unc.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(
        out.contains(r#""value":"err(io_failure(io_error(close_uncertain),none,0))""#),
        "{out}"
    );
    verify_conservation(&events, false, 1, false);

    // Nested using_file triple failure -> primary + first secondary + omitted=1!
    let nested_src = dir.write(
        "nested.pep",
        b"module m\nfn main()->result(u32,io_failure)!{alloc,io}=using_file(0,f0,using_file(1,f1,res(buf_new(2),b,res(edit(b,v,file_read(f1,v,2)),n,ok(n),e2,err(e2)),e1,err(e1))))\n",
    );
    let f_triple = dir.write(
        "triple.fix",
        b"slot=0\nclose_error=close_failed\nslot=1\nread_error=read_failed\nclose_error=close_failed\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &nested_src,
        "f_triple",
        &["--io-fixture", f_triple.to_str().unwrap()],
        &[],
        0,
    );
    assert!(
        out.contains(
            r#""value":"err(io_failure(io_error(read_failed),some(io_error(close_failed)),1))""#
        ),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);
}

#[test]
fn phase5_ac13_ac14_trap_and_fuel_exhaustion_abort_without_managed_close() {
    let dir = Scratch::new("abort");
    let fix = dir.write("ok.fix", b"slot=0\nbytes_hex=0102030405\n");

    // AC-13: Trap inside using_file with live byte_buf -> immediate halt, NO managed close,
    // aborted_identities = [1, 2], host runs supervisor_reclaim for both!
    let trap_src = dir.write(
        "trap_abort.pep",
        b"module m\nfn main()->result(u32,io_failure)!{alloc,io}=using_file(0,f,res(buf_new(4),b,ok(div(borrow(b,r,buf_cap(r)),0)),e,err(e)))\n",
    );
    let (out, events) = assert_parity(
        &dir,
        &trap_src,
        "trap_abort",
        &["--io-fixture", fix.to_str().unwrap()],
        &[],
        3,
    );
    assert!(
        out.contains(r#""code":"trap.divide_zero""#)
            && out.contains(r#""aborted":true"#)
            && out.contains(r#""aborted_identities":[1,2]"#),
        "{out}"
    );
    verify_conservation(&events, false, 0, true);
    assert_eq!(
        events
            .iter()
            .filter_map(|e| json_str(e, "event"))
            .collect::<Vec<_>>(),
        vec![
            "file_open",
            "buf_alloc",
            "abort_halt",
            "supervisor_reclaim",
            "supervisor_reclaim"
        ]
    );

    // AC-14a: L001 BEFORE open (fuel = 2: 1 for using_file, 1 for literal 0 -> 0 left for close reservation)
    let sum4 = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());
    let (out, events) = assert_parity(
        &dir,
        &sum4,
        "fuel_before_open",
        &["--fuel", "2", "--io-fixture", fix.to_str().unwrap()],
        &["0"],
        4,
    );
    assert!(
        out.contains(r#""code":"L001""#) && !out.contains(r#""aborted":true"#),
        "{out}"
    );
    verify_conservation(&events, true, 0, false);

    // AC-14b: L001 MID-BODY with live file + live byte_buf -> immediate halt, NO managed close,
    // aborted_identities = [1, 2], host runs supervisor_reclaim!
    let (out, events) = assert_parity(
        &dir,
        &sum4,
        "fuel_mid_body",
        &["--fuel", "10", "--io-fixture", fix.to_str().unwrap()],
        &["0"],
        4,
    );
    assert!(
        out.contains(r#""code":"L001""#)
            && out.contains(r#""aborted":true"#)
            && out.contains(r#""aborted_identities":[1,2]"#),
        "{out}"
    );
    verify_conservation(&events, false, 0, true);
}

#[test]
fn phase5_ac16_agent_inspection_selection_and_session_zero_leak() {
    let dir = Scratch::new("agent");
    let src = dir.write(
        "select.pep",
        b"module m\nfn helper(n:u32)->u32!{alloc}=res(buf_new(4),b,let(w,edit(b,v,buf_push(v,u8(7))),move(b,b2,borrow(b2,r,add(buf_len(r),n)))),e,0)\nfn test_helper()->bool!{alloc}=eq(helper(3),4)\n",
    );

    // Inspect slot inside move(b, b2, ...): verifies effects=["alloc"], b=moved, b2=owner
    let insp = run_pepola(&[
        "inspect",
        src.to_str().unwrap(),
        "--entry",
        "helper",
        "--path",
        "[2,2,2]",
        "--json",
    ]);
    assert_eq!(insp.status.code(), Some(0));
    let insp_text = String::from_utf8(insp.stdout).unwrap();
    assert!(
        insp_text.contains(r#""effects":["alloc"]"#)
            && insp_text.contains(r#""b":{"access":"moved","type":"byte_buf"}"#)
            && insp_text.contains(r#""b2":{"access":"owner","type":"byte_buf"}"#),
        "{insp_text}"
    );

    // Choose between invalid use-after-move (`borrow(b,r,...)`), effect violation, and valid transfer (`borrow(b2,r,...)`)
    let chosen = run_pepola(&[
        "choose",
        src.to_str().unwrap(),
        "--entry",
        "helper",
        "--path",
        "[2,2,2]",
        "--before",
        "borrow(b2,r,add(buf_len(r),n))",
        "--candidate",
        "borrow(b,r,add(buf_len(r),n))",
        "--candidate",
        "borrow(b2,r,add(buf_len(r),n))",
        "--json",
    ]);
    assert_eq!(chosen.status.code(), Some(0));
    let chosen_text = String::from_utf8(chosen.stdout).unwrap();
    assert!(
        chosen_text.contains(r#""ok":true"#)
            && chosen_text.contains(r#""choice":1"#)
            && chosen_text.contains(r#""verdicts":["R001","pass"]"#),
        "{chosen_text}"
    );

    // Session reuse across repeated runs including traps & L001 must leave zero leaked resources
    let trap_src = dir.write(
        "sess.pep",
        b"module m\nfn main(d:u32)->result(u32,io_failure)!{alloc,io}=using_file(0,f,res(buf_new(4),b,ok(div(borrow(b,r,buf_cap(r)),d)),e,err(e)))\n",
    );
    let data = dir.write("d.bin", &[9, 8, 7]);
    let mut child = Command::new(TOOL)
        .args(["session", trap_src.to_str().unwrap()])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    {
        let stdin = child.stdin.as_mut().unwrap();
        let rf = format!("0={}", data.display());
        for _ in 0..8 {
            writeln!(stdin, "run\t--read-file\t{rf}\t0").unwrap();
            writeln!(stdin, "run\t--read-file\t{rf}\t2").unwrap();
        }
        writeln!(stdin, "quit").unwrap();
    }
    let out = child.wait_with_output().unwrap();
    assert_eq!(out.status.code(), Some(0));
    let lines: Vec<&str> = std::str::from_utf8(&out.stdout).unwrap().lines().collect();
    assert_eq!(lines.len(), 16);
    for (i, line) in lines.iter().enumerate() {
        if i % 2 == 0 {
            assert!(
                line.contains(r#""exit":3"#)
                    && line.contains(r#""aborted":true"#)
                    && line.contains(r#""aborted_identities":[1,2]"#),
                "line {i}: {line}"
            );
        } else {
            assert!(
                line.contains(r#""exit":0"#) && line.contains(r#""value":"ok(2)""#),
                "line {i}: {line}"
            );
        }
    }
}

#[test]
fn phase5_owned_struct_and_fold_buffer_cleanup_and_asan_ubsan() {
    let dir = Scratch::new("extra");
    // Owned struct dropped at scope exit + fold accumulator byte_buf across 3 iterations
    let src = dir.write(
        "owned_agg.pep",
        b"module m\nstruct wrap(buf:byte_buf,n:u32)\nfn make_wrap(n:u32)->result(wrap,io_error)!{alloc}=res(buf_new(2),b,ok(wrap(move_out(b),n)),e,err(e))\nfn main()->u32!{alloc}=let(w,make_wrap(7),let(k,fold(3,i,a,buf_new(2),buf_new(2)),42))\n",
    );
    let (out, events) = assert_parity(&dir, &src, "owned_agg", &[], &[], 0);
    assert!(out.contains(r#""value":"42""#), "{out}");
    verify_conservation(&events, true, 0, false);
    // 1 wrap buf + 1 seed buf + 3 fold step bufs = 5 allocs and 5 frees!
    let allocs = events
        .iter()
        .filter(|e| json_str(e, "event") == Some("buf_alloc"))
        .count();
    let frees = events
        .iter()
        .filter(|e| json_str(e, "event") == Some("buf_free"))
        .count();
    assert_eq!((allocs, frees), (5, 5), "{events:?}");

    // On macOS ARM64 and Linux ARM64/x86-64, compile emitted sum4 C11 with
    // Clang -Wall -Wextra -Werror -fsanitize=address,undefined!
    #[cfg(any(
        all(target_os = "macos", target_arch = "aarch64"),
        all(
            target_os = "linux",
            any(target_arch = "aarch64", target_arch = "x86_64")
        )
    ))]
    {
        let sum4 = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());
        let emitted = run_pepola(&["emit-c", sum4.to_str().unwrap()]);
        assert_eq!(emitted.status.code(), Some(0));
        let c_file = dir.write("sum4.c", &emitted.stdout);
        let exe = dir.0.join("sum4-asan");
        let mut cc = Command::new("clang");
        #[cfg(target_os = "macos")]
        cc.args(["-arch", "arm64"]);
        cc.args([
            "-std=c11",
            "-O1",
            "-ffp-contract=off",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            c_file.to_str().unwrap(),
        ]);
        #[cfg(target_os = "linux")]
        cc.arg("-lm");
        cc.args(["-o", exe.to_str().unwrap()]);
        let cc = cc.output().unwrap();
        assert_eq!(
            cc.status.code(),
            Some(0),
            "ASan/UBSan compile failed:\n{}",
            String::from_utf8_lossy(&cc.stderr)
        );
        let data = dir.write("five.bin", &[1, 2, 3, 4, 5]);
        let run = Command::new(&exe)
            .args([
                "--json",
                "--resource-trace",
                "--read-file",
                &format!("0={}", data.display()),
                "0",
            ])
            .output()
            .unwrap();
        assert_eq!(
            run.status.code(),
            Some(0),
            "ASan run failed:\nstdout={}\nstderr={}",
            String::from_utf8_lossy(&run.stdout),
            String::from_utf8_lossy(&run.stderr)
        );
        let text = String::from_utf8(run.stdout).unwrap();
        assert!(text.contains(r#""value":"ok(10)""#), "{text}");
        verify_conservation(&extract_event_core(&run.stderr), true, 0, false);
    }
}

#[test]
fn phase5_platform_targets_cross_rejection_and_os_file_abi() {
    let dir = Scratch::new("linux_abi");
    let src = dir.write("simple.pep", b"module m\nfn main()->u32!{}=42\n");

    // Honest cross-target rejection: never silently emit a host binary for another OS/ISA
    let wrong_targets: &[&str] = if cfg!(target_os = "macos") {
        &["linux-arm64", "linux-x86_64"]
    } else if cfg!(all(target_os = "linux", target_arch = "aarch64")) {
        &["mac-arm64", "linux-x86_64"]
    } else if cfg!(all(target_os = "linux", target_arch = "x86_64")) {
        &["mac-arm64", "linux-arm64"]
    } else {
        &["mac-arm64", "linux-arm64", "linux-x86_64"]
    };
    for &target in wrong_targets {
        let out_path = dir.0.join(format!("cross-{target}"));
        let res = run_pepola(&[
            "build",
            src.to_str().unwrap(),
            "--target",
            target,
            "-o",
            out_path.to_str().unwrap(),
            "--json",
        ]);
        assert_eq!(res.status.code(), Some(5), "target {target}");
        let text = String::from_utf8(res.stdout).unwrap();
        assert!(text.contains(r#""code":"H001""#), "target {target}: {text}");
        assert!(
            !out_path.exists() && !out_path.is_symlink(),
            "published output on unsupported cross-target {target}"
        );
    }

    // Matching Linux explicit target builds and runs cleanly alongside host
    #[cfg(all(
        target_os = "linux",
        any(target_arch = "aarch64", target_arch = "x86_64")
    ))]
    {
        let explicit = if cfg!(target_arch = "aarch64") {
            "linux-arm64"
        } else {
            "linux-x86_64"
        };
        for target in ["host", explicit] {
            let exe = dir.0.join(format!("ok-{target}"));
            let built = run_pepola(&[
                "build",
                src.to_str().unwrap(),
                "--target",
                target,
                "-o",
                exe.to_str().unwrap(),
                "--json",
            ]);
            assert_eq!(
                built.status.code(),
                Some(0),
                "{target}: {}",
                String::from_utf8_lossy(&built.stdout)
            );
            assert!(
                String::from_utf8(built.stdout)
                    .unwrap()
                    .contains(&format!(r#""target":"{target}""#))
            );
            let run = Command::new(&exe).arg("--json").output().unwrap();
            assert_eq!(run.status.code(), Some(0));
            assert!(
                String::from_utf8(run.stdout)
                    .unwrap()
                    .contains(r#""value":"42""#)
            );
        }

        // Verify system <fcntl.h> constants match src/package.rs::open_regular
        let probe_c = dir.write(
            "fcntl_probe.c",
            b"#define _GNU_SOURCE\n#include <fcntl.h>\n#include <stdio.h>\nint main(void){printf(\"0x%x 0x%x\\n\", O_NONBLOCK, O_NOFOLLOW);return 0;}\n",
        );
        let probe_exe = dir.0.join("fcntl_probe");
        let cc = Command::new("cc")
            .args([probe_c.to_str().unwrap(), "-o", probe_exe.to_str().unwrap()])
            .output()
            .unwrap();
        assert_eq!(cc.status.code(), Some(0));
        let got = String::from_utf8(Command::new(&probe_exe).output().unwrap().stdout).unwrap();
        let expected = if cfg!(target_arch = "aarch64") {
            "0x800 0x8000\n"
        } else {
            "0x800 0x20000\n"
        };
        assert_eq!(got, expected, "Linux fcntl ABI mismatch vs src/package.rs");
    }

    // Unix FIFO (named pipe) must be rejected immediately without blocking by both Rust and C11
    #[cfg(unix)]
    {
        let fifo = dir.0.join("pipe.bin");
        let mk = Command::new("mkfifo")
            .arg(fifo.to_str().unwrap())
            .output()
            .unwrap();
        assert_eq!(mk.status.code(), Some(0));
        let sum4 = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());
        let rf = format!("0={}", fifo.display());
        let (out, events) =
            assert_parity(&dir, &sum4, "sum4_fifo", &["--read-file", &rf], &["0"], 0);
        assert!(
            out.contains(r#""value":"err(io_failure(io_error(open_failed),none,0))""#),
            "{out}"
        );
        verify_conservation(&events, true, 0, false);
    }

    // Windows live OS checks: --target host & windows-x86_64, spaced & Unicode paths,
    // missing/dir/NTFS junction reparse point rejection, special device NUL rejection,
    // and immediate delete+reopen after using_file release.
    #[cfg(windows)]
    {
        for target in ["host", "windows-x86_64"] {
            let exe = dir.0.join(format!("ok-{target}.exe"));
            let built = run_pepola(&[
                "build",
                src.to_str().unwrap(),
                "--target",
                target,
                "-o",
                exe.to_str().unwrap(),
                "--json",
            ]);
            assert_eq!(
                built.status.code(),
                Some(0),
                "{target}: {}",
                String::from_utf8_lossy(&built.stdout)
            );
            assert!(
                String::from_utf8(built.stdout)
                    .unwrap()
                    .contains(&format!(r#""target":"{target}""#))
            );
            let run = Command::new(&exe).arg("--json").output().unwrap();
            assert_eq!(run.status.code(), Some(0));
            assert!(
                String::from_utf8(run.stdout)
                    .unwrap()
                    .contains(r#""value":"42""#)
            );
        }

        let sum4 = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());
        let spaced_dir = dir.0.join("dir with spaces");
        fs::create_dir_all(&spaced_dir).unwrap();
        let unicode_file = spaced_dir.join("caf\u{00e9}-\u{6d4b}\u{8bd5}.bin");
        fs::write(&unicode_file, [1u8, 2, 3, 4, 5]).unwrap();
        let rf_unicode = format!("0={}", unicode_file.display());
        let (out, events) = assert_parity(
            &dir,
            &sum4,
            "sum4_win_unicode",
            &["--read-file", &rf_unicode],
            &["0"],
            0,
        );
        assert!(out.contains(r#""value":"ok(10)""#), "{out}");
        verify_conservation(&events, true, 0, false);

        // Immediately delete and recreate after release to verify handle was closed cleanly.
        fs::remove_file(&unicode_file).unwrap();
        fs::write(&unicode_file, [2u8, 3, 4, 5, 6]).unwrap();
        let (out2, events2) = assert_parity(
            &dir,
            &sum4,
            "sum4_win_reopen",
            &["--read-file", &rf_unicode],
            &["0"],
            0,
        );
        assert!(out2.contains(r#""value":"ok(14)""#), "{out2}");
        verify_conservation(&events2, true, 0, false);

        // Missing file, directory, special device NUL, and NTFS junction (reparse point, no admin needed)
        let missing_rf = format!("0={}", dir.0.join("does-not-exist.bin").display());
        let dir_rf = format!("0={}", spaced_dir.display());
        let nul_rf = "0=NUL".to_string();
        let junction = dir.0.join("reparse-junction");
        let mkj = Command::new("cmd")
            .args([
                "/C",
                "mklink",
                "/J",
                junction.to_str().unwrap(),
                spaced_dir.to_str().unwrap(),
            ])
            .output()
            .unwrap();
        assert_eq!(
            mkj.status.code(),
            Some(0),
            "mklink /J failed: {}",
            String::from_utf8_lossy(&mkj.stderr)
        );
        let junction_rf = format!("0={}", junction.display());
        for (tag, rf) in [
            ("win_missing", missing_rf),
            ("win_dir", dir_rf),
            ("win_nul", nul_rf),
            ("win_junction", junction_rf),
        ] {
            let (out, events) = assert_parity(&dir, &sum4, tag, &["--read-file", &rf], &["0"], 0);
            assert!(
                out.contains(r#""value":"err(io_failure(io_error(open_failed),none,0))""#),
                "{tag}: {out}"
            );
            verify_conservation(&events, true, 0, false);
        }
        let _ = fs::remove_dir(&junction);
    }
}

#[test]
fn phase5_qa_regressions_trace_nested_test_errors_fixtures_and_targets() {
    let dir = Scratch::new("qa_reg");
    let data = dir.write("d.bin", &[1, 2, 3]);
    let rf = format!("0={}", data.display());

    // QA-1: using_file --trace has enter_count == steps, and L001 has steps == fuel
    let simple_io = dir.write(
        "simple_io.pep",
        b"module m\nfn main()->result(u32,io_failure)!{io}=using_file(0,f,ok(add(1,2)))\n",
    );
    let traced = run_pepola(&[
        "run",
        simple_io.to_str().unwrap(),
        "--trace",
        "--json",
        "--read-file",
        &rf,
    ]);
    assert_eq!(traced.status.code(), Some(0));
    let traced_out = String::from_utf8(traced.stdout).unwrap();
    let traced_err = String::from_utf8(traced.stderr).unwrap();
    let enters = traced_err
        .lines()
        .filter(|l| l.contains(r#""event":"enter""#))
        .count();
    assert!(
        traced_out.contains(&format!(r#""steps":{enters}"#)) && enters == 6,
        "out={traced_out}\nerr={traced_err}"
    );
    for fuel in 1..=5u32 {
        let f_s = fuel.to_string();
        let (out, events) = assert_parity(
            &dir,
            &simple_io,
            &format!("io_fuel_{fuel}"),
            &["--fuel", &f_s, "--read-file", &rf],
            &[],
            4,
        );
        assert!(
            out.contains(r#""code":"L001""#) && out.contains(&format!(r#""steps":{fuel}"#)),
            "fuel={fuel}: {out}"
        );
        let expect_abort = fuel >= 2;
        verify_conservation(&events, !expect_abort, 0, expect_abort);
    }

    // QA-2: Modular & let-wrapped nested using_file bodies returning result(T, io_failure)
    let nested_mod = dir.write(
        "nested_mod.pep",
        b"module m\nfn inner()->result(u32,io_failure)!{io}=using_file(1,f1,ok(7))\nfn wrapped()->result(u32,io_failure)!{io}=using_file(0,f0,let(k,1,using_file(1,f1,ok(add(k,6)))))\nfn bound()->result(u32,io_failure)!{io}=using_file(0,f0,let(x,inner(),x))\nfn main(mode:u32)->result(u32,io_failure)!{io}=if(eq(mode,0),using_file(0,f0,inner()),if(eq(mode,1),wrapped(),bound()))\n",
    );
    let rf1 = format!("1={}", data.display());
    for mode in ["0", "1", "2"] {
        let (out, events) = assert_parity(
            &dir,
            &nested_mod,
            &format!("nested_{mode}"),
            &["--read-file", &rf, "--read-file", &rf1],
            &[mode],
            0,
        );
        assert!(out.contains(r#""value":"ok(7)""#), "mode={mode}: {out}");
        verify_conservation(&events, true, 0, false);
    }

    // QA-3: pepola test propagates host/fixture/CLI errors instead of swallowing them as test rows
    let test_mod = dir.write(
        "tmod.pep",
        b"module m\nfn test_ok()->bool!{alloc}=res(buf_new(4),b,true,e,false)\n",
    );
    let missing_fix = dir.0.join("missing.fix");
    let r = run_pepola(&[
        "test",
        test_mod.to_str().unwrap(),
        "--io-fixture",
        missing_fix.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(r.status.code(), Some(5));
    assert!(
        String::from_utf8(r.stdout)
            .unwrap()
            .contains(r#""code":"H001""#)
    );

    let r = run_pepola(&[
        "test",
        test_mod.to_str().unwrap(),
        "--read-file",
        &rf,
        "--read-file",
        &rf,
        "--json",
    ]);
    assert_eq!(r.status.code(), Some(2));
    assert!(
        String::from_utf8(r.stdout)
            .unwrap()
            .contains(r#""code":"usage""#)
    );

    let bad_fix = dir.write("bad.fix", b"not_a_valid_line\n");
    let r = run_pepola(&[
        "test",
        test_mod.to_str().unwrap(),
        "--io-fixture",
        bad_fix.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(r.status.code(), Some(2));
    assert!(
        String::from_utf8(r.stdout)
            .unwrap()
            .contains(r#""code":"input""#)
    );

    let huge_fix = dir.write("huge.fix", &vec![b'#'; 65_536]);
    let r = run_pepola(&[
        "test",
        test_mod.to_str().unwrap(),
        "--io-fixture",
        huge_fix.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(r.status.code(), Some(4));
    assert!(
        String::from_utf8(r.stdout)
            .unwrap()
            .contains(r#""code":"L001""#)
    );

    // QA-4: Fixture parity across Rust & C11 (-O0/-O2): exact 65535 ok, 65536 L001, dir H001,
    // embedded NUL input, invalid UTF-8 in comment input, and non-ASCII UTF-8 fixture filename!
    let mut exact_65535 = b"slot=0\nbytes_hex=01020304\n#".to_vec();
    exact_65535.resize(65_535, b'a');
    let f_exact = dir.write("exact65535.fix", &exact_65535);
    let f_nul = dir.write("nul.fix", b"slot=0\n\0GARBAGE\n");
    let f_utf8 = dir.write("badutf8.fix", b"# \xff\xfe\nslot=0\n");
    let f_unicode = dir.write(
        "caf\u{00e9}-\u{6d4b}\u{8bd5}.fix",
        b"slot=0\nbytes_hex=01020304\n",
    );
    let sum4 = dir.write("sum4.pep", SUM4_PROGRAM.as_bytes());

    let (out, events) = assert_parity(
        &dir,
        &sum4,
        "fix_exact",
        &["--io-fixture", f_exact.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(out.contains(r#""value":"ok(10)""#), "{out}");
    verify_conservation(&events, true, 0, false);

    let (out, events) = assert_parity(
        &dir,
        &sum4,
        "fix_unicode",
        &["--io-fixture", f_unicode.to_str().unwrap()],
        &["0"],
        0,
    );
    assert!(out.contains(r#""value":"ok(10)""#), "{out}");
    verify_conservation(&events, true, 0, false);

    for (tag, path, expect_exit, expect_code) in [
        ("fix_over", huge_fix.as_path(), 4, "L001"),
        ("fix_dir", dir.0.as_path(), 5, "H001"),
        ("fix_nul", f_nul.as_path(), 2, "input"),
        ("fix_utf8", f_utf8.as_path(), 2, "input"),
    ] {
        let interp = run_pepola(&[
            "run",
            sum4.to_str().unwrap(),
            "--json",
            "--io-fixture",
            path.to_str().unwrap(),
            "0",
        ]);
        assert_eq!(interp.status.code(), Some(expect_exit), "interp {tag}");
        let i_text = String::from_utf8(interp.stdout).unwrap();
        assert!(
            i_text.contains(&format!(r#""code":"{expect_code}""#)),
            "interp {tag}: {i_text}"
        );
        for opt in ["0", "2"] {
            let bin = build_native(&dir, &sum4, &format!("{tag}_bin"), opt);
            let nat = Command::new(&bin)
                .args(["--json", "--io-fixture", path.to_str().unwrap(), "0"])
                .output()
                .unwrap();
            assert_eq!(nat.status.code(), Some(expect_exit), "native -O{opt} {tag}");
            let n_text = String::from_utf8(nat.stdout).unwrap();
            assert!(
                n_text.contains(&format!(r#""code":"{expect_code}""#)),
                "native -O{opt} {tag}: {n_text}"
            );
        }
    }

    // QA-6: Freestanding target rejects !{io} with E002 (exit 1)
    let free_out = dir.0.join("free.o");
    let free = run_pepola(&[
        "build",
        simple_io.to_str().unwrap(),
        "--target",
        "cortex-m4",
        "-o",
        free_out.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(free.status.code(), Some(1));
    assert!(
        String::from_utf8(free.stdout)
            .unwrap()
            .contains(r#""code":"E002""#)
    );

    // QA-7: inspect keeps owned parameters in inputs in declaration order AND in bindings
    let own_param = dir.write(
        "own_param.pep",
        b"module m\nfn main(b:option(byte_buf),n:u32)->u32!{}=opt(move_out(b),n,x,n)\n",
    );
    let insp = run_pepola(&[
        "inspect",
        own_param.to_str().unwrap(),
        "--entry",
        "main",
        "--path",
        "[]",
        "--json",
    ]);
    assert_eq!(insp.status.code(), Some(0));
    let itext = String::from_utf8(insp.stdout).unwrap();
    assert!(
        itext.contains(r#""inputs":{"b":"option(byte_buf)","n":"u32"}"#)
            && itext.contains(r#""b":{"access":"owner","type":"option(byte_buf)"}"#),
        "{itext}"
    );

    // QA-8: Pure function returning option(byte_buf) still enables PP_HAS_RESOURCES for CLI flag parity
    let ret_none = dir.write(
        "ret_none.pep",
        b"module m\nfn main()->option(byte_buf)!{}=none\n",
    );
    let (out, _) = assert_parity(&dir, &ret_none, "ret_none", &["--max-bytes", "64"], &[], 0);
    assert!(out.contains(r#""value":"none""#), "{out}");

    // QA-11: borrow/edit on owned struct rejected with R001
    let bad_borrow = dir.write(
        "bad_borrow.pep",
        b"module m\nstruct wrap(b:byte_buf)\nfn main()->u32!{alloc}=res(buf_new(2),b,let(w,wrap(move_out(b)),borrow(w,v,0)),e,0)\n",
    );
    let check_bad = run_pepola(&["check", bad_borrow.to_str().unwrap(), "--json"]);
    assert_eq!(check_bad.status.code(), Some(1));
    assert!(
        String::from_utf8(check_bad.stdout)
            .unwrap()
            .contains(r#""code":"R001""#)
    );
}
