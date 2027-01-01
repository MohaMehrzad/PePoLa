import assert from "node:assert/strict"
import {spawnSync} from "node:child_process"
import {readFileSync} from "node:fs"
import {test} from "node:test"
import {argumentsFor, invoke, traceFiles} from "./runner.mjs"

const compiler = process.platform === "win32" ? "target/release/pepola.exe" : "target/release/pepola"
const module = new WebAssembly.Module(readFileSync("target/wasm32-wasip1/release/pepola.wasm"))
const example = name => readFileSync("examples/" + name + ".pep", "utf8")
const picker = spawnSync(process.platform === "win32" ? "python" : "python3",
  ["-B", "web/playground.py"], {encoding: "utf8", timeout: 8000})
assert.ifError(picker.error)
assert.equal(picker.status, 0, picker.stderr)
const lessons = JSON.parse(picker.stdout)

function checkSuite(source, total, failed) {
  const result = compare("test", source, "")
  assert.equal(result.complete, true)
  assert.equal(result.tests.length, total)
  assert.equal(result.failed, failed)
  assert.equal(result.tests.filter(row => !row.ok).length, failed)
  assert.equal(result.ok, failed === 0)
  return result
}

function compare(action, source, input) {
  const args = argumentsFor(action, input)
  const native = spawnSync(compiler, args, {input: source, encoding: "utf8", timeout: 8000})
  assert.ifError(native.error)
  const wasm = invoke(module, action, source, input)
  const events = native.stderr.trim().split(/\r?\n/).filter(Boolean).map(row => JSON.parse(row))
  assert.deepEqual(wasm, {reply: JSON.parse(native.stdout), events, status: native.status})
  return wasm.reply
}

const cases = [
  ["previous", "42", "some(41)"],
  ["previous", "0", "none"],
  ["ticks", "5 2 8 100", "42"],
  ["ticks", "5 2 8 40", "40"],
  ["transfer", "100 20 35", "ok(65)"],
  ["message", '"世界"', 'greeting("Hi, 世界",10,6)'],
  ["message", '"a 🌍"', 'greeting("Hi, a 🌍",10,7)'],
  ["buffer", "1 7", "11"],
  ["counter", "-2 4", "i32(3)"],
  ["core", "", "42"],
]
for (const [name, input, result] of cases) {
  test(name + " " + input, () => {
    const source = example(name)
    assert.equal(compare("check", source, "").ok, true)
    assert.equal(compare("run", source, input).value, result)
    assert.equal(compare("trace", source, input).value, result)
    const suite = compare("test", source, "")
    if (name === "previous") assert.equal(suite.code, "usage")
    else assert.equal(suite.failed, 0)
  })
}

test("compare diagnostics, traps and test failures", () => {
  for (const [action, text, input] of [
    ["run", "", ""], ["run", example("previous"), "abc"],
    ["run", example("previous"), "--help"], ["check", "fn", ""],
    ["check", "fn prev(n:u32)->u32!{}=sub(f,1)", ""],
    ["trace", "fn prev(n:u32)->u32!{}=sub(n,1)", "0"],
    ["trace", example("ticks"), "900 2 8 100"],
    ["test", "fn test_false()->bool!{}=false", ""],
    ["check", "module outer\nuse missing\nfn main()->u32!{}=0", ""],
  ]) {
    assert.equal(compare(action, text + "\n", input).ok, false)
  }
})

test("preserve quoting and treat options only as arguments", () => {
  assert.deepEqual(argumentsFor("run", ' -1    "a \\"b\\" c" --stdin '),
    ["run", "-", "--json", "--fuel", "100000", "--", "-1", '"a \\"b\\" c"', "--stdin"])
  assert.deepEqual(argumentsFor("run", "[1, 2]"),
    ["run", "-", "--json", "--fuel", "100000", "--", "[1, 2]"])
  assert.deepEqual(argumentsFor("run", "some ( 42 )"),
    ["run", "-", "--json", "--fuel", "100000", "--", "some ( 42 )"])
  assert.deepEqual(argumentsFor("run", "some   ( 42 )"),
    ["run", "-", "--json", "--fuel", "100000", "--", "some   ( 42 )"])
  assert.deepEqual(argumentsFor("run", "ok ( some ( u8 ( 5 ) ) ) 4"),
    ["run", "-", "--json", "--fuel", "100000", "--", "ok ( some ( u8 ( 5 ) ) )", "4"])
  assert.deepEqual(argumentsFor("run", 'list("] a", "b") 1'),
    ["run", "-", "--json", "--fuel", "100000", "--", 'list("] a", "b")', "1"])
  assert.deepEqual(argumentsFor("run", '"a ( b" 2'),
    ["run", "-", "--json", "--fuel", "100000", "--", '"a ( b"', "2"])
  assert.deepEqual(argumentsFor("run", "some ( 42 ) ( 7 )"),
    ["run", "-", "--json", "--fuel", "100000", "--", "some ( 42 )", "( 7 )"])
  assert.throws(() => argumentsFor("run", '"a'), /double quote/)
  assert.throws(() => argumentsFor("run", "\0"), /NUL/)
  assert.throws(() => argumentsFor("build", ""), /Unknown/)
  assert.throws(() => argumentsFor("run", "1".repeat(4097)), /4,096/)
})

