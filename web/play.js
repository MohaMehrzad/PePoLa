"use strict"

const byId = id => document.getElementById(id)
const source = byId("source")
const values = byId("values")
const example = byId("example")
const commands = [...document.querySelectorAll("[data-action]")]
const version = byId("main").dataset.version
const portable = globalThis.pepolaPortable
const drafts = new Map()
const original = () => example.selectedOptions[0].dataset
function canExtend() {
  const data = original()
  return data.more && (source.value === data.source ||
    (data.error && source.value === data.source.replace(data.error, data.solution)))
}

function canRepair() {
  const data = original()
  return data.error && source.value === data.source.trimEnd() + data.more
}
const requested = new URLSearchParams(location.search).get("example")
example.value = [...example.options].find(option => option.value === requested)?.value ?? example.options[0].value
let current = example.value
source.value = original().source
values.value = original().values
byId("hint").textContent = original().hint
let engine
let active
let events = []
let files = new Map()
let pendingAction = original().error ? "test" : "trace"

function stop() {
  if (!active) return
  clearTimeout(active.timeout)
  active.worker.terminate()
  if (active.url) URL.revokeObjectURL(active.url)
  active = undefined
}

function clear(state, detail, value = "") {
  stop()
  events = []
  files = new Map()
  byId("value").textContent = value
  byId("state").textContent = state
  byId("state").dataset.result = state
  byId("detail").textContent = detail
  for (const name of ["tests", "trace", "locate", "record", "error-location", "witness", "repair"]) byId(name).hidden = true
  byId("record").open = false
  byId("json").textContent = ""
}

function syncControls() {
  for (const button of commands) button.disabled = !engine
  byId("reset").disabled = source.value === original().source && values.value === original().values
}

function changed() {
  pendingAction = null
  drafts.set(current, {source: source.value, values: values.value})
  syncControls()
  if (engine) clear("Edited", "Run, check, test or trace this version.")
}

// CLI offsets count UTF-8 bytes. Textarea selection counts UTF-16 units.
function selectSpan(button, span, file) {
  const control = byId(button)
  control.hidden = true
  control.onclick = null
  if (!span || file !== "-") return
  const bytes = new TextEncoder().encode(source.value)
  let [start, end] = span
  if (start < 0 || end < start || end > bytes.length) return
  // A lexer error can cover a single byte of an invalid token.
  const continuation = i => (bytes[i] & 0xc0) === 0x80
  while (start > 0 && continuation(start)) start--
  while (end < bytes.length && continuation(end)) end++
  const decode = new TextDecoder("utf-8", {ignoreBOM: true})
  const offsets = [start, end].map(i => decode.decode(bytes.subarray(0, i)).length)
  control.hidden = false
  control.onclick = () => {
    source.focus()
    source.setSelectionRange(...offsets)
  }
  return source.value.slice(...offsets)
}

function step() {
  const n = byId("position").valueAsNumber
  const row = events[n - 1]
  if (!row) return
  byId("back").disabled = n === 1
  byId("next").disabled = n === events.length
  byId("count").textContent = `Event ${n} of ${events.length}`
  const file = files.get(row.symbol)
  const expression = selectSpan("locate", row.source_span, file)
  const label = [row.event, row.callee, row.index, row.argument].filter(x => x !== undefined).join(" ")
  byId("event").textContent = [row.symbol, label, row.steps && "step " + row.steps].filter(Boolean).join(" · ")
  byId("expression").textContent = expression ??
    (file ? "Built-in module · " + file : "No local expression.")
}

byId("back").onclick = () => { byId("position").stepDown(); step() }
byId("next").onclick = () => { byId("position").stepUp(); step() }
byId("position").oninput = step

