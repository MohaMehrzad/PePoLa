// Run with Node 24 on an unpacked, built Phase 5 source archive.
import assert from "node:assert/strict"
import {execFileSync, spawnSync} from "node:child_process"
import {createHash, randomUUID} from "node:crypto"
import {once} from "node:events"
import {mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync} from "node:fs"
import {createServer} from "node:http"
import {tmpdir} from "node:os"
import {dirname, join, resolve} from "node:path"
import {fileURLToPath, pathToFileURL} from "node:url"
import {parseArgs} from "node:util"
import {withChrome} from "./reference_browser_chrome.mjs"

const required = ["source", "output", "sha256", "desktop-sha256", "manifest-sha256", "alternate-desktop"]
const {values} = parseArgs({options: Object.fromEntries(
  [...required, "chrome"].map(key => [key, {type: "string"}]))})
for (const key of required) assert(values[key], "Missing --" + key)
const source = realpathSync(values.source)
const out = resolve(values.output)
const sha = bytes => createHash("sha256").update(bytes).digest("hex")
const read = name => readFileSync(join(source, name))
const save = (name, object) => writeFileSync(join(out, name), JSON.stringify(object, null, 2) + "\n", {flag: "wx"})
const py = realpathSync(execFileSync("python3", ["-c", "import sys; print(sys.executable)"], {encoding: "utf8"}).trim())
const chrome = realpathSync(values.chrome ?? (process.platform === "darwin" ?
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "/opt/google/chrome/chrome"))
const desktop = "target/release/pepola"
const wasm = "target/wasm32-wasip1/release/pepola.wasm"
const runner = "web/runner.mjs"
const driver = "web/runner.test.mjs"
const preload = new URL("./reference_browser_node.mjs", import.meta.url).href
const extra = "\n// R1 identity control\n"
const variant = bytes => Buffer.concat([bytes, Buffer.from([0, 3, 2, 66, 56])]) // valid WASM custom section B8

function checkStages() {
  const argumentsList = ["-B", fileURLToPath(new URL("./reference_web.py", import.meta.url)),
    "--source", source, "--hosted", join(source, "target/hosted"),
    "--portable", join(source, "target/portable"), "--wasm", join(source, wasm),
    "--manifest-sha256", values["manifest-sha256"], "--sha256", values.sha256]
  const report = JSON.parse(execFileSync(py, argumentsList, {timeout: 20000}))
  assert.equal(report.ok, true)
  return report
}

function readInputs() {
  const manifest = read("verification/results/inputs.sha256")
  assert.equal(sha(manifest), values["manifest-sha256"])
  const hashes = new Map(manifest.toString().trimEnd().split("\n").map(line => [line.slice(66), line.slice(0, 64)]))
  const inputs = new Map()
  for (const name of [runner, driver, "web/playground.py", "web/play.html", "verification/strict.pep",
    "verification/length.pep", "verification/results/studies/replies.json",
    ...[...hashes.keys()].filter(name => /^examples\/\w+\.pep$/.test(name))]) {
    inputs.set(name, read(name))
    assert.equal(sha(inputs.get(name)), hashes.get(name), name)
  }
  for (const [name, digest] of [[desktop, values["desktop-sha256"]], [wasm, values.sha256]]) {
    inputs.set(name, read(name))
    assert.equal(sha(inputs.get(name)), digest, name)
  }
  return inputs
}

function writeCase(directory, files) {
  for (const [name, bytes] of files) {
    const path = join(directory, name)
    mkdirSync(dirname(path), {recursive: true})
    writeFileSync(path, bytes, {flag: "wx", mode: name === desktop ? 0o755 : 0o644})
  }
}