test("compact and spaced grouped inputs agree in run and trace", () => {
  const grouped = [
    ["fn main(v:array(u8,2))->array(u8,2)!{}=v", "[1,2]", "[1, 2]", "[1,2]"],
    ["fn main(n:option(u32))->option(u32)!{}=n", "some(42)", "some ( 42 )", "some(42)"],
    [
      "fn main(x:result(option(u8),u32),i:u32)->u32!{}=res(x,v,opt(v,123,b,add(widen(b),i)),e,e)",
      "ok(some(u8(5))) 4",
      "ok ( some ( u8 ( 5 ) ) ) 4",
      "9",
    ],
    [
      "fn main(x:list(text,2),i:u32)->option(text)!{}=at(x,i)",
      'list("] a","b") 1',
      'list("] a", "b") 1',
      'some("b")',
    ],
  ]
  for (const [body, compact, spaced, expected] of grouped) {
    const source = "module demo\n" + body + "\n"
    for (const action of ["run", "trace"]) {
      for (const input of [compact, spaced]) {
        assert.equal(compare(action, source, input).value, expected)
      }
    }
  }
})

test("read multiple buffers, measure UTF-8 bytes and isolate successive runs", () => {
  const source = example("previous").padEnd(65535)
  assert.equal(compare("run", source, "7").value, "some(6)")
  assert.throws(() => invoke(module, "run", source.slice(2) + "🌍", "7"), /65,535/)
  assert.equal(compare("run", example("previous"), "0").value, "none")
})

test("use actual declaring files when tracing library calls", () => {
  const source = "module demo\nuse strings\nfn main(s:text)->bool!{}=is_empty(s)\n"
  const run = invoke(module, "trace", source, '""')
  const files = traceFiles(module, source, run)
  assert.equal(files.get("main"), "-")
  assert.equal(files.get("is_empty"), "std/strings.pep")
  assert.equal(compare("trace", source, '""').value, "true")
})

test("preserve the interruption and truncation records", () => {
  const suite = "fn test_a()->bool!{}=true fn test_b()->bool!{}=eq(fold(100000,i,x,0,x),0) fn test_c()->bool!{}=true"
  const reply = compare("test", suite, "")
  assert.equal(reply.complete, false)
  assert.equal(reply.interrupted, "test_b")
  assert.equal(reply.unstarted, 1)
  const text = "fn one()->u32!{}=1 fn main()->u32!{}=fold(254,i,x,0,one())"
  assert.equal(compare("trace", text, "").steps, 511)
  assert.equal(invoke(module, "trace", text, "").events.at(-1).event, "truncated")
})

test("a different caller input exposes the fixed-38 edit", () => {
  const original = example("buffer")
  const edited = original.replace("write(v,i,n)", "write(v,i,38)")
  const witness = "\nfn test_input()->bool!{}=eq(main(1,7),11)\n"
  assert.equal(compare("test", edited, "").failed, 0)
  assert.equal(compare("run", edited, "1 7").value, "42")
  const failed = compare("test", edited.trimEnd() + witness, "")
  assert.equal(failed.failed, 1)
  assert.equal(failed.tests.at(-1).symbol, "test_input")
  assert.equal(failed.tests.at(-1).ok, false)
  assert.equal(compare("test", original.trimEnd() + witness, "").failed, 0)
})

test("file attribution for a short trace does not inspect thousands of unvisited slots", () => {
  let other = "0"
  for (let i = 0; i < 13; ++i) other = "add(" + other + "," + other + ")"
  for (let i = 0; i < 8; ++i) other = "add(0," + other + ")"
  const source = "module demo\nfn main()->u32!{}=if(true,42," + other + ")\n"
  const result = invoke(module, "trace", source, "")
  assert.equal(result.reply.value, "42")
  assert.equal(result.reply.steps, 3)
  assert.equal(traceFiles(module, source, result).get("main"), "-")
})

