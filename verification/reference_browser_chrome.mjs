// A private DevTools pipe to a fresh Chrome profile. Never connect to a user's browser.
import assert from "node:assert/strict"
import {spawn} from "node:child_process"
import {createHash} from "node:crypto"
import {once} from "node:events"
import {mkdirSync, writeFileSync} from "node:fs"
import {join} from "node:path"
import {setTimeout as delay} from "node:timers/promises"

export async function withChrome(executable, profile, output, check) {
  mkdirSync(profile)
  const args = ["--headless", "--remote-debugging-pipe", "--disable-background-networking",
    "--no-first-run", "--no-default-browser-check", "--user-data-dir=" + profile]
  const browser = spawn(executable, args, {stdio: ["ignore", "ignore", "pipe", "pipe", "pipe"]})
  const exit = once(browser, "close")
  let errorText = ""
  browser.stderr.setEncoding("utf8").on("data", text => { errorText += text })
  let seq = 0, buffer = "", onEvent
  const calls = new Map()
  function send(method, params = {}, sessionId) {
    return new Promise((resolve, reject) => {
      const id = ++seq
      const timeout = setTimeout(() => reject(new Error(method + " timed out")), 15000)
      calls.set(id, {resolve, reject, timeout})
      browser.stdio[3].write(JSON.stringify({id, method, params, sessionId}) + "\0")
    })
  }
  browser.stdio[4].setEncoding("utf8").on("data", data => {
    const messages = (buffer + data).split("\0")
    buffer = messages.pop()
    for (const message of messages) {
      const event = JSON.parse(message)
      if (!event.id) {
        onEvent?.(event)
        continue
      }
      const pending = calls.get(event.id)
      calls.delete(event.id)
      clearTimeout(pending.timeout)
      if (event.error) pending.reject(new Error(event.error.message))
      else pending.resolve(event.result)
    }
  })
  try {
    await once(browser, "spawn")
    const version = await send("Browser.getVersion")
    const identity = {version, executable, args, pid: browser.pid, parent: process.pid}
    writeFileSync(join(output, "chrome.json"), JSON.stringify(identity))
    await check(async (url, workerLine, missing) => {
      const {targetId} = await send("Target.createTarget", {url: "about:blank"})
      const {sessionId} = await send("Target.attachToTarget", {targetId, flatten: true})
      const page = (command, params) => send(command, params, sessionId)
      const actions = [], workers = [], loaded = [], paused = [], captures = []
      let failure
      const recordError = error => { failure ??= error }
      async function observe(event) {
        const {method, params, sessionId: sid} = event
        if (method === "Target.attachedToTarget" && params.targetInfo.type === "worker") {
          const worker = params.sessionId
          workers.push(worker)
          await send("Debugger.enable", {}, worker)
          // Hold the worker immediately before its reply. The page terminates
          // it on receipt, otherwise the bytecode request can lose that race.
          await send("Debugger.setBreakpointByUrl", {
            url: params.targetInfo.url, lineNumber: workerLine,
          }, worker)
          await send("Runtime.runIfWaitingForDebugger", {}, worker)
        }
        if (method === "Debugger.paused") {
          assert.equal(params.callFrames[0].location.lineNumber, workerLine)
          paused.push(sid)
          await Promise.all(captures)
          await send("Debugger.resume", {}, sid)
        }
        if (method !== "Debugger.scriptParsed" || !params.url) return
        const kind = params.scriptLanguage === "WebAssembly" ? "wasm" :
          params.url.startsWith("blob:") ? "bundle" : new URL(params.url).pathname.split("/").at(-1)
        const scope = sid === sessionId ? "page" : "worker-" + workers.indexOf(sid)
        const {scriptId} = params
        const result = await send("Debugger.getScriptSource", {scriptId}, sid)
        const data = kind === "wasm" ? Buffer.from(result.bytecode, "base64") : Buffer.from(result.scriptSource)
        loaded.push({scope, kind, sessionId: sid, scriptId, url: params.url, bytes: data.length,
          sha256: createHash("sha256").update(data).digest("hex")})
      }
      onEvent = event => {
        const capture = observe(event).catch(recordError)
        if (event.method === "Debugger.scriptParsed") captures.push(capture)
      }
      const evaluate = async expression => {
        const {result, exceptionDetails} = await page("Runtime.evaluate", {expression, returnByValue: true})
        assert(!exceptionDetails, JSON.stringify(exceptionDetails))
        return result.value
      }
      await page("Debugger.enable")
      await page("Target.setAutoAttach", {autoAttach: true, waitForDebuggerOnStart: true, flatten: true})
      await page("Page.navigate", {url})
      for (const value of ["42", "0"]) {
        if (value === "0") await evaluate(`{
          document.getElementById("values").value = "0"
          document.querySelector('[data-action="run"]').click()
        }`)
        const deadline = Date.now() + 12000
        let row
        do {
          if (failure) throw failure
          await delay(35)
          row = await evaluate(`(() => {
            const get = name => document.getElementById(name)
            if (!get("json")) return null
            return {state: get("state").textContent, source: get("source").value,
              input: get("values").value, detail: get("detail").textContent,
              value: get("value").textContent, result: get("json").textContent}
          })()`)
        } while (Date.now() < deadline && !row?.result && !["Unavailable", "Stopped"].includes(row?.state))
        if (failure) throw failure
        assert.equal(row?.input, value)
        actions.push(row)
        if (missing) {
          assert.equal(row.state, "Unavailable")
          assert.equal(row.result, "")
          break
        }
        assert.equal(row.state, "Result", JSON.stringify(row))
        const raw = JSON.parse(row.result)
        const reply = raw.reply ?? raw
        assert.equal(reply.ok, true)
        assert.equal(reply.tool_version, "0.2.3")
        assert.equal(reply.steps, value === "42" ? 8 : 5)
        assert.equal(reply.value, value === "42" ? "some(41)" : "none")
        assert.equal(row.value, reply.value)
      }
      await Promise.all(captures)
      if (failure) throw failure
      assert.deepEqual(workers, paused)
      assert.equal(workers.length, missing ? 0 : 2)
      onEvent = undefined
      await send("Target.closeTarget", {targetId})
      return {targetId, sessionId, workers, url, loaded, actions}
    })
    await send("Browser.close")
    const [status] = await exit
    assert.equal(status, 0)
  } finally {
    for (const {timeout} of calls.values()) clearTimeout(timeout)
    if (browser.exitCode === null && browser.signalCode === null) browser.kill()
    await exit
    writeFileSync(join(output, "chrome.stderr"), errorText)
  }
}