function show({reply, events: rows, files: origins, error}) {
  if (error) return clear("Stopped", error)
  if (reply.tool_version !== version) {
    engine = undefined
    syncControls()
    return clear("Version mismatch", "Reload the page to get the matching compiler.")
  }
  const state = reply.ok ? "Passed" : "Failed"
  if (reply.tests) {
    const count = reply.tests.length
    const passed = count - reply.failed
    if (reply.complete) {
      clear(state, reply.steps + " steps", `${passed} of ${count} passed`)
    } else {
      const progress = `${passed} passed · ${reply.failed} failed · ${reply.unstarted} unstarted`
      clear("Incomplete", progress + ". " + reply.failure.message, reply.interrupted + " interrupted")
      selectSpan("error-location", reply.failure.source_span, reply.failure.file)
    }
    const list = byId("tests")
    list.replaceChildren()
    for (const test of reply.tests) {
      const item = document.createElement("li")
      item.textContent = (test.ok ? "Pass" : "Fail") + " · " + test.symbol
      if (!test.ok) item.className = "failed"
      list.append(item)
    }
    list.hidden = false
    if (canRepair() && reply.complete && reply.failed > 0) {
      byId("repair").textContent = original().repair
      byId("repair").hidden = false
    }
  } else if (reply.code === "usage" && reply.message === "no test_* functions declared") {
    clear("No suite", "Add a test_* function that returns bool, or try the tests in ticks.pep.", "No tests")
  } else if (!reply.ok) {
    const location = reply.file && reply.file !== "-" ? " · " + reply.file : ""
    const where = reply.line ? ` · line ${reply.line}, byte column ${reply.column}` : ""
    clear(state, reply.message + location + where, reply.code)
    selectSpan("error-location", reply.source_span, reply.file)
  } else if (reply.value !== undefined) {
    clear("Result", `${reply.symbol} → ${reply.type} · ${reply.steps} steps`, reply.value)
  } else {
    const functions = reply.functions === 1 ? "1 function" : reply.functions + " functions"
    clear(state, functions + " · " + reply.bytes + " canonical bytes", "Checked")
  }
  if (canExtend()) {
    byId("witness").textContent = original().extend
    byId("witness").hidden = false
  }
  files = origins
  events = rows.filter(row => row.event !== "truncated")
  if (events.length !== rows.length) {
    byId("detail").textContent += " · Trace truncated after " + events.length + " events."
  }
  if (events.length) {
    byId("trace").hidden = false
    byId("position").max = events.length
    byId("position").value = 1
    step()
  }
  byId("json").textContent = JSON.stringify(rows.length ? {events: rows, reply} : reply, null, 2)
  byId("record").hidden = false
}

function run(action) {
  if (!engine) return
  clear("Running", "Waiting for PePoLa…")
  let url
  try {
    if (portable) url = URL.createObjectURL(new Blob([portable.worker], {type: "text/javascript"}))
    const worker = url ? new Worker(url) : new Worker("worker.mjs", {type: "module"})
    const timeout = setTimeout(() => clear("Stopped", "Time limit reached. Try a smaller program."), 5000)
    active = {worker, timeout, url}
    worker.onmessage = event => {
      if (worker === active?.worker) show(event.data)
    }
    worker.onerror = () => {
      if (worker === active?.worker) clear("Unavailable", "Could not start the compiler worker. Reload or use the CLI.")
    }
    worker.postMessage({module: engine, action, source: source.value, values: values.value})
  } catch {
    if (url && !active) URL.revokeObjectURL(url)
    clear("Unavailable", "This browser could not run the compiler worker. Try the CLI.")
  }
}

function loadExample() {
  current = example.value
  const program = drafts.get(current) || original()
  source.value = program.source
  values.value = program.values
  byId("hint").textContent = original().hint
  changed()
  const action = original().error ? "test" : "run"
  if (engine) run(action)
  else if (byId("reset").disabled) pendingAction = action
}

source.oninput = values.oninput = changed
commands.forEach(button => { button.onclick = () => run(button.dataset.action) })
byId("witness").onclick = () => {
  if (!canExtend()) return
  source.value = source.value.trimEnd() + original().more
  source.scrollTop = original().error ? 0 : source.scrollHeight
  changed()
  run("test")
}
byId("repair").onclick = () => {
  if (!canRepair()) return
  source.value = source.value.replace(original().error, original().solution)
  source.scrollTop = 0
  changed()
  run("test")
}
example.onchange = () => {
  loadExample()
  try {
    const url = new URL(location.href)
    url.searchParams.set("example", current)
    history.replaceState(history.state, "", url)
  } catch {
    // Some file and sandboxed origins allow editing but prohibit rewriting the URL.
  }
}
example.disabled = false
byId("reset").onclick = () => {
  drafts.delete(current)
  loadExample()
}
for (const element of [source, values]) {
  element.onkeydown = event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey || element === values) && !event.isComposing) {
      event.preventDefault()
      run("run")
    }
  }
  element.readOnly = false
}

async function loadBytes() {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 20000)
  try {
    const response = await fetch("pepola.wasm", {signal: controller.signal})
    if (!response.ok) throw new Error("Missing compiler")
    return await response.arrayBuffer()
  } finally {
    clearTimeout(timeout)
  }
}

async function start() {
  if (!portable && location.protocol === "file:") {
    clear("Offline", "Serve the playground locally using the build guide below, or run this example with the CLI.")
    return
  }
  clear("Loading", "Loading the PePoLa compiler…")
  try {
    if (portable) {
      const bytes = Uint8Array.from(atob(portable.wasm), ch => ch.charCodeAt(0))
      engine = await WebAssembly.compile(bytes)
    } else {
      engine = await WebAssembly.compile(await loadBytes())
    }
    if (pendingAction) run(pendingAction)
    else clear("Ready", "Run your edited program when ready.")
  } catch {
    clear("Unavailable", "The WebAssembly compiler did not load. Reload or use the CLI.")
  } finally {
    syncControls()
  }
}

// Browsers can restore button states from an earlier document on reload.
window.addEventListener("pageshow", syncControls)
syncControls()
start()
