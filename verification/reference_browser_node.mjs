// Preload only in the disposable Node comparison process. Observe what its
// imports, WebAssembly constructor and child launches actually consume.
import assert from "node:assert/strict"
import children from "node:child_process"
import {createHash} from "node:crypto"
import {appendFileSync, readFileSync, realpathSync} from "node:fs"
import {registerHooks, syncBuiltinESMExports} from "node:module"
import {fileURLToPath} from "node:url"

const digest = data => createHash("sha256").update(data).digest("hex")
const record = row => appendFileSync(process.env.PEPOLA_BROWSER_LOG,
  JSON.stringify({parent: process.pid, cwd: process.cwd(), ...row}) + "\n")
const stage = process.env.PEPOLA_BROWSER_STAGE

if (stage) {
  // The staging probe is a separate Node child of pages.py. Its argv contains
  // the exact lesson and it reads the compilation input from standard input.
  const streams = {stdout: "", stderr: ""}
  for (const name of Object.keys(streams)) {
    const write = process[name].write.bind(process[name])
    process[name].write = (data, ...args) => {
      streams[name] += data.toString()
      return write(data, ...args)
    }
  }
  process.on("exit", exit => record({role: "probe", parent: process.ppid, pid: process.pid,
    args: [...process.execArgv, ...process.argv.slice(1)], path: process.execPath,
    sha256: digest(readFileSync(process.execPath)), exit, ...streams}))
}

registerHooks({
  load(url, context, nextLoad) {
    const result = nextLoad(url, context)
    if (url.startsWith("file:")) {
      if (stage === "runner") result.source = result.source + "\n// R1 staging control\n"
      record({role: "module", path: fileURLToPath(url), sha256: digest(result.source)})
    }
    return result
  },
})

WebAssembly.Module = new Proxy(WebAssembly.Module, {
  construct(target, args) {
    if (stage === "wasm") args[0] = Buffer.concat([args[0], Buffer.from([0, 3, 2, 66, 56])])
    record({role: "wasm", sha256: digest(args[0])})
    return Reflect.construct(target, args)
  },
})

const spawn = children.spawnSync
children.spawnSync = (tool, args, options) => {
  const role = tool === "python3" ? "picker" : "desktop"
  if (role === "desktop") assert.equal(tool, "target/release/pepola")
  const path = realpathSync(role === "picker" ? process.env.PEPOLA_BROWSER_PYTHON : tool)
  const sha256 = digest(readFileSync(path))
  const child = spawn(path, args, options)
  assert.ifError(child.error)
  assert.equal(digest(readFileSync(path)), sha256, "executable changed during launch")
  record({role, path, sha256, args, pid: child.pid, stdin: options.input ?? "",
    stdout: child.stdout, stderr: child.stderr, exit: child.status})
  return child
}
syncBuiltinESMExports()