function checkNode(work, inputs, control) {
  const id = "node-" + control
  const cwd = join(work, id)
  const files = new Map(inputs)
  if (control === "desktop") files.set(desktop, readFileSync(values["alternate-desktop"]))
  if (control === "wasm") files.set(wasm, variant(files.get(wasm)))
  if (control === "runner") files.set(runner, files.get(runner) + extra)
  if (control === "driver") files.set(driver, files.get(driver) + extra)
  writeCase(cwd, files)
  const version = execFileSync(join(cwd, desktop), ["--version"], {encoding: "utf8", timeout: 10000}).trim()
  assert.equal(version, "pepola 0.2.3 (K + modules)")
  const log = join(out, id + ".jsonl")
  const args = ["--import", preload,
    "--test", "--test-isolation=none", "--test-reporter=tap", driver]
  const result = spawnSync(process.execPath, args, {cwd, encoding: "utf8", timeout: 90000,
    env: {...process.env, PEPOLA_BROWSER_LOG: log, PEPOLA_BROWSER_PYTHON: py, PEPOLA_BROWSER_STAGE: ""}})
  const {status, stdout, stderr, pid} = result
  save(id + ".json", {cwd, tool: process.execPath, parent: process.pid, args, pid, status, stdout, stderr})
  assert.ifError(result.error)
  assert.equal(status, 0, stdout + stderr)
  assert.match(stdout, /^# pass 23$/m)
  assert.match(stdout, /^# fail 0$/m)
  const rows = readFileSync(log, "utf8").trimEnd().split("\n").map(row => JSON.parse(row))
  const plan = [["module", driver, "driver"], ["module", runner, "runner"], ["wasm", wasm, "wasm"],
    ["picker", py, "picker"], ...Array(113).fill(["desktop", desktop, "desktop"])]
  assert.equal(rows.length, plan.length)
  const changes = new Set()
  for (const [i, row] of rows.entries()) {
    const [role, name, selector] = plan[i]
    assert.equal(row.role, role)
    assert.equal(row.parent, pid)
    assert.equal(row.cwd, cwd)
    if (role !== "wasm") assert.equal(row.path, resolve(cwd, name))
    if (role === "desktop" || role === "picker") assert(row.pid > 0 && Number.isInteger(row.exit))
    if (row.sha256 !== sha(name === py ? readFileSync(py) : inputs.get(name))) changes.add(selector)
  }
  assert.deepEqual([...changes], control === "clean" ? [] : [control], id)
  return {id, version, tests: 23, desktop_calls: 113, rejected: [...changes], record_sha256: sha(readFileSync(log))}
}

function checkStaging(work, pins, stage, control) {
  const id = "stage-" + stage + "-" + control
  const directory = join(work, id)
  const log = join(out, id + ".jsonl")
  const args = ["-B", "web/pages.py", "--output", directory]
  if (stage === "portable") args.push("--portable")
  const result = spawnSync(py, args, {cwd: source, encoding: "utf8", timeout: 60000,
    env: {...process.env, NODE_OPTIONS: "--import=" + preload,
      PEPOLA_BROWSER_LOG: log, PEPOLA_BROWSER_STAGE: control}})
  const {status, stdout, stderr, pid} = result
  save(id + ".json", {cwd: source, tool: py, parent: process.pid, pid, args, status, stdout, stderr})
  assert.ifError(result.error)
  assert.equal(status, 0, stderr)
  const rows = readFileSync(log, "utf8").trimEnd().split("\n").map(row => JSON.parse(row))
  assert.deepEqual(rows.map(row => row.role), ["module", "wasm", "probe"])
  const [adapter, module, probe] = rows
  assert.equal(probe.parent, pid)
  assert.equal(probe.exit, 0)
  assert.equal(probe.sha256, sha(readFileSync(process.execPath)))
  assert.equal(adapter.parent, probe.pid)
  assert.equal(module.parent, probe.pid)
  assert.equal(adapter.path, join(source, runner))
  const reply = JSON.parse(probe.stdout)
  assert.deepEqual([reply.tool_version, reply.ok, reply.value, reply.steps], ["0.2.3", true, "2.0000006e7", 12])
  for (const [name, pin] of Object.entries(pins[stage])) {
    assert.equal(sha(readFileSync(join(directory, name))), pin)
  }
  const changed = []
  if (adapter.sha256 !== pins.hosted[runner]) changed.push("runner")
  if (module.sha256 !== pins.compiler_sha256) changed.push("wasm")
  assert.deepEqual(changed, control === "clean" ? [] : [control], id)
  return {id, rejected: changed, record_sha256: sha(readFileSync(log))}
}

function siteInputs(stage, pins) {
  const files = new Map()
  for (const [name, digest] of Object.entries(pins[stage])) {
    const bytes = read("target/" + stage + "/" + name)
    assert.equal(sha(bytes), digest)
    files.set(name, bytes)
  }
  return files
}

const loader = "web/portable.js"
function payload(files) {
  return JSON.parse(files.get(loader).toString().slice("globalThis.pepolaPortable = ".length))
}

function substitute(files, control) {
  const module = "web/pepola.wasm"
  if (control === "missing") files.delete(module)
  else if (control === "wasm" && !files.has(loader)) files.set(module, variant(files.get(module)))
  else if (control === "wasm" || control === "bundle") {
    const data = payload(files)
    if (control === "wasm") data.wasm = variant(Buffer.from(data.wasm, "base64")).toString("base64")
    else data.worker += extra
    files.set(loader, "globalThis.pepolaPortable = " + JSON.stringify(data) + "\n")
  } else if (control !== "clean") {
    const name = "web/" + control
    assert(files.has(name))
    files.set(name, files.get(name) + extra)
  }
}

function expectedLoads(pins, files, stage) {
  const portable = stage === "portable"
  const expected = {"page/play.html": sha(files.get("web/play.html").toString().split("<script>")[1].split("</script>")[0]),
    "page/play.js": pins[stage]["web/play.js"], "page/wasm": pins.compiler_sha256}
  if (portable) expected["page/portable.js"] = pins.portable[loader]
  for (const prefix of ["worker-0/", "worker-1/"]) {
    expected[prefix + "wasm"] = pins.compiler_sha256
    if (portable) expected[prefix + "bundle"] = pins.decoded_worker_sha256
    else {
      expected[prefix + "worker.mjs"] = pins.hosted["web/worker.mjs"]
      expected[prefix + "runner.mjs"] = pins.hosted[runner]
    }
  }
  return expected
}

async function checkSites(work, run, pins, report) {
  const routes = new Map()
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0]
    const data = routes.get(path)
    const type = path.endsWith(".html") ? "text/html" :
      path.endsWith(".wasm") ? "application/wasm" : "text/javascript"
    res.writeHead(data ? 200 : 404, {"Content-Type": type, "Cache-Control": "no-store"})
    res.end(data)
  })
  server.listen(0, "127.0.0.1")
  await once(server, "listening")
  try {
    for (const stage of ["hosted", "portable"]) {
      const portable = stage === "portable"
      const assets = siteInputs(stage, pins)
      const expected = expectedLoads(pins, assets, stage)
      const worker = portable ? payload(assets).worker : assets.get("web/worker.mjs").toString()
      const line = worker.split("\n").findIndex(row => row.includes("self.postMessage({...result, files})"))
      assert(line >= 0)
      const controls = portable ? ["portable.js", "bundle"] : ["worker.mjs", "runner.mjs", "missing"]
      for (const control of ["clean", "play.js", "wasm", ...controls]) {
        const id = stage + "-" + control
        const files = new Map(assets)
        substitute(files, control)
        let base
        if (portable) {
          writeCase(join(work, id), files)
          base = pathToFileURL(join(work, id)).href
        } else {
          for (const [name, bytes] of files) routes.set("/" + id + "/" + name, bytes)
          base = "http://127.0.0.1:" + server.address().port + "/" + id
        }
        const result = await run(base + "/web/play.html?example=previous", line, control === "missing")
        save(id + ".json", result)
        const observed = {}
        for (const row of result.loaded) {
          const name = row.scope + "/" + row.kind
          assert(Object.hasOwn(expected, name) && !Object.hasOwn(observed, name), name)
          observed[name] = row.sha256
        }
        const changes = Object.keys(expected).filter(key => observed[key] !== expected[key])
        const required = Object.keys(expected).filter(key =>
          (control === "missing" && (key === "page/wasm" || key.startsWith("worker-"))) ||
          key.endsWith("/" + control) ||
          (portable && ["wasm", "bundle"].includes(control) && key === "page/portable.js"))
        assert.deepEqual(changes, required, id)
        assert.equal(changes.length === 0, control === "clean")
        if (control !== "missing") assert.deepEqual(Object.keys(observed).sort(), Object.keys(expected).sort())
        report.push({id, rejected: changes, loaded: observed, actions: result.actions.map(row => row.value)})
      }
    }
  } finally {
    server.closeAllConnections()
    server.close()
  }
}

