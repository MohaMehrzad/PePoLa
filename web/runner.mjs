// Minimal WASI Preview 1 host for the unmodified PePoLa CLI. Give each
// invocation fresh memory, argv and stdin. No directories are preopened.
const encoder = new TextEncoder()
const maxOutput = 2 * 1024 * 1024
const badFile = () => 8 // __WASI_ERRNO_BADF
const exit = Symbol("proc_exit")

export function argumentsFor(action, values) {
  if (action === "check") return ["check", "-", "--json"]
  if (action === "test") return ["test", "-", "--json", "--fuel", "100000"]
  if (action !== "run" && action !== "trace") throw new Error("Unknown action.")
  if (values.length > 4096 || values.includes("\0")) {
    throw new Error("Use at most 4,096 input characters and no NUL bytes.")
  }
  // Keep PePoLa's literal quotes, escapes, grouped constructors and arrays.
  const args = []
  let quoted = false
  const stack = []
  let token = ""
  for (let i = 0; i < values.length; i++) {
    const c = values[i]
    if (!quoted && /\s/u.test(c)) {
      if (stack.length > 0) {
        token += c
      } else if (token) {
        let next = i + 1
        while (next < values.length && /\s/u.test(values[next])) next++
        if (values[next] === "(" && /^[a-z][a-z0-9_]*$/.test(token)) {
          token += values.slice(i, next)
          i = next - 1
        } else {
          args.push(token)
          token = ""
        }
      }
    } else {
      token += c
      if (c === '"') quoted = !quoted
      else if (quoted && c === "\\" && i + 1 < values.length) token += values[++i]
      else if (!quoted) {
        if (c === "(") stack.push(")")
        else if (c === "[") stack.push("]")
        else if ((c === ")" || c === "]") && stack.at(-1) === c) stack.pop()
      }
    }
  }
  if (quoted) throw new Error("Close the double quote in the input.")
  if (token) args.push(token)
  const limits = action === "trace" ? ["--trace", "--fuel", "512"] : ["--fuel", "100000"]
  return ["run", "-", "--json", ...limits, "--", ...args]
}

export function invoke(module, action, source, values) {
  return execute(module, argumentsFor(action, values), source)
}

// Trace spans use byte offsets within the declaring file. A function name
// alone cannot tell whether the definition is in the editor or the library.
export function traceFiles(module, source, {events, reply}) {
  const files = new Map()
  for (const {symbol} of events) {
    if (!symbol || files.has(symbol)) continue
    if (reply.source_id?.startsWith("k-")) {
      files.set(symbol, "-")
    } else if (files.size < 32) {
      // A root slot identifies its file without serializing all unvisited paths.
      try {
        const args = ["inspect", "-", "--entry", symbol, "--path", "[]", "--json"]
        const info = execute(module, args, source).reply
        const known = info.ok && info.source_id === reply.source_id &&
          (info.embedded || info.file === "-")
        files.set(symbol, known ? info.file : null)
      } catch {
        // File lookup is optional. Keep the original trace without source selection.
        files.set(symbol, null)
      }
    }
  }
  return files
}

function execute(module, args, source) {
  const stdin = encoder.encode(source)
  if (stdin.length > 65535) throw new Error("A PePoLa file can contain at most 65,535 UTF-8 bytes.")
  const argv = ["pepola", ...args].map(s => encoder.encode(s + "\0"))
  const output = ["", "", ""]
  const decoders = [null, new TextDecoder("utf-8", {fatal: true}), new TextDecoder("utf-8", {fatal: true})]
  let cursor = 0
  let written = 0
  let status = 0
  // The guest can grow memory between calls. Never retain a stale view.
  const memory = () => instance.exports.memory.buffer
  const put = (address, value) => new DataView(memory()).setUint32(address, value, true)

  function transfer(iovs, count, result, incoming, fd) {
    const view = new DataView(memory())
    let total = 0
    for (let i = 0; i < count; i++) {
      const start = view.getUint32(iovs + i * 8, true)
      const size = view.getUint32(iovs + i * 8 + 4, true)
      const bytes = new Uint8Array(memory(), start, size)
      if (incoming) {
        const chunk = stdin.subarray(cursor, cursor + size)
        bytes.set(chunk)
        total += chunk.length
        cursor += chunk.length
        if (chunk.length < size) break
      } else {
        written += size
        if (written > maxOutput) throw new Error("Output exceeded 2 MiB. Try a smaller example.")
        output[fd] += decoders[fd].decode(bytes, {stream: true})
        total += size
      }
    }
    put(result, total)
    return 0
  }

  const instance = new WebAssembly.Instance(module, {wasi_snapshot_preview1: {
    args_sizes_get(count, size) {
      put(count, argv.length)
      put(size, argv.reduce((sum, arg) => sum + arg.length, 0))
      return 0
    },
    args_get(table, data) {
      const bytes = new Uint8Array(memory())
      for (const arg of argv) {
        put(table, data)
        bytes.set(arg, data)
        table += 4
        data += arg.length
      }
      return 0
    },
    environ_sizes_get(count, size) {
      put(count, 0)
      put(size, 0)
      return 0
    },
    environ_get: () => 0,
    fd_read: (fd, ...params) => fd === 0 ? transfer(...params, true, fd) : badFile(),
    fd_write: (fd, ...params) => fd === 1 || fd === 2 ? transfer(...params, false, fd) : badFile(),
    fd_close: badFile,
    fd_filestat_get: badFile,
    fd_prestat_get: badFile,
    fd_prestat_dir_name: badFile,
    fd_seek: badFile,
    fd_tell: badFile,
    path_create_directory: badFile,
    path_filestat_get: badFile,
    path_link: badFile,
    path_open: badFile,
    path_remove_directory: badFile,
    path_unlink_file: badFile,
    random_get(start, size) {
      for (let i = 0; i < size; i += 65536) {
        crypto.getRandomValues(new Uint8Array(memory(), start + i, Math.min(size - i, 65536)))
      }
      return 0
    },
    proc_exit(code) {
      status = code
      throw exit
    },
  }})

  try {
    instance.exports._start()
  } catch (error) {
    if (error !== exit) throw error
  }
  const stdout = output[1] + decoders[1].decode()
  const stderr = output[2] + decoders[2].decode()
  const reply = JSON.parse(stdout)
  const events = stderr.trim() ? stderr.trim().split("\n").map(line => JSON.parse(line)) : []
  if (reply.v !== 1 || reply.ok !== (status === 0) ||
      events.some(row => !row.event || row.source_id !== reply.source_id)) {
    throw new Error("The compiler sent an inconsistent reply.")
  }
  return {status, reply, events}
}
