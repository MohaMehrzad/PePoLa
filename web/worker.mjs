import {invoke, traceFiles} from "./runner.mjs"

self.onmessage = ({data: {module, action, source, values}}) => {
  try {
    const result = invoke(module, action, source, values)
    const files = traceFiles(module, source, result)
    self.postMessage({...result, files})
  } catch (error) {
    const message = error instanceof WebAssembly.RuntimeError
      ? "The browser stopped this program. Try a smaller expression or use the desktop compiler."
      : error.message
    self.postMessage({error: message})
  }
}