mkdirSync(out)
const work = realpathSync(mkdtempSync(join(tmpdir(), "pepola-browser-")))
try {
  const pins = checkStages()
  save("stages.json", pins)
  const inputs = readInputs()
  const attempt = randomUUID()
  const report = {attempt, node: process.version, node_sha256: sha(readFileSync(process.execPath)),
    chrome_sha256: sha(readFileSync(chrome)), manifest_sha256: values["manifest-sha256"],
    desktop_sha256: values["desktop-sha256"], wasm_sha256: values.sha256, checks: [], staging: []}
  for (const stage of ["hosted", "portable"]) {
    for (const control of ["clean", "runner", "wasm"]) {
      report.staging.push(checkStaging(work, pins, stage, control))
    }
  }
  for (const control of ["clean", "desktop", "wasm", "runner", "driver"]) {
    report.checks.push(checkNode(work, inputs, control))
  }
  await withChrome(chrome, join(work, "profile"), out, run => checkSites(work, run, pins, report.checks))
  assert.deepEqual(checkStages(), pins)
  assert.equal(report.checks.length, 16)
  const rejected = report.checks.filter(row => row.rejected.length > 0).length
  assert.equal(rejected, 13)
  const staging_rejected = report.staging.filter(row => row.rejected.length > 0).length
  assert.equal(staging_rejected, 4)
  save("report.json", {...report, ok: true, rejected, staging_rejected})
  console.log(JSON.stringify({ok: true, attempt, rejected, staging_rejected, tests: 23, desktop_calls: 113}))
} finally {
  rmSync(work, {recursive: true, force: true, maxRetries: 3})
}
