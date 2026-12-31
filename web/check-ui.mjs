// Run with playwright-cli run-code --filename=web/check-ui.mjs on a local build.
async page => {
  const url = page.url().split(/[?#]/)[0]
  if (!/^http:\/\/(localhost|127\.0\.0\.1):\d+\/(?:[\w.-]+\/)*web\/play\.html$/.test(url)) {
    throw new Error("Open the locally staged web/play.html first.")
  }
  const tab = await page.context().newPage()
  const errors = []
  tab.on("pageerror", error => errors.push(error.message))
  tab.setDefaultTimeout(8000)
  const control = (role, name) => tab.getByRole(role, {name, exact: true})
  const button = name => control("button", name)
  const source = control("textbox", "PePoLa source")
  const inputs = control("textbox", "Inputs")
  const selector = control("combobox", "Example")
  const see = text => tab.getByRole("status").getByText(text, {exact: true}).waitFor()
  const check = (condition, message) => {
    if (!condition) throw new Error(message)
  }
  const disabled = async () => {
    for (const name of ["Run", "Check", "Test", "Trace"]) {
      check(await button(name).isDisabled(), name + " enabled without a compatible compiler")
    }
  }
  const delayed = pattern => {
    let resume
    const gate = new Promise(resolve => { resume = resolve })
    const ready = tab.route(pattern, async route => {
      await gate
      await route.continue()
    }, {times: 1})
    return {ready, resume}
  }
  const script = delayed("**/play.js")
  const module = delayed("**/pepola.wasm")
  const lesson = url + "?example=strict"
  try {
    await Promise.all([script.ready, module.ready])
    await tab.goto(lesson, {waitUntil: "commit"})
    await source.waitFor()
    check(!await source.isEditable() && !await inputs.isEditable(), "Typing before initialization")
    script.resume()
    await tab.waitForLoadState("domcontentloaded")
    await disabled()
    check((await source.inputValue()).includes("module strict"), "Wrong initial lesson")
    await source.fill("fn main()->u32!{}=319")
    await inputs.fill("")
    module.resume()
    await see("Run your edited program when ready.")
    await button("Run").click()
    await see("319")

    await tab.route("**/pepola.wasm", r => r.fulfill({status: 404, body: "Missing"}), {times: 1})
    await tab.reload()
    await see("The WebAssembly compiler did not load. Reload or use the CLI.")
    await disabled()
    await tab.route("**/play.html?example=strict", async route => {
      const response = await route.fetch()
      const body = (await response.text()).replace(/data-version="[^"]+"/, 'data-version="incompatible"')
      await route.fulfill({response, body})
    }, {times: 1})
    await tab.reload()
    const mismatch = "Reload the page to get the matching compiler."
    await see(mismatch)
    await disabled()
    await inputs.fill("9 9")
    await see(mismatch)
    await disabled()

    await tab.reload()
    await see("2 of 2 passed")
    await button("Test equal inputs").click()
    await see("2 of 3 passed")
    const failing = await source.inputValue()
    const repair = button("Use lt(b,a) and retest")
    await repair.click()
    await see("3 of 3 passed")
    check(await source.inputValue() === failing.replace("if(lt(a,b),false,true)", "lt(b,a)"),
      "Repair changed unrelated text")
    await button("Run").click()
    await see("false")
    await source.fill(failing + "\n")
    await button("Test").click()
    await see("2 of 3 passed")
    check(!await repair.isVisible(), "Offered repair for a modified draft")

    await selector.selectOption("length")
    await see("2.0000006e7")
    check(tab.url() === url + "?example=length", "Link should contain only the example")
    await inputs.fill("0.0")
    await button("Trace").click()
    await see("2.0000004e7")
    for (let i = 0; i < 6; i++) await button("Next event").click()
    await tab.getByText("Built-in module · std/geometry.pep", {exact: true}).waitFor()
    check(!await button("Show event in source").isVisible(), "Selected a library span locally")
    await selector.selectOption("strict")
    await see("2 of 3 passed")
    check(await source.inputValue() === failing + "\n", "Lost strict draft")
    await button("Reset").click()
    await see("2 of 2 passed")
    await selector.selectOption("length")
    await see("2.0000004e7")
    await tab.reload()
    await see("2.0000006e7")
    check(errors.length === 0, errors.join("\n"))
    return "Loading, recovery, version handling, lessons, drafts and trace checks passed."
  } finally {
    script.resume()
    module.resume()
    await tab.close()
  }
}