test("three examples with matching q and r can hide the wrong comparison", () => {
  const ledger = JSON.parse(readFileSync("verification/results/studies/replies.json", "utf8"))
  const task = ledger.tasks.panels
  const before = "module panels\nfn main(p:bool,q:bool,r:bool)->bool!{}=" + task.before + "\n"
  const fixed = before.replace("eq(p,r)", "eq(p,q)")
  const rows = Array.from(task.truth, (value, i) => {
    const args = [4, 2, 1].map(bit => (i & bit) !== 0)
    const expected = args[0] === args[1]
    assert.equal(value === "1", expected)
    assert.equal(compare("run", fixed, args.join(" ")).value, String(expected))
    assert.equal(compare("run", before, args.join(" ")).value, String(args[0] === args[2]))
    return `fn test_${args.join("_")}()->bool!{}=eq(main(${args.join(",")}),${expected})\n`
  })
  const visible = [rows[0], rows[3], rows[7]].join("")
  const panel = lessons.panels
  assert.equal(panel.source, before + visible)
  const expanded = panel.source.trimEnd() + panel.more
  assert.deepEqual(expanded.trimEnd().split("\n").sort(),
    (before + rows.join("")).trimEnd().split("\n").sort())
  assert.equal(expanded.replace(panel.error, panel.solution), expanded.replace("eq(p,r)", "eq(p,q)"))
  checkSuite(panel.source, 3, 0)
  checkSuite(expanded, 8, 4)
  checkSuite(expanded.replace(panel.error, panel.solution), 8, 0)
})

test("the missing equality input distinguishes strict from inclusive comparison", () => {
  const source = readFileSync("verification/strict.pep", "utf8")
  const lesson = lessons.strict
  const wrong = lesson.source.trimEnd() + lesson.more
  const fixed = wrong.replace(lesson.error, lesson.solution)
  assert.equal(lesson.values, "5 5")
  assert.equal(wrong, source.replace("lt(b,a)", "if(lt(a,b),false,true)"))
  assert.equal(fixed, source)
  checkSuite(lesson.source, 2, 0)
  assert.equal(compare("run", lesson.source, lesson.values).value, "true")
  const failure = checkSuite(wrong, 3, 1)
  assert.equal(failure.tests.find(row => !row.ok).symbol, "test_equal")
  checkSuite(fixed, 3, 0)
  for (const a of [0, 5, 4294967295]) for (const b of [0, 5, 4294967295]) {
    assert.equal(compare("run", source, a + " " + b).value, String(a > b))
  }
})

test("browser and desktop agree at a length midpoint and at the overflow boundary", () => {
  const {source, values} = lessons.length
  assert.equal(source, readFileSync("verification/length.pep", "utf8"))
  assert.equal(values, "1.0e-45")
  checkSuite(source, 3, 0)
  const half = compare("run", source, "0.0")
  assert.equal(half.value, "2.0000004e7")
  assert.equal(half.steps, 12)
  assert.equal(compare("trace", source, "1.0e-45").value, "2.0000006e7")
  const input = "module demo\nuse geometry\nfn main(v:vec3)->f32!{}=length(v)\n"
  const fit = compare("run", input, "vec3(2.72225918e38,2.04169367e38,0.0)")
  assert.equal(fit.value, "3.40282347e38")
  const tooLarge = compare("trace", input, "vec3(3.4028235e38,1.0e35,0.0)")
  assert.equal(tooLarge.code, "trap.nonfinite")
  assert.equal(tooLarge.steps, 9)
  assert.equal(tooLarge.symbol, "length")
  assert.deepEqual(tooLarge.path, [])
})

test("the editor attributes the standard function and keeps local declarations usable", () => {
  const source = readFileSync("verification/length.pep", "utf8")
  const run = invoke(module, "trace", source, "0.0")
  const files = traceFiles(module, source, run)
  assert.equal(files.get("main"), "-")
  assert.equal(files.get("length"), "std/geometry.pep")
  const local = "module app\nfn hypot3(a:u32,b:u32,c:u32)->u32!{}=c\n" +
    "fn main()->u32!{}=hypot3(1,2,3)\n"
  assert.equal(compare("run", local, "").value, "3")
})

test("wasm allows bounded byte_buf (!{alloc}) and rejects host !{io} with E002", () => {
  const allocSrc =
    "module demo\n" +
    "fn main()->u32!{alloc}=res(buf_new(4),b,let(ok1,edit(b,v,buf_push(v,u8(42))),borrow(b,r,opt(buf_at(r,0),0,x,widen(x)))),e,0)\n"
  assert.equal(compare("run", allocSrc, "").value, "42")

  const ioSrc =
    "module demo\n" +
    "fn main()->result(u32,io_failure)!{io}=using_file(0,f,ok(1))\n"
  for (const mode of ["check", "run"]) {
    const res = invoke(module, mode, ioSrc, "")
    assert.equal(res.status, 1)
    assert.equal(res.reply.ok, false)
    assert.equal(res.reply.code, "E002")
    assert.equal(res.reply.stage, "target")
  }
})
