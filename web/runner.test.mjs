import assert from "node:assert/strict"
import {spawnSync} from "node:child_process"
import {readFileSync} from "node:fs"
import {test} from "node:test"
import {argumentsFor, invoke, traceFiles} from "./runner.mjs"

const compiler = process.platform === "win32" ? "target/release/pepola.exe" : "target/release/pepola"
const module = new WebAssembly.Module(readFileSync("target/wasm32-wasip1/release/pepola.wasm"))
const example = name => readFileSync("examples/" + name + ".pep", "utf8")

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
  assert.throws(() => argumentsFor("run", '"a'), /double quote/)
  assert.throws(() => argumentsFor("run", "\0"), /NUL/)
  assert.throws(() => argumentsFor("build", ""), /Unknown/)
  assert.throws(() => argumentsFor("run", "1".repeat(4097)), /4,096/)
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
    return `fn test_${i}()->bool!{}=eq(main(${args.join(",")}),${expected})\n`
  })
  const visible = [rows[0], rows[3], rows[7]].join("")
  assert.equal(compare("test", before + visible, "").failed, 0)
  assert.equal(compare("test", before + rows.join(""), "").failed, 4)
  assert.equal(compare("test", fixed + rows.join(""), "").failed, 0)
})
